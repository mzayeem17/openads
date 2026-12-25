"""Cleanup suggestions: duplicates, malformed lines, conflicts, unknown sellers, dead exchanges, unused resellers."""

from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field

from adstxt_manager.domains import is_domain
from adstxt_manager.models import AdsTxt, LineCheck, SellersInfo
from adstxt_manager.parse import _TAG_ID, _TYPOS, _VARIABLE, parse_ads_txt
from adstxt_manager.sellers import tag_id

_RELATIONSHIP = re.compile(r"^([^,]*,[^,]*,\s*)[^\s,;#]+")  # field #3 only: the same word may be in the domain
Action = Literal["remove", "fix", "review"]
_RANK = {"review": 0, "fix": 1, "remove": 2}


class Suggestion(BaseModel):
    action: Action
    line: int
    reason: str
    before: str
    after: str | None = None
    code: str


class Cleanup(BaseModel):
    verdict: str
    suggestions: list[Suggestion] = Field(default_factory=list)
    cleaned: str = Field(description="The file with every remove/fix applied; review items are kept as they are")
    removed: int = 0
    fixed: int = 0
    review: int = 0


def read_usage(text: str) -> dict[tuple[str, str], float]:
    """Usage export: CSV with domain, account_id and an optional numeric column (impressions or revenue).

    A header row is optional. Lines with no number count as used (1.0).
    """
    usage: dict[tuple[str, str], float] = defaultdict(float)
    for row in csv.reader(io.StringIO(text)):
        cells = [c.strip() for c in row]
        if len(cells) < 2 or not cells[0] or cells[0].startswith("#") or cells[0].lower() in ("domain", "exchange"):
            continue
        value = 1.0
        if len(cells) > 2 and cells[2]:
            try:
                value = float(cells[2].replace(",", ""))
            except ValueError:
                value = 1.0
        usage[(cells[0].lower(), cells[1])] += value
    return dict(usage)


