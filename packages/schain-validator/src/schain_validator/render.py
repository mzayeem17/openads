"""Plain-text rendering for the terminal."""

from __future__ import annotations

from schain_validator.models import ChainReport, Finding, SellersReport

_ICON = {"error": "✗", "warning": "!", "info": "·"}


def _first(findings: list[Finding], code: str) -> Finding:
    return next(f for f in findings if f.code == code)


def _findings(findings: list[Finding], counts: dict[str, int] | None, show_info: bool) -> list[str]:
    shown = [f for f in findings if show_info or f.severity != "info"]
    if not shown:
        return []
    n = {s: 0 for s in _ICON}
    for f in findings:
        if counts is None:
            n[f.severity] += 1
        elif f is _first(findings, f.code):
            n[f.severity] += counts.get(f.code, 1)
    out = ["", f"Findings ({n['error']} error, {n['warning']} warning, {n['info']} info):"]
    for f in shown:
        assumed = " (judgement call)" if f.assumption else ""
        more = counts.get(f.code, 1) if counts else 1
        out.append(f"  {_ICON[f.severity]} {f.severity.upper()} {f.code}: {f.message}{assumed}")
        if f.fix:
            out.append(f"      fix: {f.fix}")
        if more > 1 and f is _first(findings, f.code):
            out.append(f"      ({more:,} findings of this kind in total)")
    return out


def render_chain(r: ChainReport, *, show_info: bool = True, diagram: bool = True) -> str:
    out = [r.verdict, ""]
    if r.found_at:
        out.append(f"Chain:   found at {r.found_at}; complete={1 if r.complete else 0}; {len(r.hops)} node(s)")
    if r.ads_txt_target:
        out.append(f"ads.txt: {r.ads_txt_url or r.ads_txt_target}  [{r.ads_txt_status}]")
    if diagram and r.diagram:
        out += ["", r.diagram]
    if r.sellers:
        out += ["", "sellers.json:"]
        for s in r.sellers:
            extra = f"{s.sellers:,} sellers" if s.status == "ok" else (s.error or s.status)
            out.append(f"  {s.exchange:30} {s.status:11} {extra}")
    out += _findings(r.findings, None, show_info)
    if r.serialized:
        out += ["", f"As a URL parameter: schain={r.serialized}"]
    if r.notes:
        out += ["", *[f"Note: {n}" for n in r.notes]]
    return "\n".join(out)


def render_sellers(r: SellersReport, *, show_info: bool = True) -> str:
    out = [r.verdict, "", f"Target: {r.target}"]
    if r.url:
        status = (
            f"  [{r.fetch.status}, {r.fetch.content_type or 'no content-type'}]" if r.fetch and r.fetch.status else ""
        )
        out.append(f"File:   {r.url}{status}")
    if r.sellers:
        types = ", ".join(f"{n:,} {t}" for t, n in r.by_type.items()) or "no valid seller_type"
        out.append(f"Sellers: {r.sellers:,} ({types}); {r.confidential:,} confidential, {r.passthrough:,} passthrough")
    if r.identifiers:
        out.append("Identifiers: " + ", ".join(f"{i['name']}={i['value']}" for i in r.identifiers))
    out += _findings(r.findings, r.counts, show_info)
    if r.notes:
        out += ["", *[f"Note: {n}" for n in r.notes]]
    return "\n".join(out)
