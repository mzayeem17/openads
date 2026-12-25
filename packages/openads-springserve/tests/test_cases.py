"""Known answers for the SpringServe tools, on a pretend server that follows SpringServe's public documentation.

Each case plants a situation in ``ss_world.SS`` and returns ``(what the tool said, the right answer)``. ``FIRST`` was
written before the code was changed; ``HELD_BACK`` was written afterwards and is the fresh check.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from openads_core.cache import ReportCache
from openads_core.connectors.base import ConnectorError
from openads_core.model import ReportQuery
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


# =============================================================================== held back: written after the fixes


def refused(fn: Callable[[], Any], *words: str) -> Pair:
    try:
        fn()
    except (ConnectorError, ValueError) as e:
        return [w for w in words if w.lower() not in str(e).lower()], []
    return "answered", []


@held
def h_healthy_tag_in_tier_two() -> Pair:
    """Most requests pass tier 1 unsold, so a tier-2 tag that sees nearly all of them is fine."""
    return Shop(tier=2, reach=75_000).serve().causes(), []


@held
def h_healthy_direct_tag() -> Pair:
    s = Shop(goal=2_000_000, start=-19, end=20, rate=14.0).serve(
        100_000, fill=0.52, ecpm=14.0, span=(-19, 0)
    )
    p = s.doctor()["pacing"]
    return (s.causes(), p["will_finish"], p["flight"]["days_left"]), ([], True, 20)


@held
def h_needed_per_day() -> Pair:
    s = Shop(goal=900_000, start=-9, end=9).serve(50_000, fill=0.6, span=(-9, 0))
    p = s.doctor()["pacing"]
    return (
        p["delivered_impressions"],
        p["needed_daily_impressions"],
        p["projected_impressions"],
    ), (300_000, near(66_667, 1), 570_000)


@held
def h_goal_already_reached() -> Pair:
    s = Shop(goal=300_000, start=-9, end=9).serve(100_000, fill=0.4, span=(-9, 0))
    return s.doctor()["pacing"]["will_finish"], True


@held
def h_daily_budget_is_not_a_goal() -> Pair:
    s = Shop(start=-9, end=10)
    s.w.raw("demand_tags", s.dt)["budgets"] = [s.w.budget(5_000, period="day")]
    return s.serve(span=(-9, 0)).doctor()["pacing"], None


@held
def h_revenue_budget_is_not_an_impression_goal() -> Pair:
    s = Shop(start=-9, end=10)
    s.w.raw("demand_tags", s.dt)["budgets"] = [s.w.budget(5_000, metric="revenue")]
    return s.serve(span=(-9, 0)).doctor()["pacing"], None


@held
def h_all_supply_paused() -> Pair:
    s = Shop()
    s.w.raw("supply_tags", s.st)["active"] = False
    return s.causes()[0], "supply_not_active"


@held
def h_one_of_two_supply_tags_paused() -> Pair:
    s = Shop()
    off = s.w.supply(
        "Contoso Old",
        s.pub,
        5.0,
        active=False,
        demand_tag_priorities=[{"demand_tag_id": s.dt, "tier": 1, "priority": 1}],
    )
    assert off
    return s.serve().causes(), []


@held
def h_campaign_starts_later() -> Pair:
    s = Shop(start=-5, end=30)
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday", start=4, end=40)
    return s.causes()[0], "not_started"


@held
def h_campaign_without_a_rate_keeps_the_tag_rate() -> Pair:
    s = Shop(rate=20.0, floor=15.0).serve()
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday")
    return s.causes(), []


@held
def h_flight_ends_today() -> Pair:
    return "flight_over" in Shop(start=-20, end=1).serve(span=(-20, 0)).causes(), False


@held
def h_flight_ended_in_another_time_zone() -> Pair:
    """23:59 in Berlin is still the same day there, though UTC and New York differ."""
    s = Shop(SS("Europe/Berlin"), start=-20, end=1).serve(span=(-20, 0))
    return "flight_over" in s.causes(), False


@held
def h_priority_counts_on_a_vpaid_supply_tag() -> Pair:
    s = Shop()
    s.w.raw("supply_tags", s.st)["js_vpaid_enabled"] = True
    return s.serve().doctor()["waterfall"][0]["tags_ahead"], 2


@held
def h_timeouts_below_the_line() -> Pair:
    return Shop().serve(timeouts=0.04).causes(), []


@held
def h_two_problems_at_once() -> Pair:
    return set(Shop(floor=13.0).serve(timeouts=0.25).causes()), {"timeouts", "rate_under_floor"}


@held
def h_paused_comes_before_timeouts() -> Pair:
    return Shop(active=False).serve(timeouts=0.3).causes()[0], "not_active"


@held
def h_media_file_error_fix() -> Pair:
    top = Shop().serve(errors={403: 0.3}).doctor()["causes"][0]
    return (top["cause"], top["evidence"]["top_codes"][0]["code"]), ("vast_errors", "403")


@held
def h_floor_in_another_currency_is_not_compared() -> Pair:
    s = Shop(floor=13.0)
    s.w.raw("supply_tags", s.st)["rate_currency"] = "GBP"
    s.w.raw("demand_tags", s.dt)["rate_currency"] = "USD"
    return s.serve().causes(), []


@held
def h_find_by_part_of_a_name() -> Pair:
    return Shop().serve().doctor(tag="adatum")["demand_tag"], "Adatum CTV"


@held
def h_unknown_tag_is_refused() -> Pair:
    return refused(lambda: Shop().doctor(tag="Litware"), "Litware")


@held
def h_other_countries_do_not_mix() -> Pair:
    s = Shop()
    s.serve(40_000, fill=0.5, country="US").serve(40_000, fill=0.1, country="GB")
    r = s.w.call(
        "run_report",
        dimensions=["country"],
        filters={"demand": ["Adatum CTV"]},
        start_date="yesterday",
    )
    return {x["country"]: x["impressions"] for x in r["rows"]}, {"US": 20_000, "GB": 4_000}


@held
def h_supply_paused() -> Pair:
    s = Shop().serve()
    s.w.raw("supply_tags", s.st)["active"] = False
    return s.doctor(tag=s.st)["causes"][0]["cause"], "not_active"


@held
def h_supply_blocked_calls_do_not_lower_fill() -> Pair:
    s = Shop().serve()
    s.w.supply_facts.clear()
    s.w.traffic(s.st, 100_000, blocked=0.8)
    return s.doctor(tag=s.st)["fill_rate"], near(0.8)


@held
def h_supply_without_pods_has_no_pod_fill() -> Pair:
    s = Shop().serve()
    return s.doctor(tag=s.st)["pod_slot_fill"], None


# ------------------------------------------------------------------------------- launch QA


@held
def h_qa_three_clean_tags() -> Pair:
    r = Shop().w.call("ss_qa_tags")
    return (r["passed"], r["failed"]), (3, 0)


@held
def h_qa_timestamp_is_a_cachebuster() -> Pair:
    return Shop(vast_endpoint_url=URL.replace("CACHEBUSTER", "TIMESTAMP")).issues(), set()


@held
def h_qa_no_url() -> Pair:
    return "vast_endpoint_url" in Shop(vast_endpoint_url=None).issues(), True


@held
def h_qa_rate_equal_to_the_floor() -> Pair:
    return Shop(rate=8.0).issues(), set()


@held
def h_qa_timeout_at_three_seconds_and_one() -> Pair:
    return Shop(timeout=3_001).issues(), {"timeout_ms"}


@held
def h_qa_dates_the_wrong_way_round() -> Pair:
    return "start_date" in Shop(start=9, end=4).issues(), True


@held
def h_qa_ends_today_is_fine() -> Pair:
    return "end_date" in Shop(start=-3, end=1).issues(), False


@held
def h_qa_unknown_campaign() -> Pair:
    return refused(lambda: Shop().w.call("ss_qa_tags", campaign="Litware Spring"), "Litware Spring")


@held
def h_qa_same_name_twice_uses_the_id() -> Pair:
    s = Shop()
    twin = s.w.demand("Adatum CTV", [(s.st, 1, 4)], rate=5.0)
    return (s.issues(), {i["check"] for i in s.qa(twin)["issues"]}), (set(), {"rate"})


@held
def h_naming_ignores_the_added_id() -> Pair:
    s = Shop()
    s.w.demand("Adatum CTV", [(s.st, 1, 4)])
    return s.issues(naming_pattern=r"^Adatum CTV$"), set()


@held
def h_io_semicolons() -> Pair:
    s = booked()
    text = order(Start=s.w.day(2), End=s.w.day(20)).replace("\t", ";")
    r = s.w.call("ss_qa_tags", io=text)
    return (r["not_trafficked"], [i for t in r["tags"] for i in t["issues"]]), ([], [])


@held
def h_io_by_tag_id() -> Pair:
    s = booked()
    r = s.w.call("ss_qa_tags", io=f"Tag ID,Impressions\n{s.dt},450000\n")
    return [i["check"] for t in r["tags"] for i in t["issues"]], ["goal_impressions"]


@held
def h_io_goal_in_a_daily_budget() -> Pair:
    """The order books 500,000 in total; the tag only has a daily cap, so the goal is missing."""
    s = booked(goal=None)
    s.w.raw("demand_tags", s.dt)["budgets"] = [s.w.budget(500_000, period="day")]
    return "goal_impressions" in io_diffs(s), True


@held
def h_io_dates_from_the_campaign() -> Pair:
    s = booked(start=None, end=None)
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday", start=2, end=20)
    return io_diffs(s), {}


@held
def h_io_countries_from_the_campaign() -> Pair:
    s = booked(country_targeting="All", country_codes=[])
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday", countries=["US"])
    return io_diffs(s), {}


@held
def h_io_block_list() -> Pair:
    """Blocking the US is the opposite of targeting it."""
    return io_diffs(booked(country_targeting="Black List")), {"geo": "all except US"}


@held
def h_io_everywhere() -> Pair:
    return io_diffs(booked(country_targeting="All", country_codes=[]), Geo="Worldwide"), {}


@held
def h_io_rate_with_a_currency_word() -> Pair:
    return io_diffs(booked(), CPM="USD 12.00"), {}


@held
def h_io_two_tags_with_the_booked_name() -> Pair:
    s = booked()
    twin = s.w.demand("Adatum CTV", [(s.st, 1, 4)])
    r = s.w.call("ss_qa_tags", io=order(Start=s.w.day(2), End=s.w.day(20)))
    return [str(s.dt) in x and str(twin) in x for x in r["not_trafficked"]], [True]


# ------------------------------------------------------------------------------- floors


@held
def h_audit_stopped_supply_is_left_out() -> Pair:
    s = Shop(floor=None).serve()
    s.w.raw("supply_tags", s.st)["active"] = False
    return audit(s), set()


@held
def h_audit_stopped_demand_is_left_out() -> Pair:
    return audit(Shop(rate=7.0, active=False)), set()


@held
def h_audit_counts_the_floors() -> Pair:
    s = Shop().serve()
    s.w.supply("Contoso Two", s.pub, None)
    return s.w.call("ss_floor_audit")["verdict"].startswith("1 of 2"), True


@held
def h_rate_change_on_supply_is_not_a_floor_change() -> Pair:
    """A supply tag's rate is what the publisher is paid."""
    s = Shop().serve()
    s.w.change("SupplyTag", s.st, "Changed Rate", n=-3)
    return s.w.call("ss_floor_audit")["supply_tags"][0]["last_floor_change"], None


