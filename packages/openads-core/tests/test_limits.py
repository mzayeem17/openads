"""Figures worked out by hand, and answers exactly at a limit, so a changed sum or limit fails a test."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

import pytest
from test_reports import END, Fake

from openads_core.analysis import floors as F
from openads_core.analysis.baseline import weekday_baseline
from openads_core.analysis.bridge import Side, revenue_bridge
from openads_core.analysis.drill import drill_down
from openads_core.model import Dimension, EntityType
from openads_core.reconcile import causes as C
from openads_core.reconcile.billing import billing
from openads_core.reconcile.compare import Cell, Key, flagged, status
from openads_core.reconcile.importer import parse_date
from openads_core.reconcile.match import Matcher, Target
from openads_core.reports import alerts as A
from openads_core.reports import refresh as R
from openads_core.reports.review import publisher_scorecard
from openads_core.reports.summary import platform_summary

D = date(2026, 11, 1)
Rows = list[tuple[dict[str, str], dict[str, float]]]


def near(x: float, tol: float = 1e-6) -> Any:
    return pytest.approx(x, abs=tol)


# ----------------------------------------------------------------------------- revenue bridge


def test_bridge_figures() -> None:
    twice = revenue_bridge(Side(1000, 500, 5), Side(2000, 1000, 10))
    assert (twice.requests_effect, twice.fill_effect, twice.ecpm_effect) == (
        near(5),
        near(0),
        near(0),
    )
    # twice the requests at half the fill: the same revenue, moved by 5 x ln 2 each way
    swap = revenue_bridge(Side(1000, 500, 5), Side(2000, 500, 5))
    assert (swap.requests_effect, swap.fill_effect) == (near(3.4657359), near(-3.4657359))
    # with a zero in it, one step after the other: 5 -> 10 -> 5 -> 0
    zero = revenue_bridge(Side(1000, 500, 5), Side(2000, 500, 0))
    assert (zero.requests_effect, zero.fill_effect, zero.ecpm_effect) == (
        near(5),
        near(-5),
        near(-5),
    )
    assert zero.method == "sequential"


# ----------------------------------------------------------------------------- weekday baseline


def test_spread_uses_exactly_four_weeks() -> None:
    series: dict[date, float | None] = {END - timedelta(days=i): 100.0 for i in range(29)}
    series[END - timedelta(days=28)] = 130.0
    series[END - timedelta(days=29)] = 9999.0
    b = weekday_baseline(series, END)
    # day 28 is 30% over its peers, its three peers are 100 / 110 - 1 under theirs, 24 days are level
    assert (b.expected, b.spread, b.history_days) == (107.5, near(0.0652, 1e-4), 4)


# ----------------------------------------------------------------------------- drill-down


@pytest.mark.parametrize("way", [-1, 1])
def test_drill_down_figures(way: int) -> None:
    moves = {"a": 8, "b": 1, "c": 2, "d": 3, "e": 0}

    def rows(d: date, dims: list[str]) -> Rows:
        now = {k: 10.0 + (way * v if d == END else 0) for k, v in moves.items()}
        if not dims:
            return [({}, {"revenue": sum(now.values())})]
        return [({"site": k}, {"revenue": v}) for k, v in now.items()]

    root, steps = drill_down(Fake(rows), END, (Dimension.SITE,))  # type: ignore[arg-type]
    assert root.gap == way * 14 and len(steps) == 1
    s = steps[0].as_dict()
    assert (s["value"], s["actual_revenue"], s["expected_revenue"], s["gap"]) == (
        "a",
        10 + way * 8,
        10,
        way * 8,
    )
    assert (s["change"], s["share_of_parent_gap"], s["share_of_parent_expected_revenue"]) == (
        way * 0.8,
        0.571,
        0.2,
    )
    assert steps[0].alternatives == [("d", way * 3), ("c", way * 2), ("b", way * 1)]


# ----------------------------------------------------------------------------- floors


def test_raising_a_floor_figures() -> None:
    bands = [F.Band(1, 2, 1000, 1.5), F.Band(2, 4, 1000, 3.0), F.Band(4, 6, 1000, 5.0)]
    s = F.simulate(
        bands,
        current_floor=0,
        new_floor=3,
        requests=10_000,
        rebid_share=0.5,
        fallback_fill=0.4,
        fallback_ecpm=1.0,
    )
    # lost: all 1,000 at 1.50 and the cheaper half of the next band at 2.50; half come back at 3.00, 40% of the rest at 1.00
    assert (s.lost_impressions, s.lost_revenue, s.rebid_impressions, s.fallback_impressions) == (
        1500,
        near(2.75),
        750,
        300,
    )
    assert (s.new_impressions, s.new_revenue, s.notes) == (2550, near(9.3), [])
    assert (s.fill, s.new_fill, s.new_ecpm) == (0.3, 0.255, near(9.3 / 2550 * 1000))
    assert s.break_even_fill == near(9.5 / 10_000 * 1000 / (9.3 / 2.550))


def test_how_far_buyers_follow_a_floor() -> None:
    assert [F.rebid_reach(1, x) for x in (2, 3, 4, 5)] == [1, 0.5, 0, 0] and F.rebid_reach(
        0, 1
    ) == 0
    far = F.simulate(
        [F.Band(0.5, 1.5, 1000, 1.0), F.Band(2, 2.5, 1000, 2.2)],
        current_floor=0,
        new_floor=3,
        requests=5000,
    )
    assert far.rebid_impressions == 750 and far.notes[0].startswith("25% of the impressions")


def test_lowering_a_floor_figures() -> None:
    held = [F.Band(2, 3, below=1000), F.Band(4, 5, 2000, 8.0)]
    s = F.simulate(held, current_floor=4, new_floor=2, requests=5000, rebid_share=0.5)
    # 500 of the 1,000 held at 4.00 drop to 2.50; as many as did not adapt come back at 2.50
    assert (s.repriced_impressions, s.gained_impressions) == (500, 1000)
    assert (s.new_impressions, s.new_revenue) == (3000, near(8 - 0.75 + 2.5))
    bids = [F.Band(2, 3, bids=1000), F.Band(4, 5, 2000, 8.0)]
    s = F.simulate(bids, current_floor=4, new_floor=2, requests=5000)
    assert (s.gained_impressions, s.new_revenue) == (
        600,
        near(8 + 1.5),
    )  # 60% of requests are unfilled


def test_price_curve_has_the_right_average() -> None:
    assert math.exp(F._fit_mu(5, 0, 0.45) + 0.45**2 / 2) == near(5)
    mu, step = F._fit_mu(5, 4, 0.45), 0.001
    total = 0.0  # added up slice by slice, apart from the formula the code uses
    for i in range(1, 60_000):
        p = i * step
        total += (
            max(p, 4)
            * math.exp(-((math.log(p) - mu) ** 2) / (2 * 0.45**2))
            / (p * 0.45 * math.sqrt(2 * math.pi))
            * step
        )
    assert total == near(5, 1e-3)
    bands = F.estimate_bands([F.Source("a", 100_000, 500.0)], current_floor=4.0)
    under = 100_000 * 0.5 * (1 + math.erf((math.log(4) - mu) / 0.45 / math.sqrt(2)))
    assert sum(b.below for b in bands) == near(under, 1) and len(bands) == 400
    assert F.estimate_bands([F.Source("no revenue", 10, 0)]) == []


def test_floor_test_takes_out_what_the_market_did() -> None:
    w = F.Window
    t = F.TestResult(
        w(100_000, 50_000, 100, 10),
        w(100_000, 40_000, 132, 10),
        w(1000, 1, 1, 10),
        w(1000, 1, 1.1, 10),
    )
    assert (t.rpm_change, t.control_rpm_change, t.effect) == (near(0.32), near(0.1), near(0.2))
    assert t.revenue_per_day_effect == near(2.2)  # (1.32 - 1.10) x 100 thousand requests / 10 days
    assert t.break_even_fill == near(0.5 * 2 / 3.3)
    gone = F.TestResult(t.before, t.after, w(1000, 1, 1, 10), w(1000, 0, 0, 10))
    assert gone.effect is None


# ----------------------------------------------------------------------------- reconciler


def ledger(rows: list[tuple[float, float]], **key: Any) -> dict[Key, Cell]:
    return {
        Key("x", D + timedelta(days=i), key.get("device"), None): Cell(ours=o, theirs=t)
        for i, (o, t) in enumerate(rows)
    }


def summed(cells: dict[Key, Cell]) -> Cell:
    t = Cell()
    for c in cells.values():
        t.add(c)
    return t


@pytest.mark.parametrize("hours", [-9, -3, 3, 5, 11])
def test_time_zone_shift_is_measured(hours: int) -> None:
    ours = [1000.0, 1900, 700, 1500, 2300, 900, 1700, 1200, 2100, 800, 1600, 1000]
    part, step = abs(hours) / 24, -1 if hours > 0 else 1
    shifted = [(1 - part) * ours[i] + part * ours[i + step] for i in range(1, 11)]
    cells = ledger(list(zip(ours[1:11], shifted, strict=True)))
    edges = {D - timedelta(days=1): ours[0], D + timedelta(days=10): ours[11]}
    h = C.time_zone(cells, summed(cells), 0.10, edges)
    assert h is not None and h.details == {"offset_hours": hours} and h.confidence == "high"
    assert "explains 100% of the daily" in h.evidence


def test_steady_device_gap_needs_five_days() -> None:
    def hint(days: int, wobble: float = 0.0) -> Any:
        ctv = ledger(
            [(1000, 800 + (wobble if i % 2 else -wobble)) for i in range(days)], device="ctv"
        )
        return C.device_counting(
            {**ctv, **ledger([(1000, 1000)] * days, device="mobile")}, 0.10, 1000
        )

    assert [hint(n).confidence for n in (4, 5)] == ["medium", "high"]
    assert hint(6, 49).details == {"device": "ctv", "gap": 0.2, "steady": True}
    assert hint(6, 51).details["steady"] is False


def test_sudden_change_limits() -> None:
    assert C.sudden_change(ledger([(100, 100)] * 3 + [(100, 80)] * 2), 0.10, []) is None
    log = [{"at": f"{D + timedelta(days=i)}T09:00:00", "action": f"edit{i}"} for i in range(-1, 5)]
    h = C.sudden_change(ledger([(100, 100)] * 3 + [(100, 80)] * 3), 0.10, log)
    assert h is not None and h.details["onset"] == str(D + timedelta(days=3))
    assert (h.details["gap_before"], h.details["gap_after"]) == (0, 0.2)
    assert [c["action"] for c in h.details["changes"]] == [
        "edit0",
        "edit1",
        "edit2",
    ]  # three days back
    assert (
        C.sudden_change(ledger([(100, 100)] * 3 + [(100, 90)] * 3), 0.10, []) is None
    )  # exactly 10%


def test_countries_must_disagree_both_ways_and_be_big_enough() -> None:
    def hint(us: float, gb: float, volume: float = 1000) -> Any:
        cells = {
            Key("x", None, None, "US"): Cell(1000, us),
            Key("x", None, None, "GB"): Cell(1000, gb),
        }
        return C.geo(cells, summed(cells), 0.25, volume)

    assert hint(700, 1300) is not None and hint(700, 1250) is None and hint(750, 1300) is None
    assert hint(700, 1300, 1000.5) is None


def test_gap_and_volume_limits() -> None:
    assert status(Cell(1000, 900), 0.10, 1000) == "within threshold"
    assert status(Cell(1000, 899), 0.10, 1000) == "partner lower"
    assert status(Cell(999, 100), 0.10, 1000) == "low volume"
    cells = {Key("at"): Cell(1000, 900), Key("over"): Cell(1000, 899), Key("small"): Cell(999, 1)}
    assert [k.entity for k, _ in flagged(cells, 0.10, 1000)] == ["over"]


def test_billing_figures() -> None:
    def line(theirs: float, **kw: Any) -> dict[str, Any]:
        cells = {Key("a", D): Cell(ours=1000, theirs=theirs, ours_revenue=20.0)}
        return billing(cells, {"a": "Bluefin"}, **kw)[0].as_dict("EUR")

    at, over = line(900), line(899)
    assert (at["billed_on"], at["payable"]["amount"]) == ("ad server (gap within 10%)", 20.0)
    assert (over["billed_on"], over["payable"]) == (
        "partner (gap over 10%)",
        {"amount": 17.98, "currency": "EUR"},
    )
    assert (over["partner_revenue"]["amount"], over["clawback_risk"]["amount"], over["gap"]) == (
        17.98,
        2.02,
        0.101,
    )
    assert line(1100, terms="lower")["billed_on"] == "ad server"


def test_ids_inside_text_need_four_characters() -> None:
    m = Matcher(
        [
            Target("1234", EntityType.LINE_ITEM, "Alpine"),
            Target("567", EntityType.LINE_ITEM, "Osprey"),
        ]
    )
    hit = m.match(None, "Winter push (1234) video")
    assert hit is not None and (hit.target.id, hit.method, hit.confidence) == (
        "1234",
        "id_in_text",
        0.95,
    )
    assert m.match(None, "Winter push (567) video") is None


def test_two_digit_years() -> None:
    assert parse_date("11/2/26") == date(2026, 11, 2) and parse_date("11/2/99") == date(2099, 11, 2)
    assert parse_date("11/2/2000") == date(2000, 11, 2)


# ----------------------------------------------------------------------------- reports


def one(revenue: Any, **extra: Any) -> Fake:
    """One total row a day; ``revenue`` is worked out from the number of days before the last."""

    def rows(d: date, dims: list[str]) -> Rows:
        r = revenue((END - d).days)
        base = {"requests": 1e4, "impressions": 8e3, "revenue": r, **extra}
        return [] if r is None else [(dict.fromkeys(dims, "Only"), base)]

    return Fake(rows)


def fires(rule: A.Rule, account: Fake) -> list[str]:
    return [a.severity for a in A.evaluate([account], END, [rule])[0]]  # type: ignore[list-item]


def test_alert_limits() -> None:
    week = A.Rule("w", "revenue", "change", 0.25)
    assert fires(week, one(lambda n: 75.0 if n == 0 else 100.0)) == ["high"]
    assert fires(week, one(lambda n: 75.1 if n == 0 else 100.0)) == []
    usual = A.Rule("u", "revenue")
    assert (
        fires(usual, one(lambda n: 1.0 if n == 0 else 100.0 if n < 8 else None)) == []
    )  # one week seen
    assert fires(usual, one(lambda n: 1.0 if n == 0 else 100.0 if n < 15 else None)) == ["high"]
    line = A.Rule("l", "timeout_rate", "above", 0.5)
    assert [fires(line, one(lambda n: 9.0, timeouts=t)) for t in (5000, 7400, 7500)] == [
        [],
        ["medium"],
        ["high"],
    ]
    assert fires(A.Rule("z", "timeout_rate", "above", 0.0), one(lambda n: 9.0, timeouts=10)) == [
        "medium"
    ]


def test_a_rule_for_another_platform_does_not_stop_the_rest() -> None:
    account = one(lambda n: 1.0 if n == 0 else 100.0)
    rules = [A.Rule("other", "revenue", platform="springserve"), A.Rule("mine", "revenue")]
    alerts, checked = A.evaluate([account], END, rules)  # type: ignore[list-item]
    assert ([a.rule for a in alerts], checked) == (["mine"], 1)


def test_summary_figures() -> None:
    def rows(d: date, dims: list[str]) -> Rows:
        now = (
            {"A": 90.0, "B": 10.0, "Idle": 0.0} if d == END else {"A": 60.0, "B": 40.0, "Idle": 0.0}
        )
        if dims:
            return [
                ({dims[0]: k}, {"requests": 1e4, "impressions": 8e3, "revenue": v})
                for k, v in now.items()
            ]
        return [({}, {"requests": 3e4, "impressions": 2.4e4, "revenue": 100.0})]

    account = Fake(rows)
    out = platform_summary(account, END)  # type: ignore[arg-type]
    assert {q.start_date for q in account.seen} == {END - timedelta(days=28)}
    mix = {
        m["partner"]: (m["share"], m["share_last_week"], m["shift_pts"]) for m in out["partner_mix"]
    }
    assert mix == {"A": (0.9, 0.6, 0.3), "B": (0.1, 0.4, -0.3)}
    z = {a["scope"]: a["z"] for a in out["anomalies"]}
    assert z["demand_partner=A"] == 16.7 and z["demand_partner=B"] == -25.0  # over a spread of 3%


def test_scorecard_figures() -> None:
    def card(share: float) -> dict[str, Any]:
        def rows(d: date, dims: list[str]) -> Rows:
            base = {"requests": 1e4, "impressions": 8e3}
            if dims == ["site"]:
                return [({"site": "s"}, {**base, "revenue": 10.0})]
            return [
                ({"site": "s", "demand_partner": p}, {**base, "revenue": r})
                for p, r in (("A", 10 * share), ("B", 10 - 10 * share))
            ]

        out: dict[str, Any] = publisher_scorecard(Fake(rows), date(2026, 11, 1))["sites"][0]  # type: ignore[arg-type]
        return out

    even = card(0.6)
    assert (even["score"], even["revenue_per_day_mom"], even["revenue"]["amount"]) == (
        100,
        0,
        300,
    )  # 30 days against 31
    assert (
        card(0.61)["score"] == 90
        and "A earns 61% of revenue" in card(0.61)["what_moved_the_grade"][0]
    )


def test_refresh_limits() -> None:
    def verdict(impressions: int, revenue: float) -> dict[str, Any]:
        text = f"group,page views,impressions,revenue\ncontrol,1000,1000,10\ntest,1000,{impressions},{revenue}\n"
        out: dict[str, Any] = R.analyse(R.read_test(text))["comparisons"][0]
        return out

    assert verdict(1200, 10.2)["verdict"] == "mixed" and verdict(1200, 10.2)["ecpm_change"] == -0.15
    assert (
        verdict(1198, 10.2)["verdict"] == "helps"
        and verdict(1000, 10.19)["verdict"] == "no clear effect"
    )
    levels = R.analyse(
        R.read_test("refresh_count,impressions,revenue\n0,1000,3\n1,1000,1.2\n2,1000,1\n")
    )["by_refresh"]
    assert [r["ecpm_vs_first"] for r in levels["levels"]] == [1, 0.4, 0.333] and levels[
        "suggested_cap"
    ] == "1"
    assert levels["beyond_cap"] == {"share_of_impressions": 0.3333, "share_of_revenue": 0.1923}
