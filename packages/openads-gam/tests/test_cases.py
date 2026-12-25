"""Known answers for the GAM tools, on a fake Ad Manager that speaks Google's own API.

Each case plants a situation in ``gam_world.Net`` and returns ``(what the tool said, the right answer)``. ``FIRST`` was
written before the code was changed; ``HELD_BACK`` was written afterwards and is the fresh check.
"""

from __future__ import annotations

import inspect
import json
import re
from collections.abc import Callable
from typing import Any

import pytest
from gam_world import Net, day
from openads_core.connectors.base import ConnectorError
from openads_core.tools import all_tools

from openads_gam.product import PRODUCT
from openads_gam.writes import price_buckets

Pair = tuple[Any, Any]
FIRST: dict[str, Callable[[], Pair]] = {}
HELD_BACK: dict[str, Callable[[], Pair]] = {}


def first(fn: Callable[[], Pair]) -> Callable[[], Pair]:
    FIRST[fn.__name__] = fn
    return fn


def held(fn: Callable[[], Pair]) -> Callable[[], Pair]:
    HELD_BACK[fn.__name__] = fn
    return fn


def near(x: float, tol: float = 0.011) -> Any:
    return pytest.approx(x, abs=tol)


NAME = "Contoso – Spring – Display"


def one(
    per_day: float = 10_000, traffic: float = 100_000, net: Net | None = None, **line: Any
) -> tuple[Net, str, str]:
    """A network with one unit and one line: 20-day flight, 200,000 goal, ten days in, on pace by default."""
    n = net or Net()
    u = n.unit("contoso-news/home/top")
    n.traffic(u, traffic)
    lid = n.line(line.pop("name", NAME), n.order("Contoso Spring", "Contoso"), [u], **line)
    if per_day:
        n.serve(lid, u, per_day, (line.get("start", -9), 0))
    return n, lid, u


# =============================================================================== pacing


def pacing(n: Net, **kw: Any) -> dict[str, dict[str, Any]]:
    return {x["line_item_id"]: x for x in n.call("gam_pacing_report", **kw)["line_items"]}


@first
def pacing_on_pace() -> Pair:
    n, li, _ = one()
    x = pacing(n)[li]
    return (x["status"], x["pace"], x["expected_to_date"], x["flight"]["days_left"]), (
        "on pace",
        1.0,
        100_000,
        10,
    )


@first
def pacing_under() -> Pair:
    n, li, _ = one(6_000)
    x = pacing(n)[li]
    return (x["status"], x["required_daily"], x["shortfall_impressions"], x["revenue_at_risk"]["amount"]), (
        "under-pacing", 14_000, 80_000, 800.0)  # fmt: skip


@first
def pacing_over() -> Pair:
    n, li, _ = one(15_000)
    x = pacing(n)[li]
    return (x["status"], x["goal_reached_on"]), ("over-pacing", day(4).isoformat())


@first
def pacing_not_delivering() -> Pair:
    n, li, _ = one(0)
    return pacing(n, status="problems")[li]["status"], "not delivering"


@first
def pacing_at_risk() -> Pair:
    n, li, _ = one(5_000, start=-17, end=2)
    return pacing(n)[li]["status"], "at risk"


@first
def pacing_not_started() -> Pair:
    n, li, _ = one(0, start=3, end=22)
    x = pacing(n)[li]
    return (x["status"], x["flight"]["start"], "revenue_at_risk" in x), (
        "not started",
        day(3).isoformat(),
        False,
    )


@first
def pacing_flight_end_in_los_angeles() -> Pair:
    n, li, _ = one(net=Net("America/Los_Angeles"))
    f = pacing(n)[li]["flight"]
    return (f["start"], f["end"]), (day(-9).isoformat(), day(10).isoformat())


@first
def pacing_flight_start_in_india() -> Pair:
    n, li, _ = one(net=Net("Asia/Kolkata"))
    f = pacing(n)[li]["flight"]
    return (f["start"], f["end"]), (day(-9).isoformat(), day(10).isoformat())


@first
def pacing_two_lines_with_one_name() -> Pair:
    n, a, u = one(10_000)
    b = n.line(NAME, n.order("Contoso Autumn", "Contoso"), [u])
    n.serve(b, u, 4_000)
    x = pacing(n)
    return (x[a]["delivered_impressions"], x[b]["delivered_impressions"]), (100_000, 40_000)


@first
def pacing_in_euros() -> Pair:
    n, _li, _ = one(6_000, net=Net("Europe/Berlin", "EUR"))
    out = n.call("gam_pacing_report")
    return (out["line_items"][0]["revenue_at_risk"], "800 EUR" in out["verdict"]), (
        {"amount": 800.0, "currency": "EUR"},
        True,
    )


@first
def pacing_leaves_out_lines_without_an_impression_goal() -> Pair:
    n, li, u = one()
    o = n.order("Remnant", "Kestrel Exchange")
    n.line("Kestrel – Backfill – Display", o, [u], type="PRICE_PRIORITY", goal=None)
    n.line("Kestrel – Takeover – Display", o, [u], type="SPONSORSHIP")
    return set(pacing(n)), {li}


@first
def pacing_extension_days_are_not_the_flight() -> Pair:
    n, li, _ = one(
        net=(net := Net()), end=0, endTime=net.utc(day(5), 23, 59), status="DELIVERY_EXTENDED"
    )
    return pacing(n)[li]["flight"]["end"], day(0).isoformat()


@first
def pacing_canceled_line_is_not_a_problem() -> Pair:
    n, _li, _ = one(0, status="CANCELED")
    return set(pacing(n, status="problems")), set()


# =============================================================================== delivery doctor


def causes(n: Net, li: str) -> list[str]:
    return [c["cause"] for c in n.call("gam_delivery_doctor", line_item=li)["causes"]]


@first
def doctor_no_creatives() -> Pair:
    n, li, _ = one(0, creatives=[])
    return causes(n, li), ["no_creatives"]


@first
def doctor_wrong_size() -> Pair:
    n = Net()
    n, li, _ = one(0, net=n, creatives=[n.creative("728x90")])
    return causes(n, li), ["creative_size_mismatch"]


@first
def doctor_paused() -> Pair:
    n, li, _ = one(5_000, status="PAUSED")
    return causes(n, li), ["not_active"]


@first
def doctor_inactive_without_creatives() -> Pair:
    n, li, _ = one(0, status="INACTIVE", creatives=[])
    return set(causes(n, li)), {"not_active", "no_creatives"}


@first
def doctor_sponsorship_takes_the_inventory() -> Pair:
    n, li, u = one(5_000)
    s = n.line(
        "Trey Research – Takeover – Display",
        n.order("Trey", "Trey Research"),
        [u],
        type="SPONSORSHIP",
    )
    n.serve(s, u, 60_000)
    return causes(n, li)[0], "higher_priority_competition"


@first
def doctor_same_priority_is_not_competition() -> Pair:
    n, li, u = one(5_000)
    s = n.line("Trey Research – Autumn – Display", n.order("Trey", "Trey Research"), [u])
    n.serve(s, u, 60_000)
    return causes(n, li), []


@first
def doctor_too_little_inventory() -> Pair:
    n, li, _ = one(5_000, traffic=16_000)
    return causes(n, li), ["not_enough_inventory"]


@first
def doctor_too_little_inventory_under_a_parent_unit() -> Pair:
    n = Net()
    top = n.unit("contoso-news")
    leaf = n.unit("contoso-news/home/side", parent=top)
    n.traffic(leaf, 16_000)
    li = n.line(NAME, n.order("Contoso Spring", "Contoso"), [top])
    n.serve(li, leaf, 5_000)
    return causes(n, li), ["not_enough_inventory"]


@first
def doctor_too_little_traffic_in_the_country() -> Pair:
    n = Net()
    u = n.unit("contoso-news/home/top")
    n.traffic(u, 200_000, country="GB")
    n.traffic(u, 16_000, country="US")
    li = n.line(NAME, n.order("Contoso Spring", "Contoso"), [u], countries=("US",))
    n.serve(li, u, 5_000)
    return causes(n, li), ["not_enough_inventory", "single_country"]


@first
def doctor_too_little_traffic_on_the_device() -> Pair:
    n = Net()
    u = n.unit("contoso-news/home/top")
    n.traffic(u, 200_000)
    n.traffic(u, 16_000, device="Smartphone")
    li = n.line(NAME, n.order("Contoso Spring", "Contoso"), [u], devices=("Smartphone",))
    n.serve(li, u, 5_000, device="Smartphone")
    return causes(n, li), ["not_enough_inventory"]


@first
def doctor_tight_cap() -> Pair:
    n, li, _ = one(5_000, cap=(1, 1, "DAY"))
    return causes(n, li), ["tight_frequency_cap"]


@first
def doctor_as_fast_as_possible() -> Pair:
    n, li, _ = one(16_000, rate_type="AS_FAST_AS_POSSIBLE")
    return causes(n, li), ["delivery_rate_type"]


@first
def doctor_nothing_wrong() -> Pair:
    n, li, _ = one()
    out = n.call("gam_delivery_doctor", line_item=li)
    return (out["status"], out["causes"]), ("on pace", [])


@first
def doctor_one_size_without_a_creative() -> Pair:
    n = Net()
    n, li, _ = one(5_000, net=n, sizes=("300x250", "728x90"), creatives=[n.creative("300x250")])
    return causes(n, li), ["missing_creative_sizes"]


@first
def doctor_lists_a_creative_change() -> Pair:
    n = Net()
    cr = n.creative()
    n, li, _ = one(5_000, net=n, creatives=[cr])
    n.changed(cr, -3)
    n.changed(li, -30)
    return [
        c["entity_id"] for c in n.call("gam_delivery_doctor", line_item=li)["recent_changes"]
    ], [cr]


# =============================================================================== trafficking checks


def checks(n: Net, **kw: Any) -> dict[str, list[str]]:
    out = n.call("gam_qa_line_items", **kw)["line_items"]
    return {x["line_item_id"]: [i["check"] for i in x["issues"]] for x in out}


def with_creative(**cr: Any) -> tuple[Net, str]:
    n = Net()
    n, li, _ = one(net=n, creatives=[n.creative(**cr)])
    return n, li


@first
def check_clean_line() -> Pair:
    n, li, _ = one()
    return checks(n), {li: []}


@first
def check_clean_sponsorship() -> Pair:
    n, li, _ = one(type="SPONSORSHIP", name="Contoso – Takeover – Display")
    return checks(n), {li: []}


@first
def check_clean_house_line() -> Pair:
    n, li, _ = one(type="HOUSE", cpm=0, name="House promo")
    return checks(n), {li: []}


@first
def check_clean_video_line() -> Pair:
    n = Net()
    cr = n.creative("640x480", kind="videoCreative")
    n, li, _ = one(net=n, sizes=("640x480v",), creatives=[cr])
    return checks(n), {li: []}


@first
def check_click_url_not_https() -> Pair:
    n, li = with_creative(url="http://contoso.example/spring")
    return checks(n), {li: ["click_url"]}


@first
def check_click_url_missing() -> Pair:
    n, li = with_creative(url=None)
    return checks(n), {li: ["click_url"]}


@first
def check_third_party_tag_has_no_url_field() -> Pair:
    n, li = with_creative(kind="thirdPartyCreative")
    return checks(n), {li: []}


@first
def check_html5_has_no_url_field() -> Pair:
    n, li = with_creative(kind="html5Creative", url=None)
    return checks(n), {li: []}


@first
def check_tracker_without_cache_buster() -> Pair:
    n, li = with_creative(trackers=("https://count.example/i?ord=123",))
    return checks(n), {li: ["tracker"]}


@first
def check_tracker_is_fine() -> Pair:
    n, li = with_creative(trackers=("https://count.example/i?ord=%%CACHEBUSTER%%",))
    return checks(n), {li: []}


@first
def check_zero_rate() -> Pair:
    n, li, _ = one(cpm=0)
    return checks(n), {li: ["rate"]}


@first
def check_priority() -> Pair:
    n, li, _ = one(priority=12)
    return checks(n), {li: ["priority"]}


@first
def check_name() -> Pair:
    n, li, _ = one(name="contoso display FINAL v2")
    return checks(n), {li: ["naming"]}


@first
def check_no_goal() -> Pair:
    n, li, _ = one(goal=None)
    return checks(n), {li: ["goal"]}


@first
def check_click_goal_is_a_goal() -> Pair:
    n, li, _ = one()
    n.raw(li).update(
        goal={"goalType": "LIFETIME", "unitType": "CLICKS", "units": "500"}, costType="CPC"
    )
    return checks(n), {li: []}


@first
def check_started_but_not_serving() -> Pair:
    n, li, _ = one(0)
    return checks(n), {li: ["not_delivering"]}


@first
def check_line_that_ended_the_day_before() -> Pair:
    n, _li, _ = one(end=-1)
    return checks(n), {}


@first
def check_canceled_line_is_left_out() -> Pair:
    n, _li, _ = one(0, status="CANCELED", creatives=[])
    return checks(n), {}


@first
def check_archived_line_is_left_out() -> Pair:
    n, _li, _ = one(0, archived=True, creatives=[])
    return checks(n), {}


# =============================================================================== insertion orders

