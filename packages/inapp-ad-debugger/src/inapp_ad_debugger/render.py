"""Plain-text report: verdict first, then the evidence."""

from __future__ import annotations

from inapp_ad_debugger.models import AdCall, Report, Session

ICON = {"error": "✗", "warning": "!", "info": "·"}
AREA = {
    "capture": "Capture",
    "ids": "IDs",
    "consent": "Consent",
    "bundle": "Bundle",
    "app-ads": "app-ads.txt",
    "waterfall": "Delivery",
}


def _ms(value: float | None) -> str:
    return "–" if value is None else f"{value:.0f} ms"


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    widths = [max(len(str(r[i])) for r in [head, *rows]) for i in range(len(head))]

    def line(cells: list[str]) -> str:
        return "  " + "  ".join(c.ljust(w) for c, w in zip(cells, widths, strict=True)).rstrip()

    return [line(head), line(["-" * w for w in widths]), *(line(r) for r in rows)]


def _session(s: Session) -> list[str]:
    how = {"waterfall": "waterfall (one after another)", "bidding": "in-app bidding (in parallel)", "single": ""}[
        s.mode
    ]
    title = f"#{s.n}" + (f" at {s.at_ms / 1000:.1f} s" if s.at_ms is not None else "")
    title += f" · {s.mediation}" if s.mediation else " · no mediation call seen"
    out = [f"{title}{' · ' + how if how else ''}", f"  → {s.result}"]
    for st in s.steps:
        price = f" · {st.price:.2f} {st.currency or 'USD'}" if st.price is not None else ""
        outcome = "bid under floor" if st.under_floor else st.outcome
        out.append(
            f"  {st.order}. +{_ms(st.offset_ms)}  {st.network}  [{st.kind}]  {outcome}{price}  "
            f"({_ms(st.duration_ms)}, request {st.request})"
        )
    return out


def _privacy(c: AdCall) -> str:
    s = c.signals
    bits = []
    if s.gdpr is not None:
        bits.append(f"gdpr={s.gdpr}")
    if s.consent_string != "missing":
        bits.append(f"TC string {s.consent_string}")
    if s.us_privacy:
        bits.append(f"usp={s.us_privacy}")
    if s.gpp:
        bits.append("gpp")
    if s.coppa is not None:
        bits.append(f"coppa={s.coppa}")
    return ", ".join(bits) or "–"


def _tracking(c: AdCall) -> str:
    s = c.signals
    bits = [s.ifa or "no ID"]
    if s.lmt is not None:
        bits.append(f"lmt={s.lmt}")
    if s.atts is not None:
        bits.append(f"atts={s.atts}")
    return ", ".join(bits)


def render(r: Report, *, requests: bool = True) -> str:
    out = [r.verdict, ""]
    out.append(
        f"Capture: {r.source} · {r.requests} requests, {r.ad_requests} ad requests"
        + (f" · {r.window_s} s" if r.window_s else "")
    )
    a = r.app
    if r.ad_requests or a.bundle:
        out.append(
            f"App: {a.bundle or 'bundle not seen'} · {a.platform or 'platform unknown'}"
            + (f" · version {a.version}" if a.version else "")
            + (f" · {a.store_url}" if a.store_url else "")
        )
        out.append(f"Device: advertising ID {a.advertising_id} · tracking {a.tracking} · GDPR {a.gdpr}")

    if r.findings:
        out += ["", f"Findings ({r.count('error')} errors, {r.count('warning')} warnings)"]
        for f in r.findings:
            where = f" (request {f.request})" if f.request else ""
            note = " [judgement call]" if f.assumption else ""
            out.append(f"  {ICON[f.severity]} {f.severity.upper()} [{AREA[f.area]}] {f.message}{where}{note}")
            if f.fix:
                out.append(f"      Fix: {f.fix}")

    if r.sdks:
        out += ["", "SDKs and networks"]
        out += _table(
            ["Name", "Role", "Requests", "Ad requests", "Fills", "SDK version", "Hosts"],
            [
                [
                    s.name,
                    s.role,
                    str(s.requests),
                    str(s.ad_requests),
                    str(s.fills),
                    s.version or "–",
                    ", ".join(s.hosts[:3]),
                ]
                for s in r.sdks
            ],
        )

    if r.sessions:
        out += ["", f"Ad opportunities ({len(r.sessions)})"]
        for s in r.sessions:
            out += _session(s)

    ads = [c for c in r.calls if c.kind != "sdk call"]
    if requests and ads:
        out += ["", "Ad requests"]
        out += _table(
            ["#", "Network", "Kind", "Bundle", "Advertising ID", "Privacy", "Result"],
            [
                [
                    str(c.request),
                    c.network,
                    c.kind + ("" if c.secure else " (http)"),
                    c.signals.bundle or "–",
                    _tracking(c),
                    _privacy(c),
                    c.outcome
                    + "".join(
                        f" {b.price:.2f} {b.currency or 'USD'}" + (f" ({', '.join(b.adomain)})" if b.adomain else "")
                        for b in c.bids
                        if b.price is not None
                    )
                    + (f" (nbr {c.no_bid_reason})" if c.no_bid_reason is not None else ""),
                ]
                for c in ads
            ],
        )

    if r.app_ads:
        p = r.app_ads
        out += ["", "app-ads.txt", f"  {p.verdict}"]
        if p.developer_url:
            out.append(f"  Store listing → developer site {p.developer_url}")
        if p.url:
            out.append(f"  File: {p.url} ({p.records} lines)")
        if p.listed:
            out.append(f"  In the file: {', '.join(p.listed)}")
        if p.not_listed:
            out.append(f"  Not in the file: {', '.join(p.not_listed)}")

    if r.notes:
        out += ["", *(f"Note: {n}" for n in r.notes)]
    return "\n".join(out)
