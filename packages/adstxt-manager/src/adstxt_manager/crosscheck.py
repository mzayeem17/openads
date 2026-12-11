"""ads.txt ↔ sellers.json: does each seller ID exist, and does DIRECT/RESELLER match its seller_type?"""

from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from adstxt_manager.domains import root_domain
from adstxt_manager.models import AdsTxt, Finding, LineCheck, Seller, SellersInfo
from adstxt_manager.sellers import Sellers, tag_id

_EXPECT = {"DIRECT": ("PUBLISHER", "BOTH"), "RESELLER": ("INTERMEDIARY", "BOTH")}


def crosscheck(
    doc: AdsTxt, sellers: Sellers, *, site: str | None = None, workers: int = 8
) -> tuple[list[LineCheck], list[Finding], list[SellersInfo]]:
    """Check every record. `site` is the domain the file belongs to (for the DIRECT domain check)."""
    records = doc.real_records
    exchanges = sorted({r.domain for r in records})
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(exchanges) or 1))) as pool:
        loaded = dict(zip(exchanges, pool.map(sellers.get, exchanges), strict=True))
    owners = {d for d in (doc.owner_domain, root_domain(site) if site else None) if d}
    managers = {m for m, _ in doc.manager_domains}
    checks: list[LineCheck] = []
    findings: list[Finding] = []
    missing_by_exchange: dict[str, list[int]] = defaultdict(list)
    for r in records:
        info, index = loaded[r.domain]
        base = dict(line=r.line, domain=r.domain, account_id=r.account_id, relationship=r.relationship)
        if info.status != "ok":
            checks.append(LineCheck(status="no-sellers-json", note=info.error, **base))
            missing_by_exchange[r.domain].append(r.line)
            continue
        s = index.get(r.account_id)
        if s is None:
            checks.append(LineCheck(status="not-found", **base))
            findings.append(
                Finding(
                    severity="warning",
                    code="seller-id-not-found",
                    line=r.line,
                    message=f"{r.domain} sellers.json has no seller_id {r.account_id!r}; "
                    "buyers that verify sellers.json will not trust this line.",
                    fix="Check the account ID with the exchange, or remove the line if the account is closed.",
                )
            )
            continue
        lc = LineCheck(status="ok", seller_type=s.seller_type, seller_name=s.name, seller_domain=s.domain, **base)
        expected = _EXPECT.get(r.relationship, ())
        if s.seller_type and s.seller_type not in expected:
            lc.status = "mismatch"
            want = "RESELLER" if r.relationship == "DIRECT" else "DIRECT"
            findings.append(
                Finding(
                    severity="warning",
                    code="direct-but-intermediary" if r.relationship == "DIRECT" else "reseller-but-publisher",
                    line=r.line,
                    message=f"{r.domain}, {r.account_id} is {r.relationship} here but {s.seller_type} in sellers.json "
                    f"({s.name or 'confidential'}).",
                    fix=f"Change it to {want}, or ask the exchange to correct seller_type.",
                )
            )
        elif s.is_confidential:
            lc.status = "confidential"
        elif (
            r.relationship == "DIRECT"
            and owners
            and s.domain
            and s.seller_type == "PUBLISHER"
            and root_domain(s.domain) not in owners | managers
        ):
            lc.note = f"seller domain {s.domain} is not {', '.join(sorted(owners))}"
            findings.append(
                Finding(
                    severity="warning",
                    code="direct-domain-mismatch",
                    line=r.line,
                    assumption=True,
                    message=f"DIRECT line, but the sellers.json entry belongs to {s.domain} ({s.name}), not "
                    f"{' / '.join(sorted(owners))}. Either the account is someone else's, or OWNERDOMAIN is missing.",
                    fix="If a sales house runs this account, declare MANAGERDOMAIN or use RESELLER.",
                )
            )
        checks.append(lc)
    for ex, lines in sorted(missing_by_exchange.items()):
        info = loaded[ex][0]
        dead = info.status == "unreachable"
        findings.append(
            Finding(
                severity="warning" if dead else "info",
                code="exchange-unreachable" if dead else "no-sellers-json",
                line=lines[0],
                message=(
                    f"{ex}: sellers.json {'unreachable' if dead else 'not available'} ({info.error}); "
                    f"{len(lines)} line(s) cannot be verified." + (" The exchange may be dead." if dead else "")
                ),
                fix="Confirm the exchange domain is right and still operating." if dead else None,
                assumption=dead,
            )
        )
    _cert_ids(doc, loaded, findings)
    conf = Counter(c.domain for c in checks if c.status == "confidential")
    for ex, n in sorted(conf.items()):
        findings.append(
            Finding(
                severity="info",
                code="confidential-sellers",
                message=f"{ex}: {n} seller(s) are confidential in sellers.json; their names and "
                "domains cannot be verified.",
            )
        )
    return checks, findings, [loaded[e][0] for e in exchanges]


def _cert_ids(doc: AdsTxt, loaded: dict[str, tuple[SellersInfo, dict[str, Seller]]], findings: list[Finding]) -> None:
    flagged: set[str] = set()
    for r in doc.real_records:
        entry = loaded.get(r.domain)
        if not r.cert_id or r.domain in flagged or entry is None:
            continue
        published = tag_id(entry[0])
        if published and published.lower() != r.cert_id.lower():
            flagged.add(r.domain)
            findings.append(
                Finding(
                    severity="info",
                    code="cert-id-mismatch",
                    line=r.line,
                    message=f"{r.domain}: field #4 is {r.cert_id} but its sellers.json lists TAG-ID {published}.",
                    fix=f"Use {published}, or leave field #4 empty (sellers.json identifiers supersede it).",
                )
            )