IO = {"Line name": NAME, "Start date": day(-9).isoformat(), "End date": day(10).isoformat(), "Impressions": "200000",
      "CPM": "10.00", "Line type": "Standard", "Geo": "US", "Devices": "Desktop", "Sizes": "300x250",
      "Frequency cap": "3 per day", "Click URL": "https://contoso.example/spring", "Time zone": "America/New_York"}  # fmt: skip


def booked(**line: Any) -> tuple[Net, str]:
    n, li, _ = one(**{"countries": ("US",), "devices": ("Desktop",), "cap": (3, 1, "DAY"), **line})
    return n, li


def io(*rows: dict[str, str], mark: str = ",", before: str = "") -> str:
    full = [{**IO, **r} for r in rows or ({},)]
    lines = [mark.join(IO)] + [
        mark.join(f'"{v}"' if mark in v else v for v in r.values()) for r in full
    ]
    return before + "\n".join(lines) + "\n"


def diffs(n: Net, text: str) -> set[tuple[str, str]]:
    return {
        (m["line_item_id"] or m["io_line"], m["field"])
        for m in n.call("gam_qa_against_io", io=text)["mismatches"]
    }


@first
def io_matches() -> Pair:
    n, _ = booked()
    return diffs(n, io()), set()


@first
def io_matches_in_los_angeles() -> Pair:
    n, _ = booked(net=Net("America/Los_Angeles"))
    return diffs(n, io({"Time zone": "America/Los_Angeles"})), set()


@first
def io_with_us_dates() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Start date": "11/09/2026", "End date": "11/28/2026"})), set()


@first
def io_with_written_dates() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Start date": "9-Nov-2026", "End date": "28 November 2026"})), set()


@first
def io_end_date_one_day_out() -> Pair:
    n, li = booked()
    return diffs(n, io({"End date": day(9).isoformat()})), {(li, "end_date")}


@first
def io_goal_and_rate_differ() -> Pair:
    n, li = booked()
    return diffs(n, io({"Impressions": "250,000", "CPM": "$12.50"})), {
        (li, "goal_impressions"),
        (li, "cpm"),
    }


@first
def io_goal_and_rate_written_differently() -> Pair:
    n, _ = booked(cpm=12.5)
    return diffs(n, io({"Impressions": "200,000", "CPM": "$12.50 CPM"})), set()


@first
def io_country_by_name() -> Pair:
    n, _ = booked(countries=("GB", "DE"))
    return diffs(n, io({"Geo": "United Kingdom; Germany"})), set()


@first
def io_country_missing_on_the_line() -> Pair:
    n, li = booked()
    return diffs(n, io({"Geo": "US; CA"})), {(li, "geo")}


@first
def io_line_open_to_every_country() -> Pair:
    n, li = booked(countries=())
    return diffs(n, io()), {(li, "geo")}


@first
def io_devices_by_other_names() -> Pair:
    n, _ = booked(devices=("Smartphone", "Connected TV"))
    return diffs(n, io({"Devices": "Mobile / CTV"})), set()


@first
def io_line_open_to_every_device() -> Pair:
    n, li = booked(devices=())
    return diffs(n, io({"Devices": "Mobile"})), {(li, "devices")}


@first
def io_frequency_cap_differs() -> Pair:
    n, li = booked(cap=(5, 1, "DAY"))
    return diffs(n, io()), {(li, "frequency_cap")}


@first
def io_frequency_cap_written_differently() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Frequency cap": "3/day"})), set()


@first
def io_click_url_differs() -> Pair:
    n, li = booked()
    return diffs(n, io({"Click URL": "https://contoso.example/summer"})), {(li, "click_url")}


@first
def io_tag_whose_click_url_gam_does_not_know() -> Pair:
    net = Net()
    n, _ = booked(net=net, creatives=[net.creative(kind="thirdPartyCreative")])
    return diffs(n, io()), set()


@first
def io_line_type_differs() -> Pair:
    n, li = booked()
    return diffs(n, io({"Line type": "Sponsorship"})), {(li, "priority")}


@first
def io_line_not_trafficked() -> Pair:
    n, _ = booked()
    return diffs(n, io({}, {"Line name": "Contoso – Spring – Video"})), {
        ("Contoso – Spring – Video", "line_item")
    }


@first
def io_flight_three_is_not_flight_one() -> Pair:
    n, _li = booked(name="Contoso – Spring – Display Flight 1")
    want = "Contoso – Spring – Display Flight 3"
    out = diffs(n, io({"Line name": "Contoso – Spring – Display Flight 1"}, {"Line name": want}))
    return out, {(want, "line_item")}


@first
def io_line_that_is_not_on_the_io() -> Pair:
    n, li, u = one(countries=("US",), devices=("Desktop",), cap=(3, 1, "DAY"))
    extra = n.line("Contoso – Spring – Bonus", f"ord-{n.raw(li)['order'].rsplit('/', 1)[-1]}", [u])
    return diffs(n, io()), {(extra, "line_item")}


@first
def io_with_a_total_row() -> Pair:
    n, _ = booked()
    return diffs(n, io() + "Total,,,200000,,,,,,,,\n"), set()


@first
def io_with_semicolons_and_a_title() -> Pair:
    n, _ = booked()
    return diffs(n, io(mark=";", before="Insertion order 4711;;;\n;;;\n")), set()


@first
def io_sizes_with_spaces() -> Pair:
    n, _ = booked(sizes=("300x250", "728x90"))
    return diffs(n, io({"Sizes": "300 x 250; 728 X 90"})), set()


# =============================================================================== yield


def exchange(n: Net, u: str, name: str, per_day: float, cpm: float, days: tuple[int, int] = (-13, 0),
             channel: str = "Ad Exchange", **kw: Any) -> str:  # fmt: skip
    li = n.line(
        f"{name} backfill",
        n.order(f"{name} order", name),
        [u],
        type="AD_EXCHANGE",
        goal=None,
        start=-60,
        end=60,
    )
    n.serve(li, u, per_day, days, cpm=cpm, channel=channel, buyer=name, **kw)
    return li


@first
def yield_channels() -> Pair:
    n, _, u = one(10_000, start=-19, end=20, goal=400_000)
    exchange(n, u, "Kestrel", 30_000, 2.0, (-13, -7))
    exchange(n, u, "Kestrel", 45_000, 2.0, (-6, 0))
    x = {c["demand_channel"]: c for c in n.call("gam_demand_channels")["channels"]}
    return (x["Ad server"]["revenue"]["amount"], x["Ad Exchange"]["revenue_change"], x["Ad server"]["revenue_share"]), (
        700.0, 0.5, near(100 / 190, 1e-4))  # fmt: skip


@first
def yield_channel_that_went_dark() -> Pair:
    n, _, u = one(10_000, start=-19, end=20, goal=400_000)
    exchange(n, u, "Kestrel", 30_000, 2.0, (-13, -7), channel="Open Bidding")
    out = n.call("gam_demand_channels")
    return "Open Bidding fell most (-100%" in out["verdict"], True


@first
def yield_leaderboard() -> Pair:
    n = Net()
    u = n.unit("contoso-news/home/top")
    exchange(n, u, "Kestrel", 30_000, 2.0, callouts=90_000, bids=60_000)
    exchange(n, u, "Osprey", 20_000, 4.0, callouts=90_000, bids=45_000)
    out = n.call("gam_partner_leaderboard")["partners"]
    return [(p["demand_partner"], p["revenue"]["amount"], p["bid_rate"]) for p in out], [
        ("Osprey", 560.0, 0.5), ("Kestrel", 420.0, near(2 / 3, 1e-3))]  # fmt: skip


@first
def yield_leaderboard_names_a_partner_that_stopped() -> Pair:
    n = Net()
    u = n.unit("contoso-news/home/top")
    exchange(n, u, "Kestrel", 30_000, 2.0, callouts=90_000, bids=60_000)
    exchange(n, u, "Osprey", 20_000, 4.0, (-13, -7), callouts=90_000, bids=45_000)
    return "Osprey" in n.call("gam_partner_leaderboard")["verdict"], True


@first
def yield_worst_unfilled_unit() -> Pair:
    n = Net()
    a, b = n.unit("contoso-news/home/top"), n.unit("contoso-news/home/end")
    n.traffic(a, 100_000)
    n.traffic(b, 100_000)
    exchange(n, a, "Kestrel", 90_000, 2.0)
    exchange(n, b, "Osprey", 40_000, 2.0)
    x = n.call("gam_unfilled_analysis", by="ad_unit")
    top = x["breakdowns"]["ad_unit"][0]
    return (x["network_fill_rate"], top["ad_unit"], top["excess_unfilled"]), (
        0.65,
        "contoso-news/home/end",
        175_000,
    )


@first
def yield_low_viewability() -> Pair:
    n = Net()
    a, b = n.unit("contoso-news/home/top"), n.unit("contoso-news/home/end")
    exchange(n, a, "Kestrel", 90_000, 2.0, viewable=0.7)
    exchange(n, b, "Osprey", 40_000, 2.0, viewable=0.35)
    x = n.call("gam_viewability")
    return {u["ad_unit"]: (u["viewability_rate"], u["below_threshold"]) for u in x["ad_units"]}, {
        "contoso-news/home/top": (0.7, False), "contoso-news/home/end": (0.35, True)}  # fmt: skip


def priced(
    floor: float | None, fill: float, cpm: float = 2.0, net: Net | None = None
) -> tuple[Net, str, str]:
    """A rule on one unit; a second unit fills 80% without it."""
    n = net or Net()
    a, b = n.unit("contoso-news/home/top"), n.unit("contoso-news/home/end")
    n.traffic(a, 100_000)
    n.traffic(b, 100_000)
    exchange(n, a, "Kestrel", 100_000 * fill, cpm)
    exchange(n, b, "Osprey", 80_000, 2.0)
    return n, n.rule("Top slot floor", floor, [a]), a


def issues(n: Net) -> set[tuple[str, str]]:
    out = n.call("gam_pricing_rules_review")["findings"]
    return {(f.get("pricing_rule_id") or f["ad_unit"], f["issue"]) for f in out}


@first
def yield_floor_too_high() -> Pair:
    n, r, _ = priced(2.1, 0.4)
    return issues(n), {(r, "floor_above_clearing")}


@first
def yield_floor_too_low() -> Pair:
    n, r, _ = priced(0.5, 0.8)
    return issues(n), {(r, "floor_well_below_clearing")}


@first
def yield_floor_in_line() -> Pair:
    n, _r, _ = priced(1.4, 0.78)
    return issues(n), set()


@first
def yield_floor_on_a_parent_unit() -> Pair:
    n = Net()
    top = n.unit("contoso-news")
    a, b = n.unit("contoso-news/home/top", parent=top), n.unit("wingtip-recipes/home/top")
    n.traffic(a, 100_000)
    n.traffic(b, 100_000)
    exchange(n, a, "Kestrel", 40_000, 2.0)
    exchange(n, b, "Osprey", 80_000, 2.0)
    r = n.rule("News floor", 2.1, [top])
    return issues(n), {(r, "floor_above_clearing")}


@first
def yield_two_rules_on_one_unit() -> Pair:
    n, _, a = priced(1.4, 0.78)
    n.rule("Old floor", 1.2, [a])
    return issues(n), {(a, "overlapping_rules")}


@first
def yield_optimized_rule_is_not_judged() -> Pair:
    n, _r, _ = priced(None, 0.4)
    out = n.call("gam_pricing_rules_review")
    return (out["findings"], "not_compared" in out["pricing_rules"][0]), ([], True)


# =============================================================================== reports and forecasts


@first
def report_by_line_item_id() -> Pair:
    n, li, u = one()
    exchange(n, u, "Kestrel", 30_000, 2.0)
    out = n.call("gam_report", dimensions="DATE", metrics="IMPRESSIONS,REVENUE", filters={"LINE_ITEM_ID": [li.split("-")[1]]},
                 start_date="last_3_days")  # fmt: skip
    return sorted((r["DATE"], r["IMPRESSIONS"], r["REVENUE"]) for r in out["rows"]), [
        (day(i).isoformat(), 10_000, 100.0) for i in (-2, -1, 0)]  # fmt: skip


@first
def report_by_advertiser() -> Pair:
    n, _, u = one()
    exchange(n, u, "Kestrel", 30_000, 2.0)
    out = n.call("run_report", dimensions=["advertiser"], start_date="yesterday")["rows"]
    return {r["advertiser"]: r["revenue"]["amount"] for r in out}, {
        "Contoso": 100.0,
        "Kestrel": 60.0,
    }


def ask(goal: int) -> str:
    n = Net()
    u = n.unit("contoso-news/home/top")
    n.soap = {"availableUnits": 400_000, "matchedUnits": 900_000, "possibleUnits": 650_000, "reservedUnits": 500_000}  # fmt: skip
    out = n.call("gam_forecast", ad_units=u, start_date=day(5).isoformat(), end_date=day(20).isoformat(),
                 goal_impressions=goal, countries="US")  # fmt: skip
    return str(out["verdict"]).split(" ")[0]


@first
def forecast_verdicts() -> Pair:
    return [ask(400_000), ask(400_001), ask(650_001)], ["Yes", "Only", "No"]


