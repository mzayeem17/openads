"""Month close: what each order and partner owes for one month, and what was paid.

Three figures are kept apart because they answer different questions:

* ``estimated`` – ad-server revenue, known the day after the month ends
* ``payable``   – what the contract says is owed: the agreed count, capped at what was booked
* ``final`` / ``paid`` – what the partner confirmed and what arrived, from the payment file

A figure that is not known is ``None`` and is listed under ``missing``; it is never counted as 0.
"""

from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from openads_core.connectors.base import ConnectorError
from openads_core.files import csv_rows, read_input
from openads_core.reconcile.billing import TERMS
from openads_core.reconcile.compare import gap
from openads_core.reconcile.engine import DOLLARS, AdServerSide, Prepared, prepare, reconcile
from openads_core.reconcile.importer import (
    SYMBOLS,
    decimal_comma,
    parse_date,
    parse_number,
    read_order,
    read_partner_report,
)
from openads_core.reconcile.match import Matcher, Target

# Orders and campaigns hold the same money as their lines, so only lines are added up.
LINE_TYPES = ("line_item", "demand_tag", "deal", "export")
SETTLED = 0.001  # paid within 0.1 % (or 1.00) of what was owed: rounding, not a dispute

_CODES = ("usd", "eur", "gbp", "inr", "cad", "aud", "jpy", "brl", "mxn", "sgd")


def _priced(*names: str) -> tuple[str, ...]:
    """Column names with and without a currency on the end: amount_paid, amount_paid_usd."""
    return names + tuple(f"{n}_{c}" for n in names for c in _CODES)


IO_ALIASES = {
    "line_item_id": (
        "line_item_id", "line_id", "gam_line_item_id", "demand_tag_id", "tag_id",
        "springserve_tag_id",
    ),
    "line_name": (
        "line_name", "line_item", "line_item_name", "name", "placement", "line", "demand_tag",
        "tag_name",
    ),
    "advertiser": ("advertiser", "advertiser_name", "client", "customer", "partner", "bill_to"),
    "start_date": ("start_date", "start", "flight_start"),
    "end_date": ("end_date", "end", "flight_end"),
    "booked": ("goal_impressions", "impressions", "goal", "booked_impressions", "booked"),
    "rate": _priced("cpm", "rate", "net_cpm", "gross_cpm"),
}  # fmt: skip
PAYMENT_ALIASES = {
    "partner": (
        "partner", "partner_name", "payer", "customer", "client", "advertiser", "advertiser_name",
        "buyer", "company", "account", "demand_partner", "name",
    ),
    "line_item_id": ("line_item_id", "line_id", "demand_tag_id", "tag_id"),
    "period": (
        "month", "period", "billing_period", "billing_month", "earnings_month", "invoice_period",
        "service_period", "revenue_month",
    ),
    "final": _priced(
        "final_revenue", "finalized_revenue", "finalised_revenue", "final_amount", "final",
        "final_earnings", "finalized_earnings", "invoice_amount", "invoiced", "approved_amount",
    ),
    "deductions": _priced(
        "deductions", "deduction", "adjustments", "adjustment", "clawback", "ivt_deduction",
        "ivt_deductions", "invalid_traffic", "invalid_traffic_deduction",
    ),
    "paid": _priced(
        "amount_paid", "paid", "paid_amount", "payment", "payment_amount", "net_payment",
        "received",
        "amount_received", "payout", "amount",
    ),
}  # fmt: skip


@dataclass
class Payment:
    label: str
    line_item_id: str | None
    final: float | None
    deductions: float | None
    paid: float | None


@dataclass
class Line:
    id: str
    name: str
    group: str
    on_io: bool
    booked: float | None = None
    cpm: float | None = None
    flight: tuple[date, date] | None = None
    prior: float = 0.0  # delivered in the flight before this month
    delivered: float = 0.0
    outside: float = 0.0  # delivered this month outside the IO dates
    estimated: float = 0.0
    partner: float | None = None
    partner_value: float | None = None
    basis: str = ""
    billable: float | None = None
    payable: float | None = None
    not_billable: float = 0.0  # counted above what was booked
    owed: float = 0.0  # make-good impressions
    provisional: bool = False
    cause: str | None = None
    notes: list[str] = field(default_factory=list)


