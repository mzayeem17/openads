"""MCP server: read-only tools (they read a local capture and public app-ads.txt files; nothing is written)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from adstxt_manager.check import Context as AdsContext
from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from inapp_ad_debugger import __version__
from inapp_ad_debugger.appads import check_app_ads, store_url
from inapp_ad_debugger.demo import CAPTURES, demo_ads_context, demo_capture
from inapp_ad_debugger.inspect import inspect_capture
from inapp_ad_debugger.localfiles import refusal

CREDIT = "OpenAds by Zayeem — https://github.com/mzayeem17"

INSTRUCTIONS = f"""\
In-app ad debugger: explains the ad requests in a proxy capture of a mobile app.

- inspect_capture takes the path of a capture exported from Charles or mitmproxy (HAR, or a Charles JSON session)
  or the capture's content. It lists the ad SDKs, rebuilds each mediation waterfall or bidding round with the
  bids, and flags missing or wrongly sent advertising IDs (IDFA / GAID), consent strings and bundle mismatches.
  With app_ads it also checks the app's app-ads.txt against the networks and seller IDs in the capture.
- check_app_ads finds app-ads.txt for a bundle through the store listing's developer URL and checks the file.
- Every result starts with a "verdict". Lead with it, then the evidence (request numbers). Findings marked
  "assumption": true are judgement calls.
- Advertising IDs are masked and consent strings are never returned. A capture still holds the user's device
  data: do not paste raw captures anywhere.
- Demo captures: {", ".join("demo:" + k for k in CAPTURES)}. Say the data is synthetic when you use them.

{CREDIT}
"""

CAPTURE_FILES = (".har", ".chlsj", ".json")
MAX_CAPTURE_BYTES = 500_000_000

_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)


def inspect_capture_tool(
    capture: str,
    bundle: str | None = None,
    platform: str | None = None,
    app_ads: str | None = None,
    include_requests: bool = False,
) -> dict[str, Any]:
    """Explain the ad requests in a proxy capture: SDKs and networks, the mediation waterfall and bids, and
    problems with advertising IDs, consent strings and the app bundle.

    capture: path to a .har or .chlsj file, the file's JSON content, or demo:broken / demo:healthy.
    bundle: the bundle the app should send (com.acme.puzzle, or the numeric App Store ID), if known.
    platform: ios or android, if known.
    app_ads: also check app-ads.txt: "auto" (through the store listing), a developer URL, or store:<listing URL>.
    include_requests: return every ad request with its fields (long); off by default.
    """
    value = capture.strip()
    ctx: AdsContext | None = None
    demo = value.lower().startswith("demo:")
    try:
        if demo:
            data: bytes | str | Path = demo_capture(value[5:].strip() or "broken")
            ctx, app_ads = demo_ads_context(), app_ads or "auto"
        elif value[:1] in ("{", "["):
            data = value
        else:
            # The path comes from a model: only capture-like files are read (see localfiles).
            if why := refusal(Path(value), CAPTURE_FILES, max_bytes=MAX_CAPTURE_BYTES):
                return {"verdict": f"Not read: {why}.", "ok": False}
            data = Path(value).expanduser()
        if platform is not None and platform.lower() not in ("ios", "android"):
            return {"verdict": "Not read: platform must be ios or android.", "ok": False}
        if ctx is None and app_ads:
            ctx = AdsContext.create(cache_dir=None)
        report = inspect_capture(
            data,
            bundle=bundle,
            platform=platform.lower() if platform else None,  # type: ignore[arg-type]
            app_ads=app_ads,
            ads_ctx=ctx,
        )
    except ValueError as exc:
        return {"verdict": f"Not read: {exc}", "ok": False}
    finally:
        if ctx is not None:
            ctx.close()
    if demo:
        report.notes.insert(0, "Demo mode: a synthetic capture of a fictional app; no network was used.")
    return report.model_dump(exclude_none=True, exclude=None if include_requests else {"calls"})


def check_app_ads_tool(target: str, platform: str | None = None) -> dict[str, Any]:
    """Find app-ads.txt for an app through its store listing's developer URL, and check the file.

    target: a bundle (com.acme.puzzle), a numeric App Store ID, a store listing URL, a developer URL,
    or demo:com.acme.puzzle.
    platform: ios or android; only needed for an iOS bundle ID, which has no store listing of its own.
    """
    demo = target.strip().lower().startswith("demo:")
    value = target.strip()[5:].strip() if demo else target.strip()
    if value.lower().startswith(("http://", "https://", "store:", "app:")):
        resolved = value
    else:
        listing = store_url(value, platform.lower() if platform else None)
        if listing is None:
            return {
                "verdict": "Not checked: an iOS bundle ID does not lead to a store listing. "
                "Pass the numeric App Store ID or the listing URL.",
                "ok": False,
            }
        resolved = f"store:{listing}"
    ctx = demo_ads_context() if demo else AdsContext.create(cache_dir=None)
    try:
        result, findings = check_app_ads(resolved, [], ctx=ctx)
    finally:
        ctx.close()
    return {**result.model_dump(exclude_none=True), "findings": [f.model_dump(exclude_none=True) for f in findings]}


def build_server() -> MCPServer:
    server: MCPServer = MCPServer(
        name="inapp-ad-debugger", title="In-app Ad Debugger", instructions=INSTRUCTIONS, version=__version__
    )
    server.add_tool(
        inspect_capture_tool, name="inspect_capture", title="Inspect an app's ad requests", annotations=_READ_ONLY
    )
    server.add_tool(
        check_app_ads_tool, name="check_app_ads", title="Find and check app-ads.txt", annotations=_READ_ONLY
    )
    return server
