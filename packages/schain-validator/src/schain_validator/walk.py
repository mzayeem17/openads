"""Walk a SupplyChain node by node: is each seller in that system's sellers.json, does the chain hang
together, and does it agree with the publisher's ads.txt / app-ads.txt?"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from adstxt_manager.check import Context as AdsContext
from adstxt_manager.check import check as check_ads_txt
from adstxt_manager.domains import hostname, is_domain, root_domain
from adstxt_manager.fetch import DEFAULT_TIMEOUT, SELLERS_MAX, Fetcher
from adstxt_manager.models import AdsTxt, Seller
from adstxt_manager.sellers import Sellers

from schain_validator import __version__
from schain_validator.diagram import render_diagram
from schain_validator.models import SEVERITY_ORDER, ChainReport, Finding, Hop, SellersReport, SupplyChain
from schain_validator.schain import parse_schain, serialize
from schain_validator.sellersjson import DEFAULT_EXAMPLES, validate_sellers_json

USER_AGENT = f"schain-validator/{__version__} (+https://github.com/mzayeem17/openads-core-v1/tree/main/packages/schain-validator)"
DEMO_NOTE = "Demo mode: synthetic files from fictional *.example hosts; no network was used."


def default_cache_dir() -> Path:
    env = os.environ.get("SCHAIN_CACHE_DIR", "").strip()
    return Path(env).expanduser() if env else Path.home() / ".cache" / "schain-validator"


@dataclass
class Context:
    """Shared fetcher + sellers.json cache, so several chains fetch each system's file once."""

    ads: AdsContext
    demo: bool = False

    @property
    def fetcher(self) -> Fetcher:
        return self.ads.fetcher

    @property
    def sellers(self) -> Sellers:
        return self.ads.sellers

    @classmethod
    def create(
        cls,
        *,
        demo: bool = False,
        client: httpx.Client | None = None,
        clock: Callable[[], float] | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        allow_private: bool = False,
        cache_dir: Path | None = None,
        sellers_overrides: dict[str, str] | None = None,
    ) -> Context:
        if demo and client is None:
            from schain_validator.demo import demo_client

            client, clock = demo_client()
            cache_dir = None  # never mix synthetic sellers.json into the real cache
        fetcher = Fetcher(
            client,
            timeout=timeout,
            clock=clock or time.perf_counter,
            allow_private=allow_private,
            user_agent=USER_AGENT,
        )
        if client is not None:
            fetcher._own = demo  # the demo client is ours to close; an injected one is the caller's
        sellers = Sellers(fetcher, cache_dir=cache_dir, overrides=sellers_overrides)
        return cls(AdsContext(fetcher, sellers, demo=demo), demo=demo)

    def close(self) -> None:
        self.fetcher.close()


def _f(severity: str, code: str, message: str, **kw: Any) -> Finding:
    return Finding(severity=severity, code=code, message=message, **kw)


# --- sellers.json ----------------------------------------------------------------------------------


def check_sellers_json(
    target: str,
    *,
    demo: bool = False,
    ctx: Context | None = None,
    examples: int = DEFAULT_EXAMPLES,
    **ctx_kw: Any,
) -> SellersReport:
    """Validate a sellers.json: a domain, a URL, a local file, the JSON text itself, or `demo:<domain>`."""
    t = target.strip()
    if t.lower().startswith("demo:"):
        demo, t = True, t[5:].strip()
    if t[:1] in "{[":
        return validate_sellers_json(t, target="pasted JSON", examples=examples)
    if not demo and "://" not in t and Path(t).expanduser().is_file():
        return validate_sellers_json(Path(t).expanduser().read_bytes(), target=target, examples=examples)

    if demo and ctx is not None and not ctx.demo:
        ctx = None  # a demo: target must never reach the network through a live context
    own = ctx is None
    context = ctx or Context.create(demo=demo, **ctx_kw)
    try:
        url = t if "://" in t else context.sellers.url_for(hostname(t))
        res = context.fetcher.get(url, max_bytes=SELLERS_MAX, accept="application/json, */*")
    finally:
        if own:
            context.close()
    if res.ok:
        report = validate_sellers_json(res.body, target=target, url=url, fetch=res.fetch, examples=examples)
    else:
        why = (
            "404: no sellers.json at this address"
            if res.fetch.status == 404
            else res.fetch.error or f"HTTP {res.fetch.status}"
        )
        report = SellersReport(
            verdict=f"Broken: {why}. Buyers cannot look up any seller of this system.",
            ok=False,
            target=target,
            url=url,
            fetch=res.fetch,
            findings=[
                _f(
                    "error",
                    "no-file" if res.fetch.status == 404 else "fetch-failed",
                    why,
                    where=url,
                    fix="Publish the file at https://<your domain>/sellers.json with Content-Type application/json.",
                )
            ],
            counts={"no-file" if res.fetch.status == 404 else "fetch-failed": 1},
        )
    if context.demo:
        report.notes.insert(0, DEMO_NOTE)
    return report


