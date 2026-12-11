"""SpringServe Copilot tools on the demo account."""

from __future__ import annotations

from typing import Any

import pytest
from conftest import END
from openads_core.analysis.vast_codes import VAST_CODES, explain
from openads_core.connectors.base import ConnectorError
from openads_core.runtime import Runtime
from openads_core.tools import all_tools

from openads_springserve.demo import SpringServeDemoConnector
from openads_springserve.product import PRODUCT


def call(rt: Runtime, name: str, **kw: Any) -> dict[str, Any]:
    tools = {t.name: t for t in all_tools(PRODUCT, rt)}
    out: dict[str, Any] = tools[name].fn(**kw)
    return out


def test_vast_codes() -> None:
    assert explain(402).meaning.startswith("Timeout of media file")
    assert "sub-code" in explain("499").meaning
    assert "Platform-specific" in explain("1234").meaning
    assert {"100", "200", "300", "400", "900"} <= set(VAST_CODES)


def test_native_report_demo(ss: SpringServeDemoConnector) -> None:
    out = ss.native_report(
        END,
        END,
        ["demand_tag_id", "device_id"],
        ["revenue", "fill_rate", "nonsense"],
        filters={"demand_tag_ids": ["dt-8001"]},
        interval="cumulative",
    )
    assert out["rows"] and all(r["demand_tag_id"] == "dt-8001" for r in out["rows"])
    assert all(0 <= r["fill_rate"] <= 1 for r in out["rows"] if r["fill_rate"] is not None)
    assert all("demand_tag_name" in r for r in out["rows"])
    assert any("nonsense" in n for n in out["notes"])
    hourly = ss.native_report(END, END, ["supply_tag_id"], ["impressions"], interval="hour")
    assert {r["hour"] for r in hourly["rows"]} >= {"00", "23"}
    with pytest.raises(ConnectorError, match="not in the demo data"):
        ss.native_report(END, END, ["planet_id"], [])
    with pytest.raises(ConnectorError, match="interval"):
        ss.native_report(END, END, [], [], interval="weekly")
    with pytest.raises(ConnectorError, match="not supported"):
        ss.native_report(END, END, [], [], filters={"planet_ids": ["1"]})
    flt = {"device_ids": ["7"], "supply_partner_ids": ["site-contoso-tv"]}
    by_device = ss.native_report(END, END, ["device_id"], ["impressions"], flt, "cumulative")
    assert by_device["rows"] and {r["device_id"] for r in by_device["rows"]} == {"7"}


def test_ss_report_tool(rt: Runtime) -> None:
    out = call(
        rt,
        "ss_report",
        dimensions=["demand_partner_id"],
        metrics=["revenue", "cpm"],
        start_date="last_7_days",
        limit=2,
    )
    assert len(out["rows"]) == 2 and "showing top 2" in out["notes"][-1]
    revs = [r["revenue"] for r in out["rows"]]
    assert revs == sorted(revs, reverse=True)


def test_supply_demand_map(rt: Runtime) -> None:
    out = call(rt, "ss_supply_demand_map")
    assert "supply tag" in out["verdict"]
    one = call(rt, "ss_supply_demand_map", supply_tag="st-602")
    assert len(one["waterfalls"]) == 1


def test_scorecard_finds_planted_problems(rt: Runtime) -> None:
    out = call(rt, "ss_demand_scorecard", level="demand_tag", start_date="last_7_days")
    flags = {c["demand_tag"]: c["flags"] for c in out["scorecard"]}
    assert any("error rate" in f for f in flags["Fabrikam CTV – PMP"])
    assert any("timeout rate" in f for f in flags["Fourth Coffee DSP – Open"])
    assert out["verdict"].startswith("2 of 6")
    partner = call(rt, "ss_demand_scorecard")
    assert "partner" in partner["verdict"]
    with pytest.raises(ValueError):
        call(rt, "ss_demand_scorecard", level="site")


def test_pod_performance_finds_midroll(rt: Runtime) -> None:
    out = call(rt, "ss_pod_performance", start_date="last_7_days")
    weakest = out["supply_tags"][0]
    assert weakest["supply_tag_id"] == "st-602" and "diagnosis" in weakest
    assert 0.4 < weakest["pod_time_fill_rate"] < 0.6
    assert "Midroll" in out["verdict"]
    assert call(rt, "ss_pod_performance", min_time_fill=0.0)["verdict"].startswith("0 of")


def test_vast_errors_finds_fabrikam(rt: Runtime) -> None:
    out = call(rt, "ss_vast_errors", start_date="last_7_days")
    assert out["verdict"].startswith("Fabrikam CTV")
    codes = [c["code"] for c in out["demand_tags"][0]["top_codes"]][:2]
    assert set(codes) == {"402", "303"}
    one = call(
        rt,
        "ss_vast_errors",
        demand_tag="dt-8003",
        start_date="2026-12-01",
        end_date=END.isoformat(),
    )
    assert all(t["demand_tag"].startswith("Coho") for t in one["demand_tags"])


def test_demand_tag_settings_and_reorder(rt: Runtime, rt_readonly: Runtime) -> None:
    dt = call(rt, "ss_get_demand_tag", demand_tag_id="dt-8005")
    assert dt["entity"]["attributes"]["timeout_ms"] == 2500
    with pytest.raises(ConnectorError):
        call(rt, "ss_get_demand_tag", demand_tag_id="li-5001")
    # Move Fourth Coffee above Coho on st-601; every other tag is kept.
    dry = call(rt, "ss_update_demand_priorities", supply_tag_id="st-601",
               priorities=[{"demand_tag_id": "dt-8005", "tier": 2, "priority": 1}])  # fmt: skip
    after = dry["diff"]["changes"][0]["after"]
    assert len(after) == 5 and after[1]["demand_tag_id"] in ("dt-8002", "dt-8005")
    done = call(rt, "ss_update_demand_priorities", supply_tag_id="st-601",
                priorities=[{"demand_tag_id": "dt-8005", "tier": 2, "priority": 1}],
                dry_run=False, confirm_token=dry["confirm_token"])  # fmt: skip
    assert done["verdict"].startswith("Applied")
    with pytest.raises(ConnectorError):
        call(rt, "ss_update_demand_priorities", supply_tag_id="st-999", priorities=[])
    ro = call(rt_readonly, "pause_or_resume", entity_id="dt-8005", action="pause")
    assert ro["writes_enabled"] is False
