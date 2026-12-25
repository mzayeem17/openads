"""P2.1 Supply Path Auditor: rebuild each path a DSP bought through from the publisher's ads.txt,
the exchange's sellers.json and the schain, then say which paths to keep.

A path is (site, exchange, seller account). The publisher's ads.txt says whether that account may
sell the site at all, and whether it is the publisher's own account (DIRECT) or a reseller's.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from adstxt_manager.check import Context, check
from openads_core.runtime import Runtime
from openads_core.tools.base import ToolSpec, money
from schain_validator import parse_serialized

from openads_buyside import demo
from openads_buyside.exchanges import exchange_domain, site_domain
from openads_buyside.tables import Aliases, Table, money_unit, num, read_table

ALIASES: Aliases = {
    "site": (
        "app url",
        "site",
        "domain",
        "site domain",
        "publisher domain",
        "site app",
        "url",
        "site name",
        "app site",
        "placement",
    ),
    "exchange": (
        "exchange",
        "supply vendor",
        "ssp",
        "supply source",
        "inventory source exchange",
        "exchange name",
        "supply partner",
        "seller",
    ),
    "seller_id": (
        "seller id",
        "publisher id",
        "supply vendor publisher id",
        "seller account id",
        "pub id",
        "exchange publisher id",
        "sid",
        "account id",
    ),
    "schain": ("schain", "supply chain", "supply chain object"),
    "impressions": ("impressions", "imps", "billable impressions", "impression"),
    "spend": (
        "spend",
        "media cost",
        "total media cost",
        "advertiser cost",
        "cost",
        "revenue",
        "total cost",
        "supply cost",
    ),
}
MAX_HOPS = 3  # a chain longer than publisher → reseller → exchange is called long


@dataclass
class Path:
    site: str
    exchange: str  # as written in the report
    exchange_domain: str | None
    seller_id: str
    impressions: float = 0.0
    spend: float = 0.0
    schain: str = ""
    status: str = "unknown"  # direct | reseller | unauthorized | unknown
    seller_type: str | None = None
    seller_name: str | None = None
    hops: int | None = None
    hops_known: bool = False
    complete: bool | None = None
    flags: list[str] = field(default_factory=list)
    action: str = "keep"
    why: str = ""

    @property
    def cpm(self) -> float | None:
        return self.spend / self.impressions * 1000 if self.impressions else None


def collect(table: Table, exchange_map: dict[str, str] | None = None) -> list[Path]:
    """One Path per (site, exchange, seller account), with its impressions and spend summed."""
    paths: dict[tuple[str, str, str], Path] = {}
    for row in table.rows:
        site = row.get("site", "").strip()
        if not site:
            continue
        site = site_domain(site) or site  # a page address and its domain are one site
        ex = row.get("exchange", "").strip()
        key = (site.lower(), ex.lower(), row.get("seller_id", "").strip())
        p = paths.get(key)
        if p is None:
            p = paths[key] = Path(site, ex, exchange_domain(ex, exchange_map), key[2])
        p.impressions += num(row, "impressions")
        p.spend += num(row, "spend")
        p.schain = p.schain or row.get("schain", "").strip()
    return list(paths.values())


def _read_schain(p: Path) -> None:
    if not p.schain:
        return
    try:
        chain = parse_serialized(p.schain)
    except Exception:
        p.flags.append("schain-unreadable")
        return
    nodes = len(chain.nodes)
    if not nodes:
        p.flags.append("schain-unreadable")
        return
    p.hops, p.hops_known = nodes, True
    p.complete = str(chain.complete).strip() == "1"
    if not p.complete:
        p.flags.append("schain-incomplete")
    if nodes > MAX_HOPS:
        p.flags.append("long-chain")


def classify(
    paths: list[Path], ctx: Context, *, max_sites: int = 25
) -> tuple[dict[str, str], list[str]]:
    """Set each path's status from the site's ads.txt. Returns {site: what its ads.txt said} and notes."""
    notes: list[str] = []
    by_site: dict[str, list[Path]] = defaultdict(list)
    for p in paths:
        by_site[p.site.lower()].append(p)
        _read_schain(p)
    ranked = sorted(by_site, key=lambda s: -sum(p.spend or p.impressions for p in by_site[s]))
    if len(ranked) > max_sites:
        notes.append(
            f"Checked the top {max_sites} of {len(ranked)} sites by spend; the rest are listed as not checked. Raise max_sites to check more."
        )
    files: dict[str, str] = {}
    for site in ranked:
        group = by_site[site]
        domain = site_domain(site)
        if domain is None:
            files[site] = "app or not a domain: app-ads.txt needs the store listing, not checked"
            continue
        if site not in ranked[:max_sites]:
            files[site] = "not checked (below the max_sites cut)"
            continue
        report = check(domain, ctx=ctx)
        if report.file is None or not report.file.records:
            files[site] = f"ads.txt not usable: {report.verdict}"
            for p in group:
                p.flags.append("no-ads-txt")
            continue
        files[site] = (
            f"{report.records} line(s), {report.direct} DIRECT, {report.reseller} RESELLER"
        )
        checks = {(c.domain.lower(), c.account_id): c for c in report.line_checks}
        listed: dict[tuple[str, str], set[str]] = defaultdict(set)
        exchanges_listed: dict[str, set[str]] = defaultdict(set)
        for r in report.file.records:
            listed[(r.domain.lower(), r.account_id)].add(r.relationship.upper())
            exchanges_listed[r.domain.lower()].add(r.relationship.upper())
        for p in group:
            if p.exchange_domain is None:
                p.flags.append("exchange-unknown")
                continue
            if not p.seller_id:
                # No seller account in the report: the most that can be said is whether the exchange is listed.
                rel = exchanges_listed.get(p.exchange_domain)
                p.status = (
                    "unauthorized" if not rel else "direct" if "DIRECT" in rel else "reseller"
                )
                p.flags.append("no-seller-id")
            else:
                rel = listed.get((p.exchange_domain, p.seller_id))
                p.status = (
                    "unauthorized" if not rel else "direct" if "DIRECT" in rel else "reseller"
                )
            line = checks.get((p.exchange_domain, p.seller_id))
            if line is not None:
                p.seller_type, p.seller_name = line.seller_type, line.seller_name
                if line.status == "mismatch":
                    p.flags.append("seller-type-mismatch")
                    if (line.seller_type or "").upper() == "INTERMEDIARY":
                        p.status = (
                            "reseller"  # ads.txt says DIRECT, the exchange says this is a middleman
                        )
                elif line.status == "not-found":
                    p.flags.append("seller-not-in-sellers-json")
            if not p.hops_known and p.status in ("direct", "reseller"):
                p.hops = 1 if p.status == "direct" else 2
    return files, notes


def recommend(paths: list[Path], keep: int = 2) -> None:
    """Mark each path keep / drop / review. Assumption: a publisher's own (DIRECT) account is the
    cheapest route to the same impression, so resellers are dropped where a direct path exists."""
    by_site: dict[str, list[Path]] = defaultdict(list)
    for p in paths:
        by_site[p.site.lower()].append(p)
    for group in by_site.values():
        if len(group) > 1:
            for p in group:
                p.flags.append("duplicate-path")
        direct = [p for p in group if p.status == "direct"]
        resell = [p for p in group if p.status == "reseller"]

        def rank(p: Path) -> tuple[float, float, float]:
            return (p.hops or 9, p.cpm if p.cpm is not None else 1e9, -p.spend)

        for p in group:
            if p.status == "unauthorized":
                p.action, p.why = (
                    "drop",
                    "not authorised in the site's ads.txt: the seller may not sell this inventory",
                )
            elif p.status == "unknown":
                p.action, p.why = "review", "could not be checked against ads.txt"
        for i, p in enumerate(sorted(direct, key=rank)):
            if i < keep:
                p.action, p.why = "keep", "the publisher's own account"
            else:
                p.action = "review"
                p.why = f"an extra direct path: the {keep} shortest and cheapest are kept. Cut it only if reach holds without it"
        for i, p in enumerate(sorted(resell, key=rank)):
            if direct:
                p.action, p.why = (
                    "drop",
                    "a reseller, and the same site is available through the publisher's own account",
                )
            elif i < keep:
                p.action, p.why = (
                    "keep",
                    "an authorised reseller; the site has no direct path in this report",
                )
            else:
                p.action, p.why = "drop", "an extra reseller path to the same site"
        for p in group:
            if p.action == "keep" and "long-chain" in p.flags:
                p.action, p.why = (
                    "review",
                    f"authorised, but the chain has {p.hops} hops (more than {MAX_HOPS})",
                )


def audit(
    table: Table,
    ctx: Context,
    *,
    currency: str | None = None,
    max_sites: int = 25,
    keep: int = 2,
    exchange_map: dict[str, str] | None = None,
    top: int = 25,
) -> dict[str, Any]:
    unstated = currency is None and table.currency is None
    currency = money_unit(currency, table)
    paths = collect(table, exchange_map)
    if not paths:
        raise ValueError("the report has no rows with a site")
    files, notes = classify(paths, ctx, max_sites=max_sites)
    recommend(paths, keep)
    has_spend = any(p.spend for p in paths)

    def weight(p: Path) -> float:
        return p.spend if has_spend else p.impressions

    total = sum(weight(p) for p in paths) or 1.0

    def share(pred: Callable[[Path], bool]) -> float:
        return sum(weight(p) for p in paths if pred(p)) / total

    unauth = [p for p in paths if p.status == "unauthorized"]
    long_ = [p for p in paths if "long-chain" in p.flags]
    dropped = [p for p in paths if p.action == "drop"]
    unit = currency if has_spend else "impressions"

    def amount(ps: list[Path]) -> str:
        v = sum(weight(p) for p in ps)
        return f"{v:,.2f} {unit}" if has_spend else f"{v:,.0f} {unit}"

    if unauth:
        verdict = f"{len(unauth)} unauthorised path(s) carrying {amount(unauth)} ({share(lambda p: p.status == 'unauthorized'):.1%} of the report): the sites' ads.txt files do not list these sellers."
    elif dropped:
        verdict = f"No unauthorised paths. {len(dropped)} path(s) worth {amount(dropped)} ({share(lambda p: p.action == 'drop'):.1%}) duplicate a better route to the same site."
    else:
        verdict = "Clean: every checked path is authorised and there is nothing to cut."
    verdict += f" {len(paths)} path(s) across {len(files)} site(s); {share(lambda p: p.status == 'direct'):.0%} direct, {share(lambda p: p.status == 'reseller'):.0%} reseller, {share(lambda p: p.status == 'unknown'):.0%} not verifiable."
    if long_:
        verdict += f" {len(long_)} path(s) have more than {MAX_HOPS} hops."

    def view(p: Path) -> dict[str, Any]:
        out: dict[str, Any] = {
            "site": p.site,
            "exchange": p.exchange,
            "exchange_domain": p.exchange_domain,
            "seller_id": p.seller_id or None,
            "status": p.status,
            "seller_type": p.seller_type,
            "seller_name": p.seller_name,
            "hops": p.hops,
            "hops_from": "schain" if p.hops_known else "estimated from ads.txt" if p.hops else None,
            "impressions": round(p.impressions),
            "action": p.action,
            "why": p.why,
            "flags": sorted(set(p.flags)),
        }
        if has_spend:
            out["spend"] = money(p.spend, currency)
            out["cpm"] = money(p.cpm, currency) if p.cpm is not None else None
        return {k: v for k, v in out.items() if v is not None}

    by_site: dict[str, list[Path]] = defaultdict(list)
    for p in paths:
        by_site[p.site].append(p)
    sites = sorted(by_site, key=lambda s: -sum(weight(p) for p in by_site[s]))
    spo = [
        {
            "site": s,
            "ads_txt": files.get(s.lower(), ""),
            "keep": [
                f"{p.exchange} ({p.seller_id or 'any seller'})"
                for p in by_site[s]
                if p.action == "keep"
            ],
            "drop": [
                f"{p.exchange} ({p.seller_id or 'any seller'}): {p.why}"
                for p in by_site[s]
                if p.action == "drop"
            ],
            "review": [
                f"{p.exchange} ({p.seller_id or 'any seller'}): {p.why}"
                for p in by_site[s]
                if p.action == "review"
            ],
        }
        for s in sites[:top]
    ]
    by_exchange: dict[str, dict[str, float]] = defaultdict(
        lambda: {"keep": 0.0, "drop": 0.0, "review": 0.0}
    )
    for p in paths:
        by_exchange[p.exchange or "(none)"][p.action] += weight(p)
    exchanges = [
        {"exchange": ex, **{k: round(v, 2) for k, v in t.items()}, "unit": unit}
        for ex, t in sorted(by_exchange.items(), key=lambda kv: -sum(kv[1].values()))
    ]
    unknown_ex = sorted({p.exchange for p in paths if "exchange-unknown" in p.flags})
    if unknown_ex:
        notes.append(
            f'No ads.txt domain known for: {", ".join(unknown_ex[:10])}. Pass exchange_map, e.g. {{"{unknown_ex[0]}": "example-exchange.com"}}.'
        )
    if any("no-seller-id" in p.flags for p in paths):
        notes.append(
            "The report has no seller / publisher ID column, so paths are judged by exchange only: an exchange counts as authorised if the site lists any account on it."
        )
    if not has_spend:
        notes.append("No spend column was found, so shares are by impressions.")
    assumptions = [
        "A DIRECT line is taken as the publisher's own account and the shortest route; resellers are cut where a direct path exists. Check deal terms and reach before blocking.",
        "Hop counts come from the schain when the report has one; otherwise DIRECT is counted as 1 hop and RESELLER as 2, which is a lower bound.",
    ]
    if has_spend and unstated:
        assumptions.append(
            "Spend is reported as USD because no currency was given; pass currency if the report uses another."
        )
    ordered = sorted(paths, key=lambda p: (p.action != "drop", -weight(p)))
    return {
        "verdict": verdict,
        "totals": {
            "paths": len(paths),
            "sites": len(files),
            "unauthorized": len(unauth),
            "to_drop": len(dropped),
            "long_chains": len(long_),
        },
        "spo_list": spo,
        "by_exchange": exchanges,
        "paths": [view(p) for p in ordered[: top * 4]],
        "notes": table.notes + notes,
        "assumptions": assumptions,
    }


def build(rt: Runtime) -> list[ToolSpec]:
    def supply_path_audit(
        report: str,
        currency: str | None = None,
        max_sites: int = 25,
        keep_per_site: int = 2,
        exchange_map: str | None = None,
    ) -> dict[str, Any]:
        """Audit the supply paths in a DSP domain / app or log-level report (buyer view).

        For each site it reads the publisher's ads.txt and the exchange's sellers.json, then says
        which paths are unauthorised, which are resellers duplicating a direct route, which chains
        are long, and which exchanges to keep per site (a simple SPO list). Changes nothing.

        report: CSV / TSV text or a file path, or "demo" for the synthetic sample. Needs a site
        column (App/URL, Site, Domain) and an exchange column (Exchange, Supply Vendor, SSP).
        A seller / publisher ID column makes the check exact; a schain column gives real hop counts.
        max_sites: how many sites (by spend) to look up; each one is a network fetch.
        keep_per_site: how many paths to keep for each site.
        exchange_map: JSON object of exchange name → ads.txt domain. Needed when the report gives
            exchange names rather than domains; no vendor list is built in.
        """
        if max_sites < 1 or keep_per_site < 1:
            raise ValueError("max_sites and keep_per_site must be at least 1")
        extra: dict[str, str] = {}
        if exchange_map:
            try:
                loaded = json.loads(exchange_map)
            except ValueError as exc:
                raise ValueError("exchange_map must be a JSON object of name → domain") from exc
            if not isinstance(loaded, dict):
                raise ValueError("exchange_map must be a JSON object of name → domain")
            extra = {str(k): str(v) for k, v in loaded.items()}
        is_demo = report.strip().lower() == "demo"
        table = read_table(
            demo.SPO_REPORT if is_demo else report,
            ALIASES,
            required=("site", "exchange"),
            what="DSP report",
        )
        ctx = Context.create(demo=is_demo, cache_dir=None) if is_demo else Context.create()
        try:
            out = audit(
                table,
                ctx,
                currency=currency,
                max_sites=max_sites,
                keep=keep_per_site,
                exchange_map=extra,
            )
        finally:
            ctx.close()
        if is_demo:
            out["notes"].insert(
                0,
                "Demo mode: a synthetic DSP report and synthetic ads.txt / sellers.json files on *.example hosts. No network was used.",
            )
        return out

    return [
        ToolSpec(
            "supply_path_audit",
            supply_path_audit,
            ("trader", "troubleshoot"),
            title="Supply path audit (SPO)",
        )
    ]