# --- the chain -------------------------------------------------------------------------------------


def validate_chain(
    source: str | dict[str, Any],
    *,
    site: str | None = None,
    app: str | None = None,
    ads_txt: str | None = None,
    sellers: bool = True,
    check_ads: bool = True,
    diagram: str = "text",
    demo: bool = False,
    ctx: Context | None = None,
    **ctx_kw: Any,
) -> ChainReport:
    """Parse a chain and check every node.

    source: a bid request (JSON text or dict), a schain object, a URL with `schain=`, the serialized value,
            or `demo:<name>`.
    site: the publisher's domain, to check the chain against its ads.txt. Read from site.domain if absent.
    app: the app developer's URL, or `store:<store listing URL>`, to check app-ads.txt instead.
    ads_txt: a local ads.txt file or URL to use instead of fetching the publisher's.
    diagram: 'text', 'mermaid', 'svg' or 'none'.
    """
    label = "bid request / schain object" if isinstance(source, dict) else source.strip()
    if isinstance(source, str) and source.strip().lower().startswith("demo:"):
        from schain_validator.demo import sample

        s = sample(source.strip()[5:])
        demo, source = True, s.source
        site, app = site or s.site, app or s.app
    if demo and ctx is not None and not ctx.demo:
        ctx = None
    chain = parse_schain(source)
    if len(label) > 200:
        label = label[:197] + "…"

    own = ctx is None
    context = ctx or Context.create(demo=demo, **ctx_kw)
    try:
        report = _walk(
            chain, label, site=site, app=app, ads_txt=ads_txt, sellers=sellers, check_ads=check_ads, ctx=context
        )
    finally:
        if own:
            context.close()
    if context.demo:
        report.notes.insert(0, DEMO_NOTE)
    report.diagram = render_diagram(report, diagram)
    return report


def _walk(
    chain: SupplyChain,
    label: str,
    *,
    site: str | None,
    app: str | None,
    ads_txt: str | None,
    sellers: bool,
    check_ads: bool,
    ctx: Context,
) -> ChainReport:
    findings = list(chain.findings)
    report = ChainReport(
        verdict="",
        ok=False,
        source=label,
        found_at=chain.found_at,
        complete=chain.is_complete,
        schain=chain.as_dict() if chain.nodes else {},
        serialized=serialize(chain) if chain.nodes else None,
        publisher=(site and hostname(site)) or chain.site_domain,
    )
    if not chain.nodes:
        report.findings = _sorted(findings)
        first = next((f for f in report.findings if f.severity == "error"), None)
        report.verdict = f"Broken: {first.message if first else 'no SupplyChain nodes to check.'}"
        return report

    n = len(chain.nodes)
    hops = [
        Hop(node=i, asi=node.system, sid=node.seller_id, hp=node.hp, role=_role(chain, i))
        for i, node in enumerate(chain.nodes, 1)
    ]
    found: dict[int, Seller] = {}
    if sellers:
        for hop in hops:
            seller = _lookup(hop, ctx, findings)
            if seller is not None:
                found[hop.node] = seller
        report.sellers = [i for i in ctx.sellers.infos() if i.exchange in {h.asi for h in hops}]
    else:
        report.notes.append("sellers.json lookups were skipped.")

    file = None
    if check_ads:
        file = _load_ads_txt(chain, report, findings, site=site, app=app, ads_txt=ads_txt, ctx=ctx)
    else:
        report.notes.append("ads.txt was not checked.")
    owner = (file.owner_domain if file else None) or (root_domain(report.publisher) if report.publisher else None)
    managers = {m for m, _ in file.manager_domains} if file else set()

    if not chain.is_complete and chain.complete in (0, "0", False):
        findings.append(
            _f(
                "warning",
                "incomplete-chain",
                "complete=0: the chain does not go back to the inventory owner, so a buyer cannot verify where the "
                "impression came from. Some buyers filter or discount incomplete chains.",
                fix="Ask the first system in the path to send its node, so every hop is listed and complete can be 1.",
            )
        )

    for hop, node in zip(hops, chain.nodes, strict=True):
        i, seller = hop.node, found.get(hop.node)
        prev = hops[i - 2] if i > 1 else None
        if seller is not None and hop.seller == "found":
            _check_type(chain, hop, seller, prev, findings)
            if node.name or node.domain:
                _check_inline(hop, node.name, node.domain, seller, findings)
            if (
                i == 1
                and chain.is_complete
                and owner
                and seller.domain
                and (seller.seller_type or "") != "INTERMEDIARY"
            ):
                sd = root_domain(seller.domain)
                if sd != owner and sd not in managers:
                    findings.append(
                        _f(
                            "warning",
                            "owner-mismatch",
                            f"Node 1 should be the inventory owner's account, but {hop.asi} lists sid {hop.sid} as "
                            f"{seller.name or 'a seller'} ({seller.domain}); the publisher is {owner}.",
                            node=1,
                            assumption=True,
                        )
                    )
        if file is not None and is_domain(hop.asi) and hop.sid:
            _check_ads(hop, file, report, findings, first=i == 1 and chain.is_complete, last=i == n)

    for hop in hops:
        mine = [f.severity for f in findings if f.node == hop.node]
        hop.status = "error" if "error" in mine else "warning" if "warning" in mine else "ok"
    report.hops = hops
    report.findings = _sorted(findings)
    report.verdict, report.ok = _verdict(report, found, sellers, file is not None)
    return report


