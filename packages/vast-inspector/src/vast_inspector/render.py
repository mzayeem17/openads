"""Plain-text rendering of an Inspection for the terminal."""

from __future__ import annotations

from vast_inspector.models import Inspection

_ICON = {"error": "✗", "warning": "!", "info": "·"}


def _ms(v: float) -> str:
    return f"{v:,.0f} ms"


def render(insp: Inspection, *, show_info: bool = True) -> str:
    out: list[str] = [insp.verdict, ""]
    out.append(f"Input: {insp.input}")
    if insp.device:
        out.append(f"Device: {insp.device}")
    if insp.version:
        out.append(f"VAST/VMAP version: {insp.version}")
    if insp.hops:
        out.append("")
        out.append(f"Wrapper chain ({len(insp.hops)} request(s), slowest path {_ms(insp.total_ms)}):")
        for h in insp.hops:
            pad = "  " * (h.depth + 1)
            status = h.status if h.status is not None else "-"
            what = h.kind + (f" v{h.version}" if h.version else "")
            line = f"{pad}#{h.index} [{status}] {_ms(h.ms)}  {what}  {h.url or '(pasted XML)'}"
            if h.error:
                line += f"  — {h.error}"
            out.append(line)
    if insp.breaks:
        out.append("")
        out.append("Ad breaks (VMAP):")
        for b in insp.breaks:
            out.append(f"  {b.id or '-'} @ {b.time_offset} ({b.break_type}, {b.source})")
    if insp.ads:
        out.append("")
        out.append("Resolved ads:")
        for ra in insp.ads:
            lin = ra.ad.linear
            dur = f"{lin.duration_s:g}s" if lin and lin.duration_s is not None else "no linear"
            seq = f" seq {ra.ad.sequence}" if ra.ad.sequence is not None else ""
            out.append(
                f"  {ra.ad.id or '(no id)'}{seq}: {ra.ad.ad_title or '(no title)'} — {dur}, "
                f"{len(ra.impressions)} impression(s), {len(ra.errors)} error pixel(s)"
            )
    shown = [f for f in insp.findings if show_info or f.severity != "info"]
    if shown:
        out.append("")
        out.append(
            f"Findings ({insp.count('error')} error, {insp.count('warning')} warning, {insp.count('info')} info):"
        )
        for f in shown:
            code = f" [VAST {f.vast_error}]" if f.vast_error else ""
            assumed = " (assumed threshold)" if f.assumption else ""
            out.append(f"  {_ICON[f.severity]} {f.severity.upper()} {f.code}{code}: {f.message}{assumed}")
            if f.where:
                out.append(f"      where: {f.where}")
            if f.fix:
                out.append(f"      fix:   {f.fix}")
    if insp.tracker_calls:
        out.append("")
        out.append("Tracker pixels fired:")
        for c in insp.tracker_calls:
            res = c.error or f"{c.status} in {_ms(c.ms or 0)}"
            out.append(f"  {c.event}: {res}  {c.url}")
    if insp.notes:
        out.append("")
        out.extend(f"Note: {n}" for n in insp.notes)
    return "\n".join(out)
