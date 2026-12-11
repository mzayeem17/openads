"""SpringServe sides of P0.4 Delivery Doctor, P0.3 Campaign Launch QA and P0.6 floor audit.

All three are read-only: they report what to change and leave the change to the guarded write tools.
"""

from __future__ import annotations

import csv
import io
import os
import re
import statistics
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from openads_core.analysis.vast_codes import explain
from openads_core.connectors.base import Connector, ConnectorError
from openads_core.files import read_input
from openads_core.model import Dimension, Entity, EntityType, MetricRow, ReportQuery, sum_rows
from openads_core.runtime import Runtime
from openads_core.tools.base import ToolSpec, money

NAMING_ENV = "OPENADS_SPRINGSERVE_NAMING_PATTERN"
CACHEBUSTER = re.compile(
    r"\{\{(CACHEBUSTER|TIMESTAMP)\}\}|\[CACHEBUSTING\]|\[CACHEBUSTER\]|\[timestamp\]", re.I
)
APP_MACROS = re.compile(r"\{\{(APP_BUNDLE|APP_NAME|APP_STORE_URL)\}\}", re.I)
DEVICE_MACROS = re.compile(r"\{\{DEVICE_ID(_UUID|_HASHED)?\}\}", re.I)
SIZE_MACROS = re.compile(r"\{\{(WIDTH|HEIGHT)\}\}", re.I)

HIGH_TIMEOUT = 0.05  # share of demand requests that time out
HIGH_ERROR = 0.06
LOW_REACH = 0.5  # share of the supply tag's requests that get as far as this demand tag
SLOW_TIMEOUT_MS = 2000
STALE_DAYS = 180
SEVERITY = ("blocking", "high", "medium", "low")


def _amount(v: Any) -> float | None:
    if isinstance(v, dict):
        v = v.get("amount")
    if v is None or v == "":
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def _r(x: float | None, n: int = 4) -> float | None:
    return None if x is None else round(x, n)


def _rate(num: float, den: float) -> float | None:
    return num / den if den else None


def _median(vals: list[float]) -> float:
    return statistics.median(vals) if vals else 0.0


def _issue(check: str, severity: str, finding: str, fix: str, **evidence: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"check": check, "severity": severity, "finding": finding, "fix": fix}
    if evidence:
        out["evidence"] = evidence
    return out


def _find(c: Connector, ref: str, types: tuple[EntityType, ...]) -> Entity | None:
    ref_l = ref.strip().lower()
    pool = [e for t in types for e in c.entities(t)]
    exact = next((e for e in pool if ref_l in (e.id.lower(), e.name.lower())), None)
    return exact or next((e for e in pool if ref_l in e.name.lower()), None)


class Account:
    """One SpringServe account's tags and a window of delivery, read once per tool call."""

    def __init__(self, c: Connector, start: date, end: date) -> None:
        self.c, self.start, self.end = c, start, end
        self.days = (end - start).days + 1
        self.supply = {e.id: e for e in c.entities(EntityType.SUPPLY_TAG)}
        self.demand = {e.id: e for e in c.entities(EntityType.DEMAND_TAG)}
        self.by_supply = {r.dimensions["ad_unit"]: r for r in self._rows([Dimension.AD_UNIT])}
        self.pairs = {
            (r.dimensions["ad_unit"], r.dimensions["demand"]): r
            for r in self._rows([Dimension.AD_UNIT, Dimension.DEMAND])
        }

    def _rows(
        self, dims: list[Dimension], filters: dict[Dimension, list[str]] | None = None
    ) -> list[MetricRow]:
        q = ReportQuery(
            start_date=self.start,
            end_date=self.end,
            dimensions=dims,
            filters=filters or {},
            timezone=self.c.timezone,
        )
        return self.c.report(q).rows

    def waterfall(self, st: Entity) -> list[dict[str, Any]]:
        return sorted(
            st.attributes.get("demand_tag_priorities") or [],
            key=lambda p: (p.get("tier", 1), p.get("priority", 1)),
        )

    def supply_of(self, dt: Entity) -> list[Entity]:
        return [
            st
            for st in self.supply.values()
            if any(p["demand_tag_id"] == dt.id for p in self.waterfall(st))
        ]

    def pair(self, st: Entity, dt: Entity) -> MetricRow | None:
        return self.pairs.get((st.name, dt.name))

    def total(self, dt: Entity) -> MetricRow:
        return sum_rows([r for (_, d), r in self.pairs.items() if d == dt.name], {})

    def peers(self, dt: Entity) -> list[MetricRow]:
        """Other demand tags on the same supply tags, one total each."""
        ids = {
            p["demand_tag_id"]
            for st in self.supply_of(dt)
            for p in self.waterfall(st)
            if p["demand_tag_id"] != dt.id
        }
        return [self.total(self.demand[i]) for i in ids if i in self.demand]

    def error_codes(self, dt: Entity) -> list[dict[str, Any]]:
        rows = self._rows([Dimension.VAST_ERROR_CODE], {Dimension.DEMAND: [dt.id]})
        rows = sorted((r for r in rows if r.errors), key=lambda r: -r.errors)[:3]
        total = sum(r.errors for r in rows) or 1
        out = []
        for r in rows:
            code = r.dimensions.get("vast_error_code", "")
            out.append(
                {
                    "code": code,
                    "errors": round(r.errors),
                    "share": round(r.errors / total, 3),
                    "meaning": explain(code).meaning,
                }
            )
        return out


# --------------------------------------------------------------------------- delivery doctor


