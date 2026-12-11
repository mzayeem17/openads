"""The supply path as a picture: publisher → SSP → reseller → buyer, as text, Mermaid or SVG."""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

from schain_validator.models import ChainReport, Hop

_MARK = {"ok": "✓", "warning": "!", "error": "✗"}
_COLOUR = {"ok": "#1a7f37", "warning": "#9a6700", "error": "#cf222e"}
_FILL = {"ok": "#dafbe1", "warning": "#fff8c5", "error": "#ffebe9"}


@dataclass
class Box:
    title: str
    sub: str
    status: str = "ok"
    dashed: bool = False


def boxes(report: ChainReport) -> list[Box]:
    """Publisher, then one box per advertising system, then the buyer."""
    if not report.hops:
        return []
    first = report.hops[0]
    if report.complete:
        name = first.seller_name if first.seller == "found" and first.seller_type != "INTERMEDIARY" else None
        domain = report.publisher or (first.seller_domain if name else None)
        out = [Box(name or domain or "Publisher", f"Publisher · {domain}" if name and domain else "Publisher")]
    else:
        out = [Box("Unknown upstream", "complete=0: earlier hops are not listed", "warning", dashed=True)]
    for i, hop in enumerate(report.hops):
        nxt = report.hops[i + 1] if i + 1 < len(report.hops) else None
        name = nxt.seller_name if nxt and nxt.seller == "found" else None
        kind = "SSP / exchange" if i == 0 else "Reseller"
        out.append(Box(hop.asi or "?", f"{kind} · {name}" if name else kind))
    out.append(Box("Buyer", "DSP"))
    return out


def edge_label(hop: Hop) -> list[str]:
    seller = {
        "found": hop.seller_type or "seller type missing",
        "confidential": f"{hop.seller_type or ''} confidential".strip(),
        "not-found": "not in sellers.json",
        "unknown": {"skipped": "sellers.json not checked", "ok": "not looked up"}.get(
            hop.sellers_json, f"sellers.json {hop.sellers_json}"
        ),
    }[hop.seller]
    out = [f"sid {hop.sid or '?'}", seller]
    if hop.ads_txt != "skipped":
        out.append("not in ads.txt" if hop.ads_txt == "not-listed" else f"ads.txt {hop.ads_txt}")
    if hop.hp != 1:
        out.append(f"hp={hop.hp}")
    return out


def text_diagram(report: ChainReport) -> str:
    bs = boxes(report)
    if not bs:
        return ""
    lines: list[str] = []
    for i, b in enumerate(bs):
        lines.append(f"[ {b.title} ]  {b.sub}")
        if i < len(report.hops):
            hop = report.hops[i]
            lines.append(f"   │  {_MARK[hop.status]} node {hop.node}: {' · '.join(edge_label(hop))}")
            lines.append("   ▼")
        elif i < len(bs) - 1:
            lines.append("   │  bid request")
            lines.append("   ▼")
    return "\n".join(lines)


def _q(text: str) -> str:
    return text.replace('"', "'").replace("\n", " ")


def mermaid(report: ChainReport) -> str:
    bs = boxes(report)
    if not bs:
        return ""
    out = ["flowchart LR"]
    for i, b in enumerate(bs):
        out.append(f'    n{i}["{_q(b.title)}<br/><small>{_q(b.sub)}</small>"]')
    styles: list[str] = []
    for i in range(len(bs) - 1):
        if i < len(report.hops):
            hop = report.hops[i]
            out.append(f'    n{i} -->|"{_MARK[hop.status]} {_q("<br/>".join(edge_label(hop)))}"| n{i + 1}')
            styles.append(f"    linkStyle {i} stroke:{_COLOUR[hop.status]},stroke-width:2px")
        else:
            out.append(f'    n{i} -->|"bid request"| n{i + 1}')
    if bs[0].dashed:
        out.append("    style n0 stroke-dasharray: 5 5")
    return "\n".join(out + styles)


