"""Command line: `schain-validator chain <bid request | URL | schain>` and friends."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer

from schain_validator import __version__
from schain_validator.demo import SAMPLES, SELLERS_TARGETS
from schain_validator.render import render_chain, render_sellers
from schain_validator.schain import parse_schain, serialize
from schain_validator.walk import Context, check_sellers_json, default_cache_dir, validate_chain

app = typer.Typer(
    help="sellers.json + SupplyChain (schain) validator. OpenAds by Zayeem.", no_args_is_help=True, add_completion=False
)

Json = Annotated[bool, typer.Option("--json", help="Print JSON")]
SellersUrl = Annotated[
    list[str] | None, typer.Option("--sellers-url", help="Override a sellers.json location: domain=url")
]
NoCache = Annotated[bool, typer.Option("--no-cache", help="Do not read or write the sellers.json cache")]
Timeout = Annotated[float, typer.Option("--timeout", help="Seconds per request")]
AllowPrivate = Annotated[bool, typer.Option("--allow-private", help="Allow localhost and private IPs")]


def _version(value: bool) -> None:
    if value:
        typer.echo(f"schain-validator {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Show the version.")
    ] = False,
) -> None:
    """Validate sellers.json files and walk an OpenRTB SupplyChain node by node."""


def _ctx(demo: bool, sellers_url: list[str] | None, no_cache: bool, allow_private: bool, timeout: float) -> Context:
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


def _source(value: str) -> str:
    """A file path, `-` for stdin, or the value itself (JSON, URL, serialized chain, demo:<name>)."""
    if value == "-":
        return sys.stdin.read()
    if value[:1] not in "{[" and "://" not in value and not value.lower().startswith("demo:"):
        try:
            path = Path(value).expanduser()
            if path.is_file():
                return path.read_text(encoding="utf-8")
        except OSError:
            pass
    return value


@app.command()
def chain(
    source: Annotated[
        str,
        typer.Argument(
            help="Bid request or schain JSON (text or file, - for stdin), a URL with schain=, the serialized "
            "value, or demo:<name>"
        ),
    ],
    site: Annotated[str | None, typer.Option("--site", help="Publisher domain, to check its ads.txt")] = None,
    app_: Annotated[
        str | None, typer.Option("--app", help="App developer URL or store:<listing URL>, to check app-ads.txt")
    ] = None,
    ads_txt: Annotated[str | None, typer.Option("--ads-txt", help="Use this ads.txt file or URL instead")] = None,
    no_sellers: Annotated[bool, typer.Option("--no-sellers", help="Skip the sellers.json lookups")] = False,
    no_ads_txt: Annotated[bool, typer.Option("--no-ads-txt", help="Skip the ads.txt check")] = False,
    mermaid: Annotated[bool, typer.Option("--mermaid", help="Print the diagram as Mermaid")] = False,
    svg: Annotated[
        Path | None, typer.Option("--svg", help="Also write the supply-path diagram to this SVG file")
    ] = None,
    quiet: Annotated[bool, typer.Option("-q", "--quiet", help="Hide info findings and the diagram")] = False,
    as_json: Json = False,
    sellers_url: SellersUrl = None,
    no_cache: NoCache = False,
    timeout: Timeout = 10.0,
    allow_private: AllowPrivate = False,
) -> None:
    """Check a supply chain node by node against sellers.json and ads.txt. Exit code 1 if it is broken."""
    text = _source(source)
    demo = text.strip().lower().startswith("demo:")
    ctx = _ctx(demo, sellers_url, no_cache, allow_private, timeout)
    try:
        r = validate_chain(
            text,
            site=site,
            app=app_,
            ads_txt=ads_txt,
            sellers=not no_sellers,
            check_ads=not no_ads_txt,
            diagram="mermaid" if mermaid else "text",
            ctx=ctx,
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    finally:
        ctx.close()
    if svg is not None:
        from schain_validator.diagram import svg as to_svg

        svg.write_text(to_svg(r), encoding="utf-8")
    if as_json:
        typer.echo(json.dumps(r.model_dump(exclude_none=True), indent=2))
    else:
        typer.echo(render_chain(r, show_info=not quiet, diagram=not quiet))
        if svg is not None:
            typer.echo(f"\nDiagram written to {svg}")
    if not r.ok:
        raise typer.Exit(1)


@app.command()
def sellers(
    targets: Annotated[list[str], typer.Argument(help="Domain, sellers.json URL, local file, or demo:<domain>")],
    examples: Annotated[int, typer.Option("--examples", help="Findings to show per kind")] = 20,
    quiet: Annotated[bool, typer.Option("-q", "--quiet", help="Hide info findings")] = False,
    as_json: Json = False,
    sellers_url: SellersUrl = None,
    timeout: Timeout = 30.0,
    allow_private: AllowPrivate = False,
) -> None:
    """Validate sellers.json files against sellers.json 1.0. Exit code 1 if any file has errors."""
    reports = []
    for t in targets:
        ctx = _ctx(t.strip().lower().startswith("demo:"), sellers_url, True, allow_private, timeout)
        try:
            reports.append(check_sellers_json(t, ctx=ctx, examples=examples))
        finally:
            ctx.close()
    if as_json:
        data = [r.model_dump(exclude_none=True) for r in reports]
        typer.echo(json.dumps(data[0] if len(data) == 1 else data, indent=2))
    else:
        typer.echo("\n\n".join(render_sellers(r, show_info=not quiet) for r in reports))
    if not all(r.ok for r in reports):
        raise typer.Exit(1)


@app.command()
def parse(
    source: Annotated[str, typer.Argument(help="Bid request, schain JSON, URL with schain= or serialized value")],
    to: Annotated[str, typer.Option("--to", help="json or param")] = "json",
) -> None:
    """Convert a chain between JSON and the schain= URL parameter form. No network. Exit 1 on structure errors."""
    c = parse_schain(_source(source))
    if c.nodes:
        typer.echo(serialize(c) if to == "param" else json.dumps(c.as_dict(), indent=2))
    for f in c.findings:
        typer.echo(f"{f.severity.upper()} {f.code}: {f.message}", err=True)
    if any(f.severity == "error" for f in c.findings):
        raise typer.Exit(1)


@app.command()
def demo() -> None:
    """List the synthetic demo chains and sellers.json files."""
    typer.echo("Demo chains (synthetic, no network):")
    for name, s in SAMPLES.items():
        typer.echo(f"  demo:{name:16} {s.about}")
    typer.echo("\nDemo sellers.json files:")
    for name, about in SELLERS_TARGETS.items():
        typer.echo(f"  demo:{name:28} {about}")
    typer.echo("\nTry: schain-validator chain demo:unauthorized")
    typer.echo("     schain-validator sellers demo:sloppy-exchange.example")


@app.command()
def serve() -> None:
    """Run the MCP server over stdio (for Claude Desktop / Claude Code)."""
    from schain_validator.server import build_server

    build_server().run("stdio")


if __name__ == "__main__":  # pragma: no cover
    app()
