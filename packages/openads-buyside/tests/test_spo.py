from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from adstxt_manager.check import Context

from openads_buyside import demo
from openads_buyside.spo import ALIASES, audit, collect
from openads_buyside.tables import TableError, read_table

Tool = Callable[[str], Callable[..., dict[str, Any]]]


def run(text: str, **kw: Any) -> dict[str, Any]:
    ctx = Context.create(demo=True)
    try:
        return audit(read_table(text, ALIASES, required=("site", "exchange")), ctx, **kw)
    finally:
        ctx.close()


def path(out: dict[str, Any], site: str, seller: str) -> dict[str, Any]:
    return next(p for p in out["paths"] if p["site"] == site and p.get("seller_id") == seller)


def test_demo_finds_every_planted_problem(tool: Tool) -> None:
    out = tool("supply_path_audit")("demo")
    assert out["verdict"].startswith("2 unauthorised path(s) carrying 662.00 USD")
    assert out["totals"] == {
        "paths": 13,
        "sites": 5,
        "unauthorized": 2,
        "to_drop": 6,
        "long_chains": 1,
    }
    assert path(out, "acme-news.example", "v-777")["status"] == "unauthorized"
    assert path(out, "northwind-sports.example", "333")["action"] == "drop"
    long = path(out, "acme-news.example", "1002")
    assert (
        long["hops"] == 4
        and "long-chain" in long["flags"]
        and "seller-type-mismatch" in long["flags"]
    )
    assert long["status"] == "reseller", "ads.txt says DIRECT but the exchange says INTERMEDIARY"
    assert path(out, "acme-news.example", "1001") | {
        "action": "keep",
        "status": "direct",
        "hops": 1,
    } == path(out, "acme-news.example", "1001")
    assert "schain-incomplete" in path(out, "acme-news.example", "v-777")["flags"]
    assert path(out, "tailspin-travel.example", "pub-88")["action"] == "review"
    assert out["notes"][0].startswith("Demo mode")


def test_spo_list_and_exchange_rollup(tool: Tool) -> None:
    out = tool("supply_path_audit")("demo")
    acme = next(s for s in out["spo_list"] if s["site"] == "acme-news.example")
    assert acme["keep"] == ["ssp-one.example (1001)", "ssp-two.example (pub-77)"]
    assert len(acme["drop"]) == 3 and any("not authorised" in d for d in acme["drop"])
    app = next(s for s in out["spo_list"] if s["site"] == "com.contoso.streaming.tv")
    assert "app" in app["ads_txt"] and app["review"]
    four = next(e for e in out["by_exchange"] if e["exchange"] == "ssp-four.example")
    assert four["keep"] == 0 and four["drop"] == 246.0 and four["unit"] == "USD"


def test_reseller_is_kept_when_there_is_no_direct_path() -> None:
    out = run(
        "Site,Exchange,Publisher ID,Impressions,Spend\nnorthwind-sports.example,video-exchange.example,v-501,100,5\nnorthwind-sports.example,ssp-one.example,1002,100,9\n",
        keep=1,
    )
    kept = path(out, "northwind-sports.example", "v-501")
    assert kept["action"] == "keep" and "no direct path" in kept["why"]
    assert path(out, "northwind-sports.example", "1002")["action"] == "drop"
    assert out["verdict"].startswith("No unauthorised paths. 1 path(s)")


def test_extra_direct_paths_go_to_review_dearest_first() -> None:
    out = run(
        "Site,Exchange,Publisher ID,Impressions,Spend\nnorthwind-sports.example,ssp-one.example,2001,1000,9\nnorthwind-sports.example,ssp-two.example,pub-90,1000,4\n",
        keep=1,
    )
    assert path(out, "northwind-sports.example", "pub-90")["action"] == "keep"
    assert path(out, "northwind-sports.example", "2001")["action"] == "review"


def test_without_seller_id_or_spend_the_check_is_by_exchange() -> None:
    out = run(
        "Domain,SSP,Impressions\nacme-news.example,ssp-one.example,500\nacme-news.example,ssp-four.example,100\nacme-news.example,Mystery SSP,50\n"
    )
    statuses = {p["exchange"]: p["status"] for p in out["paths"]}
    assert statuses == {
        "ssp-one.example": "direct",
        "ssp-four.example": "unauthorized",
        "Mystery SSP": "unknown",
    }
    assert "spend" not in out["paths"][0]
    joined = " ".join(out["notes"])
    assert (
        "no seller / publisher ID column" in joined
        and "shares are by impressions" in joined
        and "Mystery SSP" in joined
    )


def test_exchange_map_and_clean_verdict(tool: Tool) -> None:
    text = "Site,Exchange,Publisher ID,Impressions,Spend\nnorthwind-sports.example,SSP One,2001,100,5\n"
    out = run(text, exchange_map={"ssp one": "ssp-one.example"})
    assert out["verdict"].startswith("Clean:") and out["paths"][0]["status"] == "direct"
    with pytest.raises(ValueError, match="JSON object"):
        tool("supply_path_audit")(text, exchange_map="[1]")
    with pytest.raises(ValueError, match="JSON object"):
        tool("supply_path_audit")(text, exchange_map="{broken")
    with pytest.raises(ValueError, match="at least 1"):
        tool("supply_path_audit")(text, max_sites=0)


def test_max_sites_limits_lookups_and_bad_schain_is_flagged() -> None:
    text = 'Site,Exchange,Publisher ID,Supply Chain,Impressions,Spend\nacme-news.example,ssp-one.example,1001,"garbage",100,9\nnorthwind-sports.example,ssp-one.example,2001,,100,1\n'
    out = run(text, max_sites=1)
    assert any("top 1 of 2 sites" in n for n in out["notes"])
    assert path(out, "northwind-sports.example", "2001")["status"] == "unknown"
    assert "schain-unreadable" in path(out, "acme-news.example", "1001")["flags"]


def test_rows_are_summed_per_path_and_missing_columns_are_named() -> None:
    table = read_table(
        "Site,Exchange,Publisher ID,Impressions,Spend\nA.example,X.example,1,10,1\na.example,x.example,1,5,2\n,x.example,1,5,2\n",
        ALIASES,
    )
    paths = collect(table)
    assert (
        len(paths) == 1
        and paths[0].impressions == 15
        and paths[0].spend == 3
        and paths[0].cpm == 200
    )
    with pytest.raises(TableError, match="no column for: exchange"):
        read_table("Site,Impressions\na.example,1\n", ALIASES, required=("site", "exchange"))
    assert demo.SPO_REPORT.count("\n") > 10
