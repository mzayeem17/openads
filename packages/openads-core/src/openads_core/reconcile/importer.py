"""Read a partner report (DSP, SSP, CM360, IAS, DV, or an ad-server export) from CSV or TSV.

Columns are found by their common names, so most exports load without a mapping. Every
choice the importer makes (which column, which date order, which rows it skipped) is recorded
in ``notes`` so the result can be checked.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from openads_core.connectors.base import ConnectorError
from openads_core.files import csv_rows, read_input

# canonical field -> header names, best first. Headers are compared after `_norm`.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "date": (
        "date",
        "day",
        "report date",
        "event date",
        "delivery date",
        "date utc",
        "date et",
        "date (utc)",
        "stat date",
        "dt",
    ),
    "id": (
        "line item id",
        "lineitem id",
        "li id",
        "deal id",
        "deal / tag id",
        "deal/tag id",
        "tag id",
        "demand tag id",
        "demand id",
        "placement id",
        "campaign id",
        "order id",
        "ad id",
        "creative id",
        "io line id",
        "id",
    ),
    "name": (
        "line item",
        "line item name",
        "lineitem",
        "campaign",
        "campaign name",
        "deal name",
        "deal",
        "placement",
        "placement name",
        "tag name",
        "demand tag",
        "demand tag name",
        "insertion order",
        "io line",
        "ad name",
        "order",
        "order name",
        "name",
    ),
    "device": (
        "device",
        "device type",
        "device category",
        "device class",
        "platform type",
        "environment",
        "inventory type",
    ),
    "country": ("country", "country code", "geo", "geo country", "market", "country name"),
    "impressions": (
        "net impressions",
        "billable impressions",
        "impressions",
        "impression",
        "imps",
        "delivered impressions",
        "impressions delivered",
        "served impressions",
        "ad server impressions",
        "paid impressions",
        "impressions (net)",
    ),
    "gross_impressions": ("gross impressions", "total impressions", "impressions (gross)"),
    "ivt": (
        "ivt impressions",
        "invalid impressions",
        "filtered impressions",
        "ivt",
        "invalid traffic impressions",
        "ivt filtered impressions",
    ),
    "givt": ("givt impressions", "givt"),
    "sivt": ("sivt impressions", "sivt"),
    "viewable": (
        "viewable impressions",
        "in-view impressions",
        "in view impressions",
        "inview impressions",
        "active view viewable impressions",
        "viewable imps",
    ),
    "measured": (
        "measured impressions",
        "measurable impressions",
        "active view measurable impressions",
    ),
    "clicks": ("clicks", "click", "total clicks"),
    "spend": (
        "net revenue",
        "revenue",
        "spend",
        "media cost",
        "media spend",
        "cost",
        "net spend",
        "gross revenue",
        "earnings",
        "billable cost",
        "amount",
        "total cost",
        "payout",
    ),
}

# A flight or audit date on each row is not the day the impressions were served.
_FLIGHT_DATE = re.compile(r"\b(start|end|flight|created|updated|modified|expiry|expiration)\b")
CURRENCY_HINT = re.compile(r"\b(USD|EUR|GBP|INR|CAD|AUD|JPY|BRL|MXN|SGD)\b", re.I)
SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "₹": "INR", "¥": "JPY"}

DEVICE_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "ctv",
        (
            "connected tv",
            "ctv",
            "ott",
            "smart tv",
            "tv",
            "set top box",
            "settop",
            "stb",
            "streaming device",
            "game console",
        ),
    ),
    ("tablet", ("tablet", "tablets", "ipad")),
    (
        "mobile",
        (
            "mobile",
            "smartphone",
            "phone",
            "mobile web",
            "mobile app",
            "app",
            "in-app",
            "high-end mobile devices",
            "mobile devices",
            "handset",
        ),
    ),
    ("desktop", ("desktop", "pc", "computer", "computers", "web", "desktop web")),
)

COUNTRY_NAMES = {
    "united states": "US",
    "usa": "US",
    "united states of america": "US",
    "canada": "CA",
    "united kingdom": "GB",
    "uk": "GB",
    "great britain": "GB",
    "germany": "DE",
    "france": "FR",
    "india": "IN",
    "australia": "AU",
    "japan": "JP",
    "brazil": "BR",
    "mexico": "MX",
    "spain": "ES",
    "italy": "IT",
    "netherlands": "NL",
    "singapore": "SG",
    "ireland": "IE",
}

TOTAL_WORDS = ("total", "totals", "grand total", "summary", "sum")


@dataclass
class PartnerRow:
    line: int
    day: date | None = None
    entity_id: str | None = None
    entity_name: str | None = None
    device: str | None = None
    country: str | None = None
    impressions: float = 0.0
    gross_impressions: float | None = None
    ivt: float | None = None
    viewable: float | None = None
    measured: float | None = None
    clicks: float | None = None
    spend: float | None = None

    @property
    def key_label(self) -> str:
        return self.entity_id or self.entity_name or "(no id or name)"


@dataclass
class PartnerTable:
    rows: list[PartnerRow]
    columns: dict[str, str]  # canonical -> header used
    currency: str | None = None
    dollar_sign: bool = False  # currency read from a bare "$", which several currencies use
    notes: list[str] = field(default_factory=list)
    skipped: int = 0

    def has(self, name: str) -> bool:
        if name == "ivt":
            return any(n in self.columns for n in ("ivt", "givt", "sivt"))
        return name in self.columns

    @property
    def dates(self) -> list[date]:
        return sorted({r.day for r in self.rows if r.day})

    def describe(self) -> dict[str, object]:
        ds = self.dates
        return {
            "rows": len(self.rows),
            "skipped_rows": self.skipped,
            "columns": self.columns,
            "currency": self.currency,
            "date_range": [ds[0].isoformat(), ds[-1].isoformat()] if ds else None,
            "notes": self.notes,
        }


class ReportImportError(ValueError):
    """The report could not be read."""


def load_text(source: str) -> str:
    """CSV text, or a path to a file. Raises if the path does not exist or may not be read."""
    s = source.strip()
    try:
        text = read_input(source)
    except ValueError as exc:
        raise ReportImportError(str(exc)) from exc
    if (
        text is source
        and "\n" not in s
        and len(s) < 1024
        and s.lower().endswith((".csv", ".tsv", ".txt"))
    ):
        raise ReportImportError(f"file not found: {s}")
    return text


def _norm(h: str) -> str:
    h = h.strip().lower().replace("_", " ")
    h = re.sub(r"\((usd|eur|gbp|inr|cad|aud|jpy|brl|mxn|sgd|\$|€|£)\)", "", h)
    h = re.sub(r"\b(usd|eur|gbp)\b", "", h)
    h = re.sub(r"\s+", " ", h).strip(" :")
    return h


def detect_columns(headers: list[str]) -> dict[str, str]:
    """Map canonical fields to header names. Exact name matches win over partial ones."""
    normed = {h: _norm(h) for h in headers}
    taken: set[str] = set()
    out: dict[str, str] = {}
    # exact matches first, in synonym priority order, then "contains" matches
    for exact in (True, False):
        for canon, names in SYNONYMS.items():
            if canon in out:
                continue
            for name in names:
                hit = next(
                    (
                        h
                        for h, n in normed.items()
                        if h not in taken
                        and not (canon == "date" and not exact and _FLIGHT_DATE.search(n))
                        and (
                            n == name
                            if exact
                            else (len(name) > 3 and re.search(rf"\b{re.escape(name)}\b", n))
                        )
                    ),
                    None,
                )
                if hit:
                    out[canon] = hit
                    taken.add(hit)
                    break
    return out


def parse_number(raw: str | None, decimal_comma: bool = False) -> float | None:
    """``decimal_comma``: the column writes 1.234,56 (set it when other cells show that)."""
    if raw is None:
        return None
    s = raw.strip()
    if not s or s in ("-", "--", "n/a", "N/A", "null", "None"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"[^\d.,\-eE]", "", s)
    s = re.sub(r"(?<!\d)[eE]|[eE](?!-?\d)", "", s)  # the E of EUR, not of 1.5e6
    if decimal_comma or 0 <= s.rfind(".") < s.rfind(",") or s.count(".") > 1:
        s = s.replace(".", "").replace(",", ".")
    elif (
        s.count(",")
        and s.count(".") == 0
        and re.fullmatch(r"-?\d{1,3}(,\d{2,3})*,\d{3}", s) is None
    ):
        s = s.replace(",", ".")  # decimal comma, e.g. 12,5
    s = s.replace(",", "")
    try:
        v = float(s)
    except ValueError:
        return None
    if not math.isfinite(v):  # 1e999
        return None
    return -v if neg else v


_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y%m%d",
    "%d-%b-%Y",
    "%d %b %Y",
    "%d %B %Y",
    "%d-%B-%Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d-%b-%y",
    "%Y.%m.%d",
    "%b %d %Y",
    "%B %d %Y",
)


_NUMERIC_DATE = re.compile(r"^(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})(?!\d)")


def date_order(values: list[str]) -> str:
    """'mdy' or 'dmy' for dates like 03/11/2026. A part over 12 settles it; otherwise day-first only
    when that reads as a run of days and month-first does not (03/11, 04/11, 05/11)."""
    parts = [m for v in values if (m := _NUMERIC_DATE.match(v.strip()))]
    if any(int(m[1]) > 12 for m in parts):
        return "dmy"
    if any(int(m[3]) > 12 for m in parts):
        return "mdy"
    days, months = {int(m[1]) for m in parts}, {int(m[3]) for m in parts}
    in_a_row = len(days) >= 3 and max(days) - min(days) == len(days) - 1
    return "dmy" if in_a_row and len(months) == 1 else "mdy"


def parse_date(raw: str | None, order: str = "mdy") -> date | None:
    if not raw:
        return None
    s = raw.strip()
    if not s:
        return None
    s = re.split(r"[T ](?=\d{1,2}:\d{2})", s)[0].strip()
    m = _NUMERIC_DATE.match(s)
    if m and m.end() == len(s):
        a, b, y = int(m[1]), int(m[3]), int(m[4])
        if m[2] == "." and b <= 12:  # dotted dates are day-first everywhere they are used
            order = "dmy"
        y = y + 2000 if y < 100 else y
        mo, d = (a, b) if order == "mdy" else (b, a)
        try:
            return date(y, mo, d)
        except ValueError:
            return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def normalise_device(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    s = raw.strip().lower().replace("_", " ")
    for canon, words in DEVICE_WORDS:
        if s in words:
            return canon
    for canon, words in DEVICE_WORDS:
        if any(re.search(rf"\b{re.escape(w)}\b", s) for w in words if len(w) > 2):
            return canon
    return s


def normalise_country(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    s = raw.strip()
    if (code := COUNTRY_NAMES.get(s.lower())) is not None:  # "UK" is a name; the code is GB
        return code
    return s.upper() if len(s) == 2 and s.isalpha() else s


def _header_index(rows: list[list[str]]) -> int:
    """Skip report preambles (titles, filters): the header is the first row with ≥ 2 known "
    "columns."""
    for i, row in enumerate(rows[:30]):
        if len(detect_columns([c for c in row if c.strip()])) >= 2:
            return i
    return 0


