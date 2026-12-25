"""MCP server: read-only ads.txt tools (they read public files; nothing is written anywhere)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from adstxt_manager import __version__
from adstxt_manager.adagents import check_adagents
from adstxt_manager.build import build_ads_txt, read_partners
from adstxt_manager.bulk import check_many, row, summary
from adstxt_manager.check import Context, check, default_cache_dir
from adstxt_manager.cleanup import read_usage, suggest_cleanup
from adstxt_manager.diff import diff
from adstxt_manager.fetch import ADS_TXT_MAX
from adstxt_manager.localfiles import looks_like_path, refusal
from adstxt_manager.parse import parse_ads_txt

CREDIT = "OpenAds by Zayeem — https://github.com/mzayeem17"

INSTRUCTIONS = f"""\
ads.txt / app-ads.txt manager (ads.txt 1.1, app-ads.txt, sellers.json 1.0).

- check_ads_txt takes one or many targets: domains, ads.txt URLs, app:<developer URL>, store:<store URL>,
  bundle=<developer URL>, or demo:<target> (synthetic, no network). It validates every line and cross-checks
  each seller ID and DIRECT/RESELLER against the exchange's sellers.json.
- Every result starts with a "verdict". Lead with it, then the evidence (line numbers). Findings marked
  "assumption": true are judgement calls, not spec violations.
- suggest_ads_txt_cleanup and build_ads_txt only return text; they never publish anything. The user must
  upload the file themselves.
- check_adagents_json validates the separate file that lists which AI agents may sell a publisher's ads. Few
  publishers have one: a missing file is not a problem.
- If a target starts with demo:, say the data is synthetic.

{CREDIT}
"""

_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)


def _file_refusal(target: str) -> str | None:
    """A model may point a target at a local file; only ads.txt-like files are read (see localfiles)."""
    if not looks_like_path(target):
        return None
    why = refusal(Path(target), (".txt",), max_bytes=ADS_TXT_MAX)
    return f"Refused to read {why}." if why else None


def _ctx(demo: bool) -> Context:
    return Context.create(demo=demo, cache_dir=default_cache_dir())


def check_ads_txt(
    targets: list[str], app: bool = False, sellers: bool = True, show_lines: bool = False
) -> dict[str, Any]:
    """Validate ads.txt / app-ads.txt for one or many targets and cross-check sellers.json.

    targets: domains (acme.com), ads.txt URLs, app:<developer URL>, store:<store listing URL>,
    bundle=<developer URL>, or demo:<target> (demo targets: acme-news.example, northwind-sports.example,
    fabrikam-blog.example, tailspin-travel.example, wingtip-toys.example, litware.example, adventure-works.example).
    app: look for app-ads.txt. sellers: cross-check sellers.json. show_lines: include every line's result.
    One target returns the full report; several return a summary plus one row per target.
    """
    for t in targets:
        if why := _file_refusal(t):
            return {"verdict": why}
    demo = all(t.strip().startswith("demo:") for t in targets)
    ctx = _ctx(demo)
    try:
        if len(targets) == 1:
            r = check(targets[0], ctx=ctx, app=app or None, sellers=sellers)
            data = r.model_dump(exclude_none=True)
            if not show_lines:
                data.pop("line_checks", None)
            return data
        reports = check_many(targets, ctx=ctx, app=app or None, sellers=sellers)
        return {**summary(reports), "results": [row(r) for r in reports]}
    finally:
        ctx.close()


def diff_ads_txt(old_text: str, new_text: str) -> dict[str, Any]:
    """Compare two ads.txt files (pasted text): lines added, removed, relationship / cert changes, variables."""
    return diff(parse_ads_txt(old_text), parse_ads_txt(new_text)).model_dump()


def suggest_ads_txt_cleanup(target: str, usage_csv: str | None = None) -> dict[str, Any]:
    """Suggest removals and fixes for a target's ads.txt: duplicates, typos, malformed lines, seller-type
    mismatches, unknown seller IDs, dead exchanges, and (with usage_csv: domain,account_id,impressions) unused
    resellers. Returns the suggestions and a cleaned file; nothing is published."""
    if why := _file_refusal(target):
        return {"verdict": why, "suggestions": []}
    ctx = _ctx(target.strip().startswith("demo:"))
    try:
        r = check(target, ctx=ctx)
    finally:
        ctx.close()
    if r.file is None:
        return {"verdict": r.verdict, "suggestions": []}
    return suggest_cleanup(
        r.file,
        r.file.text,
        line_checks=r.line_checks,
        sellers=r.sellers,
        usage=read_usage(usage_csv) if usage_csv else None,
    ).model_dump()


def build_ads_txt_tool(
    partners_csv: str,
    owner_domain: str | None = None,
    manager_domains: list[str] | None = None,
    contacts: list[str] | None = None,
    app: bool = False,
) -> dict[str, Any]:
    """Build a correct ads.txt / app-ads.txt from a partner list.

    partners_csv: CSV with columns domain,account_id,relationship[,cert_id][,partner] (header optional) or a JSON
    list. Returns the file text and any problems; nothing is published.
    """
    return build_ads_txt(
        read_partners(partners_csv),
        owner_domain=owner_domain,
        manager_domains=manager_domains,
        contacts=contacts,
        kind="app-ads.txt" if app else "ads.txt",
    ).model_dump()


def check_adagents_json(target: str) -> dict[str, Any]:
    """Validate a publisher's adagents.json: the file that lists which AI agents may sell its ads (AdCP).

    Shows each agent, what it may sell and whether it is active, and flags entries that authorise nothing, have
    expired, clash with an exclusive agent, or that buyers would refuse. The standard is young, so the answer names
    the version checked.

    target: a domain (acme.com), an https:// address, a local .json file, the JSON text itself, or demo:<domain>
    (demo:acme-news.example has problems, demo:northwind-sports.example is clean).
    """
    return check_adagents(target)


def build_server() -> MCPServer:
    server: MCPServer = MCPServer(
        name="adstxt-manager", title="ads.txt Manager", instructions=INSTRUCTIONS, version=__version__
    )
    for fn, name, title in (
        (check_ads_txt, "check_ads_txt", "Check ads.txt / app-ads.txt"),
        (diff_ads_txt, "diff_ads_txt", "Diff two ads.txt files"),
        (suggest_ads_txt_cleanup, "suggest_ads_txt_cleanup", "Suggest ads.txt cleanups"),
        (check_adagents_json, "check_adagents_json", "Check adagents.json"),
        (build_ads_txt_tool, "build_ads_txt", "Build an ads.txt from partners"),
    ):
        server.add_tool(fn, name=name, title=title, annotations=_READ_ONLY)
    return server
