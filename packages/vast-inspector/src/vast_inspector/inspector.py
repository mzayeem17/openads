"""Inspect a VAST / VMAP tag end to end and lead with a verdict."""

from __future__ import annotations

import time
from collections.abc import Callable
from urllib.parse import parse_qsl, urlsplit

import httpx

from vast_inspector.chain import ChainFollower, ChainResult
from vast_inspector.ctv import CtvOptions, check_ctv
from vast_inspector.devices import DEVICES, emulate
from vast_inspector.fetch import DEFAULT_TIMEOUT, Fetcher
from vast_inspector.macros import ALIAS_TO_IAB, check_macros, fill_macros, find_macros, norm
from vast_inspector.models import SEVERITY_ORDER, Finding, Inspection, TrackerCall
from vast_inspector.trackers import check_trackers, fire_trackers

_BROKEN = (
    "timeout",
    "fetch-failed",
    "http-error",
    "xml-parse",
    "wrapper-loop",
    "wrapper-limit",
    "missing-vastadtaguri",
    "bad-vastadtaguri",
)
_APP_SIGNALS = {"IFA", "APPBUNDLE", "IFATYPE"}


def inspect_xml(xml: str | bytes, **kw: object) -> Inspection:
    """Inspect pasted VAST / VMAP XML (wrappers in it are still followed over the network)."""
    return _run(xml_input=xml, label="pasted XML", **kw)  # type: ignore[arg-type]


def inspect_tag(
    tag: str,
    *,
    device: str | None = None,
    ssai: bool = False,
    ctv: bool | None = None,
    break_seconds: float | None = None,
    max_ads: int | None = None,
    fire: bool = False,
    max_wrappers: int = 5,
    timeout: float = DEFAULT_TIMEOUT,
    ifa: str | None = None,
    ip: str | None = None,
    bundle: str | None = None,
    lmt: bool = False,
    legacy_ifa_type: bool = False,
    allow_private: bool = False,
    client: httpx.Client | None = None,
    clock: Callable[[], float] | None = None,
) -> Inspection:
    """Inspect a tag: a URL, raw XML, `demo:<scenario>` or `springserve:<demand tag id>`."""
    kw: dict[str, object] = dict(
        device=device,
        ssai=ssai,
        ctv=ctv,
        break_seconds=break_seconds,
        max_ads=max_ads,
        fire=fire,
        max_wrappers=max_wrappers,
        timeout=timeout,
        ifa=ifa,
        ip=ip,
        bundle=bundle,
        lmt=lmt,
        legacy_ifa_type=legacy_ifa_type,
        allow_private=allow_private,
        client=client,
        clock=clock,
    )
    text = tag.strip()
    notes: list[str] = []
    if text.startswith("<"):
        return _run(xml_input=text, label="pasted XML", **kw)  # type: ignore[arg-type]
    if text.lower().startswith("demo:"):
        from vast_inspector import demo

        try:
            url = demo.resolve(text)
        except ValueError as exc:
            return _failed(text, str(exc))
        if client is None:
            demo_http, demo_clock = demo.demo_client()
            kw["client"], kw["clock"] = demo_http, demo_clock
        notes.append("Demo mode: synthetic responses from fictional *.example hosts; latency is simulated.")
        return _run(url=url, label=text, notes=notes, **kw)  # type: ignore[arg-type]
    if text.lower().startswith(("springserve:", "ss:")):
        from vast_inspector.springserve import SpringServeError, demand_tag_url

        try:
            info = demand_tag_url(text.split(":", 1)[1].strip())
        except SpringServeError as exc:
            return _failed(text, str(exc))
        notes.append(
            f"SpringServe demand tag {info['id']} ({info.get('name') or 'unnamed'}): inspecting its vast_endpoint_url."
        )
        return _run(url=str(info["vast_url"]), label=text, notes=notes, **kw)  # type: ignore[arg-type]
    if text.startswith("//"):
        text = "https:" + text
    if text.lower().startswith(("http://", "https://")):
        return _run(url=text, label=text, **kw)  # type: ignore[arg-type]
    return _failed(text[:80], "Paste a VAST/VMAP URL, the XML itself, demo:<scenario> or springserve:<id>.")


def _failed(label: str, why: str) -> Inspection:
    return Inspection(
        verdict=f"Could not inspect: {why}",
        ok=False,
        input=label,
        findings=[Finding(severity="error", code="bad-input", message=why)],
    )


