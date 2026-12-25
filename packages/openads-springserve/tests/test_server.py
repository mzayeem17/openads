"""OpenAds SpringServe end to end over MCP, and the product wiring."""

from pathlib import Path

import pytest
from mcp import Client
from openads_core.config import Settings
from openads_core.connectors.base import ConnectorError
from openads_core.runtime import Runtime, build_connectors
from openads_core.server import build_server
from openads_core.tools import all_tools
from typer.testing import CliRunner

from openads_springserve.cli import app
from openads_springserve.product import PRODUCT

EXPECTED = {
    "adops": {
        "list_accounts", "inventory_tree", "targeting_lookup", "find_campaign",
        "pause_or_resume", "ss_get_demand_tag", "ss_update_demand_priorities",
        "ss_supply_demand_map", "reconcile_delivery", "reconcile_billing", "month_close",
        "morning_summary",
        "ss_delivery_doctor", "ss_qa_tags",
    },
    "yield": {
        "list_accounts", "inventory_tree", "targeting_lookup", "run_report", "revenue_summary",
        "change_history", "diagnose_revenue_drop", "revenue_bridge", "detect_anomalies",
        "ss_report", "ss_demand_scorecard", "ss_pod_performance", "reconcile_delivery",
        "reconcile_billing", "month_close",
        "morning_summary", "weekly_partner_review", "publisher_scorecard",
        "run_alerts", "refresh_impact", "ss_floor_audit", "floor_breakeven", "floor_landscape",
        "floor_simulate", "floor_test_review",
    },
    "troubleshoot": {
        "list_accounts", "inventory_tree", "targeting_lookup", "find_campaign", "run_report",
        "revenue_summary", "change_history", "diagnose_revenue_drop", "revenue_bridge",
        "detect_anomalies", "ss_get_demand_tag", "ss_report", "ss_supply_demand_map",
        "ss_demand_scorecard", "ss_pod_performance", "ss_vast_errors", "reconcile_delivery",
        "morning_summary", "run_alerts", "ss_delivery_doctor", "ss_qa_tags", "ss_floor_audit",
    },
}  # fmt: skip


@pytest.mark.anyio
@pytest.mark.parametrize("profile", ["adops", "yield", "troubleshoot", "all"])
async def test_profiles(rt: Runtime, profile: str) -> None:
    async with Client(build_server(PRODUCT, rt, profile)) as client:
        names = {t.name for t in (await client.list_tools()).tools}
    if profile == "all":
        assert names == {s.name for s in all_tools(PRODUCT, rt)}
    else:
        assert names == EXPECTED[profile]


@pytest.mark.anyio
async def test_springserve_questions_over_mcp(rt: Runtime) -> None:
    async with Client(build_server(PRODUCT, rt)) as client:
        init = client.initialize_result if hasattr(client, "initialize_result") else None
        drop = await client.call_tool("diagnose_revenue_drop", {"day": "yesterday"})
        pods = await client.call_tool("ss_pod_performance", {"start_date": "last_7_days"})
        rec = await client.call_tool("reconcile_delivery", {"report": "demo:ssp_partner_report"})
        assert not rec.is_error
        assert "dt-8002" in {i["id"] for i in rec.structured_content["items"]}
        alerts = await client.call_tool("run_alerts", {})
        assert not alerts.is_error
        assert "Fabrikam CTV" in alerts.structured_content["message"]
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert init is None or "springserve" in str(init).lower()
    assert not drop.is_error and drop.structured_content["started_on"] == "2026-12-02"
    assert drop.structured_content["changes"][0]["entity_id"] == "dt-8001"
    assert "Midroll" in pods.structured_content["verdict"]
    ann = tools["ss_update_demand_priorities"].annotations
    assert ann is not None and ann.destructive_hint is True


def test_live_mode_needs_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("SPRINGSERVE_EMAIL", "SPRINGSERVE_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ConnectorError, match="SPRINGSERVE_EMAIL"):
        build_connectors(PRODUCT, Settings(mode="live"))
    monkeypatch.setenv("SPRINGSERVE_EMAIL", "api@example.com")
    monkeypatch.setenv("SPRINGSERVE_PASSWORD", "pw")
    monkeypatch.setenv("SPRINGSERVE_ACCOUNT_NAME", "Demo SS")
    (c,) = build_connectors(PRODUCT, Settings(mode="live"))
    assert c.account_name == "Demo SS" and not c.is_demo


def test_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENADS_HOME", str(tmp_path))
    monkeypatch.setenv("OPENADS_DEMO_END_DATE", "2026-12-05")
    monkeypatch.delenv("OPENADS_SPRINGSERVE_MODE", raising=False)
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert "openads-springserve" in runner.invoke(app, ["--version"]).output
    out = runner.invoke(app, ["call", "ss_vast_errors", '{"start_date": "last_7_days"}'])
    assert out.exit_code == 0 and "Fabrikam" in out.output
