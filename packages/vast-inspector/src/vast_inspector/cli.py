"""Command line: `vast-inspector inspect <tag>` and friends."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer

from vast_inspector import __version__
from vast_inspector.devices import DEVICES, list_devices
from vast_inspector.errors import explain_error
from vast_inspector.inspector import inspect_tag
from vast_inspector.macros import check_macros
from vast_inspector.render import render

app = typer.Typer(
    help="VAST / VMAP / CTV ad tag inspector. OpenAds by Zayeem.",
    no_args_is_help=True,
    add_completion=False,
)


def _version(value: bool) -> None:
    if value:
        typer.echo(f"vast-inspector {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Show the version.")
    ] = False,
) -> None:
    """Follow wrapper chains, validate VAST 2.0–4.4, check CTV readiness, macros and trackers."""


def _read_tag(tag: str) -> str:
    if tag == "-":
        return sys.stdin.read()
    path = Path(tag)
    prefixes = ("http://", "https://", "//", "demo:", "springserve:", "ss:", "<")
    if tag.lower().startswith(prefixes):
        return tag
    if path.is_file():
        raw = path.read_bytes()
        if not raw.strip():
            raise typer.BadParameter(f"{tag} is empty.")
        encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError as exc:
            raise typer.BadParameter(f"{tag} is not a text file (expected VAST or VMAP XML).") from exc
    if path.suffix.lower() in (".xml", ".vast", ".vmap", ".txt") and " " not in tag.strip():
        raise typer.BadParameter(f"No such file: {tag}")
    return tag


def _device_ok(device: str | None) -> str | None:
    if device is not None and device.lower() not in DEVICES:
        raise typer.BadParameter(f"choose one of {', '.join(DEVICES)}", param_hint="--device")
    return device.lower() if device else None


@app.command()
def inspect(
    tag: Annotated[
        str,
        typer.Argument(help="URL, XML file, '-' for stdin, demo:<scenario> or springserve:<id>"),
    ],
    device: Annotated[str | None, typer.Option(help="Emulate a CTV device: roku, firetv, androidtv")] = None,
    ssai: Annotated[bool, typer.Option(help="Emulate a server-side (SSAI) request with X-Device-* headers")] = False,
    ctv: Annotated[bool | None, typer.Option("--ctv/--no-ctv", help="Force CTV checks on or off")] = None,
    break_seconds: Annotated[float | None, typer.Option("--break", help="Ad break length in seconds")] = None,
    max_ads: Annotated[int | None, typer.Option(help="Most ads the break allows")] = None,
    fire_trackers: Annotated[
        bool,
        typer.Option(help="Actually request impression and quartile pixels (never error pixels)"),
    ] = False,
    max_wrappers: Annotated[int, typer.Option(help="Wrapper depth limit (VAST recommends 5)")] = 5,
    timeout: Annotated[float, typer.Option(help="Per-request timeout in seconds")] = 5.0,
    ifa: Annotated[str | None, typer.Option(help="Device ID to send (default: a random UUID)")] = None,
    ip: Annotated[str | None, typer.Option(help="Device IP to send (default: a documentation IP)")] = None,
    bundle: Annotated[str | None, typer.Option(help="App bundle / store ID to send")] = None,
    lmt: Annotated[bool, typer.Option(help="Send limit-ad-tracking = 1")] = False,
    legacy_ifa_type: Annotated[bool, typer.Option(help="Send the device's legacy ifa_type (e.g. rida)")] = False,
    allow_private: Annotated[
        bool, typer.Option(help="Allow localhost / private IPs (e.g. a local test ad server)")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print the full result as JSON")] = False,
    quiet: Annotated[bool, typer.Option("--quiet", "-q", help="Hide info-level findings")] = False,
) -> None:
    """Inspect a VAST / VMAP tag. Exit code 1 when the ad will fail."""
    result = inspect_tag(
        _read_tag(tag),
        device=_device_ok(device),
        ssai=ssai,
        ctv=ctv,
        break_seconds=break_seconds,
        max_ads=max_ads,
        fire=fire_trackers,
        max_wrappers=max_wrappers,
        timeout=timeout,
        ifa=ifa,
        ip=ip,
        bundle=bundle,
        lmt=lmt,
        legacy_ifa_type=legacy_ifa_type,
        allow_private=allow_private,
    )
    if as_json:
        typer.echo(result.model_dump_json(indent=2))
    else:
        typer.echo(render(result, show_info=not quiet))
    if not result.ok:
        raise typer.Exit(1)


@app.command()
def explain(code: Annotated[int, typer.Argument(help="VAST error code, e.g. 303")]) -> None:
    """Explain a VAST error code (100–902): meaning, likely cause, fix."""
    info = explain_error(code)
    labels = {
        "verdict": "Verdict",
        "usual_cause": "Cause",
        "fix": "Fix",
        "since_vast": "Since VAST",
    }
    for key, label in labels.items():
        if info.get(key):
            typer.echo(f"{label:11} {info[key]}")
    near = info.get("defined_codes_in_family")
    if isinstance(near, list):
        typer.echo(f"{'Defined':11} {', '.join(str(c) for c in near)}")


@app.command()
def macros(
    url: Annotated[str, typer.Argument(help="Tag URL with macros, or the filled request URL")],
    device: Annotated[str | None, typer.Option(help="roku, firetv or androidtv (checks the bundle format)")] = None,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Check device ID, app bundle, IP, user agent and other macros in a tag URL."""
    result = check_macros(url, _device_ok(device))
    if as_json:
        typer.echo(json.dumps(result, indent=2, default=str))
        return
    typer.echo(str(result["verdict"]))
    signals = result.get("signals")
    if isinstance(signals, dict):
        typer.echo("Signals:")
        for sig, val in signals.items():
            shown = f"{val.get('param')}={val.get('value')}" if isinstance(val, dict) else "not sent"
            typer.echo(f"  {sig:20} {shown}")
    findings = result.get("findings")
    if isinstance(findings, list):
        for f in findings:
            if isinstance(f, dict):
                typer.echo(f"  {f.get('severity', '').upper()} {f.get('code')}: {f.get('message')}")
                if f.get("fix"):
                    typer.echo(f"      fix: {f['fix']}")


@app.command()
def devices() -> None:
    """List the CTV devices the request emulator knows."""
    for d in list_devices():
        typer.echo(f"{d['key']:10} {d['name']}\n           UA: {d['user_agent']}")


@app.command()
def demo() -> None:
    """List the built-in demo scenarios (no network, no credentials)."""
    from vast_inspector.demo import SCENARIOS

    for name, (_, about) in SCENARIOS.items():
        typer.echo(f"demo:{name:10} {about}")
    typer.echo("\nTry: vast-inspector inspect demo:ctv-chain --device roku")


@app.command()
def serve() -> None:
    """Run the MCP server over stdio (for Claude Desktop / Claude Code)."""
    from vast_inspector.server import build_server

    build_server().run("stdio")


if __name__ == "__main__":  # pragma: no cover
    app()