# =============================================================================== changes to line items


@first
def write_extends_the_flight_by_local_days() -> Pair:
    n, li, _ = one(net=Net("America/Los_Angeles"))
    out = n.call("gam_bulk_update_line_items", line_items=[li], extend_days=5)
    return str(out["diff"]["changes"][0]["after"])[:16], f"{day(15)}T23:59"


@first
def write_line_items_from_an_io_with_us_dates() -> Pair:
    n, _li, u = one()
    text = io(
        {
            "Line name": "Contoso – Autumn – Display",
            "Start date": "12/01/2026",
            "End date": "12/20/2026",
        }
    )
    out = n.call("gam_create_line_items", order="Contoso Spring", io=text, ad_units=[u])
    after = out["diff"]["changes"][0]["after"]
    return (after["start"][:10], after["end"][:10], after["goal_impressions"]), (
        "2026-12-01",
        "2026-12-20",
        200_000,
    )


@first
def write_prebid_buckets_like_prebid() -> Pair:
    """Prebid rounds down inside each range and sends the top of the last range for every higher bid."""
    return price_buckets("custom", [{"increment": 0.3, "max": 1}, {"increment": 1, "max": 3.5}]), [
        "0.00", "0.30", "0.60", "0.90", "1.00", "2.00", "3.00", "3.50"]  # fmt: skip


@first
def write_prebid_keys_are_cut_like_prebid() -> Pair:
    n, _, u = one()
    out = n.call(
        "gam_create_prebid_line_items",
        ad_units=[u],
        sizes=["300x250"],
        bidder="indexExchange",
        granularity="low",
    )
    snippet = next(c["after"]["snippet"] for c in out["diff"]["changes"] if "snippet" in c["after"])
    return (
        "hb_adid_indexexchang%%" in snippet.lower()
        and "hb_adid_indexexchange" not in snippet.lower(),
        True,
    )


@first
def write_refused_when_writes_are_off() -> Pair:
    n, li, _ = one()
    out = n.call("gam_bulk_update_line_items", line_items=[li], cpm=12)
    token = out.get("confirm_token")
    try:
        n.call(
            "gam_bulk_update_line_items",
            line_items=[li],
            cpm=12,
            dry_run=False,
            confirm_token=token,
        )
        refused = False
    except (ConnectorError, PermissionError, ValueError, RuntimeError):
        refused = True
    return (refused or not n.sent, n.sent), (True, [])


# =============================================================================== held back: pacing


def refused(fn: Callable[[], Any], *words: str) -> bool:
    try:
        fn()
    except ConnectorError as exc:
        return all(w in str(exc) for w in words)
    return False


@held
def h_pacing_just_under_the_line() -> Pair:
    n, a, u = one(8_900)
    b = n.line("Contoso – Spring – Banner", n.order("Second", "Contoso"), [u])
    n.serve(b, u, 9_100)
    x = pacing(n)
    return (x[a]["status"], x[b]["status"]), ("under-pacing", "on pace")


@held
def h_pacing_goal_already_met() -> Pair:
    n, li, _ = one(20_000)
    x = pacing(n)[li]
    return (x["status"], x["projected_pct_of_goal"], x["required_daily"]), ("over-pacing", 1.0, 0)


@held
def h_pacing_recovering_line() -> Pair:
    """Slow start, then 14,000 a day: 7 x 5,000 + 3 x 14,000 = 77,000 of the 100,000 expected."""
    n, li, u = one(0)
    n.serve(li, u, 5_000, (-9, -3))
    n.serve(li, u, 14_000, (-2, 0))
    x = pacing(n)[li]
    return (x["delivered_impressions"], x["pace"], x["recent_daily"] >= 14_000 - 1), (
        77_000,
        0.77,
        x["recent_daily"] == 14_000,
    )


@held
def h_pacing_in_tokyo() -> Pair:
    n, li, _ = one(net=Net("Asia/Tokyo", "JPY"))
    x = pacing(n)[li]
    return (x["flight"]["start"], x["flight"]["days_left"], x["pace"]), (
        day(-9).isoformat(),
        10,
        1.0,
    )


@held
def h_pacing_unlimited_line_is_left_out() -> Pair:
    n, li, _ = one()
    n.raw(li)["endTimeUnlimited"] = True
    return set(pacing(n)), set()


@held
def h_pacing_search_by_name() -> Pair:
    n, _li, u = one()
    other = n.line("Fabrikam – Launch – Video", n.order("Fabrikam", "Fabrikam"), [u])
    n.serve(other, u, 10_000)
    return set(pacing(n, search="fabrikam")), {other}


@held
def h_pacing_last_day_of_the_flight() -> Pair:
    n, li, _ = one(10_000, end=0, goal=100_000)
    x = pacing(n)[li]
    return (x["flight"]["days_left"], x["pace"], "revenue_at_risk" in x), (0, 1.0, False)


@held
def h_pacing_old_line_is_left_out() -> Pair:
    n, _li, _ = one(10_000, start=-40, end=-20)
    return set(pacing(n)), set()


# =============================================================================== held back: doctor


@held
def h_doctor_by_exact_name() -> Pair:
    n, a, u = one()
    b = n.line(NAME + " Two", n.order("Second", "Contoso"), [u])
    n.serve(b, u, 5_000)
    return n.call("gam_delivery_doctor", line_item=NAME)["pacing"]["line_item_id"], a


@held
def h_doctor_asks_when_a_name_fits_two_lines() -> Pair:
    n, a, u = one()
    b = n.line(NAME + " Two", n.order("Second", "Contoso"), [u])
    return refused(lambda: n.call("gam_delivery_doctor", line_item="Contoso"), a, b), True


@held
def h_doctor_paused_line_behind() -> Pair:
    n, li, _ = one(2_000, status="PAUSED")
    return causes(n, li), ["not_active"]


@held
def h_doctor_competition_only_in_another_country() -> Pair:
    n, li, u = one(5_000, countries=("US",))
    s = n.line(
        "Trey Research – Takeover – Display",
        n.order("Trey", "Trey Research"),
        [u],
        type="SPONSORSHIP",
    )
    n.serve(s, u, 60_000, country="GB")
    return causes(n, li), ["single_country"]


@held
def h_doctor_competition_only_on_another_device() -> Pair:
    n, li, u = one(0, devices=("Desktop",))
    n.serve(li, u, 5_000)
    s = n.line(
        "Trey Research – Takeover – Display",
        n.order("Trey", "Trey Research"),
        [u],
        type="SPONSORSHIP",
    )
    n.serve(s, u, 60_000, device="Tablet")
    return causes(n, li), []


@held
def h_doctor_competition_two_levels_down() -> Pair:
    n = Net()
    top = n.unit("contoso-news")
    mid = n.unit("contoso-news/home", parent=top)
    leaf = n.unit("contoso-news/home/top", parent=mid)
    n.traffic(leaf, 200_000)
    li = n.line(NAME, n.order("Contoso Spring", "Contoso"), [top])
    n.serve(li, leaf, 5_000)
    s = n.line(
        "Trey Research – Takeover – Display",
        n.order("Trey", "Trey Research"),
        [leaf],
        type="SPONSORSHIP",
    )
    n.serve(s, leaf, 60_000)
    return causes(n, li), ["higher_priority_competition"]


@held
def h_doctor_house_ads_are_not_competition() -> Pair:
    n, li, u = one(5_000)
    s = n.line("House promo", n.order("House", "Own"), [u], type="HOUSE")
    n.serve(s, u, 60_000)
    return causes(n, li), []


@held
def h_doctor_plenty_of_traffic_under_a_parent() -> Pair:
    n = Net()
    top = n.unit("contoso-news")
    for name in ("top", "side"):
        n.traffic(n.unit(f"contoso-news/home/{name}", parent=top), 100_000)
    li = n.line(NAME, n.order("Contoso Spring", "Contoso"), [top])
    n.serve(li, n.unit("contoso-news/home/end", parent=top), 5_000)
    return causes(n, li), []


@held
def h_doctor_video_line_with_a_banner() -> Pair:
    n = Net()
    n, li, _ = one(0, net=n, sizes=("640x480v",), creatives=[n.creative("300x250")])
    return causes(n, li), ["creative_size_mismatch"]


@held
def h_doctor_over_pacing_with_even_delivery() -> Pair:
    n, li, _ = one(15_000)
    out = n.call("gam_delivery_doctor", line_item=li)
    return (out["status"], out["causes"]), ("over-pacing", [])


@held
def h_doctor_cap_of_ten_is_not_tight() -> Pair:
    n, li, _ = one(5_000, cap=(10, 1, "DAY"))
    return causes(n, li), []


@held
def h_doctor_change_on_another_line() -> Pair:
    n, li, u = one(5_000)
    n.changed(n.line("Fabrikam – Launch – Video", n.order("F", "Fabrikam"), [u]), -2)
    return n.call("gam_delivery_doctor", line_item=li)["recent_changes"], []


# =============================================================================== held back: checks


@held
def h_check_clean_line_in_euros() -> Pair:
    n, li, _ = one(net=Net("Europe/Paris", "EUR"), cpm=7.25)
    return checks(n), {li: []}


@held
def h_check_clean_new_line() -> Pair:
    n, li, _ = one(0, start=2, end=20)
    return checks(n), {li: []}


@held
def h_check_viewable_goal_is_a_goal() -> Pair:
    n, li, _ = one()
    n.raw(li)["goal"] = {
        "goalType": "LIFETIME",
        "unitType": "VIEWABLE_IMPRESSIONS",
        "units": "90000",
    }
    return checks(n), {li: []}


@held
def h_check_house_line_without_creatives() -> Pair:
    n, li, _ = one(0, type="HOUSE", cpm=0, creatives=[])
    return checks(n), {li: ["no_creatives"]}


@held
def h_check_sponsorship_at_standard_priority() -> Pair:
    n, li, _ = one(type="SPONSORSHIP", priority=8)
    return checks(n), {li: ["priority"]}


@held
def h_check_backfill_only_when_asked() -> Pair:
    n, li, u = one()
    x = n.line(
        "Kestrel backfill", n.order("Kestrel", "Kestrel"), [u], type="PRICE_PRIORITY", goal=None
    )
    return (set(checks(n)), set(checks(n, include_programmatic=True))), ({li}, {li, x})


@held
def h_check_name_with_another_advertiser() -> Pair:
    n, li, _ = one(name="Fabrikam – Spring – Display")
    return checks(n), {li: ["naming"]}


@held
def h_check_tracker_over_http() -> Pair:
    n, li = with_creative(trackers=("http://count.example/i?ord=%%CACHEBUSTER%%",))
    return checks(n), {li: ["tracker"]}


@held
def h_check_two_creatives_one_bad() -> Pair:
    n = Net()
    n, li, _ = one(net=n, creatives=[n.creative(), n.creative(url="http://contoso.example/x")])
    return checks(n), {li: ["click_url"]}


@held
def h_check_line_ending_today_is_kept() -> Pair:
    n, li, _ = one(end=0, goal=100_000)
    return checks(n), {li: []}


@held
def h_check_deal_line_needs_no_landing_page() -> Pair:
    n, li = with_creative(kind="programmaticCreative", url=None)
    return checks(n), {li: []}


# =============================================================================== held back: orders


@held
def h_io_with_european_dates() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Start date": "09.11.2026", "End date": "28.11.2026"})), set()


@held
def h_io_with_day_first_slashes() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Start date": "09/11/2026", "End date": "28/11/2026"})), set()


@held
def h_io_from_a_spreadsheet_paste() -> Pair:
    n, _ = booked()
    return diffs(n, io(mark="\t")), set()


@held
def h_io_rate_with_a_decimal_comma() -> Pair:
    n, _ = booked(net=Net("Europe/Berlin", "EUR"), cpm=12.5)
    return diffs(
        n, io({"CPM": "12,50 €", "Impressions": "200.000", "Time zone": "CET"}, mark=";")
    ), set()


@held
def h_io_start_wrong_by_a_month() -> Pair:
    n, li = booked()
    return diffs(n, io({"Start date": "2026-10-09"})), {(li, "start_date")}


@held
def h_io_eastern_time_by_its_short_name() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Time zone": "EST"})), set()


@held
def h_io_time_zone_differs() -> Pair:
    n, li = booked()
    return diffs(n, io({"Time zone": "Europe/London"})), {(li, "time_zone")}


@held
def h_io_worldwide() -> Pair:
    n, _ = booked(countries=())
    return diffs(n, io({"Geo": "Worldwide"})), set()


@held
def h_io_worldwide_but_line_is_us_only() -> Pair:
    n, li = booked()
    return diffs(n, io({"Geo": "All"})), {(li, "geo")}


@held
def h_io_uk_is_gb() -> Pair:
    n, _ = booked(countries=("GB",))
    return diffs(n, io({"Geo": "UK"})), set()


@held
def h_io_extra_country_on_the_line() -> Pair:
    n, li = booked(countries=("US", "FR"))
    return diffs(n, io({"Geo": "USA"})), {(li, "geo")}


@held
def h_io_every_device() -> Pair:
    n, _ = booked(devices=())
    return diffs(n, io({"Devices": "All"})), set()


