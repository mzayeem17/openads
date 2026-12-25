"""Answers worked out by hand exactly at a limit, so moving the limit by one step fails a test."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from gam_world import END, Net, day
from openads_core.connectors.base import ConnectorError
from openads_core.model import Entity, EntityType, MetricRow, Platform, Report

from openads_gam import forecast as fc
from openads_gam import refresh, writes
from openads_gam.pacing import Pacing


def line(lid: str = "li-1", **a: Any) -> Entity:
    a = {"goal_impressions": 1000, "rate": {"amount": 10.0, "currency": "USD"}, **a}
    return Entity(platform=Platform.GAM, type=EntityType.LINE_ITEM, id=lid, name=lid, attributes=a)


def pace(delivered: float, recent: float = 100, elapsed: int = 5, days: int = 10) -> Pacing:
    """A 1,000-impression goal over ``days`` days, ``elapsed`` of them gone."""
    start = END - timedelta(days=elapsed - 1)
    return Pacing(line(), END, start, start + timedelta(days=days - 1), 1000, delivered, recent)


@pytest.mark.parametrize(
    ("p", "status"),
    [
        (pace(450), "on pace"),  # 450 of the 500 expected is exactly 0.9
        (pace(449), "under-pacing"),
        (pace(625, recent=1), "over-pacing"),  # exactly 1.25
        (pace(624, recent=1), "on pace"),
        (pace(500, recent=250), "over-pacing"),  # done in 2 days, 3 before the end
        (pace(500, recent=249), "on pace"),  # done in 3 days, 2 before the end
        (pace(500, elapsed=7), "at risk"),  # 3 days left
        (pace(500, elapsed=6), "under-pacing"),  # 4 days left
        (pace(0), "not delivering"),
        (pace(0.5), "under-pacing"),
    ],
)
def test_pacing_limits(p: Pacing, status: str) -> None:
    assert p.status == status


def test_goal_date_on_the_last_day_counts() -> None:
    assert pace(500, recent=100).goal_reached_on == END + timedelta(days=5) == pace(500).end
    assert pace(500, recent=99).goal_reached_on is None
    assert pace(500, recent=0).goal_reached_on is None
    assert pace(1000, recent=0).goal_reached_on == END


def test_pacing_without_a_rate_and_rounding() -> None:
    p = pace(333.3)
    assert p.to_dict()["delivered_pct_of_goal"] == 0.333
    p.line.attributes["rate"] = None
    assert p.cpm == 0.0


class History:
    """10,000 requests a day on one unit, and the line items given."""

    timezone = "UTC"

    def __init__(self, *lines: Entity) -> None:
        self.lines = lines

    def report(self, q: Any) -> Report:
        total = 10_000 * fc.HISTORY_DAYS
        row = MetricRow(dimensions={"ad_unit": "U"}, requests=total)
        return Report(rows=[row], query=q, platform=Platform.GAM, account_id="1")

    def entities(self, *_: Any) -> list[Entity]:
        return list(self.lines)


UNIT = Entity(platform=Platform.GAM, type=EntityType.AD_UNIT, id="au-1", name="U")


def contend(req: tuple[int, int] = (1, 10), **a: Any) -> dict[str, Any]:
    other = line(
        **{
            "line_item_type": "STANDARD",
            "targeted_units": ["au-1"],
            "start": day(1).isoformat(),
            "end": day(10).isoformat(),
            **a,
        }
    )
    kind = a.pop("asked", "STANDARD")
    ask = fc.ForecastRequest([UNIT], day(req[0]), day(req[1]), 1, line_item_type=kind)
    return fc.estimate(History(other), ask, END)  # type: ignore[arg-type]


def test_forecast_reserves_the_share_of_the_days_that_overlap() -> None:
    assert contend()["matched_impressions"] == 100_000  # ten days, both ends included
    assert contend()["reserved_by_others"] == 1000
    assert contend(req=(1, 5))["reserved_by_others"] == 500
    assert contend(req=(10, 12))["reserved_by_others"] == 100  # one shared day
    assert contend(req=(11, 12))["reserved_by_others"] == 0
    assert contend(delivered_impressions=400)["reserved_by_others"] == 600
    assert contend(delivered_impressions=5000)["reserved_by_others"] == 0
    # Running since last week: what is left falls on the ten days still to come.
    assert contend(req=(1, 5), start=day(-7).isoformat())["reserved_by_others"] == 500
    assert contend(targeted_units=["au-1", "au-2"])["reserved_by_others"] == 500


def test_only_a_sponsorship_cannot_be_displaced() -> None:
    assert contend()["possible_impressions"] == 100_000
    assert contend(line_item_type="SPONSORSHIP")["possible_impressions"] == 99_000


def test_forecast_skips_lines_it_cannot_weigh_and_goes_on() -> None:
    ended = line("li-2", line_item_type="STANDARD", targeted_units=["au-1"],
                 start=day(-9).isoformat(), end=day(0).isoformat())  # fmt: skip
    live = line("li-3", line_item_type="STANDARD", targeted_units=["au-1"],
                start=day(1).isoformat(), end=day(10).isoformat())  # fmt: skip
    ask = fc.ForecastRequest([UNIT], day(1), day(10), 1)
    out = fc.estimate(History(ended, live), ask, END)  # type: ignore[arg-type]
    assert [x["id"] for x in out["contending_line_items"]] == ["li-3"]


def test_order_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    w = Net()
    unit = w.unit("Contoso/Home")
    order = w.order("Adatum Spring", "Adatum")
    w.line("Adatum Spring – A", order, [unit])
    new = [{"name": "Adatum Spring – B", "start_date": day(2).isoformat(), "end_date": day(9).isoformat(),
            "cpm": 5, "goal_impressions": 1000, "ad_units": [unit], "sizes": ["300x250"]}]  # fmt: skip
    monkeypatch.setattr(writes, "MAX_LINES_PER_ORDER", 2)
    assert w.call("gam_create_line_items", order=order, line_items=new)["diff"]
    monkeypatch.setattr(writes, "MAX_LINES_PER_ORDER", 1)
    with pytest.raises(ConnectorError, match="would have 2 line items; GAM allows 1"):
        w.call("gam_create_line_items", order=order, line_items=new)


def test_bulk_update_accepts_the_edge_values() -> None:
    w = Net()
    lid = w.line("A", w.order("O", "Adatum"), [w.unit("Contoso/Home")], start=3, end=10)
    for change in ({"end_date": day(3).isoformat()}, {"cpm": 0.0}, {"goal_impressions": 1}):
        assert w.call("gam_bulk_update_line_items", line_items=[lid], **change)["diff"]["changes"]


def test_refresh_names_what_it_found() -> None:
    with pytest.raises(ValueError, match=r"found \['\(empty\)', 'true'\]"):
        refresh.breakdown([{"value": "true", "IMPRESSIONS": 5}, {"value": "", "IMPRESSIONS": 5}])


def test_days_in_a_request() -> None:
    assert fc.ForecastRequest([], date(2026, 11, 1), date(2026, 11, 30)).days == 30


@pytest.mark.parametrize(
    "tool", ["publisher_scorecard", "gam_unfilled_analysis", "diagnose_revenue_drop"]
)
def test_tools_only_ask_gam_for_reports_it_accepts(tool: str) -> None:
    """These three got HTTP 400 on a live network; ``gam_contract.refused`` now knows why."""
    w = Net()
    unit = w.unit("Contoso/Home")
    lid = w.line("A", w.order("O", "Adatum"), [unit], start=-60, end=30)
    w.traffic(unit, 10_000, days=(-60, 0))
    w.serve(lid, unit, 8_000, days=(-60, -1))
    w.serve(lid, unit, 800, days=(0, 0))
    steady = w.unit("Fabrikam/Home")
    w.traffic(steady, 10_000, days=(-60, 0))
    w.serve(
        w.line("B", w.order("P", "Fabrikam"), [steady], start=-60, end=30),
        steady,
        8_000,
        days=(-60, 0),
    )
    out = w.call(tool)
    if tool == "gam_unfilled_analysis":
        assert out["breakdowns"]["ad_size"] == []
        assert "GAM does not split ad requests by ad size." in out["notes"]
    if tool == "diagnose_revenue_drop":
        assert "The drop is in Contoso" in out["verdict"]
        hours = w.call("run_report", dimensions=["hour"], start_date="yesterday")["rows"]
        assert [(h["hour"], h["revenue"]["amount"]) for h in hours] == [("12", 88.0)]
