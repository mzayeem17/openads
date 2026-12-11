"""Bulk mode: check hundreds of domains or apps with one shared sellers.json cache."""

from __future__ import annotations

import csv
import io
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor

from adstxt_manager.check import Context, check
from adstxt_manager.models import Report

COLUMNS = [
    "target",
    "ok",
    "verdict",
    "kind",
    "url",
    "status",
    "records",
    "direct",
    "reseller",
    "exchanges",
    "errors",
    "warnings",
    "top_issue",
]


def read_targets(text: str) -> list[str]:
    """One target per line (or the first CSV column). Blank lines and # comments are skipped; duplicates dropped."""
    out: list[str] = []
    for line in text.splitlines():
        t = line.split("#", 1)[0].strip()
        if not t:
            continue
        if "," in t and not t.lower().startswith(("http://", "https://")):
            t = t.split(",", 1)[0].strip()
        if t.lower() in ("domain", "target", "url", "bundle"):
            continue
        if t not in out:
            out.append(t)
    return out


def check_many(
    targets: Iterable[str],
    *,
    ctx: Context,
    workers: int = 8,
    sellers: bool = True,
    app: bool | None = None,
    progress: Callable[[int, int, Report], None] | None = None,
) -> list[Report]:
    """Check every target; results keep the input order. sellers.json is fetched once per exchange."""
    items = list(targets)
    done = 0

    def one(t: str) -> Report:
        nonlocal done
        try:
            r = check(t, ctx=ctx, sellers=sellers, app=app)
        except Exception as exc:  # one bad target must not stop a bulk run
            r = Report(verdict=f"Could not check: {type(exc).__name__}: {exc}", ok=False, target=t)
        done += 1
        if progress:
            progress(done, len(items), r)
        return r

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(one, items))


def summary(reports: list[Report]) -> dict[str, object]:
    issues = Counter(f.code for r in reports for f in r.findings if f.severity in ("error", "warning"))
    broken = [r.target for r in reports if r.verdict.startswith(("Broken", "Could not"))]
    ok = sum(1 for r in reports if r.ok)
    return {
        "verdict": f"{ok}/{len(reports)} file(s) valid; {len(broken)} missing or unreadable; "
        f"{sum(r.count('error') for r in reports)} error(s) and {sum(r.count('warning') for r in reports)} "
        "warning(s) in total.",
        "checked": len(reports),
        "valid": ok,
        "broken": broken,
        "top_issues": issues.most_common(10),
    }


def row(r: Report) -> dict[str, object]:
    top = next((f for f in r.findings if f.severity in ("error", "warning")), None)
    return {
        "target": r.target,
        "ok": r.ok,
        "verdict": r.verdict,
        "kind": r.kind,
        "url": r.url or "",
        "status": r.fetch.status if r.fetch and r.fetch.status is not None else "",
        "records": r.records,
        "direct": r.direct,
        "reseller": r.reseller,
        "exchanges": r.exchanges,
        "errors": r.count("error"),
        "warnings": r.count("warning"),
        "top_issue": f"{top.code}: {top.message}" if top else "",
    }


def to_csv(reports: list[Report]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS)
    w.writeheader()
    for r in reports:
        w.writerow(row(r))
    return buf.getvalue()
