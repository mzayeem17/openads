"""MCP server exposing the inspector as read-only tools."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from vast_inspector import __version__
from vast_inspector.devices import list_devices
from vast_inspector.errors import explain_error
from vast_inspector.inspector import inspect_tag
from vast_inspector.macros import check_macros

CREDIT = "OpenAds by Zayeem — https://github.com/mzayeem17"

INSTRUCTIONS = f"""\
VAST / VMAP / CTV ad tag inspector.

- inspect_vast_tag takes a tag URL, raw VAST/VMAP XML, demo:<scenario> (synthetic, no network)
  or springserve:<demand tag id> (needs SpringServe credentials in the environment).
- Every result starts with a "verdict". Lead your answer with it, then the evidence: the wrapper
  chain with timings, then errors before warnings. Mention findings marked "assumption": true as
  judgement calls, not spec violations.
- Tracker pixels are only fired when fire_trackers=true; error pixels are never fired.
- If the input starts with demo:, say the data is synthetic.

{CREDIT}
"""

_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)


def inspect_vast_tag(
    tag: str,
    device: str | None = None,
    ssai: bool = False,
    ctv: bool | None = None,
    break_seconds: float | None = None,
    max_ads: int | None = None,
    fire_trackers: bool = False,
    max_wrappers: int = 5,
) -> dict[str, Any]:
    """Inspect a VAST/VMAP tag: follow the wrapper chain hop by hop with timings, validate against
    VAST 2.0–4.4, check CTV readiness (mezzanine, bitrate, VPAID, pod fit), macros and trackers.

    tag: URL, raw XML, demo:<scenario> (ctv-chain, clean, pod, empty, loop, timeout, broken, dead,
    vmap) or springserve:<demand tag id>. device: roku, firetv or androidtv to emulate a CTV request.
    ssai: send X-Device-* headers like an SSAI server. break_seconds / max_ads: check pod fit.
    fire_trackers: actually request impression and quartile pixels.
    """
    return inspect_tag(
        tag,
        device=device,
        ssai=ssai,
        ctv=ctv,
        break_seconds=break_seconds,
        max_ads=max_ads,
        fire=fire_trackers,
        max_wrappers=max_wrappers,
    ).model_dump(exclude_none=True)


def explain_vast_error(code: int) -> dict[str, object]:
    """Explain a VAST error code (100–902): what it means, the likely cause and the fix."""
    return explain_error(code)


def check_vast_macros(url: str, device: str | None = None) -> dict[str, object]:
    """Check a tag URL's macros: device ID (IFA), IFA type, app bundle, IP, user agent, LMT, and
    leftover or unknown macros. device (roku, firetv, androidtv) checks the bundle format."""
    return check_macros(url, device)


def list_ctv_devices() -> list[dict[str, str]]:
    """List the CTV devices the request emulator can imitate."""
    return list_devices()


def build_server() -> MCPServer:
    server: MCPServer = MCPServer(
        name="vast-inspector",
        title="VAST Inspector",
        instructions=INSTRUCTIONS,
        version=__version__,
    )
    for fn, title in (
        (inspect_vast_tag, "Inspect a VAST / VMAP tag"),
        (explain_vast_error, "Explain a VAST error code"),
        (check_vast_macros, "Check tag macros"),
        (list_ctv_devices, "List CTV devices"),
    ):
        server.add_tool(fn, title=title, annotations=_READ_ONLY)
    return server