@held
def h_floor_test_from_the_change_log() -> Pair:
    s = Shop()
    s.serve(ecpm=12, span=(-30, -11)).serve(ecpm=14, span=(-10, 0))
    s.w.change("SupplyTag", s.st, "Changed Rpm floor", n=-10, hour=0)
    r = s.w.call("floor_test_review", ad_unit=str(s.st))
    return r["changed_on"], s.w.day(-10).isoformat()


@held
def h_floor_landscape_current_floor() -> Pair:
    s = Shop().serve()
    return s.w.call("floor_landscape", ad_unit=str(s.st))["current_floor"]["amount"], 8.0


# ------------------------------------------------------------------------------- scorecard, pods, errors, map


@held
def h_scorecard_by_tag() -> Pair:
    r = (
        Shop()
        .serve(errors={402: 0.4})
        .w.call("ss_demand_scorecard", level="demand_tag", start_date="last_7_days")
    )
    return [c["demand_tag"] for c in r["scorecard"] if c["flags"]], ["Adatum CTV"]


@held
def h_scorecard_fill_fell() -> Pair:
    s = Shop().serve(fill=0.4, span=(-30, -7)).serve(fill=0.2, span=(-6, 0))
    r = s.w.call("ss_demand_scorecard", start_date="last_7_days")
    return [(c["partner"], c["revenue_change"]) for c in r["scorecard"] if c["flags"]], [
        ("Fabrikam", near(-0.5))
    ]


