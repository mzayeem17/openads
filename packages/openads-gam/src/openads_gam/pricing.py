"""Prices inside a GAM pricing rule: who each one applies to, and which one wins.

A rule holds one or more prices. Each can be for everything or for chosen demand (a bidder, a
demand channel, Google Ads, remnant line items) and can be narrowed further by size, creative
type, advertiser and so on. Within a rule and between rules, the higher price applies.
https://support.google.com/admanager/answer/9298008
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

EVERYTHING = "everything"
BIDDER_SETS = {
    "authorizedBuyers": "Authorized Buyers",
    "openBidders": "Open Bidding",
    "headerBiddingBidders": "Header bidding",
    "sdkBidders": "SDK Bidding",
}
GOOGLE_DEMAND = {
    "GOOGLE_ADS": "Google Ads",
    "DISPLAY_VIDEO_360": "Display & Video 360",
    "CROSS_PUBLISHER_ADS": "Cross-publisher ads",
}
REMNANT = "Remnant line items"
ALL_DEMAND = (*BIDDER_SETS.values(), "Google Ads", "Display & Video 360", REMNANT)
RULE_LIMIT = 200  # pricing rules per network


def selector_of(sub: dict[str, Any]) -> dict[str, Any]:
    """What a subrule selects. Google returns every selector, filled in or not, such as
    ``{"sizeSelector": {"targeted": true}}`` on a price for everything, so blank ones go."""

    def says(v: Any) -> bool:
        if isinstance(v, dict):
            return any(map(says, v.values()))
        return bool(v) and not str(v).endswith("_UNSPECIFIED")

    out = {k: v for k, v in (sub.get("candidateSelector") or {}).items() if says(v)}
    if not (out.get("sizeSelector") or {}).get("sizes"):
        out.pop("sizeSelector", None)
    return out


def demand_of(selector: dict[str, Any], names: dict[str, str]) -> list[str]:
    """The demand a price applies to, such as ``Open Bidding`` or ``Open Bidding: Kestrel``."""
    d = selector.get("demandSelector") or {}
    out: list[str] = []
    for key, label in BIDDER_SETS.items():
        chosen = d.get(key) or {}
        if chosen.get("allSelected"):
            out.append(label)
        else:
            ids = [str(b).rsplit("/", 1)[-1] for b in chosen.get("bidders") or []]
            out += [f"{label}: {names.get(i) or f'bidder {i}'}" for i in ids]
    out += [GOOGLE_DEMAND.get(str(g), str(g)) for g in d.get("googleDemandTypes") or []]
    if d.get("remnantLineItemsSelected"):
        out.append(REMNANT)
    return out or [EVERYTHING]


def narrowed_by(selector: dict[str, Any]) -> list[str]:
    """The other limits on a price, in words."""
    out = []
    sizes = selector.get("sizeSelector") or {}
    if sizes.get("sizes"):
        listed = ", ".join(
            f"{s.get('width')}x{s.get('height')}"
            if s.get("sizeType", "PIXEL") == "PIXEL"
            else str(s["sizeType"]).lower()
            for s in sizes["sizes"]
        )
        out.append(listed if sizes.get("targeted") else f"all sizes but {listed}")
    if fmt := (selector.get("creativeFormatSelector") or {}).get("creativeFormat"):
        out.append(f"{str(fmt).lower()} creatives")
    if skip := (selector.get("skippabilitySelector") or {}).get("skipSelectType"):
        out.append(str(skip).lower().replace("_", "-"))
    if length := (selector.get("durationSelector") or {}).get("minimumDuration"):
        out.append(f"{length} or longer")
    if n := len(selector.get("advertiserBrandSelectors") or []):
        out.append(f"{n} advertiser(s)")
    cats = selector.get("categorySelector") or {}
    if n := sum(len(cats.get(k) or []) for k in ("sensitiveCategories", "generalCategories")):
        out.append(f"{n} ad categories")
    return out


def read_price(
    sub: dict[str, Any], cpm: dict[str, Any] | None, names: dict[str, str]
) -> dict[str, Any]:
    """One subrule as a plain price. ``limits`` is empty when nothing but demand narrows it."""
    selector = selector_of(sub)
    demand, words = demand_of(selector, names), narrowed_by(selector)
    rest = {k: v for k, v in selector.items() if k != "demandSelector"}
    return {
        "id": str(sub.get("id") or ""),
        "type": str(sub.get("cpmThresholdType") or "").lower(),
        "cpm": cpm,
        "applies_to": ", ".join(demand) + (f" ({', '.join(words)})" if words else ""),
        "demand": demand,
        "limits": json.dumps(rest, sort_keys=True) if rest else "",
    }


def prices_of(attributes: dict[str, Any]) -> list[dict[str, Any]]:
    """A rule's prices. The demo network's rules hold one floor each."""
    if attributes.get("prices") is not None:
        return list(attributes["prices"])
    if not attributes.get("floor"):
        return []
    channels = attributes.get("applies_to_channels") or ["all"]
    demand = [EVERYTHING] if "all" in channels else list(channels)
    return [
        {
            "id": "1",
            "type": "floor",
            "cpm": attributes["floor"],
            "applies_to": ", ".join(demand),
            "demand": demand,
            "limits": "",
        }
    ]


def amount(price: dict[str, Any]) -> float:
    return float(price["cpm"]["amount"])


def fixed(prices: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Floors only: target and Google-optimized prices move, so they cannot be compared."""
    return [p for p in prices if p["type"] == "floor" and p.get("cpm")]


def covered(token: str, demand: Iterable[str]) -> bool:
    """Whether ``demand`` includes ``token``: itself, its whole channel, or everything."""
    have = set(demand)
    return bool({EVERYTHING, token, token.split(": ")[0]} & have)


def beaten(price: dict[str, Any], others: list[dict[str, Any]], tie: bool = False) -> list[str]:
    """The demand of ``price`` for which one of ``others`` is higher, so ``price`` never applies.

    ``tie``: an equal price also counts.
    """
    mine = amount(price)
    higher = [
        o
        for o in others
        if (amount(o) > mine or (tie and amount(o) == mine))
        and o["limits"] in ("", price["limits"])
    ]
    return [t for t in price["demand"] if any(covered(t, o["demand"]) for o in higher)]
