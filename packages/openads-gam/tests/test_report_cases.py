"""Known answers for gam_campaign_report, on the fake Ad Manager.

Each case is an order of a few lines and some figures worked out by hand. Yesterday is 2026-11-18 (day 0). Every line
clicks at 0.2%, is measured at 90% and is 70% viewable unless it says otherwise. ``FIRST`` may be fixed against;
``HELD_BACK`` was written before the tool ran on it.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable
from typing import Any

import pytest
from gam_world import Net
from openads_core.connectors.base import ConnectorError

A, B = "Contoso – Spring – Display", "Contoso – Spring – Video"
CLICKS = {"own_goal": {"goalType": "LIFETIME", "unitType": "CLICKS", "units": "400"}}
VIEWS = {"own_goal": {"goalType": "LIFETIME", "unitType": "VIEWABLE_IMPRESSIONS", "units": "90000"}}
PER_DAY = {"own_goal": {"goalType": "DAILY", "unitType": "IMPRESSIONS", "units": "12000"}}


def order(*lines: tuple[Any, ...], name: str = "Contoso Spring", **args: Any) -> dict[str, Any]:
    """Lines are (name, per day or None, options); option keys: at (days served), goal, start, end, and any of Net's own."""
    n = Net()
    u = n.unit("contoso-news/home/top")
    o = n.order(name, "Contoso")
    other = n.order("Fabrikam Autumn", "Fabrikam")
    n.serve(n.line("Fabrikam – Autumn – Display", other, [u]), u, 77_777)
    for title, per_day, *rest in lines:
        opt = dict(rest[0]) if rest else {}
        served = {
            k: opt.pop(k)
            for k in ("viewable", "RENDERED_CREATIVE_SIZE", "clicks", "measurable")
            if k in opt
        }
        at, split = opt.pop("at", (-9, 0)), opt.pop("split", None)
        made = [n.creative(name=x) for x in split] if split else None
        own = opt.pop("own_goal", None)
        li = n.line(title, o, [u], **({"creatives": made} if made else {}), **opt)
        if own:
            n.raw(li)["goal"] = own
        for i, cr in enumerate(made or [""]):
            if per_day:
                n.serve(li, u, per_day * (i + 1) if made else per_day, at, creative=cr, **served)
    return n.call("gam_campaign_report", **{"order": name, **args})


def fails(run: Callable[[], Any]) -> str:
    with pytest.raises((ConnectorError, ValueError)) as e:
        run()
    return str(e.value)


def t(out: dict[str, Any], *keys: str) -> Any:
    got = [out["totals"][k] for k in keys]
    return got[0] if len(got) == 1 else got


def lines(out: dict[str, Any], key: str) -> list[Any]:
    return [x[key] for x in out["line_items"]]


def third(*rows: tuple[Any, ...], dates: bool = True) -> str:
    head = "Date,Line item,Impressions\n" if dates else "Line item,Impressions\n"
    return head + "".join(",".join(map(str, r)) + "\n" for r in rows)


def daily(name: str, n: int, days: range = range(9, 19)) -> list[tuple[Any, ...]]:
    return [(f"2026-11-{d:02d}", name, n) for d in days]


def read(out: dict[str, Any], section: str) -> list[dict[str, str]]:
    return [r for r in csv.DictReader(io.StringIO(out["csv"])) if r["section"] == section]


def text(out: dict[str, Any]) -> str:
    return re.sub(
        r"\s+", " ", re.sub(r"<(style|title)>.*?</\1>|<[^>]+>", " ", out["html"], flags=re.S)
    )


Case = tuple[Callable[[], Any], Any]