@held
def h_scorecard_small_wobble_is_fine() -> Pair:
    s = Shop().serve(fill=0.4, span=(-30, -7)).serve(fill=0.36, span=(-6, 0))
    r = s.w.call("ss_demand_scorecard", start_date="last_7_days")
    return [c["partner"] for c in r["scorecard"] if c["flags"]], []


@held
def h_win_rate_is_wins_over_bids() -> Pair:
    r = Shop().serve(fill=0.3, bid=0.63).w.call("ss_demand_scorecard", start_date="yesterday")
    return next(c["win_rate"] for c in r["scorecard"] if c["partner"] == "Fabrikam"), near(0.5)


@held
def h_scorecard_leaves_out_a_silent_partner() -> Pair:
    r = Shop().w.call("ss_demand_scorecard", start_date="yesterday")
    return sorted(c["partner"] for c in r["scorecard"]), ["Partner One", "Partner Two"]


@held
def h_healthy_pods() -> Pair:
    return "diagnosis" in pods()["supply_tags"][0], False


@held
def h_no_pods_at_all() -> Pair:
    r = Shop().serve().w.call("ss_pod_performance", start_date="last_7_days")
    return r["supply_tags"], []


@held
def h_errors_of_one_tag() -> Pair:
    s = Shop().serve(errors={402: 0.05})
    s.w.serve(s.peers[0], s.st, 10_000, errors={303: 0.5})
    r = s.w.call("ss_vast_errors", demand_tag=str(s.dt), start_date="last_7_days")
    return [(t["demand_tag"], [c["code"] for c in t["top_codes"]]) for t in r["demand_tags"]], [
        ("Adatum CTV", ["402"])
    ]


@held
def h_steady_errors_are_not_a_rise() -> Pair:
    r = Shop().serve(errors={402: 0.03}).w.call("ss_vast_errors", start_date="last_7_days")
    return "no tag rose" in r["verdict"], True


@held
def h_wrapper_timeout_code() -> Pair:
    r = Shop().serve(errors={1612: 0.1}).w.call("ss_vast_errors", start_date="last_7_days")
    t = next(t for t in r["demand_tags"] if t["demand_tag"] == "Adatum CTV")
    return "timed out" in t["top_codes"][0]["meaning"], True


@held
def h_map_clean() -> Pair:
    return Shop().serve().w.call("ss_supply_demand_map")["issues"], []


@held
def h_map_orders_by_tier() -> Pair:
    s = Shop(tier=0).serve()
    row = s.w.call("ss_supply_demand_map")["waterfalls"][0]["demand"]
    return [d["demand_tag"] for d in row], ["Adatum CTV", "Peer One", "Peer Two"]


@held
def h_map_empty_waterfall() -> Pair:
    s = Shop().serve()
    s.w.supply("Contoso Empty", s.pub, 5.0)
    return any("Contoso Empty" in i for i in s.w.call("ss_supply_demand_map")["issues"]), True


# ------------------------------------------------------------------------------- reports and the connector


