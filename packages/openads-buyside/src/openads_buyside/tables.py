"""Read a report export (CSV / TSV text, or a path to one) into rows with canonical field names.

DSPs and Google Ads name the same thing differently ("Inventory Source", "Deal", "Deal ID"), so
each tool passes the names it understands and gets back plain dicts. Every choice made here
(which header was read as which field, which rows were skipped) goes into ``notes``.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date

from openads_core.files import read_input
from openads_core.reconcile.importer import (
    SYMBOLS,
    TOTAL_WORDS,
    date_order,
    decimal_comma,
    parse_date,
    parse_number,
)

Aliases = dict[str, tuple[str, ...]]
MAX_ROWS = 2_000_000
CURRENCY: Aliases = {
    "currency": ("currency", "currency code", "customer currencycode", "advertiser currency")
}
DATES = ("date", "start", "end")
# Conversions are here, not with the counts: attribution splits them, so 0.333 is a third of one.
AMOUNTS = ("spend", "cost", "budget", "revenue", "floor", "avg_bid", "value", "conversions")
COUNTS = (
    *("impressions", "imp_goal", "clicks", "bids", "bid_requests"),
    *("below_floor", "creative_blocked"),
)
# DV360 ends a file with the settings it was run with.
FOOTER = re.compile(r"(report time|date range|group by|filter by|mrc accredited metrics)\b", re.I)


def _is_total(cells: list[str]) -> bool:
    """A totals row: the only words in it are "Total", or Google's "Total: Search terms"."""
    words = [
        c.strip(" :").lower()
        for c in cells
        if re.search(r"[^\W\d_]{2}", c)
        and not re.fullmatch(r"[A-Z]{3}", c.strip())
        and parse_date(c) is None
    ]
    return bool(words) and all(
        w in TOTAL_WORDS or w.startswith(("total:", "total -", "totals:")) for w in words
    )


class TableError(ValueError):
    """The report cannot be used; the message says what is missing."""


@dataclass
class Table:
    rows: list[dict[str, str]]
    columns: dict[str, str]  # canonical field -> header as written
    notes: list[str] = field(default_factory=list)
    currency: str | None = None  # as the report states it

    def has(self, *fields: str) -> bool:
        return all(f in self.columns for f in fields)


def norm(header: str, *, whole: bool = False) -> str:
    h = header.lower()
    if not whole:
        h = re.sub(r"\([^)]*\)", " ", h)  # "(Adv Currency)", "(USD)"
    return re.sub(r"[^a-z0-9]+", " ", h).strip()


def _detect(headers: list[str], aliases: Aliases) -> dict[str, str]:
    by_norm: dict[str, str] = {}
    for whole in (True, False):  # "Inventory Source ID (External)" is not "Inventory Source ID"
        for h in headers:
            by_norm.setdefault(norm(h, whole=whole), h)
    found: dict[str, str] = {}
    for canonical, names in aliases.items():
        for name in names:
            if name in by_norm and by_norm[name] not in found.values():
                found[canonical] = by_norm[name]
                break
    return found


def _records_from_json(text: str) -> list[dict[str, str]] | None:
    """Rows pasted as JSON: a list of objects, or an API answer with a ``results`` / ``rows`` list.

    Nested objects are flattened with dots, so a Google Ads row
    ``{"searchTermView": {"searchTerm": "x"}, "metrics": {"clicks": 3}}`` gets the headers
    ``searchTermView.searchTerm`` and ``metrics.clicks``.
    """
    stripped = text.lstrip()
    if not stripped.startswith(("[", "{")):
        return None
    try:
        data = json.loads(stripped)
    except ValueError:
        return None
    if isinstance(data, dict):
        data = next(
            (data[k] for k in ("results", "rows", "data") if isinstance(data.get(k), list)), None
        )
    if not isinstance(data, list):
        return None

    def flat(obj: object, prefix: str, out: dict[str, str]) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                flat(v, f"{prefix}.{k}" if prefix else str(k), out)
        elif obj is not None and not isinstance(obj, list):
            out[prefix] = str(obj)

    rows = []
    for item in data:
        if isinstance(item, dict):
            row: dict[str, str] = {}
            flat(item, "", row)
            rows.append(row)
    return rows


