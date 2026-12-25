"""Known answers for the buy-side tools, on exports laid out the way DV360 and Google Ads write them.

Each case builds a report with one planted fact and returns ``(what the tool said, the right answer)``. ``FIRST`` was
written before the code was changed; ``HELD_BACK`` was written afterwards and is the fresh check.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from adstxt_manager.check import Context
from openads_core.cache import ReportCache
from openads_core.guard import WriteGuard
from openads_core.runtime import Runtime
from openads_core.tools import all_tools

from openads_buyside.product import PRODUCT
from openads_buyside.spo import ALIASES, audit
from openads_buyside.tables import read_table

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


def call(name: str, *args: Any, **kw: Any) -> dict[str, Any]:
    guard = WriteGuard(
        enabled=False, secret=b"k" * 32, audit_path=Path(tempfile.gettempdir()) / "x"
    )
    rt = Runtime(connectors=[], guard=guard, cache=ReportCache())
    return {s.name: s.fn for s in all_tools(PRODUCT, rt)}[name](*args, **kw)


def refused(name: str, *args: Any, **kw: Any) -> str:
    try:
        call(name, *args, **kw)
    except ValueError as exc:
        return str(exc)
    return "answered"


def csv(header: str, *rows: Any, sep: str = ",") -> str:
    lines = [header] + [sep.join(str(c) for c in r) if isinstance(r, tuple) else r for r in rows]
    return "\n".join(lines) + "\n"


# How a DV360 file ends: a row of sums with the dimensions left blank, an empty line, then what was asked for.
def footer(sums: str, days: str = "2026/12/01 - 2026/12/14") -> str:
    return f"{sums}\n\nReport Time:,2026/12/15 06:12 GMT\nDate Range:,{days}\nGroup By:,Date\nGroup By:,Line Item\nMRC Accredited Metrics,Active View metrics are accredited\nReporting numbers from the previous month are finalized on the first of each month,\n"  # fmt: skip


D0 = date(2026, 12, 1)


def daily(n: int, *cells: Any, start: date = D0, fmt: str = "%Y-%m-%d", sep: str = ",") -> str:
    return "\n".join(
        sep.join([(start + timedelta(i)).strftime(fmt), *map(str, cells)]) for i in range(n)
    )


# ======================================================================================= pacing

LINE = "Date,Line Item,Impressions,Spend"
FLIGHT = "Line Item,Budget,Start Date,End Date"


def pace(report: str, plan: str | None = None, line: str = "Line A", **kw: Any) -> dict[str, Any]:
    out = call("dsp_pacing", report, plan=plan, **kw)
    return next((e for e in out["lines"] if e["line"] == line), {"status": "missing"})


def spent(per_day: Any, n: int = 10, **kw: Any) -> str:
    return csv(LINE, daily(n, "Line A", 1000, per_day, **kw))


PLAN_2000 = csv(FLIGHT, "Line A,2000,2026-12-01,2026-12-20")


@first
def on_pace() -> Pair:
    e = pace(spent(100), PLAN_2000)
    return (e["status"], e["pace"], e["days_left"], e["delivered"]["amount"]), (
        "on pace",
        1.0,
        10,
        1000,
    )


@first
def plan_headed_as_the_help_text_says() -> Pair:
    return pace(spent(100), PLAN_2000.replace("Line Item", "Line"))["status"], "on pace"


@first
def under_pacing() -> Pair:
    e = pace(spent(60), PLAN_2000)
    return (e["status"], e["projected_share_of_goal"], e["needed_per_day"]["amount"]), (
        "under-pacing",
        0.6,
        140,
    )


@first
def over_pacing_runs_out() -> Pair:
    e = pace(spent(160), PLAN_2000)  # 400 left at 160 a day: gone on the third day
    return (e["status"], e["runs_out_on"]), ("over-pacing", "2026-12-13")


@first
def stopped_line() -> Pair:
    return pace(csv(LINE, daily(3, "Line A", 1000, 100), daily(10, "Line B", 1, 1)), PLAN_2000)[
        "status"
    ], "not delivering"


@first
def planned_line_that_never_ran() -> Pair:
    plan = csv(FLIGHT, "Line A,2000,2026-12-01,2026-12-20", "Line B,900,2026-12-01,2026-12-20")
    return pace(spent(100), plan, line="Line B")["status"], "not delivering"


@first
def planned_line_that_starts_later() -> Pair:
    plan = csv(FLIGHT, "Line A,2000,2026-12-01,2026-12-20", "Line B,900,2027-01-01,2027-01-20")
    return pace(spent(100), plan, line="Line B")["status"], "not started"


@first
def plan_name_in_other_case() -> Pair:
    return pace(spent(100), csv(FLIGHT, "LINE A ,2000,2026-12-01,2026-12-20"))["status"], "on pace"


@first
def plan_dates_day_first() -> Pair:
    e = pace(spent(100), csv(FLIGHT, "Line A,2000,01/12/2026,20/12/2026"))
    return (e["status"], e["flight"]), ("on pace", {"start": "2026-12-01", "end": "2026-12-20"})


@first
def report_dates_day_first_without_a_day_over_twelve() -> Pair:
    e = pace(spent(100, fmt="%d/%m/%Y"), PLAN_2000)
    return (e["status"], e["delivered"]["amount"]), ("on pace", 1000)


@first
def report_dates_month_first() -> Pair:
    return pace(spent(100, n=14, fmt="%m/%d/%Y"), PLAN_2000)["delivered"]["amount"], 1400


@first
def european_numbers() -> Pair:
    report = csv(LINE.replace(",", ";"), daily(10, "Line A", "12.500", "1.100,50", sep=";"))
    e = pace(report, csv(FLIGHT, "Line A,22010,2026-12-01,2026-12-20"))
    return (e["status"], e["delivered"]["amount"]), ("on pace", 11005)


@first
def european_impression_goal() -> Pair:
    report = csv(
        "Date;Line Item;Impressions;Spend", daily(10, "Line A", "12.500", "1.100,50", sep=";")
    )
    e = pace(
        report,
        csv("Line Item,Impression Goal,Start Date,End Date", "Line A,250000,2026-12-01,2026-12-20"),
    )
    return (e["status"], e["delivered"]), ("on pace", 125_000)


@first
def dv360_file_with_footer() -> Pair:
    head = "Date,Line Item,Line Item ID,Impressions,Media Cost (Advertiser Currency)"
    out = call(
        "dsp_pacing",
        csv(head, daily(10, "Line A", 1, 1000, 100, fmt="%Y/%m/%d")) + footer(",,,10000,1000"),
        plan=PLAN_2000,
    )
    return ([e["line"] for e in out["lines"]], out["lines"][0]["delivered"]["amount"]), (
        ["Line A"],
        1000,
    )


@first
def dv360_budget_columns() -> Pair:
    head = "Date,Line Item,Line Item Budget,Budget Segment Start Date,Budget Segment End Date,Impressions,Media Cost (Advertiser Currency)"
    e = pace(csv(head, daily(10, "Line A", 2000, "2026/12/01", "2026/12/20", 1000, 100)))
    return (e["status"], e.get("goal", {}).get("amount")), ("on pace", 2000)


@first
def euro_symbol_sets_the_currency() -> Pair:
    return pace(csv(LINE, daily(10, "Line A", 1000, "€100.00")), PLAN_2000)["delivered"], {
        "amount": 1000,
        "currency": "EUR",
    }


@first
def currency_column_sets_the_currency() -> Pair:
    report = csv(
        "Date,Line Item,Currency,Impressions,Media Cost (Advertiser Currency)",
        daily(10, "Line A", "GBP", 1000, 100),
    )
    return pace(report, PLAN_2000)["delivered"]["currency"], "GBP"


@first
def currency_in_the_header() -> Pair:
    return pace(
        csv("Date,Line Item,Impressions,Spend (AUD)", daily(10, "Line A", 1000, 100)), PLAN_2000
    )["delivered"]["currency"], "AUD"


@first
def money_goal_without_a_spend_column() -> Pair:
    e = pace(csv("Date,Line Item,Impressions", daily(10, "Line A", 1000)), PLAN_2000)
    return e["status"], "no goal"  # spend is unknown, so "not delivering" would be false


@first
def rows_split_by_exchange_add_up() -> Pair:
    head = "Date,Line Item,Exchange,Impressions,Spend"
    return pace(
        csv(head, daily(10, "Line A", "X", 500, 60), daily(10, "Line A", "Y", 500, 40)), PLAN_2000
    )["pace"], 1.0


@first
def ended_flight() -> Pair:
    e = pace(spent(100), csv(FLIGHT, "Line A,2000,2026-11-20,2026-12-05"))
    return e["status"], "ended"


@first
def healthy_report_verdict() -> Pair:
    out = call("dsp_pacing", spent(100), plan=PLAN_2000)
    return out["verdict"].startswith("All 1 line(s) with a goal are on pace"), True


# ======================================================================================= trends

FUNNEL = "Date,Exchange,Bid Requests,Bids,Impressions,Spend"


def two_weeks(before: tuple[Any, ...], now: tuple[Any, ...], name: str = "ssp-one.example") -> str:
    return daily(7, name, *before) + "\n" + daily(7, name, *now, start=D0 + timedelta(7))


GOOD = (100_000, 20_000, 5_000, 20)


def flags(before: tuple[Any, ...], now: tuple[Any, ...], header: str = FUNNEL) -> list[str]:
    r = call("dsp_trends", csv(header, two_weeks(before, now)))["rows"][0]
    return sorted(
        f.split(":")[0].split("%")[0].rstrip("0123456789").rstrip("+- ") for f in r["flags"]
    )


@first
def steady_exchange() -> Pair:
    return flags(GOOD, GOOD), []


@first
def dearer_exchange() -> Pair:
    return flags(GOOD, (100_000, 20_000, 5_000, 26)), ["CPM up"]


@first
def losing_more_bids() -> Pair:
    return flags(GOOD, (100_000, 20_000, 3_500, 14)), ["win rate down"]


@first
def bidding_less() -> Pair:
    return flags(GOOD, (100_000, 14_000, 3_500, 14)), ["bid rate down"]


@first
def spend_fell() -> Pair:
    return flags(GOOD, (50_000, 10_000, 2_500, 10)), ["spend down"]


@first
def exchange_stopped() -> Pair:
    return flags(GOOD, (0, 0, 0, 0)), ["stopped"]


@first
def trend_figures() -> Pair:
    r = call("dsp_trends", csv(FUNNEL, two_weeks(GOOD, (100_000, 25_000, 5_000, 22))))["rows"][0]
    return (r["win_rate"], r["bid_rate"], r["cpm"]["amount"], r["change_vs_prior"]["cpm"]), (
        0.2,
        0.25,
        near(4.4),
        near(0.1),
    )


@first
def one_week_cannot_show_a_trend() -> Pair:
    v = call("dsp_trends", csv(FUNNEL, daily(7, "ssp-one.example", *GOOD)))["verdict"]
    return v.startswith("No exchange moved out of range"), False


@first
def dv360_funnel_names() -> Pair:
    head = "Date,Exchange,Targeted Impressions,Bid Responses,Impressions,Media Cost (Advertiser Currency)"
    r = call("dsp_trends", csv(head, two_weeks(GOOD, GOOD)) + footer(",,1400000,280000,70000,280"))[
        "rows"
    ]
    return [(x["exchange"], x["win_rate"], x["bid_rate"]) for x in r], [
        ("ssp-one.example", 0.25, 0.2)
    ]


@first
def dated_total_row_is_not_an_exchange() -> Pair:
    r = call(
        "dsp_trends",
        csv(FUNNEL, two_weeks(GOOD, GOOD), "2026-12-14,Total,1400000,280000,70000,280"),
    )["rows"]
    return [x["exchange"] for x in r], ["ssp-one.example"]


# =================================================================================== deals in the DSP

DEAL = "Date,Inventory Source,Inventory Source Type,Bid Requests,Bids,Impressions,Spend"


def stage(before: tuple[Any, ...], now: tuple[Any, ...], kind: str = "Private Auction", header: str = DEAL, name: str = "Deal 1") -> list[str]:  # fmt: skip
    rows = (
        daily(7, name, kind, *before) + "\n" + daily(7, name, kind, *now, start=D0 + timedelta(7))
    )
    return [d["stage"] for d in call("dsp_deal_check", csv(header, rows))["deals"]]


@first
def deal_spending() -> Pair:
    return stage(GOOD, GOOD), ["spending"]


@first
def deal_without_requests() -> Pair:
    return stage((0, 0, 0, 0), (0, 0, 0, 0)), ["no bid requests"]


@first
def deal_not_bid_on() -> Pair:
    return stage(GOOD, (100_000, 0, 0, 0)), ["not bidding"]


@first
def deal_never_won() -> Pair:
    return stage(GOOD, (100_000, 20_000, 0, 0)), ["bidding, not winning"]


@first
def deal_rarely_won() -> Pair:
    return stage((100_000, 20_000, 600, 3), (100_000, 20_000, 600, 3)), ["low win rate"]


@first
def deal_dropping() -> Pair:
    return stage(GOOD, (100_000, 20_000, 2_000, 8)), ["dropping"]


@first
def open_auction_is_not_a_deal() -> Pair:
    return stage(GOOD, GOOD, kind="Open Auction", name="Exchange X"), []


@first
def dv360_unknown_source_is_not_a_deal() -> Pair:
    head = "Date,Inventory Source,Bid Requests,Bids,Impressions,Spend"
    rows = (
        daily(14, "Unknown or Unpermissioned Inventory Source", 5, 0, 0, 0)
        + "\n"
        + daily(14, "Deal 1", *GOOD)
    )
    return [d["deal"] for d in call("dsp_deal_check", csv(head, rows))["deals"]], ["Deal 1"]


# ============================================================================ the deal from both sides

PUB = "Deal ID,Deal Name,Bid Requests,Bids,Impressions,Revenue,Floor"
BUY = "Deal ID,Deal Name,Bid Requests,Bids,Impressions,Spend,Average Bid CPM"


def deal(pub: str, buy: str, ph: str = PUB, bh: str = BUY, **kw: Any) -> dict[str, Any]:
    return call("deal_debug", csv(ph, pub), csv(bh, buy), **kw)["deals"][0]


@first
def sides_agree() -> Pair:
    return deal("D-1,A,100000,9000,5000,50,8", "D-1,A,98000,9000,4900,50,12")["lost_at"], "nothing"


@first
def id_case_and_spaces_do_not_matter() -> Pair:
    return deal("d-1 ,A,100000,9000,5000,50,8", " D-1,A,98000,9000,4900,50,12")[
        "lost_at"
    ], "nothing"


@first
def nothing_sent() -> Pair:
    return deal("D-1,A,0,0,0,0,8", "D-1,A,0,0,0,0,0")["lost_at"], "publisher: no requests sent"


@first
def nothing_arrives() -> Pair:
    return deal("D-1,A,100000,0,0,0,8", "D-1,A,0,0,0,0,0")[
        "lost_at"
    ], "between the sides: requests not arriving"


@first
def buyer_never_bids() -> Pair:
    return deal("D-1,A,100000,0,0,0,8", "D-1,A,99000,0,0,0,0")["lost_at"], "buyer: not bidding"


@first
def bids_do_not_reach_the_publisher() -> Pair:
    return deal("D-1,A,100000,0,0,0,8", "D-1,A,99000,9000,0,0,12")[
        "lost_at"
    ], "between the sides: bids not arriving"


@first
def bid_under_the_floor() -> Pair:
    return deal("D-1,A,100000,9000,0,0,8", "D-1,A,99000,9000,0,0,6.5")[
        "lost_at"
    ], "auction: floor above bid"


@first
def creative_blocked() -> Pair:
    return deal(
        "D-1,A,100000,9000,0,0,8,8500", "D-1,A,99000,9000,0,0,12", ph=PUB + ",Creative Blocked"
    )["lost_at"], "publisher: creative blocked"


@first
def good_bids_that_do_not_win() -> Pair:
    return deal("D-1,A,100000,9000,0,0,8", "D-1,A,99000,9000,0,0,12")[
        "lost_at"
    ], "auction: bids not winning"


@first
def count_gap_is_stated_correctly() -> Pair:
    d = deal("D-1,A,100000,9000,5000,50,8", "D-1,A,98000,9000,4000,50,12")
    return (d["lost_at"], "20.0% more" in d["cause"]), (
        "counting: impressions differ",
        False,
    )  # 25% more, or 20% fewer


@first
def gap_inside_ten_percent() -> Pair:
    return deal("D-1,A,100000,9000,5000,50,8", "D-1,A,98000,9000,4600,50,12")["lost_at"], "nothing"


@first
def padded_id_is_a_mismatch() -> Pair:
    return deal("ACME-0042,A,100000,0,0,0,8", "ACME-42,A,0,0,0,0,0")["lost_at"], "deal ID"


@first
def neighbouring_ids_are_two_deals() -> Pair:
    out = call(
        "deal_debug",
        csv(PUB, "D-10001,Contoso CTV,9,0,0,0,8"),
        csv(BUY, "D-10002,Northwind Video,9,0,0,0,0"),
    )
    return len(out["deals"]), 2


@first
def dv360_buyer_file() -> Pair:
    # DV360's own number for the deal comes first; the seller's number is the "(External)" one
    head = "Inventory Source,Inventory Source ID,Inventory Source ID (External),Targeted Impressions,Bid Responses,Impressions,Media Cost (Advertiser Currency)"
    out = call(
        "deal_debug",
        csv(PUB, "D-1,A,100000,9000,5000,50,8"),
        csv(head, "A,778899,D-1,98000,9000,4900,50") + footer(",,,98000,9000,4900,50"),
    )
    return [(d["deal_id"], d["lost_at"]) for d in out["deals"]], [("D-1", "nothing")]


# ================================================================================ Google Ads search terms

TERMS = "Search term,Added/Excluded,Campaign,Clicks,Impr.,Cost,Conversions"


def terms(*rows: str, header: str = TERMS, **kw: Any) -> dict[str, Any]:
    kw.setdefault("target_cpa", 50)
    return call("google_ads_search_term_waste", csv(header, *rows), **kw)


def wasted(out: dict[str, Any]) -> list[str]:
    return sorted(t["term"] for t in out["wasted_terms"])


def negatives(out: dict[str, Any]) -> set[str]:
    return {n["negative"] for n in out["negative_keywords"]}


@first
def google_ads_file() -> Pair:
    text = 'Search terms report\n"December 1, 2026 - December 14, 2026"\n' + csv(
        TERMS,
        "trail shoes,None,Brand,100,2000,80.00,4.00",
        "shoe glue,None,Brand,60,900,75.00,0.00",
        'Total: Search terms, --, --,160,"2,900",155.00,4.00',
        'Total: Account, --, --,900,"9,900",955.00,24.00',
    )
    out = call("google_ads_search_term_waste", text, target_cpa=50)
    return (out["totals"]["cost"]["amount"], out["totals"]["conversions"], wasted(out)), (
        155,
        4,
        ["shoe glue"],
    )


@first
def term_below_the_target_is_not_waste() -> Pair:
    return wasted(terms("trail shoes,None,A,100,2000,80,4", "shoe glue,None,A,20,900,40,0")), []


@first
def default_target_is_the_average() -> Pair:
    out = terms(
        "trail shoes,None,A,100,2000,80,4", "shoe glue,None,A,20,900,40,0", target_cpa=None
    )  # 120 / 4 = 30
    return wasted(out), ["shoe glue"]


@first
def terms_add_up_across_campaigns() -> Pair:
    return wasted(terms("shoe glue,None,A,20,900,30,0", "Shoe Glue,None,B,20,900,30,0")), [
        "shoe glue"
    ]


@first
def excluded_in_one_campaign_only() -> Pair:
    return wasted(terms("shoe glue,Excluded,A,20,900,60,0", "shoe glue,None,B,20,900,90,0")), [
        "shoe glue"
    ]


@first
def already_excluded_is_left_out() -> Pair:
    return wasted(terms("shoe glue,Excluded,A,20,900,90,0", "trail shoes,None,A,100,2000,80,4")), []


@first
def brand_is_protected() -> Pair:
    return wasted(terms("adatum returns,None,A,20,900,90,0", brand_terms="Adatum")), []


@first
def brand_inside_another_word_is_not_the_brand() -> Pair:
    return wasted(terms("canada shoes,None,A,20,900,90,0", brand_terms="ada")), ["canada shoes"]


@first
def phrase_negative_is_a_real_phrase() -> Pair:
    out = terms(
        "glue for shoes,None,A,20,900,60,0",
        "best glue for shoes,None,A,20,900,60,0",
        "glue gun,None,A,9,90,9,1",
        "red shoes,None,A,9,90,9,1",
    )
    return '"glue shoes"' in negatives(
        out
    ), False  # nobody typed "glue shoes", so it would block nothing


@first
def shared_word_becomes_the_negative() -> Pair:
    out = terms(
        "shoe glue,None,A,20,900,60,0",
        "tent glue,None,A,20,900,60,0",
        "red shoe,None,A,9,90,9,1",
        "tent,None,A,9,90,9,1",
    )
    return negatives(out), {'"glue"'}


@first
def german_words_are_kept_whole() -> Pair:
    out = terms(
        "schuhe günstig,None,A,20,900,60,0",
        "zelt günstig,None,A,20,900,60,0",
        "schuhe,None,A,9,90,9,1",
        "zelt,None,A,9,90,9,1",
    )
    return negatives(out), {'"günstig"'}


@first
def google_api_rows() -> Pair:
    rows = [
        {
            "searchTermView": {"searchTerm": "shoe glue", "status": "NONE"},
            "metrics": {"clicks": "20", "costMicros": "90000000", "conversions": 0.0},
        }
    ]
    out = call("google_ads_search_term_waste", json.dumps({"results": rows}), target_cpa=50)
    return (wasted(out), out["totals"]["wasted"]["amount"]), (["shoe glue"], 90)


@first
def google_currency_column() -> Pair:
    out = terms(
        "shoe glue,None,A,EUR,20,900,90,0",
        header="Search term,Added/Excluded,Campaign,Currency code,Clicks,Impr.,Cost,Conversions",
    )
    return out["totals"]["cost"]["currency"], "EUR"


@first
def excel_download_from_google_ads() -> Pair:
    # "Excel .csv" in Google Ads is tab-separated UTF-16
    path = Path(tempfile.mkdtemp()) / "terms.csv"
    path.write_text(
        csv(TERMS, "shoe glue,None,A,20,900,90,0").replace(",", "\t"), encoding="utf-16"
    )
    return wasted(call("google_ads_search_term_waste", str(path), target_cpa=50)), ["shoe glue"]


@first
def dear_but_converting() -> Pair:
    out = terms("trail shoes,None,A,100,2000,150,1", "shoe,None,A,100,2000,90,1")
    return (wasted(out), [t["term"] for t in out["expensive_terms"]]), ([], ["trail shoes"])


# ======================================================================================== placements

PLACES = "Placement,Placement URL,Type,Impr.,Clicks,Cost,Conversions"


def placed(*rows: str, header: str = PLACES) -> dict[str, list[str]]:
    out = call("google_ads_placement_review", csv(header, *rows))
    return {p["placement"]: p["flags"] for p in out["placements"]}


NORMAL = "acme-news.example,https://acme-news.example,Site,100000,300,90,5"


@first
def ordinary_site() -> Pair:
    return placed(NORMAL)["acme-news.example"], []


@first
def celebration_is_not_celebrity_gossip() -> Pair:
    return placed(
        NORMAL, "celebration-cakes.example,https://celebration-cakes.example,Site,9000,20,9,1"
    )["celebration-cakes.example"], []


@first
def quiz_site() -> Pair:
    return len(
        placed(NORMAL, "daily-quiz.example,https://daily-quiz.example,Site,9000,20,9,0")[
            "daily-quiz.example"
        ]
    ), 1


@first
def game_app() -> Pair:
    return len(
        placed(
            NORMAL, "Bubble Puzzle,mobileapp::2-com.contoso.bubble,Mobile application,9000,20,9,0"
        )["Bubble Puzzle"]
    ), 1


@first
def converting_game_is_not_an_exclusion() -> Pair:
    out = call(
        "google_ads_placement_review",
        csv(
            PLACES,
            NORMAL,
            "Bubble Puzzle,mobileapp::2-com.contoso.bubble,Mobile application,9000,90,9,12",
        ),
    )
    return out["exclude_candidates"], []


@first
def click_rate_too_good() -> Pair:
    return "click rate" in " ".join(
        placed(NORMAL, "tent-tips.example,https://tent-tips.example,Site,2000,200,20,0")[
            "tent-tips.example"
        ]
    ), True


# ====================================================================================== supply paths

SITES = {
    "acme-news.example": "ssp-one.example, 1001, DIRECT\nssp-two.example, pub-77, DIRECT\nssp-two.example, res-9, RESELLER\n",
    "uk.acme-news.example": "ssp-one.example, 1001, DIRECT\n",
    "northwind.example": "ssp-two.example, res-5, RESELLER\nssp-one.example, 55, RESELLER\nssp-three.example, 9, RESELLER\n",
}  # fmt: skip
SELLERS = {
    "ssp-one.example": [{"seller_id": "1001", "name": "Acme Media", "domain": "acme-news.example", "seller_type": "PUBLISHER"}, {"seller_id": "55", "name": "Tailspin", "domain": "tailspin.example", "seller_type": "INTERMEDIARY"}],
}  # fmt: skip


def answer(request: httpx.Request) -> httpx.Response:
    host = request.url.host.removeprefix("www.")
    if request.url.path == "/ads.txt" and host in SITES:
        return httpx.Response(200, text=SITES[host], headers={"content-type": "text/plain"})
    if request.url.path == "/ads.txt" and host == "down.example":
        return httpx.Response(503)
    if request.url.path == "/sellers.json" and host in SELLERS:
        return httpx.Response(200, json={"version": "1.0", "sellers": SELLERS[host]})
    return httpx.Response(404)


PATHS = "App/URL,Exchange,Seller Id,Impressions,Media Cost (Advertiser Currency)"


def supply(*rows: str, header: str = PATHS, tail: str = "", **kw: Any) -> dict[str, Any]:
    ctx = Context.create(client=httpx.Client(transport=httpx.MockTransport(answer)), cache_dir=None)
    try:
        return audit(
            read_table(csv(header, *rows) + tail, ALIASES, required=("site", "exchange")), ctx, **kw
        )
    finally:
        ctx.close()


def actions(out: dict[str, Any]) -> dict[str, tuple[str, str]]:
    return {f"{p['site']} {p.get('seller_id')}": (p["status"], p["action"]) for p in out["paths"]}


@first
def direct_kept_reseller_dropped() -> Pair:
    out = supply(
        "acme-news.example,ssp-one.example,1001,1000,5",
        "acme-news.example,ssp-two.example,res-9,1000,5",
    )
    return actions(out), {
        "acme-news.example 1001": ("direct", "keep"),
        "acme-news.example res-9": ("reseller", "drop"),
    }


@first
def seller_not_listed() -> Pair:
    return actions(supply("acme-news.example,ssp-one.example,666,1000,5")), {
        "acme-news.example 666": ("unauthorized", "drop")
    }


@first
def dv360_paths_with_footer() -> Pair:
    out = supply("acme-news.example,ssp-one.example,1001,1000,5", tail=footer(",,,1000,5"))
    return (out["totals"]["sites"], out["totals"]["paths"]), (1, 1)


@first
def country_subdomain_is_a_site() -> Pair:
    return actions(supply("uk.acme-news.example,ssp-one.example,1001,1000,5")), {
        "uk.acme-news.example 1001": ("direct", "keep")
    }


@first
def page_address_is_the_same_site() -> Pair:
    out = supply(
        "https://www.acme-news.example/a,ssp-one.example,1001,1000,5",
        "acme-news.example,ssp-one.example,1001,1000,5",
    )
    return out["totals"]["sites"], 1


@first
def resellers_only() -> Pair:
    out = supply(
        "northwind.example,ssp-two.example,res-5,1000,5",
        "northwind.example,ssp-one.example,55,1000,4",
        "northwind.example,ssp-three.example,9,1000,9",
    )
    return {k.split()[1]: v[1] for k, v in actions(out).items()}, {
        "55": "keep",
        "res-5": "keep",
        "9": "drop",
    }


@first
def app_is_left_for_review() -> Pair:
    return actions(supply("com.contoso.tv,ssp-one.example,1001,1000,5")), {
        "com.contoso.tv 1001": ("unknown", "review")
    }


@first
def site_that_is_down_is_not_judged() -> Pair:
    return actions(supply("down.example,ssp-one.example,1001,1000,5")), {
        "down.example 1001": ("unknown", "review")
    }


# ===================================================================================== held back


@held
def h_plan_in_european_form() -> Pair:
    e = pace(
        spent(100), "Line Item;Budget;Start Date;End Date\nLine A;2.000,00;01.12.2026;20.12.2026\n"
    )
    return (e["status"], e["goal"]["amount"], e["flight"]["end"]), ("on pace", 2000, "2026-12-20")


@held
def h_impression_goal_behind() -> Pair:
    e = pace(
        spent(100),
        csv("Line Item,Impression Goal,Start Date,End Date", "Line A,40000,2026-12-01,2026-12-20"),
    )
    return (e["status"], e["projected_share_of_goal"], e["needed_per_day"]), (
        "under-pacing",
        0.5,
        3000,
    )


@held
def h_goal_reached_early() -> Pair:
    return pace(spent(100), csv(FLIGHT, "Line A,1000,2026-12-01,2026-12-20"))[
        "status"
    ], "goal reached"


@held
def h_last_day_of_the_flight() -> Pair:
    e = pace(spent(100, n=20), csv(FLIGHT, "Line A,2050,2026-12-01,2026-12-20"))
    return (e["status"], e["days_left"]), ("on pace", 0)


@held
def h_insertion_order_report() -> Pair:
    report = csv(
        "Date,Insertion Order,Impressions,Revenue (Adv Currency)",
        daily(10, "IO 7", 1000, 100, fmt="%Y/%m/%d"),
    )
    return pace(
        report,
        csv("Insertion Order,Budget,Start Date,End Date", "IO 7,2000,2026-12-01,2026-12-20"),
        line="IO 7",
    )["status"], "on pace"


@held
def h_ad_group_report_in_dollars() -> Pair:
    report = csv(
        "Date,Ad Group,Impressions,Advertiser Cost (USD)",
        daily(10, "AG", 1000, "$100.00", fmt="%m/%d/%Y"),
    )
    return pace(
        report,
        csv("Ad Group,Budget,Start Date,End Date", 'AG,"$2,000.00",12/01/2026,12/20/2026'),
        line="AG",
    )["delivered"], {"amount": 1000, "currency": "USD"}


@held
def h_plan_with_title_and_total() -> Pair:
    plan = "Media plan Q4\nPrepared for Adatum\n\n" + PLAN_2000 + "Total,2000,,\n"
    return [e["line"] for e in call("dsp_pacing", spent(100), plan=plan)["lines"]], ["Line A"]


@held
def h_as_of_leaves_later_days_out() -> Pair:
    e = pace(spent(100), PLAN_2000, as_of="2026-12-05")
    return (e["delivered"]["amount"], e["pace"], e["days_left"]), (500, 1.0, 15)


@held
def h_as_of_after_the_report_is_said() -> Pair:
    notes = call("dsp_pacing", spent(100), plan=PLAN_2000, as_of="2026-12-12")["notes"]
    return any("2026-12-10" in n and "2026-12-12" in n for n in notes), True


@held
def h_indian_rupees() -> Pair:
    report = csv(LINE, daily(10, "Line A", 1000, '"₹1,00,000.00"'))
    e = pace(report, csv(FLIGHT, 'Line A,"₹20,00,000",2026-12-01,2026-12-20'))
    return (e["status"], e["delivered"]), ("on pace", {"amount": 1_000_000, "currency": "INR"})


@held
def h_currency_asked_for_wins() -> Pair:
    return pace(spent(100), PLAN_2000, currency="CAD")["delivered"]["currency"], "CAD"


@held
def h_two_currencies_are_refused() -> Pair:
    head = "Date,Line Item,Currency,Impressions,Spend"
    return "EUR, GBP" in refused(
        "dsp_pacing", csv(head, daily(5, "Line A", "EUR", 1, 1), daily(5, "Line B", "GBP", 1, 1))
    ), True


@held
def h_plan_in_another_currency_is_refused() -> Pair:
    return "different currencies" in refused(
        "dsp_pacing",
        csv(LINE, daily(10, "Line A", 1, "€1.00")),
        plan=csv(FLIGHT, "Line A,£2000,2026-12-01,2026-12-20"),
    ), True


@held
def h_credit_is_taken_off() -> Pair:
    return pace(
        csv(LINE, daily(10, "Line A", 1000, 100), "2026-12-10,Line A,0,(50.00)"), PLAN_2000
    )["delivered"]["amount"], 950


@held
def h_two_lines_one_bad() -> Pair:
    plan = csv(FLIGHT, "Line A,2000,2026-12-01,2026-12-20", "Line B,2000,2026-12-01,2026-12-20")
    v = call(
        "dsp_pacing", csv(LINE, daily(10, "Line A", 1, 100), daily(10, "Line B", 1, 20)), plan=plan
    )["verdict"]
    return v.startswith("1 of 2 line(s) are off pace. Worst: Line B"), True


@held
def h_months_written_out() -> Pair:
    return pace(spent(100, fmt="%d-%b-%Y"), csv(FLIGHT, "Line A,2000,1 Dec 2026,20 Dec 2026"))[
        "status"
    ], "on pace"


@held
def h_small_price_rise() -> Pair:
    return flags(GOOD, (100_000, 20_000, 5_000, 23.5)), []


@held
def h_two_faults_at_once() -> Pair:
    return flags(GOOD, (100_000, 20_000, 3_000, 18)), ["CPM up", "win rate down"]


@held
def h_new_exchange_is_not_a_fault() -> Pair:
    out = call(
        "dsp_trends",
        csv(
            FUNNEL,
            two_weeks(GOOD, GOOD),
            daily(7, "ssp-new.example", *GOOD, start=D0 + timedelta(7)),
        ),
    )
    return [r["flags"] for r in out["rows"]], [[], []]


@held
def h_three_day_windows() -> Pair:
    out = call("dsp_trends", csv(FUNNEL, two_weeks(GOOD, GOOD)), days=3)
    return (out["window"], out["compared_with"]), (
        {"start": "2026-12-12", "end": "2026-12-14"},
        {"start": "2026-12-09", "end": "2026-12-11"},
    )


@held
def h_no_bid_columns() -> Pair:
    r = call("dsp_trends", csv("Date,SSP,Impressions,Spend", two_weeks((5000, 20), (5000, 30))))[
        "rows"
    ][0]
    return (r["win_rate"], r["flags"]), (None, ["CPM up +50%"])


@held
def h_tab_separated_shares() -> Pair:
    text = csv(
        FUNNEL,
        two_weeks((9, 9, 9, 30), (9, 9, 9, 30), "a.example"),
        two_weeks((9, 9, 9, 10), (9, 9, 9, 10), "b.example"),
    )
    return {
        r["exchange"]: r["spend_share"] for r in call("dsp_trends", text.replace(",", "\t"))["rows"]
    }, {"a.example": 0.75, "b.example": 0.25}


@held
def h_european_trend() -> Pair:
    rows = two_weeks(
        ("100.000", "20.000", "5.000", "1.020,50"), ("100.000", "20.000", "5.000", "1.020,50")
    )
    text = (
        FUNNEL.replace(",", ";")
        + "\n"
        + "\n".join(";".join(r.split(",", 5)) for r in rows.splitlines())
    )
    r = call("dsp_trends", text)["rows"][0]
    return (r["impressions"], r["spend"]["amount"], r["win_rate"]), (35_000, near(7143.5), 0.25)


@held
def h_trend_by_deal() -> Pair:
    head = "Date,Inventory Source,Impressions,Spend"
    r = call("dsp_trends", csv(head, two_weeks((5000, 20), (0, 0), "Deal 9")), by="deal")["rows"][0]
    return (r["deal"], r["flags"]), ("Deal 9", ["stopped: spend went to zero"])


@held
def h_few_bids_are_not_judged() -> Pair:
    return stage((900, 100, 3, 1), (900, 100, 3, 1)), ["spending"]


@held
def h_guaranteed_deal_vanished_from_the_report() -> Pair:
    head = "Date,Deal Name,Deal Type,Bid Requests,Bids,Impressions,Spend"
    out = call(
        "dsp_deal_check",
        csv(
            head,
            daily(7, "PG 1", "Programmatic Guaranteed", *GOOD),
            daily(14, "PMP 2", "Preferred Deal", *GOOD),
        ),
    )
    return {d["deal"]: d["stage"] for d in out["deals"]}, {
        "PG 1": "no bid requests",
        "PMP 2": "spending",
    }


@held
def h_no_funnel_columns() -> Pair:
    out = call(
        "dsp_deal_check", csv("Date,Deal,Impressions,Spend", two_weeks((5000, 20), (0, 0), "D"))
    )
    return (
        out["deals"][0]["stage"],
        "20.00" not in out["deals"][0]["likely_cause"],
        "140.00" in out["deals"][0]["likely_cause"],
    ), ("not spending", True, True)


@held
def h_public_inventory_is_skipped() -> Pair:
    return stage((0, 0, 0, 0), (0, 0, 0, 0), kind="Public"), []


@held
def h_all_deals_healthy() -> Pair:
    out = call(
        "dsp_deal_check",
        csv(DEAL, daily(14, "Deal 1", "Private", *GOOD), daily(14, "Deal 2", "Private", *GOOD)),
    )
    return out["verdict"].startswith("All 2 deal(s) spent"), True


@held
def h_deal_drop_at_the_edge() -> Pair:
    return stage(GOOD, (100_000, 20_000, 3_000, 11)), [
        "spending"
    ]  # down 45%, under the half it takes


@held
def h_daily_rows_add_up_per_deal() -> Pair:
    out = call(
        "deal_debug",
        csv(PUB, *["D-1,A,1000,90,50,5,8"] * 5),
        csv(BUY, *["D-1,A,980,90,49,5,12"] * 5),
    )
    d = out["deals"][0]
    return (
        len(out["deals"]),
        d["publisher"]["impressions"],
        d["buyer"]["impressions"],
        d["lost_at"],
    ), (1, 250, 245, "nothing")


@held
def h_gam_deal_names() -> Pair:
    head = "Programmatic deal ID,Programmatic deal name,Deal bid requests,Deal bids,Ad Exchange impressions,Ad Exchange revenue"
    return deal("D-1,A,100000,9000,0,0", "D-1,A,0,0,0,0,0", ph=head)[
        "lost_at"
    ], "between the sides: requests not arriving"


@held
def h_under_floor_count() -> Pair:
    return deal(
        "D-1,A,100000,9000,0,0,8000",
        "D-1,A,99000,9000,0,0,",
        ph="Deal ID,Deal Name,Bid Requests,Bids,Impressions,Revenue,Bids below floor",
    )["lost_at"], "auction: floor above bid"


@held
def h_a_few_blocked_bids_are_normal() -> Pair:
    return deal(
        "D-1,A,100000,9000,5000,50,8,200",
        "D-1,A,99000,9000,4950,50,12",
        ph=PUB + ",Creative Blocked",
    )["lost_at"], "nothing"


@held
def h_seller_side_only() -> Pair:
    out = call(
        "deal_debug", csv(PUB, "D-1,A,9,0,0,0,8", "ZZ-77,B,9,0,0,0,8"), csv(BUY, "D-1,A,9,0,0,0,0")
    )
    return [(d["deal_id"], d["owner"]) for d in out["deals"] if d["lost_at"] == "deal ID"], [
        ("ZZ-77", "buyer")
    ]


@held
def h_buyer_side_only() -> Pair:
    out = call(
        "deal_debug", csv(PUB, "D-1,A,9,0,0,0,8"), csv(BUY, "D-1,A,9,0,0,0,0", "QQ-55,B,9,0,0,0,8")
    )
    return [(d["deal_id"], d["owner"]) for d in out["deals"] if d["lost_at"] == "deal ID"], [
        ("QQ-55", "publisher")
    ]


@held
def h_typed_one_letter_wrong() -> Pair:
    out = call(
        "deal_debug",
        csv(PUB, "CONTOSO-CTV-A,Contoso CTV,9,0,0,0,8"),
        csv(BUY, "CONTOSO-CTV-B,Contoso CTV,9,0,0,0,0"),
    )
    return (len(out["deals"]), out["deals"][0]["lost_at"]), (1, "deal ID")


@held
def h_sides_in_two_currencies() -> Pair:
    d = deal("D-1,A,100000,9000,0,0,€8.00", "D-1,A,99000,9000,0,0,$6.50")
    return (
        d["publisher"]["floor"]["currency"],
        d["buyer"]["avg_bid_cpm"]["currency"],
        d["lost_at"],
    ), ("EUR", "USD", "auction: bids not winning")


@held
def h_high_floor_that_still_wins() -> Pair:
    return deal("D-1,A,100000,9000,4000,50,8", "D-1,A,99000,9000,4000,50,7.5")["lost_at"], "nothing"


@held
def h_average_bid_is_weighted() -> Pair:
    out = call(
        "deal_debug",
        csv(PUB, "D-1,A,100,9,9,1,1"),
        csv(BUY, "D-1,A,100,30,5,1,10", "D-1,A,100,10,4,1,2"),
    )
    return out["deals"][0]["buyer"]["avg_bid_cpm"]["amount"], 8


@held
def h_buyer_counts_nothing() -> Pair:
    return deal("D-1,A,100000,9000,5000,50,8", "D-1,A,98000,9000,0,0,12")[
        "lost_at"
    ], "counting: impressions differ"


@held
def h_german_locale_google_export() -> Pair:
    out = call(
        "google_ads_search_term_waste",
        "Search term\tClicks\tImpr.\tCost\tConversions\nshoe glue\t20\t1.900\t1.090,50\t0,00\ntrail shoes\t9\t100\t80,00\t4,00\n",
        target_cpa=50,
    )
    return (wasted(out), out["totals"]["cost"]["amount"]), (["shoe glue"], 1170.5)


@held
def h_term_that_is_the_word_total() -> Pair:
    return wasted(terms("total,None,Gym,20,900,90,0")), ["total"]


@held
def h_other_search_terms_row() -> Pair:
    return terms(
        "shoe glue,None,A,20,900,90,0", "Total: Other search terms, --, --,500,9000,700,3"
    )["totals"]["terms"], 1


@held
def h_no_conversions_at_all() -> Pair:
    out = terms("shoe glue,None,A,20,900,90,0", "tent peg,None,A,1,9,0.50,0", target_cpa=None)
    return wasted(out), ["shoe glue"]


@held
def h_hindi_words() -> Pair:
    out = terms(
        "जूते गोंद,None,A,20,900,60,0",
        "तंबू गोंद,None,A,20,900,60,0",
        "जूते,None,A,9,90,9,1",
        "तंबू,None,A,9,90,9,1",
    )
    return negatives(out), {'"गोंद"'}


@held
def h_word_that_also_sells_is_not_blocked() -> Pair:
    out = terms(
        "glue remover,None,A,20,900,60,0",
        "glue stain,None,A,20,900,60,0",
        "strong glue,None,A,9,90,9,2",
    )
    return negatives(out), {"[glue remover]", "[glue stain]"}


@held
def h_job_seekers() -> Pair:
    # 28 spent on "jobs" is under the 50 target, but it is a word buyers do not use
    out = terms(
        "shoe jobs,None,A,9,90,14,0",
        "tent jobs,None,A,9,90,14,0",
        "shoe,None,A,9,90,9,1",
        "tent,None,A,9,90,9,1",
    )
    return negatives(out), {'"jobs"'}


@held
def h_adjacent_pair() -> Pair:
    out = terms(
        "shoe glue kit,None,A,20,900,60,0",
        "shoe glue pen,None,A,20,900,60,0",
        "red shoe,None,A,9,90,9,1",
        "glue,None,A,9,90,9,1",
    )
    return negatives(out), {'"shoe glue"'}


@held
def h_long_brand_run_together() -> Pair:
    return wasted(terms("adatumshop login,None,A,20,900,90,0", brand_terms="Adatum, Contoso")), []


@held
def h_two_word_brand() -> Pair:
    return wasted(
        terms(
            "acme media login,None,A,20,900,90,0",
            "media login,None,A,20,900,90,0",
            brand_terms="Acme Media",
        )
    ), ["media login"]


@held
def h_api_status_excluded() -> Pair:
    rows = [
        {
            "search_term_view": {"search_term": "shoe glue", "status": "EXCLUDED"},
            "metrics": {"clicks": 20, "cost_micros": 90000000},
        },
        {
            "search_term_view": {"search_term": "tent peg", "status": "NONE"},
            "metrics": {"clicks": 20, "cost_micros": 70000000},
        },
    ]
    return wasted(call("google_ads_search_term_waste", json.dumps(rows), target_cpa=50)), [
        "tent peg"
    ]


@held
def h_pmax_on_clicks() -> Pair:
    rows = [
        {
            "campaignSearchTermInsight": {"categoryLabel": n},
            "metrics": {"clicks": c, "conversions": v},
        }
        for n, c, v in (("shoes", 100, 5), ("glue", 40, 0), ("laces", 15, 0))
    ]
    return wasted(call("google_ads_pmax_waste", json.dumps(rows))), [
        "glue"
    ]  # 155 / 5 = 31 clicks a conversion


@held
def h_share_of_waste() -> Pair:
    out = terms("shoe glue,None,A,20,900,75,0", "trail shoes,None,A,100,2000,225,9")
    return "25.0% of the total" in out["verdict"], True


@held
def h_antiviral_site() -> Pair:
    return placed(
        NORMAL, "antiviral-research.example,https://antiviral-research.example,Site,9000,20,9,1"
    )["antiviral-research.example"], []


@held
def h_celebrity_gossip() -> Pair:
    return len(
        placed(NORMAL, "celebs-today.example,https://celebs-today.example,Site,9000,20,9,0")[
            "celebs-today.example"
        ]
    ), 1


@held
def h_children_video() -> Pair:
    return len(
        placed(NORMAL, "Nursery Songs,youtube.com/channel/UC1,YouTube channel,9000,20,9,0")[
            "Nursery Songs"
        ]
    ), 1


@held
def h_cookery_channel() -> Pair:
    return placed(NORMAL, "Slow Cooking,youtube.com/channel/UC2,YouTube channel,9000,20,9,0")[
        "Slow Cooking"
    ], []


@held
def h_two_channels_with_one_name() -> Pair:
    out = call(
        "google_ads_placement_review",
        csv(
            PLACES,
            "News,youtube.com/channel/UC1,YouTube channel,9,1,1,0",
            "News,youtube.com/channel/UC2,YouTube channel,9,1,1,0",
        ),
    )
    return out["totals"]["placements"], 2


@held
def h_app_with_clicks_only() -> Pair:
    return placed(
        NORMAL, "Contoso Weather,mobileapp::2-com.contoso.weather,Mobile application,9000,25,9,0"
    )["Contoso Weather"], ["a mobile app with clicks and no conversions"]


@held
def h_throwaway_ending() -> Pair:
    return len(
        placed(NORMAL, "shoe-info.xyz,https://shoe-info.xyz,Site,9000,20,9,0")["shoe-info.xyz"]
    ), 1


@held
def h_pmax_placements_by_impressions() -> Pair:
    rows = [
        {
            "performanceMaxPlacementView": {
                "displayName": n,
                "placementType": "WEBSITE",
                "targetUrl": n,
            },
            "metrics": {"impressions": i},
        }
        for n, i in (("acme-news.example", 750), ("daily-quiz.example", 250))
    ]
    out = call("google_ads_placement_review", json.dumps(rows))
    return (out["exclude_candidates"], "25.0%" in out["verdict"]), (["daily-quiz.example"], True)


@held
def h_listed_both_ways_is_direct() -> Pair:
    SITES["both.example"] = "ssp-two.example, x-1, RESELLER\nssp-two.example, x-1, DIRECT\n"
    return actions(supply("both.example,ssp-two.example,x-1,1000,5")), {
        "both.example x-1": ("direct", "keep")
    }


@held
def h_middleman_called_direct() -> Pair:
    SITES["middle.example"] = "ssp-one.example, 55, DIRECT\n"
    return actions(supply("middle.example,ssp-one.example,55,1000,5")), {
        "middle.example 55": ("reseller", "keep")
    }


@held
def h_exchange_by_name() -> Pair:
    out = supply(
        "acme-news.example,SSP One,1001,1000,5", exchange_map={"ssp-one": "ssp-one.example"}
    )
    return actions(out), {"acme-news.example 1001": ("direct", "keep")}


@held
def h_exchange_name_not_known() -> Pair:
    return actions(supply("acme-news.example,SSP One,1001,1000,5")), {
        "acme-news.example 1001": ("unknown", "review")
    }


@held
def h_german_site_of_a_dot_com() -> Pair:
    SITES["contoso.com"] = (
        "ssp-one.example, 1001, DIRECT\n"  # a subdomain is covered by its root file
    )
    return actions(supply("de.contoso.com,ssp-one.example,1001,1000,5")), {
        "de.contoso.com 1001": ("direct", "keep")
    }


@held
def h_long_chain() -> Pair:
    chain = '"1.0,1!a.example,1,1,,,!b.example,2,1,,,!c.example,3,1,,,!ssp-one.example,1001,1,,,"'
    p = supply(
        f"acme-news.example,ssp-one.example,1001,{chain},1000,5",
        header="Site,Exchange,Publisher ID,Supply Chain,Impressions,Spend",
    )["paths"][0]
    return (p["hops"], p["action"], "long-chain" in p["flags"]), (4, "review", True)


@held
def h_share_without_spend() -> Pair:
    out = supply(
        "acme-news.example,ssp-one.example,1001,750",
        "acme-news.example,ssp-one.example,666,250",
        header="Site,Exchange,Publisher ID,Impressions",
    )
    return "250 impressions (25.0% of the report)" in out["verdict"], True


@held
def h_two_direct_paths_keep_one() -> Pair:
    out = supply(
        "acme-news.example,ssp-one.example,1001,1000,9",
        "acme-news.example,ssp-two.example,pub-77,1000,5",
        keep=1,
    )
    return {k.split()[1]: v[1] for k, v in actions(out).items()}, {
        "pub-77": "keep",
        "1001": "review",
    }


@held
def h_no_ads_txt() -> Pair:
    p = supply("nofile.example,ssp-one.example,1001,1000,5")["paths"][0]
    return (p["status"], p["action"], "no-ads-txt" in p["flags"]), ("unknown", "review", True)


# ------------------------------------------------------- a second fresh set, after the last fix


@held
def k_rupee_grouping_in_a_search_report() -> Pair:
    out = terms('shoe glue,None,A,20,900,"1,25,000",0', "trail shoes,None,A,9,90,500,9")
    return (wasted(out), out["totals"]["wasted"]["amount"]), (["shoe glue"], 125_000)


@held
def k_pipe_separated() -> Pair:
    return pace(spent(100).replace(",", "|"), PLAN_2000)["status"], "on pace"


@held
def k_quoted_name_with_a_comma() -> Pair:
    return pace(
        csv(LINE, daily(10, '"Line A, video"', 1000, 100)),
        csv(FLIGHT, '"Line A, video",2000,2026-12-01,2026-12-20'),
        line="Line A, video",
    )["status"], "on pace"


@held
def k_windows_line_endings() -> Pair:
    return pace(spent(100).replace("\n", "\r\n"), PLAN_2000.replace("\n", "\r\n"))[
        "status"
    ], "on pace"


@held
def k_goal_in_the_report() -> Pair:
    e = pace(
        csv(
            LINE + ",Budget,Start Date,End Date",
            daily(10, "Line A", 1000, 45, 2000, "2026-12-01", "2026-12-20"),
        )
    )
    return (e["status"], e["projected_share_of_goal"]), ("under-pacing", 0.45)


@held
def k_line_that_slowed_down() -> Pair:
    # 150 a day for five days, then 20: 750 + 100 so far, 20 * 5 + 150 * 2 over the last week = 57.14 a day
    e = pace(
        csv(LINE, daily(5, "Line A", 1, 150), daily(5, "Line A", 1, 20, start=D0 + timedelta(5))),
        PLAN_2000,
    )
    return (e["status"], e["projected_at_end"]["amount"]), ("under-pacing", near(1421.43, 0.01))


@held
def k_nothing_for_a_week() -> Pair:
    plan = csv(FLIGHT, "Line A,2000,2026-12-01,2026-12-31")
    return pace(csv(LINE, daily(5, "Line A", 1, 150), daily(12, "Line B", 1, 1)), plan)[
        "status"
    ], "not delivering"


@held
def k_no_plan_no_verdict() -> Pair:
    return "pacing cannot be judged" in call("dsp_pacing", spent(100))["verdict"], True


@held
def k_us_dates_that_look_like_a_run_of_months() -> Pair:
    report = csv(
        LINE, "10/01/2026,Line A,1,100", "11/01/2026,Line A,1,100", "11/15/2026,Line A,1,100"
    )
    return call("dsp_pacing", report)["report_days"], {"first": "2026-10-01", "last": "2026-11-15"}


@held
def k_grand_total_row() -> Pair:
    out = call(
        "dsp_pacing",
        csv(LINE, daily(10, "Line A", 1000, 100), 'Grand Total,,"10,000","1,000.00"'),
        plan=PLAN_2000,
    )
    return out["lines"][0]["delivered"]["amount"], 1000


@held
def k_recovering_exchange() -> Pair:
    return flags((100_000, 10_000, 1_000, 6), GOOD), []


@held
def k_two_exchanges_one_falling() -> Pair:
    text = csv(
        FUNNEL,
        two_weeks(GOOD, GOOD, "a.example"),
        two_weeks(GOOD, (100_000, 20_000, 1_000, 4), "b.example"),
    )
    v = call("dsp_trends", text)["verdict"]
    return v.startswith("1 of 2 exchange(s)") and "b.example" in v, True


@held
def k_ten_days_are_partly_comparable() -> Pair:
    notes = " ".join(call("dsp_trends", csv(FUNNEL, daily(10, "ssp-one.example", *GOOD)))["notes"])
    return "is incomplete" in notes, True


@held
def k_deal_never_seen_before_and_silent() -> Pair:
    return stage((100_000, 0, 0, 0), (100_000, 0, 0, 0)), ["not bidding"]


@held
def k_deal_recovered() -> Pair:
    return stage((100_000, 0, 0, 0), GOOD), ["spending"]


@held
def k_buyer_gets_requests_publisher_lacks_the_column() -> Pair:
    return deal("D-1,A,0,0", "D-1,A,99000,0,0,0,0", ph="Deal ID,Deal Name,Impressions,Revenue")[
        "lost_at"
    ], "buyer: not bidding"


@held
def k_publisher_counts_nothing() -> Pair:
    return deal("D-1,A,100000,9000,0,0,8", "D-1,A,98000,9000,5000,50,12")[
        "lost_at"
    ], "counting: impressions differ"


@held
def k_clean_and_broken_together() -> Pair:
    out = call(
        "deal_debug",
        csv(PUB, "D-1,A,100000,9000,5000,50,8", "E-2,B,0,0,0,0,8"),
        csv(BUY, "D-1,A,98000,9000,4900,50,12", "E-2,B,0,0,0,0,0"),
    )
    return out["verdict"].startswith("1 of 2 deal(s)"), True


@held
def k_underscore_in_the_id() -> Pair:
    return deal("ACME_PMP_7,A,9,0,0,0,8", "acme-pmp-7,A,9,0,0,0,0")["lost_at"], "deal ID"


@held
def k_term_in_two_ad_groups_converts_in_one() -> Pair:
    return wasted(terms("shoe glue,None,A,20,900,90,0", "shoe glue,None,A,20,900,30,1")), []


@held
def k_part_conversion_counts() -> Pair:
    return wasted(terms("shoe glue,None,A,20,900,60,0.5")), []


@held
def k_question_keeps_its_words() -> Pair:
    out = terms("what is shoe glue?,None,A,20,900,60,0", "shoe,None,A,9,90,9,1")
    return negatives(out), {"[what is shoe glue?]"}


@held
def k_brand_negative_is_never_suggested() -> Pair:
    out = terms(
        "adatum jobs,None,A,20,900,60,0", "adatum careers,None,A,20,900,60,0", brand_terms="adatum"
    )
    return any("adatum" in n for n in negatives(out)), False


@held
def k_news_site_with_a_high_but_honest_click_rate() -> Pair:
    return placed(NORMAL, "tent-tips.example,https://tent-tips.example,Site,2000,60,20,3")[
        "tent-tips.example"
    ], []


@held
def k_converting_quiz_stays() -> Pair:
    out = call(
        "google_ads_placement_review",
        csv(PLACES, NORMAL, "daily-quiz.example,https://daily-quiz.example,Site,9000,40,20,6"),
    )
    return out["exclude_candidates"], []


@held
def k_dear_quiz_goes() -> Pair:
    out = call(
        "google_ads_placement_review",
        csv(PLACES, NORMAL, "daily-quiz.example,https://daily-quiz.example,Site,9000,40,900,3"),
    )
    return out["exclude_candidates"], ["daily-quiz.example"]


@held
def k_placement_total_rows() -> Pair:
    out = call(
        "google_ads_placement_review",
        csv(PLACES, NORMAL, 'Total: Placements, --, --,"100,000",300,90.00,5'),
    )
    return out["totals"], {"placements": 1, "flagged": 0, "impressions": 100_000}


@held
def k_numeric_store_id_is_an_app() -> Pair:
    return actions(supply("1234567890,ssp-one.example,1001,1000,5")), {
        "1234567890 1001": ("unknown", "review")
    }


@held
def k_same_seller_twice_is_one_path() -> Pair:
    p = supply(
        "acme-news.example,ssp-one.example,1001,1000,5",
        "ACME-NEWS.example,SSP-ONE.example,1001,1000,7",
    )["paths"]
    return [(x["impressions"], x["spend"]["amount"]) for x in p], [(2000, 12)]


@held
def k_clean_paths() -> Pair:
    return supply("acme-news.example,ssp-one.example,1001,1000,5")["verdict"].startswith(
        "Clean"
    ), True


@held
def k_unfinished_chain() -> Pair:
    p = supply(
        'acme-news.example,ssp-one.example,1001,"1.0,0!ssp-one.example,1001,1,,,",1000,5',
        header="Site,Exchange,Publisher ID,Supply Chain,Impressions,Spend",
    )["paths"][0]
    return "schain-incomplete" in p["flags"], True


@held
def k_seller_id_missing_on_some_rows() -> Pair:
    out = supply(
        "acme-news.example,ssp-one.example,1001,1000,5",
        "acme-news.example,ssp-nine.example,,1000,5",
    )
    return actions(out)["acme-news.example None"], ("unauthorized", "drop")


@held
def k_euro_supply_report() -> Pair:
    out = supply(
        "acme-news.example,ssp-one.example,1001,1000,5",
        header="App/URL,Exchange,Seller Id,Impressions,Media Cost (EUR)",
    )
    return (
        out["paths"][0]["spend"]["currency"],
        "EUR" in out["verdict"] or out["verdict"].startswith("Clean"),
    ), ("EUR", True)


# ------------------------------------------------------------------------------------------ checks


@pytest.mark.parametrize("name", list(FIRST))
def test_known_answer(name: str) -> None:
    got, right = FIRST[name]()
    assert got == right


@pytest.mark.parametrize("name", list(HELD_BACK))
def test_held_back(name: str) -> None:
    got, right = HELD_BACK[name]()
    assert got == right