def _pacing(dt: Entity, today: date, zone: ZoneInfo, recent_daily: float) -> dict[str, Any] | None:
    a = dt.attributes
    goal = a.get("goal_impressions")
    if not goal or not a.get("start") or not a.get("end"):
        return None
    start = datetime.fromisoformat(a["start"]).astimezone(zone).date()
    end = datetime.fromisoformat(a["end"]).astimezone(zone).date()
    total_days = max(1, (end - start).days + 1)
    elapsed = min(total_days, max(0, (today - start).days))
    left = max(0, (end - today).days + 1)
    delivered = float(a.get("delivered_impressions") or 0)
    expected = goal * elapsed / total_days
    projected = delivered + recent_daily * left
    return {
        "goal_impressions": round(goal),
        "delivered_impressions": round(delivered),
        "flight": {"start": start.isoformat(), "end": end.isoformat(), "days_left": left},
        "share_of_flight_gone": round(elapsed / total_days, 4),
        "share_of_goal_delivered": round(delivered / goal, 4),
        "pace": _r(_rate(delivered, expected)),
        "recent_daily_impressions": round(recent_daily),
        "needed_daily_impressions": round((goal - delivered) / left) if left else None,
        "projected_impressions": round(projected),
        "projected_share_of_goal": round(projected / goal, 4),
        "will_finish": projected >= goal * 0.98,
    }


