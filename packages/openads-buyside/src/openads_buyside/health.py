"""P2.2 DSP Campaign Health Check, from report exports (DV360, The Trade Desk, Amazon DSP).

Three questions a trader asks every morning: is each line pacing to its goal, is any exchange or
deal getting dearer or harder to win, and which deals are not spending and why.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from openads_core.reconcile.importer import parse_date
from openads_core.runtime import Runtime
from openads_core.tools.base import ToolSpec, money

from openads_buyside import demo
from openads_buyside.tables import Aliases, Table, day, money_unit, num, read_table

DELIVERY: Aliases = {
    "date": ("date", "day", "report date", "event date", "date utc"),
    "line": (
        "line",
        "line item",
        "line item name",
        "ad group",
        "ad group name",
        "insertion order",
        "insertion order name",
        "order",
        "order name",
        "campaign",
        "campaign name",
    ),
    "exchange": (
        "exchange",
        "supply vendor",
        "ssp",
        "supply source",
        "inventory source exchange",
        "exchange name",
    ),
    "deal": (
        "inventory source",
        "deal",
        "deal name",
        "inventory source name",
        "private marketplace",
        "private contract",
        "deal id",
        "inventory source id",
    ),
    "deal_type": ("inventory source type", "deal type", "market type", "auction type"),
    "impressions": ("impressions", "imps", "billable impressions"),
    "spend": (
        "spend",
        "media cost",
        "total media cost",
        "advertiser cost",
        "cost",
        "revenue",
        "total cost",
    ),
    "bids": ("bids", "bid responses", "bids submitted", "bid count"),
    "bid_requests": (
        "bid requests",
        "bid opportunities",
        "targeted impressions",
        "available impressions",
        "requests",
        "auctions",
        "matched requests",
        "bid request count",
        "available requests",
    ),
    "budget": (
        "budget",
        "flight budget",
        "total budget",
        "planned budget",
        "budget amount",
        "goal budget",
        "line item budget",
        "budget segment budget",
    ),
    "imp_goal": (
        "impression goal",
        "goal impressions",
        "planned impressions",
        "booked impressions",
        "impression budget",
    ),
    "start": (
        *("start date", "flight start", "flight start date", "start"),
        *("line item start date", "budget segment start date"),
    ),
    "end": (
        *("end date", "flight end", "flight end date", "end"),
        *("line item end date", "budget segment end date"),
    ),
}
PLAN: Aliases = {k: DELIVERY[k] for k in ("line", "budget", "imp_goal", "start", "end")}


@dataclass
class Daily:
    impressions: float = 0.0
    spend: float = 0.0
    bids: float = 0.0
    bid_requests: float = 0.0

    def add(self, row: dict[str, str]) -> None:
        self.impressions += num(row, "impressions")
        self.spend += num(row, "spend")
        self.bids += num(row, "bids")
        self.bid_requests += num(row, "bid_requests")

    def plus(self, other: Daily) -> Daily:
        return Daily(
            self.impressions + other.impressions,
            self.spend + other.spend,
            self.bids + other.bids,
            self.bid_requests + other.bid_requests,
        )

    @property
    def cpm(self) -> float | None:
        return self.spend / self.impressions * 1000 if self.impressions else None

    @property
    def win_rate(self) -> float | None:
        return min(1.0, self.impressions / self.bids) if self.bids else None

    @property
    def bid_rate(self) -> float | None:
        return min(1.0, self.bids / self.bid_requests) if self.bid_requests else None


def _series(table: Table, key: str) -> tuple[dict[str, dict[date, Daily]], date, date]:
    """{value of ``key``: {day: totals}} plus the first and last day in the report."""
    out: dict[str, dict[date, Daily]] = defaultdict(lambda: defaultdict(Daily))
    days: set[date] = set()
    for row in table.rows:
        d = day(row)
        name = row.get(key, "").strip()
        if d is None or not name:
            continue
        days.add(d)
        out[name][d].add(row)
    if not days:
        raise ValueError(
            "no row has a readable date; a daily report is needed (a Date column, one row per day)"
        )
    return out, min(days), max(days)


def _window(series: dict[date, Daily], start: date, end: date) -> Daily:
    total = Daily()
    for d, v in series.items():
        if start <= d <= end:
            total = total.plus(v)
    return total


def _rel(new: float | None, old: float | None) -> float | None:
    if new is None or old is None or old == 0:
        return None
    return new / old - 1


def _r(x: float | None, digits: int = 4) -> float | None:
    return None if x is None else round(x, digits)


# ---------------------------------------------------------------------------------------------
# Pacing


def pacing(
    table: Table,
    plan: Table | None,
    *,
    as_of: date | None = None,
    currency: str = "USD",
    run_days: int = 7,
) -> dict[str, Any]:
    series, first, last = _series(table, "line")
    today = as_of or last
    goals: dict[str, dict[str, str]] = {}
    for row in (plan.rows if plan else []) + table.rows:
        name = row.get("line", "").strip()
        if name and any(row.get(k) for k in ("budget", "imp_goal", "end")):
            goals.setdefault(name.lower(), row)
    ran = {name.lower() for name in series}
    for name, g in goals.items():
        if name not in ran:  # planned, and nothing in the report: it never delivered
            series[g["line"].strip()] = {}
    lines: list[dict[str, Any]] = []
    for name, days in series.items():
        g = goals.get(name.lower(), {})
        # A goal can only be judged on a figure the report has.
        budget = num(g, "budget") if table.has("spend") else 0.0
        imp_goal = num(g, "imp_goal") if table.has("impressions") else 0.0
        by_budget = budget > 0
        goal = budget if by_budget else imp_goal
        start = parse_date(g.get("start")) or min(days, default=first)
        end = parse_date(g.get("end"))
        delivered_all = _window(days, start, today)
        delivered = delivered_all.spend if by_budget else delivered_all.impressions
        recent = _window(days, today - timedelta(days=run_days - 1), today)
        active_days = max(1, min(run_days, (today - start).days + 1))
        rate = (recent.spend if by_budget else recent.impressions) / active_days
        entry: dict[str, Any] = {
            "line": name,
            "paced_on": "budget" if by_budget else "impressions",
            "flight": {"start": start.isoformat(), "end": end.isoformat() if end else None},
        }

        def show(v: float, by_budget: bool = by_budget) -> Any:
            return money(v, currency) if by_budget else round(v)

        entry["delivered"] = show(delivered)
        entry["daily_run_rate"] = show(rate)
        if not goal or end is None:
            entry["status"] = "no goal"
            entry["note"] = (
                "This line has a goal, but the report has no column for what it is measured in (spend for a budget, impressions for an impression goal)."
                if end and (num(g, "budget") or num(g, "imp_goal"))
                else "No budget / impression goal or no end date was found for this line; give a plan with Line, Budget or Impression goal, Start date, End date."
            )
            lines.append(entry)
            continue
        total_days = (end - start).days + 1
        elapsed = min(total_days, max(0, (today - start).days + 1))
        left = max(0, (end - today).days)
        expected = goal * elapsed / total_days if total_days > 0 else goal
        projected = delivered + rate * left
        entry.update(
            goal=show(goal),
            expected_to_date=show(expected),
            pace=_r(delivered / expected if expected else None),
            projected_at_end=show(projected),
            projected_share_of_goal=_r(projected / goal),
            days_left=left,
        )
        remaining = goal - delivered
        if today > end:
            entry["status"] = "ended"
            entry["note"] = (
                f"The flight ended {end}; it finished at {delivered / goal:.0%} of goal."
            )
        elif today < start:
            entry["status"] = "not started"
        elif remaining <= 0:
            entry["status"] = "goal reached"
            entry["note"] = (
                f"The goal is already met with {left} day(s) left; it will stop or overspend depending on the cap."
            )
        else:
            entry["needed_per_day"] = show(remaining / left) if left else show(remaining)
            if rate > 0 and by_budget and remaining / rate < left - 1:
                out = today + timedelta(days=int(remaining / rate) + 1)
                entry["runs_out_on"] = out.isoformat()
            share = projected / goal
            if share < 0.9:
                entry["status"] = "under-pacing"
                entry["note"] = (
                    f"On the last {active_days}-day run rate it ends at {share:.0%} of goal, short by {goal - projected:,.0f}."
                )
            elif share > 1.1:
                entry["status"] = "over-pacing"
                when = f" and runs out on {entry['runs_out_on']}" if "runs_out_on" in entry else ""
                entry["note"] = (
                    f"On the last {active_days}-day run rate it reaches {share:.0%} of goal{when}."
                )
            else:
                entry["status"] = "on pace"
            if rate == 0:
                entry["status"] = "not delivering"
                entry["note"] = (
                    f"Nothing delivered in the last {active_days} day(s) with {left} day(s) left."
                )
        lines.append(entry)
    rank = {
        "not delivering": 0,
        "under-pacing": 1,
        "over-pacing": 2,
        "no goal": 3,
        "on pace": 4,
        "goal reached": 5,
        "ended": 6,
        "not started": 7,
    }
    lines.sort(key=lambda e: (rank[e["status"]], e.get("projected_share_of_goal") or 0, e["line"]))
    counts: dict[str, int] = defaultdict(int)
    for e in lines:
        counts[e["status"]] += 1
    bad = [e for e in lines if e["status"] in ("not delivering", "under-pacing", "over-pacing")]
    if bad:
        worst = bad[0]
        verdict = f"{len(bad)} of {len(lines)} line(s) are off pace. Worst: {worst['line']} ({worst['status']}). {worst.get('note', '')}"
    elif counts["no goal"] == len(lines):
        verdict = f"Delivery was read for {len(lines)} line(s), but no goals were found, so pacing cannot be judged."
    else:
        verdict = f"All {counts['on pace'] + counts['goal reached']} line(s) with a goal are on pace as of {today}."
    return {
        "verdict": verdict.strip(),
        "as_of": today.isoformat(),
        "report_days": {"first": first.isoformat(), "last": last.isoformat()},
        "counts": dict(counts),
        "lines": lines,
        "notes": table.notes
        + (plan.notes if plan else [])
        + (
            [f"The report stops on {last}, before {today}: days without data count as no delivery."]
            if today > last
            else []
        ),
        "assumptions": [
            "Expected-to-date assumes even delivery across the flight.",
            f"The projection extends the average of the last {run_days} day(s); it ignores planned budget changes and seasonality.",
            f"'As of' is the last day in the report ({last}) unless as_of is given. Dates are read as written; the report's time zone is not converted.",
        ],
    }


# ---------------------------------------------------------------------------------------------
# Exchange and deal trends


def trends(
    table: Table, *, by: str = "exchange", days: int = 7, currency: str = "USD", top: int = 25
) -> dict[str, Any]:
    if by not in ("exchange", "deal"):
        raise ValueError("by must be exchange or deal")
    if by not in table.columns:
        raise ValueError(f"the report has no {by} column")
    if days < 1:
        raise ValueError("days must be at least 1")
    series, first, last = _series(table, by)
    cur_start, prev_end = last - timedelta(days=days - 1), last - timedelta(days=days)
    prev_start = prev_end - timedelta(days=days - 1)
    notes = list(table.notes)
    if first > prev_start:
        notes.append(
            f"The report starts {first}, so the earlier window ({prev_start} to {prev_end}) is incomplete; changes are understated or missing."
        )
    funnel = table.has("bids")
    if not funnel:
        notes.append(
            "No bids column, so win rate and bid rate are left out. Add Bids (and Bid requests) to the export."
        )
    rows: list[dict[str, Any]] = []
    total_now = sum(_window(s, cur_start, last).spend for s in series.values()) or 0.0
    for name, s in series.items():
        now, before = _window(s, cur_start, last), _window(s, prev_start, prev_end)
        flags: list[str] = []
        cpm_change, win_change = _rel(now.cpm, before.cpm), _rel(now.win_rate, before.win_rate)
        bid_change, spend_change = (
            _rel(now.bid_rate, before.bid_rate),
            _rel(now.spend, before.spend),
        )
        if before.spend > 0 and now.spend == 0:
            flags.append("stopped: spend went to zero")
        if cpm_change is not None and cpm_change > 0.2:
            flags.append(f"CPM up {cpm_change:+.0%}")
        if win_change is not None and win_change < -0.25:
            flags.append(
                f"win rate down {win_change:+.0%}: bids are losing more often (floor raised, or more competition)"
            )
        if bid_change is not None and bid_change < -0.25:
            flags.append(
                f"bid rate down {bid_change:+.0%}: fewer requests match the targeting or pass pre-bid filters"
            )
        if spend_change is not None and spend_change < -0.4 and now.spend > 0:
            flags.append(f"spend down {spend_change:+.0%}")
        rows.append(
            {
                by: name,
                "spend": money(now.spend, currency),
                "spend_share": _r(now.spend / total_now if total_now else None),
                "impressions": round(now.impressions),
                "cpm": money(now.cpm, currency) if now.cpm is not None else None,
                "win_rate": _r(now.win_rate) if funnel else None,
                "bid_rate": _r(now.bid_rate) if funnel else None,
                "change_vs_prior": {
                    "spend": _r(spend_change),
                    "cpm": _r(cpm_change),
                    "win_rate": _r(win_change),
                    "bid_rate": _r(bid_change),
                },
                "flags": flags,
            }
        )
    rows.sort(key=lambda r: (not r["flags"], -r["spend"]["amount"]))
    flagged = [r for r in rows if r["flags"]]
    if first > prev_end:
        verdict = f"No trend can be judged: the report starts {first}, so there is nothing before {cur_start} to compare with. Export at least {2 * days} days."
    elif flagged:
        verdict = f"{len(flagged)} of {len(rows)} {by}(s) need a look over {cur_start} to {last}. First: {flagged[0][by]}: {flagged[0]['flags'][0]}."
    else:
        verdict = f"No {by} moved out of range over {cur_start} to {last} against the {days} day(s) before."
    return {
        "verdict": verdict,
        "window": {"start": cur_start.isoformat(), "end": last.isoformat()},
        "compared_with": {"start": prev_start.isoformat(), "end": prev_end.isoformat()},
        "rows": rows[:top],
        "notes": notes,
        "assumptions": [
            "Win rate is impressions ÷ bids and bid rate is bids ÷ bid requests, as the export reports them; DSPs count these slightly differently."
        ],
    }


# ---------------------------------------------------------------------------------------------
# Deals that do not spend

PUBLISHER_CHECKS = {
    "no-requests": [
        "Deal ID typed exactly the same on both sides (case, dashes, leading zeros)",
        "Deal is active on the publisher side and its start date has passed",
        "The buyer seat / DSP on the deal is the one this advertiser buys through",
        "Publisher-side targeting (ad units, geo, device, sizes) actually matches traffic",
    ],
    "no-bids": [
        "The line item targets this deal and is active, in flight and has budget",
        "Audience, geo, device and frequency settings on the line are not too narrow for the deal's traffic",
        "Creative sizes / durations match what the deal sends (e.g. 15s vs 30s video, CTV vs web)",
        "Pre-bid brand safety or viewability filters are not removing most requests",
    ],
    "no-wins": [
        "Bid CPM is above the deal floor (ask the publisher for the current floor)",
        "Creative is approved on the exchange and by the publisher (category, advertiser domain blocks)",
        "For Programmatic Guaranteed: the publisher's line is delivering and not capped",
        "The deal is not losing to a higher-priority line in the publisher's ad server",
    ],
}


def deal_check(
    table: Table, *, days: int = 7, currency: str = "USD", low_win_rate: float = 0.05
) -> dict[str, Any]:
    if "deal" not in table.columns:
        raise ValueError(
            "the report has no deal column (Inventory Source, Deal, Private Marketplace)"
        )
    series, _first, last = _series(table, "deal")
    cur_start, prev_end = last - timedelta(days=days - 1), last - timedelta(days=days)
    prev_start = prev_end - timedelta(days=days - 1)
    kinds: dict[str, str] = {}
    for row in table.rows:
        if row.get("deal") and row.get("deal_type"):
            kinds.setdefault(row["deal"].strip(), row["deal_type"].strip())
    has_requests, has_bids = table.has("bid_requests"), table.has("bids")
    deals: list[dict[str, Any]] = []
    for name, s in series.items():
        kind = kinds.get(name, "")
        if any(w in kind.lower() for w in ("open", "public")) or name.lower().startswith("unknown"):
            continue  # open auction rows are not deals; DV360 calls them "Unknown or Unpermissioned"
        now, before = _window(s, cur_start, last), _window(s, prev_start, prev_end)
        stage, cause, checks = "spending", "", []
        if now.impressions == 0 and now.spend == 0:
            if has_requests and now.bid_requests == 0:
                stage, cause, checks = (
                    "no bid requests",
                    "The DSP is not receiving requests for this deal.",
                    PUBLISHER_CHECKS["no-requests"],
                )
            elif has_bids and now.bids == 0:
                stage, cause, checks = (
                    "not bidding",
                    "Requests arrive but the DSP does not bid.",
                    PUBLISHER_CHECKS["no-bids"],
                )
            elif has_bids:
                stage, cause, checks = (
                    "bidding, not winning",
                    "The DSP bids but wins nothing.",
                    PUBLISHER_CHECKS["no-wins"],
                )
            else:
                stage, cause = (
                    "not spending",
                    "No impressions or spend. Add Bid requests and Bids to the export to see where it stops.",
                )
                checks = (
                    PUBLISHER_CHECKS["no-requests"][:2]
                    + PUBLISHER_CHECKS["no-bids"][:1]
                    + PUBLISHER_CHECKS["no-wins"][:1]
                )
            if before.spend > 0:
                cause += f" It spent {before.spend:,.2f} {currency} in the {days} day(s) before, so something changed."
        elif (
            has_bids
            and now.win_rate is not None
            and now.win_rate < low_win_rate
            and now.bids >= 1000
        ):
            stage, cause, checks = (
                "low win rate",
                f"Only {now.win_rate:.1%} of bids win.",
                PUBLISHER_CHECKS["no-wins"],
            )
        elif before.spend > 0 and now.spend < before.spend * 0.5:
            stage, cause = (
                "dropping",
                f"Spend fell {_rel(now.spend, before.spend):+.0%} against the {days} day(s) before.",
            )
            checks = PUBLISHER_CHECKS["no-wins"][:2] + PUBLISHER_CHECKS["no-bids"][:1]
        deals.append(
            {
                "deal": name,
                "type": kind or None,
                "stage": stage,
                "likely_cause": cause or None,
                "bid_requests": round(now.bid_requests) if has_requests else None,
                "bids": round(now.bids) if has_bids else None,
                "impressions": round(now.impressions),
                "spend": money(now.spend, currency),
                "win_rate": _r(now.win_rate) if has_bids else None,
                "spend_before": money(before.spend, currency),
                "check": checks,
            }
        )
    rank = {
        "no bid requests": 0,
        "not bidding": 1,
        "bidding, not winning": 2,
        "not spending": 3,
        "low win rate": 4,
        "dropping": 5,
        "spending": 6,
    }
    deals.sort(key=lambda d: (rank[d["stage"]], -d["spend_before"]["amount"]))
    stuck = [d for d in deals if d["stage"] != "spending"]
    if not deals:
        verdict = "No private deals were found in the report (only open auction rows)."
    elif stuck:
        verdict = f"{len(stuck)} of {len(deals)} deal(s) are not spending as they should over {cur_start} to {last}. First: {stuck[0]['deal']}: {stuck[0]['stage']}."
    else:
        verdict = f"All {len(deals)} deal(s) spent over {cur_start} to {last}."
    notes = list(table.notes)
    if not has_requests or not has_bids:
        notes.append(
            "Without Bid requests and Bids columns the tool can only say that a deal is not spending, not at which step it stops."
        )
    return {
        "verdict": verdict,
        "window": {"start": cur_start.isoformat(), "end": last.isoformat()},
        "deals": deals,
        "notes": notes,
        "assumptions": [
            "Causes are the usual ones for each step, in the order a publisher would check them; the report alone cannot prove which applies. Use deal_debug with the publisher's report to pin it down."
        ],
    }


def _as_of(value: str | None) -> date | None:
    if not value:
        return None
    parsed = parse_date(value)
    if parsed is None:
        raise ValueError("as_of must be an ISO date (YYYY-MM-DD)")
    return parsed


def build(rt: Runtime) -> list[ToolSpec]:
    def _delivery(report: str, required: tuple[str, ...]) -> Table:
        text = demo.DELIVERY_REPORT if report.strip().lower() == "demo" else report
        return read_table(text, DELIVERY, required=("date", *required), what="delivery report")

    def dsp_pacing(
        report: str, plan: str | None = None, as_of: str | None = None, currency: str | None = None
    ) -> dict[str, Any]:
        """Pacing vs goal for each DSP line item or insertion order, with an end-of-flight projection.

        report: a daily delivery export (CSV / TSV text or a file path) from DV360, The Trade Desk
        or Amazon DSP, or "demo". Needs Date, a line column (Line Item, Insertion Order, Campaign)
        and Impressions or a spend column.
        plan: goals, when the report does not carry them: a table with Line, Budget or Impression
        goal, Start date, End date.
        as_of: the day to judge pacing on (default: the last day in the report).
        """
        is_demo = report.strip().lower() == "demo"
        table = _delivery(report, ("line",))
        plan_text = demo.PLAN if is_demo and not plan else plan
        plan_table = (
            read_table(plan_text, PLAN, required=("line",), what="plan") if plan_text else None
        )
        return pacing(
            table,
            plan_table,
            as_of=_as_of(as_of),
            currency=money_unit(currency, table, plan_table),
        )

    def dsp_trends(
        report: str, by: str = "exchange", days: int = 7, currency: str | None = None
    ) -> dict[str, Any]:
        """Win rate, bid rate and CPM trend by exchange or by deal: the last N days against the N before.

        report: a daily delivery export with Date, Exchange (or a deal column), Impressions and
        spend; Bids and Bid requests add win rate and bid rate. "demo" uses the synthetic sample.
        by: exchange or deal.
        """
        table = _delivery(report, ())
        return trends(table, by=by, days=days, currency=money_unit(currency, table))

    def dsp_deal_check(report: str, days: int = 7, currency: str | None = None) -> dict[str, Any]:
        """Which PMP / PG deals are not spending, at which step they stop, and what to check.

        The steps are the ones a publisher checks on their side: no bid requests, not bidding,
        bidding but not winning, low win rate, dropping.
        report: a daily delivery export with Date and a deal column (Inventory Source, Deal);
        Bid requests and Bids show the step. "demo" uses the synthetic sample.
        """
        table = _delivery(report, ())
        return deal_check(table, days=days, currency=money_unit(currency, table))

    return [
        ToolSpec("dsp_pacing", dsp_pacing, ("trader",), title="DSP pacing vs goal"),
        ToolSpec(
            "dsp_trends",
            dsp_trends,
            ("trader", "troubleshoot"),
            title="DSP win rate, bid rate and CPM trend",
        ),
        ToolSpec(
            "dsp_deal_check",
            dsp_deal_check,
            ("trader", "troubleshoot"),
            title="DSP deals not spending",
        ),
    ]
