"""Validate a sellers.json file against the IAB sellers.json 1.0 spec."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

from adstxt_manager.domains import hostname, is_domain, root_domain
from adstxt_manager.models import Fetch

from schain_validator.models import SEVERITY_ORDER, Finding, SellersReport
from schain_validator.schain import SID_MAX

SPEC_VERSION = "1.0"
SELLER_TYPES = ("PUBLISHER", "INTERMEDIARY", "BOTH")
PARENT_FIELDS = ("sellers", "identifiers", "contact_email", "contact_address", "version", "ext")
SELLER_FIELDS = ("seller_id", "is_confidential", "seller_type", "is_passthrough", "name", "domain", "comment", "ext")
DEFAULT_EXAMPLES = 20
CONFIDENTIAL_SHARE = 0.5

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_TAG_ID = re.compile(r"^[0-9a-f]{16}$", re.I)
_DUNS = re.compile(r"^\d{2}-?\d{3}-?\d{4}$")


class _Collector:
    """Keeps the first `examples` findings per code and counts the rest: real files hold 100,000+ sellers."""

    def __init__(self, examples: int) -> None:
        self.examples = examples
        self.findings: list[Finding] = []
        self.counts: Counter[str] = Counter()
        self.severity: dict[str, str] = {}

    def add(self, severity: str, code: str, message: str, **kw: Any) -> None:
        self.counts[code] += 1
        self.severity[code] = severity
        if self.counts[code] <= self.examples:
            self.findings.append(Finding(severity=severity, code=code, message=message, **kw))

    def total(self, severity: str) -> int:
        return sum(n for code, n in self.counts.items() if self.severity[code] == severity)


def validate_sellers_json(
    body: str | bytes,
    *,
    target: str = "sellers.json",
    url: str | None = None,
    fetch: Fetch | None = None,
    examples: int = DEFAULT_EXAMPLES,
) -> SellersReport:
    """Check every field of a sellers.json file. `fetch` adds the access-method checks (HTTPS, Content-Type)."""
    c = _Collector(examples)
    report = SellersReport(verdict="", ok=False, target=target, url=url, fetch=fetch)
    if fetch is not None:
        _check_access(c, fetch)

    text = body.decode("utf-8-sig", errors="replace") if isinstance(body, bytes) else body.lstrip("﻿")
    try:
        data: Any = json.loads(text)
    except ValueError as exc:
        looks_html = text.lstrip()[:1] == "<"
        c.add(
            "error",
            "not-json",
            "The file is an HTML page, not JSON. Buyers will treat it as no sellers.json."
            if looks_html
            else f"The file is not valid JSON: {exc}",
            fix="Serve the JSON document itself at /sellers.json.",
        )
        return _finish(report, c)
    if not isinstance(data, dict):
        c.add("error", "not-object", "The top level must be a JSON object with `sellers` and `version`.")
        return _finish(report, c)

    _check_parent(c, data, report)
    sellers = data.get("sellers")
    if sellers is None:
        c.add("error", "missing-sellers", "`sellers` is required.", where="sellers")
    elif not isinstance(sellers, list):
        c.add("error", "missing-sellers", "`sellers` must be an array of Seller objects.", where="sellers")
    else:
        _check_sellers(c, sellers, report)
    return _finish(report, c)


def _check_access(c: _Collector, f: Fetch) -> None:
    final = f.final_url or f.url
    if final.startswith("http://"):
        c.add("warning", "not-https", "The file is served over plain HTTP. Crawlers prefer HTTPS.", where=final)
    ctype = (f.content_type or "").split(";")[0].strip().lower()
    if ctype != "application/json":
        c.add(
            "warning",
            "bad-content-type",
            f"Content-Type is {f.content_type or 'missing'}; the spec asks for application/json.",
            fix="Serve the file with Content-Type: application/json; charset=utf-8.",
        )
    host = hostname(f.url)
    if host and root_domain(host) != host and not f.redirects:
        c.add(
            "info",
            "not-root-domain",
            f"{host} is a subdomain. Buyers look for the file on the domain used in ads.txt and in schain `asi`; "
            "make sure that is the same name.",
            assumption=True,
        )


def _check_parent(c: _Collector, data: dict[str, Any], report: SellersReport) -> None:
    version = data.get("version")
    if version is None:
        c.add("error", "missing-version", "`version` is required.", where="version", fix='Add "version": "1.0".')
    elif str(version).strip() != SPEC_VERSION and not (isinstance(version, int | float) and version == 1):
        c.add("error", "bad-version", f'`version` is {version!r}; the only valid value is "1.0".', where="version")
    elif not isinstance(version, str):
        c.add(
            "warning",
            "version-not-string",
            f'`version` is the number {version!r}; it must be the string "1.0".',
            where="version",
            fix='Use "version": "1.0".',
        )
    report.version = str(version) if version is not None else None

    email = data.get("contact_email")
    if email is not None:
        if isinstance(email, str) and _EMAIL.match(email.strip()):
            report.contact_email = email.strip()
        else:
            c.add(
                "warning",
                "bad-contact-email",
                f"`contact_email` is not an email address: {email!r}.",
                where="contact_email",
            )
    else:
        c.add(
            "info",
            "no-contact",
            "No `contact_email`. Buyers have nobody to ask about a seller entry.",
            where="contact_email",
            assumption=True,
        )
    if data.get("contact_address") is not None and not isinstance(data["contact_address"], str):
        c.add("warning", "bad-type", "`contact_address` must be a string.", where="contact_address")
    if data.get("ext") is not None and not isinstance(data["ext"], dict):
        c.add("warning", "bad-type", "`ext` must be an object.", where="ext")

    idents = data.get("identifiers")
    if idents is not None and not isinstance(idents, list):
        c.add(
            "warning",
            "bad-identifiers",
            "`identifiers` must be an array of {name, value} objects.",
            where="identifiers",
        )
    for i, ident in enumerate(idents if isinstance(idents, list) else []):
        at = f"identifiers[{i}]"
        if (
            not isinstance(ident, dict)
            or not isinstance(ident.get("name"), str)
            or not isinstance(ident.get("value"), str)
        ):
            c.add("warning", "bad-identifiers", f"{at} needs a string `name` and a string `value`.", where=at)
            continue
        name, value = ident["name"].strip(), ident["value"].strip()
        report.identifiers.append({"name": name, "value": value})
        key = name.upper().replace("_", "-")
        if key in ("TAG-ID", "TAGID") and not _TAG_ID.match(value):
            c.add("warning", "bad-tag-id", f"TAG-ID {value!r} is not 16 hex characters.", where=at, assumption=True)
        if key == "DUNS" and not _DUNS.match(value):
            c.add("warning", "bad-duns", f"DUNS {value!r} is not a 9-digit number.", where=at, assumption=True)

    for key in data:
        if key not in PARENT_FIELDS:
            c.add(
                "info",
                "unknown-field",
                f"`{key}` is not a sellers.json field. Custom data belongs in `ext`.",
                where=key,
            )


def _flag(c: _Collector, s: dict[str, Any], field: str, at: str) -> bool:
    v = s.get(field)
    if v is None or (v in (0, 1) and not isinstance(v, bool | float)):
        return v == 1
    if v in (True, False, "0", "1", 0.0, 1.0):
        c.add("warning", "flag-not-integer", f"{at}: `{field}` is {v!r}; it must be the integer 0 or 1.", where=at)
        return v in (True, "1", 1.0)
    c.add("error", "bad-flag", f"{at}: `{field}` is {v!r}; it must be 0 or 1.", where=at)
    return False


def _check_sellers(c: _Collector, sellers: list[Any], report: SellersReport) -> None:
    if not sellers:
        c.add("warning", "no-sellers", "`sellers` is empty: the system declares no sellers at all.", where="sellers")
    seen: dict[str, tuple[int, tuple[Any, ...]]] = {}
    by_type: Counter[str] = Counter()
    count = 0
    for i, s in enumerate(sellers):
        at = f"sellers[{i}]"
        if not isinstance(s, dict):
            c.add("error", "bad-seller", f"{at} is not an object.", where=at)
            continue
        count += 1
        raw_id = s.get("seller_id")
        if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
            c.add("error", "missing-seller-id", f"{at} has no `seller_id`.", where=at)
            sid = ""
        else:
            sid = str(raw_id).strip()
            at = f"seller_id {sid}"
            if not isinstance(raw_id, str):
                c.add(
                    "warning",
                    "seller-id-not-string",
                    f"{at}: `seller_id` is the number {raw_id!r}; it must be a string, exactly as it "
                    "appears in ads.txt.",
                    where=at,
                    fix=f'Use "seller_id": "{sid}".',
                )
            elif raw_id != sid:
                c.add("warning", "seller-id-whitespace", f"{at}: `seller_id` has leading or trailing spaces.", where=at)
            if len(sid) > SID_MAX:
                c.add(
                    "warning",
                    "seller-id-too-long",
                    f"{at}: {len(sid)} characters. A schain `sid` holds at most {SID_MAX}, so this ID cannot "
                    "be sent in a chain.",
                    where=at,
                )

        confidential = _flag(c, s, "is_confidential", at)
        passthrough = _flag(c, s, "is_passthrough", at)
        report.confidential += confidential
        report.passthrough += passthrough

        st = s.get("seller_type")
        st_norm = st.strip().upper() if isinstance(st, str) else ""
        if st is None or st == "":
            c.add(
                "error",
                "missing-seller-type",
                f"{at} has no `seller_type` (PUBLISHER, INTERMEDIARY or BOTH).",
                where=at,
            )
        elif st_norm not in SELLER_TYPES:
            c.add(
                "error",
                "bad-seller-type",
                f"{at}: `seller_type` is {st!r}; it must be PUBLISHER, INTERMEDIARY or BOTH.",
                where=at,
            )
        else:
            by_type[st_norm] += 1

        name, domain = s.get("name"), s.get("domain")
        if name is not None and not isinstance(name, str):
            c.add("warning", "bad-type", f"{at}: `name` must be a string.", where=at)
        if not confidential and (name is None or (isinstance(name, str) and not name.strip())):
            c.add(
                "error",
                "missing-name",
                f"{at} has no `name`. It is required unless is_confidential is 1.",
                where=at,
                fix="Add the legal entity's name, or set is_confidential to 1.",
            )
        if domain is None or (isinstance(domain, str) and not domain.strip()):
            if not confidential:
                c.add(
                    "warning",
                    "missing-domain",
                    f"{at} has no `domain`. It is required unless the seller is confidential or has no web presence.",
                    where=at,
                )
        elif not isinstance(domain, str):
            c.add("warning", "bad-type", f"{at}: `domain` must be a string.", where=at)
        else:
            _check_domain(c, domain.strip(), at)

        for field in ("comment",):
            if s.get(field) is not None and not isinstance(s[field], str):
                c.add("warning", "bad-type", f"{at}: `{field}` must be a string.", where=at)
        if s.get("ext") is not None and not isinstance(s["ext"], dict):
            c.add("warning", "bad-type", f"{at}: `ext` must be an object.", where=at)
        for key in s:
            if key not in SELLER_FIELDS:
                c.add(
                    "info",
                    "unknown-field",
                    f"{at}: `{key}` is not a Seller field. Custom data belongs in `ext`.",
                    where=at,
                )

        if sid:
            entity = (
                name.strip().lower() if isinstance(name, str) else None,
                domain.strip().lower() if isinstance(domain, str) else None,
                st_norm,
            )
            if sid in seen:
                first, first_entity = seen[sid]
                if first_entity == entity:
                    c.add(
                        "warning",
                        "duplicate-seller-id",
                        f"{at} is listed twice (entries {first} and {i}).",
                        where=at,
                        fix="Remove the repeated entry.",
                    )
                else:
                    c.add(
                        "error",
                        "seller-id-conflict",
                        f"{at} is listed twice with different details (entries {first} and {i}). A seller_id "
                        "must map to a single entity.",
                        where=at,
                    )
            else:
                seen[sid] = (i, entity)

    report.sellers = count
    report.by_type = {t: by_type[t] for t in SELLER_TYPES if by_type[t]}
    if count and report.confidential / count > CONFIDENTIAL_SHARE:
        c.add(
            "warning",
            "mostly-confidential",
            f"{report.confidential:,} of {count:,} sellers ({report.confidential / count:.0%}) are confidential. "
            "Many buyers will not bid on, or will discount, inventory they cannot identify.",
            assumption=True,
        )


def _check_domain(c: _Collector, domain: str, at: str) -> None:
    if "://" in domain or "/" in domain or not is_domain(domain):
        host = hostname(domain)
        c.add(
            "error",
            "domain-not-domain",
            f"{at}: `domain` is {domain!r}; it must be a bare root domain, not a URL.",
            where=at,
            fix=f"Use {root_domain(host)!r}." if host and is_domain(host) else None,
        )
        return
    root = root_domain(domain)
    if root != domain.lower().rstrip("."):
        c.add(
            "warning",
            "domain-not-root",
            f"{at}: `domain` is {domain!r}; the spec asks for the root domain ({root}).",
            where=at,
            fix=f"Use {root!r}.",
        )


def _finish(report: SellersReport, c: _Collector) -> SellersReport:
    report.findings = sorted(c.findings, key=lambda f: SEVERITY_ORDER[f.severity])
    report.counts = dict(sorted(c.counts.items()))
    capped = [code for code, n in c.counts.items() if n > c.examples]
    if capped:
        report.notes.append(
            f"Showing the first {c.examples} findings for: {', '.join(sorted(capped))}. `counts` has the totals."
        )
    errors, warnings = c.total("error"), c.total("warning")
    fatal = [f for f in report.findings if f.code in ("not-json", "not-object", "missing-sellers")]
    report.ok = errors == 0
    if fatal:
        report.verdict = f"Broken: {fatal[0].message}"
    elif errors:
        report.verdict = (
            f"Invalid: {errors:,} error(s) and {warnings:,} warning(s) in {report.sellers:,} sellers. "
            "Buyers cannot identify some sellers."
        )
    elif warnings:
        report.verdict = f"Valid with {warnings:,} warning(s): {report.sellers:,} sellers, sellers.json {SPEC_VERSION}."
    else:
        report.verdict = f"Valid: {report.sellers:,} sellers, sellers.json {SPEC_VERSION}."
    return report
