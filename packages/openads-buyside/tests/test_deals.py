from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from openads_buyside.deals import BUYER, PUBLISHER, debug, key
from openads_buyside.tables import read_table

Tool = Callable[[str], Callable[..., dict[str, Any]]]


def run(pub: str, buy: str) -> dict[str, Any]:
    return debug(
        read_table(pub, PUBLISHER, required=("deal_id",)),
        read_table(buy, BUYER, required=("deal_id",)),
    )


def test_demo_places_each_deal(tool: Tool) -> None:
    out = tool("deal_debug")("demo")
    where = {d["deal_id"]: d["lost_at"] for d in out["deals"]}
    assert where == {
        "ACME-PMP-0042": "nothing",
        "NW-PG-7781": "deal ID",
        "CONTOSO-CTV-118": "auction: floor above bid",
        "FAB-PMP-9": "publisher: creative blocked",
        "TT-PMP-55": "buyer: not bidding",
        "LIT-PMP-301": "between the sides: requests not arriving",
        "ADV-PMP-77": "deal ID",
        "WING-PMP-12": "counting: impressions differ",
    }
    by_id = {d["deal_id"]: d for d in out["deals"]}
    assert "'NW-PG-7781', buyer 'NW-PG-7718'" in by_id["NW-PG-7781"]["cause"]
    assert by_id["ADV-PMP-77"]["owner"] == "publisher" and by_id["ADV-PMP-77"]["publisher"] is None
    assert (
        "32.00 USD" in by_id["CONTOSO-CTV-118"]["cause"]
        and "28.00 USD" in by_id["CONTOSO-CTV-118"]["cause"]
    )
    assert by_id["WING-PMP-12"]["impression_gap"] == 0.19
    assert out["verdict"].startswith("7 of 8 deal(s)")
    assert out["shared_report"].count("\n") == 9 and "| NW-PG-7781" in out["shared_report"]


def test_ids_match_ignoring_case_and_spaces_but_not_silently_otherwise() -> None:
    assert key("  Acme-1 ") == "acme-1"
    same = run("Deal ID,Impressions\nACME-1,100\n", "Deal ID,Impressions\n acme-1 ,98\n")
    assert same["deals"][0]["lost_at"] == "nothing" and same["verdict"].startswith("All 1 deal(s)")
    zeros = run("Deal ID,Impressions\nACME-0042,100\n", "Deal ID,Impressions\nacme42,0\n")
    assert (
        zeros["deals"][0]["lost_at"] == "deal ID" and "different IDs" in zeros["deals"][0]["cause"]
    )
    apart = run("Deal ID,Impressions\nAAA-1,100\n", "Deal ID,Impressions\nZZZ-9,0\n")
    assert sorted(d["owner"] for d in apart["deals"]) == ["buyer", "publisher"]


def test_each_step_without_the_demo() -> None:
    pub_h, buy_h = (
        "Deal ID,Bid Requests,Bids,Impressions,Floor,Bids Below Floor",
        "Deal ID,Bid Requests,Bids,Impressions,Avg Bid CPM",
    )
    assert (
        run(f"{pub_h}\nD1,0,0,0,5,0\n", f"{buy_h}\nD1,0,0,0,\n")["deals"][0]["lost_at"]
        == "publisher: no requests sent"
    )
    below = run(f"{pub_h}\nD1,100,90,0,,80\n", f"{buy_h}\nD1,100,90,0,\n")["deals"][0]
    assert below["lost_at"] == "auction: floor above bid" and "80 bid(s)" in below["cause"]
    unknown = run(f"{pub_h}\nD1,100,90,0,,0\n", f"{buy_h}\nD1,100,90,0,\n")["deals"][0]
    assert unknown["lost_at"] == "auction: bids not winning"
    more_buyer = run("Deal ID,Impressions\nD1,70\n", "Deal ID,Impressions\nD1,100\n")["deals"][0]
    assert (
        more_buyer["lost_at"] == "counting: impressions differ"
        and "buyer counts 30.0% more" in more_buyer["cause"]
    )


def test_missing_columns_are_reported_not_guessed() -> None:
    out = run("Deal ID,Impressions\nD1,0\n", "Deal ID,Impressions\nD1,0\n")
    assert out["deals"][0]["lost_at"] == "auction: bids not winning"
    assert any("Not in the reports: publisher bid requests" in n for n in out["notes"])
    assert out["deals"][0]["publisher"]["bid_requests"] is None
    assert "n/a / n/a / 0" in out["shared_report"]


def test_average_bid_is_weighted_and_rows_are_summed() -> None:
    out = run(
        "Deal ID,Bids,Impressions,Floor\nD1,10,0,9\nD1,10,0,9\n",
        "Deal ID,Bids,Impressions,Avg Bid CPM\nD1,900,0,2\nD1,100,0,12\n",
    )
    d = out["deals"][0]
    assert (
        d["buyer"]["avg_bid_cpm"]["amount"] == 3.0
        and d["buyer"]["bids"] == 1000
        and d["publisher"]["bids"] == 20
    )
    assert d["lost_at"] == "auction: floor above bid"


def test_bad_inputs(tool: Tool) -> None:
    with pytest.raises(ValueError, match="buyer_report is required"):
        tool("deal_debug")("Deal ID,Impressions\nD1,1\n")
    with pytest.raises(ValueError, match="no column for: deal_id"):
        tool("deal_debug")("Name,Impressions\nx,1\n", "Deal ID,Impressions\nD1,1\n")
    with pytest.raises(ValueError, match="buyer report has no deal IDs"):
        run("Deal ID,Impressions\nD1,1\n", "Deal ID,Impressions\n,1\n")
    with pytest.raises(ValueError, match="publisher report has no deal IDs"):
        run("Deal ID,Impressions\n,1\n", "Deal ID,Impressions\nD1,1\n")