def decimal_comma(counts: list[str], amounts: list[str]) -> bool:
    """Does this report write 1.234,56? Counts are whole numbers, so 1.234 impressions is 1234."""
    if any(re.search(r"\.\d{1,2}\D*$|,\d{3}\.", v) for v in amounts + counts):
        return False
    if any(re.search(r"\d,\d{1,2}\D*$|\.\d{3},", v) for v in amounts):
        return True
    dotted = [v for v in counts if "." in v]
    return bool(dotted) and all(re.fullmatch(r"\s*\d{1,3}(\.\d{3})+\s*", v) for v in dotted)


def read_partner_report(source: str) -> PartnerTable:
    text = load_text(source).lstrip("﻿")
    raw = csv_rows(text)
    if not raw:  # nothing, or only blank cells such as ";"
        raise ReportImportError("the report is empty")
    hi = _header_index(raw)
    headers = [h.strip() for h in raw[hi]]
    body = raw[hi + 1 :]
    cols = detect_columns(headers)
    notes: list[str] = []
    if hi:
        notes.append(f"Skipped {hi} line(s) above the header row.")
    if "impressions" not in cols:
        if "gross_impressions" in cols:
            cols["impressions"] = cols.pop("gross_impressions")
        else:
            raise ReportImportError(f"no impressions column found in: {', '.join(headers)}")
    if "id" not in cols and "name" not in cols:
        raise ReportImportError(
            f"no line item / deal / campaign column found in: {', '.join(headers)}. "
            "Name a column 'line_item_id', 'deal_id', 'campaign' or similar."
        )
    idx = {canon: headers.index(h) for canon, h in cols.items()}

    def cell(row: list[str], canon: str) -> str | None:
        i = idx.get(canon)
        return row[i] if i is not None and i < len(row) else None

    order = date_order([cell(r, "date") or "" for r in body]) if "date" in cols else "mdy"
    if "date" in cols:
        numeric = [m for r in body if (m := _NUMERIC_DATE.match((cell(r, "date") or "").strip()))]
        slashy = bool(numeric)
        if slashy and all(m[2] == "." for m in numeric):
            order = "dmy"
        if slashy:
            notes.append(
                "Dates read as day/month/year."
                if order == "dmy"
                else "Dates read as month/day/year."
                + (
                    ""
                    if any(int(m[3]) > 12 for m in numeric)
                    else " No day above 12 was seen: check if the report is day-first."
                )
            )

    currency, dollar_sign = None, False
    if "spend" in cols:
        m = CURRENCY_HINT.search(cols["spend"])
        if m:
            currency = m.group(1).upper()
        else:
            sample = next((cell(r, "spend") for r in body if cell(r, "spend")), "") or ""
            m = CURRENCY_HINT.search(sample)
            sign = next((c for sym, c in SYMBOLS.items() if sym in sample), None)
            currency = m.group(1).upper() if m else sign
            dollar_sign = not m and "$" in sample

    counts = ("impressions", "gross_impressions", "ivt", "givt", "sivt", "viewable", "measured")
    comma = decimal_comma(
        [cell(r, k) or "" for r in body for k in counts if k in cols],
        [cell(r, "spend") or "" for r in body],
    )
    if comma:
        notes.append("Numbers read with a decimal comma (1.234,56).")

    def number(row: list[str], canon: str) -> float | None:
        return parse_number(cell(row, canon), comma)

    rows: list[PartnerRow] = []
    skipped = 0
    for n, r in enumerate(body, start=hi + 2):
        labels = (r[0], cell(r, "date"), cell(r, "id"), cell(r, "name"))
        if any((x or "").strip(" :").lower() in TOTAL_WORDS for x in labels):
            skipped += 1
            continue
        imps = number(r, "impressions")
        if imps is None:
            skipped += 1
            continue
        day = parse_date(cell(r, "date"), order) if "date" in cols else None
        if "date" in cols and day is None:
            skipped += 1
            continue
        ivt = number(r, "ivt")
        if ivt is None and ("givt" in cols or "sivt" in cols):
            parts = [number(r, k) for k in ("givt", "sivt")]
            ivt = (
                sum(p for p in parts if p is not None)
                if any(p is not None for p in parts)
                else None
            )
        rows.append(
            PartnerRow(
                line=n,
                day=day,
                entity_id=(cell(r, "id") or "").strip() or None,
                entity_name=(cell(r, "name") or "").strip() or None,
                device=normalise_device(cell(r, "device")),
                country=normalise_country(cell(r, "country")),
                impressions=imps,
                gross_impressions=number(r, "gross_impressions"),
                ivt=ivt,
                viewable=number(r, "viewable"),
                measured=number(r, "measured"),
                clicks=number(r, "clicks"),
                spend=number(r, "spend"),
            )
        )
    if skipped:
        notes.append(
            f"Skipped {skipped} row(s) with no impressions, no readable date, or a total line."
        )
    if not rows:
        raise ReportImportError("no data rows could be read")
    if "gross_impressions" in cols and cols["impressions"] != cols["gross_impressions"]:
        notes.append(f"Compared '{cols['impressions']}' (not '{cols['gross_impressions']}').")
    return PartnerTable(
        rows=rows,
        columns=cols,
        currency=currency,
        dollar_sign=dollar_sign,
        notes=notes,
        skipped=skipped,
    )


