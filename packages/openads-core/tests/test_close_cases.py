"""Known answers for the month close. Every figure on the right was worked out by hand.

The month is November 2026 (30 days). Unless a case says otherwise:

* li-101 Acme Spring      1,000 a day at a 10.00 CPM = 30,000 impressions = 300.00
* li-102 Northwind Launch 2,000 a day at a  4.00 CPM = 60,000 impressions = 240.00
* tag-201 Contoso Exchange 3,000 a day at a 2.00 CPM = 90,000 impressions = 180.00

``FIRST`` may be fixed against; ``HELD_BACK`` was written before the tool ran on it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date
from typing import Any

import pytest
from conftest import PRODUCT

from openads_core.guard import WriteGuard
from openads_core.runtime import Runtime
from openads_core.tools import all_tools

NAMES = {
    "li-101": "Acme Spring",
    "li-102": "Northwind Launch",
    "li-103": "Acme Summer",
    "tag-201": "Contoso Exchange",
    "tag-202": "Fabrikam Marketplace",
}
A, B, C = ("li-101", 1000, 10), ("li-102", 2000, 4), ("li-103", 500, 20)
X, Y = ("tag-201", 3000, 2), ("tag-202", 1000, 3)
NOV = range(1, 31)
IO_HEAD = "Line item ID,Line item,Advertiser,Start date,End date,Impressions,CPM\n"
IO_A = "li-101,Acme Spring,Acme Media,2026-11-01,2026-11-30,30000,10\n"
IO_B = "li-102,Northwind Launch,Northwind Video,2026-11-01,2026-11-30,60000,4\n"
PAY_HEAD = "Partner,Month,Final revenue,Deductions,Amount paid\n"
MATCH = "ad_server_within_tolerance"

Row = tuple[str, float, float]


def ads(*items: Row, days: Iterable[int] = NOV, month: int = 11, head: bool = True) -> str:
    out = "Date,Line item ID,Line item,Impressions,Revenue\n" if head else ""
    for d in days:
        for i, n, cpm in items:
            out += f"2026-{month:02d}-{d:02d},{i},{NAMES[i]},{n},{n * cpm / 1000:.2f}\n"
    return out


def rep(*items: Row, days: Iterable[int] = NOV) -> str:
    """A partner report with spend."""
    out = "Date,Deal ID,Impressions,Spend\n"
    for d in days:
        for i, n, cpm in items:
            out += f"2026-11-{d:02d},{i},{n},{n * cpm / 1000:.4f}\n"
    return out


def counts(*items: tuple[str, float], days: Iterable[int] = NOV) -> str:
    """A third-party report: impressions only."""
    return "Date,Placement ID,Impressions\n" + "".join(
        f"2026-11-{d:02d},{i},{n}\n" for d in days for i, n in items
    )


def close(server: str, **kw: Any) -> dict[str, Any]:
    kw = {"month": "2026-11", "ad_server_report": server, **kw}
    rt = Runtime([], WriteGuard(enabled=False, secret=b"k" * 32), today_override=date(2026, 12, 7))
    tools = {t.name: t for t in all_tools(PRODUCT, rt)}
    out: dict[str, Any] = tools["month_close"].fn(**kw)
    return out


def view(o: dict[str, Any]) -> dict[str, Any]:
    def amount(v: dict[str, Any] | None) -> float | None:
        return None if v is None else v["amount"]

    return {
        "payable": {p["partner"]: amount(p["payable"]) for p in o["partners"]},
        "diff": {p["partner"]: amount(p["difference"]) for p in o["partners"]},
        "is": {p["partner"]: p["status"] for p in o["partners"]},
        "why": {
            p["partner"]: (p["likely_reason"] or "").split(":")[0].split(" (")[0]
            for p in o["partners"]
        },
        "billable": {x["line_item_id"]: x["billable"] for x in o["lines"]},
        "owed": {x["line_item_id"]: x["impressions_owed"] for x in o["make_goods"]},
        "credit": {x["line_item_id"]: amount(x["value"]) for x in o["make_goods"]},
        "extra": {x["line_item_id"]: x["impressions_not_billable"] for x in o["over_delivery"]},
        "missing": [x["what"] for x in o["missing"]],
        "unmatched": [x["partner_row"] for x in o["unmatched_partner_rows"]],
        "unknown": [x["payer"] for x in o["unmatched_payments"]],
        "total": amount(o["totals"]["payable"]),
        "paid": amount(o["totals"]["paid"]),
        "estimated": amount(o["totals"]["estimated"]),
        "status": o["status"],
    }


Case = tuple[Callable[[], dict[str, Any]], dict[str, Any]]
OWN = "paid on the partner's own count"
CUT = "the partner's deductions explain all of it"
OVER = "over-delivery above the booking was paid as well"


def c(server: str, want: dict[str, Any], **kw: Any) -> Case:
    return (lambda: close(server, **kw)), want


FIRST: dict[str, Case] = {
    # ------------------------------------------------------------ IO lines, our count
    "exactly_as_booked": c(
        ads(A), {"payable": {"Acme Media": 300}, "owed": {}, "extra": {}, "status": "ready"},
        io=IO_HEAD + IO_A, terms="ad_server"),
    "two_lines_two_clients": c(
        ads(A, B), {"payable": {"Acme Media": 300, "Northwind Video": 240}, "total": 540, "status": "ready"},
        io=IO_HEAD + IO_A + IO_B, terms="ad_server"),
    "two_lines_one_client": c(
        ads(A, C), {"payable": {"Acme Media": 600}, "status": "ready"},
        io=IO_HEAD + IO_A + "li-103,Acme Summer,Acme Media,2026-11-01,2026-11-30,15000,20\n", terms="ad_server"),
    "under_delivered": c(
        ads(A), {"payable": {"Acme Media": 300}, "owed": {"li-101": 10000}, "credit": {"li-101": 100}},
        io=IO_HEAD + IO_A.replace("30000", "40000"), terms="ad_server"),
    "over_delivered": c(
        ads(A), {"payable": {"Acme Media": 250}, "extra": {"li-101": 5000}, "owed": {}},
        io=IO_HEAD + IO_A.replace("30000", "25000"), terms="ad_server"),
    "still_running_is_not_short": c(
        ads(A), {"payable": {"Acme Media": 300}, "owed": {}, "status": "ready"},
        io=IO_HEAD + IO_A.replace("2026-11-30,30000", "2026-12-31,90000"), terms="ad_server"),
    "second_month_uses_what_is_left": c(
        ads(A, days=range(12, 32), month=10) + ads(A, head=False),
        {"payable": {"Acme Media": 250}, "extra": {"li-101": 5000}, "owed": {}},
        io=IO_HEAD + IO_A.replace("2026-11-01", "2026-10-12").replace("30000", "45000"), terms="ad_server"),
    "second_month_ends_short": c(
        ads(A, days=range(12, 32), month=10) + ads(A, head=False),
        {"payable": {"Acme Media": 300}, "owed": {"li-101": 10000}},
        io=IO_HEAD + IO_A.replace("2026-11-01", "2026-10-12").replace("30000", "60000"), terms="ad_server"),
    "booking_used_up_last_month": c(
        ads(A, days=range(1, 32), month=10) + ads(A, head=False),
        {"payable": {"Acme Media": 0}, "extra": {"li-101": 30000}},
        io=IO_HEAD + IO_A.replace("2026-11-01", "2026-10-01").replace("30000", "31000"), terms="ad_server"),
    "october_before_the_flight_is_ignored": c(
        ads(A, days=range(1, 32), month=10) + ads(A, head=False),
        {"payable": {"Acme Media": 300}, "extra": {}, "status": "ready"},
        io=IO_HEAD + IO_A, terms="ad_server"),
    "ran_after_the_end_date": c(
        ads(A), {"payable": {"Acme Media": 200}, "owed": {}, "billable": {"li-101": 20000}},
        io=IO_HEAD + IO_A.replace("2026-11-30,30000", "2026-11-20,20000"), terms="ad_server"),
    "line_for_next_month_is_left_out": c(
        ads(A), {"payable": {"Acme Media": 300}, "missing": [], "status": "ready"},
        io=IO_HEAD + IO_A + "li-102,Northwind Launch,Northwind Video,2026-12-01,2026-12-31,1000,4\n", terms="ad_server"),
    "sponsorship_has_no_impression_cap": c(
        ads(A), {"payable": {"Acme Media": 300}, "extra": {}, "owed": {}},
        io=IO_HEAD + IO_A.replace("30000", "100%"), terms="ad_server"),
    "no_goal_on_the_io": c(
        ads(A), {"payable": {"Acme Media": 300}, "extra": {}, "owed": {}},
        io=IO_HEAD + IO_A.replace("30000", ""), terms="ad_server"),
    "no_cpm_uses_our_rate": c(
        ads(A), {"payable": {"Acme Media": 300}},
        io=IO_HEAD + IO_A.replace("30000,10", "30000,"), terms="ad_server"),
    "io_cpm_wins_over_ours": c(
        ads(A), {"payable": {"Acme Media": 360}, "estimated": 300},
        io=IO_HEAD + IO_A.replace("30000,10", "30000,12"), terms="ad_server"),
    "io_line_not_on_the_server": c(
        ads(A), {"missing": ["Tailspin Winter"], "status": "needs files", "payable": {"Acme Media": 300, "Tailspin Toys": None}},
        io=IO_HEAD + IO_A + "li-999,Tailspin Winter,Tailspin Toys,2026-11-01,2026-11-30,1000,9\n", terms="ad_server"),
    "matched_by_name": c(
        ads(A), {"payable": {"Acme Media": 300}, "missing": []},
        io="Line item,Advertiser,Start,End,Goal,CPM\nAcme Spring,Acme Media,2026-11-01,2026-11-30,30000,10\n",
        terms="ad_server"),
    "delivery_with_no_paperwork": c(
        ads(A, X), {"missing": ["Contoso Exchange"], "payable": {"Acme Media": 300, "Contoso Exchange": None},
                    "estimated": 480, "total": 300}, io=IO_HEAD + IO_A, terms="ad_server"),
    "no_files_at_all": c(
        ads(A, X), {"total": None, "estimated": 480, "missing": ["Acme Spring", "Contoso Exchange"], "status": "needs files"}),
    # ------------------------------------------------------------ whose count
    "gap_inside_the_tolerance": c(
        ads(A), {"payable": {"Acme Media": 300}, "status": "ready", "owed": {}},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 950))]),
    "gap_over_the_tolerance": c(
        ads(A), {"payable": {"Acme Media": 240}, "owed": {"li-101": 6000}},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 800))]),
    "gap_exactly_at_the_tolerance": c(
        ads(A), {"payable": {"Acme Media": 300}},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 900))]),
    "wider_tolerance": c(
        ads(A), {"payable": {"Acme Media": 300}},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 800))], tolerance=0.25),
    "partner_terms": c(
        ads(A), {"payable": {"Acme Media": 285}, "owed": {"li-101": 1500}},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 950))], terms="partner"),
    "lower_terms_partner_lower": c(
        ads(A), {"payable": {"Acme Media": 285}},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 950))], terms="lower"),
    "lower_terms_ours_lower": c(
        ads(A), {"payable": {"Acme Media": 300}},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 1050))], terms="lower"),
    "partner_counts_more_is_capped": c(
        ads(A), {"payable": {"Acme Media": 300}, "extra": {"li-101": 6000}},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 1200))]),
    "no_partner_report_yet": c(
        ads(A), {"payable": {"Acme Media": 300}, "missing": ["Acme Spring"], "status": "needs files"},
        io=IO_HEAD + IO_A),
    "partner_report_stops_early": c(
        ads(A), {"payable": {"Acme Media": 300}, "missing": ["Acme Spring"], "owed": {}},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 1000), days=range(1, 21))], terms="partner"),
    "partner_report_of_another_month": c(
        ads(X), {"payable": {"Contoso Exchange": None}, "status": "needs files"},
        partner_reports=[rep(X).replace("2026-11-", "2026-09-")]),
    # ------------------------------------------------------------ exchanges
    "exchange_pays_its_own_number": c(
        ads(X), {"payable": {"Contoso Exchange": 171}, "status": "ready"},
        partner_reports=[rep(("tag-201", 2850, 2))]),
    "exchange_ignores_io_terms": c(
        ads(X), {"payable": {"Contoso Exchange": 171}},
        partner_reports=[rep(("tag-201", 2850, 2))], terms="ad_server"),
    "exchange_without_spend": c(
        ads(X), {"payable": {"Contoso Exchange": 171}},
        partner_reports=[counts(("tag-201", 2850))]),
    "two_exchanges_two_files": c(
        ads(X, Y), {"payable": {"Contoso Exchange": 180, "Fabrikam Marketplace": 90}, "status": "ready"},
        partner_reports=[rep(X), rep(Y)]),
    "same_item_in_two_files": c(
        ads(X), {"payable": {"Contoso Exchange": 180}, "missing": ["Contoso Exchange"], "status": "needs files"},
        partner_reports=[rep(X), rep(("tag-201", 2900, 2))]),
    "partner_deal_we_do_not_know": c(
        ads(X), {"payable": {"Contoso Exchange": 180}, "unmatched": ["PMP-77"], "status": "needs files"},
        partner_reports=[rep(X) + "2026-11-03,PMP-77,500,4.00\n"]),
    # ------------------------------------------------------------ payments
    "paid_in_full": c(
        ads(X), {"is": {"Contoso Exchange": "settled"}, "diff": {"Contoso Exchange": 0}, "paid": 180, "status": "ready"},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,180,,180\n"),
    "paid_in_full_by_everyone": c(
        ads(A, X), {"is": {"Acme Media": "settled", "Contoso Exchange": "settled"}, "paid": 480, "status": "ready"},
        io=IO_HEAD + IO_A, partner_reports=[rep(X)], terms="ad_server",
        payments=PAY_HEAD + "Acme Media,2026-11,300,,300\nContoso Exchange,2026-11,180,,180\n"),
    "invalid_traffic_deduction": c(
        ads(X), {"is": {"Contoso Exchange": "short"}, "diff": {"Contoso Exchange": -20},
                 "why": {"Contoso Exchange": CUT}, "status": "disputed"},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,160,20,160\n"),
    "deduction_written_as_a_negative": c(
        ads(X), {"diff": {"Contoso Exchange": -20}, "why": {"Contoso Exchange": CUT}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,160,-20,160\n"),
    "short_without_a_reason": c(
        ads(X), {"diff": {"Contoso Exchange": -40}, "why": {"Contoso Exchange": "unexplained"}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,140,,140\n"),
    "deduction_explains_part": c(
        ads(X), {"diff": {"Contoso Exchange": -40},
                 "why": {"Contoso Exchange": "deductions explain 15.00 of it; the rest is unexplained"}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,140,15,140\n"),
    "client_paid_on_its_own_count": c(
        ads(A), {"diff": {"Acme Media": -15}, "why": {"Acme Media": OWN}, "status": "disputed"},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 950))], payments=PAY_HEAD + "Acme Media,2026-11,285,,285\n"),
    "client_paid_for_over_delivery": c(
        ads(A), {"diff": {"Acme Media": 50}, "why": {"Acme Media": OVER}, "is": {"Acme Media": "over"}},
        io=IO_HEAD + IO_A.replace("30000", "25000"), terms="ad_server", payments=PAY_HEAD + "Acme Media,2026-11,300,,300\n"),
    "confirmed_but_not_paid": c(
        ads(X), {"is": {"Contoso Exchange": "confirmed, not paid yet"}, "diff": {"Contoso Exchange": 0}, "paid": None},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,180,,\n"),
    "confirmed_short": c(
        ads(X), {"is": {"Contoso Exchange": "confirmed short, not paid yet"}, "diff": {"Contoso Exchange": -20}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,160,,\n"),
    "paid_nothing_is_not_missing": c(
        ads(X), {"is": {"Contoso Exchange": "short"}, "diff": {"Contoso Exchange": -180}, "paid": 0},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,,,0\n"),
    "partner_not_in_the_payment_file": c(
        ads(X, Y), {"is": {"Contoso Exchange": "settled", "Fabrikam Marketplace": "no payment record"},
                    "missing": ["Fabrikam Marketplace"], "status": "needs files"},
        partner_reports=[rep(X, Y)], payments=PAY_HEAD + "Contoso Exchange,2026-11,180,,180\n"),
    "payment_from_a_stranger": c(
        ads(X), {"unknown": ["Woodgrove Bank"], "status": "needs files", "paid": 180},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,180,,180\nWoodgrove Bank,2026-11,50,,50\n"),
    "payment_for_another_month": c(
        ads(X), {"paid": 180, "is": {"Contoso Exchange": "settled"}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-10,99,,99\nContoso Exchange,2026-11,180,,180\n"),
    "paid_in_two_parts": c(
        ads(X), {"paid": 180, "is": {"Contoso Exchange": "settled"}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,,,100\nContoso Exchange,2026-11,,,80\n"),
    "rounding_is_not_a_dispute": c(
        ads(X), {"is": {"Contoso Exchange": "settled"}, "diff": {"Contoso Exchange": -0.6}, "status": "ready"},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,179.40,,179.40\n"),
    "paid_by_line_item": c(
        ads(A), {"is": {"Acme Media": "settled"}, "paid": 300},
        io=IO_HEAD + IO_A, terms="ad_server", payments="Line item ID,Amount paid\nli-101,300\n"),
    # ------------------------------------------------------------ how files are written
    "thousands_and_dollar_signs": c(
        ads(A), {"payable": {"Acme Media": 300}, "paid": 300, "status": "ready"},
        io=IO_HEAD + IO_A.replace("30000,10", '"30,000",$10.00'), terms="ad_server",
        payments=PAY_HEAD + "Acme Media,2026-11,$300.00,,$300.00\n"),
    "european_numbers": c(
        ads(A), {"payable": {"Acme Media": 315}, "owed": {}, "paid": 315},
        io=(IO_HEAD + IO_A).replace(",", ";").replace("30000;10", "30.000;10,50"), terms="ad_server",
        payments=(PAY_HEAD + "Acme Media,2026-11,315#00,,315#00\n").replace(",", ";").replace("#", ",")),
    "day_first_dates": c(
        ads(A), {"payable": {"Acme Media": 200}},
        io=IO_HEAD + IO_A.replace("2026-11-01,2026-11-30", "11/11/2026,30/11/2026"), terms="ad_server"),
    "title_and_total_rows": c(
        ads(A), {"payable": {"Acme Media": 300}, "missing": [], "paid": 300},
        io="Acme Media insertion order\n\n" + IO_HEAD + IO_A + "Total,,,,,30000,\n", terms="ad_server",
        payments="Statement,November\n" + PAY_HEAD + "Acme Media,2026-11,300,,300\nTotal,,300,,300\n"),
    "month_in_words": c(
        ads(X), {"paid": 180}, partner_reports=[rep(X)],
        payments=PAY_HEAD + "Contoso Exchange,Nov 2026,180,,180\nContoso Exchange,Oct 2026,70,,70\n"),
    "currency_in_a_name_is_not_a_currency": c(
        ads(A), {"payable": {"Acme Media": 300}},
        io=IO_HEAD + IO_A.replace("Acme Spring", "Acme Spring CAD €5 off"), terms="ad_server"),
}  # fmt: skip


HELD_BACK: dict[str, Case] = {
    # ------------------------------------------------------------ IO lines, our count
    "three_lines_exact": c(
        ads(A, B, C), {"total": 840, "owed": {}, "extra": {}, "status": "ready"},
        io=IO_HEAD + IO_A + IO_B + "li-103,Acme Summer,Acme Media,2026-11-01,2026-11-30,15000,20\n", terms="ad_server"),
    "one_short_one_over": c(
        ads(A, B), {"payable": {"Acme Media": 300, "Northwind Video": 200}, "owed": {"li-101": 2000}, "extra": {"li-102": 10000}},
        io=IO_HEAD + IO_A.replace("30000", "32000") + IO_B.replace("60000", "50000"), terms="ad_server"),
    "short_and_over_do_not_cancel": c(
        ads(A, C), {"payable": {"Acme Media": 500}, "owed": {"li-101": 5000}, "extra": {"li-103": 5000}},
        io=IO_HEAD + IO_A.replace("30000", "35000") + "li-103,Acme Summer,Acme Media,2026-11-01,2026-11-30,10000,20\n", terms="ad_server"),
    "one_day_flight": c(
        ads(A, days=[15]), {"payable": {"Acme Media": 10}, "owed": {}, "status": "ready"},
        io=IO_HEAD + IO_A.replace("2026-11-01,2026-11-30,30000", "2026-11-15,2026-11-15,1000"), terms="ad_server"),
    "starts_mid_month_runs_on": c(
        ads(A, days=range(16, 31)), {"payable": {"Acme Media": 150}, "owed": {}, "status": "ready"},
        io=IO_HEAD + IO_A.replace("2026-11-01,2026-11-30,30000", "2026-11-16,2027-01-15,60000"), terms="ad_server"),
    "ended_mid_month_short": c(
        ads(A, days=range(1, 11)), {"payable": {"Acme Media": 100}, "owed": {"li-101": 2500}, "credit": {"li-101": 25}},
        io=IO_HEAD + IO_A.replace("2026-11-30,30000", "2026-11-10,12500"), terms="ad_server"),
    "ran_before_the_start_date": c(
        ads(A), {"payable": {"Acme Media": 250}, "billable": {"li-101": 25000}, "owed": {}},
        io=IO_HEAD + IO_A.replace("2026-11-01,2026-11-30,30000", "2026-11-06,2026-11-30,25000"), terms="ad_server"),
    "flight_ended_last_month": c(
        ads(B), {"payable": {"Northwind Video": 240}, "missing": [], "owed": {}},
        io=IO_HEAD + IO_B + "li-101,Acme Spring,Acme Media,2026-10-01,2026-10-31,99000,10\n", terms="ad_server"),
    "goal_met_across_two_months": c(
        ads(A, days=range(22, 32), month=10) + ads(A, head=False), {"payable": {"Acme Media": 300}, "owed": {}, "extra": {}, "status": "ready"},
        io=IO_HEAD + IO_A.replace("2026-11-01", "2026-10-22").replace("30000", "40000"), terms="ad_server"),
    "goal_passed_mid_month": c(
        ads(B, days=range(17, 32), month=10) + ads(B, head=False), {"payable": {"Northwind Video": 200}, "extra": {"li-102": 10000}},
        io=IO_HEAD + IO_B.replace("2026-11-01", "2026-10-17").replace("60000", "80000"), terms="ad_server"),
    "nothing_delivered": c(
        ads(B), {"payable": {"Acme Media": None, "Northwind Video": 240}, "missing": ["Acme Spring"]},
        io=IO_HEAD + IO_A + IO_B, terms="ad_server"),
    "free_line": c(
        ads(("li-101", 1000, 0)), {"payable": {"Acme Media": 0}, "owed": {}, "status": "ready"},
        io=IO_HEAD + IO_A.replace("30000,10", "30000,0"), terms="ad_server"),
    "no_end_date": c(
        ads(A), {"payable": {"Acme Media": 300}, "owed": {}},
        io=IO_HEAD + IO_A.replace("2026-11-30,30000", ",90000"), terms="ad_server"),
    "no_advertiser_column": c(
        ads(A), {"payable": {"Acme Spring": 300}, "status": "ready"},
        io="Line item ID,Line item,Start date,End date,Impressions,CPM\nli-101,Acme Spring,2026-11-01,2026-11-30,30000,10\n", terms="ad_server"),
    "same_line_twice_on_the_io": c(
        ads(A), {"payable": {"Acme Media": 300}, "missing": ["Acme Spring"], "status": "needs files"},
        io=IO_HEAD + IO_A + IO_A, terms="ad_server"),
    "unpaid_house_delivery_is_ignored": c(
        ads(A, ("tag-202", 500, 0)), {"payable": {"Acme Media": 300}, "missing": [], "status": "ready"},
        io=IO_HEAD + IO_A, terms="ad_server"),
    "fractional_cpm": c(
        ads(A), {"payable": {"Acme Media": 217.5}}, io=IO_HEAD + IO_A.replace("30000,10", "30000,7.25"), terms="ad_server"),
    "leap_to_a_shorter_month": c(
        ads(A, days=range(1, 32), month=10), {"payable": {"Acme Media": 310}, "status": "ready", "owed": {}}, month="2026-10",
        io=IO_HEAD + IO_A.replace("2026-11-01,2026-11-30,30000", "2026-10-01,2026-10-31,31000"), terms="ad_server"),
    # ------------------------------------------------------------ whose count
    "gap_just_over_the_tolerance": c(
        ads(A), {"payable": {"Acme Media": 267}, "owed": {"li-101": 3300}},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 890))]),
    "zero_tolerance": c(
        ads(A), {"payable": {"Acme Media": 297}}, io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 990))], tolerance=0),
    "partner_terms_and_a_cap": c(
        ads(A), {"payable": {"Acme Media": 250}, "extra": {"li-101": 3500}},
        io=IO_HEAD + IO_A.replace("30000", "25000"), partner_reports=[counts(("li-101", 950))], terms="partner"),
    "partner_terms_partner_higher_makes_the_goal": c(
        ads(A), {"payable": {"Acme Media": 330}, "owed": {}},
        io=IO_HEAD + IO_A.replace("30000", "33000"), partner_reports=[counts(("li-101", 1100))], terms="partner"),
    "each_line_judged_alone": c(
        ads(A, B), {"payable": {"Acme Media": 210, "Northwind Video": 240}},
        io=IO_HEAD + IO_A + IO_B, partner_reports=[counts(("li-101", 700), ("li-102", 1980))]),
    "one_line_without_a_report": c(
        ads(A, B), {"payable": {"Acme Media": 300, "Northwind Video": 240}, "missing": ["Northwind Launch"]},
        io=IO_HEAD + IO_A + IO_B, partner_reports=[counts(("li-101", 1000))]),
    "report_covers_only_the_flight": c(
        ads(A), {"payable": {"Acme Media": 100}, "missing": [], "status": "ready"},
        io=IO_HEAD + IO_A.replace("2026-11-30,30000", "2026-11-10,10000"),
        partner_reports=[counts(("li-101", 1000), days=range(1, 11))], terms="partner"),
    "report_with_a_hole_in_it": c(
        ads(A), {"payable": {"Acme Media": 300}, "missing": ["Acme Spring"], "status": "needs files"},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 1000), days=[*range(1, 10), *range(13, 31)])]),
    "report_runs_past_the_month": c(
        ads(A), {"payable": {"Acme Media": 285}, "missing": []}, io=IO_HEAD + IO_A, terms="partner",
        partner_reports=[counts(("li-101", 950)) + "2026-12-01,li-101,950\n2026-12-02,li-101,950\n"]),
    "monthly_total_without_dates": c(
        ads(A), {"payable": {"Acme Media": 270}, "missing": []}, io=IO_HEAD + IO_A, terms="partner",
        partner_reports=["Placement ID,Impressions\nli-101,27000\n"]),
    "report_split_by_device": c(
        ads(A), {"payable": {"Acme Media": 285}}, io=IO_HEAD + IO_A, terms="partner",
        partner_reports=["Date,Placement ID,Device,Impressions\n" + "".join(
            f"2026-11-{d:02d},li-101,mobile,600\n2026-11-{d:02d},li-101,desktop,350\n" for d in NOV)]),
    "ad_server_terms_ignore_the_partner": c(
        ads(A), {"payable": {"Acme Media": 300}, "owed": {}, "status": "ready"},
        io=IO_HEAD + IO_A, partner_reports=[counts(("li-101", 500))], terms="ad_server"),
    # ------------------------------------------------------------ exchanges
    "exchange_agrees": c(
        ads(Y), {"payable": {"Fabrikam Marketplace": 90}, "missing": [], "status": "ready"}, partner_reports=[rep(Y)]),
    "exchange_pays_more_than_we_counted": c(
        ads(Y), {"payable": {"Fabrikam Marketplace": 99}, "estimated": 90}, partner_reports=[rep(("tag-202", 1100, 3))]),
    "exchange_pays_a_lower_price": c(
        ads(Y), {"payable": {"Fabrikam Marketplace": 75}}, partner_reports=[rep(("tag-202", 1000, 2.5))]),
    "exchange_report_stops_early": c(
        ads(Y), {"payable": {"Fabrikam Marketplace": 60}, "missing": ["Fabrikam Marketplace"], "status": "needs files"},
        partner_reports=[rep(Y, days=range(1, 21))]),
    "exchange_in_euros": c(
        ads(Y), {"payable": {"Fabrikam Marketplace": 81}},
        partner_reports=[rep(("tag-202", 900, 2.7)).replace("Spend", "Spend (EUR)")]),
    "exchange_and_direct_together": c(
        ads(A, X), {"payable": {"Acme Media": 300, "Contoso Exchange": 171}, "total": 471, "status": "ready"},
        io=IO_HEAD + IO_A, partner_reports=[rep(("tag-201", 2850, 2)), counts(("li-101", 980))]),
    "exchange_without_a_report": c(
        ads(X, Y), {"payable": {"Contoso Exchange": 180, "Fabrikam Marketplace": None}, "total": 180, "missing": ["Fabrikam Marketplace"]},
        partner_reports=[rep(X)]),
    "exchange_named_not_numbered": c(
        ads(X), {"payable": {"Contoso Exchange": 180}, "status": "ready"},
        partner_reports=[rep(X).replace("Deal ID", "Deal name").replace("tag-201", "Contoso Exchange")]),
    # ------------------------------------------------------------ payments
    "two_exchanges_one_short": c(
        ads(X, Y), {"diff": {"Contoso Exchange": 0, "Fabrikam Marketplace": -30}, "status": "disputed", "paid": 240},
        partner_reports=[rep(X, Y)], payments=PAY_HEAD + "Contoso Exchange,2026-11,180,,180\nFabrikam Marketplace,2026-11,60,,60\n"),
    "client_with_two_lines_pays_once": c(
        ads(A, C), {"is": {"Acme Media": "settled"}, "paid": 600, "status": "ready"}, terms="ad_server",
        io=IO_HEAD + IO_A + "li-103,Acme Summer,Acme Media,2026-11-01,2026-11-30,15000,20\n",
        payments=PAY_HEAD + "Acme Media,2026-11,600,,600\n"),
    "one_of_two_line_payments_missing": c(
        ads(A, C), {"diff": {"Acme Media": -300}, "is": {"Acme Media": "short"}}, terms="ad_server",
        io=IO_HEAD + IO_A + "li-103,Acme Summer,Acme Media,2026-11-01,2026-11-30,15000,20\n",
        payments="Line item ID,Amount paid\nli-101,300\n"),
    "deduction_in_brackets": c(
        ads(X), {"diff": {"Contoso Exchange": -18}, "why": {"Contoso Exchange": CUT}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,162,(18.00),162\n"),
    "deduction_but_confirmed_only": c(
        ads(X), {"is": {"Contoso Exchange": "confirmed short, not paid yet"}, "why": {"Contoso Exchange": CUT}, "paid": None},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,150,30,\n"),
    "paid_less_than_confirmed": c(
        ads(X), {"diff": {"Contoso Exchange": -60}, "is": {"Contoso Exchange": "short"}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,180,,120\n"),
    "paid_too_much": c(
        ads(X), {"diff": {"Contoso Exchange": 45}, "is": {"Contoso Exchange": "over"}, "why": {"Contoso Exchange": "unexplained"}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,225,,225\n"),
    "refund_row_is_netted": c(
        ads(X), {"paid": 180, "is": {"Contoso Exchange": "settled"}}, partner_reports=[rep(X)],
        payments=PAY_HEAD + "Contoso Exchange,2026-11,,,200\nContoso Exchange,2026-11,,,-20\n"),
    "all_payments_for_other_months": c(
        ads(X), {"paid": None, "is": {"Contoso Exchange": "no payment record"}, "missing": ["Contoso Exchange"]},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-10,180,,180\n"),
    "payment_name_a_little_different": c(
        ads(X), {"paid": 180, "is": {"Contoso Exchange": "settled"}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "CONTOSO EXCHANGE LLC,2026-11,180,,180\n"),
    "payment_without_a_month_column": c(
        ads(X), {"paid": 180, "is": {"Contoso Exchange": "settled"}, "status": "ready"},
        partner_reports=[rep(X)], payments="Partner,Amount\nContoso Exchange,180\n"),
    "two_dollars_short_on_a_big_bill": c(
        ads(("li-101", 100000, 10)), {"is": {"Acme Media": "settled"}, "diff": {"Acme Media": -2}}, terms="ad_server",
        io=IO_HEAD + IO_A.replace("30000", "3000000"), payments=PAY_HEAD + "Acme Media,2026-11,29998,,29998\n"),
    "two_dollars_short_on_a_small_bill": c(
        ads(X), {"is": {"Contoso Exchange": "short"}, "diff": {"Contoso Exchange": -2}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,178,,178\n"),
    "payment_waits_for_a_report": c(
        ads(X), {"diff": {"Contoso Exchange": None}, "is": {"Contoso Exchange": "needs files"}, "paid": 180},
        payments=PAY_HEAD + "Contoso Exchange,2026-11,180,,180\n"),
    # ------------------------------------------------------------ how files are written
    "tabs_from_a_spreadsheet": c(
        ads(A), {"payable": {"Acme Media": 300}, "paid": 300, "status": "ready"}, terms="ad_server",
        io=(IO_HEAD + IO_A).replace(",", "\t"), payments=(PAY_HEAD + "Acme Media,2026-11,300,,300\n").replace(",", "\t")),
    "other_column_names": c(
        ads(A), {"payable": {"Acme Media": 300}, "paid": 300}, terms="ad_server",
        io="Placement,Client,Flight start,Flight end,Booked impressions,Net CPM (USD)\nAcme Spring,Acme Media,2026-11-01,2026-11-30,30000,10\n",
        payments="Customer,Billing period,Amount received (USD)\nAcme Media,11/2026,300\n"),
    "us_dates": c(
        ads(A), {"payable": {"Acme Media": 200}}, terms="ad_server",
        io=IO_HEAD + IO_A.replace("2026-11-01,2026-11-30", "11/11/2026,11/30/2026")),
    "dashes_for_unknown": c(
        ads(X), {"paid": None, "is": {"Contoso Exchange": "confirmed, not paid yet"}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,180,-,-\n"),
    "payment_dates_as_the_month": c(
        ads(X), {"paid": 180}, partner_reports=[rep(X)],
        payments=PAY_HEAD + "Contoso Exchange,2026-11-30,180,,180\nContoso Exchange,2026-10-31,70,,70\n"),
    "millions_with_commas": c(
        ads(("li-101", 100000, 10)), {"payable": {"Acme Media": 25000}, "extra": {"li-101": 500000}}, terms="ad_server",
        io=IO_HEAD + IO_A.replace("30000", '"2,500,000"')),
    "price_in_a_name": c(
        ads(X), {"paid": 180, "is": {"Contoso Exchange": "settled"}}, partner_reports=[rep(X)],
        payments="Partner,Note,Amount paid\nContoso Exchange,wire of EUR account,180\n"),
    "european_partner_report": c(
        ads(X), {"payable": {"Contoso Exchange": 171}},
        partner_reports=["Date;Deal ID;Impressions;Spend\n" + "".join(f"{d:02d}.11.2026;tag-201;2.850;5,70\n" for d in NOV)]),
    # ------------------------------------------------------------ added after "nothing_delivered" was wrong
    "lost_line_of_a_client_with_another": c(
        ads(A), {"payable": {"Acme Media": None}, "total": None, "missing": ["Acme Winter"], "billable": {"li-101": 30000, None: None}},
        io=IO_HEAD + IO_A + "li-900,Acme Winter,Acme Media,2026-11-01,2026-11-30,5000,8\n", terms="ad_server"),
    "lost_line_and_its_payment": c(
        ads(A), {"is": {"Acme Media": "settled", "Tailspin Toys": "needs files"}, "paid": 345}, terms="ad_server",
        io=IO_HEAD + IO_A + "li-900,Tailspin Winter,Tailspin Toys,2026-11-01,2026-11-30,5000,9\n",
        payments=PAY_HEAD + "Acme Media,2026-11,300,,300\nTailspin Toys,2026-11,45,,45\n"),
    "io_only_no_delivery": c(
        ads(Y), {"missing": ["Acme Spring"], "payable": {"Acme Media": None, "Fabrikam Marketplace": 90}},
        io=IO_HEAD + IO_A, partner_reports=[rep(Y)]),
    "short_by_a_third": c(
        ads(B), {"owed": {"li-102": 30000}, "credit": {"li-102": 120}, "payable": {"Northwind Video": 240}},
        io=IO_HEAD + IO_B.replace("60000", "90000"), terms="ad_server"),
    "both_short": c(
        ads(A, B), {"owed": {"li-101": 1000, "li-102": 1000}, "credit": {"li-101": 10, "li-102": 4}},
        io=IO_HEAD + IO_A.replace("30000", "31000") + IO_B.replace("60000", "61000"), terms="ad_server"),
    "tripled_the_booking": c(
        ads(B), {"payable": {"Northwind Video": 80}, "extra": {"li-102": 40000}, "owed": {}},
        io=IO_HEAD + IO_B.replace("60000", "20000"), terms="ad_server"),
    "flight_inside_the_month": c(
        ads(B, days=range(5, 26)), {"payable": {"Northwind Video": 168}, "owed": {}, "extra": {}, "status": "ready"},
        io=IO_HEAD + IO_B.replace("2026-11-01,2026-11-30,60000", "2026-11-05,2026-11-25,42000"), terms="ad_server"),
    "ran_both_sides_of_the_flight": c(
        ads(B), {"billable": {"li-102": 20000}, "payable": {"Northwind Video": 80}, "owed": {"li-102": 5000}},
        io=IO_HEAD + IO_B.replace("2026-11-01,2026-11-30,60000", "2026-11-11,2026-11-20,25000"), terms="ad_server"),
    "third_month_of_a_flight": c(
        ads(A, days=range(21, 31), month=9) + ads(A, days=range(1, 32), month=10, head=False) + ads(A, head=False),
        {"payable": {"Acme Media": 300}, "owed": {"li-101": 4000}, "extra": {}},
        io=IO_HEAD + IO_A.replace("2026-11-01", "2026-09-21").replace("30000", "75000"), terms="ad_server"),
    "sponsorship_beside_a_goal": c(
        ads(A, B), {"payable": {"Acme Media": 300, "Northwind Video": 200}, "extra": {"li-102": 10000}},
        io=IO_HEAD + IO_A.replace("30000", "50%") + IO_B.replace("60000", "50000"), terms="ad_server"),
    "december_is_not_in_november": c(
        ads(A) + ads(A, days=range(1, 6), month=12, head=False), {"payable": {"Acme Media": 300}, "extra": {}, "estimated": 300, "status": "ready"},
        io=IO_HEAD + IO_A, terms="ad_server"),
    "partner_far_above_ours": c(
        ads(A), {"payable": {"Acme Media": 450}, "owed": {}, "extra": {}},
        io=IO_HEAD + IO_A.replace("30000", "45000"), partner_reports=[counts(("li-101", 1500))]),
    "lower_terms_equal": c(
        ads(B), {"payable": {"Northwind Video": 240}, "status": "ready"},
        io=IO_HEAD + IO_B, partner_reports=[counts(("li-102", 2000))], terms="lower"),
    "lower_terms_make_good": c(
        ads(B), {"payable": {"Northwind Video": 216}, "owed": {"li-102": 6000}},
        io=IO_HEAD + IO_B, partner_reports=[counts(("li-102", 1800))], terms="lower"),
    "narrow_tolerance": c(
        ads(B), {"payable": {"Northwind Video": 228}, "owed": {"li-102": 3000}},
        io=IO_HEAD + IO_B, partner_reports=[counts(("li-102", 1900))], tolerance=0.03),
    "partner_counted_nothing_on_quiet_days": c(
        ads(B, days=range(1, 30)) + "2026-11-30,li-102,Northwind Launch,100,0.40\n",
        {"missing": [], "payable": {"Northwind Video": 232}}, terms="partner",
        io=IO_HEAD + IO_B.replace("60000", "58000"), partner_reports=[counts(("li-102", 2000), days=range(1, 30))]),
    "reports_in_two_files_by_line": c(
        ads(A, B), {"payable": {"Acme Media": 285, "Northwind Video": 234}, "missing": []}, terms="partner",
        io=IO_HEAD + IO_A + IO_B, partner_reports=[counts(("li-101", 950)), counts(("li-102", 1950))]),
    "flight_clips_the_partner_too": c(
        ads(A), {"payable": {"Acme Media": 180}, "owed": {"li-101": 2000}}, terms="partner",
        io=IO_HEAD + IO_A.replace("2026-11-30,30000", "2026-11-20,20000"), partner_reports=[counts(("li-101", 900))]),
    "partner_total_line": c(
        ads(X), {"payable": {"Contoso Exchange": 180}, "unmatched": [], "status": "ready"},
        partner_reports=[rep(X) + "Total,,90000,180\n"]),
    "three_exchanges_in_one_file": c(
        ads(X, Y, C), {"payable": {"Contoso Exchange": 180, "Fabrikam Marketplace": 90, "Acme Summer": 270}, "total": 540},
        partner_reports=[rep(X, Y, ("li-103", 450, 20))]),
    "exchange_spend_in_pounds": c(
        ads(X), {"payable": {"Contoso Exchange": 162}},
        partner_reports=[rep(("tag-201", 2700, 1.5)).replace("Spend", "Spend (GBP)")]),
    "two_unknown_deals": c(
        ads(X), {"unmatched": ["PMP-88", "PMP-77"], "payable": {"Contoso Exchange": 180}},
        partner_reports=[rep(X) + "2026-11-03,PMP-77,500,4.00\n2026-11-03,PMP-88,900,4.00\n"]),
    "exchange_gross_and_net": c(
        ads(X), {"payable": {"Contoso Exchange": 144}},
        partner_reports=["Date,Deal ID,Gross impressions,Net impressions,Gross revenue,Net revenue\n" + "".join(
            f"2026-11-{d:02d},tag-201,3000,2900,6.00,4.80\n" for d in NOV)]),
    "client_short_and_exchange_fine": c(
        ads(A, X), {"diff": {"Acme Media": -100, "Contoso Exchange": 0}, "paid": 380, "status": "disputed"}, terms="ad_server",
        io=IO_HEAD + IO_A, partner_reports=[rep(X)],
        payments=PAY_HEAD + "Acme Media,2026-11,200,,200\nContoso Exchange,2026-11,180,,180\n"),
    "two_deductions_added": c(
        ads(X), {"diff": {"Contoso Exchange": -30}, "why": {"Contoso Exchange": CUT}}, partner_reports=[rep(X)],
        payments=PAY_HEAD + "Contoso Exchange,2026-11,90,20,90\nContoso Exchange,2026-11,60,10,60\n"),
    "deduction_larger_than_the_gap": c(
        ads(X), {"diff": {"Contoso Exchange": -10}, "why": {"Contoso Exchange": "unexplained"}}, partner_reports=[rep(X)],
        payments=PAY_HEAD + "Contoso Exchange,2026-11,170,25,170\n"),
    "deduction_with_no_amounts": c(
        ads(X), {"diff": {"Contoso Exchange": None}, "is": {"Contoso Exchange": "no payment record"}},
        partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,,20,\n"),
    "paid_in_full_after_a_wide_gap": c(
        ads(A), {"payable": {"Acme Media": 210}, "is": {"Acme Media": "settled"}, "status": "ready"},
        io=IO_HEAD + IO_A.replace("30000", "21000"), partner_reports=[counts(("li-101", 700))],
        payments=PAY_HEAD + "Acme Media,2026-11,210,,210\n"),
    "make_good_does_not_change_the_bill": c(
        ads(A), {"is": {"Acme Media": "settled"}, "owed": {"li-101": 6000}, "status": "ready"}, terms="ad_server",
        io=IO_HEAD + IO_A.replace("30000", "36000"), payments=PAY_HEAD + "Acme Media,2026-11,300,,300\n"),
    "partner_named_like_a_line": c(
        ads(X, Y), {"paid": 270, "unknown": [], "is": {"Contoso Exchange": "settled", "Fabrikam Marketplace": "settled"}},
        partner_reports=[rep(X, Y)], payments="Payer,Period,Payout\nFabrikam Marketplace,2026/11,90\nContoso Exchange,202611,180\n"),
    "pipes_and_quotes": c(
        ads(A), {"payable": {"Acme Media": 300}, "status": "ready"}, terms="ad_server",
        io=(IO_HEAD + IO_A).replace(",", "|").replace("Acme Spring", '"Acme Spring"')),
    "written_out_dates": c(
        ads(A), {"payable": {"Acme Media": 100}, "owed": {}}, terms="ad_server",
        io=IO_HEAD + IO_A.replace("2026-11-01,2026-11-30,30000", "1 Nov 2026,10 Nov 2026,10000")),
    "swiss_style_thousands": c(
        ads(X), {"paid": 180}, partner_reports=[rep(X)], payments="Partner,Amount paid\nContoso Exchange,USD 180.00\n"),
    "month_with_a_short_year": c(
        ads(X), {"paid": 180}, partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,Nov-26,180,,180\nContoso Exchange,Dec-26,5,,5\n"),
    "status_line_under_the_table": c(
        ads(A), {"payable": {"Acme Media": 300}, "missing": [], "status": "ready"}, terms="ad_server",
        io=IO_HEAD + IO_A + "Grand total,,,,,30000,300\n"),
}  # fmt: skip


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str) -> None:
    run, want = FIRST[name]
    got = view(run())
    assert {k: got[k] for k in want} == want


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str) -> None:
    run, want = HELD_BACK[name]
    got = view(run())
    assert {k: got[k] for k in want} == want