# ------------------------------------------------------------------------------- reading


_PRICED = {n for a in (IO_ALIASES, PAYMENT_ALIASES) for f in a for n in a[f] if n[-3:] in _CODES}
_SIGN = "".join(SYMBOLS)


def table_currency(text: str, what: str) -> tuple[str | None, bool]:
    """The one currency a table is in, and whether that was read from a bare ``$``.

    Only money columns and money cells count: a campaign may well have CAD or $5 in its name.
    """
    codes, signs = set(), set()
    for c in (c.strip() for r in csv_rows(text) for c in r):
        key = re.sub(r"[^a-z0-9]+", "_", c.lower()).strip("_")
        if key in _PRICED:
            codes.add(key[-3:].upper())
        elif m := re.fullmatch(rf"[^A-Za-z]*({'|'.join(_CODES)})[^A-Za-z]*", c, re.I):
            codes.add(m[1].upper())
        elif m := re.fullmatch(rf"(?:[A-Za-z ]+\()?[^A-Za-z]*([{_SIGN}])[^A-Za-z]*", c):
            signs.add(SYMBOLS[m[1]])
    found = codes or signs
    if len(found) > 1:
        raise ConnectorError(
            f"{what} mixes currencies ({', '.join(sorted(found))}); split it into one file each"
        )
    return next(iter(found), None), not codes and signs == {"USD"}


def _same_money(text: str, what: str, currency: str) -> None:
    code, bare = table_currency(text, what)
    if code not in (None, currency) and not (bare and currency in DOLLARS):
        raise ConnectorError(
            f"{what} is in {code} and the ad server in {currency}. A rate would be a guess: "
            f"convert it to {currency} first"
        )


def _amount(raw: str | None, comma: bool, what: str) -> float | None:
    if not raw or not raw.strip():
        return None
    if re.search(r"\d\s*[kKmM]\b", raw):
        raise ConnectorError(f"cannot read {what} {raw!r}; write the number in full")
    n = parse_number(raw, comma)
    if n is None:
        raise ConnectorError(f"cannot read {what} {raw!r}")
    return n


def read_close_io(source: str, currency: str) -> list[dict[str, Any]]:
    text = read_input(source)
    rows: list[dict[str, Any]] = [
        dict(r) for r in read_order(source, IO_ALIASES, ("line_name", "line_item_id"))
    ]
    _same_money(text, "the IO", currency)
    comma = decimal_comma([r.get("booked", "") for r in rows], [r.get("rate", "") for r in rows])
    for r in rows:
        goal = r.get("booked")
        # A sponsorship is booked as a share of traffic, not a number of impressions.
        r["booked"] = (
            None if goal and "%" in goal else _amount(goal, comma, "the booked impressions")
        )
        r["cpm"] = _amount(r.pop("rate", None), comma, "the CPM")
        for k in ("booked", "cpm"):
            if r[k] is not None and r[k] < 0:
                raise ConnectorError(f"the IO has a negative figure for {r.get('line_name')!r}")
        for k in ("start_date", "end_date"):
            r[k] = date.fromisoformat(r[k]) if r.get(k) else None
        if r["start_date"] and r["end_date"] and r["end_date"] < r["start_date"]:
            raise ConnectorError(f"IO line {r.get('line_name')!r} ends before it starts")
    return rows


_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def parse_month(raw: str) -> str:
    """2026-11, 11/2026, Nov 2026, November-26 or any date in the month, as YYYY-MM."""
    s = raw.strip().lower()
    if m := re.fullmatch(r"(\d{4})[-/. ]?(\d{2})", s):
        year, month = int(m[1]), int(m[2])
    elif m := re.fullmatch(r"(\d{1,2})[-/. ](\d{4})", s):
        year, month = int(m[2]), int(m[1])
    elif (m := re.fullmatch(r"([a-z]{3,9})[-/., ']*(\d{4}|\d{2})", s)) and m[1][:3] in _MONTHS:
        year, month = int(m[2]), _MONTHS.index(m[1][:3]) + 1
        year += 2000 if year < 100 else 0
    elif d := parse_date(raw):
        year, month = d.year, d.month
    else:
        raise ConnectorError(f"cannot read the month {raw!r}; write it as YYYY-MM")
    if not 1 <= month <= 12:
        raise ConnectorError(f"cannot read the month {raw!r}; write it as YYYY-MM")
    return f"{year:04d}-{month:02d}"


