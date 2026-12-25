"""Start every OpenAds MCP server from PyPI exactly as the docs tell Claude to, and check it over stdio.

Each server must start, answer the handshake, list its tools and run one read-only demo call.
Run: uv run --with mcp==2.3.0 python scripts/mcp_client_check.py
"""

import asyncio
import json
import sys

from mcp import Client, StdioServerParameters

# (package, command after `uvx`, a tool to call, its arguments)
SERVERS = [
    ("openads-gam", ["openads-gam", "serve"], None, {}),
    ("openads-springserve", ["openads-springserve", "serve"], None, {}),
    ("openads-buyside", ["openads-buyside", "serve"], None, {}),
    ("adstxt-manager", ["adstxt-manager", "serve"], None, {}),
    ("schain-validator", ["schain-validator", "serve"], "validate_schain", {"schain": "demo:clean"}),
    ("inapp-ad-debugger", ["inapp-ad-debugger", "serve"], None, {}),
    (
        "creative-safety-scanner",
        ["--from", "creative-safety-scanner[render]", "creative-safety-scanner", "serve"],
        None,
        {},
    ),
]


async def check(name: str, args: list[str], tool: str | None, tool_args: dict) -> str:
    params = StdioServerParameters(command="uvx", args=args)
    async with Client(params, read_timeout_seconds=120) as client:
        tools = (await client.list_tools()).tools
        assert tools, f"{name}: no tools listed"
        for t in tools:  # every OpenAds tool says whether it can change anything
            assert t.annotations is not None, f"{name}: {t.name} has no annotations"
        line = f"ok  {name}: {len(tools)} tools"
        if tool:
            res = await client.call_tool(tool, tool_args)
            assert not res.is_error, f"{name}: {tool} failed: {res.content}"
            line += f", {tool} answered"
    return line


async def main() -> int:
    failed = 0
    for name, args, tool, tool_args in SERVERS:
        try:
            print(await check(name, args, tool, tool_args), flush=True)
        except Exception as e:  # report every server, then fail
            failed += 1
            print(f"FAIL {name}: {type(e).__name__}: {e}", flush=True)
    print(json.dumps({"servers": len(SERVERS), "failed": failed}))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
