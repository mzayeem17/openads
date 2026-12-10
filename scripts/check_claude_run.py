"""Check a `claude -p --output-format stream-json --verbose` run against the OpenAds MCP servers.

Without an API key Claude Code still starts every server and lists its tools before it asks to log in,
so the connection check always runs. With --expect-call (needs a key) the model must also call that tool.
Usage: python scripts/check_claude_run.py out.jsonl scripts/claude-mcp.json [--expect-call mcp__server__tool]
"""

import json
import sys


def check(events: list[dict], servers: list[str], expect_call: str | None) -> list[str]:
    errors = []
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), None)
    if init is None:
        return ["no init event: Claude Code did not start"]
    status = {s["name"]: s.get("status") for s in init.get("mcp_servers", [])}
    tools = init.get("tools", [])
    for name in servers:
        if status.get(name) != "connected":
            errors.append(f"{name}: status {status.get(name)!r}, expected 'connected'")
        elif not any(t.startswith(f"mcp__{name}__") for t in tools):
            errors.append(f"{name}: connected but Claude Code sees no tools")
    if expect_call:
        calls = [
            c.get("name")
            for e in events
            if e.get("type") == "assistant"
            for c in e.get("message", {}).get("content", [])
            if c.get("type") == "tool_use"
        ]
        if expect_call not in calls:
            errors.append(f"the model did not call {expect_call} (calls: {calls})")
        result = next((e for e in events if e.get("type") == "result"), {})
        if result.get("is_error"):
            errors.append(f"the run ended in an error: {result.get('result')}")
    return errors


def main(argv: list[str]) -> int:
    events = [json.loads(line) for line in open(argv[1]) if line.strip()]
    servers = list(json.load(open(argv[2]))["mcpServers"])
    expect = argv[argv.index("--expect-call") + 1] if "--expect-call" in argv else None
    errors = check(events, servers, expect)
    for name in servers:
        print(("FAIL " if any(e.startswith(f"{name}:") for e in errors) else "ok   ") + name)
    for e in errors:
        print("  " + e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