@held
def h_io_desktop_and_mobile_differ() -> Pair:
    n, li = booked(devices=("Smartphone",))
    return diffs(n, io({"Devices": "Desktop"})), {(li, "devices")}


@held
def h_io_no_cap_on_the_line() -> Pair:
    n, li = booked(cap=None)
    return diffs(n, io()), {(li, "frequency_cap")}


@held
def h_io_cap_per_user_per_week() -> Pair:
    n, _ = booked(cap=(5, 1, "WEEK"))
    return diffs(n, io({"Frequency cap": "5 per user per week"})), set()


@held
def h_io_cap_per_24_hours() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Frequency cap": "3x per 24 hours"})), set()


@held
def h_io_landing_page_slash_and_case() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Click URL": "HTTPS://Contoso.example/spring/"})), set()


@held
def h_io_landing_page_with_other_tracking() -> Pair:
    n, li = booked()
    return diffs(n, io({"Click URL": "https://contoso.example/spring?utm_source=news"})), {
        (li, "click_url")
    }


@held
def h_io_priority_number() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Line type": "8"})), set()


@held
def h_io_missing_size() -> Pair:
    n, li = booked()
    return diffs(n, io({"Sizes": "300x250, 160x600"})), {(li, "sizes")}


@held
def h_io_goal_in_thousands_apart() -> Pair:
    n, li = booked()
    return diffs(n, io({"Impressions": "20,000"})), {(li, "goal_impressions")}


@held
def h_io_blank_cells_are_not_checked() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Frequency cap": "", "Click URL": "", "Devices": ""})), set()


@held
def h_io_hyphens_in_the_name() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Line name": "Contoso - Spring - Display"})), set()


@held
def h_io_two_lines_each_to_its_own() -> Pair:
    n, _a, u = one(
        countries=("US",), devices=("Desktop",), cap=(3, 1, "DAY"), name="Contoso – Spring – Q3"
    )
    b = n.line(
        "Contoso – Spring – Q4",
        "ord-2000",
        [u],
        cpm=12,
        countries=("US",),
        devices=("Desktop",),
        cap=(3, 1, "DAY"),
    )
    return diffs(
        n, io({"Line name": "Contoso – Spring – Q3"}, {"Line name": "Contoso – Spring – Q4"})
    ), {(b, "cpm")}


@held
def h_io_unreadable_date_is_refused() -> Pair:
    n, _ = booked()
    return refused(lambda: diffs(n, io({"Start date": "next Monday"})), "next Monday"), True


# =============================================================================== held back: yield


@held
def h_yield_new_channel() -> Pair:
    n, _, u = one(10_000, start=-19, end=20, goal=400_000)
    exchange(n, u, "Kestrel", 30_000, 2.0, (-6, 0), channel="Open Bidding")
    x = {c["demand_channel"]: c for c in n.call("gam_demand_channels")["channels"]}
    return (x["Open Bidding"]["revenue"]["amount"], x["Open Bidding"]["revenue_change"]), (
        420.0,
        None,
    )


@held
def h_yield_steady_channels() -> Pair:
    n, _, u = one(0, start=-19, end=20, goal=400_000)
    exchange(n, u, "Kestrel", 30_000, 2.0)
    x = n.call("gam_demand_channels")
    return ([c["revenue_change"] for c in x["channels"]], "fell" in x["verdict"]), ([0.0], False)


@held
def h_yield_fill_is_even() -> Pair:
    n = Net()
    a, b = n.unit("contoso-news/home/top"), n.unit("contoso-news/home/end")
    n.traffic(a, 100_000)
    n.traffic(b, 50_000)
    exchange(n, a, "Kestrel", 80_000, 2.0)
    exchange(n, b, "Osprey", 40_000, 2.0)
    x = n.call("gam_unfilled_analysis", by="ad_unit")
    return (x["network_fill_rate"], [r["excess_unfilled"] for r in x["breakdowns"]["ad_unit"]]), (
        0.8,
        [0, 0],
    )


@held
def h_yield_unfilled_by_country() -> Pair:
    n = Net()
    a = n.unit("contoso-news/home/top")
    n.traffic(a, 100_000, country="US")
    n.traffic(a, 100_000, country="FR")
    exchange(n, a, "Kestrel", 90_000, 2.0)
    exchange(n, a, "Osprey", 30_000, 2.0, country="FR")
    top = n.call("gam_unfilled_analysis", by="country")["breakdowns"]["country"][0]
    return (top["country"], top["fill_rate"], top["excess_unfilled"]), ("FR", 0.3, 210_000)


@held
def h_yield_viewability_threshold() -> Pair:
    n = Net()
    a = n.unit("contoso-news/home/top")
    exchange(n, a, "Kestrel", 90_000, 2.0, viewable=0.6)
    return [
        n.call("gam_viewability", threshold=t)["ad_units"][0]["below_threshold"]
        for t in (0.6, 0.61)
    ], [False, True]


@held
def h_yield_floor_in_euros_in_line() -> Pair:
    n, _, _ = priced(1.5, 0.79, net=Net("Europe/Berlin", "EUR"))
    return issues(n), set()


@held
def h_yield_parent_and_child_rules_overlap() -> Pair:
    n = Net()
    top = n.unit("contoso-news")
    a = n.unit("contoso-news/home/top", parent=top)
    n.traffic(a, 100_000)
    exchange(n, a, "Kestrel", 80_000, 2.0)
    n.rule("Parent floor", 1.4, [top])
    n.rule("Child floor", 1.5, [a])
    return issues(n), {(a, "overlapping_rules")}


@held
def h_yield_floor_on_another_site_is_not_blamed() -> Pair:
    n = Net()
    a, b = n.unit("contoso-news/home/top"), n.unit("wingtip-recipes/home/top")
    n.traffic(a, 100_000)
    n.traffic(b, 100_000)
    exchange(n, a, "Kestrel", 40_000, 2.0)
    exchange(n, b, "Osprey", 80_000, 2.0)
    n.rule("Recipes floor", 1.4, [b])
    return issues(n), set()


# =============================================================================== held back: writes


@held
def h_write_extends_from_the_booked_end() -> Pair:
    n, li, _ = one(net=Net("Asia/Kolkata"))
    out = n.call("gam_bulk_update_line_items", line_items=[li], extend_days=3)
    return str(out["diff"]["changes"][0]["after"])[:10], day(13).isoformat()


@held
def h_write_same_line_twice_is_one_change() -> Pair:
    n, li, _ = one()
    return len(
        n.call("gam_bulk_update_line_items", line_items=[li, li], cpm=12)["diff"]["changes"]
    ), 1


@held
def h_write_name_of_two_lines_is_refused() -> Pair:
    n, a, u = one()
    b = n.line(NAME, n.order("Second", "Contoso"), [u])
    return refused(
        lambda: n.call("gam_bulk_update_line_items", line_items=[NAME], cpm=12), a, b
    ), True


@held
def h_write_unknown_line_type_is_refused() -> Pair:
    n, _, u = one()
    text = io(
        {
            "Line name": "Contoso – Autumn – Display",
            "Line type": "Rich media",
            "Start date": "2026-12-01",
            "End date": "2026-12-20",
        }
    )
    return refused(
        lambda: n.call("gam_create_line_items", order="Contoso Spring", io=text, ad_units=[u]),
        "line_item_type must be",
    ), True


@held
def h_write_prebid_low_buckets() -> Pair:
    """Prebid 'low': 0.50 steps up to 5.00."""
    return price_buckets("low"), [f"{i * 0.5:.2f}" for i in range(11)]


@held
def h_write_prebid_medium_buckets() -> Pair:
    """Prebid 'medium': 0.10 steps up to 20.00."""
    return price_buckets("medium"), [f"{i / 10:.2f}" for i in range(201)]


@held
def h_write_prebid_top_bid_keys() -> Pair:
    n, _, u = one()
    out = n.call("gam_create_prebid_line_items", ad_units=[u], sizes=["300x250"], granularity="low")
    snippet = next(c["after"]["snippet"] for c in out["diff"]["changes"] if "snippet" in c["after"])
    return "%%PATTERN:hb_adid%%" in snippet, True


# =============================================================================== held back: second set


def forecast(n: Net, **kw: Any) -> dict[str, Any]:
    n.soap = {
        "availableUnits": 400_000,
        "matchedUnits": 900_000,
        "possibleUnits": 650_000,
        "reservedUnits": 500_000,
    }
    return n.call("gam_forecast", **kw)


def sent(n: Net, tag: str) -> list[str]:
    return re.findall(f"<{tag}>([^<]*)</{tag}>", n.soap_sent)


@held
def k_forecast_from_today_starts_now() -> Pair:
    n, _, u = one()
    forecast(n, ad_units=u, start_date=day(1).isoformat(), end_date=day(9).isoformat())
    return sent(n, "startDateTimeType"), ["IMMEDIATELY"]


@held
def k_forecast_of_a_past_flight_is_refused() -> Pair:
    n, _, u = one()
    return refused(
        lambda: forecast(
            n, ad_units=u, start_date=day(-9).isoformat(), end_date=day(-1).isoformat()
        )
    ), True


@held
def k_forecast_sponsorship_goal_is_a_daily_share() -> Pair:
    n, _, u = one()
    forecast(
        n,
        ad_units=u,
        start_date=day(3).isoformat(),
        end_date=day(9).isoformat(),
        line_item_type="SPONSORSHIP",
    )
    return sent(n, "goalType") + sent(n, "units"), ["DAILY", "100"]


@held
def k_forecast_video_in_two_countries() -> Pair:
    n, _, u = one()
    forecast(
        n,
        ad_units=u,
        start_date=day(3).isoformat(),
        end_date=day(9).isoformat(),
        sizes="640x480v",
        countries="US,GB",
    )
    return (sent(n, "environmentType"), sent(n, "id"), sent(n, "width")), (
        ["VIDEO_PLAYER"],
        ["2840", "2826"],
        ["640"],
    )


@held
def k_forecast_shortfall() -> Pair:
    n, _, u = one()
    out = forecast(
        n,
        ad_units=u,
        start_date=day(3).isoformat(),
        end_date=day(9).isoformat(),
        goal_impressions=700_000,
    )
    return (out["shortfall"], out["sell_through"]), (300_000, 0.556)


@held
def k_forecast_of_a_house_line_is_refused() -> Pair:
    n, li, _ = one(type="HOUSE", cpm=0)
    return refused(lambda: forecast(n, line_item=li), "HOUSE"), True


@held
def k_forecast_end_day_is_included() -> Pair:
    n, _, u = one()
    forecast(n, ad_units=u, start_date=day(3).isoformat(), end_date=day(9).isoformat())
    return (sent(n, "day"), sent(n, "hour"), sent(n, "timeZoneId")), (
        ["21", "27"],
        ["0", "23"],
        ["America/New_York"] * 2,
    )


@held
def k_report_share_of_two_orders() -> Pair:
    n, _, u = one()
    exchange(n, u, "Kestrel", 30_000, 2.0)
    rows = n.call(
        "gam_report", dimensions="ORDER_NAME", metrics="REVENUE", start_date="last_7_days"
    )["rows"]
    return {r["ORDER_NAME"]: r["REVENUE"] for r in rows}, {
        "Contoso Spring": near(700),
        "Kestrel order": near(420),
    }


@held
def k_revenue_drop_names_the_channel() -> Pair:
    n = Net()
    u = n.unit("contoso-news/home/top")
    n.traffic(u, 100_000)
    exchange(n, u, "Osprey", 40_000, 2.0, (-34, 0))
    exchange(n, u, "Kestrel", 50_000, 3.0, (-34, -1), channel="Open Bidding")
    n.serve("li-3001", u, 5_000, (0, 0), cpm=3.0, channel="Open Bidding", buyer="Kestrel")
    out = n.call("diagnose_revenue_drop")
    return (out["where"][0]["value"], out["gap"], out["bridge_vs_baseline"]["main_driver"]), (
        "Kestrel",
        -135.0,
        "fill",
    )


@held
def k_pacing_paused_line_still_shows_its_gap() -> Pair:
    n, li, _ = one(3_000, status="PAUSED")
    return pacing(n, status="problems")[li]["status"], "under-pacing"


@held
def k_pacing_three_lines_with_one_name() -> Pair:
    n, a, u = one(10_000)
    o = n.order("Second", "Contoso")
    b, c = n.line(NAME, o, [u]), n.line(NAME, o, [u])
    n.serve(b, u, 2_000)
    n.serve(c, u, 7_000)
    x = pacing(n)
    return [x[i]["delivered_impressions"] for i in (a, b, c)], [100_000, 20_000, 70_000]


@held
def k_pacing_across_the_clock_change() -> Pair:
    """The clocks went back on 1 November 2026: 29 October to 28 November is 31 days, 21 of them gone."""
    n, li, _ = one(10_000, start=-20, end=10, goal=310_000)
    x = pacing(n)[li]
    return (x["flight"]["start"], x["expected_to_date"], x["status"]), (
        "2026-10-29",
        210_000,
        "on pace",
    )


@held
def k_doctor_sponsorship_ends_before_the_week() -> Pair:
    n, li, u = one(5_000)
    s = n.line(
        "Trey Research – Takeover – Display",
        n.order("Trey", "Trey Research"),
        [u],
        type="SPONSORSHIP",
        start=-30,
        end=-8,
    )
    n.serve(s, u, 60_000, (-30, -8))
    return causes(n, li), []