@held
def h_two_accounts_share_a_cache_not_answers() -> Pair:
    a, b = Shop(), Shop()
    b.w.traffic(b.st, 50_000)
    cache = ReportCache()
    q = ReportQuery(
        start_date=a.w.day(0), end_date=a.w.day(0), dimensions=[], timezone="America/New_York"
    )
    one, two = (
        a.w.connector(cache, "one@example.com").report(q),
        b.w.connector(cache, "two@example.com").report(q),
    )
    return (one.rows[0].requests, two.rows[0].requests), (100_000, 150_000)


@held
def h_percent_and_fraction_accounts_agree() -> Pair:
    got = []
    for percents in (True, False):
        s = Shop(SS(percents=percents)).serve(fill=0.31)
        r = s.w.call(
            "ss_report",
            dimensions=["demand_tag_id"],
            metrics=["fill_rate", "bid_rate"],
            interval="cumulative",
        )
        got.append([(x["fill_rate"], x["bid_rate"]) for x in r["rows"]])
    return [x for row in got[0] for x in row], [near(x, 1e-6) for row in got[1] for x in row]


@held
def h_rpm_is_revenue_per_thousand_impressions() -> Pair:
    r = (
        Shop()
        .serve(ecpm=11.0)
        .w.call(
            "ss_report", dimensions=["demand_tag_id"], metrics=["rpm", "cpm"], interval="cumulative"
        )
    )
    x = next(x for x in r["rows"] if x["demand_tag_name"] == "Adatum CTV")
    return (x["rpm"], x["cpm"]), (near(11.0), near(2.0))


@held
def h_hours_of_one_day() -> Pair:
    s = Shop()
    s.w.supply_facts.clear()
    s.w.traffic(s.st, 2_000, hours=range(8, 10))
    r = s.w.call("run_report", dimensions=["hour"], start_date="yesterday", end_date="yesterday")
    return [(int(x["hour"]), x["requests"]) for x in r["rows"] if x.get("requests")], [
        (8, 1_000),
        (9, 1_000),
    ]


@held
def h_filter_by_publisher() -> Pair:
    s = Shop()
    other = s.w.supply("Northwind CTV", s.w.publisher("Northwind"), 5.0)
    s.w.traffic(other, 7_000)
    r = s.w.call(
        "run_report",
        dimensions=["ad_unit"],
        filters={"site": ["northwind"]},
        start_date="yesterday",
    )
    return [(x["ad_unit"], x["requests"]) for x in r["rows"]], [("Northwind CTV", 7_000)]


@held
def h_unknown_name_in_a_filter_is_refused() -> Pair:
    s = Shop()
    return refused(
        lambda: s.w.call(
            "run_report",
            dimensions=["date"],
            filters={"demand": ["Litware"]},
            start_date="yesterday",
        ),
        "Litware",
    )


@held
def h_report_over_many_pages() -> Pair:
    s = Shop(SS(page_rows=7)).serve()
    with pytest.MonkeyPatch.context() as mp:  # the documented page is 20,000 rows
        mp.setattr("openads_springserve.connector.PAGE_ROWS", 7)
        r = s.w.call(
            "run_report",
            dimensions=["date"],
            start_date=s.w.day(-19).isoformat(),
            end_date=s.w.day(0).isoformat(),
            limit=100,
        )
    return (len(r["rows"]), sum(x["requests"] for x in r["rows"])), (20, 2_000_000)


@held
def h_slow_report_is_waited_for() -> Pair:
    s = Shop()
    s.w.polls_needed = 6
    return s.w.call("run_report", dimensions=["date"], start_date="yesterday")["rows"][0][
        "requests"
    ], 100_000


@held
def h_login_expires_halfway() -> Pair:
    s = Shop()
    c = s.w.connector()
    c.entities()
    s.w.t += 7_300
    q = ReportQuery(start_date=s.w.day(0), end_date=s.w.day(0), dimensions=[], timezone=s.w.tz)
    return c.report(q).rows[0].requests, 100_000


@held
def h_twenty_reports_stay_under_the_limit() -> Pair:
    s = Shop()
    c = s.w.connector()
    for n in range(-19, 1):
        c.report(
            ReportQuery(start_date=s.w.day(n), end_date=s.w.day(n), dimensions=[], timezone=s.w.tz)
        )
    calls = [t for t, _, p, _ in s.w.requests if p.endswith("/report")]
    return max(sum(1 for u in calls if t - 60 < u <= t) for t in calls) <= 10, True


@held
def h_changes_by_type_keep_their_names() -> Pair:
    """A demand tag and a campaign can have the same id."""
    s = Shop()
    s.w.objects["campaigns"].append(
        {**s.w.raw("campaigns", s.w.campaign("Adatum Holiday")), "id": s.dt}
    )
    s.w.change("DemandTag", s.dt, "Changed Timeout", n=0)
    return s.w.call("change_history", start_date="last_7_days")["changes"][0][
        "entity_name"
    ], "Adatum CTV"


@held
def h_changes_outside_the_dates_are_left_out() -> Pair:
    s = Shop()
    for n in (-20, -3, 1):
        s.w.change("DemandTag", s.dt, f"Changed Rate {n}", n=n, hour=5)
    r = s.w.call(
        "change_history", start_date=s.w.day(-5).isoformat(), end_date=s.w.day(0).isoformat()
    )
    return [e["new_value"] for e in r["changes"]], ["Changed Rate -3"]


@held
def h_no_drop_on_a_steady_account() -> Pair:
    s = Shop().serve(span=(-45, 0))
    s.w.traffic(s.st, 100_000, span=(-45, -31))
    for p in s.peers:
        s.w.serve(p, s.st, 80_000, fill=0.3, span=(-45, -31))
    return s.w.call("diagnose_revenue_drop")["is_anomaly"], False