FIRST: dict[str, Case] = {
    "total": (lambda: t(order((A, 10_000)), "impressions"), 100_000),
    "booked": (lambda: t(order((A, 10_000)), "booked_impressions"), 200_000),
    "share_of_booking": (lambda: t(order((A, 10_000)), "delivered_pct_of_booked"), 0.5),
    "clicks": (lambda: t(order((A, 10_000)), "clicks"), 200),
    "ctr": (lambda: t(order((A, 10_000)), "ctr"), 0.002),
    "viewability": (lambda: t(order((A, 10_000)), "viewability"), 0.7),
    "two_lines_total": (lambda: t(order((A, 10_000), (B, 5_000)), "impressions", "booked_impressions"), [150_000, 400_000]),
    "two_lines_share": (lambda: t(order((A, 10_000), (B, 5_000)), "delivered_pct_of_booked"), 0.375),
    "two_lines_each": (lambda: lines(order((A, 10_000), (B, 5_000)), "delivered_pct_of_booked"), [0.5, 0.25]),
    "viewability_is_weighted": (lambda: t(order((A, 30_000, {"viewable": 0.8}), (B, 10_000, {"viewable": 0.4})), "viewability"), 0.7),
    "ctr_is_weighted": (lambda: t(order((A, 30_000), (B, 10_000, {"clicks": 100})), "ctr"), 0.004),
    "other_orders_left_out": (lambda: "Fabrikam" in str(order((A, 10_000))), False),
    "still_running": (lambda: order((A, 10_000))["final"], False),
    "ended": (lambda: order((A, 10_000, {"start": -20, "end": -3, "at": (-20, -3)}))["final"], True),
    "ended_yesterday": (lambda: order((A, 10_000, {"end": 0}))["final"], True),
    "period_runs_to_yesterday": (lambda: [order((A, 10_000))[k] for k in ("start_date", "end_date")], ["2026-11-09", "2026-11-18"]),
    "period_stops_at_the_end": (lambda: order((A, 10_000, {"start": -20, "end": -3, "at": (-20, -3)}))["end_date"], "2026-11-15"),
    "days_listed": (lambda: len(order((A, 10_000))["daily"]), 10),
    "days_added_up": (lambda: order((A, 10_000), (B, 5_000))["daily"][0]["impressions"], 15_000),
    "over_delivery": (lambda: t(order((A, 30_000)), "delivered_pct_of_booked"), 1.5),
    "nothing_served_yet": (lambda: t(order((A, None)), "impressions", "delivered_pct_of_booked", "ctr", "viewability"), [0, 0.0, None, None]),
    "draft_line_left_out": (lambda: lines(order((A, 10_000), (B, None, {"status": "DRAFT"})), "name"), [A]),
    "canceled_line_that_ran": (lambda: lines(order((A, 10_000), (B, 5_000, {"status": "CANCELED"})), "name"), [A, B]),
    "canceled_line_that_did_not": (lambda: lines(order((A, 10_000), (B, None, {"status": "CANCELED"})), "name"), [A]),
    "line_that_starts_later": (lambda: lines(order((A, 10_000), (B, None, {"start": 3, "end": 10})), "impressions"), [100_000, 0]),
    "clicks_goal": (lambda: [order((A, 10_000, CLICKS))["line_items"][0][k] for k in ("booked", "booked_unit", "delivered_pct_of_booked")], [400, "clicks", 0.5]),
    "sponsorship": (lambda: lines(order((A, 10_000, {"type": "SPONSORSHIP"})), "booked_unit"), ["100% share"]),
    "sponsorship_has_no_share": (lambda: t(order((A, 10_000, {"type": "SPONSORSHIP"})), "booked_impressions", "delivered_pct_of_booked"), [None, None]),
    "sponsorship_beside_a_goal": (lambda: t(order((A, 10_000), (B, 50_000, {"type": "SPONSORSHIP"})), "impressions", "delivered_pct_of_booked"), [600_000, 0.5]),
    "same_name_twice": (lambda: lines(order((A, 10_000), (A, 3_000)), "impressions"), [100_000, 30_000]),
    "same_name_twice_total": (lambda: t(order((A, 10_000), (A, 3_000)), "impressions"), 130_000),
    "creatives": (lambda: [(c["name"], c["impressions"]) for c in order((A, 1_000, {"split": ["One", "Two"]}))["creatives"]], [("Two 300x250", 20_000), ("One 300x250", 10_000)]),
    "creatives_add_up": (lambda: sum(c["impressions"] for c in order((A, 10_000), (B, 5_000))["creatives"]), 150_000),
    "sizes": (lambda: [(s["name"], s["impressions"]) for s in order((A, 10_000), (B, 5_000, {"RENDERED_CREATIVE_SIZE": "728 x 90"}))["sizes"]], [("300x250", 100_000), ("728x90", 50_000)]),
    "own_dates": (lambda: t(order((A, 10_000), start_date="2026-11-09", end_date="2026-11-12"), "impressions"), 40_000),
    "own_dates_keep_the_share": (lambda: t(order((A, 10_000), start_date="2026-11-09", end_date="2026-11-12"), "delivered_pct_of_booked"), 0.2),
    "late_start_has_no_share": (lambda: t(order((A, 10_000), start_date="2026-11-12"), "impressions", "booked_impressions", "delivered_pct_of_booked"), [70_000, None, None]),
    "late_start_is_explained": (lambda: "began before 2026-11-12" in " ".join(order((A, 10_000), start_date="2026-11-12")["notes"]), True),
    "own_end_is_not_final": (lambda: order((A, 10_000, {"start": -20, "end": -3, "at": (-20, -3)}), end_date="2026-11-10")["final"], False),
    "third_party_equal": (lambda: order((A, 10_000), third_party=third(*daily(A, 10_000)))["third_party"][0]["difference"], 0.0),
    "third_party_lower": (lambda: order((A, 10_000), third_party=third(*daily(A, 9_000)))["third_party"][0], {"name": A, "impressions": 100_000, "third_party_impressions": 90_000, "difference": -0.1}),
    "third_party_days_missing": (lambda: order((A, 10_000), third_party=third(*daily(A, 9_000, range(9, 15))))["third_party"][0]["difference"], None),
    "third_party_missing_days_said": (lambda: "4 delivery day(s)" in " ".join(order((A, 10_000), third_party=third(*daily(A, 9_000, range(9, 15))))["notes"]), True),
    "third_party_other_order": (lambda: order((A, 10_000), third_party=third(*daily("Fabrikam – Autumn – Display", 5)))["third_party"], []),
    "third_party_total_only": (lambda: order((A, 10_000), third_party=third((A, 95_000), dates=False))["third_party"][0]["difference"], -0.05),
    "no_third_party": (lambda: "Third-party" in text(order((A, 10_000))).replace("Third-party counts", ""), False),
    "order_by_part_of_name": (lambda: order((A, 10_000), order="spring")["campaign"], "Contoso Spring"),
    "order_not_found": (lambda: "no GAM order" in fails(lambda: order((A, 1), order="Winter")), True),
    "order_not_unique": (lambda: "matches 2 orders" in fails(lambda: order((A, 1), order="n")), True),
    "order_that_never_ran": (lambda: "has run" in fails(lambda: order((A, None, {"status": "DRAFT"}))), True),
    "order_without_lines": (lambda: "no line items" in fails(lambda: order()), True),
    "end_before_start": (lambda: "no complete day" in fails(lambda: order((A, 1), start_date="2026-11-15", end_date="2026-11-10")), True),
    "no_money_in_the_page": (lambda: bool(re.search(r"revenue|CPM|rate card|\$|priority", order((A, 10_000))["html"], re.I)), False),
    "no_ids_in_the_page": (lambda: bool(re.search(r"\b(li|ord|cr|au|or)-\d", order((A, 10_000))["html"] + order((A, 10_000))["csv"])), False),
    "page_shows_the_figures": (lambda: all(x in text(order((A, 10_000))) for x in ("100,000", "200,000", "50%", "0.20%", "70%", "Contoso Spring", "Campaign still running")), True),
    "names_are_escaped": (lambda: "<script>" in order(("<script>x</script> – A – B", 10_000))["html"], False),
    "csv_total": (lambda: [read(order((A, 10_000)), "total")[0][k] for k in ("booked", "impressions", "delivered_pct_of_booked")], ["200000", "100000", "0.5"]),
    "csv_days": (lambda: [r["name"] for r in read(order((A, 10_000)), "day")][:2], ["2026-11-09", "2026-11-10"]),
    "csv_formula": (lambda: read(order(("=1+1 – A – B", 10_000)), "line item")[0]["name"][:2], "'="),
    "verdict": (lambda: order((A, 10_000))["verdict"], "Contoso Spring: 100,000 impressions, 50% of the 200,000 booked; CTR 0.20%; 70% viewable. 2026-11-09 to 2026-11-18, still running."),
}  # fmt: skip


