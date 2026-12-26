"""Start every OpenAds MCP server from PyPI exactly as the docs tell Claude to, and check it over stdio.

Each server must start, answer the handshake, list its tools and answer a demo call to every one of them.
Run: uv run --with mcp==2.3.0 python scripts/mcp_client_check.py
Add --local to check this checkout's own servers (after uv sync --all-packages) instead of the released ones.
"""

import asyncio
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from mcp import Client, StdioServerParameters

SERVERS = json.loads((Path(__file__).parent / "claude-mcp.json").read_text())["mcpServers"]
LOCAL = Path(__file__).parent.parent / ".venv" / "bin"

# What each tool needs, all from the built-in demo data. A tool not named here is called with nothing.
DELIVERY = "Date,Line item,Impressions\n2026-12-01,Demo line,1000\n"
IO = "Line name,Start,End,Impressions,CPM\nDemo line,2026-12-01,2026-12-31,500000,12.00\n"
REPORT = {"report": "demo"}
TWO_WEEKS_AGO = str(date.today() - timedelta(days=14))
ARGS = {
    "find_campaign": {"query": "a"},
    "reconcile_delivery": {"report": DELIVERY},
    "reconcile_billing": {"report": DELIVERY.replace("Impressions", "Impressions,Revenue").replace("1000", "1000,5.00")},
    "month_close": {"io": "demo:month_close"},
    "floor_breakeven": {"current_ecpm": 5, "new_ecpm": 6},
    "floor_simulate": {"new_floor": 5},
    "floor_test_review": {"change_date": TWO_WEEKS_AGO},
    "refresh_impact": {"report": "demo:refresh_test"},
    "gam_forecast": {"ad_units": "acme-news/desktop/leaderboard", "start_date": str(date.today()), "end_date": str(date.today() + timedelta(days=14))},
    "gam_check_creatives": {"sheet": "demo:creatives"},
    "gam_campaign_report": {"order": "Tailspin Toys – Q4 Holiday"},
    "gam_update_pricing_rule": {"pricing_rule": "pr-405", "prices": {"everything": 1.1}},
    "gam_qa_against_io": {"io": IO},
    **dict.fromkeys(["supply_path_audit", "dsp_pacing", "dsp_trends", "dsp_deal_check"], REPORT),
    "deal_debug": {"publisher_report": "demo"},
    **dict.fromkeys(["google_ads_search_term_waste", "google_ads_pmax_waste", "google_ads_placement_review"], REPORT),
    "inspect_vast_tag": {"tag": "demo:clean"},
    "explain_vast_error": {"code": 402},
    "check_vast_macros": {"url": "https://ads.example/vast?ifa=[DEVICE_ID]"},
    "check_adagents_json": {"target": "demo:acme-news.example"},
    "check_ads_txt": {"targets": ["demo:acme-news.example"]},
    "diff_ads_txt": {"old_text": "ssp.example, 1, DIRECT", "new_text": "ssp.example, 2, DIRECT"},
    "suggest_ads_txt_cleanup": {"target": "demo:acme-news.example"},
    "build_ads_txt": {"partners_csv": "domain,account_id,relationship\nssp.example,1,DIRECT\n"},
    "validate_schain": {"schain": "demo:clean"},
    "validate_sellers_json": {"target": "demo:sloppy-exchange.example"},
    "convert_schain": {"schain": "1.0,1!ssp.example,1234,1"},
    "inspect_capture": {"capture": "demo:broken"},
    "check_app_ads": {"target": "demo:com.acme.puzzle"},
    "scan_creative": {"creative": "demo:malicious"},
    "check_domains": {"domains": ["ads.example"]},
    "build_block_list": {"creatives": ["demo:malicious"]},
}
# Tools that work on one line or tag: (the tool that lists them, the field that holds the ID).
FROM_LIST = {
    "get_line_item": ("line_item_id", "gam_pacing_report", "line_item_id"),
    "gam_delivery_doctor": ("line_item", "gam_pacing_report", "line_item_id"),
    "ss_get_demand_tag": ("demand_tag_id", "ss_supply_demand_map", "demand_tag_id"),
    "ss_delivery_doctor": ("tag", "ss_supply_demand_map", "demand_tag_id"),
}


def find(data: object, key: str) -> str | None:
    """The first value stored under ``key``, however deep."""
    if isinstance(data, dict):
        if data.get(key):
            return str(data[key])
        data = list(data.values())
    if isinstance(data, list):
        return next((hit for item in data if (hit := find(item, key))), None)
    return None


async def check(name: str, server: dict, local: bool) -> str:
    command = str(LOCAL / name) if local else server["command"]
    args = ["serve"] if local else server["args"]
    problems = []
    async with Client(StdioServerParameters(command=command, args=args), read_timeout_seconds=120) as client:
        tools = (await client.list_tools()).tools
        assert tools, "no tools listed"
        for t in tools:
            if t.annotations is None:  # every OpenAds tool says whether it can change anything
                problems.append(f"{t.name} has no annotations")
            tool_args = ARGS.get(t.name, {})
            if t.name in FROM_LIST:
                arg, lister, key = FROM_LIST[t.name]
                listed = await client.call_tool(lister, {})
                tool_args = {arg: find(listed.structured_content, key)}
            res = await client.call_tool(t.name, tool_args)
            if res.is_error:
                problems.append(f"{t.name}: {res.content[0].text[:300]}")
    assert not problems, "; ".join(problems)
    return f"ok  {name}: {len(tools)} tools, all answered"


async def main() -> int:
    failed = 0
    for name, server in SERVERS.items():
        try:
            print(await check(name, server, "--local" in sys.argv), flush=True)
        except Exception as e:  # report every server, then fail
            failed += 1
            print(f"FAIL {name}: {type(e).__name__}: {e}", flush=True)
    print(json.dumps({"servers": len(SERVERS), "failed": failed}))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
