"""Known answers for the SpringServe tools, on a pretend server that follows SpringServe's public documentation.

Each case plants a situation in ``ss_world.SS`` and returns ``(what the tool said, the right answer)``. ``FIRST`` was
written before the code was changed; ``HELD_BACK`` was written afterwards and is the fresh check.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

import pytest
from openads_core.connectors.base import ConnectorError
from openads_core.tools import all_tools
from ss_world import SS, URL

from openads_springserve.product import PRODUCT

Pair = tuple[Any, Any]
FIRST: dict[str, Callable[[], Pair]] = {}
HELD_BACK: dict[str, Callable[[], Pair]] = {}


def first(fn: Callable[[], Pair]) -> Callable[[], Pair]:
    FIRST[fn.__name__] = fn
    return fn


def held(fn: Callable[[], Pair]) -> Callable[[], Pair]:
    HELD_BACK[fn.__name__] = fn
    return fn


def near(x: float, tol: float = 0.0011) -> Any:
    return pytest.approx(x, abs=tol)


class Shop:
    """One CTV supply tag with two healthy peers in tier 1, and the tag under test."""

    def __init__(self, w: SS | None = None, floor: float | None = 8.0, tier: int = 1, reach: float = 80_000, name: str = "Adatum CTV", **tag: Any) -> None:  # fmt: skip
        self.w = w = w or SS()
        self.pub = w.publisher("Contoso Streaming")
        self.st = w.supply("Contoso CTV Preroll", self.pub, floor)
        w.traffic(self.st, 100_000)
        self.peers = [
            w.demand(f"Peer {n}", [(self.st, 1, i)], partner=f"Partner {n}")
            for i, n in ((1, "One"), (2, "Two"))
        ]
        for p in self.peers:
            w.serve(p, self.st, 80_000, fill=0.3)
        self.dt = w.demand(name, [(self.st, tier, 3)], **tag)
        self.reach = reach

    def serve(self, requests: float | None = None, **kw: Any) -> Shop:
        self.w.serve(self.dt, self.st, self.reach if requests is None else requests, **kw)
        return self

    def doctor(self, tag: Any = None, **kw: Any) -> dict[str, Any]:
        return self.w.call("ss_delivery_doctor", tag=str(tag or self.dt), **kw)

    def causes(self, **kw: Any) -> list[str]:
        return [c["cause"] for c in self.doctor(**kw)["causes"]]

    def qa(self, tag: int | None = None, **kw: Any) -> dict[str, Any]:
        r = self.w.call("ss_qa_tags", demand_tags=[str(tag or self.dt)], **kw)
        return next(t for t in r["tags"] if t["demand_tag_id"] == str(tag or self.dt))

    def issues(self, **kw: Any) -> set[str]:
        return {i["check"] for i in self.qa(**kw)["issues"]}


# =============================================================================== delivery doctor


@first
def healthy_tag() -> Pair:
    return Shop().serve().causes(), []


@first
def healthy_tag_figures() -> Pair:
    p = Shop().serve(fill=0.25, ecpm=10).doctor()["performance"]
    return (p["requests"], p["impressions"], p["fill_rate"], p["revenue"]["amount"]), (
        560_000,
        140_000,
        0.25,
        1_400.0,
    )


@first
def paused_tag() -> Pair:
    return Shop(active=False).causes()[0], "not_active"


@first
def tag_in_a_stopped_campaign() -> Pair:
    """Demand page: when a campaign is deactivated, its demand does not serve."""
    s = Shop()
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday", active=False)
    return s.causes()[0], "not_active"


@first
def tag_on_no_supply() -> Pair:
    s = Shop()
    return s.causes(tag=s.w.demand("Orphan", [])), ["no_supply"]


@first
def behind_its_lifetime_budget() -> Pair:
    """Ten of twenty days gone, 25% delivered."""
    s = Shop(tier=3, goal=1_000_000, start=-9, end=10).serve(50_000, fill=0.5, span=(-9, 0))
    p = s.doctor()["pacing"] or {}
    return (p.get("goal_impressions"), p.get("delivered_impressions"), p.get("will_finish"), p.get("projected_impressions")), (
        1_000_000, 250_000, False, 500_000)  # fmt: skip


@first
def on_pace_with_its_lifetime_budget() -> Pair:
    s = Shop(goal=1_000_000, start=-9, end=10).serve(100_000, fill=0.5, span=(-9, 0))
    r = s.doctor()
    return ((r["pacing"] or {}).get("will_finish"), r["causes"]), (True, [])


@first
def delivered_before_the_window_counts() -> Pair:
    """The doctor looks at 7 days, but delivery against a goal starts with the flight."""
    s = Shop(goal=1_000_000, start=-19, end=10)
    s.serve(100_000, fill=0.4, span=(-19, 0))
    return (s.doctor()["pacing"] or {}).get("delivered_impressions"), 800_000


@first
def flight_over() -> Pair:
    s = Shop(goal=100_000, start=-20, end=-1).serve(span=(-20, -1))
    return "flight_over" in s.causes(), True


@first
def flight_dates_from_the_campaign() -> Pair:
    s = Shop()
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday", start=-30, end=-2)
    return "flight_over" in s.causes(), True


@first
def flight_over_without_a_goal() -> Pair:
    return "flight_over" in Shop(start=-20, end=-1).serve(span=(-20, -1)).causes(), True


@first
def not_started_yet() -> Pair:
    return Shop(goal=100_000, start=3, end=20).causes()[0], "not_started"


@first
def low_in_the_waterfall() -> Pair:
    s = Shop(tier=3).serve(10_000)
    top = s.doctor()["causes"][0]
    return (top["cause"], top["evidence"]["waterfall"][0]["share_of_requests_reaching_it"]), (
        "waterfall_position",
        0.1,
    )


@first
def tier_zero_is_ahead_of_tier_one() -> Pair:
    """The API sends tier 0 for the first tier."""
    s = Shop(tier=1).serve(10_000)
    s.w.raw("supply_tags", s.st)["demand_tag_priorities"][0]["tier"] = 0
    row = s.doctor()["waterfall"][0]
    return row["tags_ahead"], 1


@first
def same_tier_is_called_together() -> Pair:
    """Supply page: a VAST-only supply tag broadcasts to a whole tier at once, so nobody in the tier is ahead."""
    return Shop(tier=1).serve().doctor()["waterfall"][0]["tags_ahead"], 0


@first
def many_timeouts() -> Pair:
    return Shop().serve(timeouts=0.2).causes(), ["timeouts"]


@first
def everybody_times_out() -> Pair:
    s = Shop()
    s.w.demand_facts.clear()
    for d in (*s.peers, s.dt):
        s.w.serve(d, s.st, 80_000, timeouts=0.12)
    return s.causes(), []


@first
def many_vast_errors() -> Pair:
    top = Shop().serve(errors={303: 0.02, 402: 0.18}).doctor()["causes"][0]
    return (top["cause"], [c["code"] for c in top["evidence"]["top_codes"]]), (
        "vast_errors",
        ["402", "303"],
    )


@first
def no_bid_is_explained() -> Pair:
    """1604 is SpringServe's code for: the partner did not bid."""
    top = Shop().serve(errors={1604: 0.5}).doctor()["causes"][0]
    return "no bid" in top["finding"].lower(), True


