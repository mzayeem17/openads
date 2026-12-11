from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest

from openads_buyside.health import DELIVERY, PLAN, deal_check, pacing, trends
from openads_buyside.tables import read_table

Tool = Callable[[str], Callable[..., dict[str, Any]]]


def line(out: dict[str, Any], name: str) -> dict[str, Any]:
    return next(e for e in out["lines"] if e["line"].startswith(name))


def test_demo_pacing_finds_each_planted_line(tool: Tool) -> None:
    out = tool("dsp_pacing")("demo")
    assert out["as_of"] == "2026-12-06" and out["counts"] == {
        "not delivering": 1,
        "under-pacing": 1,
        "over-pacing": 1,
        "on pace": 1,
    }
    assert out["verdict"].startswith(
        "3 of 4 line(s) are off pace. Worst: Tailspin Toys – Retargeting (not delivering)"
    )
    assert (
        line(out, "Tailspin")["paced_on"] == "impressions"
        and line(out, "Tailspin")["daily_run_rate"] == 0
    )
    video = line(out, "Adatum Outdoor – Spring – Video")
    assert (
        video["status"] == "under-pacing"
        and video["projected_share_of_goal"] < 0.5
        and video["days_left"] == 9
    )
    assert (
        video["goal"] == {"amount": 45000.0, "currency": "USD"}
        and video["needed_per_day"]["amount"] > 3000
    )
    ctv = line(out, "Fabrikam Coffee")
    assert ctv["status"] == "over-pacing" and ctv["runs_out_on"] == "2026-12-08"
    assert line(out, "Adatum Outdoor – Spring – Display")["status"] == "on pace"


def report(
    rows: str, header: str = "Date,Line Item,Impressions,Spend,Budget,Start Date,End Date"
) -> Any:
    return read_table(f"{header}\n{rows}", DELIVERY, required=("date",))


def test_goals_can_ride_in_the_report_and_as_of_moves_the_day() -> None:
    table = report(
        "2027-01-01,L1,1000,100,1000,2027-01-01,2027-01-10\n2027-01-02,L1,1000,100,1000,2027-01-01,2027-01-10\n"
    )
    out = pacing(table, None)
    e = out["lines"][0]
    assert (
        e["status"] == "on pace"
        and e["pace"] == 1.0
        and e["projected_share_of_goal"] == 1.0
        and e["days_left"] == 8
    )
    late = pacing(table, None, as_of=date(2027, 1, 12))["lines"][0]
    assert late["status"] == "ended" and "finished at 20%" in late["note"]
    early = pacing(table, None, as_of=date(2026, 12, 30))["lines"][0]
    assert early["status"] == "not started"


def test_goal_reached_no_goal_and_all_on_pace_verdicts() -> None:
    done = pacing(report("2027-01-01,L1,10,1000,1000,2027-01-01,2027-01-10\n"), None)
    assert done["lines"][0]["status"] == "goal reached" and done["verdict"].startswith(
        "All 1 line(s)"
    )
    none = pacing(report("2027-01-01,L1,10,5\n", "Date,Line Item,Impressions,Spend"), None)
    assert none["lines"][0]["status"] == "no goal" and "pacing cannot be judged" in none["verdict"]
    plan = read_table(
        "Campaign,Impression Goal,Flight Start,Flight End\nL1,100,2027-01-01,2027-01-10\n", PLAN
    )
    with_plan = pacing(report("2027-01-01,L1,10,5\n", "Date,Line Item,Impressions,Spend"), plan)
    assert (
        with_plan["lines"][0]["paced_on"] == "impressions" and with_plan["lines"][0]["goal"] == 100
    )


def test_pacing_needs_dates(tool: Tool) -> None:
    with pytest.raises(ValueError, match="no row has a readable date"):
        pacing(report("soon,L1,10,5,100,2027-01-01,2027-01-10\n"), None)
    with pytest.raises(ValueError, match="as_of must be"):
        tool("dsp_pacing")("demo", as_of="next week")
    with pytest.raises(ValueError, match="no column for: date"):
        tool("dsp_pacing")("Line Item,Impressions\nL1,5\n")


