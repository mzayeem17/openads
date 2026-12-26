"""Command line: `adstxt-manager check <domain>` and friends."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Annotated

import typer

from adstxt_manager import __version__
from adstxt_manager.adagents import check_adagents
from adstxt_manager.check import Context, check, default_cache_dir
from adstxt_manager.models import AdsTxt

app = typer.Typer(help="ads.txt / app-ads.txt manager. OpenAds by Zayeem.", no_args_is_help=True, add_completion=False)

Demo = Annotated[bool, typer.Option("--demo", help="Use the synthetic demo world (no network)")]
Json = Annotated[bool, typer.Option("--json", help="Print JSON")]
SellersUrl = Annotated[
    list[str] | None, typer.Option("--sellers-url", help="Override a sellers.json location: domain=url")
]


def _version(value: bool) -> None:
    if value:
        typer.echo(f"adstxt-manager {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Show the version.")
    ] = False,
) -> None:
    """Validate ads.txt / app-ads.txt against ads.txt 1.1 and sellers.json, in bulk, with diffs and cleanups."""


def _ctx(
    demo: bool, sellers_url: list[str] | None, no_cache: bool, allow_private: bool = False, timeout: float = 10.0
) -> Context:
    overrides = {}
    for item in sellers_url or []:
        if "=" not in item:
            raise typer.BadParameter("use domain=url", param_hint="--sellers-url")
        k, v = item.split("=", 1)
        overrides[k.strip()] = v.strip()
    return Context.create(
        demo=demo,
        cache_dir=None if no_cache else default_cache_dir(),
        sellers_overrides=overrides,
        allow_private=allow_private,
        timeout=timeout,
    )


def _read(path_or_dash: str) -> str:
    return sys.stdin.read() if path_or_dash == "-" else Path(path_or_dash).read_text(encoding="utf-8")


def _load_doc(source: str, ctx: Context, app: bool | None) -> AdsTxt:
    """A local file, or a target fetched now."""
    r = check(source, ctx=ctx, sellers=False, app=app)
    if r.file is None:
        raise typer.BadParameter(f"{source}: {r.verdict}")
    return r.file


@app.command("check")
def check_cmd(
    targets: Annotated[
        list[str],
        typer.Argument(
            help="Domain, ads.txt URL, file, store:<url>, app:<developer url>, bundle=<developer url> or demo:<target>"
        ),
    ],
    app_: Annotated[bool, typer.Option("--app", help="Look for app-ads.txt (developer domain)")] = False,
    no_sellers: Annotated[bool, typer.Option("--no-sellers", help="Skip the sellers.json cross-check")] = False,
    site: Annotated[str | None, typer.Option(help="Site domain the file belongs to (for local files)")] = None,
    lines: Annotated[bool, typer.Option("--lines", help="Show every line's sellers.json result")] = False,
    quiet: Annotated[bool, typer.Option("--quiet", "-q", help="Hide info findings")] = False,
    demo: Demo = False,
    as_json: Json = False,
    sellers_url: SellersUrl = None,
    no_cache: Annotated[bool, typer.Option("--no-cache", help="Do not cache sellers.json on disk")] = False,
    allow_private: Annotated[bool, typer.Option(help="Allow localhost / private IPs")] = False,
    timeout: Annotated[float, typer.Option(help="Per-request timeout in seconds")] = 10.0,
) -> None:
    """Check one or more ads.txt / app-ads.txt files. Exit code 1 if any file has errors."""
    from adstxt_manager.render import render_report

    ctx = _ctx(demo or any(t.startswith("demo:") for t in targets), sellers_url, no_cache, allow_private, timeout)
    reports = []
    try:
        for t in targets:
            reports.append(check(t, ctx=ctx, app=app_ or None, sellers=not no_sellers, site=site))
    finally:
        ctx.close()
    if ctx.demo:
        for r in reports:
            note = "Demo mode: synthetic files from fictional *.example hosts; no network was used."
            if note not in r.notes:
                r.notes.insert(0, note)
    if as_json:
        data = [r.model_dump(exclude_none=True) for r in reports]
        typer.echo(json.dumps(data[0] if len(data) == 1 else data, indent=2))
    else:
        typer.echo("\n\n".join(render_report(r, show_info=not quiet, show_lines=lines) for r in reports))
    if not all(r.ok for r in reports):
        raise typer.Exit(1)


@app.command()
def bulk(
    targets_file: Annotated[
        str | None,
        typer.Argument(help="File with one target per line (or CSV, first column); - for stdin. Optional with --demo"),
    ] = None,
    csv_out: Annotated[Path | None, typer.Option("--csv", help="Write a CSV report here")] = None,
    workers: Annotated[int, typer.Option(help="Parallel checks")] = 8,
    app_: Annotated[bool, typer.Option("--app", help="Targets are app developer domains")] = False,
    no_sellers: Annotated[bool, typer.Option("--no-sellers")] = False,
    demo: Demo = False,
    as_json: Json = False,
    sellers_url: SellersUrl = None,
    no_cache: Annotated[bool, typer.Option("--no-cache")] = False,
) -> None:
    """Check many domains or apps at once (sellers.json is fetched once per exchange)."""
    from adstxt_manager.bulk import check_many, read_targets, row, summary, to_csv

    if targets_file is None and demo:
        from adstxt_manager.demo import TARGETS

        targets = [f"demo:{t}" for t in TARGETS]
    else:
        targets = read_targets(_read(targets_file or "-"))
    if not targets:
        raise typer.BadParameter("no targets found", param_hint="TARGETS_FILE")
    ctx = _ctx(demo, sellers_url, no_cache)

    def progress(done: int, total: int, r: object) -> None:
        if not as_json:
            typer.echo(f"\r  checked {done}/{total}" + ("\n" if done == total else ""), nl=False, err=True)

    try:
        reports = check_many(
            targets, ctx=ctx, workers=workers, sellers=not no_sellers, app=app_ or None, progress=progress
        )
    finally:
        ctx.close()
    if not as_json:
        typer.echo("", err=True)
    summ = summary(reports)
    if csv_out:
        csv_out.write_text(to_csv(reports), encoding="utf-8")
    if as_json:
        typer.echo(json.dumps({"summary": summ, "results": [row(r) for r in reports]}, indent=2, default=str))
    else:
        typer.echo(str(summ["verdict"]))
        width = min(60, max(len(r.target) for r in reports))
        for r in reports:
            mark = "✓" if r.ok else "✗"
            name = r.target if len(r.target) <= width else r.target[: width - 1] + "…"
            typer.echo(
                f"  {mark} {name:{width}} {r.records:>4} lines  {r.count('error'):>2}E {r.count('warning'):>2}W  "
                f"{r.verdict[:70]}"
            )
        if summ["top_issues"]:
            typer.echo("Top issues: " + ", ".join(f"{c} ×{n}" for c, n in summ["top_issues"]))  # type: ignore[attr-defined]
        if csv_out:
            typer.echo(f"CSV written to {csv_out}")
    if summ["valid"] != summ["checked"]:
        raise typer.Exit(1)


@app.command()
def diff(
    old: Annotated[str, typer.Argument(help="Old file path or target")],
    new: Annotated[str, typer.Argument(help="New file path or target")],
    app_: Annotated[bool, typer.Option("--app")] = False,
    demo: Demo = False,
    as_json: Json = False,
) -> None:
    """Show which authorised sellers and variables changed between two files. Exit 1 if anything changed."""
    from adstxt_manager.diff import diff as do_diff
    from adstxt_manager.render import render_diff

    ctx = _ctx(demo, None, True)
    try:
        a = _load_doc(old, ctx, app_ or None)
        b = _load_doc(new, ctx, app_ or None)
    finally:
        ctx.close()
    d = do_diff(a, b)
    typer.echo(d.model_dump_json(indent=2) if as_json else render_diff(d))
    if d.changed:
        raise typer.Exit(1)


@app.command()
def monitor(
    targets: Annotated[
        list[str] | None, typer.Argument(help="Targets, or @file with one target per line. Optional with --demo")
    ] = None,
    store: Annotated[Path, typer.Option(help="Snapshot folder")] = Path("snapshots"),
    required: Annotated[Path | None, typer.Option(help="Lines that must stay present (ads.txt syntax)")] = None,
    webhook: Annotated[
        str | None, typer.Option(help="Post alerts here (Slack-compatible). Env: ADSTXT_WEBHOOK_URL")
    ] = None,
    demo: Demo = False,
    as_json: Json = False,
) -> None:
    """Snapshot files, diff against the last run and alert. Exit 2 on critical alerts, 1 on warnings (for cron)."""
    from adstxt_manager.bulk import read_targets
    from adstxt_manager.monitor import monitor as run
    from adstxt_manager.monitor import post_webhook, read_required

    items: list[str] = []
    if not targets and demo:
        targets = ["demo:acme-news.example", "demo:northwind-sports.example"]
    if not targets:
        raise typer.BadParameter("give at least one target", param_hint="TARGETS")
    for t in targets:
        items += read_targets(_read(t[1:])) if t.startswith("@") else [t]
    req = read_required(required.read_text(encoding="utf-8")) if required else None
    seed = None
    if demo:
        from adstxt_manager.demo import ACME_PREVIOUS

        seed = {"demo:acme-news.example": ACME_PREVIOUS}
    ctx = _ctx(demo, None, True)
    try:
        results = run(items, store, required=req, ctx=ctx, seed=seed)
    finally:
        ctx.close()
    alerts = [a for r in results for a in r.alerts]
    hook = webhook or os.environ.get("ADSTXT_WEBHOOK_URL", "").strip() or None
    if hook and alerts:
        status = post_webhook(hook, alerts)
        if not as_json:
            typer.echo(f"Webhook: HTTP {status}")
    if as_json:
        typer.echo(json.dumps([r.model_dump(exclude_none=True) for r in results], indent=2))
    else:
        for r in results:
            typer.echo(
                f"{r.target}: {r.diff.verdict if r.diff else 'first snapshot saved.' if r.fetched else r.verdict}"
            )
            for a in r.alerts:
                typer.echo(f"  [{a.level.upper()}] {a.message}")
    if any(a.level == "critical" for a in alerts):
        raise typer.Exit(2)
    if any(a.level == "warning" for a in alerts):
        raise typer.Exit(1)


@app.command()
def cleanup(
    target: Annotated[str, typer.Argument(help="File path or target")],
    usage: Annotated[
        Path | None, typer.Option(help="CSV of domain,account_id,impressions to find unused lines")
    ] = None,
    out: Annotated[Path | None, typer.Option(help="Write the cleaned file here")] = None,
    app_: Annotated[bool, typer.Option("--app")] = False,
    demo: Demo = False,
    as_json: Json = False,
    sellers_url: SellersUrl = None,
    no_cache: Annotated[bool, typer.Option("--no-cache")] = False,
) -> None:
    """Suggest removals and fixes (duplicates, typos, mismatches, dead exchanges, unused resellers)."""
    from adstxt_manager.cleanup import read_usage, suggest_cleanup
    from adstxt_manager.render import render_cleanup

    ctx = _ctx(demo or target.startswith("demo:"), sellers_url, no_cache)
    try:
        r = check(target, ctx=ctx, app=app_ or None)
    finally:
        ctx.close()
    if r.file is None:
        raise typer.BadParameter(f"{target}: {r.verdict}")
    c = suggest_cleanup(
        r.file,
        r.file.text,
        line_checks=r.line_checks,
        sellers=r.sellers,
        usage=read_usage(usage.read_text(encoding="utf-8")) if usage else None,
    )
    if out:
        out.write_text(c.cleaned, encoding="utf-8")
    if as_json:
        typer.echo(c.model_dump_json(indent=2))
    else:
        typer.echo(render_cleanup(c))
        if out:
            typer.echo(f"Cleaned file written to {out}")


@app.command()
def build(
    partners: Annotated[
        str, typer.Argument(help="CSV (domain,account_id,relationship[,cert_id][,partner]) or JSON; - for stdin")
    ],
    owner: Annotated[str | None, typer.Option(help="OWNERDOMAIN")] = None,
    manager: Annotated[list[str] | None, typer.Option(help="MANAGERDOMAIN, e.g. 'sales.example, US'")] = None,
    contact: Annotated[list[str] | None, typer.Option(help="CONTACT")] = None,
    subdomain: Annotated[list[str] | None, typer.Option(help="SUBDOMAIN (ads.txt only)")] = None,
    inventory_partner: Annotated[list[str] | None, typer.Option(help="INVENTORYPARTNERDOMAIN")] = None,
    app_: Annotated[bool, typer.Option("--app", help="Build an app-ads.txt")] = False,
    fill_cert_ids: Annotated[bool, typer.Option(help="Fill missing TAG IDs from each exchange's sellers.json")] = False,
    out: Annotated[Path | None, typer.Option(help="Write the file here instead of stdout")] = None,
    demo: Demo = False,
) -> None:
    """Build a correct ads.txt / app-ads.txt from a partner list."""
    from adstxt_manager.build import build_ads_txt, read_partners

    ctx = _ctx(demo, None, False) if fill_cert_ids else None
    try:
        built = build_ads_txt(
            read_partners(_read(partners)),
            owner_domain=owner,
            manager_domains=manager,
            contacts=contact,
            subdomains=subdomain,
            inventory_partners=inventory_partner,
            kind="app-ads.txt" if app_ else "ads.txt",
            sellers=ctx.sellers if ctx else None,
        )
    finally:
        if ctx:
            ctx.close()
    if out:
        out.write_text(built.text, encoding="utf-8")
    else:
        typer.echo(built.text, nl=False)
    typer.echo(built.verdict, err=True)
    for f in built.findings:
        typer.echo(f"  {f.severity.upper()} {f.code}: {f.message}", err=True)


@app.command()
def adagents(
    target: Annotated[str, typer.Argument(help="Domain, https:// address, .json file or demo:<domain>")],
    as_json: Json = False,
) -> None:
    """Check adagents.json, the list of AI agents that may sell a publisher's ads. Exit code 1 if it has errors."""
    r = check_adagents(target)
    if as_json:
        typer.echo(json.dumps(r, indent=2, ensure_ascii=False))
    else:
        lines = [r["verdict"], ""]
        lines += [f"  {a['status']:<12} {a['url']}: {a['scope']}" for a in r["agents"]]
        lines += [f"  {f['severity'].upper()} {f['code']} {f.get('where', '')}: {f['message']}" for f in r["findings"]]
        typer.echo("\n".join([*lines, "", *r["assumptions"]]))
    if any(f["severity"] == "error" for f in r["findings"]):
        raise typer.Exit(1)


@app.command("app-path")
def app_path(developer_url: Annotated[str, typer.Argument(help="Developer website from the store listing")]) -> None:
    """Show where crawlers look for app-ads.txt for a developer URL (IAB rules)."""
    from adstxt_manager.domains import app_ads_urls

    for i, u in enumerate(app_ads_urls(developer_url)):
        typer.echo(("then " if i else "") + u)


@app.command()
def demo() -> None:
    """List the demo targets (synthetic, no network)."""
    from adstxt_manager.demo import TARGETS

    for t, about in TARGETS.items():
        typer.echo(f"demo:{t}\n    {about}")
    typer.echo("\nTry: adstxt-manager check demo:acme-news.example --lines")


@app.command()
def serve() -> None:
    """Run the MCP server over stdio (for Claude Desktop / Claude Code)."""
    from adstxt_manager.server import build_server

    build_server().run("stdio")


if __name__ == "__main__":  # pragma: no cover
    app()