@held
def h_drop_from_one_publisher() -> Pair:
    w = SS()
    for name, last in (("Contoso", 100_000), ("Northwind", 10_000)):
        st = w.supply(f"{name} CTV", w.publisher(name), 5.0)
        dt = w.demand(f"{name} Deal", [(st, 1, 1)], partner="Fabrikam")
        for n, span in ((100_000, (-45, -1)), (last, (0, 0))):
            w.traffic(st, n, span=span)
            w.serve(dt, st, n, span=span)
    r = w.call("diagnose_revenue_drop")
    return (r["is_anomaly"], "Northwind" in r["where"][0]["value"]), (True, True)


# =============================================================================== second fresh set


def one(rows: list[dict[str, Any]], key: str, name: str) -> dict[str, Any]:
    return next(r for r in rows if r[key] == name)


@held
def k_two_supply_tags_add_up() -> Pair:
    s = Shop().serve(20_000, fill=0.5)
    two = s.w.supply(
        "Contoso Two",
        s.pub,
        5.0,
        demand_tag_priorities=[{"demand_tag_id": s.dt, "tier": 1, "priority": 1}],
    )
    s.w.traffic(two, 100_000)
    s.w.serve(s.dt, two, 80_000, fill=0.25)
    p = s.doctor()["performance"]
    return (p["requests"], p["impressions"], p["fill_rate"]), (700_000, 210_000, 0.3)


@held
def k_window_of_three_days() -> Pair:
    return Shop().serve(10_000, fill=0.5).doctor(days=3)["performance"]["impressions"], 15_000


@held
def k_below_the_floor_on_one_supply_tag_only() -> Pair:
    s = Shop(rate=9.0).serve(ecpm=9.0)
    two = s.w.supply(
        "Contoso Premium",
        s.pub,
        10.0,
        demand_tag_priorities=[{"demand_tag_id": s.dt, "tier": 1, "priority": 1}],
    )
    s.w.traffic(two, 100_000)
    top = next(c for c in s.doctor()["causes"] if c["cause"] == "rate_under_floor")
    return ("Contoso Premium" in top["finding"], "Contoso CTV Preroll" in top["finding"]), (
        True,
        False,
    )


@held
def k_far_down_the_waterfall() -> Pair:
    s = Shop(tier=5).serve(2_000)
    top = s.doctor()["causes"][0]
    return (top["cause"], s.doctor()["waterfall"][0]["tags_ahead"]), ("waterfall_position", 2)


@held
def k_alone_in_the_waterfall() -> Pair:
    w = SS()
    st = w.supply("Contoso Solo", w.publisher("Contoso"), 5.0)
    w.traffic(st, 100_000)
    dt = w.demand("Adatum", [(st, 1, 1)])
    w.serve(dt, st, 95_000)
    return [c["cause"] for c in w.call("ss_delivery_doctor", tag=str(dt))["causes"]], []


@held
def k_goal_and_flight_not_begun() -> Pair:
    s = Shop(goal=100_000, start=5, end=9)
    p = s.doctor()["pacing"]
    return (p["delivered_impressions"], p["share_of_flight_gone"]), (0, 0)


@held
def k_one_day_flight() -> Pair:
    s = Shop(goal=10_000, start=1, end=1)
    p = s.doctor()["pacing"]
    return (p["flight"]["days_left"], p["needed_daily_impressions"]), (1, 10_000)


@held
def k_flight_without_an_end_has_no_pace() -> Pair:
    return Shop(goal=100_000, start=-5).serve(span=(-5, 0)).doctor()["pacing"], None


@held
def k_last_day_and_far_behind() -> Pair:
    s = Shop(goal=1_000_000, start=-8, end=1).serve(20_000, fill=0.5, span=(-8, 0))
    p = s.doctor()["pacing"]
    return (p["delivered_impressions"], p["will_finish"], p["needed_daily_impressions"]), (
        90_000,
        False,
        910_000,
    )


@held
def k_older_budget_fields() -> Pair:
    """The demand tag page also shows the budget on the tag itself."""
    s = Shop(
        start=-9,
        end=10,
        budget_metric="impressions",
        budget_period="lifetime",
        budget_value=400_000,
    )
    return s.serve(span=(-9, 0)).doctor()["pacing"]["goal_impressions"], 400_000


@held
def k_tokyo_account() -> Pair:
    s = Shop(SS("Asia/Tokyo"), goal=100_000, start=-4, end=5).serve(5_000, fill=1.0, span=(-4, 0))
    f = s.doctor()["pacing"]
    return (f["flight"]["start"], f["flight"]["end"], f["delivered_impressions"]), (
        s.w.day(-4).isoformat(),
        s.w.day(5).isoformat(),
        25_000,
    )


@held
def k_http_error_code() -> Pair:
    top = Shop().serve(errors={1606: 0.3}).doctor()["causes"][0]
    return "http error" in top["finding"].lower(), True


@held
def k_few_errors_are_normal() -> Pair:
    return Shop().serve(errors={402: 0.01}).causes(), []


@held
def k_lower_bids_but_enough() -> Pair:
    return Shop().serve(bid=0.5, fill=0.35).causes(), []


@held
def k_id_beats_name() -> Pair:
    """A tag named after another tag's id."""
    s = Shop().serve()
    s.w.demand(str(s.dt), [(s.st, 1, 5)])
    return s.doctor()["demand_tag"], "Adatum CTV"