def read_table(
    source: str, aliases: Aliases, *, required: tuple[str, ...] = (), what: str = "report"
) -> Table:
    """Parse ``source`` and rename the columns it recognises. ``required`` fields must be present."""
    text = read_input(source, (".csv", ".tsv", ".txt", ".json"))
    if not text.strip():
        raise TableError(f"the {what} is empty")
    if (text.count("\ufffd") + text.count("\x00")) > len(text) / 20:
        raise TableError(
            f"the {what} is not a text file (a spreadsheet or archive?); export it as CSV first"
        )
    notes: list[str] = []
    records = _records_from_json(text)
    if records is not None:
        headers = list(dict.fromkeys(k for r in records for k in r))
        raw_rows = records
    else:
        known = {n for names in aliases.values() for n in names}

        def known_columns(row: list[str]) -> int:
            return sum(norm(c) in known or norm(c, whole=True) in known for c in row)

        def rows_of(body: str, delimiter: str) -> list[list[str]]:
            lines = io.StringIO(body, newline=None)
            try:
                rows = list(csv.reader(lines, delimiter=delimiter, skipinitialspace=True))
            except csv.Error as exc:
                raise TableError(f"the {what} cannot be read as a table: {exc}") from exc
            return [r for r in rows if any(c.strip() for c in r)]

        text = text.lstrip("﻿")
        head = "\n".join(text.splitlines()[:40])
        delimiter = max(
            ",\t;|", key=lambda d: max((known_columns(r) for r in rows_of(head, d)), default=0)
        )
        grid = rows_of(text, delimiter)
        if not grid:
            raise TableError(f"the {what} is empty")
        # Exports often start with a title block; the header is the first row that names a known column.
        start = next((i for i, r in enumerate(grid[:30]) if known_columns(r) >= 2), 0)
        if start:
            notes.append(f"Skipped {start} title row(s) above the header.")
        headers = [c.strip() for c in grid[start]]
        end = next(
            (i for i, r in enumerate(grid) if i > start and FOOTER.match(r[0].strip())), None
        )
        raw_rows = [
            dict(zip(headers, (c.strip() for c in r), strict=False)) for r in grid[start + 1 : end]
        ]
    if len(raw_rows) > MAX_ROWS:
        raise TableError(f"the {what} has more than {MAX_ROWS:,} rows; aggregate it first")
    columns = _detect(headers, aliases | CURRENCY)
    missing = [f for f in required if f not in columns]
    if missing:
        wanted = "; ".join(f"{f} (e.g. {', '.join(aliases[f][:2])})" for f in missing)
        raise TableError(
            f"the {what} has no column for: {wanted}. Columns found: {', '.join(headers[:25])}"
        )
    rows: list[dict[str, str]] = []
    skipped = 0
    for raw in raw_rows:
        row = {canonical: (raw.get(header) or "").strip() for canonical, header in columns.items()}
        if not any(row.values()) or _is_total([str(c or "") for c in raw.values()]):
            skipped += 1
            continue
        rows.append(row)
    if skipped:
        notes.append(f"Skipped {skipped} empty or total row(s).")
    if not rows:
        raise TableError(f"the {what} has a header but no data rows")
    notes.append("Columns read: " + ", ".join(f"{h} → {c}" for c, h in columns.items()) + ".")
    _plain(rows)
    return Table(rows, columns, notes, _currency(rows, columns, what))


def _plain(rows: list[dict[str, str]]) -> None:
    """Dates as YYYY-MM-DD, and figures written 1.234,56 as 1234.56."""

    def cells(fields: tuple[str, ...]) -> list[str]:
        return [r[f] for r in rows for f in fields if r.get(f)]

    order = date_order(cells(DATES))
    comma = decimal_comma(cells(COUNTS), cells(AMOUNTS))
    for r in rows:
        for f in DATES:
            if (d := parse_date(r.get(f), order)) is not None:
                r[f] = d.isoformat()
        if comma:
            for f in (*COUNTS, *AMOUNTS):
                if (n := parse_number(r.get(f), True)) is not None:
                    r[f] = f"{n:.15g}"


def _currency(rows: list[dict[str, str]], columns: dict[str, str], what: str) -> str | None:
    """The currency the report names: in a column, in a heading like "Cost (EUR)", or by its sign."""
    codes = {c for r in rows if re.fullmatch(r"[A-Z]{3}", c := r.pop("currency", "").upper())}
    columns.pop("currency", None)
    if not codes:
        heads = [columns[f] for f in AMOUNTS if f in columns]
        codes = {m[1] for h in heads if (m := re.search(r"\(([A-Z]{3})\)", h)) and m[1] != "CPM"}
    if not codes:
        amounts = "".join(r.get(f, "") for r in rows[:200] for f in AMOUNTS)
        codes = {code for sign, code in SYMBOLS.items() if sign in amounts}
    if len(codes) > 1:
        raise TableError(
            f"the {what} mixes currencies ({', '.join(sorted(codes))}), which cannot be added up; export one currency at a time"
        )
    return next(iter(codes), None)


def money_unit(asked: str | None, *tables: Table | None) -> str:
    """The currency to label amounts with: the caller's, else the report's own, else USD."""
    stated = {t.currency for t in tables if t and t.currency}
    if len(stated) > 1:
        raise TableError(
            f"the reports are in different currencies ({', '.join(sorted(stated))}); convert one of them first"
        )
    return asked or next(iter(stated), "USD")


def num(row: dict[str, str], key: str) -> float:
    """A number from a report cell: 0 when blank or not a number ("1,234", "$5.10", "12%")."""
    value = parse_number(row.get(key))
    return value if value is not None else 0.0


def micros(row: dict[str, str], key: str) -> float:
    """Google Ads API money is in micros (cost_micros); UI exports are in currency units."""
    return num(row, key) / 1_000_000


def day(row: dict[str, str], key: str = "date") -> date | None:
    return parse_date(row.get(key))