@first
def rate_under_the_rpm_floor() -> Pair:
    return Shop(floor=15.0).serve().causes(), ["rate_under_floor"]


@first
def rate_over_the_rpm_floor() -> Pair:
    return Shop(floor=11.99).serve().causes(), []


@first
def zero_floor_is_no_floor() -> Pair:
    return Shop(floor=0.0).serve().causes(), []


@first
def campaign_rate_replaces_the_tag_rate() -> Pair:
    """Demand page: a rate on the campaign applies to all of its demand tags."""
    s = Shop(rate=20.0, floor=15.0).serve()
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday", rate=9.0)
    return s.causes(), ["rate_under_floor"]


@first
def bids_rarely() -> Pair:
    return Shop().serve(bid=0.1, fill=0.05).causes(), ["low_bid_rate"]


@first
def gets_no_requests() -> Pair:
    return Shop().causes(), ["no_requests"]


@first
def two_tags_with_one_name() -> Pair:
    """Names are not unique in SpringServe; ids are."""
    s = Shop().serve(10_000, fill=0.5)
    twin = s.w.demand("Adatum CTV", [(s.st, 1, 4)])
    s.w.serve(twin, s.st, 70_000, fill=0.1)
    return s.doctor()["performance"]["impressions"], 35_000


@first
def an_ambiguous_name_is_refused() -> Pair:
    s = Shop()
    s.w.demand("Adatum CTV", [(s.st, 1, 4)])
    try:
        return s.doctor(tag="Adatum CTV")["demand_tag_id"], "refused"
    except ConnectorError as e:
        return "refused" if "id" in str(e) else str(e), "refused"