@held
def k_name_in_capitals() -> Pair:
    return Shop().serve().doctor(tag="ADATUM CTV")["demand_tag_id"].isdigit(), True


@held
def k_part_of_two_names_is_refused() -> Pair:
    s = Shop()
    return refused(lambda: s.doctor(tag="Peer"), "2 objects", "Peer One", "Peer Two")


@held
def k_empty_name_is_refused() -> Pair:
    s = Shop()
    return refused(lambda: s.w.call("ss_delivery_doctor", tag="  "))


@held
def k_supply_without_traffic() -> Pair:
    w = SS()
    st = w.supply("Contoso Quiet", w.publisher("Contoso"), 5.0)
    w.demand("Adatum", [(st, 1, 1)])
    r = w.call("ss_delivery_doctor", tag=str(st))
    return (r["fill_rate"], bool(r["verdict"])), (None, True)


@held
def k_supply_slow_partner() -> Pair:
    s = Shop().serve(timeouts=0.4)
    top = s.doctor(tag=s.st)["causes"][0]
    return (top["cause"], "40.0% time out" in top["finding"]), ("slow_or_failing_demand", True)


# ------------------------------------------------------------------------------- launch QA


@held
def k_qa_missing_app_macros_on_a_ctv_name() -> Pair:
    return Shop(
        vast_endpoint_url="https://a.example/v?cb={{CACHEBUSTER}}&w={{WIDTH}}&h={{HEIGHT}}"
    ).issues(), {"vast_endpoint_url"}


@held
def k_qa_desktop_needs_no_app_macros() -> Pair:
    w = SS()
    st = w.supply("Contoso Web", w.publisher("Contoso"), 5.0)
    dt = w.demand(
        "Adatum",
        [(st, 1, 1)],
        vast_endpoint_url="https://a.example/v?cb={{CACHEBUSTER}}&w={{WIDTH}}&h={{HEIGHT}}",
    )
    return w.call("ss_qa_tags", demand_tags=[str(dt)])["tags"][0]["issues"], []


@held
def k_qa_two_faults() -> Pair:
    return Shop(active=False, rate=3.0).issues(), {"status", "rate"}


@held
def k_qa_campaign_ended() -> Pair:
    s = Shop(end=30)
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday", start=-30, end=-4)
    return "end_date" in s.issues(), True


@held
def k_qa_campaign_rate_under_the_floor() -> Pair:
    s = Shop(rate=20.0)
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday", rate=4.0)
    return s.issues(), {"rate"}


@held
def k_qa_floor_zero_text() -> Pair:
    s = Shop(rate=0.5)
    s.w.raw("supply_tags", s.st)["rpm_floor"] = "0.0"
    return s.issues(), set()


@held
def k_qa_unknown_tag() -> Pair:
    s = Shop()
    return refused(lambda: s.w.call("ss_qa_tags", demand_tags=["Litware"]), "Litware")


@held
def k_qa_counts() -> Pair:
    s = Shop(rate=2.0)
    s.w.demand("Old", [(s.st, 2, 1)], active=False)
    r = s.w.call("ss_qa_tags")
    return (r["passed"], r["failed"]), (2, 1)  # only active tags unless asked


@held
def k_io_two_lines_one_wrong() -> Pair:
    s = booked()
    s.w.demand("Adatum Midroll", [(s.st, 1, 5)], goal=90_000, start=2, end=20, rate=12.0)
    a, b = s.w.day(2), s.w.day(20)
    text = f"Name,Start,End,Impressions,CPM\nAdatum CTV,{a},{b},500000,12\nAdatum Midroll,{a},{b},100000,12\n"
    r = s.w.call("ss_qa_tags", io=text)
    return {t["demand_tag"]: [i["check"] for i in t["issues"] if "io" in i.get("evidence", {})] for t in r["tags"]}, {
        "Adatum CTV": [], "Adatum Midroll": ["goal_impressions"]}  # fmt: skip


@held
def k_io_name_in_another_case() -> Pair:
    return io_diffs(booked(), **{"Line name": "ADATUM  ctv"}), {}


@held
def k_io_dash_style() -> Pair:
    s = Shop(
        goal=500_000,
        start=2,
        end=20,
        name="Adatum – CTV",
        country_targeting="White List",
        country_codes=["US"],
    )
    return io_diffs(s, **{"Line name": "Adatum - CTV"}), {}


@held
def k_io_tiny_rate_difference() -> Pair:
    return io_diffs(booked(rate=12.05)), {"cpm": "12.05"}


@held
def k_io_start_a_day_early() -> Pair:
    s = booked(start=1)
    return io_diffs(s), {"start_date": s.w.day(1).isoformat()}


@held
def k_io_supply_tags() -> Pair:
    s = booked()
    r = s.w.call("ss_qa_tags", io=f"Tag ID,Supply\n{s.dt},Contoso CTV Midroll\n")
    return [i["check"] for i in r["tags"][0]["issues"]], ["supply_tags"]


@held
def k_io_supply_tags_match() -> Pair:
    s = booked()
    return s.w.call("ss_qa_tags", io=f"Tag ID,Supply\n{s.dt},Contoso CTV Preroll\n")["tags"][0][
        "issues"
    ], []


@held
def k_io_unreadable_date() -> Pair:
    s = booked()
    return refused(lambda: s.w.call("ss_qa_tags", io=order(Start="soon", End=s.w.day(20))), "soon")


