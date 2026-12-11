"""The MCP server over the protocol, with an in-process client."""

import json
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from inapp_ad_debugger.demo import GAID, TC
from inapp_ad_debugger.server import INSTRUCTIONS, build_server

from .conftest import bid, har

pytestmark = pytest.mark.anyio

TOOLS = {"inspect_capture", "check_app_ads"}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def payload(res: Any) -> Any:
    if res.structured_content is not None:
        sc = res.structured_content
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    return json.loads(res.content[0].text)


async def test_tools_are_listed_and_read_only() -> None:
    async with Client(build_server()) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == TOOLS
    for t in tools.values():
        assert t.annotations is not None
        assert t.annotations.read_only_hint is True and t.annotations.destructive_hint is False
    assert "OpenAds by Zayeem" in INSTRUCTIONS and "demo:broken" in INSTRUCTIONS


async def test_inspect_capture_demo() -> None:
    async with Client(build_server()) as client:
        broken = payload(await client.call_tool("inspect_capture", {"capture": "demo:broken"}))
        full = payload(await client.call_tool("inspect_capture", {"capture": "demo:healthy", "include_requests": True}))
    assert broken["ok"] is False and broken["verdict"].startswith("5 errors") and "calls" not in broken
    assert broken["app_ads"]["not_listed"] == ["Harborview Network"] and "Demo mode" in broken["notes"][0]
    assert GAID not in json.dumps(broken) and TC not in json.dumps(broken)
    assert full["ok"] is True and len(full["calls"]) == 4


async def test_inspect_capture_from_a_path_and_from_content(tmp_path: Path) -> None:
    f = tmp_path / "capture.har"
    f.write_bytes(har(bid()))
    async with Client(build_server()) as client:
        by_path = payload(
            await client.call_tool(
                "inspect_capture", {"capture": str(f), "bundle": "com.acme.other", "platform": "Android"}
            )
        )
        by_text = payload(await client.call_tool("inspect_capture", {"capture": har(bid()).decode()}))
        missing = payload(await client.call_tool("inspect_capture", {"capture": str(tmp_path / "no.har")}))
        bad = payload(await client.call_tool("inspect_capture", {"capture": str(f), "platform": "symbian"}))
        junk = payload(await client.call_tool("inspect_capture", {"capture": "demo:nope"}))
    assert any(x["code"] == "bundle-mismatch" for x in by_path["findings"])
    assert by_text["ok"] is True and by_text["ad_requests"] == 1
    assert missing["ok"] is False and "no such file" in missing["verdict"]
    assert bad["ok"] is False and "platform" in bad["verdict"]
    assert junk["ok"] is False and "Unknown demo" in junk["verdict"]


async def test_check_app_ads() -> None:
    async with Client(build_server()) as client:
        ok = payload(await client.call_tool("check_app_ads", {"target": "demo:com.acme.puzzle"}))
        gone = payload(await client.call_tool("check_app_ads", {"target": "demo:https://nothing.example"}))
        ios = payload(await client.call_tool("check_app_ads", {"target": "com.northwind.solitaire", "platform": "ios"}))
    assert ok["ok"] is True and ok["records"] == 4 and ok["developer_url"] == "https://acme-puzzle.example"
    assert gone["findings"][0]["code"] == "app-ads-not-found"
    assert ios["ok"] is False and "numeric App Store ID" in ios["verdict"]