@first
def exact_supply_name_beats_part_of_a_demand_name() -> Pair:
    s = Shop()
    s.w.supply("Peer", s.pub)
    return s.doctor(tag="Peer").get("supply_tag"), "Peer"


# ------------------------------------------------------------------------------- supply tags


@first
def supply_fill_is_on_usable_requests() -> Pair:
    """Glossary: Request Fill % = Impressions / Requests, and Requests leaves out blocked calls."""
    s = Shop()
    s.w.supply_facts.clear()
    s.w.traffic(s.st, 100_000, blocked=0.5)
    return s.doctor(tag=s.st)["fill_rate"], near(0.48)


@first
def supply_with_a_failing_partner() -> Pair:
    s = Shop().serve(errors={303: 0.4})
    r = s.doctor(tag=s.st)
    return (r["causes"][0]["cause"], "Adatum CTV" in r["causes"][0]["finding"]), (
        "slow_or_failing_demand",
        True,
    )


@first
def healthy_supply() -> Pair:
    s = Shop().serve(timeouts=0.0)
    s.w.demand_facts = [{**f, "timeouts": 0.0} for f in s.w.demand_facts]
    return s.doctor(tag=s.st)["causes"], []


@first
def supply_floor_above_a_rate() -> Pair:
    s = Shop(rate=5.0).serve()
    return "floor_above_demand" in [c["cause"] for c in s.doctor(tag=s.st)["causes"]], True


@first
def supply_with_thin_demand() -> Pair:
    s = Shop()
    return "thin_demand" in [c["cause"] for c in s.doctor(tag=s.st)["causes"]], True


@first
def supply_with_low_pod_fill() -> Pair:
    s = Shop().serve()
    s.w.supply_facts.clear()
    s.w.traffic(s.st, 100_000, pod_slot_requests=400_000, pod_slots_returned=100_000)
    r = s.doctor(tag=s.st)
    return (r["pod_slot_fill"], "low_pod_fill" in [c["cause"] for c in r["causes"]]), (
        near(0.2),
        True,
    )


# =============================================================================== launch QA


@first
def clean_tag_passes() -> Pair:
    return Shop().qa()["issues"], []


@first
def clean_direct_tag_passes() -> Pair:
    s = Shop(goal=500_000, start=2, end=20)
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday")
    return s.qa()["issues"], []


@first
def qa_paused_tag() -> Pair:
    return Shop(active=False).issues(), {"status"}


@first
def qa_stopped_campaign() -> Pair:
    s = Shop()
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday", active=False)
    return s.issues(), {"status"}


@first
def qa_plain_http() -> Pair:
    return Shop(vast_endpoint_url=URL.replace("https", "http")).issues(), {"vast_endpoint_url"}


@first
def qa_no_cachebuster() -> Pair:
    return Shop(vast_endpoint_url=URL.replace("{{CACHEBUSTER}}", "1")).qa()["result"], "fail"


@first
def qa_ctv_supply_by_environment() -> Pair:
    """The supply tag says it is CTV in its environment field, not in its name."""
    w = SS()
    st = w.supply("Contoso Living Room", w.publisher("Contoso"), 5.0, environment="ctv")
    dt = w.demand(
        "Adatum",
        [(st, 1, 1)],
        vast_endpoint_url="https://a.example/v?cb={{CACHEBUSTER}}&w={{WIDTH}}&h={{HEIGHT}}",
    )
    t = w.call("ss_qa_tags", demand_tags=[str(dt)])["tags"][0]
    return [i["severity"] for i in t["issues"]], ["medium"]


