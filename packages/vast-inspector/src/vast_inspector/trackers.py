"""Tracker checks: impression, quartile and error pixels present, well-formed, and (opt-in) firing.

Firing calls the real pixels, which can count an impression or event on the ad server. It is
therefore off by default, and error pixels are never fired.
"""

from __future__ import annotations

from collections import Counter

from vast_inspector.fetch import Fetcher
from vast_inspector.macros import fill_macros
from vast_inspector.models import Finding, ResolvedAd, TrackerCall
from vast_inspector.rules import is_http_url

QUARTILES = ("start", "firstQuartile", "midpoint", "thirdQuartile", "complete")
MAX_FIRES = 30


def check_trackers(ads: list[ResolvedAd]) -> list[Finding]:
    out: list[Finding] = []
    for ra in ads:
        where = f"hop {ra.hop} Ad {ra.ad.id or ''}".strip()

        def f(sev: str, code: str, msg: str, fix: str | None = None, _w: str = where) -> None:
            out.append(Finding(severity=sev, code=code, message=msg, fix=fix, where=_w))

        if not ra.impressions:
            f(
                "error",
                "no-impression-tracker",
                "No impression URL anywhere in the chain: nobody can count this ad.",
                "Add <Impression> to the InLine (and each wrapper).",
            )
        if not ra.errors:
            f(
                "warning",
                "no-error-tracker",
                "No <Error> URL anywhere in the chain: partners never learn why the ad fails.",
                "Add <Error> with the [ERRORCODE] macro.",
            )
        elif not any("[ERRORCODE]" in u.upper() for u in ra.errors):
            f(
                "info",
                "error-without-code",
                "Error URLs do not carry [ERRORCODE], so failures arrive without a reason.",
            )
        if ra.ad.linear is not None:
            events = {t.event for t in ra.tracking if t.url}
            missing = [q for q in QUARTILES if q not in events]
            if missing:
                f(
                    "warning",
                    "missing-quartiles",
                    f"No tracking for {', '.join(missing)}: completion and quartile reporting will be incomplete.",
                    "Add the missing <Tracking event=…> URLs.",
                )
        urls = ra.impressions + ra.errors + [t.url for t in ra.tracking] + ra.click_tracking
        bad = [u for u in urls if u and not is_http_url(u) and not u.startswith("//")]
        if bad:
            f(
                "warning",
                "bad-tracker-url",
                f"{len(bad)} tracker URL(s) are not absolute http(s): {bad[0][:80]!r}",
            )
        insecure = [u for u in urls if u.lower().startswith("http://")]
        if insecure:
            f(
                "warning",
                "insecure-tracker",
                f"{len(insecure)} tracker URL(s) use http://; HTTPS pages and many apps block them.",
                "Serve every pixel over https://.",
            )
        dup = [u for u, n in Counter(ra.impressions).items() if n > 1]
        if dup:
            f(
                "info",
                "duplicate-impression",
                f"The same impression URL appears {Counter(ra.impressions)[dup[0]]}× "
                "(it will be counted that many times).",
            )
    return out


def fire_trackers(ads: list[ResolvedAd], fetcher: Fetcher) -> tuple[list[TrackerCall], list[Finding]]:
    """Call impression and quartile pixels (never error pixels) and time each."""
    calls: list[TrackerCall] = []
    findings: list[Finding] = []
    seen: set[str] = set()
    for ra in ads:
        targets = [("impression", u) for u in ra.impressions] + [
            (t.event, t.url) for t in ra.tracking if t.event in ("creativeView", *QUARTILES)
        ]
        for event, url in targets:
            if not url or url in seen or len(calls) >= MAX_FIRES:
                continue
            seen.add(url)
            filled = fill_macros(url, {})
            res = fetcher.get(filled)
            call = TrackerCall(event=event, url=filled, status=res.status, ms=res.ms, error=res.error)
            calls.append(call)
            if res.error or (res.status is not None and res.status >= 400):
                findings.append(
                    Finding(
                        severity="warning",
                        code="tracker-failed",
                        where=f"hop {ra.hop}",
                        message=f"{event} pixel failed ({res.error or f'HTTP {res.status}'}): {filled[:100]}",
                        fix="The partner will under-count this event; send them the URL and the response.",
                    )
                )
    return calls, findings
