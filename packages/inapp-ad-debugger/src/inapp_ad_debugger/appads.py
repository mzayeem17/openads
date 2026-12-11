"""app-ads.txt for the app in the capture: find it through the store listing, then compare it with what the
capture shows. The fetching and parsing is adstxt-manager's."""

from __future__ import annotations

from typing import TYPE_CHECKING

from adstxt_manager.check import Context as AdsContext
from adstxt_manager.check import check as check_ads_txt
from adstxt_manager.domains import root_domain

from inapp_ad_debugger.models import AppAdsCheck, AppInfo, Finding

if TYPE_CHECKING:
    from inapp_ad_debugger.inspect import Call

AD_ROLES = ("mediation", "network", "exchange")


def store_url(bundle: str | None, platform: str | None = None) -> str | None:
    """The public store listing for a bundle: numeric IDs are App Store, package names are Google Play."""
    if not bundle:
        return None
    bundle = bundle.strip()
    if bundle[:2].lower() == "id" and bundle[2:].isdigit():
        bundle = bundle[2:]
    if bundle.isdigit():
        return f"https://apps.apple.com/app/id{bundle}"
    if platform == "ios":
        return None  # an iOS bundle ID does not lead to a listing; the numeric App Store ID does
    return f"https://play.google.com/store/apps/details?id={bundle}"


def pick_target(app_ads: str | None, app: AppInfo) -> str | None:
    """What to hand to adstxt-manager. `auto` goes through the store listing."""
    if not app_ads:
        return None
    value = app_ads.strip()
    if value.lower() != "auto":
        return value
    listing = app.store_url or store_url(app.bundle, app.platform)
    return f"store:{listing}" if listing else None


def check_app_ads(
    target: str, calls: list[Call], *, ctx: AdsContext | None = None
) -> tuple[AppAdsCheck, list[Finding]]:
    findings: list[Finding] = []
    own = ctx is None
    context = ctx or AdsContext.create(cache_dir=None)
    try:
        # sellers=False: this tool checks who is in the file, not each line against sellers.json.
        report = check_ads_txt(target, app=True, sellers=False, ctx=context)
    finally:
        if own:
            context.close()
    doc = report.file
    result = AppAdsCheck(
        target=target,
        verdict=report.verdict,
        ok=report.ok,
        url=report.url,
        developer_url=next(
            (n.split("developer URL ", 1)[1].split(",")[0].rstrip(".") for n in report.notes if "developer URL " in n),
            None,
        ),
        records=report.records,
        file_errors=report.count("error"),
    )
    if doc is None and target.lower().startswith("store:") and result.developer_url is None:
        # The store listing did not lead anywhere, which says nothing about the file itself.
        findings.append(
            Finding(
                severity="warning",
                area="app-ads",
                code="app-ads-not-located",
                message=f"app-ads.txt was not checked, because the store listing did not give a developer website: {report.verdict}",
                fix="Pass the developer website yourself (--app-ads https://your-site.example).",
            )
        )
        return result, findings
    if doc is None or not doc.records:
        findings.append(
            Finding(
                severity="error",
                area="app-ads",
                code="app-ads-not-found",
                message=f"app-ads.txt could not be read for this app: {report.verdict}",
                fix="Publish app-ads.txt on the developer website named in the store listing. Without it, buyers that "
                "enforce app-ads.txt do not bid.",
            )
        )
        return result, findings
    if result.file_errors:
        findings.append(
            Finding(
                severity="warning",
                area="app-ads",
                code="app-ads-file-errors",
                message=f"The app-ads.txt file has {result.file_errors} error{'s' if result.file_errors != 1 else ''} "
                f"of its own: {report.verdict}",
                fix="Run adstxt-manager on it for the line-by-line list.",
            )
        )

    domains = {root_domain(r.domain) or r.domain.lower() for r in doc.real_records}
    pairs = {(root_domain(r.domain) or r.domain.lower(), r.account_id) for r in doc.real_records}
    seen: dict[str, str | None] = {}
    for c in calls:
        if c.is_ad:
            seen.setdefault(c.sdk.name, c.sdk.ads_txt_domain)
    for name, domain in seen.items():
        if not domain:
            continue
        if (root_domain(domain) or domain) in domains:
            result.listed.append(name)
        else:
            result.not_listed.append(name)
            findings.append(
                Finding(
                    severity="warning",
                    area="app-ads",
                    code="network-not-in-app-ads",
                    network=name,
                    message=f"{name} is called by the app, but app-ads.txt has no line for {domain}. Buyers that "
                    "enforce app-ads.txt will not buy this inventory through it.",
                    fix=f"Ask {name} for your app-ads.txt lines and add them.",
                    assumption=True,
                )
            )

    reported: set[tuple[str, str]] = set()
    for c in calls:
        if not c.is_ad:
            continue
        for asi, sid in c.raw.schain:
            key = (root_domain(asi) or asi, sid)
            if key not in pairs and key not in reported:
                reported.add(key)
                findings.append(
                    Finding(
                        severity="error",
                        area="app-ads",
                        code="seller-not-in-app-ads",
                        network=c.sdk.name,
                        request=c.ex.index,
                        message=f"The supply chain in a bid request to {c.sdk.name} names seller {sid} on {asi}, but "
                        f"app-ads.txt has no line '{asi}, {sid}'. Buyers treat the request as unauthorised.",
                        fix=f"Add '{asi}, {sid}, DIRECT' (or RESELLER) to app-ads.txt, or fix the seller ID in the SDK setup.",
                    )
                )
        domain = c.sdk.ads_txt_domain
        for pub in c.raw.publisher_ids if domain else []:
            key = (root_domain(domain or "") or domain or "", pub)
            if key[0] in domains and key not in pairs and key not in reported:
                reported.add(key)
                findings.append(
                    Finding(
                        severity="warning",
                        area="app-ads",
                        code="publisher-id-not-in-app-ads",
                        network=c.sdk.name,
                        request=c.ex.index,
                        message=f"A bid request to {c.sdk.name} carries publisher ID {pub}, but the app-ads.txt lines "
                        f"for {domain} list other account IDs.",
                        fix="Check the account ID configured in the SDK against the one in app-ads.txt.",
                        assumption=True,
                    )
                )
    return result, findings