def _role(chain: SupplyChain, i: int) -> str:
    node = chain.nodes[i - 1]
    if i == 1:
        return f"{'Publisher' if chain.is_complete else 'Unknown upstream'} → {node.system}"
    return f"{chain.nodes[i - 2].system} → {node.system}"


def _sorted(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (SEVERITY_ORDER[f.severity], f.node or 0))


def _lookup(hop: Hop, ctx: Context, findings: list[Finding]) -> Seller | None:
    if not is_domain(hop.asi) or not hop.sid:
        return None
    info, index = ctx.sellers.get(hop.asi)
    hop.sellers_json = info.status
    if info.status != "ok":
        why = {
            "missing": "does not publish a sellers.json",
            "unreachable": "did not answer",
            "invalid": "serves a sellers.json that cannot be read",
        }[info.status]
        findings.append(
            _f(
                "warning",
                "no-sellers-json",
                f"Node {hop.node}: {hop.asi} {why} ({info.error or info.status}), so sid {hop.sid} cannot be verified.",
                node=hop.node,
                where=info.url,
            )
        )
        return None
    seller = index.get(hop.sid)
    if seller is None:
        near = next((s for s in index if s.lower() == hop.sid.lower()), None)
        hop.seller = "not-found"
        findings.append(
            _f(
                "error",
                "sid-not-in-sellers-json",
                f"Node {hop.node}: sid {hop.sid} is not in {hop.asi}'s sellers.json ({info.sellers:,} sellers). "
                "Buyers cannot tell who was paid at this hop.",
                node=hop.node,
                where=info.url,
                fix=f"The file has {near!r}; seller IDs are case-sensitive." if near else None,
            )
        )
        return None
    hop.seller_type = seller.seller_type
    hop.is_passthrough = seller.is_passthrough
    if seller.is_confidential:
        hop.seller = "confidential"
        findings.append(
            _f(
                "warning",
                "confidential-seller",
                f"Node {hop.node}: {hop.asi} lists sid {hop.sid} as confidential, so the buyer cannot see who this "
                "seller is. Many buyers avoid confidential sellers.",
                node=hop.node,
            )
        )
    else:
        hop.seller = "found"
        hop.seller_name, hop.seller_domain = seller.name, seller.domain
    if seller.is_passthrough:
        findings.append(
            _f(
                "info",
                "passthrough-seller",
                f"Node {hop.node}: sid {hop.sid} is a passthrough seller on {hop.asi}: the upstream supplier keeps "
                "control of its account with the buyer's platform.",
                node=hop.node,
            )
        )
    return seller


