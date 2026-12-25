"""Trafficking QA for GAM (OpenAds GAM module G5).

Two checks an ad-ops team runs before and after launch:

* ``qa_line_items`` – will these line items serve, and are they set up to the house rules?
  (creatives, approval, sizes, click URLs and trackers, type vs priority, goal, rate, flight,
  naming.)
* ``qa_against_io`` – does what is trafficked match the insertion order? (dates, time zone,
  goal, CPM, line type, geo, devices, sizes, frequency cap, click URL.)
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from openads_core.connectors.base import Connector, ConnectorError
from openads_core.files import csv_rows, read_input
from openads_core.model import Entity, EntityType
from openads_core.reconcile.importer import (
    TOTAL_WORDS,
    date_order,
    decimal_comma,
    normalise_country,
    normalise_device,
    parse_date,
    parse_number,
)
from openads_core.reconcile.match import same_numbers
from openads_core.tools.adops import _score

from openads_gam.pacing import GONE, compute_pacing, creative_causes, with_creatives

SEVERITY = ("blocking", "high", "medium", "low")
CACHEBUSTER = re.compile(r"%%CACHEBUSTER%%|\[timestamp\]|\[cachebuster\]|%%TIMESTAMP%%", re.I)
NAMING_ENV = "OPENADS_GAM_NAMING_PATTERN"

# GAM line item types and the priorities they normally run at.
TYPE_PRIORITY: dict[str, tuple[int, int]] = {
    "SPONSORSHIP": (4, 4),
    "STANDARD": (6, 10),
    "NETWORK": (12, 12),
    "BULK": (12, 12),
    "PRICE_PRIORITY": (12, 12),
    "AD_EXCHANGE": (12, 12),
    "ADSENSE": (12, 12),
    "PREFERRED_DEAL": (12, 12),
    "HOUSE": (16, 16),
}
NEEDS_CREATIVES = ("STANDARD", "SPONSORSHIP", "NETWORK", "BULK", "HOUSE")
DIRECT_TYPES = ("STANDARD", "SPONSORSHIP")


def _issue(check: str, severity: str, finding: str, fix: str, **evidence: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"check": check, "severity": severity, "finding": finding, "fix": fix}
    if evidence:
        out["evidence"] = evidence
    return out


def _advertiser(c: Connector, line: Entity) -> str:
    order = c.entity(line.parent_id) if line.parent_id else None
    return str((order.attributes.get("advertiser") if order else None) or "")


def _naming(line: Entity, advertiser: str) -> dict[str, Any] | None:
    pattern = os.environ.get(NAMING_ENV)
    if pattern:
        if re.fullmatch(pattern, line.name):
            return None
        return _issue(
            "naming",
            "low",
            f"Name does not match the naming pattern {pattern!r}.",
            "Rename the line item to the house convention.",
        )
    parts = [p.strip() for p in re.split(r"\s+[–—-]\s+", line.name)]
    if len(parts) >= 3 and (not advertiser or parts[0].lower() == advertiser.lower()):
        return None
    return _issue(
        "naming",
        "low",
        "Name does not follow 'Advertiser – Campaign – Format' "
        f"(found {len(parts)} part(s){'' if not advertiser else f', advertiser {advertiser}'}).",
        f"Rename it, or set {NAMING_ENV} to your own convention (a regular expression).",
    )


def _creative_hygiene(c: Connector, line: Entity) -> list[dict[str, Any]]:
    out = []
    for cid in with_creatives(c, line).attributes.get("creatives") or []:
        cr = c.entity(cid)
        if cr is None:
            continue
        url = str(cr.attributes.get("click_url") or "")
        if cr.attributes.get("click_url", "") is None:
            pass  # GAM keeps no landing page for this creative, so there is nothing to check
        elif not url:
            out.append(
                _issue(
                    "click_url",
                    "high",
                    f"{cr.name} ({cid}) has no click-through URL.",
                    "Add the landing page from the IO.",
                    creative=cid,
                )
            )
        elif not url.lower().startswith("https://"):
            out.append(
                _issue(
                    "click_url",
                    "high",
                    f"{cr.name} ({cid}) click URL is not HTTPS: {url}",
                    "Use the https:// landing page; mixed content can be blocked by browsers.",
                    creative=cid,
                    click_url=url,
                )
            )
        for t in cr.attributes.get("trackers") or []:
            if not str(t).lower().startswith("https://"):
                out.append(
                    _issue(
                        "tracker",
                        "high",
                        f"{cr.name} ({cid}) tracker is not HTTPS: {t}",
                        "Ask the vendor for the https:// tag.",
                        creative=cid,
                    )
                )
            elif not CACHEBUSTER.search(str(t)):
                out.append(
                    _issue(
                        "tracker",
                        "medium",
                        f"{cr.name} ({cid}) tracker has no cache-buster macro, so cached "
                        "requests undercount impressions (and widen discrepancies).",
                        "Replace the fixed value with %%CACHEBUSTER%%.",
                        creative=cid,
                        tracker=t,
                    )
                )
    return out


def check_line(c: Connector, line: Entity, as_of: date) -> list[dict[str, Any]]:
    a = line.attributes
    lt = str(a.get("line_item_type") or "")
    issues: list[dict[str, Any]] = []

    if lt in NEEDS_CREATIVES:
        for cause in creative_causes(c, line):
            issues.append(
                _issue(cause.key, cause.severity, cause.finding, cause.fix, **cause.evidence)
            )
        issues += _creative_hygiene(c, line)

    prio = a.get("priority")
    if lt in TYPE_PRIORITY and prio is not None:
        lo, hi = TYPE_PRIORITY[lt]
        if not lo <= int(prio) <= hi:
            issues.append(
                _issue(
                    "priority",
                    "medium",
                    f"{lt} line item at priority {prio}; {lt} normally runs at "
                    + (f"{lo}" if lo == hi else f"{lo}–{hi}")
                    + ".",
                    "Check the priority: it decides which line items this one beats.",
                )
            )

    if lt == "STANDARD" and not any(v for k, v in a.items() if k.startswith("goal_")):
        issues.append(
            _issue("goal", "high", "STANDARD line item has no impression goal.", "Set the IO goal.")
        )
    if lt == "SPONSORSHIP" and not a.get("goal_percent"):
        issues.append(
            _issue("goal", "medium", "Sponsorship has no share-of-voice goal.", "Set goal %.")
        )
    rate = float((a.get("rate") or {}).get("amount") or 0)
    if lt in DIRECT_TYPES and rate <= 0:
        issues.append(
            _issue("rate", "high", "Direct line item has a zero rate.", "Set the IO CPM.")
        )

    start, end = a.get("start"), a.get("end")
    if start and end:
        s, e = date.fromisoformat(str(start)[:10]), date.fromisoformat(str(end)[:10])
        if e < s:
            issues.append(
                _issue("flight", "blocking", f"End date {e} is before start {s}.", "Fix dates.")
            )
        elif a.get("goal_impressions") and s <= as_of:
            p = compute_pacing(c, [line], as_of)[0]
            blocking = any(i["severity"] == "blocking" for i in issues)
            if p.status == "not delivering" and not blocking:
                issues.append(
                    _issue(
                        "not_delivering",
                        "high",
                        f"Started {s} but has not served.",
                        "Run gam_delivery_doctor on it.",
                    )
                )

    if lt in DIRECT_TYPES:
        naming = _naming(line, _advertiser(c, line))
        if naming:
            issues.append(naming)

    issues.sort(key=lambda i: SEVERITY.index(i["severity"]))
    return issues


def qa_line_items(
    c: Connector, as_of: date, search: str | None = None, include_programmatic: bool = False
) -> dict[str, Any]:
    lines = []
    for e in c.entities(EntityType.LINE_ITEM, search=search):
        a = e.attributes
        lt = str(a.get("line_item_type") or "")
        if not include_programmatic and lt not in (*DIRECT_TYPES, "HOUSE"):
            continue
        end = a.get("end")
        if (end and date.fromisoformat(str(end)[:10]) < as_of) or e.status in GONE:
            continue
        lines.append(e)
    results: list[dict[str, Any]] = []
    counts = dict.fromkeys(SEVERITY, 0)
    for e in lines:
        issues = check_line(c, e, as_of)
        for i in issues:
            counts[i["severity"]] += 1
        worst = issues[0]["severity"] if issues else None
        results.append(
            {
                "line_item_id": e.id,
                "name": e.name,
                "ready_to_serve": worst not in ("blocking", "high"),
                "worst": worst,
                "issues": issues,
            }
        )
    results.sort(key=lambda r: (SEVERITY.index(r["worst"]) if r["worst"] else 9, r["line_item_id"]))
    not_ready = [r for r in results if not r["ready_to_serve"]]
    verdict = f"{len(results)} line item(s) checked: " + (
        f"{len(not_ready)} not ready to serve ("
        + ", ".join(f"{r['line_item_id']}: {r['issues'][0]['check']}" for r in not_ready)
        + ")"
        if not_ready
        else "all ready to serve"
    )
    other = sum(1 for r in results if r["ready_to_serve"] and r["issues"])
    if other:
        verdict += f"; {other} more with minor issues"
    return {
        "verdict": verdict + ".",
        "counts": {k: v for k, v in counts.items() if v},
        "line_items": results,
    }


# --------------------------------------------------------------------------- IO vs trafficking

ALIASES = {
    "line_item_id": ("line_item_id", "line_id", "gam_line_item_id"),
    "line_name": ("line_name", "line_item", "line_item_name", "name", "placement", "line"),
    "start_date": ("start_date", "start", "flight_start"),
    "end_date": ("end_date", "end", "flight_end"),
    "time_zone": ("time_zone", "timezone", "tz"),
    "goal_impressions": ("goal_impressions", "impressions", "goal", "booked_impressions"),
    "cpm": ("cpm", "cpm_usd", "rate", "net_cpm", "gross_cpm"),
    "priority": ("priority", "line_type", "line_item_type", "type"),
    "geo": ("geo", "geos", "countries", "country"),
    "devices": ("devices", "device"),
    "sizes": ("sizes", "size", "creative_sizes"),
    "frequency_cap": ("frequency_cap", "freq_cap", "frequency"),
    "click_url": ("click_url", "landing_page", "click_through_url"),
}
IO_TYPES = {
    "standard": "STANDARD",
    "sponsorship": "SPONSORSHIP",
    "network": "NETWORK",
    "bulk": "BULK",
    "price priority": "PRICE_PRIORITY",
    "house": "HOUSE",
}
FIELD_SEVERITY = {
    "start_date": "high",
    "end_date": "high",
    "goal_impressions": "high",
    "cpm": "high",
    "geo": "high",
    "click_url": "high",
    "time_zone": "medium",
    "priority": "medium",
    "devices": "medium",
    "sizes": "medium",
    "frequency_cap": "medium",
}


def _key(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_")


def read_io(text_or_path: str) -> list[dict[str, str]]:
    """Parse IO CSV text (or a path to a .csv file) into rows keyed by canonical field names."""
    # A path is read only if it is a table-like, non-hidden file (openads_core.files).
    text = read_input(text_or_path)
    looks_like_file = text.strip().lower().endswith((".csv", ".tsv", ".txt"))
    if text is text_or_path and "\n" not in text and looks_like_file:
        raise ConnectorError(f"IO file not found: {text.strip()}")
    grid = csv_rows(text)
    if not grid:
        raise ConnectorError("the IO has no header row")

    def columns(cells: list[str]) -> dict[int, str]:
        found: dict[int, str] = {}
        for i, h in enumerate(cells):
            for field, names in ALIASES.items():
                if _key(h) in names and field not in found.values():
                    found[i] = field
                    break
        return found

    # A title block often comes first; the header is the first row with two known columns.
    head = next((i for i, r in enumerate(grid[:30]) if len(columns(r)) >= 2), 0)
    lookup = columns(grid[head])
    if not {"line_name", "line_item_id"} & set(lookup.values()):
        raise ConnectorError("the IO needs a line name or line_item_id column")
    rows = []
    for raw in grid[head + 1 :]:
        row = {f: raw[i].strip() for i, f in lookup.items() if i < len(raw)}
        row = {f: v for f, v in row.items() if v.lower() not in BLANK}
        label = row.get("line_name") or row.get("line_item_id") or raw[0]
        if any(row.values()) and label.strip(" :").lower() not in TOTAL_WORDS:
            rows.append(row)
    if not rows:
        raise ConnectorError("the IO has no line rows")
    order = date_order([r[f] for r in rows for f in ("start_date", "end_date") if r.get(f)])
    figures = ("goal_impressions", "cpm")
    comma = decimal_comma(*([r.get(f, "") for r in rows] for f in figures))
    for row in rows:
        for f in figures:
            if (n := parse_number(row.get(f), comma)) is not None:
                row[f] = f"{n:.15g}"
        for f in ("start_date", "end_date"):
            if row.get(f):
                d = parse_date(row[f], order)
                if d is None:
                    raise ConnectorError(f"cannot read the date {row[f]!r}; write it as YYYY-MM-DD")
                row[f] = d.isoformat()
    return rows


def number(row: dict[str, str], field: str) -> float:
    n = parse_number(row[field])
    if n is None:
        raise ConnectorError(f"cannot read {field} {row[field]!r}")
    return n


def io_type(v: str) -> str:
    v = v.strip().lower().replace("_", " ")
    return next((t for name, t in IO_TYPES.items() if v.startswith(name)), v.upper())


def io_sizes(v: str) -> set[str]:
    return _split(re.sub(r"(?<=\d)\s*[x×*]\s*(?=\d)", "x", v.lower()))


def _split(v: str) -> set[str]:
    return {x.strip() for x in re.split(r"[;,|/]", v) if x.strip()}


BLANK = ("-", "–", "—", "n/a", "tbc", "tbd")
NO_CAP = ("none", "no", "no cap", "uncapped", "unlimited")
ANYWHERE = {"all", "worldwide", "global", "any", "ros"}


def _countries(v: str) -> set[str]:
    """IO geos as country codes; 'ALL' / 'worldwide' means untargeted (empty set)."""
    return {normalise_country(x) or x for x in _split(v) if x.lower() not in ANYWHERE}


_CAP = re.compile(
    r"(\d+)\s*x?\s*(?:times|views?|imps?|impressions?)?\s*(?:per|/|every|a|in)\s*"
    r"(?:(?:user|person|viewer)\s*(?:per|/|every|a)?\s*)?(\d+)?\s*"
    r"(minute|min|hour|hr|day|week|month|lifetime|pod|stream)"
)
_SAME_PERIOD = {(24, "hour"): (1, "day"), (7, "day"): (1, "week"), (60, "minute"): (1, "hour")}


def _caps(v: str) -> set[Any]:
    """``3/day``, ``3 per user per day`` and ``3 per 24 hours`` are the same cap."""
    out: set[Any] = set()
    for part in filter(None, (p.strip().lower() for p in re.split(r"[;,]", v))):
        if part in NO_CAP:
            continue
        m = _CAP.fullmatch(part.rstrip("s"))
        if m is None:
            out.add(re.sub(r"\s+", " ", part))
            continue
        unit = {"min": "minute", "hr": "hour"}.get(m[3], m[3])
        out.add((int(m[1]), *_SAME_PERIOD.get((int(m[2] or 1), unit), (int(m[2] or 1), unit))))
    return out


ZONES = {
    "et": "America/New_York",
    "est": "America/New_York",
    "edt": "America/New_York",
    "ct": "America/Chicago",
    "cst": "America/Chicago",
    "cdt": "America/Chicago",
    "mt": "America/Denver",
    "pt": "America/Los_Angeles",
    "pst": "America/Los_Angeles",
    "pdt": "America/Los_Angeles",
    "cet": "Europe/Berlin",
    "bst": "Europe/London",
    "gmt": "UTC",
}


def _same_zone(io_v: str, network: str) -> bool:
    """Whether both names keep the same clock, summer and winter."""
    try:
        zones = [ZoneInfo(ZONES.get(z.strip().lower(), z.strip())) for z in (io_v, network)]
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return io_v == network
    a, b = ([datetime(2026, m, 15, tzinfo=z).utcoffset() for m in (1, 7)] for z in zones)
    return a == b


def _url(u: str) -> tuple[str, ...]:
    p = urlsplit(u.strip())
    return (p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), p.query, p.fragment)


def _norm_name(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[–—-]", "-", s)).strip().lower()


def _match(row: dict[str, str], lines: list[Entity], used: set[str]) -> tuple[Entity | None, str]:
    lid = row.get("line_item_id")
    if lid:
        hit = next((e for e in lines if e.id.removeprefix("li-") == lid.removeprefix("li-")), None)
        return hit, "id"
    name = row.get("line_name", "")
    exact = [e for e in lines if _norm_name(e.name) == _norm_name(name) and e.id not in used]
    if exact:
        return exact[0], "name"
    scored = sorted(
        ((_score(name, e.name), e) for e in lines if e.id not in used),
        key=lambda x: -x[0],
    )
    scored = [x for x in scored if same_numbers(name, x[1].name)]  # flight 1 is not flight 2
    if scored and scored[0][0] >= 0.85:
        return scored[0][1], "fuzzy name"
    return None, ""


def _trafficked(c: Connector, line: Entity) -> dict[str, Any]:
    a = line.attributes
    devices = set(a.get("devices") or [])
    for uid in [] if devices else a.get("targeted_units") or []:
        u = c.entity(uid)
        if u:
            devices |= set(u.attributes.get("devices") or [])
    ids = with_creatives(c, line).attributes.get("creatives") or []
    creatives = [cr for cid in ids if (cr := c.entity(cid))]
    return {
        "start_date": str(a.get("start", ""))[:10],
        "end_date": str(a.get("end", ""))[:10],
        "time_zone": c.timezone,
        "goal_impressions": a.get("goal_impressions"),
        "cpm": float((a.get("rate") or {}).get("amount") or 0),
        "priority": a.get("line_item_type"),
        "priority_number": a.get("priority"),
        "geo": {x for x in a.get("countries") or [] if x != "ALL"},
        "devices": devices,
        "sizes": set(a.get("sizes") or []),
        "frequency_cap": a.get("frequency_cap") or "",
        # None: GAM keeps no landing page for that creative, so there is nothing to compare.
        "click_url": {
            str(url) for cr in creatives if (url := cr.attributes.get("click_url", "")) is not None
        },
    }


def _compare(field: str, io_v: str, t: dict[str, Any]) -> dict[str, Any] | None:
    tv = t[field]
    shown: Any = tv
    if field in ("start_date", "end_date"):
        ok = io_v == tv
    elif field == "time_zone":
        ok = _same_zone(io_v, tv)
    elif field == "goal_impressions":
        ok = round(parse_number(io_v) or 0) == int(tv or 0)
    elif field == "cpm":
        ok, shown = abs((parse_number(io_v) or 0) - tv) < 0.005, f"{tv:.2f}"
    elif field == "priority":
        if io_v.strip().isdigit():  # the priority number rather than the line type
            ok, shown = int(io_v) == t["priority_number"], t["priority_number"]
        else:
            ok = io_type(io_v) == tv
    elif field == "geo":
        want_s = _countries(io_v)
        if want_s == tv:
            return None
        # An untargeted line (all countries) is wider than any IO geo list.
        return {
            "io": sorted(want_s),
            "trafficked": sorted(tv) or ["ALL"],
            "missing_on_line": sorted(want_s - tv) if tv else [],
            "extra_on_line": sorted(tv - want_s) if tv else ["ALL"],
        }
    elif field in ("devices", "sizes"):
        if field == "sizes":
            want_s, have = io_sizes(io_v), {x.lower() for x in tv}
        else:
            want_s = {normalise_device(x) or x for x in _split(io_v) if x.lower() not in ANYWHERE}
            have = set(tv)
            if not have:  # open to every device
                if not want_s or want_s >= {"desktop", "mobile", "tablet"}:
                    return None
                return {
                    "io": sorted(want_s),
                    "trafficked": ["ALL"],
                    "missing_on_line": [],
                    "extra_on_line": ["ALL"],
                }
        if want_s == have:
            return None
        return {
            "io": sorted(want_s),
            "trafficked": sorted(have),
            "missing_on_line": sorted(want_s - have),
            "extra_on_line": sorted(have - want_s),
        }
    elif field == "frequency_cap":
        ok, shown = _caps(io_v) == _caps(str(tv)), tv or "none"
    elif field == "click_url":
        bad = sorted(u for u in tv if _url(u) != _url(io_v))
        ok, shown = not bad, bad or sorted(tv)
    else:  # pragma: no cover - every aliased field is handled above
        return None
    return None if ok else {"io": io_v, "trafficked": shown}


FIX = {
    "start_date": "Align the flight start with the IO.",
    "end_date": "Align the flight end with the IO (or get the IO amended).",
    "time_zone": "Confirm which time zone the IO dates are in; GAM uses the network time zone.",
    "goal_impressions": "Set the goal to the IO's booked impressions.",
    "cpm": "Set the rate to the IO CPM; billing uses the trafficked rate.",
    "priority": "Use the line item type the IO sold.",
    "geo": "Match geo targeting to the IO.",
    "devices": "Match device targeting (or the inventory) to the IO.",
    "sizes": "Add or remove sizes (and creatives) to match the IO.",
    "frequency_cap": "Set the frequency cap from the IO.",
    "click_url": "Update the creatives' click-through URL to the IO landing page.",
}


def qa_against_io(c: Connector, io_text: str) -> dict[str, Any]:
    rows = read_io(io_text)
    lines = [e for e in c.entities(EntityType.LINE_ITEM) if e.status not in GONE]
    used: set[str] = set()
    checked = []
    mismatches: list[dict[str, Any]] = []
    unmatched = []
    orders: set[str] = set()
    for i, row in enumerate(rows, start=1):
        line, how = _match(row, lines, used)
        label = row.get("line_name") or row.get("line_item_id") or f"row {i}"
        if line is None:
            unmatched.append(label)
            mismatches.append(
                {
                    "io_line": label,
                    "line_item_id": None,
                    "field": "line_item",
                    "severity": "blocking",
                    "io": label,
                    "trafficked": None,
                    "fix": "Traffic this IO line, or check its name/ID matches GAM.",
                }
            )
            continue
        used.add(line.id)
        if line.parent_id:
            orders.add(line.parent_id)
        t = _trafficked(c, line)
        fields = [f for f in FIELD_SEVERITY if row.get(f)]
        line_issues = []
        for f in fields:
            diff = _compare(f, row[f], t)
            if diff:
                line_issues.append(f)
                mismatches.append(
                    {
                        "io_line": label,
                        "line_item_id": line.id,
                        "field": f,
                        "severity": FIELD_SEVERITY[f],
                        **diff,
                        "fix": FIX[f],
                    }
                )
        checked.append(
            {
                "io_line": label,
                "line_item_id": line.id,
                "matched_by": how,
                "fields_checked": fields,
                "mismatched_fields": line_issues,
            }
        )
    # Lines trafficked in the same order(s) but not on the IO.
    extra = [
        {"line_item_id": e.id, "name": e.name}
        for e in lines
        if e.parent_id in orders and e.id not in used
    ]
    for x in extra:
        mismatches.append(
            {
                "io_line": None,
                "line_item_id": x["line_item_id"],
                "field": "line_item",
                "severity": "high",
                "io": None,
                "trafficked": x["name"],
                "fix": "Trafficked but not on the IO: confirm it was sold, or archive it.",
            }
        )
    mismatches.sort(key=lambda m: SEVERITY.index(m["severity"]))
    if mismatches:
        by_line: dict[str, list[str]] = {}
        for m in mismatches:
            by_line.setdefault(m["line_item_id"] or m["io_line"], []).append(
                m["field"].replace("_", " ")
            )
        verdict = (
            f"{len(rows)} IO line(s) checked: {len(mismatches)} mismatch(es) — "
            + "; ".join(f"{k}: {', '.join(v)}" for k, v in by_line.items())
            + "."
        )
    else:
        verdict = f"{len(rows)} IO line(s) checked: trafficking matches the IO."
    return {
        "verdict": verdict,
        "mismatches": mismatches,
        "lines": checked,
        "assumptions": [
            "Devices are the line's device targeting, or else its ad units' devices.",
            "Dates are compared in the network time zone; the IO time_zone column is checked "
            "separately.",
        ],
    }
