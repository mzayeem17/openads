"""Known answers for per-bidder prices, on the fake Ad Manager: the review and the guarded price change.

Review cases list every finding expected as ``(who, issue)``. The unit "top" has 100,000 requests a day at 78% fill, with
Kestrel (Open Bidding) paying 2.00; "end" fills 80% at 2.00, so a 1.40 floor for everything is in line and raises nothing.
Change cases apply the change with a confirm token and read what Ad Manager holds afterwards.

``FIRST`` may be fixed against; ``HELD_BACK`` was written before the tools ran on it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from gam_world import Net
from openads_core.connectors.base import ConnectorError
from openads_core.server import all_tools

from openads_gam.product import PRODUCT

DEAD, TIGHT, GAP, OVER = (
    "price_never_applies",
    "bidder_floor_tight",
    "demand_without_price",
    "overlapping_rules",
)
LIMIT, LOW = "near_rule_limit", "floor_well_below_clearing"
K, O = "open:Kestrel", "open:Osprey"  # noqa: E741
ALL6 = "buyers+open+header+sdk+google+dv360"
VIDEO = {"creativeFormatSelector": {"creativeFormat": "VIDEO"}}
DISPLAY = {"creativeFormatSelector": {"creativeFormat": "DISPLAY"}}
BIG = {
    "sizeSelector": {
        "targeted": True,
        "sizes": [{"width": 970, "height": 250, "sizeType": "PIXEL"}],
    }
}

Sub = tuple[Any, ...]


def base() -> tuple[Net, str, str]:
    n = Net()
    top, end = n.unit("contoso-news/home/top"), n.unit("contoso-news/home/end")
    for u, who, imps in ((top, "Kestrel", 78_000), (end, "Osprey", 80_000)):
        n.traffic(u, 100_000)
        line = n.line(
            f"{who} {u}", n.order(f"{who} {u}", who), [u], goal=None, type="PRICE_PRIORITY", cpm=2.0
        )
        n.serve(line, u, imps, (-9, 0), cpm=2.0, channel="Open Bidding", buyer=who)
    return n, top, end


def review(*rules: tuple[Any, ...], extra: int = 0, archived: int = 0) -> Callable[[], Any]:
    """Each rule: (name, units, *prices, options)."""

    def run() -> Any:
        n, top, end = base()
        names = {}
        for name, where, *subs in rules:
            opts = subs.pop() if subs and isinstance(subs[-1], dict) else {}
            names[
                n.prices(name, [{"top": top, "end": end}[w] for w in where.split()], *subs, **opts)
            ] = name
        for i in range(extra):
            n.prices(f"Old {i}", [], ("1", "", 1), status="INACTIVE")
        for i in range(archived):
            n.prices(f"Gone {i}", [], ("1", "", 1), status="ARCHIVED")
        names |= {top: "top", end: "end"}
        out = n.call("gam_pricing_rules_review")
        return sorted(
            (names.get(f.get("pricing_rule_id") or f.get("ad_unit"), "network"), f["issue"])
            for f in out["findings"]
        )

    return run


def change(subs: list[Sub], prices: dict[str, float], **opts: Any) -> Callable[[], Any]:
    """What the rule holds after the change is applied, by price id; or the start of the error."""

    def run() -> Any:
        n, top, _ = base()
        rid = n.prices("Top floors", [top], *subs, **opts)
        tools = {t.name: t.fn for t in all_tools(PRODUCT, n.runtime(writes=True))}
        fn = tools["gam_update_pricing_rule"]
        try:
            dry = fn(rid, prices)
        except ConnectorError as exc:
            assert not n.sent
            return "refused", str(exc)
        assert not n.sent, "the dry run wrote something"
        fn(rid, prices, dry_run=False, confirm_token=dry["confirm_token"])
        held = {s["id"]: money(s) for s in n.raw(rid)["pricingSubrules"]}
        notes = sorted(
            {
                w
                for word in ("no effect", "big step", "any bid", "not active")
                for w in [word]
                if any(word in x for x in dry["diff"]["warnings"])
            }
        )
        return held, notes

    return run


def money(s: dict[str, Any]) -> float | None:
    m = s.get("cpmThreshold")
    return (
        None if m is None else round(int(m.get("units") or 0) + int(m.get("nanos") or 0) / 1e9, 6)
    )


Case = tuple[Callable[[], Any], Any]
R, C = review, change

FIRST: dict[str, Case] = {
    # ------------------------------------------------------------------ the review
    "one_price_for_everything": (R(("A", "top", ("1", "", 1.4))), []),
    "bidder_above_everything": (R(("A", "top", ("1", "", 1.4), ("2", O, 3))), []),
    "bidder_below_everything": (R(("A", "top", ("1", "", 1.4), ("2", O, 1))), [("A", DEAD)]),
    "bidder_equal_to_everything": (R(("A", "top", ("1", "", 1.4), ("2", O, 1.4))), []),
    "channel_below_everything": (R(("A", "top", ("1", "", 1.4), ("2", "header", 1))), [("A", DEAD)]),
    "bidder_below_its_channel": (R(("A", "top", ("1", "", 1.2), ("2", "open", 3), ("3", O, 2))), [("A", DEAD)]),
    "bidder_below_another_channel": (R(("A", "top", ("1", "", 1.2), ("2", "header", 3), ("3", O, 2))), []),
    "google_below_everything": (R(("A", "top", ("1", "", 1.4), ("2", "google", 1))), [("A", DEAD)]),
    "remnant_above_everything": (R(("A", "top", ("1", "", 1.4), ("2", "remnant", 2))), []),
    "video_above_everything": (R(("A", "top", ("1", "", 1.4), ("2", "", 5, "FLOOR", VIDEO))), []),
    "video_below_everything": (R(("A", "top", ("1", "", 1.4), ("2", "", 1, "FLOOR", VIDEO))), [("A", DEAD)]),
    "video_and_display_apart": (R(("A", "top", ("1", "", 1.2), ("2", "", 5, "FLOOR", VIDEO), ("3", "", 2, "FLOOR", DISPLAY))), []),
    "bidder_on_video_only": (R(("A", "top", ("1", "", 1.4), ("2", O, 2), ("3", O, 6, "FLOOR", VIDEO))), []),
    "optimized_everything": (R(("A", "top", ("1", "", None, "OPTIMIZED"), ("2", O, 1))), []),
    "target_everything": (R(("A", "top", ("1", "", 4, "TARGET"), ("2", O, 1))), []),
    "kestrel_floor_at_what_it_pays": (R(("A", "top", ("1", "", 1.4), ("2", K, 2))), [("A", TIGHT)]),
    "kestrel_floor_just_tight": (R(("A", "top", ("1", "", 1.4), ("2", K, 1.8))), [("A", TIGHT)]),
    "kestrel_floor_loose": (R(("A", "top", ("1", "", 1.4), ("2", K, 1.7))), []),
    "osprey_does_not_buy_here": (R(("A", "top", ("1", "", 1.4), ("2", O, 9))), []),
    "only_bidders_priced": (R(("A", "top", ("1", O, 3))), [("A", GAP)]),
    "all_channels_priced": (R(("A", "top", ("1", ALL6 + "+remnant", 1.5))), []),
    "all_but_remnant": (R(("A", "top", ("1", ALL6, 1.5))), [("A", GAP)]),
    "gap_filled_by_another_rule": (R(("A", "top", ("1", O, 3)), ("B", "top end", ("1", "", 1.4))), []),
    "gap_not_filled_elsewhere": (R(("A", "top", ("1", O, 3)), ("B", "end", ("1", "", 1.4))), [("A", GAP)]),
    "gap_partly_filled": (R(("A", "top end", ("1", O, 3)), ("B", "end", ("1", "", 1.4))), [("A", TIGHT), ("A", GAP)]),
    "two_plain_rules": (R(("A", "top", ("1", "", 1.4)), ("B", "top", ("1", "", 1.2))), [("top", OVER)]),
    "bidder_rule_over_a_plain_one": (R(("A", "top", ("1", "", 1.4)), ("B", "top", ("1", O, 3))), []),
    "bidder_rule_under_a_plain_one": (R(("A", "top", ("1", "", 1.4)), ("B", "top", ("1", O, 1))), [("top", OVER)]),
    "two_bidder_rules_apart": (R(("A", "top", ("1", "", 1.4)), ("B", "top", ("1", O, 3)), ("C", "top", ("1", "header:Lamna", 2))), []),
    "same_bidder_twice": (R(("A", "top", ("1", "", 1.4)), ("B", "top", ("1", O, 3)), ("C", "top", ("1", O, 2))), [("top", OVER)]),
    "inactive_rule_ignored": (R(("A", "top", ("1", "", 1.4)), ("B", "top", ("1", O, 1), {"status": "INACTIVE"})), []),
    "different_units": (R(("A", "top", ("1", "", 1.4)), ("B", "end", ("1", "", 1.2))), []),
    "a_hundred_and_seventy_nine": (R(("A", "top", ("1", "", 1.4)), extra=178), []),
    "a_hundred_and_eighty": (R(("A", "top", ("1", "", 1.4)), extra=179), [("network", LIMIT)]),
    "archived_do_not_count": (R(("A", "top", ("1", "", 1.4)), archived=250), []),
    # ------------------------------------------------------------------ the change
    "raise_everything": (C([("1", "", 1.4)], {"everything": 1.5}), ({"1": 1.5}, [])),
    "by_id": (C([("1", "", 1.4), ("2", O, 3)], {"2": 3.3}), ({"1": 1.4, "2": 3.3}, [])),
    "by_full_name": (C([("1", "", 1.4), ("2", O, 3)], {"Open Bidding: Osprey": 2.8}), ({"1": 1.4, "2": 2.8}, [])),
    "by_bidder": (C([("1", "", 1.4), ("2", O, 3)], {"osprey": 2.8}), ({"1": 1.4, "2": 2.8}, [])),
    "word_all": (C([("1", "", 1.4), ("2", O, 3)], {"All": 1.3}), ({"1": 1.3, "2": 3}, [])),
    "two_at_once": (C([("1", "", 1.4), ("2", O, 3)], {"everything": 1.5, "Osprey": 3.5}), ({"1": 1.5, "2": 3.5}, [])),
    "cents": (C([("1", "", 1.4)], {"1": 1.55}), ({"1": 1.55}, [])),
    "target_price": (C([("1", "", 1.4, "TARGET")], {"everything": 1.6}), ({"1": 1.6}, [])),
    "others_keep_their_price": (C([("1", "", 1.4), ("2", O, 3), ("3", "header", 2), ("4", "", None, "OPTIMIZED", VIDEO)], {"3": 2.2}), ({"1": 1.4, "2": 3, "3": 2.2, "4": None}, [])),
    "double": (C([("1", "", 1.4)], {"1": 2.8}), ({"1": 2.8}, ["big step"])),
    "exactly_a_quarter": (C([("1", "", 2)], {"1": 2.5}), ({"1": 2.5}, [])),
    "half": (C([("1", "", 2)], {"1": 1}), ({"1": 1}, ["big step"])),
    "to_zero": (C([("1", "", 1.4)], {"1": 0}), ({"1": 0}, ["any bid"])),
    "sinks_below_everything": (C([("1", "", 1.4), ("2", O, 1.6)], {"2": 1.3}), ({"1": 1.4, "2": 1.3}, ["no effect"])),
    "inactive_rule": (C([("1", "", 1.4)], {"1": 1.5}, status="INACTIVE"), ({"1": 1.5}, ["not active"])),
    "archived_rule": (C([("1", "", 1.4)], {"1": 1.5}, status="ARCHIVED"), ("refused", "archived")),
    "unknown_bidder": (C([("1", "", 1.4), ("2", O, 3)], {"Lamna": 2}), ("refused", "is not a price")),
    "negative": (C([("1", "", 1.4)], {"1": -1}), ("refused", "zero or more")),
    "not_a_number": (C([("1", "", 1.4)], {"1": float("nan")}), ("refused", "zero or more")),
    "no_change": (C([("1", "", 1.4)], {"1": 1.4}), ("refused", "nothing to change")),
    "nothing_given": (C([("1", "", 1.4)], {}), ("refused", "at least one price")),
    "optimized_price": (C([("1", "", None, "OPTIMIZED")], {"everything": 2}), ("refused", "none to change")),
    "same_price_named_twice": (C([("1", "", 1.4), ("2", O, 3)], {"2": 3.1, "Osprey": 3.2}), ("refused", "given twice")),
    "bidder_in_two_prices": (C([("1", "", 1.4), ("2", O, 3), ("3", "header:Osprey", 2)], {"Osprey": 3.2}), ("refused", "more than one")),
}  # fmt: skip

HELD_BACK: dict[str, Case] = {
    "two_bidders_in_one_price_fine": (R(("A", "top", ("1", "", 1.4), ("2", O + "+open:Lamna", 3))), []),
    "two_bidders_in_one_price_dead": (R(("A", "top", ("1", "", 1.4), ("2", O + "+open:Lamna", 1))), [("A", DEAD)]),
    "one_of_two_bidders_dead": (R(("A", "top", ("1", "", 1.2), ("2", O + "+header:Lamna", 2), ("3", "header", 3))), [("A", DEAD)]),
    "two_dead_prices": (R(("A", "top", ("1", "", 1.4), ("2", O, 1), ("3", "sdk", 1.1))), [("A", DEAD), ("A", DEAD)]),
    "dv360_above": (R(("A", "top", ("1", "", 1.4), ("2", "dv360", 4))), []),
    "google_and_dv360_do_not_cover_each_other": (R(("A", "top", ("1", "", 1.2), ("2", "google", 4), ("3", "dv360", 2))), []),
    "buyers_channel_covers_a_buyer": (R(("A", "top", ("1", "", 1.2), ("2", "buyers", 4), ("3", "buyers:Fourth Seat", 3))), [("A", DEAD)]),
    "sdk_bidder_above_channel": (R(("A", "top", ("1", "", 1.2), ("2", "sdk", 2), ("3", "sdk:Lamna", 3))), []),
    "same_name_in_two_channels": (R(("A", "top", ("1", "", 1.2), ("2", "header:Osprey", 4), ("3", O, 2))), []),
    "size_price_above": (R(("A", "top", ("1", "", 1.4), ("2", "", 6, "FLOOR", BIG))), []),
    "size_price_below": (R(("A", "top", ("1", "", 1.4), ("2", "", 0.9, "FLOOR", BIG))), [("A", DEAD)]),
    "size_price_does_not_cover_a_bidder": (R(("A", "top", ("1", "", 1.2), ("2", "", 6, "FLOOR", BIG), ("3", O, 2))), []),
    "bidder_and_everything_same_size": (R(("A", "top", ("1", "", 1.2), ("2", "", 6, "FLOOR", BIG), ("3", O, 5, "FLOOR", BIG))), [("A", DEAD)]),
    "bidder_on_video_below_its_floor": (R(("A", "top", ("1", "", 1.2), ("2", O, 5), ("3", O, 4, "FLOOR", VIDEO))), [("A", DEAD)]),
    "dead_target_is_not_judged": (R(("A", "top", ("1", "", 1.4), ("2", O, 1, "TARGET"))), []),
    "three_layers_in_order": (R(("A", "top", ("1", "", 1.2), ("2", "open", 1.5), ("3", O, 2))), []),
    "three_layers_upside_down": (R(("A", "top", ("1", "", 1.7), ("2", "open", 1.5), ("3", O, 1.2))), [("A", DEAD), ("A", DEAD)]),
    "kestrel_way_above": (R(("A", "top", ("1", "", 1.4), ("2", K, 5))), [("A", TIGHT)]),
    "kestrel_tight_and_sdk_dead": (R(("A", "top", ("1", "", 1.4), ("2", K, 1.9), ("3", "sdk", 1))), [("A", DEAD), ("A", TIGHT)]),
    "kestrel_on_the_other_unit": (R(("A", "end", ("1", "", 1.4), ("2", K, 5))), []),
    "osprey_on_its_own_unit": (R(("A", "end", ("1", "", 1.4), ("2", O, 1.95))), [("A", TIGHT)]),
    "bidder_name_in_other_case": (R(("A", "top", ("1", "", 1.4), ("2", "open:KESTREL", 1.9))), [("A", TIGHT)]),
    "channel_floor_is_not_a_bidder": (R(("A", "top", ("1", "", 1.4), ("2", "open", 1.9))), []),
    "everything_too_low": (R(("A", "top", ("1", "", 0.5), ("2", O, 3))), [("A", LOW)]),
    "only_channel_priced": (R(("A", "top", ("1", "open", 1.4))), [("A", GAP)]),
    "gap_with_a_video_price": (R(("A", "top", ("1", O, 3), ("2", "", 5, "FLOOR", VIDEO))), [("A", GAP)]),
    "optimized_fills_the_gap": (R(("A", "top", ("1", O, 3), ("2", "", None, "OPTIMIZED"))), []),
    "target_fills_the_gap": (R(("A", "top", ("1", O, 3), ("2", "", 2, "TARGET"))), []),
    "two_rules_close_the_gap": (R(("A", "top", ("1", ALL6, 1.5)), ("B", "top", ("1", "remnant", 1.5))), []),
    "network_wide_rule_fills_the_gap": (R(("A", "top", ("1", O, 3)), ("B", "", ("1", "", 1.4))), []),
    "inactive_rule_fills_nothing": (R(("A", "top", ("1", O, 3)), ("B", "top", ("1", "", 1.4), {"status": "INACTIVE"})), [("A", GAP)]),
    "video_only_rule_is_not_a_demand_gap": (R(("A", "top", ("1", "", 5, "FLOOR", VIDEO))), []),
    "layered_rules": (R(("A", "top end", ("1", "", 1.4)), ("B", "top", ("1", "header", 2), ("2", O, 3))), []),
    "half_beaten_rule": (R(("A", "top", ("1", "", 1.4)), ("B", "top", ("1", "header", 2), ("2", O, 1))), [("top", OVER)]),
    "overlap_on_two_units": (R(("A", "top end", ("1", "", 1.4)), ("B", "top end", ("1", O, 1))), [("end", OVER), ("top", OVER)]),
    "equal_rules": (R(("A", "top", ("1", "", 1.4)), ("B", "top", ("1", "", 1.4))), [("top", OVER)]),
    "beaten_by_a_channel_rule": (R(("A", "top", ("1", "", 1.4), ("2", O, 2)), ("B", "top", ("1", "open", 3))), [("top", OVER)]),
    "target_rule_does_not_beat": (R(("A", "top", ("1", "", 1.4)), ("B", "top", ("1", "", 5, "TARGET"))), []),
    "at_the_limit": (R(("A", "top", ("1", "", 1.4)), extra=199), [("network", LIMIT)]),
    "small_network": (R(("A", "top end", ("1", "", 1.4)), extra=20), []),
    # ------------------------------------------------------------------ the change
    "lower_a_channel": (C([("1", "", 1.2), ("2", "header", 2)], {"Header bidding": 1.8}), ({"1": 1.2, "2": 1.8}, [])),
    "google_ads": (C([("1", "", 1.2), ("2", "google", 2)], {"Google Ads": 2.1}), ({"1": 1.2, "2": 2.1}, [])),
    "remnant": (C([("1", "", 1.2), ("2", "remnant", 2)], {"remnant line items": 2.1}), ({"1": 1.2, "2": 2.1}, [])),
    "two_bidders_one_price": (C([("1", "", 1.2), ("2", O + "+open:Lamna", 2)], {"Open Bidding: Osprey, Open Bidding: Lamna": 2.2}), ({"1": 1.2, "2": 2.2}, [])),
    "one_of_two_bidders_named": (C([("1", "", 1.2), ("2", O + "+open:Lamna", 2)], {"Osprey": 2.2}), ("refused", "is not a price")),
    "video_price_by_words": (C([("1", "", 1.2), ("2", "", 6, "FLOOR", VIDEO)], {"everything (video creatives)": 6.6}), ({"1": 1.2, "2": 6.6}, [])),
    "everything_is_not_the_video_price": (C([("1", "", 1.2), ("2", "", 6, "FLOOR", VIDEO)], {"everything": 1.3}), ({"1": 1.3, "2": 6}, [])),
    "size_price": (C([("1", "", 1.2), ("2", O, 6, "FLOOR", BIG)], {"open bidding: osprey (970x250)": 5}), ({"1": 1.2, "2": 5}, [])),
    "from_zero": (C([("1", "", 0)], {"1": 0.5}), ({"1": 0.5}, [])),
    "tenth_of_a_cent": (C([("1", "", 1.4)], {"1": 1.405}), ({"1": 1.405}, [])),
    "raise_everything_over_a_bidder": (C([("1", "", 1.4), ("2", O, 1.5)], {"1": 1.6}), ({"1": 1.6, "2": 1.5}, ["no effect"])),
    "both_above_everything": (C([("1", "", 1.4), ("2", O, 1.6)], {"1": 1.5, "2": 1.7}), ({"1": 1.5, "2": 1.7}, [])),
    "one_same_one_new": (C([("1", "", 1.4), ("2", O, 2)], {"1": 1.4, "2": 2.1}), ({"1": 1.4, "2": 2.1}, [])),
    "infinite": (C([("1", "", 1.4)], {"1": float("inf")}), ("refused", "zero or more")),
    "one_bad_stops_both": (C([("1", "", 1.4), ("2", O, 2)], {"1": 1.5, "2": -3}), ("refused", "zero or more")),
    "large_price": (C([("1", "", 40)], {"1": 45.25}), ({"1": 45.25}, [])),
    "just_over_a_quarter": (C([("1", "", 2)], {"1": 2.51}), ({"1": 2.51}, ["big step"])),
    "price_id_not_there": (C([("1", "", 1.4)], {"9": 2}), ("refused", "is not a price")),
    "optimized_beside_a_floor": (C([("1", "", None, "OPTIMIZED"), ("2", O, 2)], {"Osprey": 2.2}), ({"1": None, "2": 2.2}, [])),
    "optimized_named_beside_a_floor": (C([("1", "", None, "OPTIMIZED"), ("2", O, 2)], {"everything": 1, "Osprey": 2.2}), ("refused", "none to change")),
    "blank_name": (C([("1", "", 1.4), ("2", O, 2)], {"": 2}), ("refused", "is not a price")),
    # ------------------------------------------------------------------ fresh, written after the fix above
    "f_lower_everything_frees_a_bidder": (C([("1", "", 1.6), ("2", O, 1.5)], {"1": 1.4}), ({"1": 1.4, "2": 1.5}, [])),
    "f_already_dead_untouched": (C([("1", "", 1.6), ("2", O, 1.2), ("3", "sdk", 2)], {"3": 2.2}), ({"1": 1.6, "2": 1.2, "3": 2.2}, [])),
    "f_channel_raised_over_bidder": (C([("1", "", 1), ("2", "open", 2), ("3", O, 2.1)], {"2": 2.3}), ({"1": 1, "2": 2.3, "3": 2.1}, ["no effect"])),
    "f_channel_raised_other_bidder_safe": (C([("1", "", 1), ("2", "header", 2), ("3", O, 2.1)], {"2": 2.3}), ({"1": 1, "2": 2.3, "3": 2.1}, [])),
    "f_raise_to_equal": (C([("1", "", 1.4), ("2", O, 1.5)], {"1": 1.5}), ({"1": 1.5, "2": 1.5}, [])),
    "f_raise_over_video": (C([("1", "", 4), ("2", "", 4.5, "FLOOR", VIDEO)], {"1": 4.8}), ({"1": 4.8, "2": 4.5}, ["no effect"])),
    "f_video_raised_does_not_hide_others": (C([("1", "", 1), ("2", "", 4, "FLOOR", VIDEO), ("3", O, 2)], {"2": 4.4}), ({"1": 1, "2": 4.4, "3": 2}, [])),
    "f_big_and_dead": (C([("1", "", 1), ("2", O, 2)], {"1": 3}), ({"1": 3, "2": 2}, ["big step", "no effect"])),
    "f_target_raised_over_a_floor": (C([("1", "", 2, "TARGET"), ("2", O, 2.1)], {"1": 2.4}), ({"1": 2.4, "2": 2.1}, [])),
    "f_zero_and_dead": (C([("1", "", 1), ("2", O, 2)], {"2": 0}), ({"1": 1, "2": 0}, ["any bid", "no effect"])),
    "f_inactive_and_big": (C([("1", "", 1)], {"1": 2}, status="INACTIVE"), ({"1": 2}, ["big step", "not active"])),
    "f_spaces_around_a_name": (C([("1", "", 1), ("2", O, 2)], {"  Osprey ": 2.2}), ({"1": 1, "2": 2.2}, [])),
    "f_everyone": (C([("1", "", 1), ("2", O, 2)], {"everyone": 1.1}), ({"1": 1.1, "2": 2}, [])),
    "f_channel_name_is_not_its_bidder": (C([("1", "", 1), ("2", O, 2)], {"Open Bidding": 2.2}), ("refused", "is not a price")),
    "f_four_prices": (C([("1", "", 1), ("2", O, 2), ("3", "sdk", 2), ("4", "google", 3)], {"1": 1.1, "2": 2.2, "3": 2.1, "4": 3.3}), ({"1": 1.1, "2": 2.2, "3": 2.1, "4": 3.3}, [])),
    "f_minus_cent": (C([("1", "", 1)], {"1": -0.01}), ("refused", "zero or more")),
    "f_quarter_down": (C([("1", "", 2)], {"1": 1.5}), ({"1": 1.5}, [])),
    "f_just_over_a_quarter_down": (C([("1", "", 2)], {"1": 1.49}), ({"1": 1.49}, ["big step"])),
    "f_plain": (R(("A", "top", ("1", "", 1.3))), []),
    "f_plain_both_units": (R(("A", "top end", ("1", "", 1.3))), []),
    "f_layer_of_three_bidders": (R(("A", "top", ("1", "", 1.3), ("2", O, 2), ("3", "open:Lamna", 3), ("4", "header:Lamna", 4))), []),
    "f_first_of_three_dead": (R(("A", "top", ("1", O, 1), ("2", "open:Lamna", 3), ("3", "", 1.3))), [("A", DEAD)]),
    "f_remnant_dead": (R(("A", "top", ("1", "", 1.3), ("2", "remnant", 1.2))), [("A", DEAD)]),
    "f_kestrel_at_the_line": (R(("A", "top", ("1", "", 1.3), ("2", K, 1.79))), []),
    "f_kestrel_in_the_header_too": (R(("A", "top", ("1", "", 1.3), ("2", "header:Kestrel", 1.95))), [("A", TIGHT)]),
    "f_kestrel_twice": (R(("A", "top", ("1", "", 1.3), ("2", K, 1.9), ("3", "sdk:Kestrel", 1.9))), [("A", TIGHT), ("A", TIGHT)]),
    "f_two_units_bidder_rule": (R(("A", "top end", ("1", "", 1.3), ("2", K, 1.5))), []),
    "f_gap_two_rules": (R(("A", "top", ("1", O, 3)), ("B", "end", ("1", "sdk", 3))), [("A", GAP), ("B", GAP)]),
    "f_archived_rule": (R(("A", "top", ("1", "", 1.3)), ("B", "top", ("1", "", 1), {"status": "ARCHIVED"})), []),
    "f_three_plain_rules": (R(("A", "top", ("1", "", 1.4)), ("B", "top", ("1", "", 1.3)), ("C", "top", ("1", "", 1.2))), [("top", OVER)]),
    "f_two_optimized": (R(("A", "top", ("1", "", None, "OPTIMIZED")), ("B", "top", ("1", "", None, "OPTIMIZED"))), []),
    "f_optimized_and_floor": (R(("A", "top", ("1", "", None, "OPTIMIZED")), ("B", "top", ("1", "", 1.3))), []),
    "f_bidder_beats_channel_rule": (R(("A", "top", ("1", "", 1.2), ("2", "open", 2)), ("B", "top", ("1", O, 3))), []),
    "f_video_rule_over_a_plain_one": (R(("A", "top", ("1", "", 1.3)), ("B", "top", ("1", "", 6, "FLOOR", VIDEO))), []),
    "f_video_rule_under_a_plain_one": (R(("A", "top", ("1", "", 1.3)), ("B", "top", ("1", "", 1.1, "FLOOR", VIDEO))), [("top", OVER)]),
    # ------------------------------------------------------------------ fresh again, written before any run
    "g_dv360_below": (R(("A", "top", ("1", "", 1.4), ("2", "dv360", 1))), [("A", DEAD)]),
    "g_sdk_channel_above": (R(("A", "top", ("1", "", 1.4), ("2", "sdk", 2))), []),
    "g_header_bidder_under_header": (R(("A", "top", ("1", "", 1.3), ("2", "header", 4), ("3", "header:Lamna", 2))), [("A", DEAD)]),
    "g_one_buyer_seat_above": (R(("A", "top", ("1", "", 1.3), ("2", "buyers:Fourth Seat", 3))), []),
    "g_two_dead_one_alive": (R(("A", "top", ("1", "", 1.4), ("2", O, 1), ("3", "header", 1.2), ("4", "sdk", 2))), [("A", DEAD), ("A", DEAD)]),
    "g_display_dead_video_alive": (R(("A", "top", ("1", "", 1.3), ("2", "", 5, "FLOOR", VIDEO), ("3", "", 1, "FLOOR", DISPLAY))), [("A", DEAD)]),
    "g_only_the_buyer_of_the_unit_is_tight": (R(("A", "end", ("1", "", 1.4), ("2", O, 1.9), ("3", K, 1.9))), [("A", TIGHT)]),
    "g_osprey_loose_on_its_unit": (R(("A", "end", ("1", "", 1.4), ("2", O, 1.7))), []),
    "g_two_channels_priced": (R(("A", "top", ("1", "sdk+header", 2))), [("A", GAP)]),
    "g_gap_on_both_units": (R(("A", "top end", ("1", "sdk", 3))), [("A", GAP)]),
    "g_two_rules_leave_a_gap": (R(("A", "top", ("1", O, 3)), ("B", "top", ("1", "sdk", 3))), [("A", GAP), ("B", GAP)]),
    "g_two_plain_rules_on_end": (R(("A", "end", ("1", "", 1.4)), ("B", "end", ("1", "", 1.3))), [("end", OVER)]),
    "g_floor_and_target_apart": (R(("A", "top", ("1", "", 1.4)), ("B", "end", ("1", "", 2, "TARGET"))), []),
    "g_over_the_limit": (R(("A", "top", ("1", "", 1.4)), extra=210), [("network", LIMIT)]),
    "g_many_but_some_archived": (R(("A", "top", ("1", "", 1.4)), extra=150, archived=100), []),
    "g_lower_a_bidder": (C([("1", "", 1), ("2", O, 2)], {"2": 1.8}), ({"1": 1, "2": 1.8}, [])),
    "g_halve_a_bidder": (C([("1", "", 1), ("2", O, 4)], {"Osprey": 2}), ({"1": 1, "2": 2}, ["big step"])),
    "g_lower_to_equal": (C([("1", "", 1.4), ("2", O, 1.6)], {"2": 1.4}), ({"1": 1.4, "2": 1.4}, [])),
    "g_sdk_channel": (C([("1", "", 1), ("2", "sdk", 2)], {"2": 2.3}), ({"1": 1, "2": 2.3}, [])),
    "g_inactive_and_dead": (C([("1", "", 1.4), ("2", O, 1.5)], {"1": 1.6}, status="INACTIVE"), ({"1": 1.6, "2": 1.5}, ["no effect", "not active"])),
    "g_everything_to_zero": (C([("1", "", 1), ("2", O, 2)], {"1": 0}), ({"1": 0, "2": 2}, ["any bid"])),
    "g_capital_letters": (C([("1", "", 1.3), ("2", O, 2)], {"EVERYTHING": 1.4}), ({"1": 1.4, "2": 2}, [])),
    "g_minus_infinity": (C([("1", "", 1.4)], {"1": float("-inf")}), ("refused", "zero or more")),
    "g_unknown_id_stops_both": (C([("1", "", 1)], {"1": 1.1, "7": 2}), ("refused", "is not a price")),
    "g_two_unchanged": (C([("1", "", 1.4), ("2", O, 2)], {"1": 1.4, "2": 2}), ("refused", "nothing to change")),
    "g_archived_with_two": (C([("1", "", 1), ("2", O, 2)], {"2": 2.1}, status="ARCHIVED"), ("refused", "archived")),
    "g_over_a_whole_unit": (C([("1", "", 1.99)], {"1": 2.01}), ({"1": 2.01}, [])),
    "g_id_and_word_for_one_price": (C([("1", "", 1.4), ("2", O, 2)], {"1": 1.5, "everything": 1.5}), ("refused", "given twice")),
}  # fmt: skip


def same(got: Any, want: Any) -> bool:
    if want and want[0] == "refused":
        return bool(got[0] == "refused" and want[1] in got[1])
    return bool(got == (sorted(want) if isinstance(want, list) else want))


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str) -> None:
    run, want = FIRST[name]
    assert same(got := run(), want), got


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str) -> None:
    run, want = HELD_BACK[name]
    assert same(got := run(), want), got
