"""Figures worked out by hand, and answers exactly at a limit, so a changed sum or limit fails a test.

Unless a test says otherwise the tag gets 80,000 requests a day, fills 40% of them and the report covers 7 days.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from openads_core.connectors.base import ConnectorError
from ss_world import SS
from test_cases import Shop


def stakes(s: Shop) -> dict[str, int]:
    return {c["cause"]: c["impressions_at_stake_per_day"] for c in s.doctor()["causes"]}


def goal(**kw: Any) -> Shop:
    """1,000,000 over 20 days, ten of them gone at 8,000 a day: 92,000 a day needed for the last ten."""
    return Shop(goal=1_000_000, start=-9, end=10, **kw).serve(fill=0.1)


@pytest.mark.parametrize(
    ("shop", "want"),
    [
        (Shop().serve(timeouts=0.2), {"timeouts": 6_400}),  # 80,000 x 20% x 40%
        (Shop().serve(timeouts=0.2, fill=0.1), {"timeouts": 4_800}),  # valued at 30% fill or more
        (Shop().serve(errors={303: 0.2}), {"vast_errors": 6_400}),
        (Shop().serve(errors={303: 0.2}, fill=0.1), {"vast_errors": 4_800}),
        # bids on 30% where its peers bid on 60%, and wins 10,5 / 30 of its bids
        (Shop().serve(bid=0.3, fill=0.1), {"low_bid_rate": 8_400}),
        # one request in five gets there: 8,000 impressions now, 40,000 if all did
        (Shop(tier=2, reach=20_000).serve(), {"waterfall_position": 32_000}),
        (Shop(tier=2, reach=2_000).serve(), {"waterfall_position": 15_200}),  # capped at 20 times
        (Shop(floor=13).serve(), {"rate_under_floor": 32_000}),  # all it wins now
        (goal(), {"narrow_supply": 42_000}),  # half the 84,000 a day it is short
        (goal(tier=2), {"waterfall_position": 84_000, "narrow_supply": 42_000}),
        (Shop().serve(timeouts=0.05), {"timeouts": 1_600}),
        (Shop().serve(timeouts=0.0499), {}),
        (Shop().serve(errors={303: 0.06}), {"vast_errors": 1_920}),
        (Shop().serve(errors={303: 0.0599}), {}),
        (Shop(tier=2, reach=50_000).serve(), {}),  # exactly half the requests
        (Shop(tier=2, reach=49_900).serve(), {"waterfall_position": 20_040}),
        (Shop().serve(0), {"no_requests": 0}),
    ],
)
def test_what_each_cause_costs(shop: Shop, want: dict[str, int]) -> None:
    assert stakes(shop) == want


def test_pace_figures() -> None:
    p = goal().doctor()["pacing"]
    assert (p["delivered_impressions"], p["share_of_goal_delivered"], p["share_of_flight_gone"]) == (80_000, 0.08, 0.5)  # fmt: skip
    assert (p["needed_daily_impressions"], p["projected_impressions"], p["pace"]) == (92_000, 160_000, 0.16)  # fmt: skip


def test_peers_that_time_out_as_much_are_no_cause() -> None:
    s = Shop().serve(timeouts=0.06)
    for p in s.peers:
        s.w.demand_facts = [
            f | {"timeouts": 3_200} if f["demand_tag_id"] == p else f for f in s.w.demand_facts
        ]
    assert stakes(s) == {}  # 6% is exactly 1.5 times the peers' 4%


def test_supply_side_figures() -> None:
    s = Shop().serve(timeouts=0.1, errors={303: 0.1})
    c = s.doctor(s.st)["causes"]
    assert [(x["cause"], x["requests_at_stake_per_day"]) for x in c] == [("slow_or_failing_demand", 16_000)]  # fmt: skip
    assert "10.0% time out and 10.0% error" in c[0]["finding"]

    quiet = Shop().serve(timeouts=0.025)  # 2,000 of 100,000 requests a day is exactly 2%
    assert quiet.doctor(quiet.st)["causes"] == []


def pod_shop(filled: int) -> tuple[SS, int]:
    w = SS()
    st = w.supply("Pod Tag", w.publisher("Contoso Streaming"), 8.0, pod={"id": 5})
    w.traffic(st, 100_000, pod_slot_requests=300_000, pod_slots_returned=150_000, pod_time_requested=9_000_000, pod_time_filled=filled)  # fmt: skip
    w.serve(w.demand("One", [(st, 1, 1)]), st, 80_000, fill=0.75)
    return w, st


def test_pod_figures() -> None:
    w, st = pod_shop(2_700_000)
    c = w.call("ss_delivery_doctor", tag=str(st))["causes"]
    # 300,000 slots less 60,000 filled; half of the 40,000 requests a day that go unfilled
    assert {x["cause"]: x["requests_at_stake_per_day"] for x in c} == {"low_pod_fill": 240_000, "thin_demand": 20_000}  # fmt: skip
    t = w.call("ss_pod_performance")["supply_tags"][0]
    assert (t["pod_time_fill_rate"], t["slot_fill_rate"], t["returned_rate"]) == (0.3, 0.2, 0.5)
    assert t["unrendered_share_of_returned"] == 0.6 and "few ads returned" in t["diagnosis"]
    at_limit = pod_shop(5_400_000)[0].call("ss_pod_performance")  # exactly 60% of the time filled
    assert "diagnosis" not in at_limit["supply_tags"][0]


def test_scorecard_figures() -> None:
    def card(s: Shop) -> dict[str, Any]:
        cards = s.w.call("ss_demand_scorecard", level="demand_tag")["scorecard"]
        return next(c for c in cards if c["demand_tag"] == "Adatum CTV")

    c = card(Shop().serve(timeouts=0.2))
    # 19 points over the median of 560,000 requests, at 12.00 a thousand
    assert c["estimated_revenue_at_risk"]["amount"] == 1276.8
    c = card(Shop().serve(errors={303: 0.2}))
    assert c["estimated_revenue_at_risk"]["amount"] == 1344.0
    worse = Shop().serve(span=(-30, -7)).serve(errors={303: 0.06}, fill=0.3, span=(-6, 0))
    assert card(worse)["flags"] == ["error rate up 6.0 pts vs previous period", "fill down -25.0% vs previous period"]  # fmt: skip
    same = Shop().serve(fill=0.4, span=(-30, -7)).serve(fill=0.33, span=(-6, 0))
    assert card(same)["flags"] == []
    idle = Shop()
    names = [c["demand_tag"] for c in idle.w.call("ss_demand_scorecard", level="demand_tag")["scorecard"]]  # fmt: skip
    assert "Adatum CTV" not in names


def test_floor_audit_limits() -> None:
    def issues(floor: float, fill: float = 0.1) -> list[str]:
        s = Shop(floor=floor).serve(fill=fill)
        for f in s.w.demand_facts:
            f.update(impressions=8_000, revenue=96.0)  # 12.00 a thousand, 24% of requests filled
        return [f["issue"] for f in s.w.call("ss_floor_audit")["findings"]]

    assert issues(10.8) == ["floor_above_clearing"] and issues(10.79) == []
    assert issues(4.81) == [] and issues(4.79) == ["floor_well_below_clearing"]


def test_changelog_ends_are_included() -> None:
    w = SS()
    st = w.supply("Tag", w.publisher("P"), 8.0)
    w.change("SupplyTag", st, "floor changed", n=0, hour=9)
    at = datetime.fromisoformat(w.log[0]["updated_at"])
    c, tick = w.connector(), timedelta(milliseconds=1)
    assert len(c.changes(at, at)) == 1
    assert c.changes(at + tick, at + 2 * tick) == [] and c.changes(at - 2 * tick, at - tick) == []


@pytest.mark.parametrize(("back", "window"), [(6, "last_7_days"), (7, "last_30_days"), (29, "last_30_days"), (30, "last_year")])  # fmt: skip
def test_changelog_window_covers_the_dates(back: int, window: str) -> None:
    w = SS()
    now = datetime.fromtimestamp(w.t, UTC)
    w.connector().changes(now - timedelta(days=back), now)
    assert next(b for _, _, p, b in w.requests if "changelogs" in p)["time"] == window


def test_an_old_report_is_kept_longer_than_todays() -> None:
    def asks(day: int, later: float) -> int:
        w = Shop().serve().w
        c = w.connector()
        for wait in (later, 0):
            c.native_report(w.day(day), w.day(day), ["demand_tag_id"], ["revenue"])
            w.t += wait
        return sum(p == "/api/v0/report" and "report_id" not in b for _, _, p, b in w.requests)

    assert (asks(1, 890), asks(1, 910)) == (1, 2)
    assert (asks(0, 21_590), asks(0, 21_610)) == (1, 2)


def test_login_and_retry() -> None:
    w = Shop().w
    c = w.connector()
    w.fail = [httpx.Response(200, json={"token": "tok-x"})]  # no expiry given: two hours
    w.tokens["tok-x"] = w.t + 99_999
    c._auth()
    logins = lambda: sum(p == "/api/v0/auth" for _, _, p, _ in w.requests)  # noqa: E731
    w.t += 6_000
    c._auth()
    assert logins() == 1
    w.t += 1_300
    c._auth()
    assert logins() == 2
    w.fail = [httpx.Response(429)] * 2
    with pytest.raises(ConnectorError, match="429"):
        c._get_all("/api/v0/supply_tags")


def test_domain_report_reaches_back_seven_days() -> None:
    w = Shop().serve().w
    c = w.connector()
    ask = (["app_bundle"], ["revenue"])
    assert c.native_report(w.today - timedelta(days=7), w.today, *ask)["rows"]
    with pytest.raises(ConnectorError, match="Last 7 Days"):
        c.native_report(w.today - timedelta(days=8), w.today, *ask)


def test_report_limit_is_honoured() -> None:
    w = Shop().serve().w
    kw = {"dimensions": ["demand_tag_id"], "metrics": ["revenue"], "interval": "cumulative"}
    assert len(w.call("ss_report", limit=0, **kw)["rows"]) == 1
    two = w.call("ss_report", limit=2, **kw)
    assert [r["revenue"] for r in two["rows"]] == [2688.0, 2016.0]
    assert any("top 2 of 3" in n for n in two["notes"])
    assert not any("showing top" in n for n in w.call("ss_report", limit=3, **kw)["notes"])