@held
def k_io_without_a_name_column() -> Pair:
    return refused(
        lambda: Shop().w.call("ss_qa_tags", io="Impressions,CPM\n1000,3\n"), "name", "demand_tag_id"
    )


# ------------------------------------------------------------------------------- floors


@held
def k_audit_two_faults_on_two_tags() -> Pair:
    s = Shop(rate=7.0).serve(ecpm=7.0)
    two = s.w.supply("Contoso Open", s.pub, None)
    s.w.traffic(two, 50_000)
    s.w.serve(s.w.demand("Litware", [(two, 1, 1)]), two, 40_000)
    return audit(s), {("rate_under_floor", "Contoso CTV Preroll"), ("no_floor", "Contoso Open")}


@held
def k_audit_rate_equal_to_the_floor() -> Pair:
    return audit(Shop(rate=8.0).serve(ecpm=8.0)), set()


@held
def k_audit_floor_changed_twice() -> Pair:
    s = Shop().serve()
    for n in (-20, -4):
        s.w.change("SupplyTag", s.st, "Changed Rpm floor", n=n)
    return s.w.call("ss_floor_audit")["supply_tags"][0]["last_floor_change"][:10], s.w.day(
        -4
    ).isoformat()


@held
def k_simulate_zero_floor() -> Pair:
    s = Shop().serve()
    r = s.w.call("floor_simulate", new_floor=0.0, ad_unit=str(s.st))
    return r["revenue_change"]["amount"] <= 0 or r["impressions_gained"] > 0, True


@held
def k_landscape_counts_all_impressions() -> Pair:
    """Two peers at 24,000 a day and the tag at 32,000, for 14 days."""
    s = Shop().serve()
    r = s.w.call("floor_simulate", new_floor=9.0, ad_unit=str(s.st))
    return r["current"]["impressions"], 14 * 80_000


# ------------------------------------------------------------------------------- scorecard, pods, errors, map


@held
def k_scorecard_new_partner() -> Pair:
    r = Shop().serve(span=(-6, 0)).w.call("ss_demand_scorecard", start_date="last_7_days")
    c = one(r["scorecard"], "partner", "Fabrikam")
    return (c["revenue_change"], c["flags"]), (None, [])


@held
def k_scorecard_adds_a_partners_tags() -> Pair:
    s = Shop().serve(10_000, fill=0.5, ecpm=10)
    s.w.serve(s.w.demand("Adatum Two", [(s.st, 1, 6)]), s.st, 30_000, fill=0.1, ecpm=20)
    c = one(
        s.w.call("ss_demand_scorecard", start_date="yesterday")["scorecard"], "partner", "Fabrikam"
    )
    return (c["impressions"], c["fill_rate"], c["revenue"]["amount"]), (8_000, 0.2, 110.0)


@held
def k_scorecard_bad_level() -> Pair:
    return refused(lambda: Shop().w.call("ss_demand_scorecard", level="publisher"), "level")


@held
def k_scorecard_errors_went_up() -> Pair:
    s = Shop().serve(errors={402: 0.01}, span=(-30, -7)).serve(errors={402: 0.09}, span=(-6, 0))
    r = s.w.call("ss_demand_scorecard", start_date="last_7_days")
    return [c["partner"] for c in r["scorecard"] if c["flags"]], ["Fabrikam"]


@held
def k_two_pod_tags_in_one_router() -> Pair:
    w = SS()
    pub = w.publisher("Contoso")
    ids = [
        w.supply(n, pub, 5.0, pod={"id": 60 + i, "max_duration": 90})
        for i, n in enumerate(("Mid A", "Mid B"))
    ]
    dt = w.demand("A", [(i, 1, 1) for i in ids])
    for sid, slots in zip(ids, (100_000, 300_000), strict=True):
        w.traffic(
            sid,
            50_000,
            pod_time_requested=slots * 30,
            pod_time_filled=slots * 15,
            pod_slot_requests=slots,
            pod_slots_returned=slots * 0.6,
        )
        w.serve(dt, sid, slots, fill=0.5)
    w.router("R", ids)
    r = w.call("ss_pod_performance", start_date="last_7_days")["routers"][0]
    return (r["slot_fill_rate"], r["returned_rate"], r["pod_time_fill_rate"]), (near(0.5), 0.6, 0.5)


@held
def k_error_spike_in_a_new_code() -> Pair:
    s = (
        Shop()
        .serve(errors={303: 0.01}, span=(-30, -7))
        .serve(errors={303: 0.01, 1601: 0.2}, span=(-6, 0))
    )
    t = one(
        s.w.call("ss_vast_errors", start_date="last_7_days")["demand_tags"],
        "demand_tag",
        "Adatum CTV",
    )
    return t["top_codes"][0]["code"], "1601"


@held
def k_lost_auction_is_not_a_fault() -> Pair:
    r = Shop().serve(errors={1633: 0.2}).w.call("ss_vast_errors", start_date="last_7_days")
    t = one(r["demand_tags"], "demand_tag", "Adatum CTV")
    return "lost on price" in t["top_codes"][0]["meaning"], True


@held
def k_no_errors_anywhere() -> Pair:
    return bool(Shop().w.call("ss_vast_errors", start_date="last_7_days")["verdict"]), True