@first
def qa_rate_under_floor() -> Pair:
    return Shop(rate=7.0).issues(), {"rate"}


@first
def qa_no_rate() -> Pair:
    return Shop(rate=None).issues(), {"rate"}


@first
def qa_long_timeout() -> Pair:
    return Shop(timeout=20_000).issues(), {"timeout_ms"}


@first
def qa_default_timeout() -> Pair:
    """SpringServe's own default is 3 seconds; it is not a trafficking mistake."""
    return Shop(timeout=3_000).issues(), set()


@first
def qa_ended_flight() -> Pair:
    return "end_date" in Shop(start=-20, end=-2).issues(), True


@first
def qa_stopped_supply_tag() -> Pair:
    s = Shop()
    s.w.raw("supply_tags", s.st)["active"] = False
    return s.issues(), {"supply"}


@first
def qa_no_supply_tag() -> Pair:
    s = Shop()
    return {i["check"] for i in s.qa(s.w.demand("Orphan"))["issues"]}, {"supply"}


@first
def qa_a_whole_campaign() -> Pair:
    s = Shop()
    c = s.w.campaign("Adatum Holiday")
    s.w.raw("demand_tags", s.dt)["campaign_id"] = c
    r = s.w.call("ss_qa_tags", campaign="Adatum Holiday")
    return [t["demand_tag_id"] for t in r["tags"]], [str(s.dt)]


@first
def qa_naming() -> Pair:
    return Shop().issues(naming_pattern=r"^Contoso"), {"naming"}


def order(**changed: Any) -> str:
    row = {
        "Line name": "Adatum CTV",
        "Start": None,
        "End": None,
        "Impressions": "500,000",
        "CPM": "$12.00",
        "Geo": "US",
    }
    row |= {k: v for k, v in changed.items()}
    return "\t".join(row) + "\n" + "\t".join(str(v) for v in row.values()) + "\n"


def io_diffs(s: Shop, **changed: Any) -> dict[str, str]:
    w = s.w
    changed = {"Start": w.day(2).isoformat(), "End": w.day(20).isoformat(), **changed}
    r = w.call("ss_qa_tags", io=order(**changed))
    if r["not_trafficked"]:
        return {"not_trafficked": r["not_trafficked"][0]}
    t = next(t for t in r["tags"] if t["demand_tag_id"] == str(s.dt))
    return {
        i["check"]: i["evidence"]["trafficked"]
        for i in t["issues"]
        if "io" in i.get("evidence", {})
    }


def booked(**kw: Any) -> Shop:
    s = Shop(
        **{
            "goal": 500_000,
            "start": 2,
            "end": 20,
            "country_targeting": "White List",
            "country_codes": ["US"],
            **kw,
        }
    )
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday")
    return s


@first
def io_matches() -> Pair:
    return io_diffs(booked()), {}


@first
def io_wrong_goal() -> Pair:
    return io_diffs(booked(goal=400_000)), {"goal_impressions": "400,000"}


@first
def io_wrong_dates() -> Pair:
    s = booked(end=18)
    return io_diffs(s), {"end_date": s.w.day(18).isoformat()}


@first
def io_wrong_rate() -> Pair:
    return io_diffs(booked(rate=11.0)), {"cpm": "11.00"}


@first
def io_wrong_country() -> Pair:
    return io_diffs(booked(country_codes=["US", "CA"])), {"geo": "CA, US"}


@first
def io_country_names() -> Pair:
    return io_diffs(booked(country_codes=["US", "GB"]), Geo="United States; UK"), {}


@first
def io_european_dates_and_numbers() -> Pair:
    s = booked(start=2, end=20)
    a, b = s.w.day(2), s.w.day(20)
    got = io_diffs(
        s, Start=f"{a:%d.%m.%Y}", End=f"{b:%d.%m.%Y}", Impressions="500.000", CPM="12,00 €"
    )
    return got, {}