def read_payments(source: str, currency: str, month: str) -> tuple[list[Payment], int]:
    """Payment rows for ``month``, and how many rows were for another month."""
    text = read_input(source)
    rows = read_order(source, PAYMENT_ALIASES, ("partner", "line_item_id"), what="payment file")
    figures = ("final", "deductions", "paid")
    if not any(r.get(f) for r in rows for f in figures):
        raise ConnectorError("the payment file needs a paid, final revenue or deductions column")
    _same_money(text, "the payment file", currency)
    comma = decimal_comma([], [r.get(f, "") for r in rows for f in figures])
    out, other = [], 0
    for r in rows:
        if r.get("period") and parse_month(r["period"]) != month:
            other += 1
            continue
        final, cut, paid = (_amount(r.get(f), comma, f"the {f} amount") for f in figures)
        out.append(
            Payment(
                r.get("partner") or r["line_item_id"],
                r.get("line_item_id"),
                final,
                None if cut is None else abs(cut),  # files write a deduction as 50 or as -50
                paid,
            )
        )
    return out, other


# ------------------------------------------------------------------------------- the count


def agreed_count(
    ours: float, theirs: float | None, terms: str, tolerance: float
) -> tuple[float, str, bool]:
    """(impressions to bill, whose count that is, provisional?) under the IO terms."""
    if terms == "ad_server":
        return ours, "ad server", False
    if theirs is None:
        return ours, "ad server (no complete partner count)", True
    if terms == "partner":
        return theirs, "partner", False
    if terms == "lower":
        return (theirs, "partner (lower)", False) if theirs < ours else (ours, "ad server", False)
    g = gap(ours, theirs)
    if g is not None and abs(g) > tolerance:
        return theirs, f"partner (gap over {tolerance:.0%})", False
    return ours, f"ad server (gap within {tolerance:.0%})", False


def _partner_side(
    p: Prepared, eid: str, window: tuple[date, date], delivered: dict[date | None, float]
) -> tuple[float, float | None, int]:
    """The partner's count and spend for one item in ``window``, and the days it left out."""
    count, money, seen = 0.0, None, set()
    for k, c in p.ledger.items():
        if k.entity != eid or (k.date and not window[0] <= k.date <= window[1]):
            continue
        if c.theirs or c.theirs_spend is not None:
            seen.add(k.date)
        count += c.theirs
        if c.theirs_spend is not None:
            money = (money or 0.0) + c.theirs_spend
    if "date" not in p.dims:
        return count, money, 0
    ours = {d: n for d, n in delivered.items() if n > 0 and d and window[0] <= d <= window[1]}
    absent = [n for d, n in ours.items() if d not in seen]
    # A few stray impressions on a day the partner skipped do not make its report incomplete.
    return count, money, len(absent) if sum(absent) > 0.01 * sum(ours.values()) else 0


def _settle(line: Line, terms: str, tolerance: float, start: date, end: date) -> None:
    """Fill in what an IO line owes: the agreed count, capped at what is left of the booking."""
    count, line.basis, line.provisional = agreed_count(
        line.delivered, line.partner, terms, tolerance
    )
    left = count if line.booked is None else max(0.0, line.booked - line.prior)
    line.billable = min(count, left)
    line.not_billable = count - line.billable
    if line.cpm is not None:
        line.payable = round(line.billable * line.cpm / 1000, 2)
        if line.partner is not None:
            line.partner_value = round(line.partner * line.cpm / 1000, 2)
    elif line.delivered:
        line.payable = round(line.estimated * line.billable / line.delivered, 2)
        line.notes.append("The IO has no CPM, so the ad server's rate was used.")
    if line.booked and line.flight and start <= line.flight[1] <= end:
        line.owed = max(0.0, line.booked - line.prior - count)
        if line.owed and not line.prior and line.flight[0] < start:
            line.notes.append(
                "The flight began before this month but no earlier delivery was found: check the "
                "make-good against a report that covers the whole flight."
            )


