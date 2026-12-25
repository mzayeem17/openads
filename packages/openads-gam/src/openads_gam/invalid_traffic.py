"""Invalid-traffic exposure: what Google took back, and where to look.

Three sources, each optional because Google gives each to some networks only:

* monthly MCM earnings (deductions per child publisher) and each child's approval status;
* the traffic source of impressions (purchased, organic or not set), a label the page sends;
* ad requests Google rejected (Ads traffic navigator, part of Premium reporting).
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from openads_core.connectors.base import Connector, ConnectorError
from openads_core.model import Dimension, ReportQuery

DEDUCTION_HIGH = 0.05  # share of earnings that is worth a look on its own
JUMP_TIMES = 2.0  # a rise: at least twice the earlier share …
JUMP_POINTS = 0.01  # … and at least one point of earnings more
PURCHASED_HIGH = 0.30  # share of a site's Ad Exchange revenue from purchased traffic
UNLABELLED_HIGH = 0.50
REJECTED_HIGH = 0.05
MIN_IMPRESSIONS = 10_000
MIN_REQUESTS = 10_000

SOURCE_METRICS = ["IMPRESSIONS", "AD_EXCHANGE_REVENUE"]
NAVIGATOR = "ADS_TRAFFIC_NAVIGATOR"
REQUEST_METRICS = [
    "ATN_TOTAL_AD_REQUESTS",
    "ATN_INVALID_AD_REQUESTS",
    "ATN_HBT_INVALID_AD_REQUESTS",
    "ATN_MEDIATION_INVALID_AD_REQUESTS",
]
CLOSED = {
    "CLOSED_INVALID_ACTIVITY": "closed by Google for invalid activity",
    "CLOSED_POLICY_VIOLATION": "closed by Google for a policy violation",
}
LIMITS = [
    "Google does not say why traffic was flagged. This shows exposure and where to look; it "
    "cannot predict a deduction.",
    "Google gives deductions only to networks that use Multiple Customer Management (MCM), per "
    "child publisher and month, never per site or ad unit.",
    "A deduction can also be for unpaid advertisers or policy problems, and Google can change "
    "a month's figures until it is finalized.",
]


@dataclass
class Earning:
    name: str
    currency: str
    earnings: float
    deducted: float | None  # None: Google gave no figure, which is not the same as zero

    @property
    def share(self) -> float | None:
        if self.deducted is None or self.earnings <= 0:
            return None
        return self.deducted / self.earnings


def _amount(m: dict[str, Any]) -> float:
    return float(m.get("units") or 0) + float(m.get("nanos") or 0) / 1e9


def read_earnings(rows: list[dict[str, Any]], currency: str) -> dict[tuple[str, str], Earning]:
    """One entry per child publisher and currency; a child can have a row per delegation type."""
    out: dict[tuple[str, str], Earning] = {}
    for r in rows:
        total, cut = r.get("totalEarnings") or {}, r.get("deductions")
        name = str(r.get("childDisplayName") or r.get("childPublisher") or r.get("child") or "?")
        child = str(r.get("childPublisher") or r.get("child") or name)
        ccy = str(total.get("currencyCode") or (cut or {}).get("currencyCode") or currency)
        taken = None if cut is None else abs(_amount(cut))
        if hit := out.get((child, ccy)):
            hit.earnings += _amount(total)
            hit.deducted = None if None in (hit.deducted, taken) else hit.deducted + taken  # type: ignore[operator]
        else:
            out[child, ccy] = Earning(name, ccy, _amount(total), taken)
    return out


def _months(first: date, back: int) -> list[date]:
    out = [first]
    for _ in range(back):
        out.append((out[-1] - timedelta(days=1)).replace(day=1))
    return out


def _money(amount: float, currency: str) -> dict[str, Any]:
    return {"amount": round(amount, 2), "currency": currency}


def _refused(exc: ConnectorError) -> bool:
    """Google's answer when a network or role does not have a feature."""
    return "HTTP 400" in str(exc) or "HTTP 403" in str(exc)