@held
def k_doctor_two_creatives_one_right() -> Pair:
    n = Net()
    n, li, _ = one(net=n, creatives=[n.creative("300x250"), n.creative("728x90")])
    return causes(n, li), []


@held
def k_doctor_tablet_traffic_is_enough() -> Pair:
    n = Net()
    u = n.unit("contoso-news/home/top")
    n.traffic(u, 90_000, device="Tablet")
    li = n.line(NAME, n.order("Contoso Spring", "Contoso"), [u], devices=("Tablet",))
    n.serve(li, u, 5_000, device="Tablet")
    return causes(n, li), []


@held
def k_check_same_name_lines_judged_apart() -> Pair:
    n, a, u = one()
    b = n.line(NAME, n.order("Second", "Contoso"), [u])
    return checks(n), {a: [], b: ["not_delivering"]}


@held
def k_check_fractional_rate_is_not_zero() -> Pair:
    n, li, _ = one(cpm=0.45)
    return checks(n), {li: []}


@held
def k_check_redirect_creative_over_http() -> Pair:
    n, li = with_creative(kind="imageRedirectCreative", url="http://contoso.example/a")
    return checks(n), {li: ["click_url"]}


@held
def k_check_sponsorship_without_creatives() -> Pair:
    n, li, _ = one(0, type="SPONSORSHIP", creatives=[])
    return checks(n), {li: ["no_creatives"]}


@held
def k_io_by_line_id() -> Pair:
    n, li = booked()
    text = f"Line item ID,Impressions,CPM\n{li.split('-')[1]},200000,11\n"
    return diffs(n, text), {(li, "cpm")}


@held
def k_io_with_a_bom_and_windows_lines() -> Pair:
    n, _ = booked()
    return diffs(n, "\ufeff" + io().replace("\n", "\r\n")), set()


@held
def k_io_grand_total_at_the_end() -> Pair:
    n, _ = booked()
    return diffs(n, io() + "Grand total,,,200000,,,,,,,,\n"), set()


@held
def k_io_written_month_first() -> Pair:
    n, _ = booked()
    return diffs(
        n, io({"Start date": '"Nov 9, 2026"'.strip('"'), "End date": "Nov 28, 2026"})
    ), set()


@held
def k_io_mobile_includes_only_phones() -> Pair:
    n, li = booked(devices=("Smartphone", "Tablet"))
    return diffs(n, io({"Devices": "Mobile"})), {(li, "devices")}


@held
def k_io_london_line() -> Pair:
    n, _ = booked(net=Net("Europe/London", "GBP"), countries=("GB",), cpm=8)
    return diffs(
        n, io({"Geo": "United Kingdom", "CPM": "£8.00", "Time zone": "Europe/London"})
    ), set()


@held
def k_io_cap_lifetime_differs_from_day() -> Pair:
    n, li = booked(cap=(3, 1, "WEEK"))
    return diffs(n, io()), {(li, "frequency_cap")}


@held
def k_yield_partner_that_grew() -> Pair:
    n = Net()
    u = n.unit("contoso-news/home/top")
    exchange(n, u, "Kestrel", 20_000, 2.0, (-13, -7), callouts=90_000, bids=60_000)
    exchange(n, u, "Kestrel", 30_000, 2.0, (-6, 0), callouts=90_000, bids=60_000)
    p = n.call("gam_partner_leaderboard")["partners"][0]
    return (p["revenue"]["amount"], p["revenue_change"]), (420.0, 0.5)


@held
def k_yield_two_equal_floors_in_line() -> Pair:
    n, _, _ = priced(1.6, 0.8)
    return issues(n), set()


@held
def k_yield_fill_by_device() -> Pair:
    n = Net()
    a = n.unit("contoso-news/home/top")
    n.traffic(a, 100_000)
    n.traffic(a, 100_000, device="Connected TV")
    exchange(n, a, "Kestrel", 90_000, 2.0)
    exchange(n, a, "Osprey", 50_000, 2.0, device="Connected TV")
    top = n.call("gam_unfilled_analysis", by="device")["breakdowns"]["device"][0]
    return (top["device"], top["fill_rate"]), ("ctv", 0.5)


@held
def k_write_new_end_date() -> Pair:
    n, li, _ = one(net=Net("Europe/Berlin", "EUR"))
    out = n.call("gam_bulk_update_line_items", line_items=[li], end_date="2026-12-24")
    return out["diff"]["changes"][0]["after"], "2026-12-24T23:59:00+01:00"


@held
def k_write_end_before_start_is_refused() -> Pair:
    n, li, _ = one()
    return refused(
        lambda: n.call("gam_bulk_update_line_items", line_items=[li], end_date="2026-11-01"),
        "before",
    ), True


@held
def k_write_prebid_custom_range_from_zero() -> Pair:
    return price_buckets("custom", [{"increment": 0.25, "max": 1}]), [
        "0.00",
        "0.25",
        "0.50",
        "0.75",
        "1.00",
    ]


# =============================================================================== held back: third set


def total_drop(n: Net, line: str, u: str, before: float, after: float, **kw: Any) -> None:
    n.serve(line, u, before, (-34, -1), **kw)
    n.serve(line, u, after, (0, 0), **kw)


def shop(net: Net | None = None) -> tuple[Net, str, str, str]:
    """Two sites and one always-on backfill line; the caller serves it."""
    n = net or Net()
    a, b = n.unit("contoso-news/home/top"), n.unit("wingtip-recipes/home/top")
    n.traffic(a, 100_000)
    n.traffic(b, 100_000)
    li = n.line(
        "Kestrel backfill",
        n.order("Kestrel order", "Kestrel"),
        [a, b],
        type="AD_EXCHANGE",
        goal=None,
        start=-60,
        end=60,
    )
    return n, li, a, b


def where(n: Net) -> list[tuple[str, str]]:
    return [(w["dimension"], w["value"]) for w in n.call("diagnose_revenue_drop")["where"]]


@held
def m_drop_on_one_site() -> Pair:
    n, li, a, b = shop()
    total_drop(n, li, a, 50_000, 5_000, cpm=2)
    total_drop(n, li, b, 50_000, 50_000, cpm=2)
    return where(n)[0], ("site", "contoso-news")


@held
def m_drop_on_one_device() -> Pair:
    n, li, a, _ = shop()
    total_drop(n, li, a, 40_000, 40_000, cpm=2)
    total_drop(n, li, a, 40_000, 2_000, cpm=2, device="Connected TV")
    return where(n)[0], ("device", "ctv")


@held
def m_drop_in_one_country() -> Pair:
    n, li, a, _ = shop()
    total_drop(n, li, a, 40_000, 40_000, cpm=2)
    total_drop(n, li, a, 40_000, 2_000, cpm=2, country="DE")
    return where(n)[0], ("country", "DE")


@held
def m_no_drop() -> Pair:
    n, li, a, _ = shop()
    total_drop(n, li, a, 40_000, 40_000, cpm=2)
    out = n.call("diagnose_revenue_drop")
    return (out["drop"], out["gap"]), (False, 0.0)


@held
def m_drop_from_price() -> Pair:
    n, li, a, _ = shop()
    n.serve(li, a, 40_000, (-34, -1), cpm=4)
    n.serve(li, a, 40_000, (0, 0), cpm=2)
    out = n.call("diagnose_revenue_drop")
    return (out["bridge_vs_baseline"]["main_driver"], out["gap"]), ("ecpm", -80.0)


@held
def m_drop_with_a_line_change_that_day() -> Pair:
    n, li, a, b = shop()
    total_drop(n, li, a, 50_000, 5_000, cpm=2)
    total_drop(n, li, b, 50_000, 50_000, cpm=2)
    n.changed(li, 0, 1)
    return li in json.dumps(n.call("diagnose_revenue_drop")), True


@held
def m_revenue_summary_in_euros() -> Pair:
    n, li, a, _ = shop(Net("Europe/Berlin", "EUR"))
    n.serve(li, a, 50_000, (-3, 0), cpm=2)
    out = n.call("revenue_summary", start_date="yesterday")
    return "100.00 EUR" in out["verdict"], True


@held
def m_run_report_filters_a_device() -> Pair:
    n, li, a, _ = shop()
    n.serve(li, a, 50_000, (0, 0), cpm=2)
    n.serve(li, a, 10_000, (0, 0), cpm=2, device="Tablet")
    rows = n.call(
        "run_report", dimensions=["date"], filters={"device": ["tablet"]}, start_date="yesterday"
    )["rows"]
    return [r["impressions"] for r in rows], [10_000]


@held
def m_run_report_filters_a_parent_unit() -> Pair:
    n = Net()
    top = n.unit("contoso-news")
    leaf, other = n.unit("contoso-news/home", parent=top), n.unit("wingtip-recipes")
    li = n.line("Kestrel backfill", n.order("K", "Kestrel"), [top], type="AD_EXCHANGE", goal=None)
    n.serve(li, leaf, 7_000, (0, 0))
    n.serve(li, other, 9_000, (0, 0))
    rows = n.call(
        "run_report", dimensions=["date"], filters={"ad_unit": [top]}, start_date="yesterday"
    )["rows"]
    return [r["impressions"] for r in rows], [7_000]


@held
def m_reconcile_agrees() -> Pair:
    n, _li, _ = one()
    text = "Date,Line item,Impressions\n" + "".join(f"{day(-i)},{NAME},10000\n" for i in range(7))
    row = n.call("reconcile_delivery", report=text)
    return abs(
        json.loads(json.dumps(row))["totals"]["difference_pct"]
    ) if "difference_pct" in row.get("totals", {}) else "0" in row["verdict"], near(
        0, 1e-9
    ) if "difference_pct" in row.get("totals", {}) else True


@held
def m_pacing_two_problems_first() -> Pair:
    n, _a, u = one(10_000)
    b = n.line("Contoso – Spring – Banner", n.order("Second", "Contoso"), [u], cpm=20)
    n.serve(b, u, 4_000)
    return next(x["line_item_id"] for x in n.call("gam_pacing_report")["line_items"]), b


@held
def m_pacing_goal_in_viewable_impressions_is_left_out() -> Pair:
    n, li, _ = one()
    n.raw(li)["goal"] = {
        "goalType": "LIFETIME",
        "unitType": "VIEWABLE_IMPRESSIONS",
        "units": "90000",
    }
    return set(pacing(n)), set()


@held
def m_pacing_one_day_flight() -> Pair:
    n, li, _ = one(0, start=0, end=0, goal=10_000)
    n.serve(li, "au-1001", 10_000, (0, 0))
    x = pacing(n)[li]
    return (x["pace"], x["flight"]["days_left"]), (1.0, 0)


@held
def m_pacing_revenue_at_risk_total() -> Pair:
    n, _a, u = one(5_000)
    b = n.line("Contoso – Spring – Banner", n.order("Second", "Contoso"), [u], cpm=20)
    n.serve(b, u, 5_000)
    out = n.call("gam_pacing_report")
    return sum(x["revenue_at_risk"]["amount"] for x in out["line_items"]), 1_000 + 2_000


@held
def m_doctor_ready_line_that_starts_tomorrow() -> Pair:
    n, li, _ = one(0, start=1, end=20, status="READY")
    out = n.call("gam_delivery_doctor", line_item=li)
    return (out["status"], causes(n, li)), ("not started", ["not_started"])


@held
def m_doctor_draft_line() -> Pair:
    n, li, _ = one(0, status="DRAFT")
    return causes(n, li), ["not_active"]


@held
def m_doctor_three_day_weekly_cap() -> Pair:
    n, li, _ = one(5_000, cap=(1, 1, "WEEK"))
    return causes(n, li), ["tight_frequency_cap"]


@held
def m_doctor_competition_and_little_inventory() -> Pair:
    n, li, u = one(3_000, traffic=20_000)
    s = n.line(
        "Trey Research – Takeover – Display",
        n.order("Trey", "Trey Research"),
        [u],
        type="SPONSORSHIP",
    )
    n.serve(s, u, 15_000)
    return set(causes(n, li)), {"higher_priority_competition", "not_enough_inventory"}


@held
def m_doctor_two_countries_enough_traffic() -> Pair:
    n = Net()
    u = n.unit("contoso-news/home/top")
    n.traffic(u, 40_000, country="GB")
    n.traffic(u, 40_000, country="DE")
    li = n.line(NAME, n.order("Contoso Spring", "Contoso"), [u], countries=("GB", "DE"))
    n.serve(li, u, 5_000, country="GB")
    return causes(n, li), []


@held
def m_doctor_wrong_size_among_three() -> Pair:
    n = Net()
    n, li, _ = one(
        5_000,
        net=n,
        sizes=("300x250", "728x90", "160x600"),
        creatives=[n.creative("728x90"), n.creative("160x600")],
    )
    return causes(n, li), ["missing_creative_sizes"]


@held
def m_doctor_change_before_the_window() -> Pair:
    n, li, _ = one(5_000)
    n.changed(li, -30)
    n.changed(li, -1)
    return len(n.call("gam_delivery_doctor", line_item=li)["recent_changes"]), 1


