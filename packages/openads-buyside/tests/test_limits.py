"""Answers exactly at a limit, and figures worked out by hand, so a changed sum or limit fails a test."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest
from adstxt_manager.check import Context
from test_cases import (
    BUY,
    D0,
    DEAL,
    FLIGHT,
    FUNNEL,
    LINE,
    NORMAL,
    PLACES,
    PUB,
    SITES,
    actions,
    call,
    csv,
    daily,
    deal,
    pace,
    placed,
    refused,
    supply,
    terms,
    two_weeks,
    wasted,
)

from openads_buyside.exchanges import exchange_domain, site_domain
from openads_buyside.gads import _mfa_file_signal


def ten_days(per_day: float, budget: float = 2000, n: int = 10) -> dict[str, Any]:
    """A 20-day flight from 1 December with ``n`` days gone."""
    return pace(
        csv(LINE, daily(n, "Line A", 1000, per_day)),
        csv(FLIGHT, f"Line A,{budget},2026-12-01,2026-12-20"),
    )


def test_pacing_limits() -> None:
    assert [ten_days(x)["status"] for x in (90, 89.9, 110, 110.1)] == [
        "on pace",
        "under-pacing",
        "on pace",
        "over-pacing",
    ]
    assert [ten_days(100, b)["status"] for b in (1000, 1000.5)] == ["goal reached", "over-pacing"]
    # 1,000 left at 100 a day lasts ten days; at 112 it lasts under nine, so it runs out early
    assert "runs_out_on" not in ten_days(100) and ten_days(112)["runs_out_on"] == "2026-12-18"
    assert ten_days(100, 1900).get("runs_out_on") is None  # nine days, of the ten left


def test_an_impression_goal_needs_an_impressions_column() -> None:
    report = csv("Date,Line Item,Spend", daily(10, "Line A", 100))
    e = pace(
        report,
        csv("Line Item,Impression Goal,Start Date,End Date", "Line A,9000,2026-12-01,2026-12-20"),
    )
    assert e["status"] == "no goal" and "no column for what it is measured in" in e["note"]


def test_lines_come_worst_first() -> None:
    plan = csv(
        FLIGHT,
        "Slow,2000,2026-12-01,2026-12-20",
        "Stopped,2000,2026-12-01,2026-12-20",
        "Fine,2000,2026-12-01,2026-12-20",
        "Fast,2000,2026-12-01,2026-12-20",
        "Done,900,2026-12-01,2026-12-20",
        "Over,900,2026-12-01,2026-12-05",
        "Later,900,2027-01-01,2027-01-05",
    )
    rows = [
        daily(10, n, 1, v)
        for n, v in (
            ("Slow", 50),
            ("Fine", 100),
            ("Fast", 150),
            ("Done", 100),
            ("Over", 100),
            ("Loose", 100),
        )
    ]
    out = call("dsp_pacing", csv(LINE, *rows), plan=plan)
    assert [e["line"] for e in out["lines"]] == [
        "Stopped",
        "Slow",
        "Fast",
        "Loose",
        "Fine",
        "Done",
        "Over",
        "Later",
    ]


@pytest.mark.parametrize(
    ("now", "flagged"),
    [
        ((1000, 200, 100, 120), False),  # cost per thousand up exactly 20%
        ((1000, 200, 100, 121), True),
        ((1000, 200, 75, 75), False),  # wins exactly a quarter fewer
        ((1000, 200, 74, 74), True),
        ((1000, 151, 75, 75), False),  # bids on just under a quarter fewer
        ((1000, 149, 75, 75), True),
        ((1000, 120, 60, 60), True),
        ((600, 120, 60, 60), False),  # spend down exactly 40%
        ((590, 118, 59, 59), True),
        ((10, 2, 1, 1), True),
    ],
)
def test_trend_limits(now: tuple[int, ...], flagged: bool) -> None:
    r = call("dsp_trends", csv(FUNNEL, two_weeks((1000, 200, 100, 100), now)))["rows"][0]
    assert bool(r["flags"]) == flagged


def test_spend_that_stops_from_a_small_amount() -> None:
    r = call("dsp_trends", csv(FUNNEL, two_weeks((10, 2, 1, 0.1), (10, 2, 0, 0))))["rows"][0]
    assert r["flags"][0].startswith("stopped")
    assert (
        call("dsp_trends", csv(FUNNEL, two_weeks((10, 20, 30, 1), (10, 20, 30, 1))))["rows"][0][
            "bid_rate"
        ]
        == 1.0
    )


def test_deal_limits_and_order() -> None:
    def stages(*now: tuple[str, tuple[float, ...]]) -> list[tuple[str, str]]:
        rows = [two_weeks((1000, 200, 100, 10), v, f"{n},Private") for n, v in now]
        return [(d["deal"], d["stage"]) for d in call("dsp_deal_check", csv(DEAL, *rows))["deals"]]

    every = stages(
        ("a", (1000, 200, 100, 10)),
        ("b", (1000, 200, 40, 4)),
        ("c", (1000, 200, 9, 9)),
        ("d", (1000, 200, 0, 0)),
        ("e", (1000, 0, 0, 0)),
        ("f", (0, 0, 0, 0)),
    )
    assert every == [
        ("f", "no bid requests"),
        ("e", "not bidding"),
        ("d", "bidding, not winning"),
        ("c", "low win rate"),
        ("b", "dropping"),
        ("a", "spending"),
    ]
    assert stages(("a", (1000, 200, 10, 10)), ("b", (1000, 200, 50, 5))) == [
        ("a", "spending"),
        ("b", "spending"),
    ]  # exactly 5%, exactly half
    # low win rates are judged from 1,000 bids up
    assert (
        stages(("a", (9000, 143, 5, 10)))[0][1] == "low win rate"
        and stages(("a", (9000, 142, 5, 10)))[0][1] == "spending"
    )


def test_the_earlier_window_is_as_long_as_the_later_one() -> None:
    rows = (
        daily(1, "D", "Private", 9, 9, 9, 100)
        + "\n"
        + daily(13, "D", "Private", 9, 9, 9, 1, start=D0 + timedelta(1))
    )
    d = call("dsp_deal_check", csv(DEAL, rows))["deals"][0]
    assert (d["spend_before"]["amount"], d["spend"]["amount"], d["type"]) == (106, 7, "Private")
    assert (
        call("dsp_deal_check", csv("Date,Deal,Impressions,Spend", daily(14, "D", 1, 1)))["deals"][
            0
        ]["type"]
        is None
    )


def test_deal_debugger_limits() -> None:
    blocked = PUB + ",Creative Blocked"
    assert (
        deal("D,A,900,100,0,0,8,50", "D,A,900,100,0,0,12", ph=blocked)["lost_at"]
        == "publisher: creative blocked"
    )
    assert (
        deal("D,A,900,100,0,0,8,49", "D,A,900,100,0,0,12", ph=blocked)["lost_at"]
        == "auction: bids not winning"
    )
    assert (
        deal("D,A,900,100,100,1,8", "D,A,900,100,90,1,12")["lost_at"] == "nothing"
    )  # a gap of exactly 10%
    assert deal("D,A,900,100,100,1,8", "D,A,900,100,89,1,12")["impression_gap"] == 0.11
    assert deal("D,A,900,100,0,0,0.5", "D,A,900,100,0,0,0.4")["publisher"]["floor"]["amount"] == 0.5
    assert (
        deal(
            "D,A,900,100,0,0",
            "D,A,900,0,0",
            ph="Deal ID,Deal Name,Bid Requests,Bids,Impressions,Revenue",
            bh="Deal ID,Deal Name,Bid Requests,Impressions,Spend",
        )["lost_at"]
        == "auction: bids not winning"
    )
    two = call(
        "deal_debug",
        csv(PUB, "A1,A,0,0,0,0,8", "B2,B,0,0,0,0,8"),
        csv(BUY, "A1,A,0,0,0,0,0", "B2,B,0,0,0,0,0"),
    )
    assert two["verdict"].endswith("2 at publisher: no requests sent.")


def test_site_and_exchange_names() -> None:
    assert site_domain("https://www.acme.example:8443/a:b/c") == "acme.example"
    assert site_domain("tv.example") == "tv.example" and site_domain("com.contoso") == "com.contoso"
    assert site_domain("com.contoso.app") is None and site_domain("de.contoso.app") is None
    assert exchange_domain("www.ssp.example") == "ssp.example" and exchange_domain(" ") is None


def test_search_term_figures() -> None:
    assert (
        wasted(terms("glue,None,A,1,9,50,0")) == ["glue"]
        and wasted(terms("glue,None,A,1,9,49.99,0")) == []
    )
    out = terms(
        "glue,None,A,20,900,90,0",
        "shoes,None,A,30,90,101,1",
        "boots,None,A,30,90,100,1.257",
        target_cpa=50,
    )
    assert [t["term"] for t in out["expensive_terms"]] == ["shoes"]  # more than twice the target
    assert out["negative_keywords"] == [
        {
            "negative": "[glue]",
            "match_type": "exact",
            "terms_covered": 1,
            "clicks": 20,
            "why": "no conversions at this volume",
            "cost": {"amount": 90.0, "currency": "USD"},
        }
    ]
    assert out["totals"]["conversions"] == 2.26
    rows = [
        {
            "searchTermView": {"searchTerm": "glue"},
            "metrics": {"clicks": 1, "costMicros": 123456789},
        }
    ]
    assert (
        call("google_ads_search_term_waste", json.dumps(rows))["totals"]["cost"]["amount"] == 123.46
    )


def test_no_spend_is_judged_on_clicks() -> None:
    out = terms("glue,None,A,10,900,0,0", "peg,None,A,9,900,0,0")
    assert wasted(out) == ["glue"] and "10 clicks" in out["verdict"]


def test_short_and_long_brands() -> None:
    assert wasted(terms("ada1 shoes,None,A,1,9,90,0", brand_terms="ada1")) == []
    assert wasted(terms("ada1shoes,None,A,1,9,90,0", brand_terms="ada1")) == ["ada1shoes"]
    assert wasted(terms("ada12shoes,None,A,1,9,90,0", brand_terms="ada12")) == []


def test_the_demo_brand_can_be_replaced() -> None:
    own = call("google_ads_pmax_waste", "demo", brand_terms="contoso")
    assert not any(
        "adatum" in t["term"] for t in call("google_ads_pmax_waste", "demo")["wasted_terms"]
    )
    assert "No brand_terms" not in " ".join(own["notes"])


def test_ads_txt_signal_limits() -> None:
    assert _mfa_file_signal(300, 45, 255) and not _mfa_file_signal(299, 45, 254)
    assert not _mfa_file_signal(300, 46, 254)
    assert (
        _mfa_file_signal(150, 3, 100)
        and not _mfa_file_signal(149, 3, 100)
        and not _mfa_file_signal(150, 4, 100)
    )


def test_placement_limits() -> None:
    def excluded(conversions: float, cost: float) -> bool:
        text = csv(
            PLACES,
            "acme-news.example,,Site,9000,30,90,9",
            f"daily-quiz.example,,Site,9000,30,{cost},{conversions}",
        )
        return (
            "daily-quiz.example" in call("google_ads_placement_review", text)["exclude_candidates"]
        )

    assert [excluded(3, 30), excluded(2.9, 20), excluded(3, 30.1)] == [False, True, True]
    assert (
        placed(NORMAL, "App,mobileapp::1,Mobile application,9000,20,9,0")["App"]
        and not placed(NORMAL, "App,mobileapp::1,Mobile application,9000,19,9,0")["App"]
    )
    assert "no placement or URL column" in refused(
        "google_ads_placement_review", "Campaign,Clicks\nA,1\n"
    )
    assert len(placed("url-only.example,1", header="URL,Clicks")) == 1


def test_queries_default_to_thirty_days() -> None:
    q = call("google_ads_queries")["queries"]
    assert (
        all("LAST_30_DAYS" in x["gaql"] for x in q)
        and "LAST_7_DAYS" in call("google_ads_queries", 7)["queries"][0]["gaql"]
    )


def test_supply_path_hops_and_flags() -> None:
    out = supply(
        "acme-news.example,ssp-one.example,1001,1000,5",
        "northwind.example,ssp-two.example,res-5,1000,5",
    )
    by_site = {p["site"]: p for p in out["paths"]}
    assert [by_site[s]["hops"] for s in ("acme-news.example", "northwind.example")] == [1, 2]
    assert by_site["acme-news.example"]["hops_from"] == "estimated from ads.txt"
    assert not any("duplicate-path" in p["flags"] for p in out["paths"])
    SITES["odd.example"] = "ssp-one.example, 404404, RESELLER\n"
    assert (
        "seller-not-in-sellers-json"
        in supply("odd.example,ssp-one.example,404404,1000,5")["paths"][0]["flags"]
    )
    assert "seller-not-in-sellers-json" not in by_site["acme-news.example"]["flags"]


def test_direct_paths_without_impressions_rank_last() -> None:
    out = supply(
        "acme-news.example,ssp-one.example,1001,0,5",
        "acme-news.example,ssp-two.example,pub-77,1000,50",
        keep=1,
    )
    assert {k.split()[1]: v[1] for k, v in actions(out).items()} == {
        "1001": "review",
        "pub-77": "keep",
    }


def test_a_title_naming_one_column_is_not_the_header() -> None:
    assert ten_days(100)["status"] == "on pace"
    text = (
        "Impressions\n"
        + csv(LINE, daily(10, "Line A", 1000, 100))
        + "Report Time:,x\nafter,the,footer,9\n"
    )
    out = call("dsp_pacing", text)
    assert out["lines"][0]["delivered"] == 10_000 and "Skipped 1 title row(s)" in " ".join(
        out["notes"]
    )
    assert (
        call("dsp_pacing", csv(LINE, "2026-12-01,Line A,5"))["lines"][0]["delivered"] == 5
    )  # a short row


def test_context_is_only_built_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    def never(**_: Any) -> Context:
        raise AssertionError("no network without check_ads_txt")

    monkeypatch.setattr(Context, "create", never)
    assert placed(NORMAL)
