"""The MCP server over the protocol, with an in-process client."""

import json
from typing import Any

import pytest
from mcp import Client

from schain_validator.server import INSTRUCTIONS, build_server

pytestmark = pytest.mark.anyio

TOOLS = {"validate_schain", "validate_sellers_json", "convert_schain"}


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
    assert "OpenAds by Zayeem" in INSTRUCTIONS and "demo:unauthorized" in INSTRUCTIONS


async def test_validate_schain() -> None:
    async with Client(build_server()) as client:
        clean = payload(await client.call_tool("validate_schain", {"schain": "demo:clean"}))
        bad = payload(await client.call_tool("validate_schain", {"schain": "demo:unauthorized", "diagram": "none"}))
        nope = payload(await client.call_tool("validate_schain", {"schain": "demo:nope"}))
    assert clean["ok"] and clean["verdict"].startswith("Verified") and clean["diagram"].startswith("flowchart LR")
    assert not bad["ok"] and "diagram" not in bad
    assert {f["code"] for f in bad["findings"]} == {"seller-not-authorized", "node-not-in-ads-txt"}
    assert nope["verdict"].startswith("Not checked: Unknown demo chain")


async def test_validate_sellers_json_and_convert() -> None:
    async with Client(build_server()) as client:
        s = payload(await client.call_tool("validate_sellers_json", {"target": "demo:sloppy-exchange.example"}))
        pasted = payload(
            await client.call_tool("validate_sellers_json", {"target": '{"version": "1.0", "sellers": []}'})
        )
        c = payload(await client.call_tool("convert_schain", {"schain": "1.0,1!exchange1.com,1234,1"}))
        none = payload(await client.call_tool("convert_schain", {"schain": "https://ads.example/tag"}))
    assert s["verdict"].startswith("Invalid: 6 error(s)") and s["counts"]["seller-id-conflict"] == 1
    assert pasted["target"] == "pasted JSON"
    assert c["schain"]["nodes"] == [{"asi": "exchange1.com", "sid": "1234", "hp": 1}]
    assert c["serialized"] == "1.0,1!exchange1.com,1234,1,,," and c["findings"] == []
    assert none["schain"] is None and none["findings"][0]["code"] == "no-schain"