@held
def m_check_line_in_draft_with_everything_right() -> Pair:
    n, li, _ = one(0, start=5, end=20, status="DRAFT")
    return checks(n), {li: []}


@held
def m_check_wrong_size() -> Pair:
    n = Net()
    n, li, _ = one(0, net=n, creatives=[n.creative("970x250")])
    return checks(n), {li: ["creative_size_mismatch"]}


@held
def m_check_priority_six_is_standard() -> Pair:
    n, li, _ = one(priority=6)
    return checks(n), {li: []}


@held
def m_check_name_with_hyphens() -> Pair:
    n, li, _ = one(name="Contoso - Spring - Display - Mobile")
    return checks(n), {li: []}


@held
def m_check_two_trackers_one_bad() -> Pair:
    n, li = with_creative(
        trackers=("https://a.example/i?c=%%CACHEBUSTER%%", "https://b.example/i?c=1")
    )
    return checks(n), {li: ["tracker"]}


@held
def m_check_unlimited_house_line() -> Pair:
    n, li, _ = one(type="HOUSE", cpm=0, name="House promo", endTimeUnlimited=True)
    return checks(n), {li: []}


@held
def m_check_unlimited_end_far_away_is_open() -> Pair:
    n, li, _ = one(end=-3, endTimeUnlimited=True)
    return set(checks(n)), {li}


@held
def m_check_several_problems_together() -> Pair:
    n = Net()
    n, li, _ = one(
        net=n, cpm=0, name="spring banner", creatives=[n.creative(url="http://contoso.example")]
    )
    return {k: set(v) for k, v in checks(n).items()}, {li: {"click_url", "rate", "naming"}}


@held
def m_io_two_digit_years() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Start date": "11/09/26", "End date": "11/28/26"})), set()


@held
def m_io_iso_with_a_time() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Start date": "2026-11-09 00:00", "End date": "2026-11-28 23:59"})), set()


@held
def m_io_goal_with_k() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Impressions": "200000 imps"})), set()


@held
def m_io_net_cpm_header() -> Pair:
    n, li = booked()
    return diffs(n, io({"CPM": "9.50"}).replace("CPM", "Net CPM", 1)), {(li, "cpm")}


@held
def m_io_flight_headers() -> Pair:
    n, li = booked()
    text = (
        io({"End date": "2026-11-30"})
        .replace("Start date", "Flight start")
        .replace("End date", "Flight end")
    )
    return diffs(n, text), {(li, "end_date")}


@held
def m_io_quoted_newline_free_name_with_comma() -> Pair:
    n, _ = booked(name="Contoso – Spring, wave 1 – Display")
    return diffs(n, io({"Line name": "Contoso – Spring, wave 1 – Display"})), set()


@held
def m_io_pipes() -> Pair:
    n, li = booked()
    return diffs(n, io({"CPM": "11"}, mark="|")), {(li, "cpm")}


@held
def m_io_small_typo_in_the_name() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Line name": "Contoso – Sprng – Display"})), set()


@held
def m_io_other_campaign_is_not_matched() -> Pair:
    n, _ = booked()
    return diffs(n, io({}, {"Line name": "Fabrikam – Launch – Video"})), {
        ("Fabrikam – Launch – Video", "line_item")
    }


@held
def m_io_all_devices_written_out() -> Pair:
    n, _ = booked(devices=())
    return diffs(n, io({"Devices": "Desktop, Mobile, Tablet, CTV"})), set()


@held
def m_io_tablet_only() -> Pair:
    n, _li = booked(devices=("Tablet",))
    return diffs(n, io({"Devices": "tablet"})), set()


@held
def m_io_uncapped() -> Pair:
    n, _ = booked(cap=None)
    return diffs(n, io({"Frequency cap": "none"})), set()


@held
def m_io_hourly_cap() -> Pair:
    n, _ = booked(cap=(2, 1, "HOUR"))
    return diffs(n, io({"Frequency cap": "2 per hour"})), set()


@held
def m_io_sponsorship_line() -> Pair:
    n, _ = booked(type="SPONSORSHIP")
    return diffs(n, io({"Line type": "Sponsorship", "Impressions": ""})), set()


@held
def m_io_sydney_flight() -> Pair:
    n, _ = booked(net=Net("Australia/Sydney", "AUD"), countries=("AU",))
    return diffs(n, io({"Geo": "Australia", "Time zone": "Australia/Sydney"})), set()


@held
def m_io_time_zone_same_clock() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Time zone": "America/Toronto"})), set()


@held
def m_yield_leader_after_a_stop() -> Pair:
    n = Net()
    u = n.unit("contoso-news/home/top")
    exchange(n, u, "Kestrel", 30_000, 2.0, (-13, -7), callouts=90_000, bids=60_000)
    exchange(n, u, "Osprey", 20_000, 4.0, callouts=90_000, bids=45_000)
    ps = n.call("gam_partner_leaderboard")["partners"]
    return [(p["demand_partner"], p["revenue"]["amount"]) for p in ps], [
        ("Osprey", 560.0),
        ("Kestrel", 0.0),
    ]


@held
def m_yield_channel_shares_add_up() -> Pair:
    n, _, u = one(10_000)
    exchange(n, u, "Kestrel", 30_000, 2.0)
    exchange(n, u, "Osprey", 10_000, 3.0, channel="Open Bidding")
    return sum(c["revenue_share"] for c in n.call("gam_demand_channels")["channels"]), near(1, 1e-3)


@held
def m_yield_viewability_weighted() -> Pair:
    n = Net()
    a, b = n.unit("contoso-news/home/top"), n.unit("contoso-news/home/end")
    exchange(n, a, "Kestrel", 90_000, 2.0, viewable=0.8)
    exchange(n, b, "Osprey", 10_000, 2.0, viewable=0.3)
    return n.call("gam_viewability")["viewability_rate"], 0.75


@held
def m_yield_no_unfilled() -> Pair:
    n = Net()
    a = n.unit("contoso-news/home/top")
    n.traffic(a, 50_000)
    exchange(n, a, "Kestrel", 50_000, 2.0)
    return n.call("gam_unfilled_analysis")["network_fill_rate"], 1.0


@held
def m_yield_paused_rule_is_not_reviewed() -> Pair:
    n, r, _ = priced(2.1, 0.4)
    n.raw(r)["status"] = "INACTIVE"
    return issues(n), set()


@held
def m_yield_rule_with_no_delivery() -> Pair:
    n, _, _ = priced(1.4, 0.8)
    n.rule("Unused floor", 3.0, [n.unit("contoso-news/unused")])
    return issues(n), set()


@held
def m_write_extend_over_the_clock_change() -> Pair:
    n, li, _ = one(net=Net("Europe/Berlin", "EUR"), start=-40, end=-26)
    return n.call("gam_bulk_update_line_items", line_items=[li], extend_days=5)["diff"]["changes"][
        0
    ]["after"], "2026-10-28T23:59:00+01:00"


@held
def m_write_new_order_and_advertiser() -> Pair:
    n = Net()
    out = n.call("gam_create_order", name="Fabrikam Launch", advertiser="Fabrikam")
    return (len(out["diff"]["changes"]) >= 2, n.sent), (True, [])


@held
def m_write_existing_order_name_is_refused() -> Pair:
    n, _, _ = one()
    return refused(
        lambda: n.call("gam_create_order", name="contoso spring", advertiser="Contoso")
    ), True


@held
def m_write_flight_in_the_wrong_order_is_refused() -> Pair:
    n, _, u = one()
    text = io(
        {
            "Line name": "Contoso – Autumn – Display",
            "Start date": "2026-12-20",
            "End date": "2026-12-01",
        }
    )
    try:
        n.call("gam_create_line_items", order="Contoso Spring", io=text, ad_units=[u])
    except (ConnectorError, ValueError):
        return True, True
    return False, True


@held
def m_write_prebid_high_buckets() -> Pair:
    """Prebid 'high': 0.01 steps up to 20.00."""
    b = price_buckets("high")
    return (len(b), b[1], b[-1]), (2001, "0.01", "20.00")


@held
def m_write_prebid_dense_buckets() -> Pair:
    """Prebid 'dense': 0.01 to 3.00, 0.05 to 8.00, 0.50 to 20.00."""
    b = price_buckets("dense")
    return (len(b), b[300], b[301], b[400], b[401], b[-1]), (
        425,
        "3.00",
        "3.05",
        "8.00",
        "8.50",
        "20.00",
    )


# =============================================================================== held back: fourth set


def spare(n: Net, u: str, name: str = "Trey Research – Takeover – Display", **kw: Any) -> str:
    return n.line(name, n.order(f"{name} order", name.split(" – ")[0]), [u], **kw)


@held
def p_pacing_exactly_at_the_limit() -> Pair:
    n, li, _ = one(9_000)
    return pacing(n)[li]["status"], "on pace"


@held
def p_pacing_archived_line_is_left_out() -> Pair:
    n, _li, u = one()
    b = spare(n, u, archived=True)
    return b in pacing(n), False


@held
def p_pacing_line_that_ended_three_days_ago_short() -> Pair:
    n, li, u = one(0, start=-12, end=-3, goal=100_000)
    n.serve(li, u, 4_000, (-12, -3))
    x = pacing(n)
    return (x[li]["delivered_pct_of_goal"], x[li]["flight"]["days_left"]), (0.4, 0)


@held
def p_pacing_with_a_past_day() -> Pair:
    n, li, _ = one()
    x = pacing(n, as_of=day(-5).isoformat())[li]
    return (x["delivered_impressions"], x["expected_to_date"], x["pace"]), (50_000, 50_000, 1.0)


@held
def p_pacing_name_with_unusual_characters() -> Pair:
    n, li, _ = one(name="Contoso – Été “Soldes” & Co – 50% <Display>")
    return pacing(n)[li]["delivered_impressions"], 100_000


@held
def p_pacing_no_lines_at_all() -> Pair:
    return pacing(Net()), {}


@held
def p_pacing_small_goal() -> Pair:
    n, li, _ = one(5, goal=100)
    return pacing(n)[li]["pace"], 1.0


@held
def p_doctor_priority_beats_by_one() -> Pair:
    n, li, u = one(5_000)
    n.serve(spare(n, u, priority=7), u, 40_000)
    return causes(n, li), ["higher_priority_competition"]


@held
def p_doctor_small_sponsorship_is_not_the_cause() -> Pair:
    n, li, u = one(8_000)
    n.serve(spare(n, u, type="SPONSORSHIP"), u, 1_000)
    return causes(n, li), []


@held
def p_doctor_competition_on_another_unit() -> Pair:
    n, li, _ = one(5_000)
    other = n.unit("contoso-news/home/end")
    n.serve(spare(n, other, type="SPONSORSHIP"), other, 60_000)
    return causes(n, li), []


@held
def p_doctor_two_units_enough_together() -> Pair:
    n = Net()
    a, b = n.unit("contoso-news/a"), n.unit("contoso-news/b")
    n.traffic(a, 30_000)
    n.traffic(b, 30_000)
    li = n.line(NAME, n.order("Contoso Spring", "Contoso"), [a, b])
    n.serve(li, a, 5_000)
    return causes(n, li), []


@held
def p_doctor_paused_line_that_is_on_pace() -> Pair:
    n, li, _ = one(status="PAUSED")
    return causes(n, li), ["not_active"]


@held
def p_doctor_sponsorship_is_not_paced() -> Pair:
    n, li, _ = one(type="SPONSORSHIP")
    out = n.call("gam_delivery_doctor", line_item=li)
    return (out["status"], out["causes"]), ("not paced", [])


@held
def p_doctor_unknown_line() -> Pair:
    n, _, _ = one()
    return refused(lambda: n.call("gam_delivery_doctor", line_item="li-99999"), "li-99999"), True


@held
def p_doctor_an_order_is_not_a_line() -> Pair:
    n, _, _ = one()
    return refused(lambda: n.call("gam_delivery_doctor", line_item="ord-2000"), "ord-2000"), True


@held
def p_doctor_ahead_but_rate_is_frontloaded() -> Pair:
    n, li, _ = one(14_000, rate_type="FRONTLOADED")
    return causes(n, li), ["delivery_rate_type"]


@held
def p_doctor_name_in_another_case() -> Pair:
    n, li, _ = one()
    return n.call("gam_delivery_doctor", line_item=NAME.upper())["pacing"]["line_item_id"], li


@held
def p_check_bulk_line_only_with_programmatic() -> Pair:
    n, _, u = one()
    b = spare(n, u, type="BULK")
    return (b in checks(n), b in checks(n, include_programmatic=True)), (False, True)


@held
def p_check_house_priority_wrong() -> Pair:
    n, li, _ = one(type="HOUSE", cpm=0, priority=12)
    return checks(n), {li: ["priority"]}


@held
def p_check_sponsorship_free_of_charge() -> Pair:
    n, li, _ = one(type="SPONSORSHIP", cpm=0)
    return checks(n), {li: ["rate"]}


@held
def p_check_inactive_creative_missing_flag() -> Pair:
    n, li, _ = one(creatives=[])
    return checks(n), {li: ["no_creatives"]}


@held
def p_check_uppercase_https() -> Pair:
    n, li = with_creative(url="HTTPS://CONTOSO.EXAMPLE/")
    return checks(n), {li: []}


