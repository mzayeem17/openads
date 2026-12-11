"""Plain-text rendering for the terminal."""

from __future__ import annotations

from adstxt_manager.cleanup import Cleanup
from adstxt_manager.diff import Diff
from adstxt_manager.models import Report

_ICON = {"error": "✗", "warning": "!", "info": "·"}


def render_report(r: Report, *, show_info: bool = True, show_lines: bool = False) -> str:
    out = [r.verdict, "", f"Target: {r.target}"]
    if r.url:
        out.append(
            f"File:   {r.url}"
            + (
                f"  [{r.fetch.status}, {r.fetch.content_type or 'no content-type'}]"
                if r.fetch and r.fetch.status
                else ""
            )
        )
    if r.variables:
        # A value can hold a comma itself (MANAGERDOMAIN=acme.example, CA), so values are split by " | ".
        variables = (f"{k}={' | '.join(dict.fromkeys(v))}" for k, v in r.variables.items())
        out.append("Variables: " + "; ".join(variables))
    if r.sellers:
        out.append("")
        out.append("sellers.json:")
        for s in r.sellers:
            extra = f"{s.sellers:,} sellers" if s.status == "ok" else (s.error or s.status)
            out.append(f"  {s.exchange:28} {s.status:11} {extra}")
    if show_lines and r.line_checks:
        out.append("")
        out.append("Lines vs sellers.json:")
        texts = [f"{c.domain}, {c.account_id}, {c.relationship}" for c in r.line_checks]
        width = max(len(t) for t in texts)
        for c, t in zip(r.line_checks, texts, strict=True):
            who = f"{c.seller_type or ''} {c.seller_name or ''} {c.seller_domain or ''}".strip()
            out.append(f"  L{c.line:<4} {t:{width}} → {c.status:15} {who}".rstrip())
    shown = [f for f in r.findings if show_info or f.severity != "info"]
    if shown:
        out.append("")
        out.append(f"Findings ({r.count('error')} error, {r.count('warning')} warning, {r.count('info')} info):")
        for f in shown:
            where = f"L{f.line} " if f.line else ""
            assumed = " (judgement call)" if f.assumption else ""
            out.append(f"  {_ICON[f.severity]} {f.severity.upper()} {where}{f.code}: {f.message}{assumed}")
            if f.fix:
                out.append(f"      fix: {f.fix}")
    if r.notes:
        out.append("")
        out.extend(f"Note: {n}" for n in r.notes)
    return "\n".join(out)


def render_diff(d: Diff) -> str:
    out = [d.verdict]
    for c in d.added:
        out.append(f"  + {c.domain}, {c.account_id}, {c.after}")
    for c in d.removed:
        out.append(f"  - {c.domain}, {c.account_id}, {c.before}")
    for c in d.relationship_changed:
        out.append(f"  ~ {c.domain}, {c.account_id}: {c.before} → {c.after}")
    for c in d.cert_changed:
        out.append(f"  ~ {c.domain}, {c.account_id}: cert {c.before} → {c.after}")
    out += [f"  + {v}" for v in d.variables_added] + [f"  - {v}" for v in d.variables_removed]
    return "\n".join(out)


def render_cleanup(c: Cleanup) -> str:
    out = [c.verdict]
    for s in c.suggestions:
        out.append(f"  {s.action.upper():6} L{s.line:<4} {s.code}: {s.reason}")
        out.append(f"         {s.before.strip()}" + (f"  →  {s.after}" if s.after else ""))
    return "\n".join(out)