def _run(
    *,
    label: str,
    url: str | None = None,
    xml_input: str | bytes | None = None,
    notes: list[str] | None = None,
    device: str | None = None,
    ssai: bool = False,
    ctv: bool | None = None,
    break_seconds: float | None = None,
    max_ads: int | None = None,
    fire: bool = False,
    max_wrappers: int = 5,
    timeout: float = DEFAULT_TIMEOUT,
    ifa: str | None = None,
    ip: str | None = None,
    bundle: str | None = None,
    lmt: bool = False,
    legacy_ifa_type: bool = False,
    allow_private: bool = False,
    client: httpx.Client | None = None,
    clock: Callable[[], float] | None = None,
) -> Inspection:
    notes = list(notes or [])
    findings: list[Finding] = []
    headers: dict[str, str] = {}
    if device is not None and device not in DEVICES:
        return _failed(label, f"Unknown device {device!r}; choose one of {', '.join(DEVICES)}.")

    app_like = False
    request_findings: list[Finding] = []
    if url is not None:
        platform = DEVICES[device].platform if device else None
        raw_findings = check_macros(url, platform)["findings"]
        for raw in raw_findings if isinstance(raw_findings, list) else []:
            fnd = Finding.model_validate(raw)
            fnd.where = f"request {fnd.where}" if fnd.where else "request"
            request_findings.append(fnd)
        keys = {ALIAS_TO_IAB.get(norm(k)) for k, _ in parse_qsl(urlsplit(url).query, keep_blank_values=True)}
        app_like = bool(keys & _APP_SIGNALS)
        if device:
            req = emulate(
                url,
                device,
                ssai=ssai,
                ifa=ifa,
                ip=ip,
                bundle=bundle,
                lmt=lmt,
                legacy_ifa_type=legacy_ifa_type,
            )
            url, headers = req.url, req.headers
            notes.append(f"Sent as {req.device.name} ({req.mode} mode).")
            notes += [f"Assumption: {a}" for a in req.assumptions]
        else:
            url = fill_macros(url, {})
            left = find_macros(url)
            if left:
                findings.append(
                    Finding(
                        severity="info",
                        code="macros-left",
                        where="request",
                        message=f"Sent with {len(left)} macro(s) unreplaced ({', '.join(n for _, n in left[:5])}); "
                        "the ad server sees placeholders, so expect no fill.",
                        fix="Emulate a device (--device roku|firetv|androidtv) to fill them.",
                    )
                )
    if ctv is None:
        ctv = bool(device or ssai or break_seconds or max_ads or app_like)
        if ctv:
            notes.append("CTV / SSAI checks on (device, pod or app signals present). Use ctv=False to skip.")
    # Missing device signals only matter for app / CTV requests; a web tag has no IFA or bundle.
    findings += [f for f in request_findings if ctv or not f.code.startswith("missing-")]

    calls: list[TrackerCall] = []
    fetcher = Fetcher(
        client, timeout=timeout, headers=headers, clock=clock or time.perf_counter, allow_private=allow_private
    )
    try:
        follower = ChainFollower(fetcher, max_wrappers=max_wrappers)
        chain = follower.from_url(url) if url is not None else follower.from_xml(xml_input or b"")
        if chain.ads:  # partial no-fill (one VMAP break, one pod slot) is normal when others filled
            for f in chain.findings:
                if f.code == "no-ad-after-wrapper":
                    f.severity = "warning"
                    f.message += " Other ads in this response did fill."
        findings += chain.findings
        if ctv:
            findings += check_ctv(chain.ads, CtvOptions(break_seconds=break_seconds, max_ads=max_ads, ssai=True))
        findings += check_trackers(chain.ads)
        if fire:
            calls, fired = fire_trackers(chain.ads, fetcher)
            findings += fired
            notes.append("Trackers were fired for real: the ad server may have counted an impression.")
    finally:
        fetcher.close()

    findings.sort(key=lambda f: SEVERITY_ORDER[f.severity])
    insp = Inspection(
        verdict="",
        ok=False,
        input=label,
        version=chain.root_version,
        device=device,
        hops=chain.hops,
        total_ms=chain.longest_ms,
        ads=chain.ads,
        breaks=chain.breaks,
        findings=findings,
        tracker_calls=calls,
        notes=notes,
    )
    insp.verdict, insp.ok = _verdict(insp, chain)
    return insp


def _verdict(insp: Inspection, chain: ChainResult) -> tuple[str, bool]:
    errors = [f for f in insp.findings if f.severity == "error"]
    warnings = [f for f in insp.findings if f.severity == "warning"]
    n_ads = len(insp.ads)
    fetched = [h for h in insp.hops if h.url]
    path = f"{len(fetched)} request(s), {insp.total_ms:,.0f} ms on the slowest path" if fetched else "pasted XML"
    durations = [a.ad.linear.duration_s for a in insp.ads if a.ad.linear and a.ad.linear.duration_s]
    ads_txt = f"{n_ads} InLine ad(s)" + (f", {sum(durations):g} s of video" if durations else "") if n_ads else "no ad"
    tail = f" Chain: {path} → {ads_txt}."
    if chain.vmap:
        tail = f" VMAP with {len(insp.breaks)} break(s): {path} → {ads_txt}."

    def err_text(f: Finding) -> str:
        return f.message + (f" [VAST {f.vast_error}]" if f.vast_error else "")

    if not n_ads:
        broken = next((f for f in errors if f.code in _BROKEN), None)
        if broken:
            return f"Broken: {err_text(broken)}" + tail, False
        nofill = next((f for f in insp.findings if f.code in ("no-ad-after-wrapper", "no-ad")), None)
        if nofill:
            return f"No ad: {err_text(nofill)}" + tail, False
        if errors:
            return f"Will fail: {err_text(errors[0])}" + tail, False
        return "No ad returned." + tail, False
    if errors:
        more = f" (+{len(errors) - 1} more error(s))" if len(errors) > 1 else ""
        return f"Will likely fail: {err_text(errors[0])}{more}" + tail, False
    if warnings:
        return (
            f"Plays, with {len(warnings)} warning(s). Top one: {warnings[0].message}" + tail,
            True,
        )
    return "Looks good: no errors or warnings." + tail, True
