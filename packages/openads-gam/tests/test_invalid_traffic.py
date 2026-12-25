"""The invalid-traffic watch: demo story, bad input, and what it hands to the month close."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from gam_world import Net
from openads_core.connectors.base import ConnectorError
from openads_core.runtime import Runtime
from openads_core.tools import all_tools

from openads_gam.product import PRODUCT


def tool(rt: Runtime, name: str) -> Any:
    return {s.name: s.fn for s in all_tools(PRODUCT, rt)}[name]


def test_demo_tells_the_planted_story(rt: Runtime) -> None:
    out = tool(rt, "gam_invalid_traffic")()
    found = [
        (f["type"], f.get("publisher") or f.get("site") or f["ad_unit"].split("/")[0])
        for f in out["findings"]
    ]
    assert out["month"] == "2026-11"
    assert found[:3] == [
        ("deduction_jump", "Northwind Video"),
        ("publisher_closed", "Contoso Kids"),
        ("purchased_traffic", "northwind-video"),
    ]
    assert set(found[3:]) == {("rejected_requests", "fabrikam-living")}
    assert not out["unavailable"] and not out["missing_months"]
    assert out["verdict"].startswith("Google deducted") and "Northwind Video" in out["verdict"]
    nw = next(d for d in out["deductions"] if d["publisher"] == "Northwind Video")
    assert (nw["share_of_earnings"], nw["earlier_share"]) == (0.082, 0.011)


def test_limits_are_in_every_answer(rt: Runtime) -> None:
    for out in (tool(rt, "gam_invalid_traffic")(), Net().call("gam_invalid_traffic")):
        said = " ".join(out["assumptions"])
        for limit in ("does not say why", "cannot predict", "Multiple Customer Management"):
            assert limit in said
    assert "Demo data" not in said and "not over" not in said


def test_unfinished_month_is_said(rt: Runtime) -> None:
    out = tool(rt, "gam_invalid_traffic")("this_month")
    assert any(
        "The month is not over: traffic is counted to 2026-12-05" in a for a in out["assumptions"]
    )


@pytest.mark.parametrize(
    ("args", "said"),
    [
        ({"month": "soon"}, "YYYY-MM"),
        ({"month": "2027-01"}, "no complete day"),
        ({"earlier_months": 13}, "between 0 and 12"),
        ({"earlier_months": -1}, "between 0 and 12"),
    ],
)
def test_bad_input(rt: Runtime, args: dict[str, Any], said: str) -> None:
    with pytest.raises(ConnectorError, match=said):
        tool(rt, "gam_invalid_traffic")(**args)


@pytest.mark.parametrize("what", ["mcm", "2026-08", "children", "sources", "navigator"])
def test_an_outage_is_an_error_not_an_empty_answer(what: str) -> None:
    n = Net()
    n.earned("2026-10", "Acme Media", 1000, 10)
    n.refuse = {what: 404}
    with pytest.raises(ConnectorError, match="HTTP 404"):
        n.call("gam_invalid_traffic")


def test_earnings_are_read_page_by_page() -> None:
    n = Net()
    n.earned("2026-10", "Acme Media", 1000, 10)
    n.earned("2026-10", "Northwind Video", 1000, 20)
    whole = n.handler

    def paged(r: httpx.Request) -> httpx.Response:
        resp = whole(r)
        if not r.url.path.endswith("mcmEarnings:fetch") or r.url.params["month.month"] != "10":
            return resp
        rows = resp.json()["mcmEarnings"]
        body = (
            {"mcmEarnings": rows[1:]}
            if "pageToken" in r.url.params
            else {"mcmEarnings": rows[:1], "nextPageToken": "2"}
        )
        return httpx.Response(200, json=body)

    n.handler = paged  # type: ignore[method-assign]
    assert n.call("gam_invalid_traffic")["deducted_total"] == [{"amount": 30.0, "currency": "USD"}]


def test_requests_are_what_google_expects() -> None:
    n = Net()
    n.call("gam_invalid_traffic")
    assert [(q["reportType"], q["dimensions"]) for q in n.reports] == [
        ("HISTORICAL", ["SITE", "TRAFFIC_SOURCE_NAME"]),
        ("ADS_TRAFFIC_NAVIGATOR", ["AD_UNIT_NAME"]),
    ]


def test_money_at_risk_reaches_the_month_close(rt: Runtime) -> None:
    payments = tool(rt, "gam_invalid_traffic")()["payments_csv"]
    out = tool(rt, "month_close")(payments=payments)
    adx = next(p for p in out["partners"] if p["partner"] == "Google Ad Exchange")
    assert (
        payments.endswith(f",{adx['deductions']['amount']:.2f}\n")
        and adx["deductions"]["amount"] > 5000
    )


def test_every_figure_of_a_small_network() -> None:
    n = Net()
    n.earned("2026-10", "Acme Media", 300, 9)
    n.earned("2026-10", "Northwind Video", 600, 6)
    n.source("acme.example", "Undefined", 10_000, 10)
    n.source("acme.example", "Purchased", 20_000, 20)
    n.source("contoso.example", "Purchased", 5_000, 50)
    n.source("contoso.example", "Organic", 25_000, 100)
    n.requests("top", 30_000, 100)
    n.requests("side", 30_000, 200)
    out = n.call("gam_invalid_traffic")
    assert "Google deducted 15.00 USD (1.7% of earnings) in 2026-10, across 2" in out["verdict"]
    assert [d["publisher"] for d in out["deductions"]] == ["Acme Media", "Northwind Video"]
    usd = lambda x: {"amount": x, "currency": "USD"}  # noqa: E731
    assert out["traffic_source"] == {
        "sites": [
            {
                "site": "contoso.example",
                "impressions": 30_000,
                "ad_exchange_revenue": usd(150),
                "purchased_revenue": usd(50),
                "purchased_share_of_revenue": 0.3333,
                "not_set_share_of_impressions": 0.0,
            },
            {
                "site": "acme.example",
                "impressions": 30_000,
                "ad_exchange_revenue": usd(30),
                "purchased_revenue": usd(20),
                "purchased_share_of_revenue": 0.6667,
                "not_set_share_of_impressions": 0.3333,
            },
        ],
        "purchased_revenue": usd(70),
        "not_set_share_of_impressions": 0.1667,
    }
    rejected = out["rejected_requests"]
    assert (rejected["share"], [u["share"] for u in rejected["ad_units"]]) == (
        0.005,
        [0.0067, 0.0033],
    )
    assert [f["site"] for f in out["findings"]] == ["contoso.example", "acme.example"]


def test_demo_traffic_adds_up_to_the_demo_world(rt: Runtime) -> None:
    out = tool(rt, "gam_invalid_traffic")()
    world = tool(rt, "gam_demand_channels")("2026-11-01", "2026-11-30")["channels"]
    adx = next(c for c in world if c["demand_channel"] == "Ad Exchange")["revenue"]["amount"]
    sites = out["traffic_source"]["sites"]
    assert sum(s["ad_exchange_revenue"]["amount"] for s in sites) == pytest.approx(adx, abs=0.05)
    assert sum(s["impressions"] for s in sites) == pytest.approx(
        sum(c["impressions"] for c in world), abs=5
    )