def suggest_cleanup(
    doc: AdsTxt,
    raw_text: str,
    *,
    line_checks: list[LineCheck] | None = None,
    sellers: list[SellersInfo] | None = None,
    usage: dict[tuple[str, str], float] | None = None,
) -> Cleanup:
    """Suggest changes. Only provable problems are 'remove' or 'fix'; judgement calls are 'review'."""
    lines = re.split(r"\r\n|\r|\n", raw_text.lstrip("﻿"))
    if lines and lines[-1] == "":
        lines.pop()
    sug: dict[int, Suggestion] = {}

    def add(s: Suggestion) -> None:
        if s.line not in sug or _RANK[s.action] > _RANK[sug[s.line].action]:
            sug[s.line] = s

    valid_lines = {r.line for r in doc.records} | {v.line for v in doc.variables}
    variable_lines = {v.line for v in doc.variables}
    by_line = {r.line: r for r in doc.records}
    keys: set[object] = {(r.key, r.relationship) for r in doc.records}
    tags = {s.exchange: t for s in (sellers or []) if (t := tag_id(s))}
    for f in doc.findings:
        if f.line is None:
            continue
        if f.line in variable_lines and f.severity == "error":
            add(
                Suggestion(
                    action="review",
                    line=f.line,
                    code=f.code,
                    before=lines[f.line - 1],
                    reason=f"{f.message} Crawlers may ignore this variable.",
                )
            )
            continue
        if f.code == "bad-cert-id" and f.line in by_line:
            rec = by_line[f.line]
            tag = tags.get(rec.domain)
            after = ", ".join([rec.domain, rec.account_id, rec.relationship, *([tag] if tag else [])])
            add(
                Suggestion(
                    action="fix",
                    line=f.line,
                    code=f.code,
                    before=rec.raw,
                    after=after,
                    reason=f"{f.message} "
                    + (f"Using the TAG-ID {tag} from {rec.domain}'s sellers.json." if tag else "Dropped field #4."),
                )
            )
            continue
        if f.line in valid_lines or f.line in sug:  # a line can have several faults; repair it once
            continue
        raw = lines[f.line - 1] if f.line <= len(lines) else ""
        repaired = _try_fix(raw)
        twin = repaired and _parse_line(repaired)
        if twin and twin in keys:
            add(
                Suggestion(
                    action="remove",
                    line=f.line,
                    code=f.code,
                    before=raw,
                    reason=f"{f.message} Once corrected it only repeats another line.",
                )
            )
        elif repaired:
            keys.add(twin)
            add(
                Suggestion(
                    action="fix",
                    line=f.line,
                    code=f.code,
                    before=raw,
                    after=repaired,
                    reason=f"{f.message} Normalised to a valid line.",
                )
            )
        else:
            add(
                Suggestion(
                    action="remove",
                    line=f.line,
                    code=f.code,
                    before=raw,
                    reason=f"{f.message} Crawlers ignore malformed lines.",
                )
            )

    seen: dict[tuple[str, str, str], int] = {}
    for r in doc.records:
        k = (r.domain, r.account_id, r.relationship)
        if k in seen:
            add(
                Suggestion(
                    action="remove",
                    line=r.line,
                    code="duplicate-line",
                    before=r.raw,
                    reason=f"Duplicate of line {seen[k]}.",
                )
            )
        else:
            seen[k] = r.line

    placeholders = [r for r in doc.records if r.is_placeholder]
    if placeholders and doc.real_records:
        for r in placeholders:
            add(
                Suggestion(
                    action="remove",
                    line=r.line,
                    code="placeholder-with-records",
                    before=r.raw,
                    reason="Placeholder record in a file that authorises real sellers.",
                )
            )

    dead = {s.exchange for s in (sellers or []) if s.status == "unreachable"}
    for c in line_checks or []:
        found = by_line.get(c.line)
        if found is None:
            continue
        rec = found
        if c.status == "mismatch" and c.seller_type in ("PUBLISHER", "INTERMEDIARY"):
            want = "DIRECT" if c.seller_type == "PUBLISHER" else "RESELLER"
            other = any(o.key == rec.key and o.relationship == want for o in doc.records)
            if other:
                add(
                    Suggestion(
                        action="remove",
                        line=c.line,
                        code="conflicting-relationship",
                        before=rec.raw,
                        reason=f"sellers.json says {c.seller_type}; the {want} line for the same account "
                        "already exists.",
                    )
                )
            else:
                add(
                    Suggestion(
                        action="fix",
                        line=c.line,
                        code="relationship-mismatch",
                        before=rec.raw,
                        after=_RELATIONSHIP.sub(rf"\g<1>{want}", rec.raw, count=1),
                        reason=f"sellers.json lists this account as {c.seller_type}, so it should be {want}.",
                    )
                )
        elif c.note and c.relationship == "DIRECT":
            add(
                Suggestion(
                    action="review",
                    line=c.line,
                    code="direct-domain-mismatch",
                    before=rec.raw,
                    reason=f"DIRECT, but the sellers.json entry belongs to {c.seller_domain} "
                    f"({c.seller_name}). Confirm the account is yours, or mark it RESELLER.",
                )
            )
        elif c.status == "ok" and rec.cert_id and c.domain in tags and rec.cert_id.lower() != tags[c.domain].lower():
            add(
                Suggestion(
                    action="fix",
                    line=c.line,
                    code="cert-id-mismatch",
                    before=rec.raw,
                    after=", ".join([rec.domain, rec.account_id, rec.relationship, tags[c.domain]]),
                    reason=f"{c.domain}'s sellers.json lists TAG-ID {tags[c.domain]}.",
                )
            )
        elif c.status == "not-found":
            add(
                Suggestion(
                    action="review",
                    line=c.line,
                    code="seller-id-not-found",
                    before=rec.raw,
                    reason=f"{c.domain} sellers.json has no seller_id {c.account_id}: confirm with the "
                    "exchange, then remove if the account is closed.",
                )
            )
        elif c.status == "no-sellers-json" and c.domain in dead:
            add(
                Suggestion(
                    action="review",
                    line=c.line,
                    code="dead-exchange",
                    before=rec.raw,
                    reason=f"{c.domain} does not answer (sellers.json unreachable): the exchange may be dead.",
                )
            )

    if usage is not None:
        for r in doc.real_records:
            if usage.get(r.key, 0.0) > 0:
                continue
            if r.relationship == "RESELLER":
                add(
                    Suggestion(
                        action="remove",
                        line=r.line,
                        code="unused-reseller",
                        before=r.raw,
                        reason="No impressions or revenue for this reseller account in the usage data.",
                    )
                )
            else:
                add(
                    Suggestion(
                        action="review",
                        line=r.line,
                        code="unused-direct",
                        before=r.raw,
                        reason="DIRECT account with no usage in the usage data; keep it if the deal is "
                        "new or seasonal.",
                    )
                )

    out_lines: list[str] = []
    for n, raw in enumerate(lines, start=1):
        sg = sug.get(n)
        if sg and sg.action == "remove":
            continue
        out_lines.append(sg.after if sg and sg.action == "fix" and sg.after else raw)
    ordered = [sug[k] for k in sorted(sug)]
    removed = sum(1 for s in ordered if s.action == "remove")
    fixed = sum(1 for s in ordered if s.action == "fix")
    review = sum(1 for s in ordered if s.action == "review")
    verdict = f"{removed} line(s) to remove, {fixed} to fix, {review} to review." if ordered else "Nothing to clean up."
    if usage is None:
        verdict += " Pass usage data (domain, account_id, impressions) to find unused resellers."
    return Cleanup(
        verdict=verdict,
        suggestions=ordered,
        cleaned="\n".join(out_lines) + "\n",
        removed=removed,
        fixed=fixed,
        review=review,
    )


def _parse_line(line: str) -> object:
    records = parse_ads_txt(line).records
    return (records[0].key, records[0].relationship) if records else None


def _try_fix(raw: str) -> str | None:
    """Normalise common mistakes: a URL in field #1, a typo in the relationship. None if not fixable."""
    body, sep, comment = raw.partition("#")
    if _VARIABLE.match(body.strip()):
        return None
    fields = [f.strip() for f in body.split(";", 1)[0].split(",")]
    if len(fields) < 3:
        return None
    dom = re.sub(r"^[a-z]+://", "", fields[0], flags=re.I).split("/", 1)[0].lower()
    rel = fields[2].upper()
    rel = _TYPOS.get(rel, rel)
    if rel not in ("DIRECT", "RESELLER") or not is_domain(dom) or not fields[1] or any(c.isspace() for c in fields[1]):
        return None
    if dom == fields[0] and rel == fields[2]:
        return None
    out = ", ".join([dom, fields[1], rel, *(c for c in fields[3:4] if _TAG_ID.match(c))])
    return out + (f" #{comment}" if sep else "")