def diagnose_demand_tag(acc: Account, dt: Entity, today: date) -> dict[str, Any]:
    c = acc.c
    cur = c.currency
    zone = ZoneInfo(c.timezone)
    mine = acc.total(dt)
    peers = acc.peers(dt)
    supply = acc.supply_of(dt)
    causes: list[dict[str, Any]] = []

    def cause(key: str, lost: float, finding: str, fix: str, **evidence: Any) -> None:
        causes.append(
            {
                "cause": key,
                "impressions_at_stake_per_day": round(max(lost, 0) / acc.days),
                "finding": finding,
                "fix": fix,
                **({"evidence": evidence} if evidence else {}),
            }
        )

    fill = mine.fill_rate or 0.0
    pacing = _pacing(dt, today, zone, mine.impressions / acc.days)
    rate = _amount(dt.attributes.get("rate"))

    if dt.status != "active":
        cause(
            "not_active",
            float("inf") if not mine.impressions else mine.impressions,
            f"The demand tag is {dt.status}, so it cannot serve.",
            "Activate it (pause_or_resume), after checking why it was stopped.",
        )
    if pacing and pacing["flight"]["days_left"] == 0:
        cause(
            "flight_over",
            0,
            f"The flight ended on {pacing['flight']['end']}.",
            "Extend the end date if the campaign should still run.",
        )
    if not supply:
        cause(
            "no_supply",
            0,
            "The demand tag is on no supply tag's waterfall, so it gets no requests.",
            "Add it to the supply tags it should buy (ss_update_demand_priorities).",
        )

    # Waterfall position: how many of the supply tag's requests get as far as this tag.
    ahead_all: dict[str, dict[str, Any]] = {}
    reach_rows: list[dict[str, Any]] = []
    lost_to_position = 0.0
    for st in supply:
        wf = acc.waterfall(st)
        me = next(p for p in wf if p["demand_tag_id"] == dt.id)
        ahead = [
            p
            for p in wf
            if (p.get("tier", 1), p.get("priority", 1)) < (me.get("tier", 1), me.get("priority", 1))
        ]
        s_row, row = acc.by_supply.get(st.name), acc.pair(st, dt)
        reach = _rate(row.requests if row else 0.0, s_row.requests if s_row else 0.0)
        reach_rows.append(
            {
                "supply_tag_id": st.id,
                "supply_tag": st.name,
                "tier": me.get("tier"),
                "priority": me.get("priority"),
                "tags_ahead": len(ahead),
                "share_of_requests_reaching_it": _r(reach),
                "impressions": round(row.impressions) if row else 0,
            }
        )
        if reach is not None and reach < LOW_REACH and ahead and row:
            lost_to_position += row.impressions * (1 / max(reach, 0.05) - 1)
        for p in ahead:
            other = acc.demand.get(p["demand_tag_id"])
            if other is None:
                continue
            o = acc.total(other)
            ahead_all[other.id] = {
                "demand_tag_id": other.id,
                "demand_tag": other.name,
                "tier": p.get("tier"),
                "timeout_rate": _r(_rate(o.timeouts, o.requests)),
                "timeout_ms": other.attributes.get("timeout_ms"),
            }
    slow_ahead = [
        a
        for a in ahead_all.values()
        if (a["timeout_rate"] or 0) >= HIGH_TIMEOUT or (a["timeout_ms"] or 0) > SLOW_TIMEOUT_MS
    ]
    low_reach = [r for r in reach_rows if (r["share_of_requests_reaching_it"] or 1) < LOW_REACH]
    behind_goal = bool(pacing and not pacing["will_finish"] and pacing["flight"]["days_left"])
    if ahead_all and (low_reach or behind_goal):
        if low_reach:
            worst = min(low_reach, key=lambda r: r["share_of_requests_reaching_it"] or 0)
            finding = (
                f"Only {worst['share_of_requests_reaching_it']:.0%} of {worst['supply_tag']}'s "
                f"requests get as far as this tag: it sits in tier {worst['tier']} behind "
                f"{worst['tags_ahead']} tag(s) that take the request first."
            )
        else:
            worst = max(reach_rows, key=lambda r: r["tags_ahead"])
            finding = (
                f"It sits in tier {worst['tier']} on {worst['supply_tag']}, behind "
                f"{worst['tags_ahead']} tag(s) in higher tiers that take the request first, and "
                f"it fills only {fill:.1%} of the requests it is offered. A tag with a goal that "
                "is behind pace should not wait in line behind open demand."
            )
            assert pacing is not None
            shortfall = (pacing["needed_daily_impressions"] or 0) - pacing[
                "recent_daily_impressions"
            ]
            lost_to_position = max(lost_to_position, shortfall * acc.days)
        if slow_ahead:
            finding += (
                " Slow tags ahead also use up the time budget: "
                + ", ".join(
                    f"{a['demand_tag']} ({(a['timeout_rate'] or 0):.0%} timeouts, {a['timeout_ms']} ms)"
                    for a in slow_ahead
                )
                + "."
            )
        cause(
            "waterfall_position",
            lost_to_position,
            finding,
            "Move it to a higher tier on those supply tags (ss_update_demand_priorities, dry run "
            "first)" + (", or shorten the timeout of the slow tags ahead." if slow_ahead else "."),
            waterfall=reach_rows,
            tags_ahead=sorted(ahead_all.values(), key=lambda a: a["tier"] or 0),
        )
    if behind_goal and len(supply) < 3:
        assert pacing is not None
        cause(
            "narrow_supply",
            ((pacing["needed_daily_impressions"] or 0) - pacing["recent_daily_impressions"])
            * acc.days
            / 2,
            f"It runs on {len(supply)} supply tag(s) only: "
            + ", ".join(st.name for st in supply)
            + ".",
            "Add supply tags that match the IO's targeting, if the IO allows it.",
        )

    med_timeout = _median([_rate(p.timeouts, p.requests) or 0.0 for p in peers])
    med_error = _median([_rate(p.errors, p.requests) or 0.0 for p in peers])
    med_bid = _median([p.bid_rate or 0.0 for p in peers if p.bids])
    timeout_rate = _rate(mine.timeouts, mine.requests) or 0.0
    error_rate = _rate(mine.errors, mine.requests) or 0.0
    if timeout_rate >= HIGH_TIMEOUT and timeout_rate > 1.5 * med_timeout:
        cause(
            "timeouts",
            mine.timeouts * max(fill, 0.3),
            f"{timeout_rate:.1%} of requests to this tag time out (peers on the same supply tags: "
            f"{med_timeout:.1%}); its timeout is {dt.attributes.get('timeout_ms')} ms.",
            "Ask the partner about endpoint latency and wrapper depth. A longer timeout rarely "
            "helps: it slows every tag behind it.",
            timeout_rate=_r(timeout_rate),
            peer_median=_r(med_timeout),
        )
    if error_rate >= HIGH_ERROR and error_rate > 1.5 * med_error:
        codes = acc.error_codes(dt)
        cause(
            "vast_errors",
            mine.errors * max(fill, 0.3),
            f"{error_rate:.1%} of requests end in a VAST error (peers: {med_error:.1%})"
            + (f"; most common: {codes[0]['code']} ({codes[0]['meaning']})." if codes else "."),
            "Run ss_vast_errors for the codes and the usual causes, and test the tag with "
            "vast-inspector.",
            error_rate=_r(error_rate),
            peer_median=_r(med_error),
            top_codes=codes,
        )
    under: list[dict[str, Any]] = []
    for st in supply:
        floor = _amount(st.attributes.get("floor"))
        if floor is not None and rate is not None and 0 < rate < floor:
            under.append({"supply_tag_id": st.id, "supply_tag": st.name, "floor": floor})
    if under:
        reqs = 0.0
        for st in supply:
            if any(u["supply_tag_id"] == st.id for u in under):
                reqs += (acc.pair(st, dt) or MetricRow()).requests
        cause(
            "rate_under_floor",
            reqs * max(fill, 0.1),
            f"Its rate ({rate:.2f} {cur}) is under the floor of "
            + ", ".join(f"{u['supply_tag']} ({u['floor']:.2f})" for u in under)
            + ", so it should not be able to clear there.",
            "Raise the tag's rate, lower that supply tag's floor, or take the tag off it.",
            supply_tags=under,
        )
    if mine.bids and med_bid and (mine.bid_rate or 0) < 0.6 * med_bid:
        cause(
            "low_bid_rate",
            mine.requests * (med_bid - (mine.bid_rate or 0)) * (mine.win_rate or 0.3),
            f"It bids on {(mine.bid_rate or 0):.0%} of the requests it gets (peers: {med_bid:.0%}).",
            "Check the partner's targeting against what the supply sends (geo, device, app "
            "bundle, content) and whether the floor is above what they pay.",
            bid_rate=_r(mine.bid_rate),
            peer_median=_r(med_bid),
        )
    if not mine.requests and dt.status == "active" and supply:
        cause(
            "no_requests",
            0,
            f"It got no requests in the last {acc.days} days although it is on "
            f"{len(supply)} supply tag(s).",
            "Check its targeting, budget and frequency caps, and that the supply tags are active.",
        )

    causes.sort(key=lambda x: -x["impressions_at_stake_per_day"])
    for i, x in enumerate(causes, start=1):
        x["rank"] = i
    name = f"{dt.name} ({dt.id})"
    if pacing:
        state = (
            f"{name} has delivered {pacing['share_of_goal_delivered']:.0%} of its goal with "
            f"{pacing['share_of_flight_gone']:.0%} of the flight gone"
        )
        if pacing["will_finish"]:
            state += "; at the current rate it finishes on time."
        else:
            state += (
                f"; at the current rate it ends at {pacing['projected_share_of_goal']:.0%} of goal "
                f"(needs {pacing['needed_daily_impressions']:,} a day, gets "
                f"{pacing['recent_daily_impressions']:,})."
            )
    else:
        state = (
            f"{name} filled {fill:.1%} of {mine.requests:,.0f} requests in the last {acc.days} days"
            f" ({mine.impressions:,.0f} impressions)."
        )
    if causes:
        verdict = f"{state} Main cause: {causes[0]['finding']}"
        if len(causes) > 1:
            verdict += f" Also: {', '.join(x['cause'].replace('_', ' ') for x in causes[1:])}."
    else:
        verdict = f"{state} No delivery problem found in its setup or its rates."
    return {
        "verdict": verdict,
        "demand_tag_id": dt.id,
        "demand_tag": dt.name,
        "status": dt.status,
        "period": {
            "start": acc.start.isoformat(),
            "end": acc.end.isoformat(),
            "timezone": c.timezone,
        },
        "performance": {
            "requests": round(mine.requests),
            "impressions": round(mine.impressions),
            "fill_rate": _r(mine.fill_rate),
            "bid_rate": _r(mine.bid_rate) if mine.bids else None,
            "win_rate": _r(mine.win_rate) if mine.bids else None,
            "timeout_rate": _r(timeout_rate),
            "error_rate": _r(error_rate),
            "revenue": money(mine.revenue.amount, cur),
        },
        "pacing": pacing,
        "causes": causes,
        "waterfall": reach_rows,
        "assumptions": [
            "Impressions at stake are rough: lost requests are valued at this tag's own fill rate.",
            "Peers are the other demand tags on the same supply tags.",
        ],
    }


