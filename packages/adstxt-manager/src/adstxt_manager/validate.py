"""File-level checks on a parsed ads.txt: duplicates, conflicts, variables in context."""

from __future__ import annotations

from collections import defaultdict

from adstxt_manager.domains import hostname, is_root, is_under, root_domain
from adstxt_manager.models import AdsTxt, Finding


def _f(
    sev: str, code: str, msg: str, line: int | None = None, fix: str | None = None, assumption: bool = False
) -> Finding:
    return Finding(severity=sev, code=code, message=msg, line=line, fix=fix, assumption=assumption)


def validate(doc: AdsTxt, host: str | None = None) -> list[Finding]:
    """Findings beyond single-line syntax. `host` is where the file was served, when known."""
    out: list[Finding] = []
    if not doc.records:
        if any(f.severity == "error" and f.line for f in doc.findings):
            out.append(
                _f(
                    "error",
                    "no-valid-records",
                    "No valid records: every data line is malformed, so buyers will treat the file as empty.",
                )
            )
        elif not doc.variables:
            out.append(
                _f(
                    "error",
                    "empty-file",
                    "The file has no records. Empty files are deprecated (ads.txt 1.0.2 §3.2.1) and read as "
                    "an error page by many crawlers.",
                    fix="To authorise nobody, use: placeholder.example.com, placeholder, DIRECT, placeholder",
                )
            )
        else:
            out.append(
                _f(
                    "warning",
                    "no-records",
                    "Only variables, no records: no seller is authorised.",
                    fix="Add your sellers, or the placeholder line if you authorise nobody.",
                )
            )
    _duplicates(doc, out)
    if doc.records and all(r.is_placeholder for r in doc.records):
        out.append(_f("info", "placeholder-only", "Placeholder record only: no seller is authorised."))
    elif any(r.is_placeholder for r in doc.records):
        r = next(r for r in doc.records if r.is_placeholder)
        out.append(
            _f(
                "warning",
                "placeholder-with-records",
                "The placeholder record is mixed with real records; it only belongs in otherwise empty files.",
                r.line,
                "Remove the placeholder line.",
            )
        )
    _variables(doc, host, out)
    real = doc.real_records
    if real and not any(r.relationship == "DIRECT" for r in real):
        out.append(_f("info", "no-direct", "No DIRECT lines: every authorised seller is a reseller.", assumption=True))
    return out


def _duplicates(doc: AdsTxt, out: list[Finding]) -> None:
    seen: dict[tuple[str, str, str], int] = {}
    rels: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)
    for r in doc.records:
        key = (r.domain, r.account_id, r.relationship)
        if key in seen:
            out.append(
                _f(
                    "warning",
                    "duplicate-line",
                    f"Duplicate of line {seen[key]}: {r.text()}.",
                    r.line,
                    "Remove the repeated line.",
                )
            )
        else:
            seen[key] = r.line
        rels[r.key].setdefault(r.relationship, r.line)
        lower_id = r.account_id.lower()
        for (d, a, rel), first in seen.items():
            if (
                d == r.domain
                and a != r.account_id
                and a.lower() == lower_id
                and rel == r.relationship
                and first < r.line
            ):
                out.append(
                    _f(
                        "info",
                        "case-variant-id",
                        f"Account ID {r.account_id!r} differs from line {first} only by case; "
                        "IDs are case-sensitive at most exchanges.",
                        r.line,
                        assumption=True,
                    )
                )
                break
    for (domain, account), by_rel in rels.items():
        if len(by_rel) > 1:
            lines = ", ".join(str(v) for v in sorted(by_rel.values()))
            out.append(
                _f(
                    "warning",
                    "conflicting-relationship",
                    f"{domain}, {account} is listed as both DIRECT and RESELLER (lines {lines}).",
                    max(by_rel.values()),
                    "Keep the one that matches the account's seller_type in the exchange's sellers.json.",
                )
            )


def _variables(doc: AdsTxt, host: str | None, out: list[Finding]) -> None:
    owners = [v for v in doc.variables if v.name == "OWNERDOMAIN"]
    if len(owners) > 1:
        out.append(
            _f(
                "warning",
                "multiple-ownerdomain",
                f"{len(owners)} OWNERDOMAIN lines; only the first ({owners[0].value}) is used.",
                owners[1].line,
                "Keep a single OWNERDOMAIN.",
            )
        )
    if owners and owners[0].value and not is_root(owners[0].value):
        out.append(
            _f(
                "warning",
                "ownerdomain-not-root",
                f"OWNERDOMAIN {owners[0].value} is not a root domain (public suffix + 1).",
                owners[0].line,
                f"Use {root_domain(owners[0].value)}.",
            )
        )
    if not owners and doc.real_records:
        out.append(
            _f(
                "info",
                "no-ownerdomain",
                "No OWNERDOMAIN. ads.txt 1.1 recommends it even when it equals this domain; buyers match it "
                "to sellers.json and schain.",
                fix="Add OWNERDOMAIN=<your company's root domain>.",
            )
        )
    managers = [v for v in doc.variables if v.name == "MANAGERDOMAIN"]
    countries: dict[str, int] = {}
    for v in managers:
        parts = [p.strip() for p in v.value.split(",")]
        cc = parts[1].upper() if len(parts) > 1 and parts[1] else "global"
        if cc in countries:
            out.append(
                _f(
                    "warning",
                    "duplicate-managerdomain",
                    f"More than one MANAGERDOMAIN for {cc} (lines {countries[cc]} and {v.line}).",
                    v.line,
                    "Declare one manager per country, plus at most one global.",
                )
            )
        countries[cc] = v.line
        if parts and parts[0] and not is_root(parts[0]):
            out.append(
                _f(
                    "warning",
                    "managerdomain-not-root",
                    f"MANAGERDOMAIN {parts[0]} is not a root domain (public suffix + 1).",
                    v.line,
                )
            )
    for v in doc.variables:
        if v.name != "SUBDOMAIN" or not v.value:
            continue
        if doc.kind == "app-ads.txt":
            out.append(
                _f(
                    "info",
                    "subdomain-in-app-ads",
                    "SUBDOMAIN is unused in app-ads.txt and ignored by crawlers.",
                    v.line,
                )
            )
            continue
        if host:
            root = root_domain(host)
            if not is_root(host):
                out.append(
                    _f(
                        "warning",
                        "subdomain-from-subdomain",
                        "Only the root domain's ads.txt may declare SUBDOMAIN; crawlers ignore it here.",
                        v.line,
                    )
                )
            elif not is_under(v.value, root) or hostname(v.value) == root:
                out.append(
                    _f("error", "subdomain-outside-root", f"SUBDOMAIN={v.value} is not a subdomain of {root}.", v.line)
                )
