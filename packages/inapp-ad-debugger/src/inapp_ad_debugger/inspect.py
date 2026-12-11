"""Capture -> Report: classify every request, rebuild the mediation sessions, and run the checks."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from adstxt_manager.check import Context as AdsContext
from adstxt_manager.domains import root_domain

from inapp_ad_debugger.appads import check_app_ads, pick_target
from inapp_ad_debugger.capture import Capture, CaptureError, load_capture
from inapp_ad_debugger.extract import US_PRIVACY, Raw, extract, mask, read_bids
from inapp_ad_debugger.models import (
    SEVERITY_ORDER,
    AdCall,
    AppInfo,
    Exchange,
    Finding,
    Outcome,
    Platform,
    Report,
    SdkSeen,
    Session,
    Signals,
    Step,
)
from inapp_ad_debugger.sdks import Catalogue, Sdk

#: A pause this long between ad requests starts a new ad opportunity (a judgement call).
SESSION_GAP_MS = 5_000
SLOW_MS = 3_000
AD_ROLES = ("mediation", "network", "exchange")
STORE_ID = re.compile(r"[?&]id=([\w.]+)|/id(\d+)")


@dataclass
class Call:
    """An ad call with its unmasked values, kept in memory only."""

    ex: Exchange
    sdk: Sdk
    raw: Raw
    out: AdCall

    @property
    def is_ad(self) -> bool:
        return self.out.kind != "sdk call" and self.sdk.role in AD_ROLES


def inspect_capture(
    source: bytes | str | Path,
    *,
    name: str = "",
    bundle: str | None = None,
    platform: Platform | None = None,
    app_ads: str | None = None,
    catalogue: Catalogue | None = None,
    show_ids: bool = False,
    ads_ctx: AdsContext | None = None,
) -> Report:
    """Inspect a proxy capture.

    source: a path, or the capture's content. bundle / platform: what the app should be sending, when you
    know it. app_ads: where to find app-ads.txt: a developer URL, `store:<listing URL>`, a local file, or
    `auto` to derive the store listing from the bundle. show_ids: print advertising IDs unmasked.
    """
    if isinstance(source, Path):
        name = name or source.name
        data: bytes | str = source.read_bytes()
    else:
        data = source
    try:
        cap = load_capture(data, name)
    except CaptureError as exc:
        return Report(verdict=f"Not read: {exc}", ok=False, source="unknown")
    cat = catalogue or Catalogue()
    calls = _classify(cap, cat, show_ids)
    ads = [c for c in calls if c.is_ad]

    findings: list[Finding] = []
    notes = list(cap.notes)
    app = _app_info(calls, bundle, platform)
    sessions = _sessions(ads)
    _check_capture(cap, calls, ads, findings)
    _check_ids(ads, findings)
    _check_consent(ads, findings)
    _check_bundle(calls, ads, app, bundle, findings)
    _check_delivery(ads, sessions, findings)

    report = Report(
        verdict="",
        ok=True,
        source=cap.source,
        requests=len(cap.exchanges),
        ad_requests=len(ads),
        window_s=_window(cap),
        app=app,
        sdks=_sdks(calls),
        sessions=sessions,
        calls=[c.out for c in calls if c.sdk.role in AD_ROLES],
        notes=notes,
    )
    notes = report.notes  # pydantic copied the list; add the late notes to the report's own
    target = pick_target(app_ads, app)
    if target:
        report.app_ads, extra = check_app_ads(target, calls, ctx=ads_ctx)
        findings.extend(extra)
    elif app_ads:
        notes.append("app-ads.txt was not checked: no bundle or store URL was found to locate the developer's site.")
    if any(s.steps and any(st.outcome == "fill" for st in s.steps) for s in sessions):
        notes.append(
            "A capture shows which networks answered with an ad, not which one the SDK put on screen. "
            "'Filled by' names the highest bid seen, or the first network that returned an ad."
        )
    if not show_ids and any(c.raw.has_real_ifa for c in calls):
        notes.append("Advertising IDs are masked and consent strings are left out. Use --show-ids to see the IDs.")
    findings.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.request or 0))
    report.findings = findings
    report.verdict, report.ok = _verdict(report)
    return report


# --- classify --------------------------------------------------------------------------------------


def _signals(raw: Raw, show_ids: bool) -> Signals:
    return Signals(
        bundle=raw.bundle,
        store_url=raw.store_url,
        app_version=raw.app_version,
        platform=raw.platform,
        ifa=raw.ifa if show_ids else mask(raw.ifa),
        ifa_state=raw.ifa_state,
        lmt=raw.lmt,
        atts=raw.atts,
        gdpr=raw.gdpr,
        consent_string=raw.consent_state,
        us_privacy=raw.us_privacy,
        gpp=bool(raw.gpp),
        gpp_sid=raw.gpp_sid,
        coppa=raw.coppa,
        sdk_version=raw.sdk_version,
        publisher_ids=raw.publisher_ids,
        schain=raw.schain,
    )


def _outcome(ex: Exchange, bids: int, openrtb_response: bool) -> Outcome:
    if ex.status is None:
        return "no response"
    if ex.status >= 400:
        return "error"
    if bids:
        return "fill"
    if ex.status == 204 or openrtb_response:
        return "no-fill"
    if ex.response_size == 0 or (ex.response_body is not None and not ex.response_body.strip()):
        return "no-fill"
    return "responded"


def _classify(cap: Capture, cat: Catalogue, show_ids: bool) -> list[Call]:
    starts = [e.started for e in cap.exchanges if e.started is not None]
    t0 = min(starts) if starts else None
    calls: list[Call] = []
    for ex in cap.exchanges:
        sdk = cat.find(ex)
        raw = extract(ex)
        if sdk is None:
            if not raw.openrtb:
                continue  # the app's own traffic
            domain = root_domain(ex.host) or ex.host
            sdk = Sdk(domain, "exchange", (domain,))
        kind = "bid request" if raw.openrtb else "ad request" if sdk.is_ad_request(ex.path) else "sdk call"
        bids, nbr, openrtb_response = read_bids(ex)
        out = AdCall(
            request=ex.index,
            at_ms=round((ex.started - t0) * 1000, 1) if ex.started is not None and t0 is not None else None,
            network=sdk.name,
            role=sdk.role,
            kind=kind,
            host=ex.host,
            path=ex.path,
            secure=ex.scheme == "https",
            status=ex.status,
            duration_ms=ex.duration_ms,
            outcome=_outcome(ex, len(bids), openrtb_response),
            signals=_signals(raw, show_ids),
            imps=raw.imps,
            formats=raw.formats,
            floor=raw.floor,
            bids=bids,
            no_bid_reason=nbr,
        )
        calls.append(Call(ex, sdk, raw, out))
    return calls


def _window(cap: Capture) -> float | None:
    starts = [e.started for e in cap.exchanges if e.started is not None]
    return round(max(starts) - min(starts), 1) if len(starts) > 1 else None


def _sdks(calls: list[Call]) -> list[SdkSeen]:
    seen: dict[str, SdkSeen] = {}
    for c in calls:
        s = seen.setdefault(
            c.sdk.name,
            SdkSeen(
                name=c.sdk.name,
                role=c.sdk.role,
                ads_txt_domain=c.sdk.ads_txt_domain,
                known=c.sdk.ads_txt_domain is not None or c.sdk.ad_paths != () or c.sdk.role != "exchange",
            ),
        )
        s.requests += 1
        if c.is_ad:
            s.ad_requests += 1
            s.fills += c.out.outcome == "fill"
        if c.ex.host not in s.hosts:
            s.hosts.append(c.ex.host)
        s.version = s.version or c.raw.sdk_version
    order = {r: i for i, r in enumerate(("mediation", "network", "exchange", "measurement", "verification"))}
    return sorted(seen.values(), key=lambda s: (order.get(s.role, 9), -s.ad_requests, s.name))


def _app_info(calls: list[Call], bundle: str | None, platform: Platform | None) -> AppInfo:
    relevant = [c for c in calls if c.sdk.role in AD_ROLES]
    bundles = Counter(c.raw.bundle for c in relevant if c.raw.bundle)
    platforms = Counter(c.raw.platform for c in relevant if c.raw.platform)
    info = AppInfo(
        bundle=bundle or (bundles.most_common(1)[0][0] if bundles else None),
        bundles_seen=[b for b, _ in bundles.most_common()],
        platform=platform or (platforms.most_common(1)[0][0] if platforms else None),
        store_url=next((c.raw.store_url for c in relevant if c.raw.store_url), None),
        version=next((c.raw.app_version for c in relevant if c.raw.app_version), None),
    )
    states = {c.raw.ifa_state for c in relevant}
    info.advertising_id = (
        "present" if states & {"present", "invalid"} else "zeroed" if "zeroed" in states else "not seen"
    )
    limited = any(c.raw.lmt == 1 or c.raw.atts in (1, 2) for c in relevant)
    allowed = any(c.raw.lmt == 0 or c.raw.atts == 3 for c in relevant)
    if limited and allowed:
        info.tracking = "mixed signals (some requests say limited, others do not)"
    elif limited:
        info.tracking = "limited (LMT on or ATT denied)"
    elif any(c.raw.atts == 0 for c in relevant):
        info.tracking = "ATT not asked yet"
    elif any(c.raw.atts == 3 for c in relevant):
        info.tracking = "allowed (ATT authorised)"
    elif any(c.raw.lmt == 0 for c in relevant):
        info.tracking = "allowed (LMT off)"
    flags = {c.raw.gdpr for c in relevant if c.raw.gdpr is not None}
    info.gdpr = (
        "applies" if flags == {1} else "does not apply" if flags == {0} else "mixed signals" if flags else "no signal"
    )
    return info


# --- sessions --------------------------------------------------------------------------------------


def _sessions(ads: list[Call]) -> list[Session]:
    """Group ad requests into ad opportunities: a mediation call starts one, and so does a long pause."""
    ordered = sorted(ads, key=lambda c: (c.out.at_ms if c.out.at_ms is not None else float("inf"), c.ex.index))
    groups: list[list[Call]] = []
    last: float | None = None
    for c in ordered:
        at = c.out.at_ms
        gap = at is not None and last is not None and at - last > SESSION_GAP_MS
        if not groups or c.sdk.role == "mediation" or gap:
            groups.append([])
        groups[-1].append(c)
        if at is not None:
            last = at + (c.out.duration_ms or 0)
    return [_session(n, g) for n, g in enumerate(groups, 1)]


def _session(n: int, group: list[Call]) -> Session:
    start = group[0].out.at_ms
    mediation = next((c.sdk.name for c in group if c.sdk.role == "mediation"), None)
    steps = [
        Step(
            order=i,
            request=c.ex.index,
            network=c.sdk.name,
            kind=c.out.kind,
            offset_ms=round(c.out.at_ms - start, 1) if c.out.at_ms is not None and start is not None else None,
            duration_ms=c.out.duration_ms,
            outcome=c.out.outcome,
            price=max((b.price for b in c.out.bids if b.price is not None), default=None),
            currency=next((b.currency for b in c.out.bids if b.currency), None),
        )
        for i, c in enumerate(group, 1)
    ]
    demand = [s for s, c in zip(steps, group, strict=True) if c.sdk.role != "mediation"]
    mode = "single"
    if len(demand) >= 2:
        overlap = any(
            a.offset_ms is not None and b.offset_ms is not None and b.offset_ms < a.offset_ms + (a.duration_ms or 0)
            for a, b in pairwise(demand)
        )
        mode = "bidding" if overlap else "waterfall"
    floors = {c.ex.index: c.out.floor for c in group}
    # A bid under the request's own floor cannot serve, so it does not count as a fill.
    for s in demand:
        s.under_floor = s.outcome == "fill" and s.price is not None and (floors.get(s.request) or 0) > s.price
    fills = [s for s in demand if s.outcome == "fill" and not s.under_floor]
    priced = [s for s in fills if s.price is not None]
    if fills:
        best = max(priced, key=lambda s: s.price or 0) if priced else fills[0]
        price = f" at {best.price:.2f} {best.currency or 'USD'}" if best.price is not None else ""
        result = f"Filled by {best.network}{price}"
    elif not demand:
        result = "Mediation call only: no network request was captured after it"
    else:
        asked = len({s.network for s in demand})
        failed = sum(1 for s in demand if s.outcome in ("error", "no response"))
        unread = sorted({s.network for s in demand if s.outcome == "responded"})
        if unread:
            result = (
                f"{asked} network{'s' if asked != 1 else ''} asked; fill unknown, because the response from "
                f"{', '.join(unread)} is not in a readable format"
            )
        else:
            result = f"No fill: {asked} network{'s' if asked != 1 else ''} asked" + (
                f", {failed} failed" if failed else ""
            )
    return Session(
        n=n,
        at_ms=start,
        mediation=mediation,
        mode=mode,
        steps=steps,
        result=result,
        filled=bool(fills),
    )


# --- checks ----------------------------------------------------------------------------------------


def _by_network(calls: list[Call]) -> dict[str, list[Call]]:
    out: dict[str, list[Call]] = defaultdict(list)
    for c in calls:
        out[c.sdk.name].append(c)
    return out


def _n(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _add(
    findings: list[Finding], severity: str, area: str, code: str, message: str, calls: list[Call], **kw: object
) -> None:
    first = calls[0] if calls else None
    findings.append(
        Finding(
            severity=severity,
            area=area,
            code=code,
            message=message,
            network=first.sdk.name if first else None,
            request=first.ex.index if first else None,
            **kw,
        )
    )


def _check_capture(cap: Capture, calls: list[Call], ads: list[Call], findings: list[Finding]) -> None:
    if not cap.exchanges:
        findings.append(
            Finding(severity="error", area="capture", code="empty-capture", message="The capture has no requests.")
        )
        return
    if ads:
        return
    seen = sorted({c.sdk.name for c in calls})
    findings.append(
        Finding(
            severity="error",
            area="capture",
            code="no-ad-requests",
            message=f"No ad request was found in {_n(len(cap.exchanges), 'request')}"
            + (f" (only SDK housekeeping from {', '.join(seen)})." if seen else "."),
            fix="Check that SSL proxying is on for the ad hosts and the proxy's certificate is trusted on the device. "
            "SDKs that pin certificates cannot be read through a proxy. Then load a screen that shows an ad.",
        )
    )


def _check_ids(ads: list[Call], findings: list[Finding]) -> None:
    for network, calls in _by_network(ads).items():
        missing = [c for c in calls if c.raw.ifa_state == "missing" and not c.raw.tracking_limited]
        if missing:
            _add(
                findings,
                "warning",
                "ids",
                "ifa-missing",
                f"{_n(len(missing), 'ad request')} to {network} carried no advertising ID (IDFA / GAID), and nothing in "
                "the request says tracking is limited. Buyers bid less on requests they cannot recognise.",
                missing,
                fix="Check the SDK can read the ID: the AD_ID permission on Android 13+, the ATT prompt on iOS.",
            )
        zeroed = [c for c in calls if c.raw.ifa_state == "zeroed" and not c.raw.tracking_limited]
        if zeroed:
            _add(
                findings,
                "warning",
                "ids",
                "ifa-zeroed",
                f"{_n(len(zeroed), 'ad request')} to {network} sent an all-zero advertising ID without flagging limited "
                "tracking (lmt=1 or an ATT status). The ID is unusable and the request does not say why.",
                zeroed,
                fix="Send lmt=1 (and device.ext.atts on iOS) when the ID is zeroed, or find why the SDK cannot read it.",
            )
        invalid = [c for c in calls if c.raw.ifa_state == "invalid"]
        if invalid:
            _add(
                findings,
                "warning",
                "ids",
                "ifa-invalid",
                f"{_n(len(invalid), 'ad request')} to {network} sent an advertising ID that is not a UUID. "
                "It may be hashed or truncated; buyers cannot match it.",
                invalid,
            )
        conflict = [c for c in calls if c.raw.has_real_ifa and c.raw.lmt == 1]
        if conflict:
            _add(
                findings,
                "error",
                "ids",
                "ifa-with-lmt",
                f"{_n(len(conflict), 'ad request')} to {network} sent a real advertising ID together with lmt=1. "
                "The user limited ad tracking, so the ID must not be used.",
                conflict,
                fix="Zero the ID when limit ad tracking is on.",
            )
        att = [c for c in calls if c.raw.has_real_ifa and c.raw.atts in (0, 1, 2) and c.raw.lmt != 1]
        if att:
            status = {0: "not determined", 1: "restricted", 2: "denied"}[att[0].raw.atts or 0]
            _add(
                findings,
                "error",
                "ids",
                "ifa-with-att-denied",
                f"{_n(len(att), 'ad request')} to {network} sent a real IDFA while the ATT status was {status}. "
                "iOS returns zeros unless the user authorised tracking, so this ID comes from somewhere else.",
                att,
            )
        clear = [c for c in calls if c.raw.has_real_ifa and c.ex.scheme == "http"]
        if clear:
            _add(
                findings,
                "error",
                "ids",
                "ifa-cleartext",
                f"{_n(len(clear), 'ad request')} to {network} sent the advertising ID over plain http. "
                "Anyone on the network path can read it.",
                clear,
                fix="Use the network's https endpoint.",
            )
        coppa = [c for c in calls if c.raw.has_real_ifa and c.raw.coppa == 1]
        if coppa:
            _add(
                findings,
                "error",
                "ids",
                "coppa-with-ifa",
                f"{_n(len(coppa), 'ad request')} to {network} flagged child-directed treatment (coppa=1) and still sent "
                "an advertising ID.",
                coppa,
            )
        ios_bids = [c for c in calls if c.raw.openrtb and c.raw.platform == "ios" and c.raw.atts is None]
        if ios_bids:
            _add(
                findings,
                "info",
                "ids",
                "att-status-missing",
                f"{_n(len(ios_bids), 'iOS bid request')} to {network} did not carry device.ext.atts (the ATT status). "
                "Buyers use it to tell a denied user from a missing ID.",
                ios_bids,
                assumption=True,
            )
    real = Counter(c.raw.ifa.lower() for c in ads if c.raw.ifa_state == "present" and c.raw.ifa)
    if len(real) > 1:
        findings.append(
            Finding(
                severity="warning",
                area="ids",
                code="ifa-inconsistent",
                message=f"{len(real)} different advertising IDs appear in one capture. Either it covers more than one "
                "device or an ID reset, or one SDK sends a different identifier under the same name.",
            )
        )
    lmt = {c.raw.lmt for c in ads if c.raw.lmt is not None}
    if lmt == {0, 1}:
        on = sorted({c.sdk.name for c in ads if c.raw.lmt == 1})
        findings.append(
            Finding(
                severity="warning",
                area="ids",
                code="lmt-conflict",
                message=f"SDKs disagree on limit ad tracking: {', '.join(on)} sent lmt=1 while others sent lmt=0 "
                "for the same device.",
                request=next(c.ex.index for c in ads if c.raw.lmt == 1),
            )
        )
    limited = [c for c in ads if c.raw.tracking_limited and not c.raw.has_real_ifa]
    if limited and len(limited) == len(ads):
        findings.append(
            Finding(
                severity="info",
                area="ids",
                code="tracking-limited",
                message="Every ad request says tracking is limited (LMT on, ATT not authorised, or child-directed), so "
                "no advertising ID is sent. That is correct, and CPMs will be lower than on a device that allows it.",
            )
        )


def _check_consent(ads: list[Call], findings: list[Finding]) -> None:
    gdpr_on = [c for c in ads if c.raw.gdpr == 1]
    for network, calls in _by_network(ads).items():
        no_string = [c for c in calls if c.raw.gdpr == 1 and c.raw.consent_state == "missing"]
        if no_string:
            _add(
                findings,
                "error",
                "consent",
                "consent-string-missing",
                f"{_n(len(no_string), 'ad request')} to {network} said GDPR applies (gdpr=1) but carried no TC string. "
                "Buyers must treat that as no consent, so most will not bid.",
                no_string,
                fix="Pass the CMP's TC string to this SDK (most read IABTCF_TCString from the app's shared storage).",
            )
        silent = [c for c in calls if c.raw.gdpr is None and c.raw.consent_state == "missing"]
        if gdpr_on and silent and len(silent) == len(calls):
            _add(
                findings,
                "warning",
                "consent",
                "consent-not-passed",
                f"{network} got no GDPR signal at all in {_n(len(silent), 'ad request')}, while other SDKs in the same "
                "capture were told gdpr=1.",
                silent,
                fix="Check this SDK's consent API is called, or that it reads the IABTCF_ keys.",
                assumption=True,
            )
        malformed = [c for c in calls if c.raw.consent_state == "malformed"]
        if malformed:
            _add(
                findings,
                "warning",
                "consent",
                "consent-string-malformed",
                f"{_n(len(malformed), 'ad request')} to {network} carried a consent string that is not a TCF v2 string "
                "(it should be base64url and start with 'C').",
                malformed,
            )
        usp = [c for c in calls if c.raw.us_privacy and not US_PRIVACY.match(c.raw.us_privacy)]
        if usp:
            _add(
                findings,
                "warning",
                "consent",
                "us-privacy-malformed",
                f"{_n(len(usp), 'ad request')} to {network} carried a US Privacy string that is not four characters "
                f"like 1YNN (got '{usp[0].raw.us_privacy}').",
                usp,
            )
        gpp = [c for c in calls if c.raw.gpp and not c.raw.gpp_sid]
        if gpp:
            _add(
                findings,
                "warning",
                "consent",
                "gpp-without-sid",
                f"{_n(len(gpp), 'ad request')} to {network} carried a GPP string without gpp_sid, so buyers cannot tell "
                "which section applies.",
                gpp,
            )
    flags = {c.raw.gdpr for c in ads if c.raw.gdpr is not None}
    if flags == {0, 1}:
        off = sorted({c.sdk.name for c in ads if c.raw.gdpr == 0})
        findings.append(
            Finding(
                severity="warning",
                area="consent",
                code="gdpr-conflict",
                message=f"SDKs disagree on whether GDPR applies: {', '.join(off)} sent gdpr=0 while others sent gdpr=1.",
            )
        )
    if ads and not any(c.raw.gdpr is not None or c.raw.us_privacy or c.raw.gpp or c.raw.consent for c in ads):
        findings.append(
            Finding(
                severity="info",
                area="consent",
                code="no-privacy-signals",
                message="No ad request carried a privacy signal (GDPR, US Privacy or GPP). That is fine only where no "
                "consent law applies to the user.",
            )
        )


def _check_bundle(
    calls: list[Call], ads: list[Call], app: AppInfo, expected: str | None, findings: list[Finding]
) -> None:
    for network, group in _by_network(ads).items():
        missing = [c for c in group if c.raw.openrtb and not c.raw.bundle]
        if missing:
            _add(
                findings,
                "error",
                "bundle",
                "bundle-missing",
                f"{_n(len(missing), 'bid request')} to {network} had no app.bundle. Buyers cannot check app-ads.txt "
                "without it and usually drop the request.",
                missing,
            )
        named = [
            c
            for c in group
            if c.raw.openrtb and c.raw.platform == "ios" and c.raw.bundle and not c.raw.bundle.isdigit()
        ]
        if named:
            _add(
                findings,
                "warning",
                "bundle",
                "ios-bundle-not-numeric",
                f"{_n(len(named), 'iOS bid request')} to {network} sent app.bundle '{named[0].raw.bundle}'. OpenRTB asks "
                "for the numeric App Store ID on iOS; buyers match app-ads.txt on it.",
                named,
                fix="Send the App Store ID (the digits after 'id' in the store URL) as app.bundle.",
            )
        stores = [
            c
            for c in group
            if c.raw.bundle
            and c.raw.store_url
            and (m := STORE_ID.search(c.raw.store_url))
            and (m.group(1) or m.group(2)) != c.raw.bundle
        ]
        if stores:
            _add(
                findings,
                "warning",
                "bundle",
                "store-url-mismatch",
                f"{_n(len(stores), 'request')} to {network} sent bundle '{stores[0].raw.bundle}' with a store URL for a "
                f"different app ({stores[0].raw.store_url}).",
                stores,
            )
    with_bundle = [c for c in calls if c.sdk.role in AD_ROLES and c.raw.bundle]
    if expected:
        wrong = [c for c in with_bundle if c.raw.bundle != expected]
        for network, group in _by_network(wrong).items():
            got = sorted({c.raw.bundle or "" for c in group})
            _add(
                findings,
                "error",
                "bundle",
                "bundle-mismatch",
                f"{_n(len(group), 'request')} to {network} sent bundle {', '.join(got)} instead of {expected}. "
                "Revenue is credited to the wrong app, or buyers reject the request as spoofed.",
                group,
                fix="Check the app ID / bundle configured for this network in the app build and in the mediation UI.",
            )
        return
    numeric = {b for b in app.bundles_seen if b.isdigit()}
    named_all = {b for b in app.bundles_seen if not b.isdigit()}
    if len(numeric) > 1 or len(named_all) > 1:
        main = app.bundle
        odd = [
            c for c in with_bundle if c.raw.bundle != main and (c.raw.bundle or "").isdigit() == (main or "").isdigit()
        ]
        for network, group in _by_network(odd).items():
            got = sorted({c.raw.bundle or "" for c in group})
            _add(
                findings,
                "error",
                "bundle",
                "bundle-inconsistent",
                f"{network} was sent bundle {', '.join(got)}, while most requests in this capture say {main}. "
                "One of them is misconfigured.",
                group,
                fix="Pass --bundle with the right ID to see exactly which requests are wrong.",
            )


def _check_delivery(ads: list[Call], sessions: list[Session], findings: list[Finding]) -> None:
    for network, calls in _by_network(ads).items():
        clear = [c for c in calls if c.ex.scheme == "http"]
        if clear:
            _add(
                findings,
                "warning",
                "waterfall",
                "cleartext-request",
                f"{_n(len(clear), 'ad request')} to {network} went over plain http. iOS App Transport Security and "
                "Android's cleartext policy block these by default.",
                clear,
            )
        failed = [c for c in calls if c.out.outcome in ("error", "no response")]
        if failed:
            statuses = sorted({str(c.ex.status or "no response") for c in failed})
            _add(
                findings,
                "warning",
                "waterfall",
                "request-failed",
                f"{_n(len(failed), 'ad request')} to {network} failed ({', '.join(statuses)}).",
                failed,
            )
        slow = [c for c in calls if (c.out.duration_ms or 0) > SLOW_MS]
        if slow:
            worst = max(c.out.duration_ms or 0 for c in slow)
            _add(
                findings,
                "warning",
                "waterfall",
                "slow-response",
                f"{_n(len(slow), 'ad request')} to {network} took more than {SLOW_MS // 1000} s (slowest {worst / 1000:.1f} s). "
                "In a waterfall every network after it waits that long.",
                slow,
                assumption=True,
            )
        low = [
            (c, b)
            for c in calls
            for b in c.out.bids
            if c.out.floor is not None and b.price is not None and b.price < c.out.floor
        ]
        if low:
            c, b = low[0]
            _add(
                findings,
                "info",
                "waterfall",
                "bid-below-floor",
                f"{network} bid {b.price:.2f} under the request's floor of {c.out.floor:.2f} in {_n(len(low), 'bid')}. "
                "The bid cannot win.",
                [c],
            )
    empty = [s for s in sessions if s.result.startswith("No fill")]
    if empty:
        total = "1 ad opportunity" if len(sessions) == 1 else f"{len(sessions)} ad opportunities"
        findings.append(
            Finding(
                severity="warning",
                area="waterfall",
                code="session-no-fill",
                message=f"{len(empty)} of {total} ended with no fill (first: #{empty[0].n}, {empty[0].result.lower()}).",
                request=empty[0].steps[0].request if empty[0].steps else None,
            )
        )


def _verdict(r: Report) -> tuple[str, bool]:
    errors, warnings = r.count("error"), r.count("warning")
    if r.requests and not r.ad_requests:
        first = next((f for f in r.findings if f.code == "no-ad-requests"), None)
        return (first.message if first else "No ad requests found.", False)
    if not r.requests:
        return ("The capture has no requests.", False)
    networks = len([s for s in r.sdks if s.role in AD_ROLES])
    scope = f"{_n(r.ad_requests, 'ad request')} to {_n(networks, 'SDK')}"
    filled = sum(1 for s in r.sessions if s.filled)
    first = r.findings[0] if r.findings else None
    if errors and first:
        return (f"{_n(errors, 'error')}, {_n(warnings, 'warning')} in {scope}. Start here: {first.message}", False)
    if warnings and first:
        return (f"No errors, {_n(warnings, 'warning')} in {scope}. Start here: {first.message}", True)
    opportunities = "ad opportunity" if len(r.sessions) == 1 else "ad opportunities"
    return (f"Looks healthy: {scope}, {filled} of {len(r.sessions)} {opportunities} filled.", True)
