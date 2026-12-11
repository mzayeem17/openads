"""Liberal ads.txt / app-ads.txt parser (ads.txt 1.1 §3.4, §5.3) with per-line syntax findings."""

from __future__ import annotations

import re

from adstxt_manager.domains import is_domain
from adstxt_manager.models import AdsTxt, Finding, Kind, Record, Variable

KNOWN_VARIABLES = ("CONTACT", "SUBDOMAIN", "INVENTORYPARTNERDOMAIN", "OWNERDOMAIN", "MANAGERDOMAIN")
RELATIONSHIPS = ("DIRECT", "RESELLER")
_VARIABLE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*)\s*=\s*(.*)$")
_TAG_ID = re.compile(r"^[0-9a-f]{16}$", re.I)
_LINE_SPLIT = re.compile(r"\r\n|\r|\n")
_TYPOS = {
    "DIRCT": "DIRECT",
    "DIRECTS": "DIRECT",
    "DIREC": "DIRECT",
    "DRIECT": "DIRECT",
    "DIRECTO": "DIRECT",
    "RESELLERS": "RESELLER",
    "RESSELLER": "RESELLER",
    "RESELER": "RESELLER",
    "RESALE": "RESELLER",
    "RESELLLER": "RESELLER",
    "REASELLER": "RESELLER",
    "RESELL": "RESELLER",
    "RESELLER.": "RESELLER",
}
# ISO 3166-1 alpha-2 (assigned codes), for MANAGERDOMAIN's optional country.
_ISO_CODES = """
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY
BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK
FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR
IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK
ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM
PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF
TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW
"""
ISO_COUNTRIES = frozenset(_ISO_CODES.split())


def decode(data: str | bytes) -> tuple[str, list[Finding]]:
    if isinstance(data, str):
        return data.lstrip("﻿"), []
    try:
        return data.decode("utf-8-sig"), []
    except UnicodeDecodeError:
        return data.decode("latin-1"), [
            Finding(
                severity="warning",
                code="not-utf8",
                message="File is not valid UTF-8; read as Latin-1.",
                fix="Save the file as UTF-8 and serve it with 'Content-Type: text/plain; charset=utf-8'.",
            )
        ]


def parse_ads_txt(data: str | bytes, kind: Kind = "ads.txt") -> AdsTxt:
    """Parse a file. Never raises: bad lines become findings and are left out of `records`."""
    text, findings = decode(data)
    out = AdsTxt(kind=kind, size=len(data), text=text)
    lines = _LINE_SPLIT.split(text)
    if lines and lines[-1] == "":
        lines.pop()
    out.lines = len(lines)
    for n, raw in enumerate(lines, start=1):
        content = raw.split("#", 1)[0].strip()
        if not content:
            if raw.strip():
                out.comment_lines += 1
            continue
        if "\x00" in content:
            findings.append(_f("error", "binary-content", "Line contains NUL bytes (binary data, not text).", n))
            continue
        m = _VARIABLE.match(content)
        if m and "," not in content.split("=", 1)[0]:
            _variable(out, findings, n, raw, m.group(1), m.group(2))
            continue
        _record(out, findings, n, raw, content)
    out.findings = findings
    return out


def _f(
    sev: str, code: str, msg: str, line: int | None = None, fix: str | None = None, assumption: bool = False
) -> Finding:
    return Finding(severity=sev, code=code, message=msg, line=line, fix=fix, assumption=assumption)