@first
def io_title_above_the_table() -> Pair:
    s = booked()
    r = s.w.call(
        "ss_qa_tags",
        io="Insertion order 4711\n\n"
        + order(Start=s.w.day(2), End=s.w.day(20))
        + "Total\t\t\t500,000\t\t\n",
    )
    return (r["not_trafficked"], [t["demand_tag"] for t in r["tags"]]), ([], ["Adatum CTV"])


@first
def io_line_not_trafficked() -> Pair:
    return io_diffs(booked(), **{"Line name": "Adatum CTV Midroll"}), {
        "not_trafficked": "Adatum CTV Midroll"
    }


# =============================================================================== floor audit


def audit(s: Shop, **kw: Any) -> set[tuple[str, str]]:
    return {(f["issue"], f["supply_tag"]) for f in s.w.call("ss_floor_audit", **kw)["findings"]}


@first
def floors_are_fine() -> Pair:
    return audit(Shop().serve()), set()


@first
def floor_above_a_rate() -> Pair:
    return audit(Shop(rate=7.0).serve(ecpm=7.0)), {("rate_under_floor", "Contoso CTV Preroll")}


@first
def missing_floor() -> Pair:
    return audit(Shop(floor=None).serve()), {("no_floor", "Contoso CTV Preroll")}


@first
def floor_does_nothing() -> Pair:
    return audit(Shop(floor=2.0).serve()), {("floor_well_below_clearing", "Contoso CTV Preroll")}


@first
def floor_holds_fill_down() -> Pair:
    return audit(Shop(floor=11.5)), {("floor_above_clearing", "Contoso CTV Preroll")}


@first
def date_of_the_last_floor_change() -> Pair:
    s = Shop().serve()
    s.w.change("SupplyTag", s.st, "Changed Rpm floor", n=-12)
    got = s.w.call("ss_floor_audit")["supply_tags"][0]["last_floor_change"] or ""
    return got[:10], s.w.day(-12).isoformat()


@first
def simulate_a_floor() -> Pair:
    s = Shop().serve()
    r = s.w.call("floor_simulate", new_floor=10.0, ad_unit=str(s.st))
    return (r["current_floor"]["amount"], r["current"]["ecpm"]["amount"]), (8.0, 12.0)


# =============================================================================== scorecard, pods, errors, map


@first
def scorecard_clean() -> Pair:
    r = Shop().serve().w.call("ss_demand_scorecard", start_date="last_7_days")
    return [c["partner"] for c in r["scorecard"] if c["flags"]], []


@first
def scorecard_flags_timeouts() -> Pair:
    r = Shop().serve(timeouts=0.3).w.call("ss_demand_scorecard", start_date="last_7_days")
    return [c["partner"] for c in r["scorecard"] if c["flags"]], ["Fabrikam"]


@first
def scorecard_figures() -> Pair:
    r = (
        Shop()
        .serve(fill=0.5, ecpm=10.0, bid=0.8)
        .w.call("ss_demand_scorecard", start_date="yesterday")
    )
    c = next(c for c in r["scorecard"] if c["partner"] == "Fabrikam")
    return (c["revenue"]["amount"], c["demand_requests"], c["fill_rate"], c["bid_rate"], c["ecpm"]["amount"]), (400.0, 80_000, 0.5, 0.8, 10.0)  # fmt: skip


def pods(**pod: float) -> dict[str, Any]:
    w = SS()
    st = w.supply(
        "Contoso Midroll",
        w.publisher("Contoso"),
        5.0,
        pod={"id": 55, "max_duration": 120, "ad_slots": []},
    )
    w.traffic(st, 100_000, **{"pod_time_requested": 12e6, "pod_time_filled": 9e6, "pod_slot_requests": 400_000, "pod_slots_returned": 360_000, **pod})  # fmt: skip
    w.serve(w.demand("A", [(st, 1, 1)]), st, 400_000, fill=0.8)
    w.router("Contoso Router", [st])
    return w.call("ss_pod_performance", start_date="last_7_days")


@first
def pod_figures() -> Pair:
    c = pods()["supply_tags"][0]
    return (c["pod_time_fill_rate"], c["slot_fill_rate"], c["returned_rate"]), (
        0.75,
        near(0.8),
        0.9,
    )