# ------------------------------------------------------------------------------- the close


def close_month(
    side: AdServerSide,
    start: date,
    end: date,
    *,
    month_over: bool = True,
    order: str | None = None,
    reports: list[str] | None = None,
    payments: str | None = None,
    terms: str = "ad_server_within_tolerance",
    tolerance: float = 0.10,
) -> dict[str, Any]:
    if terms not in TERMS:
        raise ValueError(f"terms must be one of {', '.join(TERMS)}")
    if not 0 <= tolerance < 1:
        raise ValueError("tolerance is a fraction: 0.10 means 10%")
    cur, month = side.currency, f"{start:%Y-%m}"
    side.targets = [t for t in side.targets if t.type in LINE_TYPES]
    targets = {t.id: t for t in side.targets}
    missing: list[dict[str, str]] = []
    notes: list[str] = []

    def lacks(what: str, why: str) -> None:
        missing.append({"what": what, "missing": why})

    # 1. the IO, matched to the ad server
    matcher = Matcher(side.targets)
    booked: dict[str, dict[str, Any]] = {}
    lost: list[Line] = []  # on the IO but nowhere on the ad server
    for r in read_close_io(order, cur) if order else []:
        label = r.get("line_name") or r["line_item_id"]
        if (r["start_date"] and r["start_date"] > end) or (r["end_date"] and r["end_date"] < start):
            continue  # not running this month
        m = matcher.match(r.get("line_item_id"), r.get("line_name"))
        if m is None:
            lacks(label, "this IO line was not found on the ad server")
            lost.append(Line("", label, r.get("advertiser") or label, True, r["booked"], r["cpm"]))
        elif m.target.id in booked:
            lacks(label, f"a second IO line for {m.target.id}; only the first is used")
        else:
            booked[m.target.id] = r
            if m.confidence < 1:
                notes.append(f"IO line {label!r} was matched to {m.target.name!r} by similar name.")

    # 2. the partner reports. One item in two files is one delivery counted twice, not two.
    prepared: dict[str, Prepared] = {}
    unmatched: list[dict[str, Any]] = []
    for n, source in enumerate(reports or [], 1):
        table = read_partner_report(source)
        p = prepare(table, side, start, end)
        if table.dates and not any(start <= d <= end for d in table.dates):
            lacks(f"partner report {n}", f"it has no rows in {month}")
            continue
        if not table.dates:
            notes.append(f"Partner report {n} has no dates: all of it was taken as {month}.")
        unmatched += [{"file": n, **u} for u in p.unmatched]
        for eid in p.targets:
            if eid in prepared:
                lacks(
                    targets[eid].name, f"it is also in partner report {n}; the first report is used"
                )
            else:
                prepared[eid] = p
    causes = {
        i["id"]: i["likely_causes"][0]["label"]
        for p in {id(p): p for p in prepared.values()}.values()
        for i in reconcile(p, threshold=min(tolerance, 0.03) or 0.03)["items"]
        if i["likely_causes"] and prepared.get(i["id"]) is p
    }

    # 3. what the ad server delivered: IO lines from their first day, everything else this month
    first = min([r["start_date"] for r in booked.values() if r["start_date"]] + [start])
    daily: dict[str, dict[date | None, list[float]]] = defaultdict(dict)
    keep = [targets[i] for i in {**booked, **prepared}]
    for o in side.fetch(keep, first, end, ("date",)) if keep else []:
        cell = daily[o.entity].setdefault(o.day, [0.0, 0.0])
        cell[0] += o.impressions
        cell[1] += o.revenue
    if any(None in d for d in daily.values()):
        notes.append(f"The ad-server export has no dates: all of it was taken as {month}.")
    everything: dict[str, float] = defaultdict(float)
    for o in side.fetch(side.targets, start, end, ()):
        everything[o.entity] += o.revenue

    lines = lost
    for eid in keep_order(booked, prepared):
        t, io_row = targets[eid], booked.get(eid)
        r = io_row or {}
        fs = r.get("start_date") or start
        fe = r.get("end_date") or end
        window = (max(fs, start), min(fe, end))
        line = Line(eid, t.name, r.get("advertiser") or t.group or t.name, bool(r))
        for d, (imps, rev) in daily[eid].items():
            if d is None or window[0] <= d <= window[1]:
                line.delivered += imps
                line.estimated += rev
            elif d < start:
                line.prior += imps if d >= fs else 0.0
            elif d <= end:
                line.outside += imps
        if line.outside:
            line.notes.append(
                f"{line.outside:,.0f} impressions ran outside the IO dates and are not billed."
            )
        money = None
        if report := prepared.get(eid):
            count, money, absent = _partner_side(
                report, eid, window, {d: v[0] for d, v in daily[eid].items()}
            )
            line.partner, line.cause = count, causes.get(eid)
            if absent:
                lacks(
                    t.name, f"the partner report shows nothing for {absent} day(s) we delivered on"
                )
        else:
            absent = 0
        if r:
            line.booked, line.cpm = r["booked"], r["cpm"]
            line.flight = (fs, fe) if r["end_date"] else None
            if absent:
                line.partner = None  # a count with days left out is not a count for the month
            elif not report and terms != "ad_server":
                lacks(t.name, "a partner report: it is billed on our count until there is one")
            _settle(line, terms, tolerance, start, end)
        else:
            # An exchange or SSP pays on its own numbers, whatever the ad server says.
            line.basis, line.billable = "partner", line.partner
            line.provisional = bool(absent)
            if money is None and line.delivered and line.partner is not None:
                money = line.estimated * line.partner / line.delivered
                line.notes.append("The report has no usable spend, so our CPM was used.")
            line.payable = line.partner_value = None if money is None else round(money, 2)
        if line.payable is None and (line.delivered or line.partner):
            lacks(t.name, "a price: no CPM or spend to work it out from")
        lines.append(line)
    for eid, rev in sorted(everything.items(), key=lambda kv: -kv[1]):
        if eid not in booked and eid not in prepared and round(rev, 2) > 0:
            t = targets[eid]
            lines.append(Line(eid, t.name, t.group or t.name, False, estimated=rev))
            lacks(t.name, f"an IO line or a partner report ({rev:,.2f} {cur} delivered)")

    # 4. what was paid
    groups = sorted({ln.group for ln in lines})
    by_group = Matcher([Target(f"#{i}", g) for i, g in enumerate(groups)])
    got: dict[str, list[Payment]] = defaultdict(list)
    unknown: list[dict[str, Any]] = []
    group_of = {ln.id.lower(): ln.group for ln in lines if ln.id}
    if payments:
        found, other = read_payments(payments, cur, month)
        if other:
            notes.append(f"{other} payment row(s) are for another month and were left out.")
        for pay in found:
            g = group_of.get((pay.line_item_id or "").lower())
            if g is None and (hit := by_group.match(None, pay.label)):
                g = hit.target.name
                if hit.confidence < 1:
                    notes.append(f"Payment {pay.label!r} was matched to {g!r} by similar name.")
            if g is None:
                unknown.append({"payer": pay.label, "final": pay.final, "paid": pay.paid})
            else:
                got[g].append(pay)

    partners = [
        _partner(g, [ln for ln in lines if ln.group == g], got.get(g, []), bool(payments))
        for g in groups
    ]
    for q in partners:
        if q["status"] == "no payment record":
            lacks(q["partner"], "it is not in the payment file")
    return _result(
        side, month, month_over, terms, tolerance, partners, lines, missing, unmatched, unknown,
        notes, bool(payments),
    )  # fmt: skip