def svg(report: ChainReport) -> str:
    """A standalone SVG: boxes left to right, one arrow per node, coloured by its status."""
    bs = boxes(report)
    if not bs:
        return ""
    bw, bh, gap, pad, top = 236, 64, 150, 24, 56
    width = pad * 2 + len(bs) * bw + (len(bs) - 1) * gap
    height = top + bh + 110
    font = "font-family='-apple-system,Segoe UI,Helvetica,Arial,sans-serif'"
    o = [
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {width} {height}' width='{width}' height='{height}' "
        f"role='img' aria-label='Supply path'>",
        "<defs>"
        + "".join(
            f"<marker id='a-{k}' viewBox='0 0 10 10' refX='9' refY='5' markerWidth='7' markerHeight='7' "
            f"orient='auto'><path d='M0 0L10 5L0 10z' fill='{c}'/></marker>"
            for k, c in {**_COLOUR, "none": "#57606a"}.items()
        )
        + "</defs>",
        f"<rect width='{width}' height='{height}' fill='#ffffff'/>",
        f"<text x='{pad}' y='30' {font} font-size='15' font-weight='600' fill='#1f2328'>"
        f"Supply path · {'complete' if report.complete else 'incomplete'} · {len(report.hops)} "
        f"hop{'s' if len(report.hops) != 1 else ''}</text>",
    ]
    for i, b in enumerate(bs):
        x = pad + i * (bw + gap)
        dash = " stroke-dasharray='6 4'" if b.dashed else ""
        o.append(
            f"<rect x='{x}' y='{top}' width='{bw}' height='{bh}' rx='8' fill='#f6f8fa' stroke='#57606a'{dash}/>"
            f"<text x='{x + bw / 2}' y='{top + 27}' text-anchor='middle' {font} font-size='13' font-weight='600' "
            f"fill='#1f2328'>{escape(_clip(b.title, 30))}</text>"
            f"<text x='{x + bw / 2}' y='{top + 46}' text-anchor='middle' {font} font-size='11' fill='#57606a'>"
            f"{escape(_clip(b.sub, 38))}</text>"
        )
        if i == len(bs) - 1:
            break
        x1, x2, y = x + bw + 4, x + bw + gap - 4, top + bh / 2
        hop = report.hops[i] if i < len(report.hops) else None
        key = hop.status if hop else "none"
        colour = _COLOUR.get(key, "#57606a")
        o.append(
            f"<line x1='{x1}' y1='{y}' x2='{x2}' y2='{y}' stroke='{colour}' stroke-width='2' "
            f"marker-end='url(#a-{key})'/>"
        )
        mid = (x1 + x2) / 2
        if hop is None:
            o.append(
                f"<text x='{mid}' y='{y - 8}' text-anchor='middle' {font} font-size='11' "
                "fill='#57606a'>bid request</text>"
            )
            continue
        o.append(
            f"<circle cx='{mid}' cy='{y}' r='10' fill='{_FILL[key]}' stroke='{colour}'/>"
            f"<text x='{mid}' y='{y + 4}' text-anchor='middle' {font} font-size='12' font-weight='700' "
            f"fill='{colour}'>{_MARK[key]}</text>"
            f"<text x='{mid}' y='{y - 18}' text-anchor='middle' {font} font-size='11' "
            f"fill='#57606a'>node {hop.node}</text>"
        )
        for j, line in enumerate(edge_label(hop)):
            o.append(
                f"<text x='{mid}' y='{top + bh + 22 + j * 16}' text-anchor='middle' {font} font-size='11' "
                f"fill='{colour if j else '#1f2328'}'>{escape(_clip(line, 28))}</text>"
            )
    o.append("</svg>")
    return "\n".join(o)


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def render_diagram(report: ChainReport, kind: str) -> str | None:
    if kind == "none":
        return None
    out = {"text": text_diagram, "mermaid": mermaid, "svg": svg}.get(kind, text_diagram)(report)
    return out or None