def _check_type(chain: SupplyChain, hop: Hop, seller: Seller, prev: Hop | None, findings: list[Finding]) -> None:
    st = seller.seller_type or ""
    who = f"{seller.name or 'the seller'} ({seller.domain})" if seller.domain else (seller.name or "the seller")
    if prev is None:
        if chain.is_complete and st == "INTERMEDIARY":
            findings.append(
                _f(
                    "error",
                    "first-node-not-publisher",
                    f"complete=1 means node 1 is the inventory owner's own account, but {hop.asi} lists sid "
                    f"{hop.sid} as INTERMEDIARY: {who}. A hop before it is missing.",
                    node=1,
                    fix="Add the missing upstream node(s), or set complete to 0.",
                )
            )
        elif not chain.is_complete and st == "PUBLISHER":
            findings.append(
                _f(
                    "info",
                    "could-be-complete",
                    f"complete=0, but node 1 is a PUBLISHER account ({who}) on {hop.asi}. If that is the inventory "
                    "owner, the chain is complete and can say so.",
                    node=1,
                    assumption=True,
                )
            )
        return
    if st == "PUBLISHER":
        findings.append(
            _f(
                "error",
                "reseller-node-is-publisher",
                f"Node {hop.node} says {prev.asi} sells through {hop.asi} with sid {hop.sid}, but {hop.asi} lists "
                f"that ID as PUBLISHER: {who}. A publisher account cannot sit after the first node.",
                node=hop.node,
                fix="Check that the sid belongs to the previous system; the chain may be copied from another request.",
            )
        )
        return
    if seller.domain and is_domain(prev.asi) and root_domain(seller.domain) != root_domain(prev.asi):
        findings.append(
            _f(
                "warning",
                "link-mismatch",
                f"Node {hop.node}: the previous system is {prev.asi}, but {hop.asi} lists sid {hop.sid} as {who}. "
                "The two hops do not link up, unless both domains belong to the same company.",
                node=hop.node,
                assumption=True,
            )
        )


def _check_inline(hop: Hop, name: Any, domain: Any, seller: Seller, findings: list[Finding]) -> None:
    same_name = not name or str(name).strip().lower() == (seller.name or "").strip().lower()
    same_domain = not domain or str(domain).strip().lower() == (seller.domain or "").strip().lower()
    if same_name and same_domain:
        findings.append(
            _f(
                "info",
                "redundant-name-domain",
                f"Node {hop.node} repeats name/domain that {hop.asi}'s sellers.json already has. The spec says to "
                "leave them out in that case.",
                node=hop.node,
                fix="Drop `name` and `domain` from the node.",
            )
        )
    else:
        findings.append(
            _f(
                "warning",
                "name-domain-conflict",
                f"Node {hop.node} says {name or '—'} / {domain or '—'}, but {hop.asi}'s sellers.json says "
                f"{seller.name or '—'} / {seller.domain or '—'} for sid {hop.sid}.",
                node=hop.node,
                fix="Drop `name` and `domain` from the node, or correct the sid.",
            )
        )


def _load_ads_txt(
    chain: SupplyChain,
    report: ChainReport,
    findings: list[Finding],
    *,
    site: str | None,
    app: str | None,
    ads_txt: str | None,
    ctx: Context,
) -> AdsTxt | None:
    if ads_txt:
        target = ads_txt
    elif app:
        target = app if app.split(":", 1)[0] in ("store", "app") or app.startswith("bundle=") else f"app:{app}"
    elif site:
        target = hostname(site)
    elif chain.site_domain:
        target = chain.site_domain
    elif chain.app_store_url:
        target = f"store:{chain.app_store_url}"
    else:
        if chain.app_bundle:
            report.notes.append(
                f"The request is for app {chain.app_bundle}. Pass the developer URL (app=…) or the store listing "
                "(app=store:<url>) to check its app-ads.txt."
            )
        else:
            report.notes.append("ads.txt was not checked: pass the publisher's domain (site=…) to check it.")
        return None
    r = check_ads_txt(target, ctx=ctx.ads, sellers=False)
    report.ads_txt_target, report.ads_txt_url = target, r.url
    if r.file is None:
        report.ads_txt_status = r.verdict
        findings.append(
            _f(
                "warning",
                "no-ads-txt",
                f"Could not read the publisher's {r.kind} for {target}: {r.verdict}",
                where=r.url or target,
            )
        )
        return None
    report.ads_txt_status = f"{r.kind}: {len(r.file.real_records)} authorised seller line(s)"
    return r.file


