"""The MCP server over the protocol, with an in-process client."""

import json
from typing import Any

import pytest
from mcp import Client

from adstxt_manager.server import INSTRUCTIONS, build_server

pytestmark = pytest.mark.anyio

TOOLS = {"check_ads_txt", "diff_ads_txt", "suggest_ads_txt_cleanup", "build_ads_txt", "check_adagents_json"}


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
    assert "OpenAds by Zayeem" in INSTRUCTIONS


async def test_check_one_and_many() -> None:
    async with Client(build_server()) as client:
        one = payload(await client.call_tool("check_ads_txt", {"targets": ["demo:acme-news.example"]}))
        lines = payload(
            await client.call_tool("check_ads_txt", {"targets": ["demo:acme-news.example"], "show_lines": True})
        )
        many = payload(
            await client.call_tool(
                "check_ads_txt", {"targets": ["demo:acme-news.example", "demo:northwind-sports.example"]}
            )
        )
    assert one["verdict"].startswith("Invalid") and "line_checks" not in one
    assert len(lines["line_checks"]) == 12
    assert many["checked"] == 2 and len(many["results"]) == 2


async def test_diff_cleanup_build() -> None:
    async with Client(build_server()) as client:
        d = payload(
            await client.call_tool(
                "diff_ads_txt", {"old_text": "a.example, 1, DIRECT\n", "new_text": "b.example, 2, DIRECT\n"}
            )
        )
        c = payload(await client.call_tool("suggest_ads_txt_cleanup", {"target": "demo:acme-news.example"}))
        c2 = payload(
            await client.call_tool(
                "suggest_ads_txt_cleanup",
                {"target": "demo:acme-news.example", "usage_csv": "ssp-one.example,1001,5\n"},
            )
        )
        broken = payload(await client.call_tool("suggest_ads_txt_cleanup", {"target": "demo:tailspin-travel.example"}))
        b = payload(
            await client.call_tool(
                "build_ads_txt",
                {"partners_csv": "ssp.example,1,DIRECT\n", "owner_domain": "pub.example", "app": True},
            )
        )
    assert d["changed"] and len(d["added"]) == 1
    assert c["removed"] == 2
    assert any(s["code"] == "unused-reseller" for s in c2["suggestions"])
    assert broken["suggestions"] == [] and broken["verdict"].startswith("Broken")
    assert b["text"].startswith("# app-ads.txt") and b["lines"] == 1