def keep_order(*maps: dict[str, Any]) -> list[str]:
    return list(dict.fromkeys(k for m in maps for k in m))


def _sum(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return round(sum(known), 2) if known else None


def _partner(group: str, lines: list[Line], pays: list[Payment], have_file: bool) -> dict[str, Any]:
    known = all(ln.payable is not None for ln in lines)
    payable = _sum([ln.payable for ln in lines])
    final, cut, paid = (
        _sum([getattr(p, f) for p in pays]) for f in ("final", "deductions", "paid")
    )
    settled = paid if paid is not None else final
    diff = round(settled - payable, 2) if known and None not in (settled, payable) else None  # type: ignore[operator]
    slack = max(1.0, SETTLED * (payable or 0.0))
    reason = None
    if not known:
        status = "needs files"
    elif not have_file:
        status = "no payment file given"
    elif settled is None:
        status = "no payment record"
    elif diff is None:
        status = "needs files"
    elif abs(diff) > slack:
        status = "short" if diff < 0 else "over"
        reason = _reason(diff, slack, settled, cut, lines)
        if paid is None:
            status = "confirmed short, not paid yet" if diff < 0 else "confirmed over, not paid yet"
    else:
        status = "settled" if paid is not None else "confirmed, not paid yet"
    return {
        "partner": group,
        "lines": len(lines),
        "estimated": round(sum(ln.estimated for ln in lines), 2),
        "payable": payable if known else None,
        "final": final,
        "deductions": cut,
        "paid": paid,
        "difference": diff,
        "status": status,
        "likely_reason": reason,
        "provisional": any(ln.provisional for ln in lines),
    }


def _reason(diff: float, slack: float, settled: float, cut: float | None, lines: list[Line]) -> str:
    if cut and abs(diff + cut) <= slack:
        return "the partner's deductions explain all of it"
    theirs = [ln.partner_value for ln in lines]
    if None not in theirs and abs(settled - sum(v or 0.0 for v in theirs)) <= slack:
        why = next((ln.cause for ln in lines if ln.cause), None)
        return "paid on the partner's own count" + (f" ({why})" if why else "")
    extra = sum(ln.not_billable * (ln.cpm or 0.0) / 1000 for ln in lines)
    if extra and abs(diff - extra) <= slack:
        return "over-delivery above the booking was paid as well"
    if cut and diff < 0 and cut < -diff:
        return f"deductions explain {cut:,.2f} of it; the rest is unexplained"
    return "unexplained: ask the partner for a breakdown"


# ------------------------------------------------------------------------------- the answer

CSV_COLUMNS = (
    "month", "partner", "line_item_id", "line_item", "booked_impressions", "delivered_impressions",
    "partner_impressions", "billable_impressions", "billed_on", "cpm", "estimated", "payable",
    "currency", "provisional",
)  # fmt: skip


def _cell(v: Any) -> Any:
    """Spreadsheets run text that starts with these as a formula; a name must stay a name."""
    if v is None:
        return ""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def finance_csv(month: str, cur: str, lines: list[Line]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    for ln in lines:
        row = (
            month, ln.group, ln.id, ln.name, _whole(ln.booked), _whole(ln.delivered),
            _whole(ln.partner), _whole(ln.billable), ln.basis, ln.cpm, round(ln.estimated, 2),
            ln.payable, cur, "yes" if ln.provisional or ln.payable is None else "no",
        )  # fmt: skip
        w.writerow([_cell(v) for v in row])
    return buf.getvalue()


def _whole(x: float | None) -> int | None:
    return None if x is None else round(x)


def _result(
    side: AdServerSide,
    month: str,
    month_over: bool,
    terms: str,
    tolerance: float,
    partners: list[dict[str, Any]],
    lines: list[Line],
    missing: list[dict[str, str]],
    unmatched: list[dict[str, Any]],
    unknown: list[dict[str, Any]],
    notes: list[str],
    have_payments: bool,
) -> dict[str, Any]:
    cur = side.currency

    def m(x: float | None) -> dict[str, Any] | None:
        return None if x is None else {"amount": round(x, 2), "currency": cur}

    totals = {
        k: _sum([p[k] for p in partners])
        for k in ("estimated", "payable", "final", "deductions", "paid", "difference")
    }
    makegoods = [
        {
            "line_item_id": ln.id,
            "line_item": ln.name,
            "partner": ln.group,
            "booked": _whole(ln.booked),
            "impressions_owed": round(ln.owed),
            "value": m(None if ln.cpm is None else ln.owed * ln.cpm / 1000),
        }
        for ln in lines
        if round(ln.owed) > 0
    ]
    over = [
        {
            "line_item_id": ln.id,
            "line_item": ln.name,
            "impressions_not_billable": round(ln.not_billable),
            "value": m(None if ln.cpm is None else ln.not_billable * ln.cpm / 1000),
        }
        for ln in lines
        if round(ln.not_billable) > 0
    ]
    disputes: list[dict[str, Any]] = sorted(
        (p for p in partners if p["likely_reason"]), key=lambda p: -abs(p["difference"])
    )
    status = (
        "month not over"
        if not month_over
        else "needs files"
        if missing or unmatched or unknown
        else "disputed"
        if disputes
        else "ready"
    )
    if not lines:
        verdict = f"Nothing to close for {month}: no delivery, IO line or partner report was found."
    else:
        paid = totals["paid"]
        known = totals["payable"]
        verdict = f"{month}: "
        verdict += (
            "nothing can be billed yet, " if known is None else f"{known:,.2f} {cur} payable, "
        )
        if paid is not None:
            verdict += f"{paid:,.2f} {cur} paid."
        else:
            verdict += "no payment recorded." if have_payments else "no payment file given."
        if disputes:
            d = disputes[0]
            word = "short" if d["difference"] < 0 else "over"
            verdict += (
                f" {len(disputes)} partner(s) do not match; largest: {d['partner']} "
                f"{abs(d['difference']):,.2f} {cur} {word} ({d['likely_reason']})."
            )
        if makegoods:
            owed = sum(round(ln.owed) for ln in lines)
            verdict += f" Make-goods: {owed:,} impressions owed on {len(makegoods)} line(s)."
        if n := len(missing) + len(unmatched) + len(unknown):
            verdict += f" Not ready: {n} item(s) are missing or do not match"
            verdict += f", first {missing[0]['what']}: {missing[0]['missing']}." if missing else "."
        if not month_over:
            verdict += " The month is not over, so every figure is provisional."
    return {
        "verdict": verdict,
        "month": month,
        "status": status,
        "timezone": side.timezone,
        "terms": terms,
        "tolerance": tolerance,
        "totals": {k: m(v) for k, v in totals.items()},
        "partners": [
            {
                k: m(v)
                if k in ("estimated", "payable", "final", "deductions", "paid", "difference")
                else v
                for k, v in p.items()
            }
            for p in partners
        ],
        "lines": [
            {
                "line_item_id": ln.id or None,
                "line_item": ln.name,
                "partner": ln.group,
                "on_io": ln.on_io,
                "booked": _whole(ln.booked),
                "delivered_before": round(ln.prior),
                "delivered": round(ln.delivered),
                "partner_count": _whole(ln.partner),
                "billable": _whole(ln.billable),
                "billed_on": ln.basis or None,
                "cpm": m(ln.cpm),
                "estimated": m(ln.estimated),
                "payable": m(ln.payable),
                "provisional": ln.provisional,
                "likely_cause_of_gap": ln.cause,
                "notes": ln.notes,
            }
            for ln in lines
        ],
        "make_goods": makegoods,
        "over_delivery": over,
        "missing": missing,
        "unmatched_partner_rows": unmatched,
        "unmatched_payments": unknown,
        "finance_csv": finance_csv(month, cur, lines),
        "assumptions": [
            f"IO lines are billed under the terms {terms!r}, up to the booked impressions. "
            "Delivery before this month is the ad server's count.",
            "Items that are in a partner report but not on the IO (exchanges, SSPs) are payable on "
            "the partner's own numbers.",
            "Estimated is ad-server revenue; payable is what the terms say is owed. The payable "
            "total leaves out partners listed as 'needs files'.",
            "A payment within 0.1% (or 1.00) of the amount payable counts as settled.",
            "A make-good is counted when the flight ends in this month. Your IO decides whether it "
            "is owed as impressions or as credit.",
            *notes,
            *dict.fromkeys(side.notes),
        ],
    }
