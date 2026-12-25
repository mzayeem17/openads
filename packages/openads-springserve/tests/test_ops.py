"""SpringServe Delivery Doctor, launch QA and floor audit on the demo account (synthetic data)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import END
from openads_core.connectors.base import ConnectorError
from openads_core.connectors.demo.world import PLANTED, DemoWorld
from openads_core.profiles import select_tools
from openads_core.runtime import Runtime
from openads_core.tools import all_tools
from typer.testing import CliRunner

from openads_springserve import ops
from openads_springserve.cli import app
from openads_springserve.fixtures import IO_MISMATCHES, IO_NOT_TRAFFICKED, io_csv
from openads_springserve.product import PRODUCT


def call(rt: Runtime, name: str, **kw: Any) -> dict[str, Any]:
    tools = {t.name: t for t in all_tools(PRODUCT, rt)}
    out: dict[str, Any] = tools[name].fn(**kw)
    return out


def causes(r: dict[str, Any]) -> list[str]:
    return [c["cause"] for c in r["causes"]]


# ------------------------------------------------------------------ delivery doctor


def test_doctor_direct_tag_behind_its_goal(rt: Runtime) -> None:
    r = call(rt, "ss_delivery_doctor", tag=PLANTED["underdelivery_springserve"]["demand_tag"])
    p = r["pacing"]
    assert p["will_finish"] is False and p["share_of_goal_delivered"] < p["share_of_flight_gone"]
    assert p["needed_daily_impressions"] > p["recent_daily_impressions"] > 0
    assert p["projected_share_of_goal"] < 0.9 and p["flight"]["days_left"] == 10
    assert causes(r)[0] == "waterfall_position" and "narrow_supply" in causes(r)
    assert [c["rank"] for c in r["causes"]] == [1, 2]
    top = r["causes"][0]
    assert "tier 3" in top["finding"] and "ss_update_demand_priorities" in top["fix"]
    assert {a["demand_tag_id"] for a in top["evidence"]["tags_ahead"]} == {
        "dt-8001",
        "dt-8002",
        "dt-8003",
    }
    assert "ends at" in r["verdict"] and "Main cause" in r["verdict"]


def test_doctor_slow_programmatic_tag(rt: Runtime) -> None:
    r = call(rt, "ss_delivery_doctor", tag=PLANTED["high_timeouts"]["demand_tag"])
    assert {"timeouts", "low_bid_rate", "rate_under_floor", "vast_errors"} <= set(causes(r))
    by = {c["cause"]: c for c in r["causes"]}
    assert by["timeouts"]["evidence"]["timeout_rate"] == pytest.approx(0.12, abs=0.01)
    assert by["rate_under_floor"]["evidence"]["supply_tags"][0]["supply_tag_id"] == "st-701"
    assert r["pacing"] is None and r["performance"]["bid_rate"] < 0.35
    stakes = [c["impressions_at_stake_per_day"] for c in r["causes"]]
    assert stakes == sorted(stakes, reverse=True), "causes are ranked by impact"


def test_doctor_error_spike_and_a_healthy_tag(rt: Runtime) -> None:
    r = call(rt, "ss_delivery_doctor", tag="Fabrikam CTV – PMP")
    assert causes(r) == ["vast_errors"]
    codes = r["causes"][0]["evidence"]["top_codes"]
    assert {c["code"] for c in codes} >= {"402", "303"} and codes[0]["meaning"]
    ok = call(rt, "ss_delivery_doctor", tag="dt-8002", days=14)
    assert ok["causes"] == [] and "No delivery problem found" in ok["verdict"]


def test_doctor_supply_tag(rt: Runtime) -> None:
    r = call(rt, "ss_delivery_doctor", tag=PLANTED["low_midroll_pod_fill"]["supply_tag"])
    assert causes(r)[0] == "low_pod_fill" and r["pod_slot_fill"] < 0.6
    assert r["waterfall"][0]["tier"] == 1 and r["floor"]["amount"] == 8.0
    fast = call(rt, "ss_delivery_doctor", tag="Litware FAST")
    assert set(causes(fast)) == {"slow_or_failing_demand", "floor_above_demand"}
    assert "Fourth Coffee DSP" in fast["causes"][0]["finding"]


def test_doctor_edge_cases(rt: Runtime) -> None:
    with pytest.raises(ConnectorError, match="no demand tag or supply tag"):
        call(rt, "ss_delivery_doctor", tag="nope")
    with pytest.raises(ValueError):
        call(rt, "ss_delivery_doctor", tag="dt-8002", days=0)
    c = rt.one("springserve")
    dt = c.entity("dt-8002")
    assert dt is not None
    acc = ops.Account(c, END, END)
    paused = dt.model_copy(update={"status": "paused"})
    assert causes(ops.diagnose_demand_tag(acc, paused, END))[0] == "not_active"
    loose = dt.model_copy(update={"id": "dt-x", "name": "Unattached"})
    r = ops.diagnose_demand_tag(acc, loose, END)
    assert causes(r) == ["no_supply"]
    over = dt.model_copy(
        update={
            "attributes": {
                **dt.attributes,
                "goal_impressions": 1000,
                "start": "2026-11-01T00:00:00-05:00",
                "end": "2026-11-30T23:59:00-05:00",
            }
        }
    )
    assert "flight_over" in causes(ops.diagnose_demand_tag(acc, over, END))


# ------------------------------------------------------------------ launch QA


def test_qa_finds_the_planted_tag_mistakes(rt: Runtime) -> None:
    r = call(rt, "ss_qa_tags")
    by = {t["demand_tag_id"]: t for t in r["tags"]}
    assert set(PLANTED["ss_tag_qa"]) <= {k for k, v in by.items() if v["result"] == "fail"}
    assert any("plain http" in i["finding"] for i in by["dt-8003"]["issues"])
    checks = [(i["check"], i["severity"]) for i in by["dt-8005"]["issues"]]
    assert ("vast_endpoint_url", "high") in checks and ("rate", "high") in checks
    assert "timeout_ms" not in dict(checks), "2,500 ms is under SpringServe's default of 3 seconds"
    assert checks[0][1] == "high", "worst first"
    assert by["dt-8002"]["result"] == "pass" and by["dt-8002"]["issues"] == []
    assert by["dt-8006"]["result"] == "pass", "a house tag needs no rate"
    assert r["failed"] == 3 and r["passed"] == 3 and r["verdict"].startswith("3 of 6")


def test_qa_against_the_sample_io(rt: Runtime, tmp_path: Path) -> None:
    r = call(rt, "ss_qa_tags", io="demo:sample_io")
    assert r["not_trafficked"] == IO_NOT_TRAFFICKED and len(r["tags"]) == 1
    tag = r["tags"][0]
    assert tag["demand_tag_id"] == "dt-8004" and tag["result"] == "fail" and tag["in_io"]
    assert sorted(i["check"] for i in tag["issues"]) == sorted(IO_MISMATCHES["dt-8004"])
    cpm = next(i for i in tag["issues"] if i["check"] == "cpm")
    assert cpm["evidence"] == {"io": "30.00", "trafficked": "28.00"} and "rate" in cpm["fix"]
    path = tmp_path / "io.csv"
    path.write_text(io_csv(DemoWorld(END)))
    assert call(rt, "ss_qa_tags", io=str(path))["failed"] == 1
    text = "Tag ID,Geo,Supply\ndt-8004,US;CA,Contoso – CTV Preroll\n"
    by_id = call(rt, "ss_qa_tags", io=text)["tags"][0]
    assert sorted(i["check"] for i in by_id["issues"]) == ["geo", "supply_tags"]


def test_qa_selection_naming_and_errors(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    camp = call(rt, "ss_qa_tags", campaign="Adatum Video – Holiday CTV")
    assert [t["demand_tag_id"] for t in camp["tags"]] == ["dt-8004"] and camp["failed"] == 0
    named = call(rt, "ss_qa_tags", demand_tags=["dt-8002", "dt-8006"], naming_pattern=r" – CTV$")
    by = {t["demand_tag_id"]: t for t in named["tags"]}
    assert by["dt-8002"]["issues"] == [] and by["dt-8006"]["issues"][0]["check"] == "naming"
    assert by["dt-8006"]["result"] == "pass", "a naming miss does not fail the tag"
    monkeypatch.setenv(ops.NAMING_ENV, r"^ZZ")
    assert call(rt, "ss_qa_tags", demand_tags=["dt-8002"])["naming_rule"] == "^ZZ"
    for kw, err in (
        ({"demand_tags": ["nope"]}, ConnectorError),
        ({"campaign": "nope"}, ConnectorError),
        ({"naming_pattern": "("}, ValueError),
        ({"io": "missing.csv"}, ConnectorError),
        ({"io": "colour,shape\nred,round\n"}, ConnectorError),
        ({"io": "name,cpm\n"}, ConnectorError),
    ):
        with pytest.raises(err):
            call(rt, "ss_qa_tags", **kw)


def test_check_tag_blocking_cases(rt: Runtime) -> None:
    c = rt.one("springserve")
    acc = ops.Account(c, END, END)
    dt = c.entity("dt-8004")
    assert dt is not None
    broken = dt.model_copy(
        update={
            "id": "dt-new",
            "name": "New tag",
            "status": "paused",
            "parent_id": None,
            "attributes": {
                "kind": "direct",
                "end": "2026-11-01T23:59:00-05:00",
                "start": "2026-11-20T00:00:00-05:00",
            },
        }
    )
    found = {i["check"]: i["severity"] for i in ops.check_tag(acc, broken, END, None)}
    assert found["status"] == found["supply"] == found["end_date"] == "blocking"
    assert found["start_date"] == "blocking" and found["rate"] == "high"
    assert found["goal_impressions"] == "high"
    assert found["campaign"] == "low"
    no_url = dt.model_copy(
        update={"attributes": {"kind": "programmatic", "tier": 1, "priority": 1}}
    )
    assert ops.check_tag(acc, no_url, END, None)[0]["check"] == "vast_endpoint_url"
    st = c.entity("st-601")
    assert st is not None
    unplaced = {"demand_tag_priorities": [{"demand_tag_id": "dt-8004"}]}
    acc.supply = {st.id: st.model_copy(update={"attributes": unplaced})}
    assert "priority" in {i["check"] for i in ops.check_tag(acc, dt, END, None)}


# ------------------------------------------------------------------ floor audit


def test_floor_audit_finds_the_rate_under_the_floor(rt: Runtime) -> None:
    r = call(rt, "ss_floor_audit")
    planted = PLANTED["ss_rate_under_floor"]
    first = r["findings"][0]
    assert first["issue"] == "rate_under_floor" and first["severity"] == "high"
    assert first["supply_tag_id"] == planted["supply_tag"]
    assert first["evidence"]["demand_tag_id"] == planted["demand_tag"]
    assert first["evidence"]["floor"] == planted["floor"] and first["evidence"]["rate"] == 9.0
    rows = {s["supply_tag_id"]: s for s in r["supply_tags"]}
    assert set(rows) == {"st-501", "st-601", "st-602", "st-701"}
    assert rows["st-701"]["floor_to_ecpm"] > rows["st-601"]["floor_to_ecpm"]
    assert r["verdict"].startswith("4 of 4 supply tag(s) have a floor")
    with pytest.raises(ValueError):
        call(rt, "ss_floor_audit", days=400)


def test_floor_audit_other_findings(rt: Runtime) -> None:
    c = rt.one("springserve")
    acc = ops.Account(c, END, END)
    st = acc.supply["st-501"]
    acc.supply["st-501"] = st.model_copy(
        update={"attributes": {k: v for k, v in st.attributes.items() if k != "floor"}}
    )
    hi = acc.supply["st-602"]
    acc.supply["st-602"] = hi.model_copy(
        update={"attributes": {**hi.attributes, "floor": {"amount": 14.5, "currency": "USD"}}}
    )
    lo = acc.supply["st-601"]
    acc.supply["st-601"] = lo.model_copy(
        update={"attributes": {**lo.attributes, "floor": {"amount": 1.0, "currency": "USD"}}}
    )
    issues = {f["issue"] for f in ops.floor_audit(acc, END)["findings"]}
    assert {"no_floor", "floor_above_clearing", "floor_well_below_clearing"} <= issues
    assert "inconsistent_floors" in issues, "two Contoso CTV tags with different floors"


def test_shared_floor_lab_works_on_springserve(rt: Runtime) -> None:
    r = call(rt, "floor_simulate", new_floor=10.0, ad_unit="st-602")
    assert r["platform"] == "springserve" and r["current_floor"]["amount"] == 8.0
    assert r["revenue_change"]["amount"] < 0 and "loses money" in r["verdict"]
    assert call(rt, "floor_breakeven", current_ecpm=2.0, new_ecpm=2.4, current_fill=0.75)[
        "break_even_fill"
    ] == pytest.approx(0.625)


# ------------------------------------------------------------------ registration


def test_profiles_and_cli_export(rt: Runtime, tmp_path: Path) -> None:
    specs = all_tools(PRODUCT, rt)
    names = {"ss_delivery_doctor", "ss_qa_tags", "ss_floor_audit"}
    assert names <= {s.name for s in specs} and not any(s.write for s in specs if s.name in names)
    assert {"ss_delivery_doctor", "ss_qa_tags"} <= {s.name for s in select_tools(specs, "adops")}
    assert "ss_floor_audit" in {s.name for s in select_tools(specs, "yield")}
    assert names <= {s.name for s in select_tools(specs, "troubleshoot")}
    res = CliRunner().invoke(app, ["demo", "export", str(tmp_path / "out")])
    assert res.exit_code == 0 and (tmp_path / "out" / "sample_io.csv").read_text().startswith(
        "name,"
    )
