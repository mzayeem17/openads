"""MCP server: read-only supply chain tools (they read public files; nothing is written anywhere)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from adstxt_manager.fetch import SELLERS_MAX
from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from schain_validator import __version__
from schain_validator.demo import SAMPLES, SELLERS_TARGETS
from schain_validator.localfiles import looks_like_path, refusal
from schain_validator.schain import parse_schain, serialize
from schain_validator.walk import Context, check_sellers_json, default_cache_dir, validate_chain

CREDIT = "OpenAds by Zayeem — https://github.com/mzayeem17"

INSTRUCTIONS = f"""\
sellers.json + SupplyChain (schain) validator (sellers.json 1.0, OpenRTB SupplyChain object 1.0, ads.txt 1.1).

- validate_schain takes a bid request, a schain object, an ad tag URL with schain=, or the serialized value.
  It checks every node against that system's sellers.json and, when the publisher is known (site / app),
  against the publisher's ads.txt or app-ads.txt. The result has a supply-path diagram (Mermaid by default):
  show it to the user.
- validate_sellers_json checks a sellers.json file (domain, URL or pasted JSON) against the IAB spec.
- Every result starts with a "verdict". Lead with it, then the evidence (node numbers). Findings marked
  "assumption": true are judgement calls, not spec violations.
- Demo chains: {", ".join("demo:" + k for k in SAMPLES)}.
  Demo sellers.json: {", ".join("demo:" + k for k in SELLERS_TARGETS)}.
  If a target starts with demo:, say the data is synthetic.

{CREDIT}
"""

_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)


def _is_demo(target: str) -> bool:
    return target.strip().lower().startswith("demo:")


def validate_schain(
    schain: str,
    site: str | None = None,
    app: str | None = None,
    ads_txt_url: str | None = None,
    diagram: str = "mermaid",
) -> dict[str, Any]:
    """Walk an OpenRTB SupplyChain node by node: is each sid in that system's sellers.json, is the chain
    complete and linked up, and does it agree with the publisher's ads.txt / app-ads.txt?

    schain: a bid request (JSON), a schain object (JSON), a URL containing schain=, the serialized value
    (1.0,1!exchange.com,1234,1), or demo:<name>.
    site: the publisher's domain, for the ads.txt check (read from site.domain when the input is a bid request).
    app: the app developer's URL, or store:<store listing URL>, for the app-ads.txt check.
    ads_txt_url: check against this ads.txt URL instead.
    diagram: mermaid (default), text, svg or none.
    """
    ctx = Context.create(demo=_is_demo(schain), cache_dir=default_cache_dir())
    try:
        r = validate_chain(schain, site=site, app=app, ads_txt=ads_txt_url, diagram=diagram, ctx=ctx)
    except ValueError as exc:
        return {"verdict": f"Not checked: {exc}", "ok": False}
    finally:
        ctx.close()
    return r.model_dump(exclude_none=True)


def validate_sellers_json(target: str, examples: int = 10) -> dict[str, Any]:
    """Validate a sellers.json file against the IAB sellers.json 1.0 spec: required fields, seller_type,
    confidential rules, domains, duplicate or conflicting seller IDs, and how the file is served.

    target: a domain (exchange.com), a sellers.json URL, the JSON text itself, or demo:<domain>.
    examples: how many findings to return per kind (files can hold 100,000+ sellers); `counts` has totals.
    """
    # The path, if it is one, comes from a model: only .json files are read (see localfiles).
    if looks_like_path(target) and (why := refusal(Path(target), (".json",), max_bytes=SELLERS_MAX)):
        return {"verdict": f"Not checked: {why}.", "ok": False}
    ctx = Context.create(demo=_is_demo(target), cache_dir=None)
    try:
        return check_sellers_json(target, ctx=ctx, examples=examples).model_dump(exclude_none=True)
    finally:
        ctx.close()


def convert_schain(schain: str) -> dict[str, Any]:
    """Parse a SupplyChain (bid request, schain JSON, URL with schain=, or serialized value) and return it both
    as JSON and as a schain= URL parameter value, with any structure problems. No network."""
    c = parse_schain(schain)
    return {
        "found_at": c.found_at,
        "schain": c.as_dict() if c.nodes else None,
        "serialized": serialize(c) if c.nodes else None,
        "findings": [f.model_dump(exclude_none=True) for f in c.findings],
    }


def build_server() -> MCPServer:
    server: MCPServer = MCPServer(
        name="schain-validator", title="sellers.json + schain Validator", instructions=INSTRUCTIONS, version=__version__
    )
    for fn, name, title in (
        (validate_schain, "validate_schain", "Validate a supply chain (schain)"),
        (validate_sellers_json, "validate_sellers_json", "Validate a sellers.json file"),
        (convert_schain, "convert_schain", "Convert a schain between JSON and URL parameter"),
    ):
        server.add_tool(fn, name=name, title=title, annotations=_READ_ONLY)
    return server
