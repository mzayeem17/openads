"""Random and damaged input: tools answer or refuse with a clear message, and totals do not depend on row order."""

from __future__ import annotations

import random
import tomllib
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from test_cases import USUAL, partner_rows, plain, to_csv, verdicts

from openads_core.analysis.bridge import Side, revenue_bridge
from openads_core.analysis.floors import Source as Demand
from openads_core.analysis.floors import estimate_bands, parse_bid_report, simulate
from openads_core.reconcile.importer import (
    ReportImportError,
    parse_date,
    parse_number,
    read_partner_report,
)
from openads_core.reports.alerts import load_rules
from openads_core.reports.refresh import analyse, read_test

amount = st.just(0.0) | st.floats(0.001, 1e9)
cell = st.text(
    alphabet=st.characters(blacklist_characters='\r\n"', blacklist_categories=("Cs",)), max_size=12
)
HEADERS = "Date,Line item ID,Device,Country,Impressions,Spend\n"


@given(st.lists(amount, min_size=6, max_size=6))
def test_bridge_always_adds_up(v: list[float]) -> None:
    b = revenue_bridge(Side(*v[:3]), Side(*v[3:]))
    parts = (b.requests_effect, b.fill_effect, b.ecpm_effect)
    # Floats keep about 15 digits, so huge effects that cancel out leave a rounding error.
    slack = 1e-3 + 1e-12 * max(map(abs, parts))
    assert sum(parts) == pytest.approx(v[5] - v[2], rel=1e-6, abs=slack)


@given(st.integers(0, 10**9), st.sampled_from([",", ".", " ", ""]))
def test_whole_numbers_survive_any_thousands_mark(n: int, mark: str) -> None:
    text = f"{n:,}".replace(",", mark)
    assert parse_number(text, decimal_comma=mark == ".") == n


@given(
    st.floats(0, 1e8).map(lambda x: round(x, 2)),
    st.sampled_from(["USD", "EUR", "GBP", "$", "€"]),
    st.booleans(),
)
def test_amounts_survive_currency_and_decimal_comma(x: float, cur: str, comma: bool) -> None:
    text = f"{x:,.2f}"
    if comma:
        text = text.translate(str.maketrans(",.", ".,"))
    for shown in (f"{cur} {text}", f"{text} {cur}", f"{cur}{text}"):
        assert parse_number(shown, comma) == pytest.approx(x)


@given(st.dates(date(2020, 1, 1), date(2035, 12, 31)))
def test_dates_read_back(d: date) -> None:
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%d %B %Y", "%d-%b-%Y", "%B %d, %Y", "%d.%m.%Y", "%Y/%m/%d"):
        assert parse_date(d.strftime(fmt)) == d
    assert (
        parse_date(d.strftime("%d/%m/%Y"), "dmy") == parse_date(d.strftime("%m-%d-%Y"), "mdy") == d
    )


@given(st.lists(st.lists(cell, min_size=1, max_size=8), max_size=8))
def test_damaged_rows_are_refused_or_skipped(rows: list[list[str]]) -> None:
    text = (
        HEADERS + "2026-11-10,li-1,mobile,US,100,1.00\n" + "".join(",".join(r) + "\n" for r in rows)
    )
    try:
        table = read_partner_report(text)
    except ReportImportError:
        return
    assert len(table.rows) + table.skipped <= len(rows) + 1


@example(";")
@given(st.text(max_size=300))
def test_any_text_is_a_clean_refusal(text: str) -> None:
    for read in (
        read_partner_report,
        parse_bid_report,
        lambda t: analyse(read_test(t)),
        load_rules,
    ):
        try:
            read(text)
        except (ValueError, tomllib.TOMLDecodeError) as exc:
            assert str(exc)


def test_row_order_and_case_do_not_matter() -> None:
    a = plain(300)
    rows = [
        {**r, "imps": r["imps"] * (0.6 if r["id"] == "li-8101" else 1)} for r in partner_rows(a)
    ]
    want = verdicts(a, to_csv(rows, USUAL))
    random.Random(1).shuffle(rows)
    cols: dict[str, Any] = {k.upper(): v for k, v in reversed(USUAL.items())}
    cols["LINE ITEM ID"] = lambda r: r["id"].upper()
    assert verdicts(a, to_csv(rows, cols)) == want


@settings(deadline=None)
@given(
    st.lists(st.tuples(st.floats(1, 1e6), st.floats(0.2, 30)), min_size=1, max_size=5),
    st.floats(0, 20),
    st.floats(0, 40),
    st.floats(0, 1),
)
def test_floor_simulation_stays_possible(
    sources: list[tuple[float, float]], now: float, new: float, share: float
) -> None:
    demand = [Demand(str(i), n, n * e / 1000) for i, (n, e) in enumerate(sources)]
    bands = estimate_bands(demand, now)
    total = sum(n for n, _ in sources)
    assert sum(b.impressions for b in bands) == pytest.approx(total, rel=1e-6)
    assert sum(b.revenue for b in bands) == pytest.approx(sum(d.revenue for d in demand), rel=1e-6)
    sim = simulate(bands, current_floor=now, new_floor=new, requests=total * 1.5, rebid_share=share)
    assert -1e-6 <= sim.new_impressions <= total * 1.5 * (1 + 1e-9)
    assert sim.new_revenue >= -1e-6
    if new >= now:
        assert sim.new_impressions <= total * (1 + 1e-9)


def test_every_day_total_is_the_sum_of_its_slices() -> None:
    from test_cases import call

    a = plain(301)
    for day in (0, -1, -30):
        d = (a.end + timedelta(days=day)).isoformat()
        for dim in (
            "site",
            "ad_unit",
            "device",
            "country",
            "format",
            "demand_partner",
            "demand",
            "advertiser",
            "order",
        ):
            rows = call("run_report", a, start_date=d, dimensions=[dim], limit=500)["rows"]
            assert sum(r["revenue"]["amount"] for r in rows) == pytest.approx(
                a.total("revenue", day, day), abs=0.2
            )


def test_every_line_ending_and_delimiter_reads_the_same() -> None:
    text = "Date,Line item ID,Impressions\n2026-11-10,li-1,100\n2026-11-11,li-1,200\n"
    want = [(r.day, r.impressions) for r in read_partner_report(text).rows]
    for end in ("\r\n", "\r"):
        for mark in ",;\t|":
            other = text.replace("\n", end).replace(",", mark)
            assert [(r.day, r.impressions) for r in read_partner_report(other).rows] == want


def test_numbers_in_indian_grouping_and_out_of_range() -> None:
    from openads_core.reconcile.importer import parse_number

    assert [parse_number(s) for s in ("₹1,25,000", "12,34,567", "1,234", "12,5")] == [125_000, 1_234_567, 1234, 12.5]  # fmt: skip
    assert parse_number("1e999") is None


def test_utf_16_downloads_are_read(tmp_path: Path) -> None:
    from openads_core.files import read_input

    for encoding in ("utf-16", "utf-8", "utf-8-sig"):
        file = tmp_path / f"{encoding}.csv"
        file.write_text("Kampagne\tKosten\nSchuhe günstig\t5\n", encoding=encoding)
        assert read_input(str(file)).splitlines()[1] == "Schuhe günstig\t5"