def _check_ads(
    hop: Hop, file: AdsTxt, report: ChainReport, findings: list[Finding], *, first: bool, last: bool
) -> None:
    rels = {r.relationship for r in file.real_records if r.valid_relationship and r.key == (hop.asi, hop.sid)}
    near = False
    if not rels:
        rels = {
            r.relationship
            for r in file.real_records
            if r.valid_relationship and r.domain.lower() == hop.asi and r.account_id.lower() == hop.sid.lower()
        }
        near = bool(rels)
    kind, where = file.kind, report.ads_txt_url or report.ads_txt_target
    if not rels:
        hop.ads_txt = "not-listed"
        if last:
            findings.append(
                _f(
                    "error",
                    "seller-not-authorized",
                    f"Node {hop.node} is the final seller, but {report.ads_txt_target}'s {kind} does not list "
                    f"{hop.asi}, {hop.sid}. Buyers will treat this request as unauthorised.",
                    node=hop.node,
                    where=where,
                    fix=f"If the path is real, the publisher adds: {hop.asi}, {hop.sid}, "
                    f"{'DIRECT' if first else 'RESELLER'}",
                )
            )
        else:
            findings.append(
                _f(
                    "warning",
                    "node-not-in-ads-txt",
                    f"Node {hop.node}: {report.ads_txt_target}'s {kind} does not list {hop.asi}, {hop.sid}. Buyers "
                    "that check every hop will not trust this path.",
                    node=hop.node,
                    where=where,
                    assumption=True,
                )
            )
        return
    hop.ads_txt = "both" if len(rels) > 1 else ("DIRECT" if "DIRECT" in rels else "RESELLER")
    if near:
        findings.append(
            _f(
                "warning",
                "sid-case-mismatch",
                f"Node {hop.node}: {kind} lists {hop.asi}, {hop.sid} with different letter case. Account IDs are "
                "case-sensitive.",
                node=hop.node,
                where=where,
            )
        )
    if first and rels == {"RESELLER"}:
        findings.append(
            _f(
                "warning",
                "relationship-mismatch",
                f"Node 1 is the owner's own account on {hop.asi}, but {kind} lists it as RESELLER.",
                node=hop.node,
                where=where,
                fix=f"If the publisher controls the account, list it as: {hop.asi}, {hop.sid}, DIRECT",
            )
        )
    elif not first and hop.node > 1 and rels == {"DIRECT"}:
        findings.append(
            _f(
                "warning",
                "relationship-mismatch",
                f"Node {hop.node} is an intermediary's account on {hop.asi}, but {kind} lists it as DIRECT. DIRECT "
                "means the publisher controls the account itself.",
                node=hop.node,
                where=where,
                fix=f"List it as: {hop.asi}, {hop.sid}, RESELLER",
            )
        )


def _verdict(report: ChainReport, found: dict[int, Seller], sellers: bool, ads: bool) -> tuple[str, bool]:
    errors, warnings = report.count("error"), report.count("warning")
    n = len(report.hops)
    start = report.hops[0].seller_name if report.complete and report.hops[0].seller == "found" else None
    start = (
        start
        or (report.publisher if report.complete else None)
        or ("Publisher" if report.complete else "unknown upstream")
    )
    path = " → ".join([start, *[h.asi or "?" for h in report.hops], "buyer"])
    hops = f"{n} hop{'s' if n != 1 else ''}"
    if errors:
        first = next(f for f in report.findings if f.severity == "error")
        msg = first.message.removeprefix(f"Node {first.node}: ")
        more = f" (+{errors - 1} more error{'s' if errors > 2 else ''})" if errors > 1 else ""
        if first.node:
            h = report.hops[first.node - 1]
            return f"Broken at node {first.node} ({h.asi or '?'}, sid {h.sid or '?'}): {msg}{more}", False
        return f"Invalid chain: {msg}{more}", False
    checked = []
    if sellers:
        checked.append(
            "every seller is in its system's sellers.json" if len(found) == n else "not every seller could be looked up"
        )
    if ads:
        checked.append("the final seller is authorised in the publisher's ads.txt")
    detail = f"{hops}, {' and '.join(checked)}" if checked else hops
    if not report.complete:
        return f"Incomplete chain (complete=0) with {warnings} warning(s): {detail}. Path: {path}.", True
    if warnings:
        return f"Verified with {warnings} warning(s): {detail}. Path: {path}.", True
    return f"Verified: {detail}. Path: {path}.", True