def _variable(out: AdsTxt, findings: list[Finding], n: int, raw: str, name: str, value: str) -> None:
    key = name.upper()
    value = value.split(";", 1)[0].strip()
    out.variables.append(Variable(line=n, name=key, value=value, raw=raw))
    if key not in KNOWN_VARIABLES:
        findings.append(
            _f(
                "info",
                "unknown-variable",
                f"Unknown variable {name!r}; consumers will ignore it.",
                n,
                f"Supported: {', '.join(KNOWN_VARIABLES)}.",
            )
        )
        return
    if not value:
        findings.append(_f("warning", "empty-variable", f"{key} has no value.", n))
        return
    if key in ("SUBDOMAIN", "INVENTORYPARTNERDOMAIN", "OWNERDOMAIN") and not is_domain(value):
        findings.append(
            _f(
                "error",
                "bad-variable-domain",
                f"{key}={value!r} is not a domain name.",
                n,
                "Use a bare domain such as example.com: no scheme, path or spaces.",
            )
        )
    elif key == "MANAGERDOMAIN":
        parts = [p.strip() for p in value.split(",")]
        if not is_domain(parts[0]):
            findings.append(
                _f(
                    "error",
                    "bad-managerdomain",
                    f"MANAGERDOMAIN domain {parts[0]!r} is not a domain name.",
                    n,
                    "Syntax: MANAGERDOMAIN=<PSL+1 domain>[, <ISO country code>]",
                )
            )
        if len(parts) > 2:
            findings.append(
                _f("error", "bad-managerdomain", "MANAGERDOMAIN takes one domain and at most one country code.", n)
            )
        elif len(parts) == 2 and parts[1] and parts[1].upper() not in ISO_COUNTRIES:
            findings.append(
                _f(
                    "error",
                    "bad-managerdomain-country",
                    f"{parts[1]!r} is not an ISO 3166-1 alpha-2 country code.",
                    n,
                    "Use a two-letter code such as US, GB or FR, or leave it out for global.",
                )
            )


def _record(out: AdsTxt, findings: list[Finding], n: int, raw: str, content: str) -> None:
    body, _, ext = content.partition(";")
    fields = [f.strip() for f in body.split(",")]
    if len(fields) < 3:
        if "=" in content:
            findings.append(
                _f(
                    "error",
                    "bad-variable",
                    f"Not a valid variable line: {content[:60]!r}.",
                    n,
                    "Variables are NAME=value with no comma before the '='.",
                )
            )
        else:
            findings.append(
                _f(
                    "error",
                    "too-few-fields",
                    f"Expected 3 or 4 comma-separated fields, found {len(fields)}: {content[:60]!r}.",
                    n,
                    "Format: <ad system domain>, <account id>, <DIRECT|RESELLER>[, <cert id>]",
                )
            )
        return
    if len(fields) > 4:
        findings.append(
            _f(
                "warning",
                "too-many-fields",
                f"{len(fields)} fields; only 4 are defined. Strict crawlers drop this line.",
                n,
                "Put extension data after a ';' instead of extra commas.",
            )
        )
    domain, account, rel = fields[0], fields[1], fields[2].upper()
    cert = fields[3] if len(fields) > 3 and fields[3] else None
    ok = True
    if not domain:
        findings.append(_f("error", "missing-domain", "Field #1 (ad system domain) is empty.", n))
        ok = False
    elif "://" in domain or "/" in domain:
        findings.append(
            _f(
                "error",
                "domain-is-url",
                f"Field #1 must be a bare domain, not a URL: {domain!r}.",
                n,
                "Remove the scheme and path, e.g. 'ssp.example'.",
            )
        )
        ok = False
    elif any(c.isspace() for c in domain) or not is_domain(domain):
        findings.append(_f("error", "bad-domain", f"Field #1 {domain!r} is not a valid domain name.", n))
        ok = False
    if not account:
        findings.append(_f("error", "missing-account-id", "Field #2 (account / seller ID) is empty.", n))
        ok = False
    elif any(c.isspace() for c in account):
        findings.append(
            _f(
                "error",
                "account-id-whitespace",
                f"Account ID {account!r} contains whitespace.",
                n,
                "URL-encode spaces in the account ID, or fix the copy-paste.",
            )
        )
        ok = False
    if rel not in RELATIONSHIPS:
        hint = _TYPOS.get(rel)
        findings.append(
            _f(
                "error",
                "bad-relationship",
                f"Field #3 must be DIRECT or RESELLER, found {fields[2]!r}.",
                n,
                f"Did you mean {hint}?" if hint else "Use DIRECT or RESELLER.",
            )
        )
        ok = False
    if cert and not _TAG_ID.match(cert) and domain.lower() != "placeholder.example.com":
        findings.append(
            _f(
                "warning",
                "bad-cert-id",
                f"Field #4 {cert!r} does not look like a TAG ID (16 hex characters).",
                n,
                "Use the exchange's TAG-ID or leave field #4 empty.",
                assumption=True,
            )
        )
    if ok:
        out.records.append(
            Record(
                line=n,
                domain=domain.lower(),
                account_id=account,
                relationship=rel,
                cert_id=cert,
                extension=ext.strip() or None,
                raw=raw,
            )
        )