@held
def k_map_deleted_tag() -> Pair:
    s = Shop().serve()
    s.w.raw("supply_tags", s.st)["demand_tag_priorities"].append(
        {"demand_tag_id": 99, "tier": 2, "priority": 1}
    )
    return s.w.call("ss_supply_demand_map")["issues"], [
        "Contoso CTV Preroll: demand tag 99 no longer exists"
    ]


@held
def k_map_orphan() -> Pair:
    s = Shop().serve()
    s.w.demand("Orphan")
    return any("Orphan" in i for i in s.w.call("ss_supply_demand_map")["issues"]), True


@held
def k_map_one_tag() -> Pair:
    s = Shop().serve()
    s.w.supply("Northwind CTV", s.pub)
    r = s.w.call("ss_supply_demand_map", supply_tag="northwind")
    return [w["supply_tag"] for w in r["waterfalls"]], ["Northwind CTV"]


# ------------------------------------------------------------------------------- reports


@held
def k_report_by_campaign() -> Pair:
    s = Shop()
    s.w.raw("demand_tags", s.dt)["campaign_id"] = s.w.campaign("Adatum Holiday")
    s.serve(10_000, fill=0.5)
    r = s.w.call("run_report", dimensions=["order"], start_date="yesterday")
    return {x["order"]: x["impressions"] for x in r["rows"]}.get("Adatum Holiday"), 5_000


@held
def k_report_by_device_and_country() -> Pair:
    s = Shop()
    s.w.supply_facts.clear()
    s.w.traffic(s.st, 1_000, device=2, country="GB")
    s.w.traffic(s.st, 3_000, device=7, country="GB")
    r = s.w.call("run_report", dimensions=["device", "country"], start_date="yesterday")
    return sorted(x["requests"] for x in r["rows"] if x.get("requests")), [1_000, 3_000]


@held
def k_filter_by_two_countries() -> Pair:
    s = Shop()
    for c, n in (("GB", 500), ("FR", 700), ("DE", 900)):
        s.w.traffic(s.st, n, country=c)
    r = s.w.call(
        "run_report",
        dimensions=["country"],
        filters={"country": ["GB", "FR"]},
        start_date="yesterday",
    )
    return {x["country"]: x["requests"] for x in r["rows"]}, {"GB": 500, "FR": 700}


@held
def k_same_name_supply_tags_stay_apart() -> Pair:
    s = Shop()
    twin = s.w.supply("Contoso CTV Preroll", s.pub, 5.0)
    s.w.traffic(twin, 3_000)
    r = s.w.call("run_report", dimensions=["ad_unit"], start_date="yesterday")
    return sorted(x["requests"] for x in r["rows"]), [3_000, 100_000]


@held
def k_native_report_by_day() -> Pair:
    s = Shop()
    r = s.w.call(
        "ss_report",
        dimensions=["supply_tag_id"],
        metrics=["usable_requests"],
        start_date=s.w.day(-2).isoformat(),
        end_date=s.w.day(0).isoformat(),
    )
    return [(x["date"][:10], x["usable_requests"]) for x in r["rows"]], [
        (s.w.day(n).isoformat(), 100_000) for n in (-2, -1, 0)
    ]


@held
def k_domain_report_too_far_back() -> Pair:
    s = Shop()
    ask = {
        "dimensions": ["app_bundle"],
        "metrics": ["usable_requests"],
        "start_date": s.w.day(-20).isoformat(),
        "end_date": s.w.day(0).isoformat(),
    }
    return refused(lambda: s.w.call("ss_report", **ask), "Last 7 Days")


@held
def k_wrong_password() -> Pair:
    s = Shop()
    s.w.password = "changed"
    return refused(lambda: s.w.connector().entities(), "login failed", "401")


@held
def k_server_down() -> Pair:
    s = Shop()
    c = s.w.connector()
    c.entities()
    s.w.fail = [httpx.Response(500, text="oops")] * 4
    q = ReportQuery(start_date=s.w.day(0), end_date=s.w.day(0), dimensions=[], timezone=s.w.tz)
    return refused(lambda: c.report(q), "SpringServe", "500")


@held
def k_line_drops_once() -> Pair:
    """A dropped connection is an error in plain words, not a crash."""
    s = Shop()
    s.w.fail = [httpx.ConnectError("gone")]
    return refused(lambda: s.w.connector().entities(), "SpringServe", "ConnectError")


@held
def k_told_to_wait_until_a_date() -> Pair:
    s = Shop()
    c = s.w.connector()
    c.entities()
    s.w.fail = [httpx.Response(429, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"})]
    q = ReportQuery(start_date=s.w.day(0), end_date=s.w.day(0), dimensions=[], timezone=s.w.tz)
    return c.report(q).rows[0].requests, 100_000


@held
def k_page_instead_of_json() -> Pair:
    s = Shop()
    s.w.fail = [httpx.Response(200, text="<html>maintenance</html>")]
    return refused(lambda: s.w.connector().entities(), "JSON")


@held
def k_bridge_blames_price() -> Pair:
    s = Shop().serve(ecpm=20, span=(-30, -7)).serve(ecpm=10, span=(-6, 0))
    r = s.w.call("revenue_bridge", start_date="last_7_days")
    return "main driver eCPM" in r["verdict"], True


@held
def k_created_tag_in_the_log() -> Pair:
    s = Shop()
    s.w.change("DemandTag", s.dt, "Created", n=-1, action="created")
    e = s.w.call("change_history", start_date="last_7_days")["changes"][0]
    return (e["action"], e["entity_id"]), ("create", str(s.dt))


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
