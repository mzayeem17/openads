"""A client-ready wrap-up of one order: booked vs delivered, by day, creative and size.

No rates, revenue, priorities or IDs go in it. The same figures come back as data, HTML and CSV.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from html import escape
from typing import Any

from openads_core.connectors.base import Connector, ConnectorError
from openads_core.model import Dimension, Entity, EntityType, ReportQuery
from openads_core.reconcile.close import _cell, _partner_side
from openads_core.reconcile.engine import from_connector, prepare
from openads_core.reconcile.importer import read_partner_report

from openads_gam.pacing import GONE, _day, with_creatives

NEVER_RAN = (*GONE, "draft", "inactive")
EXTENSION = 30  # days GAM may keep serving past the booked end
GOALS = {
    "goal_impressions": "impressions",
    "goal_clicks": "clicks",
    "goal_viewable_impressions": "viewable",
}
CSV_COLUMNS = (
    "section", "name", "start", "end", "booked", "booked_unit", "delivered_pct_of_booked",
    "impressions", "clicks", "ctr", "viewability", "third_party_impressions", "difference",
)  # fmt: skip


@dataclass
class Tally:
    impressions: float = 0.0
    clicks: float = 0.0
    measurable: float = 0.0
    viewable: float = 0.0

    def add(self, *n: float) -> None:
        self.impressions += n[0]
        self.clicks += n[1]
        self.measurable += n[2]
        self.viewable += n[3]

    def out(self) -> dict[str, Any]:
        return {
            "impressions": round(self.impressions),
            "clicks": round(self.clicks),
            "ctr": round(self.clicks / self.impressions, 6) if self.impressions else None,
            "viewability": round(self.viewable / self.measurable, 4) if self.measurable else None,
        }


@dataclass
class Placement:
    line: Entity
    start: date
    end: date | None
    days: dict[date, Tally] = field(default_factory=lambda: defaultdict(Tally))

    @property
    def total(self) -> Tally:
        t = Tally()
        for d in self.days.values():
            t.add(d.impressions, d.clicks, d.measurable, d.viewable)
        return t

    def booked(self) -> tuple[float | None, str]:
        a = self.line.attributes
        for key, unit in GOALS.items():
            if a.get(key):
                return float(a[key]), unit
        if a.get("goal_daily"):
            return None, f"{int(a['goal_daily']):,} a day"
        if a.get("goal_percent"):
            return None, f"{a['goal_percent']:g}% share"
        return None, "no goal"


def _measures(r: Any) -> tuple[float, float, float, float]:
    return r.impressions, r.clicks, r.measurable_impressions, r.viewable_impressions


def _deliver(c: Connector, placements: list[Placement], start: date, end: date) -> None:
    """Daily delivery per line. Rows carry names, so lines that share one are asked separately."""
    todo = list(placements)
    while todo:
        by_name = {p.line.name: p for p in reversed(todo)}
        batch = list(by_name.values())
        todo = [p for p in todo if by_name[p.line.name] is not p]
        rep = c.report(
            ReportQuery(
                start_date=start,
                end_date=end,
                dimensions=[Dimension.DEMAND, Dimension.DATE],
                filters={Dimension.DEMAND: [p.line.id for p in batch]},
            )
        )
        by_id = {p.line.id: p for p in batch}
        for r in rep.rows:
            name = r.dimensions["demand"]
            p = by_name.get(name) or by_id.get(name)
            if p and r.impressions + r.clicks > 0:
                p.days[date.fromisoformat(r.dimensions["date"])].add(*_measures(r))


def _by_size(c: Connector, ids: list[str], start: date, end: date) -> dict[str, Tally]:
    rep = c.report(
        ReportQuery(
            start_date=start,
            end_date=end,
            dimensions=[Dimension.AD_SIZE],
            filters={Dimension.DEMAND: ids},
        )
    )
    out: dict[str, Tally] = defaultdict(Tally)
    for r in rep.rows:
        out[r.dimensions["ad_size"].replace(" ", "")].add(*_measures(r))
    return out


def _client_size(size: str) -> str:
    return f"{size[:-1]} video" if size[-2:-1].isdigit() and size.endswith("v") else size


NATIVE = (
    "IMPRESSIONS",
    "CLICKS",
    "ACTIVE_VIEW_MEASURABLE_IMPRESSIONS",
    "ACTIVE_VIEW_VIEWABLE_IMPRESSIONS",
)


def _by_creative(
    c: Any, lines: list[Entity], start: date, end: date, sizes: dict[str, Tally]
) -> list[tuple[str, Tally]]:
    if not c.is_demo:
        rep = c.native_report(
            start,
            end,
            ["CREATIVE_ID", "CREATIVE_NAME"],
            list(NATIVE),
            {"LINE_ITEM_ID": [e.id for e in lines]},
            interval="total",
        )
        found: dict[str, tuple[str, Tally]] = {}
        for r in rep["rows"]:
            _, t = found.setdefault(str(r["CREATIVE_ID"]), (str(r["CREATIVE_NAME"]), Tally()))
            t.add(*(float(r.get(m) or 0) for m in NATIVE))
        return list(found.values())
    # The demo network reports by size, not by creative: share each size among its creatives.
    ids = dict.fromkeys(
        i for e in lines for i in with_creatives(c, e).attributes.get("creatives", [])
    )
    creatives = [cr for i in ids if (cr := c.entity(i))]
    out = []
    for cr in creatives:
        size = str(cr.attributes.get("size"))
        same = sum(1 for x in creatives if str(x.attributes.get("size")) == size)
        if got := sizes.get(size):
            out.append((cr.name, Tally(*(x / same for x in vars(got).values()))))
    return out


def _third_party(
    c: Connector, source: str, placements: list[Placement], start: date, end: date
) -> tuple[list[dict[str, Any]], list[str]]:
    side = from_connector(c)
    mine = {p.line.id: p for p in placements}
    side.targets = [t for t in side.targets if t.id in mine]
    table = read_partner_report(source)
    p = prepare(table, side, start, end)
    rows, notes = [], []
    for eid in p.targets:
        days: dict[date | None, float] = {d: t.impressions for d, t in mine[eid].days.items()}
        theirs, _, absent = _partner_side(p, eid, (start, end), days)
        ours = sum(days.values())
        name = mine[eid].line.name
        if absent:
            notes.append(
                f"The third-party report has no rows for {absent} delivery day(s) of {name}."
            )
        rows.append(
            {
                "name": name,
                "impressions": round(ours),
                "third_party_impressions": round(theirs),
                "difference": round(theirs / ours - 1, 4) if ours and not absent else None,
            }
        )
    if p.unmatched:
        notes.append(f"{len(p.unmatched)} item(s) in the third-party report match no line here.")
    if not rows:
        notes.append("Nothing in the third-party report matches this order, so it was left out.")
    elif not table.dates:
        notes.append("The third-party report has no dates: it was taken as the whole period.")
    return rows, notes


def find_order(c: Connector, ref: str) -> Entity:
    want = ref.strip().lower()
    orders = c.entities(EntityType.ORDER)
    hits = [o for o in orders if want in (o.id.lower(), o.id.partition("-")[2])]
    hits = hits or [o for o in orders if o.name.lower() == want]
    hits = hits or [o for o in orders if want and want in o.name.lower()]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise ConnectorError(f"no GAM order {ref!r}")
    names = "; ".join(f"{o.id} = {o.name}" for o in hits[:8])
    raise ConnectorError(f"{ref!r} matches {len(hits)} orders, so name one by id: {names}")


def campaign_report(
    c: Connector,
    ref: str,
    yesterday: date,
    start_date: date | None = None,
    end_date: date | None = None,
    third_party: str | None = None,
) -> dict[str, Any]:
    order = find_order(c, ref)
    every = [
        Placement(
            e,
            _day(e.attributes["start"]),
            _day(e.attributes["end"]) if e.attributes.get("end") else None,
        )
        for e in c.entities(EntityType.LINE_ITEM)
        if e.parent_id == order.id and e.attributes.get("start")
    ]
    if not every:
        raise ConnectorError(f"{order.name} has no line items with a start date")
    first = start_date or min(p.start for p in every)
    last_booked = max(p.end or yesterday for p in every)
    last = min(end_date or last_booked + timedelta(days=EXTENSION), yesterday)
    notes: list[str] = []
    if first <= last:
        _deliver(c, [p for p in every if p.start <= last], first, last)
    elif start_date:
        raise ConnectorError(f"there is no complete day between {first} and {last}")
    placements = [p for p in every if p.days or p.line.status not in NEVER_RAN]
    if not placements:
        raise ConnectorError(f"no line item in {order.name} has run")
    placements.sort(key=lambda p: (p.start, p.line.name))
    ran = [p for p in placements if p.days]
    if end_date is None:  # stop at the booked end unless something served after it
        served = max((max(p.days) for p in ran), default=last)
        last = max(min(last, last_booked), served)

    total = Tally()
    daily: dict[date, Tally] = defaultdict(Tally)
    rows = []
    booked = counted = 0.0
    for p in placements:
        t = p.total
        for d, x in p.days.items():
            daily[d].add(x.impressions, x.clicks, x.measurable, x.viewable)
            total.add(x.impressions, x.clicks, x.measurable, x.viewable)
        goal, unit = p.booked()
        whole = p.start >= first  # otherwise part of what it delivered is outside the period
        pct = round(getattr(t, unit) / goal, 4) if goal and whole else None
        if goal and whole and unit == "impressions":
            booked += goal
            counted += t.impressions
        rows.append(
            {
                "name": p.line.name,
                "start": p.start.isoformat(),
                "end": p.end.isoformat() if p.end else None,
                "booked": round(goal) if goal else None,
                "booked_unit": "viewable impressions" if unit == "viewable" else unit,
                "delivered_pct_of_booked": pct,
                **t.out(),
            }
        )
        if goal and not whole:
            notes.append(f"{p.line.name} began before {first}, so it has no share of booking here.")
    sizes = _by_size(c, [p.line.id for p in ran], first, last) if ran else {}
    creatives = _by_creative(c, [p.line for p in ran], first, last, sizes) if ran else []
    theirs: list[dict[str, Any]] = []
    if third_party and ran:
        theirs, more = _third_party(c, third_party, ran, first, last)
        notes += more

    def ranked(items: Iterable[tuple[str, Tally]]) -> list[dict[str, Any]]:
        kept = [(n, t) for n, t in items if t.impressions + t.clicks > 0]
        return [{"name": n, **t.out()} for n, t in sorted(kept, key=lambda x: -x[1].impressions)]

    adv = c.entity(str(order.parent_id)) if order.parent_id else None
    over = last_booked <= yesterday and (end_date is None or end_date >= last_booked)
    data: dict[str, Any] = {
        "campaign": order.name,
        "advertiser": order.attributes.get("advertiser") or (adv.name if adv else None),
        "start_date": first.isoformat(),
        "end_date": last.isoformat(),
        "timezone": c.timezone,
        "final": over,
        "totals": {
            "booked_impressions": round(booked) or None,
            "delivered_pct_of_booked": round(counted / booked, 4) if booked else None,
            **total.out(),
        },
        "line_items": rows,
        "daily": [{"date": d.isoformat(), **daily[d].out()} for d in sorted(daily)],
        "creatives": ranked(creatives),
        "sizes": ranked((_client_size(n), t) for n, t in sizes.items()),
        "third_party": theirs,
    }
    sums = data["totals"]
    verdict = f"{order.name}: {sums['impressions']:,} impressions"
    if booked:
        verdict += f", {sums['delivered_pct_of_booked']:.0%} of the {round(booked):,} booked"
    if sums["ctr"] is not None:
        verdict += f"; CTR {sums['ctr']:.2%}"
    if sums["viewability"] is not None:
        verdict += f"; {sums['viewability']:.0%} viewable"
    verdict += f". {first} to {last}, " + ("final." if over else "still running.")
    return {
        "verdict": verdict,
        **data,
        "html": to_html(data),
        "csv": to_csv(data),
        "assumptions": [
            "Rates, revenue, priorities and IDs are left out. Names appear as they are in GAM, so "
            "check that none holds something internal before you send it.",
            "Viewability is Google Active View: viewable divided by measurable impressions.",
            *(
                ["Demo data: each size's delivery is shared equally among its creatives."]
                if c.is_demo
                else []
            ),
        ],
        "notes": notes,
    }


# -------------------------------------------------------------------------------- the files


def to_csv(data: dict[str, Any]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, CSV_COLUMNS, lineterminator="\n", extrasaction="ignore")
    w.writeheader()

    def put(section: str, row: dict[str, Any]) -> None:
        w.writerow({k: _cell(v) for k, v in ({"section": section} | row).items()})

    t = data["totals"]
    put(
        "total",
        {
            **t,
            "name": data["campaign"],
            "start": data["start_date"],
            "end": data["end_date"],
            "booked": t["booked_impressions"],
            "booked_unit": "impressions" if t["booked_impressions"] else "",
        },
    )
    for key, section in (
        ("line_items", "line item"),
        ("daily", "day"),
        ("creatives", "creative"),
        ("sizes", "size"),
        ("third_party", "third party"),
    ):
        for row in data[key]:
            put(section, {"name": row.get("date")} | row)
    return buf.getvalue()


def _n(v: Any) -> str:
    return "–" if v is None else f"{v:,}"


def _p(v: float | None, places: int = 0) -> str:
    return "–" if v is None else f"{v:.{places}%}"


def _table(title: str, heads: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return ""
    th = "".join(f'<th scope="col">{h}</th>' for h in heads)
    body = "".join(
        f'<tr><th scope="row">{escape(r[0])}</th>'
        + "".join(f"<td>{escape(x)}</td>" for x in r[1:])
        + "</tr>"
        for r in rows
    )
    return (
        f"<h2>{title}</h2><div class=t><table><thead><tr>{th}</tr></thead>"
        f"<tbody>{body}</tbody></table></div>"
    )


def _bars(daily: list[dict[str, Any]]) -> str:
    """Daily impressions as bars, with a gap for a day that served nothing."""
    if len(daily) < 2:
        return ""
    first = date.fromisoformat(daily[0]["date"])
    span = (date.fromisoformat(daily[-1]["date"]) - first).days + 1
    top = max(d["impressions"] for d in daily) or 1
    step = 720 / span
    bars = ""
    for d in daily:
        h = 140 * d["impressions"] / top
        x = (date.fromisoformat(d["date"]) - first).days * step
        bars += (
            f'<rect x="{x:.1f}" y="{150 - h:.1f}" width="{step * 0.8:.1f}" height="{h:.1f}">'
            f"<title>{d['date']}: {d['impressions']:,}</title></rect>"
        )
    return (
        "<h2>Impressions by day</h2>"
        f'<svg viewBox="0 0 720 172" role="img" aria-label="Impressions by day, highest {top:,}">'
        f'{bars}<text x="0" y="168">{daily[0]["date"]}</text>'
        f'<text x="720" y="168" text-anchor="end">{daily[-1]["date"]}</text></svg>'
        f"<p class=s>Highest day: {top:,} impressions.</p>"
    )


STYLE = (
    "body{font:16px/1.5 system-ui,sans-serif;color:#1b1f24;background:#fff;max-width:860px;"
    "margin:40px auto;padding:0 20px}h1{font-size:28px;margin:0}"
    "h2{font-size:18px;margin:36px 0 8px}"
    ".s{color:#57606a;margin:4px 0}dl{display:flex;flex-wrap:wrap;gap:12px 40px;margin:28px 0}"
    "dt{color:#57606a;font-size:14px}dd{margin:0;font-size:26px;font-weight:600}.t{overflow-x:auto}"
    "table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:8px 12px 8px 0;"
    "border-bottom:1px solid #d8dee4;text-align:right;font-variant-numeric:tabular-nums}"
    "td{white-space:nowrap}th:first-child{text-align:left;font-weight:500}thead th{color:#57606a}"
    "svg{width:100%;height:auto}rect{fill:#2f6f9f}text{font-size:12px;fill:#57606a}"
)


def to_html(data: dict[str, Any]) -> str:
    t = data["totals"]
    facts = [("Impressions", _n(t["impressions"]))]
    if t["booked_impressions"]:
        facts += [
            ("Booked", _n(t["booked_impressions"])),
            ("Delivered", _p(t["delivered_pct_of_booked"])),
        ]
    facts += [
        ("Clicks", _n(t["clicks"])),
        ("CTR", _p(t["ctr"], 2)),
        ("Viewable", _p(t["viewability"])),
    ]
    measures = ["Impressions", "Clicks", "CTR", "Viewable"]

    def cells(r: dict[str, Any]) -> list[str]:
        return [_n(r["impressions"]), _n(r["clicks"]), _p(r["ctr"], 2), _p(r["viewability"])]

    lines = [
        [
            r["name"],
            f"{r['start']} to {r['end'] or 'open'}",
            r["booked_unit"]
            if r["booked"] is None
            else _n(r["booked"])
            + ("" if r["booked_unit"] == "impressions" else f" {r['booked_unit']}"),
            _p(r["delivered_pct_of_booked"]),
            *cells(r),
        ]
        for r in data["line_items"]
    ]
    who = f"{escape(data['advertiser'])} · " if data["advertiser"] else ""
    status = "Final report" if data["final"] else "Campaign still running"
    title = escape(data["campaign"])
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{title}</title><style>{STYLE}</style></head><body><h1>{title}</h1>"
        f"<p class=s>{who}{data['start_date']} to {data['end_date']} · {status}</p><dl>"
        + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in facts)
        + "</dl>"
        + _table("Placements", ["Placement", "Dates", "Booked", "Delivered", *measures], lines)
        + _bars(data["daily"])
        + _table(
            "Creatives",
            ["Creative", *measures],
            [[r["name"], *cells(r)] for r in data["creatives"]],
        )
        + _table("Sizes", ["Size", *measures], [[r["name"], *cells(r)] for r in data["sizes"]])
        + _table(
            "Third-party count",
            ["Placement", "Ad server", "Third party", "Difference"],
            [
                [
                    r["name"],
                    _n(r["impressions"]),
                    _n(r["third_party_impressions"]),
                    "–" if r["difference"] is None else f"{r['difference']:+.1%}",
                ]
                for r in data["third_party"]
            ],
        )
        + f"<p class=s>Days are in {escape(data['timezone'])} time. Viewable means Google Active "
        "View: viewable impressions as a share of those that could be measured.</p></body></html>"
    )