def diagnose_supply_tag(acc: Account, st: Entity) -> dict[str, Any]:
    c = acc.c
    total = acc.by_supply.get(st.name) or MetricRow()
    floor = _amount(st.attributes.get("floor"))
    rows: list[dict[str, Any]] = []
    for p in acc.waterfall(st):
        dt = acc.demand.get(p["demand_tag_id"])
        r = acc.pair(st, dt) if dt else None
        r = r or MetricRow()
        rate = _amount(dt.attributes.get("rate")) if dt else None
        rows.append(
            {
                "tier": p.get("tier"),
                "priority": p.get("priority"),
                "demand_tag_id": p["demand_tag_id"],
                "demand_tag": dt.name if dt else p["demand_tag_id"],
                "status": dt.status if dt else "missing",
                "rate": rate,
                "timeout_ms": dt.attributes.get("timeout_ms") if dt else None,
                "share_of_requests_reaching_it": _r(_rate(r.requests, total.requests)),
                "fill_rate": _r(r.fill_rate),
                "timeout_rate": _r(_rate(r.timeouts, r.requests)),
                "error_rate": _r(_rate(r.errors, r.requests)),
                "wasted_requests": round(r.timeouts + r.errors),
                "impressions": round(r.impressions),
            }
        )
    causes: list[dict[str, Any]] = []
    unfilled = max(0.0, total.requests - total.impressions)
    wasted = sorted(rows, key=lambda r: -r["wasted_requests"])
    if wasted and wasted[0]["wasted_requests"] > 0.02 * (total.requests or 1):
        w = wasted[0]
        causes.append(
            {
                "cause": "slow_or_failing_demand",
                "requests_at_stake_per_day": round(w["wasted_requests"] / acc.days),
                "finding": f"{w['demand_tag']} (tier {w['tier']}) wastes the most requests: "
                f"{(w['timeout_rate'] or 0):.1%} time out and {(w['error_rate'] or 0):.1%} error.",
                "fix": "Move it down the waterfall or shorten its timeout until the partner "
                "fixes it; check the errors with ss_vast_errors.",
            }
        )
    under = [r for r in rows if floor and r["rate"] and 0 < r["rate"] < floor]
    if under:
        causes.append(
            {
                "cause": "floor_above_demand",
                "requests_at_stake_per_day": round(
                    unfilled * len(under) / max(len(rows), 1) / acc.days
                ),
                "finding": f"The floor ({floor:.2f} {c.currency}) is above the rate of "
                + ", ".join(f"{r['demand_tag']} ({r['rate']:.2f})" for r in under)
                + ".",
                "fix": "Lower the floor or raise those rates; floor_simulate shows the trade-off.",
            }
        )
    live = [r for r in rows if r["status"] == "active" and r["impressions"]]
    if len(live) < 3:
        causes.append(
            {
                "cause": "thin_demand",
                "requests_at_stake_per_day": round(unfilled / acc.days / 2),
                "finding": f"Only {len(live)} demand tag(s) are serving on this supply tag.",
                "fix": "Add demand to the waterfall, starting with the partners that fill "
                "elsewhere (ss_demand_scorecard).",
            }
        )
    slot_fill = _rate(total.pod_slots_filled, total.pod_slots_requested)
    if slot_fill is not None and slot_fill < 0.6:
        causes.append(
            {
                "cause": "low_pod_fill",
                "requests_at_stake_per_day": round(
                    (total.pod_slots_requested - total.pod_slots_filled) / acc.days
                ),
                "finding": f"Only {slot_fill:.0%} of pod slots are filled.",
                "fix": "Check pod settings against demand: creative durations, max slots and "
                "competitive separation (ss_pod_performance).",
            }
        )
    causes.sort(key=lambda x: -x["requests_at_stake_per_day"])
    for i, x in enumerate(causes, start=1):
        x["rank"] = i
    fill = total.fill_rate or 0.0
    verdict = (
        f"{st.name} ({st.id}) filled {fill:.1%} of {total.requests:,.0f} requests in the last "
        f"{acc.days} days. "
        + (f"Main cause of the gap: {causes[0]['finding']}" if causes else "No cause stands out.")
    )
    return {
        "verdict": verdict,
        "supply_tag_id": st.id,
        "supply_tag": st.name,
        "floor": None if floor is None else money(floor, c.currency),
        "fill_rate": _r(total.fill_rate),
        "pod_slot_fill": _r(slot_fill),
        "period": {
            "start": acc.start.isoformat(),
            "end": acc.end.isoformat(),
            "timezone": c.timezone,
        },
        "causes": causes,
        "waterfall": rows,
    }