HELD_BACK: dict[str, Case] = {
    "three_lines": (lambda: t(order((A, 10_000), (B, 5_000), ("Contoso – Spring – Native", 1_000)), "impressions", "clicks"), [160_000, 320]),
    "different_goals": (lambda: t(order((A, 10_000, {"goal": 100_000}), (B, 5_000, {"goal": 500_000})), "booked_impressions", "delivered_pct_of_booked"), [600_000, 0.25]),
    "each_reached_its_goal": (lambda: lines(order((A, 10_000, {"goal": 100_000}), (B, 5_000, {"goal": 50_000})), "delivered_pct_of_booked"), [1.0, 1.0]),
    "one_day_of_delivery": (lambda: t(order((A, 7_000, {"at": (0, 0)})), "impressions"), 7_000),
    "one_day_has_no_chart": (lambda: "<svg" in order((A, 7_000, {"at": (0, 0)}))["html"], False),
    "ten_days_have_a_chart": (lambda: order((A, 7_000))["html"].count("<rect"), 10),
    "chart_names_the_top_day": (lambda: "Highest day: 7,000" in text(order((A, 7_000))), True),
    "gap_in_delivery": (lambda: len(order((A, 7_000, {"at": (-9, -5)}), (B, 1_000, {"at": (-2, 0)}))["daily"]), 8),
    "late_delivery_counts": (lambda: t(order((A, 10_000, {"end": -3, "at": (-9, -1)})), "impressions"), 90_000),
    "late_delivery_moves_the_end": (lambda: order((A, 10_000, {"end": -3, "at": (-9, -1)}))["end_date"], "2026-11-17"),
    "late_delivery_is_still_final": (lambda: order((A, 10_000, {"end": -3, "at": (-9, -1)}))["final"], True),
    "stopped_early": (lambda: order((A, 10_000, {"end": -3, "at": (-9, -6)}))["end_date"], "2026-11-15"),
    "one_line_ended_one_running": (lambda: order((A, 10_000, {"end": -3, "at": (-9, -3)}), (B, 5_000))["final"], False),
    "both_ended": (lambda: order((A, 10_000, {"end": -3, "at": (-9, -3)}), (B, 5_000, {"end": -1, "at": (-9, -1)}))["final"], True),
    "period_starts_with_the_first_line": (lambda: order((A, 10_000), (B, 5_000, {"start": -30, "at": (-30, 0)}))["start_date"], "2026-10-19"),
    "lines_in_flight_order": (lambda: lines(order((A, 10_000), (B, 5_000, {"start": -30, "at": (-30, 0)})), "name"), [B, A]),
    "long_flight": (lambda: t(order((A, 1_000, {"start": -60, "at": (-60, 0)})), "impressions"), 61_000),
    "paused_line_stays": (lambda: lines(order((A, 10_000), (B, None, {"status": "PAUSED"})), "impressions"), [100_000, 0]),
    "archived_line_that_ran": (lambda: t(order((A, 10_000), (B, 1_000, {"archived": True})), "impressions"), 110_000),
    "archived_line_that_did_not": (lambda: len(order((A, 10_000), (B, None, {"archived": True}))["line_items"]), 1),
    "completed_line": (lambda: t(order((A, 20_000, {"status": "COMPLETED", "end": 0})), "delivered_pct_of_booked"), 1.0),
    "waiting_for_approval": (lambda: len(order((A, 10_000), (B, None, {"status": "PENDING_APPROVAL"}))["line_items"]), 1),
    "viewable_goal": (lambda: [order((A, 10_000, VIEWS))["line_items"][0][k] for k in ("booked", "booked_unit", "delivered_pct_of_booked")], [90_000, "viewable impressions", 0.7]),
    "daily_goal": (lambda: [order((A, 10_000, PER_DAY))["line_items"][0][k] for k in ("booked", "booked_unit", "delivered_pct_of_booked")], [None, "12,000 a day", None]),
    "clicks_goal_not_in_impressions": (lambda: t(order((A, 10_000, CLICKS), (B, 5_000)), "booked_impressions", "delivered_pct_of_booked"), [200_000, 0.25]),
    "clicks_goal_in_the_page": (lambda: "400 clicks" in text(order((A, 10_000, CLICKS))), True),
    "house_line": (lambda: lines(order((A, 10_000), (B, 5_000, {"type": "HOUSE"})), "booked_unit"), ["impressions", "100% share"]),
    "no_goal": (lambda: lines(order((A, 10_000, {"goal": None, "type": "PRICE_PRIORITY"})), "booked_unit"), ["no goal"]),
    "no_goal_verdict": (lambda: "booked" in order((A, 10_000, {"goal": None, "type": "PRICE_PRIORITY"}))["verdict"], False),
    "never_measured": (lambda: t(order((A, 10_000, {"measurable": 0, "viewable": 0})), "viewability"), None),
    "never_measured_in_the_page": (lambda: "–" in text(order((A, 10_000, {"measurable": 0, "viewable": 0}))), True),
    "one_line_never_measured": (lambda: t(order((A, 10_000), (B, 10_000, {"measurable": 0, "viewable": 0})), "viewability"), 0.7),
    "no_clicks": (lambda: t(order((A, 10_000, {"clicks": 0})), "clicks", "ctr"), [0, 0.0]),
    "same_name_three_times": (lambda: sorted(lines(order((A, 1_000), (A, 2_000), (A, 3_000)), "impressions")), [10_000, 20_000, 30_000]),
    "same_name_share": (lambda: t(order((A, 10_000), (A, 10_000)), "delivered_pct_of_booked"), 0.5),
    "same_name_sizes": (lambda: order((A, 1_000), (A, 2_000))["sizes"][0]["impressions"], 30_000),
    "three_creatives": (lambda: [c["impressions"] for c in order((A, 1_000, {"split": ["One", "Two", "Three"]}))["creatives"]], [30_000, 20_000, 10_000]),
    "same_creative_name": (lambda: len(order((A, 1_000, {"split": ["One", "One"]}))["creatives"]), 2),
    "creative_ctr": (lambda: order((A, 1_000, {"split": ["One"]}))["creatives"][0]["ctr"], 0.002),
    "size_viewability": (lambda: order((A, 1_000, {"viewable": 0.55}))["sizes"][0]["viewability"], 0.55),
    "three_sizes_ranked": (lambda: [s["name"] for s in order((A, 1_000), (B, 3_000, {"RENDERED_CREATIVE_SIZE": "728 x 90"}), ("C – C – C", 2_000, {"RENDERED_CREATIVE_SIZE": "320 x 50"}))["sizes"]], ["728x90", "320x50", "300x250"]),
    "own_end_only": (lambda: t(order((A, 10_000), end_date="2026-11-10"), "impressions"), 20_000),
    "own_end_in_the_future": (lambda: order((A, 10_000), end_date="2026-12-31")["end_date"], "2026-11-18"),
    "own_dates_one_day": (lambda: t(order((A, 10_000), start_date="2026-11-12", end_date="2026-11-12"), "impressions"), 10_000),
    "own_start_before_the_flight": (lambda: t(order((A, 10_000), start_date="2026-11-01"), "delivered_pct_of_booked"), 0.5),
    "own_start_splits_the_lines": (lambda: lines(order((A, 10_000), (B, 5_000, {"start": -2, "at": (-2, 0)}), start_date="2026-11-12"), "delivered_pct_of_booked"), [None, 0.075]),
    "third_party_higher": (lambda: order((A, 10_000), third_party=third(*daily(A, 10_500)))["third_party"][0]["difference"], 0.05),
    "third_party_two_lines": (lambda: [r["difference"] for r in order((A, 10_000), (B, 5_000), third_party=third(*daily(A, 9_000), *daily(B, 5_000)))["third_party"]], [-0.1, 0.0]),
    "third_party_one_line_of_two": (lambda: [r["name"] for r in order((A, 10_000), (B, 5_000), third_party=third(*daily(B, 5_000)))["third_party"]], [B]),
    "third_party_unknown_item_said": (lambda: "1 item(s)" in " ".join(order((A, 10_000), third_party=third(*daily(A, 9_000), *daily("Zebra", 5)))["notes"]), True),
    "third_party_in_the_page": (lambda: "-10.0%" in text(order((A, 10_000), third_party=third(*daily(A, 9_000)))), True),
    "third_party_in_the_csv": (lambda: read(order((A, 10_000), third_party=third(*daily(A, 9_000))), "third party")[0]["third_party_impressions"], "90000"),
    "third_party_extra_days_ignored": (lambda: order((A, 10_000), end_date="2026-11-12", third_party=third(*daily(A, 10_000)))["third_party"][0], {"name": A, "impressions": 40_000, "third_party_impressions": 40_000, "difference": 0.0}),
    "order_by_id": (lambda: order((A, 10_000), order="2000")["campaign"], "Contoso Spring"),
    "order_by_name_in_other_case": (lambda: order((A, 10_000), order="CONTOSO SPRING")["campaign"], "Contoso Spring"),
    "exact_name_beats_part_of_one": (lambda: order((A, 10_000), name="Fabrikam")["campaign"], "Fabrikam"),
    "empty_order_name": (lambda: "no GAM order" in fails(lambda: order((A, 1), order=" ")), True),
    "bad_date": (lambda: bool(fails(lambda: order((A, 1), start_date="last week"))), True),
    "ended_page_says_final": (lambda: "Final report" in text(order((A, 10_000, {"end": -3, "at": (-9, -3)}))), True),
    "advertiser_shown": (lambda: order((A, 10_000))["advertiser"], "Contoso"),
    "ampersand_in_a_name": (lambda: "Bed &amp; Bath" in order(("Bed & Bath – A – B", 10_000))["html"], True),
    "csv_lines": (lambda: [r["impressions"] for r in read(order((A, 10_000), (B, 5_000)), "line item")], ["100000", "50000"]),
    "csv_creatives_and_sizes": (lambda: [len(read(order((A, 1_000, {"split": ["One", "Two"]})), s)) for s in ("creative", "size")], [2, 1]),
    "csv_minus_name": (lambda: read(order(("-2+3 – A – B", 10_000)), "line item")[0]["name"][:2], "'-"),
}  # fmt: skip


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str) -> None:
    run, want = FIRST[name]
    assert run() == want


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str) -> None:
    run, want = HELD_BACK[name]
    assert run() == want