@first
def pod_with_few_ads() -> Pair:
    c = pods(pod_time_filled=4e6, pod_slots_returned=160_000)["supply_tags"][0]
    return "few ads returned" in c.get("diagnosis", ""), True


@first
def pod_ads_that_do_not_render() -> Pair:
    c = pods(pod_time_filled=4e6, pod_slots_returned=390_000)["supply_tags"][0]
    return "did not render" in c.get("diagnosis", ""), True


@first
def router_totals() -> Pair:
    return [(r["supply_router"], r["supply_tags"]) for r in pods()["routers"]], [
        ("Contoso Router", ["Contoso Midroll"])
    ]


@first
def error_codes_have_meanings() -> Pair:
    r = (
        Shop()
        .serve(errors={1615: 0.1, 1611: 0.05})
        .w.call("ss_vast_errors", start_date="last_7_days")
    )
    t = next(t for t in r["demand_tags"] if t["demand_tag"] == "Adatum CTV")
    m = [c["meaning"].lower() for c in t["top_codes"]]
    return ("floor" in m[0], "timeout" in m[1] or "timed out" in m[1]), (True, True)


@first
def rising_errors() -> Pair:
    s = Shop().serve(errors={402: 0.02}, span=(-30, -7)).serve(errors={402: 0.2}, span=(-6, 0))
    r = s.w.call("ss_vast_errors", start_date="last_7_days")
    return "Adatum CTV error rate rose to 20.0% from 2.0%" in r["verdict"], True


@first
def errors_for_an_unknown_tag() -> Pair:
    try:
        return Shop().w.call("ss_vast_errors", demand_tag="Nobody")["verdict"], "refused"
    except ConnectorError as e:
        return ("refused" if "Nobody" in str(e) else str(e)), "refused"


@first
def map_with_a_paused_tag() -> Pair:
    s = Shop(active=False)
    r = s.w.call("ss_supply_demand_map")
    return r["issues"], ["Contoso CTV Preroll: Adatum CTV is paused but still in the waterfall"]


@first
def map_keeps_tier_zero() -> Pair:
    s = Shop(tier=0).serve()
    row = s.w.call("ss_supply_demand_map")["waterfalls"][0]["demand"]
    return next(d["tier"] for d in row if d["demand_tag"] == "Adatum CTV"), 0


# =============================================================================== reports


@first
def report_rates_sent_as_percents() -> Pair:
    """Older responses give 0.9 for 0.9%, not for 90%."""
    s = Shop(SS(percents=True)).serve(fill=0.009)
    r = s.w.call(
        "ss_report",
        dimensions=["demand_tag_id"],
        metrics=["impressions", "fill_rate"],
        interval="cumulative",
    )
    return {x["demand_tag_name"]: x["fill_rate"] for x in r["rows"]}["Adatum CTV"], near(
        0.009, 1e-6
    )


@first
def report_by_app_for_two_days() -> Pair:
    s = Shop()
    r = s.w.call("ss_report", dimensions=["app_bundle"], metrics=["usable_requests"], start_date=s.w.day(-1).isoformat(), end_date=s.w.day(0).isoformat())  # fmt: skip
    return sorted(x["date"][:10] for x in r["rows"]), [
        s.w.day(-1).isoformat(),
        s.w.day(0).isoformat(),
    ]


@first
def device_rows_are_added_up() -> Pair:
    """Game consoles, media players and connected TVs are all CTV."""
    s = Shop()
    s.w.supply_facts.clear()
    for d in (4, 5, 7):
        s.w.traffic(s.st, 1_000, device=d)
    r = s.w.call("run_report", dimensions=["device"], start_date="yesterday")
    return [(x["device"], x["requests"]) for x in r["rows"]], [("ctv", 3_000)]


@first
def filter_by_demand_counts_demand_requests() -> Pair:
    r = (
        Shop()
        .serve(5_000)
        .w.call(
            "run_report",
            dimensions=["date"],
            filters={"demand": ["Adatum CTV"]},
            start_date="yesterday",
        )
    )
    return r["rows"][0].get("requests"), 5_000


