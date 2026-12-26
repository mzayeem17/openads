"""gam_update_pricing_rule: the guard, what is sent to Ad Manager, and changes made by someone else meanwhile."""

from __future__ import annotations

from typing import Any

import pytest
from gam_world import Net
from openads_core.connectors.base import ConnectorError
from openads_core.runtime import Runtime
from openads_core.server import all_tools

from openads_gam.product import PRODUCT


def setup(writes: bool = True) -> tuple[Net, str, Any]:
    n = Net()
    top = n.unit("contoso-news/home/top")
    rid = n.prices("Top floors", [top], ("1", "", 1.4), ("2", "open:Osprey", 3))
    tools = {t.name: t.fn for t in all_tools(PRODUCT, n.runtime(writes=writes))}
    return n, rid, tools["gam_update_pricing_rule"]


def test_needs_writes_on_and_a_token() -> None:
    n, rid, fn = setup(writes=False)
    assert not fn(rid, {"everything": 1.5})["writes_enabled"]
    with pytest.raises(Exception, match="OPENADS_ENABLE_WRITES"):
        fn(rid, {"everything": 1.5}, dry_run=False, confirm_token="x")
    n2, rid2, fn2 = setup()
    with pytest.raises(Exception, match="token"):
        fn2(rid2, {"everything": 1.5}, dry_run=False)
    token = fn2(rid2, {"everything": 1.5})["confirm_token"]
    with pytest.raises(Exception, match="token"):  # a token is for one exact change
        fn2(rid2, {"everything": 1.6}, dry_run=False, confirm_token=token)
    assert not n.sent and not n2.sent


def test_every_price_is_sent_back_and_only_one_changes() -> None:
    n, rid, fn = setup()
    before = n.raw(rid)["pricingSubrules"]
    dry = fn(rid, {"Osprey": 3.3})
    assert any("no draft" in w for w in dry["diff"]["warnings"])
    fn(rid, {"Osprey": 3.3}, dry_run=False, confirm_token=dry["confirm_token"])
    ((_, body),) = n.sent
    assert set(body) == {"name", "pricingSubrules"}
    first, second = body["pricingSubrules"]
    assert first == {k: v for k, v in before[0].items() if k != "updateTime"}
    assert second["id"] == "2" and second["candidateSelector"] == before[1]["candidateSelector"]
    assert (second["cpmThreshold"]["units"], second["cpmThreshold"]["nanos"]) == ("3", 300_000_000)


@pytest.mark.parametrize("what", ["price", "added", "archived"])
def test_refused_when_the_rule_changed_since_the_dry_run(what: str) -> None:
    n, rid, fn = setup()
    token = fn(rid, {"everything": 1.5})["confirm_token"]
    raw = next(r for r in n.items["pricingRules"] if r["displayName"] == "Top floors")
    subs = [dict(s) for s in raw["pricingSubrules"]]
    if what == "price":
        subs[1]["cpmThreshold"] = {"currencyCode": n.currency, "units": "4"}
    elif what == "added":
        subs.append({**subs[1], "id": "3"})
    else:
        raw["status"] = "ARCHIVED"
    raw["pricingSubrules"] = subs
    with pytest.raises(ConnectorError):
        fn(rid, {"everything": 1.5}, dry_run=False, confirm_token=token)
    assert not n.sent


def test_rule_lookup() -> None:
    n, rid, fn = setup()
    assert fn("top FLOORS", {"1": 1.5})["price_changes"][0]["change"] == "+7%"
    assert fn(rid.removeprefix("pr-"), {"1": 1.5})["price_changes"]
    with pytest.raises(ConnectorError, match="no GAM pricing rule"):
        fn("Other", {"1": 1.5})
    n, _, fn = setup()
    n.prices("Top floors", [], ("1", "", 1))
    with pytest.raises(ConnectorError, match="2 pricing rules"):
        fn("Top floors", {"1": 1.5})


def test_demo_rules_change_too(rt: Runtime) -> None:
    tools = {t.name: t.fn for t in all_tools(PRODUCT, rt)}
    fn, review = tools["gam_update_pricing_rule"], tools["gam_pricing_rules_review"]
    for rule, prices in (
        ("pr-405", {"Kestrel Exchange": 1.6, "everything": 0.7}),
        ("pr-404", {"everything": 2.8}),
    ):
        fn(rule, prices, dry_run=False, confirm_token=fn(rule, prices)["confirm_token"])
    out = review()
    floors = {r["pricing_rule_id"]: r["floor"]["amount"] for r in out["pricing_rules"]}
    assert (floors["pr-405"], floors["pr-404"]) == (0.7, 2.8)
    assert "bidder_floor_tight" not in {f["issue"] for f in out["findings"]}
