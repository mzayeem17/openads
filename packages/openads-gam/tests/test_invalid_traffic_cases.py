"""Known answers for the invalid-traffic watch, on the fake Ad Manager. "Yesterday" is 2026-11-18.

Every case states the flags expected as ``(type, who)`` and any figures, worked out by hand from these rules:

* a deduction is flagged at 5% of earnings, or when it is at least twice the earlier share and one point more;
* a site is flagged when 30% of its Ad Exchange revenue is purchased, from 10,000 impressions;
* an ad unit is flagged when 5% of its requests are rejected, from 10,000 requests.

``FIRST`` may be fixed against; ``HELD_BACK`` was written before the tool ran on it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from gam_world import Net

Case = tuple[Callable[[], Net], dict[str, Any], dict[str, Any]]
OLD = ("2026-07", "2026-08", "2026-09")


def net(*steps: tuple[Any, ...], currency: str = "USD", **refuse: int) -> Callable[[], Net]:
    """Steps: ("earned", month, name, total, cut), ("source", site, label, imps, revenue), …"""

    def build() -> Net:
        n = Net(currency=currency)
        n.refuse = {k.replace("m2026_", "2026-"): v for k, v in refuse.items()}
        for name, *args in steps:
            extra = args.pop() if args and isinstance(args[-1], dict) else {}
            getattr(n, name)(*args, **extra)
        return n

    return build


def past(name: str, total: float, cut: float | None) -> list[tuple[Any, ...]]:
    """The same figures in each of the three earlier months."""
    return [("earned", m, name, total, cut) for m in OLD]


def e(
    name: str, total: float, cut: float | None, month: str = "2026-10", **k: str
) -> tuple[Any, ...]:
    return ("earned", month, name, total, cut, k)


def src(site: str, bought: float, organic: float, imps: float = 100_000) -> list[tuple[Any, ...]]:
    return [
        ("source", site, "Purchased", imps / 2, bought),
        ("source", site, "Organic", imps / 2, organic),
    ]


def view(out: dict[str, Any]) -> dict[str, Any]:
    rows = {d["publisher"]: d for d in out["deductions"]}
    t = out.get("traffic_source", {})
    q = out.get("rejected_requests", {})
    return {
        "flags": sorted(
            (f["type"], f.get("publisher") or f.get("site") or f.get("ad_unit"))
            for f in out["findings"]
        ),
        "first": out["findings"][0]["type"] if out["findings"] else None,
        "total": {m["currency"]: m["amount"] for m in out["deducted_total"]},
        "share": {k: v["share_of_earnings"] for k, v in rows.items()},
        "earlier": {k: v["earlier_share"] for k, v in rows.items()},
        "past": {k: v["earlier_months"] for k, v in rows.items()},
        "deducted": {k: v["deducted"] and v["deducted"]["amount"] for k, v in rows.items()},
        "missing": out["missing_months"],
        "unavailable": sorted(out["unavailable"]),
        "bought": t.get("purchased_revenue", {}).get("amount"),
        "unset": t.get("not_set_share_of_impressions"),
        "bought_share": {s["site"]: s["purchased_share_of_revenue"] for s in t.get("sites", [])},
        "rejected": (q.get("ad_requests"), q.get("rejected")),
        "other_rejected": (q.get("rejected_for_header_bidding"), q.get("rejected_for_mediation")),
        "csv": out["payments_csv"],
        "month": out["month"],
        "notes": len(out["notes"]),
        "quiet": "Nothing stands out" in out["verdict"],
        "too_little": "Too little data" in out["verdict"],
    }


def c(build: Callable[[], Net], want: dict[str, Any], **args: Any) -> Case:
    return build, want, args


A, B, K = "Acme Media", "Northwind Video", "Contoso Kids"
JUMP, HIGH, CLOSED = "deduction_jump", "deduction_high", "publisher_closed"
BUY, REJ, NOEARN = "purchased_traffic", "rejected_requests", "deduction_without_earnings"
CSV = "partner,month,deductions_usd\nGoogle Ad Exchange,2026-10,{}\n"

FIRST: dict[str, Case] = {
    # ------------------------------------------------------------------ deductions
    "steady_small": c(net(*past(A, 1000, 10), e(A, 1000, 10)), {"flags": [], "total": {"USD": 10}, "share": {A: 0.01}, "earlier": {A: 0.01}, "quiet": True}),
    "jump_from_one_to_eight": c(net(*past(A, 1000, 10), e(A, 1000, 80)), {"flags": [(JUMP, A)], "share": {A: 0.08}, "earlier": {A: 0.01}}),
    "jump_from_nothing": c(net(*past(A, 1000, 0), e(A, 1000, 20)), {"flags": [(JUMP, A)], "earlier": {A: 0}}),
    "tiny_first_deduction": c(net(*past(A, 1000, 0), e(A, 1000, 5)), {"flags": [], "total": {"USD": 5}}),
    "exactly_twice_and_one_point": c(net(*past(A, 1000, 10), e(A, 1000, 20)), {"flags": [(JUMP, A)]}),
    "just_under_twice": c(net(*past(A, 1000, 20), e(A, 1000, 39)), {"flags": []}),
    "twice_but_under_a_point": c(net(*past(A, 1000, 4), e(A, 1000, 12)), {"flags": []}),
    "high_and_always_high": c(net(*past(A, 1000, 60), e(A, 1000, 65)), {"flags": [(HIGH, A)], "earlier": {A: 0.06}}),
    "exactly_five_percent": c(net(*past(A, 1000, 40), e(A, 1000, 50)), {"flags": [(HIGH, A)]}),
    "just_under_five": c(net(*past(A, 1000, 40), e(A, 1000, 49)), {"flags": []}),
    "fell": c(net(*past(A, 1000, 90), e(A, 1000, 10)), {"flags": [], "earlier": {A: 0.09}}),
    "none_at_all": c(net(*past(A, 1000, 0), e(A, 1000, 0)), {"flags": [], "total": {"USD": 0}, "csv": CSV.format("0.00")}),
    "no_history_low": c(net(e(A, 1000, 30)), {"flags": [], "earlier": {A: None}, "past": {A: 0}, "missing": ["2026-09", "2026-08", "2026-07"]}),
    "no_history_high": c(net(e(A, 1000, 70)), {"flags": [(HIGH, A)]}),
    "two_children_one_bad": c(net(*past(A, 1000, 10), *past(B, 3000, 30), e(A, 1000, 10), e(B, 3000, 300)), {"flags": [(JUMP, B)], "total": {"USD": 310}, "share": {A: 0.01, B: 0.1}}),
    "new_child_low": c(net(*past(A, 1000, 10), e(A, 1000, 10), e(B, 500, 5)), {"flags": [], "earlier": {A: 0.01, B: None}}),
    "earlier_weighted_by_money": c(net(("earned", "2026-07", A, 9000, 0), ("earned", "2026-08", A, 1000, 100), e(A, 1000, 25)), {"flags": [(JUMP, A)], "earlier": {A: 0.01}, "missing": ["2026-09"]}),
    "unknown_is_not_zero": c(net(*past(A, 1000, 10), e(A, 1000, None)), {"flags": [], "total": {}, "deducted": {A: None}, "share": {A: None}, "csv": None, "notes": 1}),
    "unknown_beside_known": c(net(e(A, 1000, None), e(B, 1000, 10)), {"flags": [], "total": {"USD": 10}, "deducted": {A: None, B: 10}}),
    "unknown_months_left_out_of_history": c(net(("earned", "2026-09", A, 1000, None), ("earned", "2026-08", A, 1000, 10), e(A, 1000, 30)), {"flags": [(JUMP, A)], "earlier": {A: 0.01}, "past": {A: 1}}),
    "deduction_with_no_earnings": c(net(e(A, 0, 40)), {"flags": [(NOEARN, A)], "share": {A: None}, "total": {"USD": 40}}),
    "written_as_a_minus": c(net(*past(A, 1000, -10), e(A, 1000, -80)), {"flags": [(JUMP, A)], "total": {"USD": 80}}),
    "cents": c(net(e(A, 1234.56, 12.34)), {"flags": [], "total": {"USD": 12.34}, "share": {A: 0.01}, "csv": CSV.format("12.34")}),
    "two_delegation_types": c(net(e(A, 1000, 10), e(A, 1000, 90, kind="MANAGE_ACCOUNT")), {"flags": [(HIGH, A)], "share": {A: 0.05}, "total": {"USD": 100}}),
    "two_currencies_not_added": c(net(e(A, 1000, 10), e(B, 1000, 20, currency="EUR")), {"flags": [], "total": {"USD": 10, "EUR": 20}, "csv": CSV.format("10.00")}),
    "month_not_ready": c(net(*past(A, 1000, 10)), {"flags": [], "unavailable": ["deductions", "rejected_requests", "traffic_source"], "too_little": True}),
    "not_an_mcm_network": c(net(*src("acme.example", 10, 90), mcm=400), {"flags": [], "unavailable": ["deductions", "rejected_requests"], "bought": 10, "quiet": True}),
    "no_history_asked_for": c(net(*past(A, 1000, 10), e(A, 1000, 40)), {"flags": [], "earlier": {A: None}, "missing": []}, earlier_months=0),
    "one_month_back": c(net(("earned", "2026-08", A, 1000, 0), ("earned", "2026-09", A, 1000, 30), e(A, 1000, 40)), {"flags": [], "earlier": {A: 0.03}}, earlier_months=1),
    "named_month": c(net(("earned", "2026-08", A, 1000, 80), ("earned", "2026-07", A, 1000, 10)), {"flags": [(JUMP, A)], "month": "2026-08", "missing": ["2026-06", "2026-05"]}, month="2026-08"),
    # ------------------------------------------------------------------ publisher status
    "closed_for_invalid_activity": c(net(("child", K, "CLOSED_INVALID_ACTIVITY"), ("child", A)), {"flags": [(CLOSED, K)]}),
    "closed_for_policy": c(net(("child", K, "CLOSED_POLICY_VIOLATION")), {"flags": [(CLOSED, K)]}),
    "closed_by_themselves": c(net(("child", K, "CLOSED_BY_PUBLISHER"), ("child", A, "PENDING_GOOGLE_APPROVAL")), {"flags": []}),
    "all_approved": c(net(("child", K), ("child", A), e(A, 1000, 5)), {"flags": [], "quiet": True}),
    "closed_and_deducted": c(net(*past(K, 1000, 10), e(K, 1000, 200), ("child", K, "CLOSED_INVALID_ACTIVITY")), {"flags": [(JUMP, K), (CLOSED, K)], "first": JUMP}),
    "children_refused": c(net(e(A, 1000, 5), children=403), {"flags": [], "unavailable": ["publisher_status", "rejected_requests", "traffic_source"]}),
    # ------------------------------------------------------------------ purchased traffic
    "mostly_purchased": c(net(*src("acme.example", 60, 40)), {"flags": [(BUY, "acme.example")], "bought": 60, "bought_share": {"acme.example": 0.6}}),
    "exactly_thirty": c(net(*src("acme.example", 30, 70)), {"flags": [(BUY, "acme.example")]}),
    "just_under_thirty": c(net(*src("acme.example", 29.9, 70.1)), {"flags": [], "bought": 29.9}),
    "all_organic": c(net(*src("acme.example", 0, 100)), {"flags": [], "bought": 0, "unset": 0}),
    "small_site": c(net(*src("acme.example", 60, 40, imps=9_000)), {"flags": [], "bought_share": {"acme.example": 0.6}}),
    "one_site_of_two": c(net(*src("acme.example", 80, 20), *src("contoso.example", 10, 890)), {"flags": [(BUY, "acme.example")], "bought": 90}),
    "no_label_set": c(net(("source", "acme.example", "Undefined", 100_000, 50)), {"flags": [], "bought": 0, "unset": 1, "notes": 1}),
    "half_without_label": c(net(("source", "acme.example", "Undefined", 50_000, 50), ("source", "acme.example", "Organic", 50_000, 50)), {"flags": [], "unset": 0.5, "notes": 1}),
    "some_without_label": c(net(("source", "acme.example", "Undefined", 40_000, 50), ("source", "acme.example", "Organic", 60_000, 50)), {"flags": [], "unset": 0.4, "notes": 0}),
    "purchased_without_adx": c(net(*src("acme.example", 0, 0)), {"flags": [], "bought_share": {"acme.example": None}}),
    "traffic_outside_the_month": c(net(("source", "acme.example", "Purchased", 50_000, 99, {"on": date(2026, 11, 1)}), *src("acme.example", 10, 90)), {"flags": [], "bought": 10}),
    "sources_refused": c(net(e(A, 1000, 5), sources=400), {"flags": [], "unavailable": ["rejected_requests", "traffic_source"]}),
    # ------------------------------------------------------------------ rejected requests
    "one_unit_rejected": c(net(("requests", "top", 100_000, 12_000), ("requests", "side", 100_000, 100)), {"flags": [(REJ, "top")], "rejected": (200_000, 12_100)}),
    "exactly_five_rejected": c(net(("requests", "top", 100_000, 5_000)), {"flags": [(REJ, "top")]}),
    "just_under_five_rejected": c(net(("requests", "top", 100_000, 4_999)), {"flags": []}),
    "small_unit": c(net(("requests", "top", 9_999, 5_000)), {"flags": [], "rejected": (9_999, 5_000)}),
    "nothing_rejected": c(net(("requests", "top", 100_000, 0)), {"flags": [], "rejected": (100_000, 0)}),
    "header_bidding_and_mediation": c(net(("requests", "top", 100_000, 100, 40, 7)), {"flags": [], "other_rejected": (40, 7)}),
    "navigator_refused": c(net(e(A, 1000, 5), *src("acme.example", 1, 99), navigator=400), {"flags": [], "unavailable": ["rejected_requests"], "quiet": True}),
    # ------------------------------------------------------------------ together
    "everything_clean": c(net(*past(A, 1000, 5), e(A, 1000, 5), ("child", A), *src("acme.example", 5, 95), ("requests", "top", 100_000, 50)), {"flags": [], "unavailable": [], "quiet": True}),
    "everything_wrong": c(net(*past(A, 1000, 5), e(A, 1000, 90), ("child", K, "CLOSED_INVALID_ACTIVITY"), *src("acme.example", 70, 30), ("requests", "top", 100_000, 9_000)), {"flags": [(JUMP, A), (CLOSED, K), (BUY, "acme.example"), (REJ, "top")], "first": JUMP}),
    "empty_network": c(net(), {"flags": [], "too_little": True, "unavailable": ["deductions", "rejected_requests", "traffic_source"]}),
    "euro_network": c(net(e(A, 1000, 10, currency="EUR"), currency="EUR"), {"total": {"EUR": 10}, "csv": CSV.replace("usd", "eur").format("10.00")}),
    "this_month_so_far": c(net(("source", "acme.example", "Purchased", 50_000, 80, {"on": date(2026, 11, 5)})), {"flags": [(BUY, "acme.example")], "month": "2026-11"}, month="this_month"),
}  # fmt: skip

HELD_BACK: dict[str, Case] = {
    "three_children_two_jump": c(net(*past(A, 500, 5), *past(B, 800, 8), *past(K, 100, 1), e(A, 500, 50), e(B, 800, 8), e(K, 100, 9)), {"flags": [(JUMP, A), (JUMP, K)], "total": {"USD": 67}}),
    "bigger_money_first": c(net(*past(A, 1000, 60), *past(B, 9000, 540), e(A, 1000, 60), e(B, 9000, 540), *src("acme.example", 90, 10)), {"flags": [(HIGH, A), (HIGH, B), (BUY, "acme.example")], "first": HIGH}),
    "one_child_grew_same_share": c(net(*past(A, 1000, 20), e(A, 5000, 100)), {"flags": [], "share": {A: 0.02}}),
    "earnings_fell_deduction_same": c(net(*past(A, 1000, 20), e(A, 400, 20)), {"flags": [(JUMP, A)], "share": {A: 0.05}}),
    "steady_at_four": c(net(*past(A, 1000, 40), e(A, 1000, 40)), {"flags": [], "quiet": True}),
    "all_of_it_taken": c(net(*past(A, 1000, 10), e(A, 1000, 1000)), {"flags": [(JUMP, A)], "share": {A: 1}}),
    "jump_above_and_high": c(net(*past(A, 1000, 30), e(A, 1000, 60)), {"flags": [(JUMP, A)]}),
    "high_not_quite_double": c(net(*past(A, 1000, 31), e(A, 1000, 60)), {"flags": [(HIGH, A)]}),
    "two_known_months": c(net(("earned", "2026-09", A, 1000, 10), ("earned", "2026-07", A, 1000, 10), e(A, 1000, 15)), {"flags": [], "past": {A: 2}, "missing": ["2026-08"]}),
    "one_old_month_refused": c(net(*past(A, 1000, 10), e(A, 1000, 80), m2026_08=400), {"flags": [(JUMP, A)], "past": {A: 2}, "missing": ["2026-08"]}),
    "child_left": c(net(*past(A, 1000, 10), *past(B, 1000, 10), e(A, 1000, 10)), {"flags": [], "share": {A: 0.01}}),
    "child_earned_nothing": c(net(e(A, 0, 0), e(B, 1000, 10)), {"flags": [], "share": {A: None, B: 0.01}, "total": {"USD": 10}}),
    "history_of_zero_earnings": c(net(*past(A, 0, 0), e(A, 1000, 20)), {"flags": [], "earlier": {A: None}, "past": {A: 0}}),
    "currency_changed": c(net(*[(*x, {"currency": "EUR"}) for x in past(A, 1000, 10)], e(A, 1000, 40)), {"flags": [], "earlier": {A: None}}),
    "only_foreign_currency": c(net(e(A, 1000, 10, currency="GBP")), {"total": {"GBP": 10}, "csv": None}),
    "unknown_part_of_a_child": c(net(e(A, 1000, 90), e(A, 1000, None, kind="MANAGE_ACCOUNT")), {"flags": [], "deducted": {A: None}, "total": {}}),
    "small_change": c(net(e(A, 10, 0.05)), {"flags": [], "share": {A: 0.005}, "total": {"USD": 0.05}}),
    "very_large": c(net(*past(A, 4_000_000, 40_000), e(A, 5_000_000, 400_000)), {"flags": [(JUMP, A)], "total": {"USD": 400_000}, "share": {A: 0.08}}),
    "accented_name": c(net(e("Fabrikam Médias", 1000, 100)), {"flags": [(HIGH, "Fabrikam Médias")]}),
    "december_looks_back_over_the_year": c(net(("earned", "2026-01", A, 1000, 80), ("earned", "2025-12", A, 1000, 10), ("earned", "2025-11", A, 1000, 10)), {"flags": [(JUMP, A)], "missing": ["2025-10"], "month": "2026-01"}, month="2026-01"),
    "month_in_words": c(net(("earned", "2026-09", A, 1000, 60)), {"flags": [(HIGH, A)], "month": "2026-09"}, month="Sep 2026"),
    "last_month_spelled_out": c(net(e(A, 1000, 60)), {"flags": [(HIGH, A)], "month": "2026-10"}, month="last month"),
    "current_month_without_earnings": c(net(e(A, 1000, 60)), {"flags": [], "month": "2026-11", "unavailable": ["deductions", "rejected_requests", "traffic_source"]}, month="this_month"),
    "six_months_back": c(net(*[("earned", f"2026-{m:02d}", A, 1000, 10) for m in range(4, 10)], e(A, 1000, 10)), {"flags": [], "past": {A: 6}, "missing": []}, earlier_months=6),
    "mcm_forbidden": c(net(e(A, 1000, 90), mcm=403), {"flags": [], "unavailable": ["deductions", "rejected_requests", "traffic_source"], "csv": None}),
    "mcm_refused_children_listed": c(net(("child", K, "CLOSED_INVALID_ACTIVITY"), mcm=400), {"flags": [(CLOSED, K)]}),
    "two_closed": c(net(("child", K, "CLOSED_INVALID_ACTIVITY"), ("child", B, "CLOSED_POLICY_VIOLATION"), ("child", A)), {"flags": [(CLOSED, K), (CLOSED, B)]}),
    "duplicate_account": c(net(("child", K, "DISAPPROVED_DUPLICATE_ACCOUNT"), ("child", B, "DISAPPROVED_INELIGIBLE")), {"flags": []}),
    "closed_no_longer_earning": c(net(e(A, 1000, 5), ("child", K, "CLOSED_INVALID_ACTIVITY")), {"flags": [(CLOSED, K)], "share": {A: 0.005}}),
    "closed_comes_before_purchased": c(net(("child", K, "CLOSED_INVALID_ACTIVITY"), *src("acme.example", 900, 100)), {"flags": [(BUY, "acme.example"), (CLOSED, K)], "first": CLOSED}),
    "all_purchased": c(net(("source", "acme.example", "Purchased", 20_000, 12.5)), {"flags": [(BUY, "acme.example")], "bought": 12.5, "bought_share": {"acme.example": 1}}),
    "label_in_capitals": c(net(("source", "acme.example", "PURCHASED", 20_000, 50), ("source", "acme.example", "ORGANIC", 20_000, 50)), {"flags": [(BUY, "acme.example")], "unset": 0}),
    "blank_label": c(net(("source", "acme.example", "", 20_000, 50)), {"flags": [], "unset": 1, "notes": 1}),
    "purchased_impressions_little_money": c(net(("source", "acme.example", "Purchased", 90_000, 5), ("source", "acme.example", "Organic", 10_000, 95)), {"flags": [], "bought_share": {"acme.example": 0.05}}),
    "few_impressions_much_money": c(net(("source", "acme.example", "Purchased", 10_000, 95), ("source", "acme.example", "Organic", 90_000, 5)), {"flags": [(BUY, "acme.example")]}),
    "exactly_ten_thousand": c(net(*src("acme.example", 50, 50, imps=10_000)), {"flags": [(BUY, "acme.example")]}),
    "days_add_up": c(net(*[("source", "acme.example", s, 5_000, r, {"on": date(2026, 10, d)}) for d in (1, 31) for s, r in (("Purchased", 20), ("Organic", 30))]), {"flags": [(BUY, "acme.example")], "bought": 40}),
    "day_before_the_month": c(net(("source", "acme.example", "Purchased", 50_000, 70, {"on": date(2026, 9, 30)}), *src("acme.example", 1, 99)), {"flags": [], "bought": 1}),
    "three_sites_two_bought": c(net(*src("a.example", 50, 50), *src("b.example", 40, 60), *src("c.example", 1, 99)), {"flags": [(BUY, "a.example"), (BUY, "b.example")], "bought": 91}),
    "unlabelled_dilutes": c(net(("source", "acme.example", "Purchased", 20_000, 20), ("source", "acme.example", "Undefined", 80_000, 80)), {"flags": [], "bought_share": {"acme.example": 0.2}, "notes": 1}),
    "just_under_half_unset": c(net(("source", "a.example", "Undefined", 49_000, 1), ("source", "a.example", "Organic", 51_000, 1)), {"unset": 0.49, "notes": 0}),
    "sources_forbidden": c(net(("requests", "top", 100_000, 10), sources=403), {"flags": [], "unavailable": ["deductions", "traffic_source"], "quiet": True}),
    "two_units_rejected": c(net(("requests", "top", 50_000, 5_000), ("requests", "side", 20_000, 1_000), ("requests", "foot", 80_000, 80)), {"flags": [(REJ, "side"), (REJ, "top")], "rejected": (150_000, 6_080)}),
    "all_rejected": c(net(("requests", "top", 10_000, 10_000)), {"flags": [(REJ, "top")]}),
    "network_low_unit_high": c(net(("requests", "top", 1_000_000, 100), ("requests", "new", 20_000, 20_000)), {"flags": [(REJ, "new")]}),
    "rejections_over_days": c(net(("requests", "top", 6_000, 300), ("requests", "top", 6_000, 300, {"on": date(2026, 10, 30)})), {"flags": [(REJ, "top")], "rejected": (12_000, 600)}),
    "rejections_next_month": c(net(("requests", "top", 50_000, 40_000, {"on": date(2026, 11, 2)}), ("requests", "top", 50_000, 5)), {"flags": [], "rejected": (50_000, 5)}),
    "header_bidding_counts_apart": c(net(("requests", "top", 50_000, 10, 9_000, 8_000)), {"flags": [], "other_rejected": (9_000, 8_000)}),
    "navigator_forbidden": c(net(("child", A), e(A, 1000, 1), navigator=403), {"flags": [], "unavailable": ["rejected_requests", "traffic_source"]}),
    "only_navigator": c(net(("requests", "top", 100_000, 10), mcm=400, sources=400), {"flags": [], "unavailable": ["deductions", "traffic_source"], "quiet": True}),
    "all_refused": c(net(mcm=400, children=400, sources=400, navigator=400), {"flags": [], "too_little": True}),
    "clean_large_network": c(net(*[x for n in (A, B, K) for x in [*past(n, 9000, 45), e(n, 9100, 46), ("child", n)]], *src("a.example", 10, 990), *src("b.example", 0, 500), ("requests", "top", 900_000, 900)), {"flags": [], "quiet": True, "unavailable": [], "total": {"USD": 138}}),
    "clean_then_note_only": c(net(e(A, 1000, 5), ("source", "a.example", "Undefined", 90_000, 100)), {"flags": [], "notes": 1, "quiet": True}),
    "pounds": c(net(*[(*x, {"currency": "GBP"}) for x in past(A, 1000, 10)], e(A, 1000, 100, currency="GBP"), currency="GBP"), {"flags": [(JUMP, A)], "total": {"GBP": 100}, "csv": CSV.replace("usd", "gbp").format("100.00")}),
    "this_month_stops_yesterday": c(net(("source", "a.example", "Purchased", 50_000, 90, {"on": date(2026, 11, 19)}), ("source", "a.example", "Organic", 50_000, 90, {"on": date(2026, 11, 18)})), {"flags": [], "bought": 0}, month="this_month"),
    "february": c(net(("source", "a.example", "Purchased", 50_000, 90, {"on": date(2026, 2, 28)}), ("source", "a.example", "Purchased", 50_000, 90, {"on": date(2026, 3, 1)})), {"flags": [(BUY, "a.example")], "bought": 90}, month="2026-02"),
    "rounding_near_the_line": c(net(*past(A, 1000, 40), e(A, 999.99, 50)), {"flags": [(HIGH, A)]}),
    "deduction_a_cent_short": c(net(*past(A, 1000, 40), e(A, 1000, 49.99)), {"flags": []}),
    "new_child_jump_needs_history": c(net(*past(A, 1000, 10), e(A, 1000, 10), e(K, 1000, 45)), {"flags": [], "earlier": {A: 0.01, K: None}}),
    "zero_month_in_history": c(net(("earned", "2026-07", A, 0, 0), ("earned", "2026-08", A, 1000, 10), ("earned", "2026-09", A, 1000, 10), e(A, 1000, 19)), {"flags": [], "earlier": {A: 0.01}, "past": {A: 2}}),
    "purchase_and_jump": c(net(*past(A, 1000, 10), e(A, 1000, 70), *src("a.example", 500, 500)), {"flags": [(JUMP, A), (BUY, "a.example")], "first": JUMP}),
}  # fmt: skip


def run(case: Case) -> tuple[dict[str, Any], dict[str, Any]]:
    build, want, args = case
    got = view(build().call("gam_invalid_traffic", **args))
    want = {k: sorted(v) if k == "flags" else v for k, v in want.items()}
    return {k: got[k] for k in want}, want


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str) -> None:
    got, want = run(FIRST[name])
    assert got == want


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str) -> None:
    got, want = run(HELD_BACK[name])
    assert got == want
