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
from openads_core.reconcile.importer import parse_date, parse_number

Aliases = dict[str, tuple[str, ...]]
TOTAL_WORDS = ("total", "totals", "grand total", "summary")
MAX_ROWS = 2_000_000


def _is_total(cell: str) -> bool:
    """A totals row: "Total", or the Google Ads form "Total: Account" / "Total: Search terms"."""
    c = cell.strip().lower()
    return c in TOTAL_WORDS or c.startswith(("total:", "total -", "totals:"))


class TableError(ValueError):
    """The report cannot be used; the message says what is missing."""


@dataclass
class Table:
    rows: list[dict[str, str]]
    columns: dict[str, str]  # canonical field -> header as written
    notes: list[str] = field(default_factory=list)

    def has(self, *fields: str) -> bool:
        return all(f in self.columns for f in fields)


def norm(header: str) -> str:
    h = re.sub(r"\([^)]*\)", " ", header.lower())  # "(Adv Currency)", "(USD)"
    return re.sub(r"[^a-z0-9]+", " ", h).strip()


def _detect(headers: list[str], aliases: Aliases) -> dict[str, str]:
    by_norm: dict[str, str] = {}
    for h in headers:
        by_norm.setdefault(norm(h), h)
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
        sample = text[:5000]
        delimiter = (
            "\t"
            if sample.count("\t") > sample.count(",")
            else ";"
            if sample.count(";") > sample.count(",")
            else ","
        )
        grid = [
            r
            for r in csv.reader(io.StringIO(text.lstrip("﻿")), delimiter=delimiter)
            if any(c.strip() for c in r)
        ]
        if not grid:
            raise TableError(f"the {what} is empty")
        # Exports often start with a title block; the header is the first row that names a known column.
        known = {n for names in aliases.values() for n in names}
        start = next(
            (i for i, r in enumerate(grid[:30]) if sum(norm(c) in known for c in r) >= 2), 0
        )
        if start:
            notes.append(f"Skipped {start} title row(s) above the header.")
        headers = [c.strip() for c in grid[start]]
        raw_rows = [
            dict(zip(headers, (c.strip() for c in r), strict=False)) for r in grid[start + 1 :]
        ]
    if len(raw_rows) > MAX_ROWS:
        raise TableError(f"the {what} has more than {MAX_ROWS:,} rows; aggregate it first")
    columns = _detect(headers, aliases)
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
        first = next(iter(raw.values()), "") if raw else ""
        if not any(row.values()) or _is_total(str(first)):
            skipped += 1
            continue
        rows.append(row)
    if skipped:
        notes.append(f"Skipped {skipped} empty or total row(s).")
    if not rows:
        raise TableError(f"the {what} has a header but no data rows")
    notes.append("Columns read: " + ", ".join(f"{h} → {c}" for c, h in columns.items()) + ".")
    return Table(rows, columns, notes)


def num(row: dict[str, str], key: str) -> float:
    """A number from a report cell: 0 when blank or not a number ("1,234", "$5.10", "12%")."""
    value = parse_number(row.get(key))
    return value if value is not None else 0.0


def micros(row: dict[str, str], key: str) -> float:
    """Google Ads API money is in micros (cost_micros); UI exports are in currency units."""
    return num(row, key) / 1_000_000


def day(row: dict[str, str], key: str = "date", order: str = "mdy") -> date | None:
    return parse_date(row.get(key), order)


def date_order(rows: list[dict[str, str]], key: str = "date") -> str:
    """'dmy' when any date has a first part above 12 (31/01/2027), else 'mdy' (ISO dates do not care)."""
    for r in rows:
        m = re.match(r"\s*(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}", r.get(key, ""))
        if m and int(m.group(1)) > 12:
            return "dmy"
    return "mdy"