# --------------------------------------------------------------------------- launch QA

ALIASES = {
    "demand_tag_id": ("demand_tag_id", "tag_id", "springserve_tag_id"),
    "name": ("name", "line_name", "demand_tag", "tag_name", "line_item", "placement"),
    "start_date": ("start_date", "start", "flight_start"),
    "end_date": ("end_date", "end", "flight_end"),
    "goal_impressions": ("goal_impressions", "impressions", "goal", "booked_impressions"),
    "cpm": ("cpm", "cpm_usd", "rate", "net_cpm"),
    "geo": ("geo", "geos", "countries", "country"),
    "supply_tags": ("supply_tags", "supply", "inventory", "placements"),
}
FIELD_FIX = {
    "start_date": "Set the demand tag's start date to the IO date.",
    "end_date": "Set the demand tag's end date to the IO date.",
    "goal_impressions": "Set the impression goal to the IO figure.",
    "cpm": "Set the demand tag's rate to the IO CPM.",
    "geo": "Match the country targeting to the IO.",
    "supply_tags": "Add the tag to the missing supply tags, or remove the extra ones.",
}
ANYWHERE = {"all", "worldwide", "global", "any", "ros"}


def read_io(text_or_path: str) -> list[dict[str, str]]:
    """Parse IO CSV text (or a path to a .csv file) into rows keyed by canonical field names."""
    text = read_input(
        text_or_path
    )  # a path is read only if it is a table-like file (openads_core.files)
    if (
        text is text_or_path
        and "\n" not in text
        and text.strip().lower().endswith((".csv", ".tsv", ".txt"))
    ):
        raise ConnectorError(f"IO file not found: {text.strip()}")
    reader = csv.DictReader(io.StringIO(text.strip()))
    if not reader.fieldnames:
        raise ConnectorError("the IO has no header row")
    lookup: dict[str, str] = {}
    for h in reader.fieldnames:
        k = re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_")
        for field, names in ALIASES.items():
            if k in names and field not in lookup.values():
                lookup[h] = field
                break
    if not {"name", "demand_tag_id"} & set(lookup.values()):
        raise ConnectorError("the IO needs a name or demand_tag_id column")
    rows = []
    for raw in reader:
        row = {lookup[h]: (v or "").strip() for h, v in raw.items() if h in lookup}
        if any(row.values()):
            rows.append(row)
    if not rows:
        raise ConnectorError("the IO has no rows")
    return rows


def _split(v: str) -> set[str]:
    return {x.strip() for x in re.split(r"[;,|]", v) if x.strip()}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def check_tag(acc: Account, dt: Entity, today: date, pattern: str | None) -> list[dict[str, Any]]:
    a = dt.attributes
    zone = ZoneInfo(acc.c.timezone)
    cur = acc.c.currency
    issues: list[dict[str, Any]] = []
    supply = acc.supply_of(dt)
    direct = a.get("kind") == "direct" or bool(a.get("goal_impressions"))
    if dt.status != "active":
        issues.append(
            _issue("status", "blocking", f"The tag is {dt.status}.", "Activate it before launch.")
        )
    if not supply:
        issues.append(
            _issue(
                "supply",
                "blocking",
                "The tag is on no supply tag's waterfall, so it will get no requests.",
                "Add it to the supply tags in the plan (ss_update_demand_priorities).",
            )
        )
    for st in supply:
        if st.status != "active":
            issues.append(
                _issue(
                    "supply",
                    "high",
                    f"Supply tag {st.name} is {st.status}.",
                    "Activate the supply tag or remove it from the plan.",
                    supply_tag_id=st.id,
                )
            )
    url = str(a.get("vast_endpoint_url") or "")
    if url:
        if url.lower().startswith("http://"):
            issues.append(
                _issue(
                    "vast_endpoint_url",
                    "high",
                    "The VAST endpoint is plain http. Players on https pages and most CTV apps "
                    "will not load it.",
                    "Use the partner's https endpoint.",
                    value=url,
                )
            )
        if not CACHEBUSTER.search(url):
            issues.append(
                _issue(
                    "vast_endpoint_url",
                    "high",
                    "The VAST endpoint has no cache-buster macro, so responses can be cached and "
                    "impressions under-counted.",
                    "Add {{CACHEBUSTER}} to the endpoint.",
                    value=url,
                )
            )
        ctv = any(
            (st.attributes.get("format") or "") == "ctv" or "ctv" in st.name.lower()
            for st in supply
        )
        if ctv and not (APP_MACROS.search(url) and DEVICE_MACROS.search(url)):
            issues.append(
                _issue(
                    "vast_endpoint_url",
                    "medium",
                    "The tag buys CTV supply but the endpoint does not pass the app bundle and "
                    "device ID, so the partner cannot value or target the request.",
                    "Add {{APP_BUNDLE}} and {{DEVICE_ID}} (and the other macros the partner asks for).",
                    value=url,
                )
            )
        elif not SIZE_MACROS.search(url):
            issues.append(
                _issue(
                    "vast_endpoint_url",
                    "low",
                    "The endpoint passes no player size.",
                    "Add {{WIDTH}} and {{HEIGHT}}.",
                    value=url,
                )
            )
    elif a.get("kind") == "programmatic":
        issues.append(
            _issue(
                "vast_endpoint_url",
                "blocking",
                "The tag has no VAST endpoint.",
                "Set the partner's VAST endpoint URL.",
            )
        )
    rate = _amount(a.get("rate"))
    if a.get("kind") != "house":
        if not rate:
            issues.append(
                _issue(
                    "rate", "high", "The tag has no rate.", "Set the CPM agreed with the partner."
                )
            )
        for st in supply:
            floor = _amount(st.attributes.get("floor"))
            if rate and floor and rate < floor:
                issues.append(
                    _issue(
                        "rate",
                        "high",
                        f"The rate ({rate:.2f} {cur}) is under the floor of {st.name} "
                        f"({floor:.2f}), so the tag should not clear there.",
                        "Raise the rate, lower that floor, or take the tag off that supply tag.",
                        supply_tag_id=st.id,
                        floor=floor,
                        rate=rate,
                    )
                )
    timeout = a.get("timeout_ms")
    if timeout is not None and timeout > SLOW_TIMEOUT_MS:
        issues.append(
            _issue(
                "timeout_ms",
                "medium",
                f"The timeout is {timeout} ms. A slow tag holds up every tag behind it in the "
                "waterfall.",
                f"Bring it to {SLOW_TIMEOUT_MS} ms or less unless the partner needs more.",
                value=timeout,
            )
        )
    if a.get("tier") is None or a.get("priority") is None:
        issues.append(
            _issue(
                "priority",
                "medium",
                "No tier or priority is set.",
                "Set where it sits in the waterfall.",
            )
        )
    if direct:
        if not a.get("goal_impressions"):
            issues.append(
                _issue(
                    "goal_impressions",
                    "high",
                    "A direct tag with no impression goal.",
                    "Set the goal from the IO.",
                )
            )
        if not a.get("campaign_id") and not dt.parent_id:
            issues.append(
                _issue(
                    "campaign",
                    "low",
                    "The tag is in no campaign.",
                    "Put it in the advertiser's campaign.",
                )
            )
        if a.get("end"):
            end = datetime.fromisoformat(a["end"]).astimezone(zone).date()
            if end < today:
                issues.append(
                    _issue(
                        "end_date",
                        "blocking",
                        f"The flight ended on {end}.",
                        "Extend the end date.",
                    )
                )
        if a.get("start") and a.get("end") and a["start"] > a["end"]:
            issues.append(
                _issue(
                    "start_date", "blocking", "The start is after the end.", "Fix the flight dates."
                )
            )
    if pattern and not re.search(pattern, dt.name):
        issues.append(
            _issue(
                "naming",
                "low",
                f"The name does not match the naming rule {pattern!r}.",
                "Rename the tag to the convention.",
                name=dt.name,
            )
        )
    issues.sort(key=lambda i: SEVERITY.index(i["severity"]))
    return issues