@first
def lower_case_country_filter() -> Pair:
    s = Shop()
    r = s.w.call(
        "run_report", dimensions=["country"], filters={"country": ["us"]}, start_date="yesterday"
    )
    return [x["requests"] for x in r["rows"]], [100_000]


@first
def big_report_is_read_to_the_end() -> Pair:
    s = Shop()
    for i in range(60):
        s.w.traffic(s.w.supply(f"Tag {i}", s.pub, 5.0), 100, span=(0, 0))
    r = s.w.call("run_report", dimensions=["ad_unit"], start_date="yesterday", limit=100)
    return len(r["rows"]), 61


# =============================================================================== shared tools


def drop(**kw: Any) -> tuple[Shop, dict[str, Any]]:
    s = Shop()
    s.serve(ecpm=14, span=(-40, -1)).serve(**{"ecpm": 14, "span": (0, 0), **kw})
    s.w.serve(s.peers[0], s.st, 80_000, fill=0.3, span=(-40, -31))
    s.w.traffic(s.st, 100_000, span=(-40, -31))
    return s, s.w.call("diagnose_revenue_drop")


@first
def revenue_drop_on_live() -> Pair:
    _, r = drop(fill=0.02)
    return (
        r["is_anomaly"],
        {w["value"] for w in r["where"]} & {"Fabrikam", "Adatum CTV"} != set(),
    ), (True, True)


@first
def revenue_drop_names_the_change() -> Pair:
    s = Shop()
    s.serve(ecpm=14, span=(-30, -1)).serve(ecpm=14, fill=0.02, span=(0, 0))
    s.w.change("DemandTag", s.dt, "Changed Rate", n=0, hour=0)
    r = s.w.call("diagnose_revenue_drop")
    return "Adatum CTV" in r["verdict"].split("Most likely cause:")[-1], True


@first
def todays_changes_are_listed() -> Pair:
    s = Shop()
    s.w.change("DemandTag", s.dt, "Changed Rate", n=1, hour=9)
    r = s.w.call("change_history", start_date="yesterday", end_date="today")
    return [(e["entity_id"], e["entity_name"]) for e in r["changes"]], [(str(s.dt), "Adatum CTV")]


@first
def pod_change_names_the_supply_tag() -> Pair:
    """A pod has its own id in the change log."""
    s = Shop()
    s.w.raw("supply_tags", s.st)["pod"] = {"id": 55, "max_duration": 120}
    s.w.change("Pod", 55, "Changed Max duration")
    r = s.w.call("change_history", start_date="last_7_days")
    return [(e["entity_id"], e["entity_name"]) for e in r["changes"]], [
        (str(s.st), "Contoso CTV Preroll")
    ]


@first
def summary_on_live() -> Pair:
    r = Shop().serve(ecpm=10, fill=0.5).w.call("revenue_summary")
    text = r["verdict"]
    return ("976.00 USD" in text, "Fill 88.0%" in text), (True, True)


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str) -> None:
    got, want = FIRST[name]()
    assert got == want


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str) -> None:
    got, want = HELD_BACK[name]()
    assert got == want


NEEDS = {
    "action": "pause", "query": "Adatum", "current_ecpm": 2.0, "new_ecpm": 2.4, "current_fill": 0.7, "new_floor": 9.0,
    "report": "Date,Placement,Impressions,Revenue\n2026-12-20,Adatum CTV,1000,12.00\n",
}  # fmt: skip


@pytest.mark.parametrize(
    "tool",
    [
        t.name
        for t in all_tools(PRODUCT, SS().runtime())
        if t.name not in ("refresh_impact", "floor_test_review") and not t.write
    ],
)
def test_every_tool_answers_on_live_springserve(tool: str) -> None:
    s = Shop().serve()
    fn = next(t.fn for t in all_tools(PRODUCT, s.w.runtime()) if t.name == tool)
    args = {
        k: {**NEEDS, "tag": str(s.dt), "demand_tag_id": str(s.dt)}[k]
        for k, p in inspect.signature(fn).parameters.items()
        if p.default is p.empty
    }
    assert fn(**args)["verdict"]
