"""Check one ads.txt / app-ads.txt target end to end and lead with a verdict."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from adstxt_manager.apps import is_store_url, read_store_listing
from adstxt_manager.crosscheck import crosscheck
from adstxt_manager.domains import app_ads_hosts, hostname, is_domain, root_domain
from adstxt_manager.fetch import BLOCKED_STATUSES, DEFAULT_TIMEOUT, Fetcher, Result
from adstxt_manager.models import SEVERITY_ORDER, AdsTxt, Fetch, Finding, Kind, LineCheck, Report, SellersInfo
from adstxt_manager.parse import parse_ads_txt
from adstxt_manager.sellers import Sellers
from adstxt_manager.validate import validate


def default_cache_dir() -> Path:
    env = os.environ.get("ADSTXT_CACHE_DIR", "").strip()
    return Path(env).expanduser() if env else Path.home() / ".cache" / "adstxt-manager"


@dataclass
class Context:
    """Shared fetcher + sellers.json cache, so a bulk run fetches each exchange once."""

    fetcher: Fetcher
    sellers: Sellers
    demo: bool = False
    notes: list[str] = field(default_factory=list)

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
            from adstxt_manager.demo import demo_client

            client, clock = demo_client()
            cache_dir = None  # never mix synthetic sellers.json into the real cache
        fetcher = Fetcher(client, timeout=timeout, clock=clock or time.perf_counter, allow_private=allow_private)
        return cls(fetcher, Sellers(fetcher, cache_dir=cache_dir, overrides=sellers_overrides), demo=demo)

    def close(self) -> None:
        self.fetcher.close()


def check(
    target: str,
    *,
    app: bool | None = None,
    sellers: bool = True,
    site: str | None = None,
    demo: bool = False,
    ctx: Context | None = None,
    **ctx_kw: object,
) -> Report:
    """Check a target: a domain, an ads.txt URL, a local file, `store:<store URL>`, `app:<developer url>`,
    `bundle=<developer url>` or `demo:<target>`.

    `app=True` looks for app-ads.txt on the developer domain. `sellers=False` skips the sellers.json cross-check.
    """
    t = target.strip()
    if t.lower().startswith("demo:"):
        demo, t = True, t[5:].strip()
    if demo and ctx is not None and not ctx.demo:
        ctx = None  # a demo: target must never reach the network through a live context
    own = ctx is None
    context = ctx or Context.create(demo=demo, **ctx_kw)  # type: ignore[arg-type]
    try:
        report = _check(t, app=app, sellers=sellers, site=site, ctx=context)
    finally:
        if own:
            context.close()
    report.target = target
    if context.demo:
        report.notes.insert(0, "Demo mode: synthetic files from fictional *.example hosts; no network was used.")
    return report


def _check(t: str, *, app: bool | None, sellers: bool, site: str | None, ctx: Context) -> Report:
    notes: list[str] = []
    path = Path(t).expanduser()
    if not t.lower().startswith(("http://", "https://", "app:")) and "=" not in t and path.is_file():
        kind: Kind = "app-ads.txt" if (app or "app-ads" in path.name.lower()) else "ads.txt"
        doc = parse_ads_txt(path.read_bytes(), kind)
        notes.append(f"Read from local file {path.name}.")
        return _evaluate(t, doc, None, [], site=site, host=site, sellers=sellers, ctx=ctx, notes=notes)

    dev_url: str | None = None
    if t.lower().startswith("store:"):
        t, app = t[6:].strip(), True
        forced_store = True
    else:
        forced_store = False
    if t.lower().startswith("app:"):
        dev_url, app = t[4:].strip(), True
    elif "=" in t and not t.lower().startswith(("http://", "https://")):
        bundle, dev_url = (p.strip() for p in t.split("=", 1))
        app = True
        notes.append(f"Bundle {bundle}: developer URL {dev_url}.")
    elif (
        forced_store
        or is_store_url(t)
        or (app and t.lower().startswith(("http://", "https://")) and not t.lower().endswith(".txt"))
    ):
        listing = read_store_listing(t, ctx.fetcher)
        if listing.error or not listing.developer_url:
            return _fail(t, "app-ads.txt", "store-page", listing.error or "No developer URL on the store page.")
        dev_url, app = listing.developer_url, True
        notes.append(
            f"Store listing: developer URL {dev_url}"
            + (f", bundle {listing.bundle_id}" if listing.bundle_id else "")
            + (f", store ID {listing.store_id}" if listing.store_id else "")
            + "."
        )

    if dev_url is not None:
        if not is_domain(hostname(dev_url)):
            return _fail(t, "app-ads.txt", "bad-input", f"{dev_url!r} is not a website URL.")
        hosts = app_ads_hosts(dev_url)
        res: Result | None = None
        for i, host in enumerate(hosts):
            res = ctx.fetcher.get_https_first(host, "/app-ads.txt")
            if res.fetch.status != 404 or i == len(hosts) - 1:
                if i:
                    notes.append(f"No app-ads.txt on {hosts[0]}; used the parent domain {host} (app-ads.txt rules).")
                break
        assert res is not None
        return _from_result(
            t,
            res,
            "app-ads.txt",
            host=hostname(res.fetch.final_url or res.fetch.url),
            site=site or root_domain(dev_url),
            sellers=sellers,
            ctx=ctx,
            notes=notes,
        )

    if t.lower().startswith(("http://", "https://")):
        kind = "app-ads.txt" if (app or t.lower().rstrip("/").endswith("app-ads.txt")) else "ads.txt"
        res = ctx.fetcher.get(t)
        return _from_result(
            t, res, kind, host=hostname(t), site=site or root_domain(t), sellers=sellers, ctx=ctx, notes=notes
        )

    host = hostname(t)
    if not is_domain(host):
        return _fail(
            t,
            "ads.txt",
            "bad-input",
            "Give a domain (acme.com), an ads.txt URL, a file path, store:<store URL> or app:<developer URL>.",
        )
    kind = "app-ads.txt" if app else "ads.txt"
    if app:
        return _check(f"app:https://{host}/", app=True, sellers=sellers, site=site, ctx=ctx)
    root = root_domain(host)
    res = ctx.fetcher.get_https_first(root, "/ads.txt")
    if host != root and res.ok:
        root_doc = parse_ads_txt(res.body, kind)
        declared = {hostname(v) for v in root_doc.var("SUBDOMAIN")}
        if host in declared:
            notes.append(f"{root} declares SUBDOMAIN={host}; checking the subdomain's own file.")
            sub = ctx.fetcher.get_https_first(host, "/ads.txt")
            return _from_result(t, sub, kind, host=host, site=site or root, sellers=sellers, ctx=ctx, notes=notes)
        notes.append(
            f"{host} is not declared with SUBDOMAIN= in {root}/ads.txt, so the root file applies (ads.txt 1.1 §5.5)."
        )
    return _from_result(t, res, kind, host=root, site=site or root, sellers=sellers, ctx=ctx, notes=notes)


def _fail(target: str, kind: Kind, code: str, why: str) -> Report:
    return Report(
        verdict=f"Could not check: {why}",
        ok=False,
        target=target,
        kind=kind,
        findings=[Finding(severity="error", code=code, message=why)],
    )


def _from_result(
    target: str, res: Result, kind: Kind, *, host: str, site: str, sellers: bool, ctx: Context, notes: list[str]
) -> Report:
    f = res.fetch
    pre: list[Finding] = []
    name = kind
    url = f.final_url or f.url

    def broken(code: str, message: str, fix: str | None = None) -> Report:
        err = Finding(severity="error", code=code, message=message, fix=fix)
        return _broken(target, kind, url, f, [*pre, err], notes)

    if f.redirects:
        outside = [u for u in f.redirects if root_domain(hostname(u)) != root_domain(hostname(f.url))]
        notes.append(f"Followed {len(f.redirects)} redirect(s) to {f.redirects[-1]}.")
        if outside and not f.error:
            pre.append(
                Finding(
                    severity="info",
                    code="delegated",
                    message=f"Served from another domain ({hostname(outside[0])}); one off-domain "
                    "redirect is allowed (ads.txt 1.1 §3.1).",
                )
            )
    if f.url.startswith("http://") and not target.startswith("http://"):
        pre.append(
            Finding(
                severity="warning",
                code="http-only",
                message=f"{name} is only reachable over plain HTTP.",
                fix="Serve it over HTTPS; crawlers prefer HTTPS and may skip HTTP-only files.",
            )
        )
    if res.unreachable or res.timed_out:
        return broken("unreachable", f"{host} did not answer ({f.error}).")
    if f.error:
        return broken("redirect-not-allowed" if "redirect" in f.error.lower() else "fetch-failed", f.error)
    if f.status == 404:
        return broken(
            "not-found",
            f"No {name} on {host} (404). The spec reads this as 'no restrictions', but most buyers now "
            f"skip inventory without an {name}.",
            f"Publish /{name} at the root of {host}.",
        )
    if f.status in BLOCKED_STATUSES:
        return broken(
            "restricted",
            f"{name} is restricted: {host} refused this tool (HTTP {f.status}). A buyer's crawler may be "
            "refused too, or a bot filter may let known crawlers through; this check cannot tell which.",
            "Allow anonymous GET for this path, including from crawler user agents and data-centre IPs.",
        )
    if f.status is None or not 200 <= f.status < 300:
        return broken("http-error", f"{name} returned HTTP {f.status}.")
    ctype = (f.content_type or "").split(";")[0].strip().lower()
    body_start = res.body.lstrip()[:200].lower()
    if body_start.startswith((b"<!doctype", b"<html", b"<?xml", b"<head", b"<body")):
        return broken(
            "html-not-adstxt",
            f"{name} returned an HTML/XML page with status {f.status}, not a text file (a 'soft 404').",
            f"Serve the real /{name} as text/plain, or return 404 if there is none.",
        )
    if ctype != "text/plain":
        pre.append(
            Finding(
                severity="error",
                code="wrong-content-type",
                message=f"Content-Type is {f.content_type or 'missing'}; the spec says anything but "
                "text/plain is an error and the content is ignored.",
                fix="Serve it with 'Content-Type: text/plain; charset=utf-8'.",
            )
        )
    doc = parse_ads_txt(res.body, kind)
    return _evaluate(target, doc, url, pre, site=site, host=host, sellers=sellers, ctx=ctx, notes=notes, fetch=res)


def _broken(target: str, kind: Kind, url: str, f: Fetch, findings: list[Finding], notes: list[str]) -> Report:
    findings.sort(key=lambda x: SEVERITY_ORDER[x.severity])
    first = next(x for x in findings if x.severity == "error")
    return Report(
        verdict=f"Broken: {first.message}",
        ok=False,
        target=target,
        kind=kind,
        url=url,
        fetch=f,
        findings=findings,
        notes=notes,
    )


def _evaluate(
    target: str,
    doc: AdsTxt,
    url: str | None,
    pre: list[Finding],
    *,
    site: str | None,
    host: str | None,
    sellers: bool,
    ctx: Context,
    notes: list[str],
    fetch: Result | None = None,
) -> Report:
    findings = pre + doc.findings + validate(doc, host)
    checks: list[LineCheck] = []
    infos: list[SellersInfo] = []
    if sellers and doc.real_records:
        checks, more, infos = crosscheck(doc, ctx.sellers, site=site)
        findings += more
    elif not sellers:
        notes.append("sellers.json cross-check skipped.")
    findings.sort(key=lambda x: (SEVERITY_ORDER[x.severity], x.line or 0))
    real = doc.real_records
    variables: dict[str, list[str]] = {}
    for v in doc.variables:
        variables.setdefault(v.name, []).append(v.value)
    report = Report(
        verdict="",
        ok=False,
        target=target,
        kind=doc.kind,
        url=url,
        fetch=fetch.fetch if fetch else None,
        records=len(real),
        direct=sum(1 for r in real if r.relationship == "DIRECT"),
        reseller=sum(1 for r in real if r.relationship == "RESELLER"),
        exchanges=len({r.domain for r in real}),
        variables=variables,
        findings=findings,
        line_checks=checks,
        sellers=infos,
        notes=notes,
        file=doc,
    )
    report.verdict, report.ok = _verdict(report)
    return report


def _verdict(r: Report) -> tuple[str, bool]:
    errors, warnings = r.count("error"), r.count("warning")
    shape = (
        f"{r.records} authorised line(s) ({r.direct} DIRECT, {r.reseller} RESELLER) across {r.exchanges} exchange(s)"
    )
    verified = [c for c in r.line_checks if c.status in ("ok", "confidential")]
    if r.line_checks:
        shape += f"; {len(verified)}/{len(r.line_checks)} verified in sellers.json"
    top = next((f for f in r.findings if f.severity in ("error", "warning")), None)
    if errors:
        return f"Invalid: {errors} error(s), {warnings} warning(s). First: {top.message if top else ''} {shape}.", False
    if warnings:
        return f"Valid with {warnings} warning(s). Top one: {top.message if top else ''} {shape}.", True
    if r.records == 0 and r.file is not None and any(rec.is_placeholder for rec in r.file.records):
        what = "app" if r.kind == "app-ads.txt" else "site"
        return f"Looks good: placeholder file, so no seller is authorised for this {what}.", True
    return f"Looks good: {shape}.", True