def _io_diff(acc: Account, row: dict[str, str], dt: Entity) -> list[dict[str, Any]]:
    a = dt.attributes
    zone = ZoneInfo(acc.c.timezone)
    out: list[dict[str, Any]] = []

    def diff(field: str, io_v: str, have: str, severity: str = "high") -> None:
        out.append(
            _issue(
                field,
                severity,
                f"{field}: the IO says {io_v}, the tag has {have}.",
                FIELD_FIX[field],
                io=io_v,
                trafficked=have,
            )
        )

    for field, key in (("start_date", "start"), ("end_date", "end")):
        if row.get(field):
            have = (
                datetime.fromisoformat(a[key]).astimezone(zone).date().isoformat()
                if a.get(key)
                else "none"
            )
            if row[field] != have:
                diff(field, row[field], have)
    if row.get("goal_impressions"):
        want = _amount(row["goal_impressions"])
        have_n = a.get("goal_impressions")
        if want is not None and (have_n is None or round(want) != round(have_n)):
            diff("goal_impressions", f"{want:,.0f}", "none" if have_n is None else f"{have_n:,.0f}")
    if row.get("cpm"):
        want, have_r = _amount(row["cpm"]), _amount(a.get("rate"))
        if want is not None and (have_r is None or abs(want - have_r) > 0.005):
            diff("cpm", f"{want:.2f}", "none" if have_r is None else f"{have_r:.2f}")
    if row.get("geo"):
        want_g = {x.upper() for x in _split(row["geo"]) if x.lower() not in ANYWHERE}
        have_g = {
            str(x).upper() for x in a.get("countries") or [] if str(x).lower() not in ANYWHERE
        }
        if want_g != have_g:
            diff("geo", ", ".join(sorted(want_g)) or "all", ", ".join(sorted(have_g)) or "all")
    if row.get("supply_tags"):
        want_s = {_norm(x) for x in _split(row["supply_tags"])}
        on = acc.supply_of(dt)
        have_s = {_norm(s.name) for s in on} | {_norm(s.id) for s in on}
        missing = sorted(w for w in want_s if w not in have_s)
        extra = sorted(
            s.name for s in on if _norm(s.name) not in want_s and _norm(s.id) not in want_s
        )
        if missing or extra:
            diff(
                "supply_tags",
                row["supply_tags"],
                ", ".join(s.name for s in on) or "none",
                "medium",
            )
    return out


