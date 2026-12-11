"""Monitor: snapshot each file, diff against the last snapshot, and alert on changes or missing partner lines."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import BaseModel, Field

from adstxt_manager.check import Context, check
from adstxt_manager.diff import Diff, diff
from adstxt_manager.models import AdsTxt, Record
from adstxt_manager.parse import parse_ads_txt


class Required(BaseModel):
    domain: str
    account_id: str
    relationship: str | None = None


class Alert(BaseModel):
    target: str
    level: str = Field(description="critical | warning | info")
    message: str


class MonitorResult(BaseModel):
    target: str
    verdict: str
    fetched: bool
    diff: Diff | None = None
    missing_required: list[Required] = Field(default_factory=list)
    alerts: list[Alert] = Field(default_factory=list)
    snapshot: str | None = None


def read_required(text: str) -> list[Required]:
    """Required lines in ads.txt syntax (relationship optional): 'ssp.example, 123[, DIRECT]'."""
    out: list[Required] = []
    for line in text.splitlines():
        body = line.split("#", 1)[0].strip()
        if not body:
            continue
        parts = [p.strip() for p in body.split(",")]
        if len(parts) >= 2:
            rel = parts[2].upper() if len(parts) > 2 and parts[2] else None
            out.append(Required(domain=parts[0].lower(), account_id=parts[1], relationship=rel))
    return out


def _slug(target: str) -> str:
    # No dots at either end and no "..": the name must stay one folder inside the store.
    slug = re.sub(r"\.{2,}", "_", re.sub(r"[^a-z0-9._-]+", "_", target.lower())).strip("._")
    return slug[:120] or "target"


def _present(req: Required, records: list[Record]) -> bool:
    return any(
        r.domain == req.domain
        and r.account_id == req.account_id
        and (req.relationship is None or r.relationship == req.relationship)
        for r in records
    )


def monitor(
    targets: list[str],
    store: Path,
    *,
    required: list[Required] | None = None,
    ctx: Context,
    seed: dict[str, str] | None = None,
) -> list[MonitorResult]:
    """Check each target against its last snapshot in `store`, then save a new snapshot.

    `seed` maps target → file text to use as the previous snapshot when none exists (demo mode).
    """
    results: list[MonitorResult] = []
    for t in targets:
        folder = store / _slug(t)
        latest = folder / "latest.json"
        report = check(t, ctx=ctx, sellers=False)
        res = MonitorResult(target=t, verdict=report.verdict, fetched=report.file is not None)
        if report.file is None:
            res.alerts.append(Alert(target=t, level="critical", message=f"File could not be read: {report.verdict}"))
            results.append(res)
            continue
        doc: AdsTxt = report.file
        previous: AdsTxt | None = None
        if latest.exists():
            previous = AdsTxt.model_validate_json(latest.read_text(encoding="utf-8"))
        elif seed and t in seed:
            previous = parse_ads_txt(seed[t], doc.kind)
        if previous is not None:
            d = diff(previous, doc)
            res.diff = d
            if d.removed:
                lines = "; ".join(f"{c.domain}, {c.account_id} ({c.before})" for c in d.removed[:10])
                res.alerts.append(
                    Alert(target=t, level="warning", message=f"{len(d.removed)} line(s) removed: {lines}")
                )
            if d.relationship_changed:
                lines = "; ".join(f"{c.domain}, {c.account_id} {c.before}→{c.after}" for c in d.relationship_changed)
                res.alerts.append(Alert(target=t, level="warning", message=f"Relationship changed: {lines}"))
            if d.added:
                res.alerts.append(Alert(target=t, level="info", message=f"{len(d.added)} line(s) added."))
            if d.variables_added or d.variables_removed:
                res.alerts.append(
                    Alert(
                        target=t,
                        level="info",
                        message="Variables changed: "
                        + ", ".join([f"+{v}" for v in d.variables_added] + [f"-{v}" for v in d.variables_removed]),
                    )
                )
        for req in required or []:
            if not _present(req, doc.records):
                res.missing_required.append(req)
        if res.missing_required:
            lines = "; ".join(
                f"{r.domain}, {r.account_id}{', ' + r.relationship if r.relationship else ''}"
                for r in res.missing_required
            )
            res.alerts.append(Alert(target=t, level="critical", message=f"Required line(s) missing: {lines}"))
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        body = doc.model_dump_json()
        if previous is None or res.diff is None or res.diff.changed or not latest.exists():
            (folder / f"{stamp}.json").write_text(body, encoding="utf-8")
        latest.write_text(body, encoding="utf-8")
        res.snapshot = str(latest)
        results.append(res)
    return results


def post_webhook(url: str, alerts: list[Alert], client: httpx.Client | None = None) -> int:
    """Post alerts as Slack-compatible JSON ({"text": ...}). Returns the HTTP status."""
    text = "\n".join(f"[{a.level.upper()}] {a.target}: {a.message}" for a in alerts)
    http = client or httpx.Client(timeout=10.0)
    try:
        return http.post(
            url,
            content=json.dumps({"text": f"adstxt-manager alerts\n{text}"}),
            headers={"content-type": "application/json"},
        ).status_code
    finally:
        if client is None:
            http.close()