@held
def p_check_audio_and_video_redirects() -> Pair:
    n = Net()
    n, li, _ = one(
        net=n,
        sizes=("640x480v",),
        creatives=[n.creative("640x480", kind="vastRedirectCreative", url=None)],
    )
    n.items["creatives"][0]["vastRedirectCreative"]["destinationUrlType"] = "NONE"
    return checks(n), {li: []}


@held
def p_check_search_limits_the_lines() -> Pair:
    n, li, u = one(cpm=0)
    spare(n, u)
    return checks(n, search="spring"), {li: ["rate"]}


@held
def p_check_name_case_of_advertiser() -> Pair:
    n, li, _ = one(name="CONTOSO – Spring – Display")
    return checks(n), {li: []}


@held
def p_check_two_sizes_covered() -> Pair:
    n, li, _ = one(sizes=("300x250", "300x600"))
    return checks(n), {li: []}


@held
def p_check_started_today_without_delivery() -> Pair:
    n, li, _ = one(0, start=0, end=19)
    return checks(n), {li: ["not_delivering"]}


@held
def p_check_paused_line_with_delivery() -> Pair:
    n, li, _ = one(status="PAUSED")
    return checks(n), {li: []}


@held
def p_io_canceled_twin_is_ignored() -> Pair:
    n, _, u = one(cpm=99, status="CANCELED")
    n.line(NAME, "ord-2000", [u], countries=("US",), devices=("Desktop",), cap=(3, 1, "DAY"))
    return diffs(n, io()), set()


@held
def p_io_archived_line_counts_as_not_trafficked() -> Pair:
    n, _ = booked(archived=True)
    return diffs(n, io()), {(NAME, "line_item")}


@held
def p_io_tbc_cells() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Click URL": "TBC", "Frequency cap": "-"})), set()


@held
def p_io_no_cap_but_line_has_one() -> Pair:
    n, li = booked()
    return diffs(n, io({"Frequency cap": "No cap"})), {(li, "frequency_cap")}


@held
def p_io_three_countries_any_order() -> Pair:
    n, _ = booked(countries=("DE", "FR", "GB"))
    return diffs(n, io({"Geo": "GB/FR/DE"})), set()


@held
def p_io_german_dates_that_are_wrong() -> Pair:
    n, li = booked()
    return diffs(n, io({"Start date": "10.11.2026", "End date": "28.11.2026"})), {
        (li, "start_date")
    }


@held
def p_io_rate_in_euros_differs() -> Pair:
    n, li = booked(net=Net("Europe/Berlin", "EUR"))
    return diffs(n, io({"CPM": "€11,00", "Time zone": "Europe/Berlin"}, mark=";")), {(li, "cpm")}


@held
def p_io_goal_with_spaces() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Impressions": "200 000"})), set()


@held
def p_io_one_size_too_many_on_the_line() -> Pair:
    n, li = booked(sizes=("300x250", "728x90"))
    return diffs(n, io()), {(li, "sizes")}


@held
def p_io_ctv_line() -> Pair:
    n, _ = booked(devices=("Connected TV",), sizes=("640x480v",))
    return diffs(n, io({"Devices": "Connected TV", "Sizes": "640x480v"})), set()


@held
def p_io_price_priority_line() -> Pair:
    n, _ = booked(type="PRICE_PRIORITY")
    return diffs(n, io({"Line type": "Price priority"})), set()


@held
def p_io_standard_with_its_level() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Line type": "Standard (Normal)"})), set()


@held
def p_io_two_problems_on_two_lines() -> Pair:
    n, a, u = one(countries=("US",), devices=("Desktop",), cap=(3, 1, "DAY"))
    b = n.line(
        "Contoso – Spring – Video",
        "ord-2000",
        [u],
        goal=90_000,
        countries=("US",),
        devices=("Desktop",),
        cap=(3, 1, "DAY"),
    )
    out = diffs(
        n, io({"CPM": "12"}, {"Line name": "Contoso – Spring – Video", "Impressions": "100000"})
    )
    return out, {(a, "cpm"), (b, "goal_impressions")}


@held
def p_io_lines_in_another_order_are_not_extra() -> Pair:
    n, _, u = one(countries=("US",), devices=("Desktop",), cap=(3, 1, "DAY"))
    spare(n, u)
    return diffs(n, io()), set()


@held
def p_io_without_any_known_column() -> Pair:
    n, _ = booked()
    return refused(lambda: diffs(n, "colour,shape\nred,round\n")), True


@held
def p_io_header_only() -> Pair:
    n, _ = booked()
    return refused(lambda: diffs(n, ",".join(IO) + "\n")), True


@held
def p_drop_starts_two_days_ago() -> Pair:
    n, li, a, _ = shop()
    n.serve(li, a, 40_000, (-34, -2), cpm=2)
    n.serve(li, a, 10_000, (-1, 0), cpm=2)
    return n.call("diagnose_revenue_drop")["started_on"], day(-1).isoformat()


@held
def p_drop_in_ad_requests() -> Pair:
    n = Net()
    a = n.unit("contoso-news/home/top")
    n.traffic(a, 100_000, (-34, -1))
    n.traffic(a, 50_000, (0, 0))
    li = n.line(
        "Kestrel backfill",
        n.order("K", "Kestrel"),
        [a],
        type="AD_EXCHANGE",
        goal=None,
        start=-60,
        end=60,
    )
    total_drop(n, li, a, 80_000, 40_000, cpm=2)
    return n.call("diagnose_revenue_drop")["bridge_vs_baseline"]["main_driver"], "requests"


@held
def p_drop_on_a_past_day() -> Pair:
    n, li, a, _ = shop()
    n.serve(li, a, 40_000, (-34, -4), cpm=2)
    n.serve(li, a, 10_000, (-3, -3), cpm=2)
    n.serve(li, a, 40_000, (-2, 0), cpm=2)
    out = n.call("diagnose_revenue_drop", day=day(-3).isoformat())
    return (out["drop"], out["gap"]), (True, -60.0)


@held
def p_bridge_adds_up() -> Pair:
    n, li, a, _ = shop()
    n.serve(li, a, 40_000, (-1, -1), cpm=2)
    n.serve(li, a, 60_000, (0, 0), cpm=3)
    return "+100" in n.call("revenue_bridge", start_date="yesterday")["verdict"], True


@held
def p_report_filters_a_country() -> Pair:
    n, li, a, _ = shop()
    n.serve(li, a, 4_000, (0, 0), country="GB")
    n.serve(li, a, 9_000, (0, 0))
    rows = n.call(
        "run_report", dimensions=["date"], filters={"country": ["GB"]}, start_date="yesterday"
    )["rows"]
    return [r["impressions"] for r in rows], [4_000]


@held
def p_yield_rules_for_two_countries_do_not_overlap() -> Pair:
    n, _, a = priced(1.4, 0.78)
    geo = {"geoTargeting": {"targetedGeos": [f"networks/1234/geoTargets/{2826}"]}}
    r = n.rule("UK floor", 1.2, [a])
    n.raw(r)["targeting"] |= geo
    n.raw("pr-6000")["targeting"] |= {
        "geoTargeting": {"targetedGeos": [f"networks/1234/geoTargets/{2840}"]}
    }
    return {i for i in issues(n) if i[1] == "overlapping_rules"}, set()


@held
def p_yield_floor_judged_in_its_own_country() -> Pair:
    """UK impressions clear at 4.00, US ones at 1.00: a UK floor of 2.50 is fine although the unit averages 1.60."""
    n = Net()
    a = n.unit("contoso-news/home/top")
    n.traffic(a, 80_000)
    n.traffic(a, 20_000, country="GB")
    li = exchange(n, a, "Kestrel", 64_000, 1.0)
    n.serve(li, a, 16_000, (-13, 0), cpm=4.0, country="GB", channel="Ad Exchange", buyer="Kestrel")
    r = n.rule("UK floor", 2.5, [a])
    n.raw(r)["targeting"] |= {"geoTargeting": {"targetedGeos": ["networks/1234/geoTargets/2826"]}}
    return issues(n), set()


@held
def p_yield_archived_rule_does_not_overlap() -> Pair:
    n, _, a = priced(1.4, 0.78)
    n.raw(n.rule("Old floor", 1.2, [a]))["status"] = "ARCHIVED"
    return issues(n), set()


@held
def p_yield_direct_lines_do_not_count_as_clearing() -> Pair:
    """A direct deal at 20.00 on the same unit must not make the 1.40 floor look low."""
    n, _, a = priced(1.4, 0.7)
    n.serve(spare(n, a, cpm=20), a, 9_000)
    return issues(n), set()


@held
def p_yield_partner_bid_rate_drop() -> Pair:
    n = Net()
    u = n.unit("contoso-news/home/top")
    exchange(n, u, "Kestrel", 30_000, 2.0, (-13, -7), callouts=100_000, bids=60_000)
    exchange(n, u, "Kestrel", 30_000, 2.0, (-6, 0), callouts=100_000, bids=20_000)
    return n.call("gam_partner_leaderboard")["partners"][0]["bid_rate"], 0.2


@held
def p_yield_measured_only() -> Pair:
    n = Net()
    a, b = n.unit("contoso-news/home/top"), n.unit("contoso-app/feed")
    exchange(n, a, "Kestrel", 90_000, 2.0, viewable=0.7)
    exchange(
        n,
        b,
        "Osprey",
        90_000,
        2.0,
        measurable=0,
    )
    n.facts = [
        f | ({"measurable": 0, "viewable": 0} if f["AD_UNIT_NAME"] == "contoso-app/feed" else {})
        for f in n.facts
    ]
    out = n.call("gam_viewability")
    return (out["viewability_rate"], len(out["ad_units"])), (0.7, 1)


@held
def p_yield_worst_of_three_units() -> Pair:
    n = Net()
    for name, fill in (("a", 0.9), ("b", 0.7), ("c", 0.2)):
        u = n.unit(f"contoso-news/{name}")
        n.traffic(u, 10_000)
        exchange(n, u, f"Kestrel {name}", 10_000 * fill, 2.0)
    return [
        r["ad_unit"][-1]
        for r in n.call("gam_unfilled_analysis", by="ad_unit")["breakdowns"]["ad_unit"]
    ], ["c", "b", "a"]


@held
def p_forecast_exactly_what_is_free() -> Pair:
    n, _, u = one()
    return forecast(
        n,
        ad_units=u,
        start_date=day(3).isoformat(),
        end_date=day(9).isoformat(),
        goal_impressions=400_000,
    )["shortfall"], 0


@held
def p_forecast_no_inventory() -> Pair:
    n, _, u = one()
    n.soap = {"availableUnits": 0, "matchedUnits": 0, "possibleUnits": 0, "reservedUnits": 0}
    out = n.call(
        "gam_forecast",
        ad_units=u,
        start_date=day(3).isoformat(),
        end_date=day(9).isoformat(),
        goal_impressions=10,
    )
    return out["verdict"].startswith("No matching inventory"), True


@held
def p_forecast_unknown_country_is_refused() -> Pair:
    n, _, u = one()
    return refused(
        lambda: forecast(
            n,
            ad_units=u,
            start_date=day(3).isoformat(),
            end_date=day(9).isoformat(),
            countries="Atlantis",
        ),
        "Atlantis",
    ), True


@held
def p_write_goal_and_rate_together() -> Pair:
    n, li, _ = one()
    ch = n.call("gam_bulk_update_line_items", line_items=[li], cpm=12.5, goal_impressions=250_000)[
        "diff"
    ]["changes"]
    return (
        len(ch),
        {c["before"] if not isinstance(c["before"], dict) else c["before"]["amount"] for c in ch},
    ), (2, {200_000, 10.0})


@held
def p_write_negative_goal_is_refused() -> Pair:
    n, li, _ = one()
    return refused(
        lambda: n.call("gam_bulk_update_line_items", line_items=[li], goal_impressions=-5)
    ), True


@held
def p_write_io_in_german() -> Pair:
    n, _, u = one(net=Net("Europe/Berlin", "EUR"))
    text = io(
        {
            "Line name": "Contoso – Herbst – Display",
            "Start date": "01.12.2026",
            "End date": "20.12.2026",
            "Impressions": "300.000",
            "CPM": "8,50",
        },
        mark=";",
    )
    after = n.call("gam_create_line_items", order="Contoso Spring", io=text, ad_units=[u])["diff"][
        "changes"
    ][0]["after"]
    return (after["start"], after["goal_impressions"], after["rate"]["amount"]), (
        "2026-12-01T00:00:00+01:00",
        300_000,
        8.5,
    )


@held
def p_write_unknown_unit_is_refused() -> Pair:
    n, _, _ = one()
    return refused(
        lambda: n.call(
            "gam_create_line_items",
            order="Contoso Spring",
            io=NEEDS["io"],
            ad_units=["contoso-news/nowhere"],
        ),
        "nowhere",
    ), True


# =============================================================================== held back: fifth set


@held
def q_drop_whole_account_since_monday() -> Pair:
    n, li, a, b = shop()
    for u in (a, b):
        n.serve(li, u, 40_000, (-34, -3), cpm=2)
        n.serve(li, u, 20_000, (-2, 0), cpm=2)
    out = n.call("diagnose_revenue_drop")
    return (out["started_on"], out["gap"]), (day(-2).isoformat(), -80.0)