def test_demo_trends_by_exchange_and_deal(tool: Tool) -> None:
    out = tool("dsp_trends")("demo")
    first = out["rows"][0]
    assert first["exchange"] == "ssp-two.example" and any(
        "win rate down" in f for f in first["flags"]
    )
    assert (
        out["window"] == {"start": "2026-11-30", "end": "2026-12-06"}
        and out["compared_with"]["end"] == "2026-11-29"
    )
    assert [r["flags"] for r in out["rows"][1:]] == [[], []]
    assert 0 < first["win_rate"] < 0.2 and first["change_vs_prior"]["cpm"] > 0.1
    deals = tool("dsp_trends")("demo", by="deal")
    assert any(
        r["deal"].startswith("Tailspin Travel") and r["flags"] == ["stopped: spend went to zero"]
        for r in deals["rows"]
    )


def test_trends_without_funnel_columns_and_bad_arguments() -> None:
    table = report(
        "2027-01-01,L1,ssp-one.example,1000,5\n2027-01-02,L1,ssp-one.example,1000,5\n",
        "Date,Line Item,Exchange,Impressions,Spend",
    )
    out = trends(table, days=1)
    assert out["rows"][0]["win_rate"] is None and "No exchange moved" in out["verdict"]
    assert any("No bids column" in n for n in out["notes"])
    short = trends(table, days=7)
    assert any("earlier window" in n for n in short["notes"])
    with pytest.raises(ValueError, match="exchange or deal"):
        trends(table, by="site")
    with pytest.raises(ValueError, match="no deal column"):
        trends(table, by="deal")
    with pytest.raises(ValueError, match="at least 1"):
        trends(table, days=0)


def test_demo_deal_check_places_each_deal_at_its_step(tool: Tool) -> None:
    out = tool("dsp_deal_check")("demo")
    stages = {d["deal"].split(" (")[0]: d["stage"] for d in out["deals"]}
    assert stages == {
        "Tailspin Travel – PMP": "no bid requests",
        "Fabrikam Blog – PMP": "no bid requests",
        "Northwind Sports – Video PG": "not bidding",
        "Contoso Streaming – CTV PMP": "bidding, not winning",
        "Acme News – Homepage PMP": "spending",
    }
    assert "Open Auction" not in " ".join(d["deal"] for d in out["deals"])
    tailspin = out["deals"][0]
    assert "something changed" in tailspin["likely_cause"] and any(
        "Deal ID typed exactly" in c for c in tailspin["check"]
    )
    assert out["verdict"].startswith("4 of 5 deal(s)")


def test_deal_check_other_steps() -> None:
    header = "Date,Inventory Source,Bid Requests,Bids,Impressions,Spend"
    rows = "".join(
        f"2027-01-0{d},Low Win,100000,5000,10,1\n2027-01-0{d},Fine,1000,500,400,4\n" for d in (1, 2)
    )
    rows += "2027-01-01,Dropping,1000,500,400,100\n2027-01-02,Dropping,1000,500,100,10\n"
    out = deal_check(report(rows, header), days=1)
    stages = {d["deal"]: d["stage"] for d in out["deals"]}
    assert stages == {"Low Win": "low win rate", "Dropping": "dropping", "Fine": "spending"}
    bare = deal_check(report("2027-01-01,Quiet,0,0\n", "Date,Deal,Impressions,Spend"), days=1)
    assert bare["deals"][0]["stage"] == "not spending" and any(
        "Without Bid requests" in n for n in bare["notes"]
    )
    fine = deal_check(report("2027-01-01,Good,5,1\n", "Date,Deal,Impressions,Spend"), days=1)
    assert fine["verdict"].startswith("All 1 deal(s) spent")
    only_open = deal_check(
        report("2027-01-01,Open Auction,Public,5,1\n", "Date,Deal,Deal Type,Impressions,Spend")
    )
    assert "No private deals" in only_open["verdict"]
    with pytest.raises(ValueError, match="no deal column"):
        deal_check(report("2027-01-01,L1,5,1\n", "Date,Line Item,Impressions,Spend"))