BLANK = ("-", "–", "—", "n/a", "tbc", "tbd")


def read_order(
    text_or_path: str,
    aliases: dict[str, tuple[str, ...]],
    names: tuple[str, ...],
    what: str = "IO",
) -> list[dict[str, str]]:
    """An insertion order (table text, or a path to one) as rows keyed by the fields in ``aliases``.
    ``what`` names the document in error messages.

    ``names``: the fields that can identify a line; one of them must be there. Dates come back as
    YYYY-MM-DD, and ``goal_impressions`` and ``cpm`` as plain numbers.
    """
    # A path is read only if it is a table-like, non-hidden file (openads_core.files).
    text = read_input(text_or_path)
    looks_like_file = text.strip().lower().endswith((".csv", ".tsv", ".txt"))
    if text is text_or_path and "\n" not in text and looks_like_file:
        raise ConnectorError(f"{what} file not found: {text.strip()}")
    grid = csv_rows(text)
    if not grid:
        raise ConnectorError(f"the {what} has no header row")

    def columns(cells: list[str]) -> dict[int, str]:
        found: dict[int, str] = {}
        for i, h in enumerate(cells):
            key = re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_")
            for field_name, known in aliases.items():
                if key in known and field_name not in found.values():
                    found[i] = field_name
                    break
        return found

    # A title block often comes first; the header is the first row with two known columns.
    head = next((i for i, r in enumerate(grid[:30]) if len(columns(r)) >= 2), 0)
    lookup = columns(grid[head])
    if not set(names) & set(lookup.values()):
        raise ConnectorError(
            f"the {what} needs a {' or '.join(names).replace('line_name', 'line name')} column"
        )
    rows = []
    for raw in grid[head + 1 :]:
        row = {f: raw[i].strip() for i, f in lookup.items() if i < len(raw)}
        row = {f: v for f, v in row.items() if v.lower() not in BLANK}
        label = next((row[n] for n in names if row.get(n)), raw[0])
        if any(row.values()) and label.strip(" :").lower() not in TOTAL_WORDS:
            rows.append(row)
    if not rows:
        raise ConnectorError(f"the {what} has no line rows")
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
