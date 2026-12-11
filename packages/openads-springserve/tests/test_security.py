"""Guards: https only, no secret files, no write tools when writes are off."""

from __future__ import annotations

from pathlib import Path

import pytest
from mcp import Client
from openads_core.connectors.base import ConnectorError
from openads_core.runtime import Runtime
from openads_core.server import build_server

from openads_springserve.connector import SpringServeConnector
from openads_springserve.ops import read_io
from openads_springserve.product import PRODUCT


def test_plain_http_base_url_is_refused() -> None:
    with pytest.raises(ConnectorError, match="https://"):
        SpringServeConnector("qa@acme.example", "x", base_url="http://console.springserve.example")


def test_io_reader_refuses_secret_files(tmp_path: Path) -> None:
    key = tmp_path / "id_rsa"
    key.write_text("not a real key, only a file the tool must not read\n")
    with pytest.raises(ValueError, match="Refused to read"):
        read_io(str(key))
    hidden = tmp_path / ".aws" / "io.csv"
    hidden.parent.mkdir()
    hidden.write_text("demand tag,cpm\nX,1\n")
    with pytest.raises(ValueError, match="hidden"):
        read_io(str(hidden))
    with pytest.raises(ConnectorError, match="not found"):
        read_io("missing-io.csv")


def test_io_reader_reads_a_csv_file(tmp_path: Path) -> None:
    io = tmp_path / "io.csv"
    io.write_text("demand tag,cpm\nAdatum Video – Direct,12\n")
    assert len(read_io(str(io))) == 1


@pytest.mark.anyio
async def test_no_write_tools_when_writes_are_off(rt: Runtime, rt_readonly: Runtime) -> None:
    async with Client(build_server(PRODUCT, rt)) as client:
        on = {t.name for t in (await client.list_tools()).tools}
    async with Client(build_server(PRODUCT, rt_readonly)) as client:
        off = {t.name for t in (await client.list_tools()).tools}
        res = await client.call_tool("pause_or_resume", {"entity_id": "dt-8004", "action": "pause"})
    assert on - off == {"pause_or_resume", "ss_update_demand_priorities"}
    assert res.is_error
