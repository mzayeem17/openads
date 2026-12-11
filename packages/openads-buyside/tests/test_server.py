from __future__ import annotations

from pathlib import Path

import pytest
from mcp import Client
from openads_core.runtime import Runtime
from openads_core.server import build_server
from typer.testing import CliRunner

from openads_buyside import __version__
from openads_buyside.cli import app
from openads_buyside.demo import SAMPLES, export
from openads_buyside.product import PRODUCT

runner = CliRunner()
ALL = {
    "supply_path_audit",
    "dsp_pacing",
    "dsp_trends",
    "dsp_deal_check",
    "deal_debug",
    "google_ads_queries",
    "google_ads_search_term_waste",
    "google_ads_pmax_waste",
    "google_ads_placement_review",
}


@pytest.mark.anyio
async def test_server_lists_and_calls_tools(rt: Runtime) -> None:
    async with Client(build_server(PRODUCT, rt)) as client:
        tools = (await client.list_tools()).tools
        assert {t.name for t in tools} == ALL
        assert all(t.annotations and t.annotations.read_only_hint for t in tools), (
            "nothing here writes"
        )
        res = await client.call_tool("deal_debug", {"publisher_report": "demo"})
        assert not res.is_error and "7 of 8 deal(s)" in str(res.content)
        bad = await client.call_tool("dsp_pacing", {"report": "Foo,Bar\n1,2\n"})
        assert bad.is_error and "no column for: date" in str(bad.content)


@pytest.mark.anyio
async def test_profiles_expose_only_their_tools(rt: Runtime) -> None:
    async with Client(build_server(PRODUCT, rt, profile="search")) as client:
        search = {t.name for t in (await client.list_tools()).tools}
    async with Client(build_server(PRODUCT, rt, profile="trader")) as client:
        trader = {t.name for t in (await client.list_tools()).tools}
    assert search == {n for n in ALL if n.startswith("google_ads")}
    assert trader == ALL - search


@pytest.mark.anyio
async def test_a_model_cannot_read_secret_files(rt: Runtime, tmp_path: Path) -> None:
    secret = tmp_path / ".env"
    secret.write_text("TOKEN=not-a-real-token\n")
    async with Client(build_server(PRODUCT, rt)) as client:
        res = await client.call_tool("supply_path_audit", {"report": str(secret)})
    assert res.is_error and "not-a-real-token" not in str(res.content)


def test_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENADS_HOME", str(tmp_path / "home"))
    assert f"openads-buyside {__version__}" in runner.invoke(app, ["--version"]).output
    assert "supply_path_audit" in runner.invoke(app, ["tools"]).output
    res = runner.invoke(app, ["call", "google_ads_queries", '{"days": 7}'])
    assert res.exit_code == 0 and "LAST_7_DAYS" in res.output
    out = runner.invoke(app, ["demo", "export", str(tmp_path / "samples")])
    assert out.exit_code == 0 and len(list((tmp_path / "samples").iterdir())) == len(SAMPLES)


def test_samples_feed_the_tools_from_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENADS_HOME", str(tmp_path / "home"))
    paths = {p.name: p for p in export(tmp_path / "samples")}
    args = f'{{"publisher_report": "{paths["publisher_deals.csv"]}", "buyer_report": "{paths["buyer_deals.csv"]}"}}'
    res = runner.invoke(app, ["call", "deal_debug", args])
    assert res.exit_code == 0 and "7 of 8 deal(s)" in res.output
    pmax = runner.invoke(
        app,
        [
            "call",
            "google_ads_pmax_waste",
            f'{{"report": "{paths["google_ads_pmax_search_categories.json"]}"}}',
        ],
    )
    assert pmax.exit_code == 0 and "475 clicks" in pmax.output
