"""Command line: `inapp-ad-debugger inspect capture.har` and friends."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer
from adstxt_manager.check import Context as AdsContext

from inapp_ad_debugger import __version__
from inapp_ad_debugger.appads import check_app_ads, store_url
from inapp_ad_debugger.demo import CAPTURES, demo_ads_context, demo_capture
from inapp_ad_debugger.inspect import inspect_capture
from inapp_ad_debugger.models import Platform
from inapp_ad_debugger.render import render
from inapp_ad_debugger.sdks import Catalogue

app = typer.Typer(help="In-app ad debugger. OpenAds by Zayeem.", no_args_is_help=True, add_completion=False)


def _version(value: bool) -> None:
    if value:
        typer.echo(f"inapp-ad-debugger {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Show the version.")
    ] = False,
) -> None:
    """Read a proxy capture of a mobile app and explain its ad requests."""


def _platform(value: str | None) -> Platform | None:
    if value is None:
        return None
    v = value.lower()
    if v not in ("ios", "android"):
        raise typer.BadParameter("use ios or android", param_hint="--platform")
    return v  # type: ignore[return-value]


def _catalogue(path: Path | None) -> Catalogue:
    try:
        return Catalogue().extend(path) if path else Catalogue()
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--catalog") from exc


@app.command()
def inspect(
    capture: Annotated[str, typer.Argument(help="A .har or .chlsj file, '-' for stdin, or demo:broken / demo:healthy")],
    bundle: Annotated[str | None, typer.Option("--bundle", help="The bundle the app should send")] = None,
    platform: Annotated[str | None, typer.Option("--platform", help="ios or android")] = None,
    app_ads: Annotated[
        str | None,
        typer.Option("--app-ads", help="Check app-ads.txt: auto, a developer URL, store:<listing URL> or a local file"),
    ] = None,
    catalog: Annotated[Path | None, typer.Option("--catalog", help="JSON file with extra SDK hosts")] = None,
    show_ids: Annotated[bool, typer.Option("--show-ids", help="Print advertising IDs unmasked")] = False,
    no_requests: Annotated[bool, typer.Option("--no-requests", help="Leave out the per-request table")] = False,
    allow_private: Annotated[bool, typer.Option("--allow-private", help="Allow localhost and private IPs")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON")] = False,
) -> None:
    """Explain the ad requests in a capture: SDKs, mediation waterfall, bids, IDs, consent and bundle."""
    demo = capture.lower().startswith("demo:")
    ctx: AdsContext | None = None
    try:
        if demo:
            data: bytes | Path = demo_capture(capture[5:].strip() or "broken")
            ctx = demo_ads_context()
            app_ads = app_ads or "auto"
        elif capture == "-":
            data = sys.stdin.buffer.read()
        else:
            data = Path(capture).expanduser()
            if not data.is_file():
                raise typer.BadParameter(f"no such file: {capture}", param_hint="capture")
        if ctx is None and app_ads:
            ctx = AdsContext.create(cache_dir=None, allow_private=allow_private)
        report = inspect_capture(
            data,
            bundle=bundle,
            platform=_platform(platform),
            app_ads=app_ads,
            catalogue=_catalogue(catalog),
            show_ids=show_ids,
            ads_ctx=ctx,
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    finally:
        if ctx is not None:
            ctx.close()
    if demo:
        report.notes.insert(0, "Demo mode: a synthetic capture of a fictional app; no network was used.")
    typer.echo(
        json.dumps(report.model_dump(exclude_none=True), indent=2)
        if as_json
        else render(report, requests=not no_requests)
    )
    raise typer.Exit(0 if report.ok else 1)


@app.command()
def appads(
    target: Annotated[
        str, typer.Argument(help="A bundle (com.acme.puzzle or 1234567890), a store listing URL or a developer URL")
    ],
    platform: Annotated[str | None, typer.Option("--platform", help="ios or android")] = None,
    allow_private: Annotated[bool, typer.Option("--allow-private", help="Allow localhost and private IPs")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON")] = False,
) -> None:
    """Find app-ads.txt for an app through its store listing's developer URL, and check the file."""
    demo = target.lower().startswith("demo:")
    value = target[5:].strip() if demo else target.strip()
    if value.lower().startswith(("http://", "https://", "store:", "app:")):
        resolved = value
    else:
        listing = store_url(value, _platform(platform))
        if listing is None:
            raise typer.BadParameter(
                "an iOS bundle ID does not lead to a store listing; pass the numeric App Store ID or the listing URL",
                param_hint="target",
            )
        resolved = f"store:{listing}"
    ctx = demo_ads_context() if demo else AdsContext.create(cache_dir=None, allow_private=allow_private)
    try:
        result, findings = check_app_ads(resolved, [], ctx=ctx)
    finally:
        ctx.close()
    if as_json:
        payload = {
            **result.model_dump(exclude_none=True),
            "findings": [f.model_dump(exclude_none=True) for f in findings],
        }
        typer.echo(json.dumps(payload, indent=2))
    else:
        typer.echo(result.verdict)
        if result.developer_url:
            typer.echo(f"Store listing → developer site {result.developer_url}")
        if result.url:
            typer.echo(f"File: {result.url} ({result.records} lines)")
        for f in findings:
            typer.echo(f"  {f.severity.upper()} {f.message}" + (f"\n      Fix: {f.fix}" if f.fix else ""))
    raise typer.Exit(0 if result.ok and result.records else 1)


@app.command()
def demo(
    save: Annotated[str | None, typer.Option("--save", help="Write the synthetic capture to this .har file")] = None,
    name: Annotated[str, typer.Option("--name", help="Which capture to save")] = "broken",
) -> None:
    """List the synthetic captures, or save one as a HAR file to try other tools on."""
    if save:
        try:
            Path(save).write_bytes(demo_capture(name))
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="--name") from exc
        typer.echo(f"Wrote {save} (synthetic capture '{name}').")
        return
    typer.echo("Synthetic captures of fictional apps. No network, no credentials.\n")
    for key, build in CAPTURES.items():
        typer.echo(f"  inapp-ad-debugger inspect demo:{key:<8} {(build.__doc__ or '').strip()}")


@app.command()
def serve() -> None:
    """Run the MCP server on stdio."""
    from inapp_ad_debugger.server import build_server

    build_server().run()
