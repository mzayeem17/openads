"""The MCP server over the protocol, with an in-process client."""

import json
from typing import Any

import pytest
from mcp import Client

from vast_inspector.server import build_server

pytestmark = pytest.mark.anyio

TOOLS = {"inspect_vast_tag", "explain_vast_error", "check_vast_macros", "list_ctv_devices"}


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


async def test_inspect_over_mcp() -> None:
    async with Client(build_server()) as client:
        res = await client.call_tool("inspect_vast_tag", {"tag": "demo:ctv-chain", "device": "roku"})
    data = payload(res)
    assert data["verdict"].startswith("Plays, with")
    assert len(data["hops"]) == 3


async def test_other_tools_over_mcp() -> None:
    async with Client(build_server()) as client:
        err = payload(await client.call_tool("explain_vast_error", {"code": 901}))
        mac = payload(await client.call_tool("check_vast_macros", {"url": "https://ssp.northwind.example/v?ifa=[IFA]"}))
        dev = payload(await client.call_tool("list_ctv_devices", {}))
    assert err["code"] == 901
    assert mac["template"] is True
    assert {d["key"] for d in dev} == {"roku", "firetv", "androidtv"}


def test_instructions_carry_credit() -> None:
    assert "OpenAds by Zayeem" in (build_server().instructions or "")