# --------------------------------------------------------------------------- demo


# (publisher, normal monthly earnings, usual deduction share, last month's share)
DEMO_CHILDREN = [
    ("Fabrikam Living", 20_600.0, 0.004, 0.005),
    ("Northwind Video", 71_400.0, 0.011, 0.082),
    ("Contoso Kids", 3_100.0, 0.020, 0.024),
]
DEMO_PURCHASED = {"northwind-video": 0.46, "acme-news": 0.08, "fabrikam-living": 0.05}
DEMO_REJECTED = {"fabrikam-living": 0.09}


class DemoSource:
    """Synthetic answers in Google's own shapes, beside the demo world and scaled to it."""

    def __init__(self, c: Connector, latest: date) -> None:
        self.c, self.latest, self.currency = c, latest, c.currency

    def mcm_earnings(self, month: date) -> list[dict[str, Any]]:
        def m(x: float) -> dict[str, Any]:
            cents = round(x * 100)
            return {
                "currencyCode": self.currency,
                "units": str(cents // 100),
                "nanos": cents % 100 * 10**7,
            }

        size = 0.95 + 0.01 * (month.month % 6)
        return [
            {
                "childDisplayName": name,
                "childPublisher": f"networks/0/childPublishers/{i}",
                "totalEarnings": m(earned * size),
                "deductions": m(earned * size * (last if month == self.latest else usual)),
            }
            for i, (name, earned, usual, last) in enumerate(DEMO_CHILDREN, 1)
        ]

    def child_publishers(self) -> list[dict[str, Any]]:
        return [
            {
                "displayName": name,
                "approvalStatus": "CLOSED_INVALID_ACTIVITY"
                if name == "Contoso Kids"
                else "APPROVED",
            }
            for name, *_ in DEMO_CHILDREN
        ]

    def native_report(
        self, start: date, end: date, dimensions: list[str], metrics: list[str], **_: Any
    ) -> dict[str, Any]:
        if "TRAFFIC_SOURCE_NAME" not in dimensions:
            rep = self.c.report(
                ReportQuery(
                    start_date=start, end_date=end, dimensions=[Dimension.AD_UNIT, Dimension.SITE]
                )
            )
            return {
                "rows": [
                    {
                        "AD_UNIT_NAME": r.dimensions["ad_unit"],
                        "ATN_TOTAL_AD_REQUESTS": r.requests,
                        "ATN_INVALID_AD_REQUESTS": round(
                            r.requests * DEMO_REJECTED.get(r.dimensions["site"], 0.004)
                        ),
                    }
                    for r in rep.rows
                ]
            }
        rep = self.c.report(
            ReportQuery(
                start_date=start,
                end_date=end,
                dimensions=[Dimension.SITE, Dimension.DEMAND_CHANNEL],
            )
        )
        rows = []
        for r in rep.rows:
            adx = r.dimensions["demand_channel"] == "Ad Exchange"
            bought = DEMO_PURCHASED.get(r.dimensions["site"], 0.0)
            for label, part in (("Purchased", bought), ("Organic", 1 - bought)):
                rows.append(
                    {
                        "SITE": r.dimensions["site"],
                        "TRAFFIC_SOURCE_NAME": label,
                        "IMPRESSIONS": r.impressions * part,
                        "AD_EXCHANGE_REVENUE": r.revenue.amount * part if adx else 0.0,
                    }
                )
        return {"rows": rows}


# --------------------------------------------------------------------------- the three parts


def _deductions(
    c: Any, months: list[date], out: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Fill in ``deductions`` per publisher; return the findings and the lines for the verdict."""
    now = read_earnings(c.mcm_earnings(months[0]), c.currency)
    label = f"{months[0]:%Y-%m}"
    if not now:
        out["unavailable"]["deductions"] = (
            f"Google lists no MCM earnings for {label}: the month may not be ready yet, or no "
            "child publisher earned anything."
        )
        return [], []
    earlier: list[dict[tuple[str, str], Earning]] = []
    for m in months[1:]:
        try:
            got = read_earnings(c.mcm_earnings(m), c.currency)
        except ConnectorError as exc:
            if not _refused(exc):
                raise
            got = {}
        if got:
            earlier.append(got)
        else:
            out["missing_months"].append(f"{m:%Y-%m}")

    findings, table = [], []
    for key, e in now.items():
        past = [p for x in earlier if (p := x.get(key)) and p.share is not None]
        base = sum(p.earnings for p in past)
        usual = sum(p.deducted or 0.0 for p in past) / base if base else None
        table.append(
            {
                "publisher": e.name,
                "earnings": _money(e.earnings, e.currency),
                "deducted": None if e.deducted is None else _money(e.deducted, e.currency),
                "share_of_earnings": None if e.share is None else round(e.share, 4),
                "earlier_share": None if usual is None else round(usual, 4),
                "earlier_months": len(past),
            }
        )
        if not e.deducted:
            continue
        money = _money(e.deducted, e.currency)
        took = f"Google deducted {e.deducted:,.2f} {e.currency} from {e.name} in {label}"
        if e.share is None:
            found = ("deduction_without_earnings", "medium", f"{took}, with no earnings to match.")
        elif (
            usual is not None
            and e.share >= JUMP_TIMES * usual
            and e.share - usual >= JUMP_POINTS - 1e-9
        ):
            found = (
                "deduction_jump",
                "high",
                f"{took}: {e.share:.1%} of earnings, against {usual:.1%} in the earlier months.",
            )
        elif e.share >= DEDUCTION_HIGH:
            found = ("deduction_high", "medium", f"{took}: {e.share:.1%} of earnings.")
        else:
            continue
        findings.append(
            {
                "type": found[0],
                "severity": found[1],
                "publisher": e.name,
                "what": found[2],
                "money": money,
                "check": "Compare this publisher's traffic with the month before: new traffic "
                "suppliers, new sites or apps, click-through rate and country mix.",
            }
        )
    out["deductions"] = sorted(table, key=lambda x: -(x["share_of_earnings"] or 0))
    if unknown := [e.name for e in now.values() if e.deducted is None]:
        out["notes"].append(
            f"Google gave no deduction figure for {', '.join(unknown)}; that is unknown, not zero."
        )

    totals: dict[str, list[Earning]] = defaultdict(list)
    for e in now.values():
        if e.deducted is not None:
            totals[e.currency].append(e)
    lines = []
    for ccy, known in sorted(totals.items()):
        cut, earned = sum(e.deducted or 0.0 for e in known), sum(e.earnings for e in known)
        out["deducted_total"].append(_money(cut, ccy))
        part = f" ({cut / earned:.1%} of earnings)" if earned > 0 else ""
        lines.append(f"{cut:,.2f} {ccy}{part}")
    return findings, [
        f"Google deducted {' and '.join(lines)} in {label}, across {len(now)} child publisher(s)."
    ] if lines else [f"Google gave no deduction figures for {label}."]


def _statuses(c: Any) -> list[dict[str, Any]]:
    out = []
    for r in c.child_publishers():
        status = str(r.get("approvalStatus") or "")
        if status in CLOSED:
            name = str(r.get("displayName") or r.get("name"))
            out.append(
                {
                    "type": "publisher_closed",
                    "severity": "high",
                    "publisher": name,
                    "what": f"{name} was {CLOSED[status]}.",
                    "check": "Stop sending its ad requests through your network, and check for "
                    "the same traffic suppliers at your other publishers.",
                }
            )
    return out


def _traffic(c: Any, start: date, end: date, out: dict[str, Any]) -> list[dict[str, Any]]:
    rows = c.native_report(
        start, end, ["SITE", "TRAFFIC_SOURCE_NAME"], SOURCE_METRICS, interval="total"
    )["rows"]
    sites: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: {"purchased": [0.0, 0.0], "organic": [0.0, 0.0], "not set": [0.0, 0.0]}
    )
    for r in rows:
        label = str(r.get("TRAFFIC_SOURCE_NAME") or "").strip().lower()
        kind = label if label in ("purchased", "organic") else "not set"
        cell = sites[str(r.get("SITE") or "(no site)")][kind]
        cell[0] += float(r.get("IMPRESSIONS") or 0)
        cell[1] += float(r.get("AD_EXCHANGE_REVENUE") or 0)
    imps = sum(v[0] for s in sites.values() for v in s.values())
    if not imps:
        out["unavailable"]["traffic_source"] = "GAM reports no impressions for this month."
        return []

    findings, table = [], []
    for site, s in sites.items():
        seen, revenue = (sum(v[i] for v in s.values()) for i in (0, 1))
        bought = s["purchased"][1]
        share = bought / revenue if revenue > 0 else None
        table.append(
            {
                "site": site,
                "impressions": round(seen),
                "ad_exchange_revenue": _money(revenue, c.currency),
                "purchased_revenue": _money(bought, c.currency),
                "purchased_share_of_revenue": None if share is None else round(share, 4),
                "not_set_share_of_impressions": round(s["not set"][0] / seen, 4) if seen else None,
            }
        )
        if share is not None and share >= PURCHASED_HIGH and seen >= MIN_IMPRESSIONS:
            findings.append(
                {
                    "type": "purchased_traffic",
                    "severity": "medium",
                    "site": site,
                    "what": f"{share:.0%} of Ad Exchange revenue on {site} comes from purchased "
                    f"traffic ({bought:,.2f} {c.currency}).",
                    "money": _money(bought, c.currency),
                    "check": "List who sells this traffic, and pause the newest or cheapest "
                    "supplier first if deductions rise.",
                }
            )
    bought = sum(s["purchased"][1] for s in sites.values())
    unset = sum(s["not set"][0] for s in sites.values()) / imps
    out["traffic_source"] = {
        "sites": sorted(table, key=lambda x: -x["purchased_revenue"]["amount"]),
        "purchased_revenue": _money(bought, c.currency),
        "not_set_share_of_impressions": round(unset, 4),
    }
    if unset >= UNLABELLED_HIGH:
        out["notes"].append(
            f"{unset:.0%} of impressions carry no traffic source, so purchased traffic may be "
            "higher than shown. The page sets it: googletag.pubads().setPrivacySettings("
            "{trafficSource: googletag.enums.TrafficSource.PURCHASED})."
        )
    return findings


def _requests(c: Any, start: date, end: date, out: dict[str, Any]) -> list[dict[str, Any]]:
    rows = c.native_report(
        start, end, ["AD_UNIT_NAME"], REQUEST_METRICS, interval="total", report_type=NAVIGATOR
    )["rows"]
    total, bad, hbt, med = (sum(float(r.get(m) or 0) for r in rows) for m in REQUEST_METRICS)
    if not total:
        out["unavailable"]["rejected_requests"] = "Ads traffic navigator has no ad requests here."
        return []
    findings, table = [], []
    for r in rows:
        n, x = (float(r.get(m) or 0) for m in REQUEST_METRICS[:2])
        share = x / n if n else 0.0
        if x:
            table.append(
                {
                    "ad_unit": r.get("AD_UNIT_NAME"),
                    "ad_requests": round(n),
                    "rejected": round(x),
                    "share": round(share, 4),
                }
            )
        if share >= REJECTED_HIGH and n >= MIN_REQUESTS:
            findings.append(
                {
                    "type": "rejected_requests",
                    "severity": "medium",
                    "ad_unit": r.get("AD_UNIT_NAME"),
                    "what": f"Google rejected {share:.1%} of ad requests on "
                    f"{r.get('AD_UNIT_NAME')} before any demand could bid.",
                    "check": "Open Reporting → Ads traffic navigator → Total ad requests for the "
                    "reason: site or app not approved, a policy issue, or a missing MCM child "
                    "network code.",
                }
            )
    out["rejected_requests"] = {
        "ad_requests": round(total),
        "rejected": round(bad),
        "share": round(bad / total, 4),
        "rejected_for_header_bidding": round(hbt),
        "rejected_for_mediation": round(med),
        "ad_units": sorted(table, key=lambda x: -x["rejected"])[:20],
        "meaning": "Requests Google found not eligible, mostly for site approval, policy or MCM "
        "setup. This is not a count of fraudulent traffic.",
    }
    return findings


def _payments_csv(month: date, totals: list[dict[str, Any]], currency: str) -> str | None:
    mine = [t for t in totals if t["currency"] == currency]
    if not mine:
        return None
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["partner", "month", f"deductions_{currency.lower()}"])
    w.writerow(["Google Ad Exchange", f"{month:%Y-%m}", f"{mine[0]['amount']:.2f}"])
    return buf.getvalue()


def watch(c: Connector, month: date, yesterday: date, earlier_months: int) -> dict[str, Any]:
    """``month`` is the first day of the month to look at."""
    end = (month + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    src: Any = DemoSource(c, month) if c.is_demo else c
    out: dict[str, Any] = {
        "deductions": [],
        "deducted_total": [],
        "missing_months": [],
        "unavailable": {},
        "notes": [],
    }
    findings: list[dict[str, Any]] = []
    lines: list[str] = []

    def part(name: str, why: str, run: Callable[[], list[dict[str, Any]]]) -> None:
        try:
            findings.extend(run())
        except ConnectorError as exc:
            if not _refused(exc):
                raise
            out["unavailable"][name] = why

    def deductions() -> list[dict[str, Any]]:
        found, said = _deductions(src, _months(month, earlier_months), out)
        lines.extend(said)
        return found

    part(
        "deductions",
        "Google refused MCM earnings: this network does not use MCM, or the API user's role "
        "cannot see them.",
        deductions,
    )
    part(
        "publisher_status",
        "Google refused the list of child publishers.",
        lambda: _statuses(src),
    )
    last_day = min(end, yesterday)
    part(
        "traffic_source",
        "Google refused the traffic source report for this network or role.",
        lambda: _traffic(src, month, last_day, out),
    )
    part(
        "rejected_requests",
        "Google refused the Ads traffic navigator report: it needs Premium reporting and a role "
        "that can run it.",
        lambda: _requests(src, month, last_day, out),
    )

    rank = {"high": 0, "medium": 1}
    findings.sort(
        key=lambda f: (rank[f["severity"]], -(f.get("money") or {"amount": 0.0})["amount"])
    )
    if not lines:
        lines = ["No deduction figures. " + out["unavailable"]["deductions"]]
    if findings:
        lines.append(f"{len(findings)} thing(s) to check, first: {findings[0]['what']}")
    elif len(out["unavailable"]) >= 3:
        lines.append("Too little data to judge exposure.")
    else:
        lines.append("Nothing stands out in the data Google gave.")
    assumptions = [
        *LIMITS,
        f"Flags are OpenAds rules of thumb, not Google's: a deduction of {DEDUCTION_HIGH:.0%} of "
        f"earnings, or {JUMP_TIMES:.0f} times the earlier share and {JUMP_POINTS:.0%} of earnings "
        f"more; {PURCHASED_HIGH:.0%} of a site's Ad Exchange revenue from purchased traffic; "
        f"{REJECTED_HIGH:.0%} of an ad unit's requests rejected.",
        "Purchased or organic is what the page tells Google; nobody checks it.",
    ]
    if last_day < end:
        assumptions.append(f"The month is not over: traffic is counted to {last_day}.")
    if c.is_demo:
        assumptions.append("Demo data: synthetic earnings, labels and rejections.")
    return {
        "verdict": " ".join(lines),
        "month": f"{month:%Y-%m}",
        "findings": findings,
        **out,
        "payments_csv": _payments_csv(month, out["deducted_total"], c.currency),
        "next": "Pass payments_csv to month_close(payments=…) to include the deduction. Change "
        "the partner name if your report calls Google something else.",
        "assumptions": assumptions,
    }
