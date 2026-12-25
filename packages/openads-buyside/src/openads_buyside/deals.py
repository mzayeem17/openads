"""P2.3 Cross-side Deal Debugger: the publisher's deal report next to the buyer's, deal by deal.

Each side only sees its half of a deal. Joined on the deal ID, the two reports show at which step
the money stops: requests never sent, sent but not received, received but not bid on, bid on but
under the floor or blocked, or won but counted differently.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any

from openads_core.runtime import Runtime
from openads_core.tools.base import ToolSpec, money

from openads_buyside import demo
from openads_buyside.tables import Aliases, Table, money_unit, num, read_table

PUBLISHER: Aliases = {
    "deal_id": ("deal id", "programmatic deal id", "deal", "deal code", "external deal id"),
    "deal_name": ("deal name", "programmatic deal name", "name", "demand tag", "demand tag name"),
    "bid_requests": (
        "bid requests",
        "ad requests",
        "requests sent",
        "deal bid requests",
        "ad opportunities",
        "requests",
        "demand requests",
    ),
    "bids": ("bids", "bid responses", "bids received", "deal bids", "responses"),
    "impressions": ("impressions", "imps", "ad exchange impressions", "total impressions"),
    "revenue": (
        "revenue",
        "ad exchange revenue",
        "total revenue",
        "net revenue",
        "gross revenue",
        "spend",
    ),
    "floor": (
        "floor",
        "floor price",
        "deal floor",
        "floor cpm",
        "min cpm",
        "minimum cpm",
        "deal price",
        "rate",
    ),
    "below_floor": ("bids below floor", "below floor", "bids rejected floor", "floor rejections"),
    "creative_blocked": (
        "creative blocked",
        "blocked creatives",
        "creative not approved",
        "bids filtered creative",
        "blocked bids",
        "creative rejections",
    ),
}
BUYER: Aliases = {
    "deal_id": (
        "deal id",
        "inventory source id external",  # the seller's number; the plain one is DV360's own
        "inventory source id",
        "private contract id",
        "deal",
        "deal code",
    ),
    "deal_name": (
        "deal name",
        "inventory source",
        "inventory source name",
        "private contract",
        "name",
    ),
    "bid_requests": (
        "bid requests",
        "bid opportunities",
        "requests received",
        "available impressions",
        "targeted impressions",
        "requests",
        "matched requests",
    ),
    "bids": ("bids", "bid responses", "bids submitted", "bid count"),
    "impressions": ("impressions", "imps", "billable impressions"),
    "spend": ("spend", "media cost", "total media cost", "advertiser cost", "cost", "revenue"),
    "avg_bid": (
        "average bid cpm",
        "avg bid cpm",
        "bid cpm",
        "avg bid",
        "average bid price",
        "average bid",
        "bid price",
    ),
}
DISCREPANCY = 0.10  # impressions on the two sides further apart than this are flagged


@dataclass
class Side:
    name: str = ""
    bid_requests: float = 0.0
    bids: float = 0.0
    impressions: float = 0.0
    money: float = 0.0
    floor: float | None = None
    avg_bid: float | None = None
    below_floor: float = 0.0
    creative_blocked: float = 0.0
    ids: list[str] = field(default_factory=list)


def key(deal_id: str) -> str:
    """Deal IDs compared as buyers and sellers mean them: case and stray spaces do not matter."""
    return deal_id.strip().lower()


def _loose(deal_id: str) -> str:
    """Letters and digits only, without zero padding: 'ACME-PMP-0042' and 'acme_pmp42' are alike."""
    return re.sub(r"(?<!\d)0+(?=\d)", "", re.sub(r"[^a-z0-9]", "", deal_id.lower()))


def _sides(table: Table, money_field: str) -> dict[str, Side]:
    out: dict[str, Side] = {}
    weights: dict[str, float] = {}
    for row in table.rows:
        raw = row.get("deal_id", "").strip()
        if not raw:
            continue
        s = out.setdefault(key(raw), Side())
        if raw not in s.ids:
            s.ids.append(raw)
        s.name = s.name or row.get("deal_name", "").strip()
        s.bid_requests += num(row, "bid_requests")
        s.bids += num(row, "bids")
        s.impressions += num(row, "impressions")
        s.money += num(row, money_field)
        s.below_floor += num(row, "below_floor")
        s.creative_blocked += num(row, "creative_blocked")
        if row.get("floor"):
            s.floor = max(s.floor or 0.0, num(row, "floor"))
        if row.get("avg_bid"):
            w = num(row, "bids") or 1.0
            total = weights.get(key(raw), 0.0)
            s.avg_bid = ((s.avg_bid or 0.0) * total + num(row, "avg_bid") * w) / (total + w)
            weights[key(raw)] = total + w
    return out


def debug(pub: Table, buy: Table, *, currency: str | None = None) -> dict[str, Any]:
    # The two sides often settle in different currencies; then a bid and a floor cannot be compared.
    p_cur, b_cur = money_unit(currency, pub), money_unit(currency, buy)
    p_side, b_side = _sides(pub, "revenue"), _sides(buy, "spend")
    if not p_side:
        raise ValueError("the publisher report has no deal IDs")
    if not b_side:
        raise ValueError("the buyer report has no deal IDs")
    has = {
        "p_requests": pub.has("bid_requests"),
        "p_bids": pub.has("bids"),
        "b_requests": buy.has("bid_requests"),
        "b_bids": buy.has("bids"),
    }
    deals: list[dict[str, Any]] = []
    only_pub = [k for k in p_side if k not in b_side]
    only_buy = [k for k in b_side if k not in p_side]
    paired: dict[str, str] = {}
    loose_buy = {_loose(k): k for k in only_buy}
    for k in only_pub:
        hit = loose_buy.get(_loose(k))
        if hit is None:
            # Neighbouring IDs are usually two deals: a near match also needs the same name.
            name = p_side[k].name.lower()
            alike = [
                x
                for x in only_buy
                if x not in paired.values()
                and (not name or not b_side[x].name or name == b_side[x].name.lower())
            ]
            close = difflib.get_close_matches(k, alike, n=1, cutoff=0.85)
            hit = close[0] if close else None
        if hit is not None and hit not in paired.values():
            paired[k] = hit

    def row(pk: str | None, bk: str | None) -> dict[str, Any]:
        p, b = (p_side[pk] if pk else None), (b_side[bk] if bk else None)
        out: dict[str, Any] = {
            "deal_id": (p.ids[0] if p else b.ids[0] if b else ""),
            "deal_name": (p.name if p and p.name else b.name if b else "") or None,
            "publisher": None,
            "buyer": None,
        }
        if p:
            out["publisher"] = {
                "bid_requests": round(p.bid_requests) if has["p_requests"] else None,
                "bids": round(p.bids) if has["p_bids"] else None,
                "impressions": round(p.impressions),
                "revenue": money(p.money, p_cur),
                "floor": money(p.floor, p_cur) if p.floor is not None else None,
                "bids_below_floor": round(p.below_floor) if pub.has("below_floor") else None,
                "creative_blocked": round(p.creative_blocked)
                if pub.has("creative_blocked")
                else None,
            }
        if b:
            out["buyer"] = {
                "bid_requests": round(b.bid_requests) if has["b_requests"] else None,
                "bids": round(b.bids) if has["b_bids"] else None,
                "impressions": round(b.impressions),
                "spend": money(b.money, b_cur),
                "avg_bid_cpm": money(b.avg_bid, b_cur) if b.avg_bid is not None else None,
            }
        return out

    def judge(
        d: dict[str, Any], p: Side | None, b: Side | None, mismatch: tuple[str, str] | None
    ) -> None:
        def set_(where: str, cause: str, owner: str, action: str) -> None:
            d.update(lost_at=where, cause=cause, owner=owner, next_step=action)

        if mismatch:
            set_(
                "deal ID",
                f"The two sides use different IDs for what looks like the same deal: publisher '{mismatch[0]}', buyer '{mismatch[1]}'.",
                "both",
                "Agree on one ID, character for character, and re-enter it on the side that differs.",
            )
            return
        if p and not b:
            set_(
                "deal ID",
                "The deal exists on the publisher side only: the buyer report has no such ID.",
                "buyer",
                "Add the deal to the DSP with this exact ID and target it from a line item; check the seat the publisher sent it to.",
            )
            return
        if b and not p:
            set_(
                "deal ID",
                "The deal exists on the buyer side only: the publisher report has no such ID.",
                "publisher",
                "Check the deal was created and is active in the ad server or SSP, with this exact ID and this buyer seat.",
            )
            return
        assert p is not None and b is not None
        if has["p_requests"] and p.bid_requests == 0:
            set_(
                "publisher: no requests sent",
                "The publisher is not sending any requests on this deal.",
                "publisher",
                "Check the deal is active, in flight, and that its targeting (ad units, geo, device, sizes) matches real traffic.",
            )
        elif has["b_requests"] and b.bid_requests == 0:
            sent = f" The publisher sent {p.bid_requests:,.0f}." if has["p_requests"] else ""
            set_(
                "between the sides: requests not arriving",
                f"The buyer sees no requests for this deal.{sent}",
                "both",
                "Check the buyer seat on the deal is the one the DSP bids from, and that the deal is accepted and targeted in the DSP.",
            )
        elif has["b_bids"] and b.bids == 0:
            set_(
                "buyer: not bidding",
                f"The buyer received {b.bid_requests:,.0f} request(s) and bid on none.",
                "buyer",
                "Check the line targeting the deal is active with budget, and that audience, geo, frequency and creative sizes fit the deal's traffic.",
            )
        elif (
            pub.has("creative_blocked")
            and p.creative_blocked > 0
            and p.creative_blocked >= 0.5 * max(b.bids, 1)
        ):
            set_(
                "publisher: creative blocked",
                f"{p.creative_blocked:,.0f} bid(s) were rejected for the creative (not approved, or a blocked category or advertiser).",
                "both",
                "Buyer: submit the creative for approval. Publisher: check category, advertiser-domain and creative blocks on the deal.",
            )
        elif (
            p_cur == b_cur
            and p.floor is not None
            and b.avg_bid is not None
            and b.avg_bid < p.floor
            and p.impressions < 0.05 * max(b.bids, 1)
        ):
            set_(
                "auction: floor above bid",
                f"The deal floor is {p.floor:.2f} {p_cur} and the buyer's average bid is {b.avg_bid:.2f} {b_cur}.",
                "both",
                f"Raise the bid above {p.floor:.2f} or agree a lower floor.",
            )
        elif pub.has("below_floor") and p.below_floor > 0 and p.below_floor >= 0.5 * max(b.bids, 1):
            set_(
                "auction: floor above bid",
                f"{p.below_floor:,.0f} bid(s) came in under the deal floor.",
                "both",
                "Raise the bid or agree a lower floor.",
            )
        elif has["p_bids"] and has["b_bids"] and p.bids == 0 and p.impressions == 0:
            set_(
                "between the sides: bids not arriving",
                f"The buyer sent {b.bids:,.0f} bid(s) and the publisher received none.",
                "both",
                "Check the bids carry this deal ID and the right seat, and that the DSP's responses reach the exchange in time and are valid.",
            )
        elif (
            ((has["b_bids"] and b.bids > 0) or not has["b_bids"])
            and p.impressions == 0
            and b.impressions == 0
        ):
            set_(
                "auction: bids not winning",
                "The buyer bids but nothing is won, and the reports do not show why.",
                "both",
                "Compare the bid CPM with the floor, check creative approval, and check the deal's priority against other lines in the ad server.",
            )
        else:
            base = max(p.impressions, b.impressions)
            gap = abs(p.impressions - b.impressions) / base if base else 0.0
            d["impression_gap"] = round(gap, 4)
            if gap > DISCREPANCY:
                higher = "publisher" if p.impressions > b.impressions else "buyer"
                set_(
                    "counting: impressions differ",
                    f"The {higher} counts more impressions: publisher {p.impressions:,.0f}, buyer {b.impressions:,.0f}, a gap of {gap:.1%} of the higher count.",
                    "both",
                    "Line up time zones and date ranges first, then check what each side counts (served vs. rendered, invalid traffic filtering).",
                )
            else:
                set_(
                    "nothing",
                    "The deal delivers and both sides agree within 10%.",
                    "-",
                    "No action.",
                )

    for pk in p_side:
        bk = pk if pk in b_side else paired.get(pk)
        d = row(pk, bk)
        mismatch = (p_side[pk].ids[0], b_side[bk].ids[0]) if bk and bk != pk else None
        judge(d, p_side[pk], b_side[bk] if bk else None, mismatch)
        deals.append(d)
    for bk in only_buy:
        if bk in paired.values():
            continue
        d = row(None, bk)
        judge(d, None, b_side[bk], None)
        deals.append(d)
    deals.sort(key=lambda d: (d["lost_at"] == "nothing", d["lost_at"]))
    broken = [d for d in deals if d["lost_at"] != "nothing"]
    if broken:
        counts: dict[str, int] = {}
        for d in broken:
            counts[d["lost_at"]] = counts.get(d["lost_at"], 0) + 1
        top = ", ".join(f"{n} at {w}" for w, n in sorted(counts.items(), key=lambda kv: -kv[1]))
        verdict = f"{len(broken)} of {len(deals)} deal(s) lose bids or do not match: {top}."
    else:
        verdict = f"All {len(deals)} deal(s) deliver and the two sides agree within 10%."
    lines = [
        "| Deal | Publisher: requests / bids / imps | Buyer: requests / bids / imps | Where it stops | Who acts | Next step |",
        "| --- | --- | --- | --- | --- | --- |",
    ]

    def cell(side: dict[str, Any] | None) -> str:
        if side is None:
            return "not in report"
        return " / ".join(
            "n/a" if side.get(k) is None else f"{side[k]:,}"
            for k in ("bid_requests", "bids", "impressions")
        )

    for d in deals:
        lines.append(
            f"| {d['deal_id']} {('(' + d['deal_name'] + ')') if d.get('deal_name') else ''} | {cell(d['publisher'])} | {cell(d['buyer'])} | {d['lost_at']}: {d['cause']} | {d['owner']} | {d['next_step']} |"
        )
    notes = [f"Publisher report: {n}" for n in pub.notes] + [
        f"Buyer report: {n}" for n in buy.notes
    ]
    missing = [
        label
        for flag, label in (
            ("p_requests", "publisher bid requests"),
            ("p_bids", "publisher bids"),
            ("b_requests", "buyer bid requests"),
            ("b_bids", "buyer bids"),
        )
        if not has[flag]
    ]
    if missing:
        notes.append(
            f"Not in the reports: {', '.join(missing)}. Steps that need them are skipped, so a deal may be placed one step later than where it really stops."
        )
    if p_cur != b_cur:
        notes.append(
            f"The publisher reports in {p_cur} and the buyer in {b_cur}, so bids were not compared with floors."
        )
    return {
        "verdict": verdict,
        "deals": deals,
        "shared_report": "\n".join(lines),
        "notes": notes,
        "assumptions": [
            "Both reports are taken to cover the same dates and time zone; a mismatch there shows up as an impression gap.",
            "Deal IDs are matched ignoring case and spaces. IDs that differ only by punctuation or leading zeros, or by one or two characters, are reported as a likely ID mismatch, not joined silently.",
        ],
    }


def build(rt: Runtime) -> list[ToolSpec]:
    def deal_debug(
        publisher_report: str, buyer_report: str | None = None, currency: str | None = None
    ) -> dict[str, Any]:
        """Put the publisher's deal report next to the buyer's and find where each deal loses bids.

        Finds: a deal ID that differs between the sides, a deal on one side only, requests not
        sent or not arriving, the buyer not bidding, a floor above the bid, blocked creatives, and
        impression counts that disagree. Returns one table both sides can read (shared_report).

        publisher_report: the seller's export (GAM programmatic deals, SpringServe demand tags, an
        SSP deal report) as CSV / TSV text or a file path, with a Deal ID column. "demo" uses the
        synthetic pair.
        buyer_report: the DSP's deal / inventory source export, with a Deal ID column.
        Bid requests, bids, floor and average bid columns sharpen the answer when present.
        """
        is_demo = publisher_report.strip().lower() == "demo"
        if not is_demo and not buyer_report:
            raise ValueError(
                "buyer_report is required: the DSP's export for the same deals and dates"
            )
        pub = read_table(
            demo.PUBLISHER_DEALS if is_demo else publisher_report,
            PUBLISHER,
            required=("deal_id",),
            what="publisher report",
        )
        buy = read_table(
            demo.BUYER_DEALS if is_demo else str(buyer_report),
            BUYER,
            required=("deal_id",),
            what="buyer report",
        )
        out = debug(pub, buy, currency=currency)
        if is_demo:
            out["notes"].insert(0, "Demo mode: a synthetic pair of reports with fictional deals.")
        return out

    return [
        ToolSpec(
            "deal_debug", deal_debug, ("trader", "troubleshoot"), title="Cross-side deal debugger"
        )
    ]