@held
def q_drop_only_today() -> Pair:
    n, li, a, _ = shop()
    total_drop(n, li, a, 40_000, 10_000, cpm=2)
    return n.call("diagnose_revenue_drop")["started_on"], day(0).isoformat()


@held
def q_drop_of_one_ad_unit() -> Pair:
    n = Net()
    us = [n.unit(f"contoso-news/{x}") for x in "abc"]
    li = n.line(
        "Kestrel backfill",
        n.order("K", "Kestrel"),
        us,
        type="AD_EXCHANGE",
        goal=None,
        start=-60,
        end=60,
    )
    for u in us:
        n.traffic(u, 50_000)
        total_drop(n, li, u, 40_000, 1_000 if u == us[1] else 40_000, cpm=2)
    return where(n)[0], ("ad_unit", "contoso-news/b")


@held
def q_growth_is_not_a_drop() -> Pair:
    n, li, a, _ = shop()
    total_drop(n, li, a, 40_000, 60_000, cpm=2)
    return n.call("diagnose_revenue_drop")["drop"], False


@held
def q_anomaly_on_a_quiet_account() -> Pair:
    n, li, a, _ = shop()
    total_drop(n, li, a, 40_000, 40_000, cpm=2)
    return "No anomalies" in n.call("detect_anomalies")["verdict"] or n.call("detect_anomalies")[
        "verdict"
    ].startswith("0"), True


@held
def q_pacing_far_ahead_reaches_goal_early() -> Pair:
    n, li, _ = one(18_000)
    x = pacing(n)[li]
    return (x["goal_reached_on"], x["days_early"]), (day(2).isoformat(), 8)


@held
def q_pacing_in_sao_paulo() -> Pair:
    n, li, _ = one(net=Net("America/Sao_Paulo", "BRL"))
    f = pacing(n)[li]["flight"]
    return (f["start"], f["end"]), (day(-9).isoformat(), day(10).isoformat())


@held
def q_pacing_delivery_on_two_units() -> Pair:
    n, li, _ = one(6_000)
    n.serve(li, n.unit("contoso-news/home/end"), 4_000)
    return pacing(n)[li]["delivered_impressions"], 100_000


@held
def q_doctor_no_creatives_beats_other_causes() -> Pair:
    n, li, u = one(0, creatives=[], countries=("US",), cap=(1, 1, "DAY"))
    n.serve(spare(n, u, type="SPONSORSHIP"), u, 60_000)
    return causes(n, li), ["no_creatives"]


@held
def q_doctor_mobile_line_counts_feature_phones() -> Pair:
    n = Net()
    u = n.unit("contoso-news/home/top")
    n.traffic(u, 30_000, device="Smartphone")
    n.traffic(u, 30_000, device="Feature Phone")
    li = n.line(
        NAME, n.order("Contoso Spring", "Contoso"), [u], devices=("Smartphone", "Feature Phone")
    )
    n.serve(li, u, 5_000, device="Smartphone")
    return causes(n, li), []


@held
def q_doctor_competition_share() -> Pair:
    n, li, u = one(5_000)
    s = spare(n, u, type="SPONSORSHIP")
    n.serve(s, u, 15_000)
    top = n.call("gam_delivery_doctor", line_item=li)["causes"][0]
    return list(top["evidence"]["higher_priority_share"].values()), [0.75]


@held
def q_doctor_recent_start_little_delivery() -> Pair:
    n, li, _ = one(2_000, start=-2, end=17)
    out = n.call("gam_delivery_doctor", line_item=li)
    return (out["status"], out["pacing"]["pace"]), ("under-pacing", 0.2)


@held
def q_check_clean_network_line() -> Pair:
    n, _, u = one()
    b = spare(n, u, type="NETWORK", priority=12)
    return checks(n, include_programmatic=True)[b], []


@held
def q_check_tracker_with_timestamp_macro() -> Pair:
    n, li = with_creative(trackers=("https://count.example/i?ord=%%CACHEBUSTER%%&s=300x250",))
    return checks(n), {li: []}


@held
def q_check_name_two_parts() -> Pair:
    n, li, _ = one(name="Contoso – Spring")
    return checks(n), {li: ["naming"]}


@held
def q_check_one_of_two_sizes() -> Pair:
    n = Net()
    n, li, _ = one(net=n, sizes=("300x250", "728x90"), creatives=[n.creative("728x90")])
    return checks(n), {li: ["missing_creative_sizes"]}


@held
def q_check_as_of_a_past_day() -> Pair:
    n, li, _ = one(0, start=-3, end=10)
    return checks(n, as_of=day(-5).isoformat()), {li: []}


@held
def q_io_end_in_the_wrong_year() -> Pair:
    n, li = booked()
    return diffs(n, io({"End date": "2027-11-28"})), {(li, "end_date")}


@held
def q_io_country_codes_in_lower_case() -> Pair:
    n, _ = booked(countries=("US", "CA"))
    return diffs(n, io({"Geo": "us, ca"})), set()


@held
def q_io_cap_with_words() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Frequency cap": "3 impressions per user per day"})), set()


@held
def q_io_size_with_a_times_sign() -> Pair:
    n, _ = booked()
    return diffs(n, io({"Sizes": "300×250"})), set()


@held
def q_io_landing_page_not_https() -> Pair:
    n, li = booked()
    return diffs(n, io({"Click URL": "http://contoso.example/spring"})), {(li, "click_url")}


@held
def q_io_phone_word() -> Pair:
    n, _ = booked(devices=("Smartphone",))
    return diffs(n, io({"Devices": "Smartphone"})), set()


@held
def q_io_total_row_with_a_label_in_front() -> Pair:
    n, _ = booked()
    return diffs(n, io() + "Totals:,,,200000,10.00,,,,,,,\n"), set()


@held
def q_io_two_missing_lines() -> Pair:
    n, _ = booked()
    out = diffs(
        n,
        io(
            {}, {"Line name": "Contoso – Launch – Video"}, {"Line name": "Contoso – Winter – Audio"}
        ),
    )
    return out, {
        ("Contoso – Launch – Video", "line_item"),
        ("Contoso – Winter – Audio", "line_item"),
    }


@held
def q_yield_channel_that_shrank() -> Pair:
    n = Net()
    u = n.unit("contoso-news/home/top")
    exchange(n, u, "Kestrel", 40_000, 2.0, (-13, -7))
    exchange(n, u, "Kestrel", 30_000, 2.0, (-6, 0))
    return n.call("gam_demand_channels")["channels"][0]["revenue_change"], -0.25


@held
def q_yield_floor_exactly_half() -> Pair:
    n, _, _ = priced(1.0, 0.8)
    return issues(n), set()


@held
def q_yield_floor_high_but_fill_is_fine() -> Pair:
    """A floor close to the average price costs nothing when the slot fills as well as the others."""
    n, _, _ = priced(1.9, 0.8)
    return issues(n), set()


@held
def q_yield_rules_on_two_devices_do_not_overlap() -> Pair:
    n, _, a = priced(1.4, 0.78)
    for r, d in (("pr-6000", 30000), (n.rule("Phone floor", 1.2, [a]), 30001)):
        n.raw(r)["targeting"] |= {
            "technologyTargeting": {
                "deviceCategoryTargeting": {
                    "targetedCategories": [f"networks/1234/deviceCategories/{d}"]
                }
            }
        }
    return {i for i in issues(n) if i[1] == "overlapping_rules"}, set()


@held
def q_yield_unfilled_total() -> Pair:
    n = Net()
    a = n.unit("contoso-news/home/top")
    n.traffic(a, 100_000)
    exchange(n, a, "Kestrel", 75_000, 2.0)
    return n.call("gam_unfilled_analysis")["verdict"].startswith("175,000 unfilled"), True


@held
def q_forecast_line_by_name() -> Pair:
    n, li, _ = one()
    return forecast(n, line_item=NAME)["line_item"]["id"], li


@held
def q_forecast_two_sizes() -> Pair:
    n, _, u = one()
    forecast(
        n,
        ad_units=u,
        start_date=day(3).isoformat(),
        end_date=day(9).isoformat(),
        sizes="300x250, 728x90",
    )
    return list(zip(sent(n, "width"), sent(n, "height"), strict=True)), [
        ("300", "250"),
        ("728", "90"),
    ]


@held
def q_write_status_change_is_only_previewed() -> Pair:
    n, li, _ = one()
    ch = n.call("gam_bulk_update_line_items", line_items=[li], status="paused")["diff"]["changes"][
        0
    ]
    return (ch["before"], ch["after"], n.sent), ("active", "paused", [])


@held
def q_write_both_end_and_extension_is_refused() -> Pair:
    n, li, _ = one()
    return refused(
        lambda: n.call(
            "gam_bulk_update_line_items", line_items=[li], extend_days=2, end_date="2026-12-24"
        )
    ), True


@held
def q_write_same_name_twice_is_refused() -> Pair:
    n, _, u = one()
    text = io(
        {"Line name": "Contoso – Autumn – Display"}, {"Line name": "Contoso – Autumn – Display"}
    )
    return refused(
        lambda: n.call("gam_create_line_items", order="Contoso Spring", io=text, ad_units=[u])
    ), True


NEEDS = {"action": "pause", "entity_id": "li-3002", "line_item": "li-3002", "line_item_id": "li-3002", "query": "Contoso",
         "current_ecpm": 2.0, "new_ecpm": 2.5, "new_floor": 1.0, "name": "Contoso Autumn", "advertiser": "Contoso",
         "order": "Contoso Spring", "pricing_rule": "Top floors", "sheet": "Creative name,Size,Click URL\nSpring,300x250,https://contoso.example/\n", "prices": {"everything": 1.5}, "ad_units": ["au-1001"], "sizes": ["300x250"], "report": "Date,Line item,Impressions,Revenue\n2026-11-18,Contoso – Spring – Display,9000,90\n",
         "io": io({"Line name": "Contoso – Autumn – Display", "Start date": "2026-12-01", "End date": "2026-12-20"})}  # fmt: skip
EXTRA = {"gam_forecast": {"ad_units": "au-1001", "start_date": "2026-12-01", "end_date": "2026-12-20"},
         "gam_bulk_update_line_items": {"line_items": ["li-3002"], "cpm": 12}, "gam_create_line_items": {"io": NEEDS["io"], "ad_units": ["au-1001"]},
         "floor_test_review": {"change_date": "2026-11-10"}, "refresh_impact": {"ad_units": ["au-1001"], "change_date": "2026-11-01"}}  # fmt: skip


def a_busy_network() -> Net:
    n = Net()
    u = n.unit("contoso-news/home/top")
    n.traffic(u, 100_000, (-70, 0))
    exchange(n, u, "Osprey", 40_000, 2.0, (-70, 0))
    exchange(n, u, "Kestrel", 50_000, 3.0, (-70, -1), channel="Open Bidding")
    n.prices("Top floors", [u], ("1", "", 1.4), ("2", "open:Kestrel", 2))
    li = n.line(NAME, n.order("Contoso Spring", "Contoso"), [u])
    n.serve(li, u, 9_000)
    n.soap = {
        "availableUnits": 400_000,
        "matchedUnits": 900_000,
        "possibleUnits": 650_000,
        "reservedUnits": 500_000,
    }
    return n


@pytest.mark.parametrize(
    "tool", [t.name for t in all_tools(PRODUCT, Net().runtime()) if t.name != "gam_refresh_report"]
)
def test_every_tool_answers_on_live_gam(tool: str) -> None:
    """The demo has sites, formats and floors that live GAM does not: each tool must cope without them."""
    n = a_busy_network()
    fn = next(t.fn for t in all_tools(PRODUCT, n.runtime()) if t.name == tool)
    args = {
        k: NEEDS[k] for k, p in inspect.signature(fn).parameters.items() if p.default is p.empty
    }
    assert fn(**args, **EXTRA.get(tool, {}))["verdict"]


def test_feature_phones_are_mobile() -> None:
    n = Net()
    u = n.unit("contoso-news/home/top")
    exchange(n, u, "Kestrel", 1_000, 2.0)
    n.facts.clear()
    n.serve("li-3000", u, 1_000, (0, 0), device="Smartphone")
    n.serve("li-3000", u, 500, (0, 0), device="Feature Phone")
    rows = n.call("run_report", dimensions=["device"], start_date="yesterday")["rows"]
    assert [(r["device"], r["impressions"]) for r in rows] == [("mobile", 1_500)]
    rows = n.call(
        "run_report", dimensions=["date"], filters={"device": ["mobile"]}, start_date="yesterday"
    )["rows"]
    assert rows[0]["impressions"] == 1_500


def test_inventory_tree_lists_units_without_sites() -> None:
    n = Net()
    top = n.unit("contoso-news")
    n.unit("contoso-news/home", parent=top)
    units = n.call("inventory_tree")["accounts"][0]["units_without_site"]
    assert ("contoso-news/home", "contoso-news") in {(u["name"], u["parent"]) for u in units}


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str) -> None:
    got, want = FIRST[name]()
    assert got == want


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str) -> None:
    got, want = HELD_BACK[name]()
    assert got == want