def qa_tags(
    acc: Account,
    tags: list[Entity],
    today: date,
    pattern: str | None,
    io_rows: list[dict[str, str]] | None,
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    unmatched: list[str] = []
    matched: dict[str, dict[str, str]] = {}
    if io_rows:
        pool = list(acc.demand.values())
        for row in io_rows:
            ref = row.get("demand_tag_id") or row.get("name") or ""
            hit = next((d for d in pool if d.id == row.get("demand_tag_id")), None) or next(
                (d for d in pool if _norm(d.name) == _norm(row.get("name", ""))), None
            )
            if hit is None:
                unmatched.append(ref)
            else:
                matched[hit.id] = row
                if hit not in tags:
                    tags.append(hit)
    for dt in tags:
        issues = check_tag(acc, dt, today, pattern)
        if dt.id in matched:
            issues += _io_diff(acc, matched[dt.id], dt)
            issues.sort(key=lambda i: SEVERITY.index(i["severity"]))
        fails = [i for i in issues if i["severity"] in ("blocking", "high")]
        results.append(
            {
                "demand_tag_id": dt.id,
                "demand_tag": dt.name,
                "result": "fail" if fails else "pass",
                "in_io": dt.id in matched,
                "issues": issues,
            }
        )
    results.sort(key=lambda r: (r["result"] != "fail", -len(r["issues"])))
    failed = [r for r in results if r["result"] == "fail"]
    n_issues = sum(len(r["issues"]) for r in results)
    if not results and not unmatched:
        verdict = "No demand tags to check."
    else:
        verdict = (
            f"{len(failed)} of {len(results)} demand tag(s) fail QA ({n_issues} issue(s) in all)."
        )
        if failed:
            first = failed[0]
            verdict += f" Start with {first['demand_tag']}: {first['issues'][0]['finding']}"
        if unmatched:
            verdict += f" {len(unmatched)} IO row(s) have no demand tag: {', '.join(unmatched)}."
    return {
        "verdict": verdict,
        "passed": len(results) - len(failed),
        "failed": len(failed),
        "not_trafficked": unmatched,
        "naming_rule": pattern,
        "tags": results,
    }


# --------------------------------------------------------------------------- floor audit


def floor_audit(acc: Account, today: date) -> dict[str, Any]:
    c = acc.c
    cur = c.currency
    zone = ZoneInfo(c.timezone)
    since = datetime.combine(today - timedelta(days=STALE_DAYS), datetime.min.time(), zone)
    changed: dict[str, datetime] = {}
    for ev in c.changes(since, datetime.combine(today, datetime.max.time(), zone)):
        if ev.entity_type == EntityType.SUPPLY_TAG and (ev.field or "").lower() in (
            "floor",
            "rate",
        ):
            changed[ev.entity_id] = max(changed.get(ev.entity_id, ev.at), ev.at)
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for st in acc.supply.values():
        floor = _amount(st.attributes.get("floor"))
        total = acc.by_supply.get(st.name) or MetricRow()
        priced = []
        for p in acc.waterfall(st):
            dt = acc.demand.get(p["demand_tag_id"])
            if dt is None or dt.attributes.get("kind") == "house":
                continue
            priced.append((dt, _amount(dt.attributes.get("rate")), acc.pair(st, dt) or MetricRow()))
        imps = sum(r.impressions for _, _, r in priced)
        rev = sum(r.revenue.amount for _, _, r in priced)
        clearing = rev / imps * 1000 if imps else None
        rows.append(
            {
                "supply_tag_id": st.id,
                "supply_tag": st.name,
                "floor": None if floor is None else money(floor, cur),
                "clearing_ecpm": None if clearing is None else money(clearing, cur),
                "floor_to_ecpm": _r(floor / clearing) if floor and clearing else None,
                "fill_rate": _r(total.fill_rate),
                "last_floor_change": changed[st.id].isoformat() if st.id in changed else None,
            }
        )

        def add(
            issue: str, severity: str, finding: str, fix: str, st: Entity = st, **ev: Any
        ) -> None:
            findings.append(
                {
                    "issue": issue,
                    "severity": severity,
                    "supply_tag_id": st.id,
                    "supply_tag": st.name,
                    "finding": finding,
                    "fix": fix,
                    **({"evidence": ev} if ev else {}),
                }
            )

        if floor is None:
            add(
                "no_floor",
                "medium",
                f"{st.name} has no floor.",
                "Set one from the bid landscape (floor_landscape) so cheap demand cannot win "
                "premium requests.",
            )
            continue
        under = [(dt, rate, r) for dt, rate, r in priced if rate and rate < floor]
        for dt, rate, r in under:
            add(
                "rate_under_floor",
                "high",
                f"{dt.name} has a rate of {rate:.2f} {cur}, under {st.name}'s floor of "
                f"{floor:.2f}. Either it never clears, or the floor is not applied to it.",
                "Raise the tag's rate, take it off this supply tag, or lower the floor.",
                demand_tag_id=dt.id,
                rate=rate,
                floor=floor,
                impressions=round(r.impressions),
            )
        if clearing and floor >= clearing * 0.9 and (total.fill_rate or 0) < 0.6:
            add(
                "floor_above_clearing",
                "high",
                f"{st.name}'s floor ({floor:.2f}) is at or above what its demand pays "
                f"(eCPM {clearing:.2f}) and fill is {(total.fill_rate or 0):.0%}.",
                "Test a lower floor; floor_simulate shows the expected trade-off.",
                floor=floor,
                clearing_ecpm=round(clearing, 2),
            )
        elif clearing and floor < clearing * 0.4:
            add(
                "floor_well_below_clearing",
                "low",
                f"{st.name}'s floor ({floor:.2f}) is under 40% of what its demand pays "
                f"(eCPM {clearing:.2f}), so it does nothing.",
                "Check with floor_simulate whether a higher floor would pay.",
                floor=floor,
                clearing_ecpm=round(clearing, 2),
            )
    # Supply tags of one site and format with different floors.
    groups: dict[tuple[str, str], list[Entity]] = {}
    for st in acc.supply.values():
        if _amount(st.attributes.get("floor")) is not None:
            groups.setdefault(
                (st.parent_id or "", str(st.attributes.get("format") or "")), []
            ).append(st)
    for (_, _), sts in groups.items():
        floors = {_amount(s.attributes.get("floor")) for s in sts}
        if len(sts) > 1 and len(floors) > 1:
            findings.append(
                {
                    "issue": "inconsistent_floors",
                    "severity": "low",
                    "supply_tag_id": sts[0].id,
                    "supply_tag": ", ".join(s.name for s in sts),
                    "finding": "Supply tags of the same publisher and format have different "
                    "floors: "
                    + ", ".join(f"{s.name} {_amount(s.attributes.get('floor')):.2f}" for s in sts)
                    + ".",
                    "fix": "Confirm the difference is intended (for example pre-roll vs mid-roll).",
                }
            )
    findings.sort(key=lambda f: SEVERITY.index(f["severity"]))
    with_floor = [r for r in rows if r["floor"]]
    verdict = (
        f"{len(with_floor)} of {len(rows)} supply tag(s) have a floor; {len(findings)} finding(s)."
    )
    if findings:
        verdict += f" First: {findings[0]['finding']}"
    return {
        "verdict": verdict,
        "period": {
            "start": acc.start.isoformat(),
            "end": acc.end.isoformat(),
            "timezone": c.timezone,
        },
        "supply_tags": rows,
        "findings": findings,
        "assumptions": [
            f"Floor age is read from the last {STALE_DAYS} days of the changelog; a floor with no "
            "change in it is older than that or was never changed.",
            "Clearing eCPM is revenue ÷ impressions of the priced demand on the supply tag.",
        ],
    }


# --------------------------------------------------------------------------- tools


def build(rt: Runtime) -> list[ToolSpec]:
    def account(days: int) -> tuple[Account, date]:
        if not 1 <= days <= 90:
            raise ValueError("days must be between 1 and 90")
        c = rt.one("springserve")
        today = rt.today(c.platform)
        end = today - timedelta(days=1)
        return Account(c, end - timedelta(days=days - 1), end), today

    def ss_delivery_doctor(tag: str, days: int = 7) -> dict[str, Any]:
        """Why is this SpringServe demand tag not winning or under-delivering, or why does this
        supply tag fill so little? Ranked causes with evidence and a fix for each.

        tag: a demand tag or supply tag, by id (dt-8004, st-602) or name.
        Demand tag: status and flight, waterfall position (how many requests reach it and which
        tags are ahead), timeouts, VAST errors, bid rate, rate under the supply floor, and for
        tags with a goal the pacing projection. Supply tag: the demand that wastes requests,
        floor above demand, thin demand, pod fill.
        days: window ending yesterday (default 7).
        """
        acc, today = account(days)
        dt = _find(acc.c, tag, (EntityType.DEMAND_TAG,))
        if dt is not None:
            return diagnose_demand_tag(acc, dt, today)
        st = _find(acc.c, tag, (EntityType.SUPPLY_TAG,))
        if st is not None:
            return diagnose_supply_tag(acc, st)
        raise ConnectorError(f"no demand tag or supply tag {tag!r} on SpringServe")

    def ss_qa_tags(
        demand_tags: list[str] | None = None,
        campaign: str | None = None,
        io: str | None = None,
        naming_pattern: str | None = None,
    ) -> dict[str, Any]:
        """Launch QA for SpringServe demand tags: will they serve, and do they match the IO?
        Pass/fail per tag with the exact field to fix.

        demand_tags: ids or names to check; campaign: a campaign id or name (checks its tags).
        With neither, every active demand tag is checked.
        io: the insertion order as CSV text or a path to a .csv file. Columns are found by common
        names: name or demand_tag_id, start_date, end_date, goal_impressions, cpm, geo,
        supply_tags. Rows are matched to demand tags by id or name. demo:sample_io in demo mode.
        naming_pattern: a regular expression every tag name must match (or set
        OPENADS_SPRINGSERVE_NAMING_PATTERN).
        Checks: status, supply tags attached and active, VAST endpoint (https, cache-buster,
        app and device macros on CTV), rate set and not under a supply floor, timeout, tier and
        priority, goal and flight dates on direct tags, naming.
        """
        acc, today = account(7)
        c = acc.c
        tags: list[Entity] = []
        for ref in demand_tags or []:
            dt = _find(c, ref, (EntityType.DEMAND_TAG,))
            if dt is None:
                raise ConnectorError(f"no demand tag {ref!r} on SpringServe")
            tags.append(dt)
        if campaign:
            camp = _find(c, campaign, (EntityType.CAMPAIGN,))
            if camp is None:
                raise ConnectorError(f"no campaign {campaign!r} on SpringServe")
            tags += [
                d
                for d in acc.demand.values()
                if camp.id in (d.parent_id, d.attributes.get("campaign_id")) and d not in tags
            ]
        io_rows = None
        if io:
            text = io
            if io.strip().lower().startswith("demo:"):
                if not c.is_demo:
                    raise ConnectorError("demo samples need demo mode; pass your own IO instead")
                from openads_springserve.fixtures import io_csv

                text = io_csv(c.world)  # type: ignore[attr-defined]
            io_rows = read_io(text)
        if not tags and not io_rows:
            tags = [d for d in acc.demand.values() if d.status == "active"]
        pattern = naming_pattern or os.environ.get(NAMING_ENV, "").strip() or None
        if pattern:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(
                    f"naming_pattern is not a valid regular expression: {exc}"
                ) from exc
        return qa_tags(acc, tags, today, pattern, io_rows)

    def ss_floor_audit(days: int = 14) -> dict[str, Any]:
        """Audit SpringServe supply tag floors: demand tags priced under the floor, floors at or
        above what demand pays (holding fill down), floors far below it (doing nothing), supply
        tags with no floor, and uneven floors within one publisher and format.

        days: window for the clearing eCPM and fill, ending yesterday (default 14).
        Use floor_simulate to see what a floor change would do before making it.
        """
        acc, today = account(days)
        return floor_audit(acc, today)

    return [
        ToolSpec("ss_delivery_doctor", ss_delivery_doctor, ("adops", "troubleshoot")),
        ToolSpec("ss_qa_tags", ss_qa_tags, ("adops", "troubleshoot")),
        ToolSpec("ss_floor_audit", ss_floor_audit, ("yield", "troubleshoot")),
    ]
