"""Random and damaged input for the GAM tools: no crash, and answers that hold when only the form changes."""

from __future__ import annotations

import contextlib
from datetime import date, timedelta

import pytest
from gam_world import Net, day
from hypothesis import given, settings
from hypothesis import strategies as st
from openads_core.connectors.base import ConnectorError
from test_cases import IO, booked, diffs, io, one, pacing

from openads_gam import qa
from openads_gam.writes import price_buckets


@given(st.text(max_size=300))
def test_any_text_as_an_order_is_read_or_refused(text: str) -> None:
    with contextlib.suppress(ConnectorError, ValueError):
        qa.read_io(text + "\n")


@given(st.lists(st.lists(st.text(max_size=12), min_size=len(IO), max_size=len(IO)), max_size=4))
def test_any_cells_under_a_good_header(rows: list[list[str]]) -> None:
    text = "\t".join(IO) + "\n" + "\n".join("\t".join(r) for r in rows) + "\n"
    with contextlib.suppress(ConnectorError, ValueError):
        qa.read_io(text)


@settings(max_examples=25, deadline=None)
@given(st.permutations(list(IO)), st.sampled_from([",", ";", "\t", "|"]), st.booleans())
def test_column_order_and_delimiter_do_not_matter(cols: list[str], mark: str, upper: bool) -> None:
    n, li = booked(cpm=11)
    head = mark.join(c.upper() if upper else c for c in cols)
    assert diffs(n, head + "\n" + mark.join(IO[c] for c in cols) + "\n") == {(li, "cpm")}


@settings(max_examples=25, deadline=None)
@given(st.dates(date(2026, 1, 1), date(2027, 12, 31)), st.integers(1, 90))
def test_every_date_format_means_the_same_flight(start: date, days: int) -> None:
    end = start + timedelta(days=days)
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d %B %Y", "%b %d %Y"):
        row = qa.read_io(io({"Start date": f"{start:{fmt}}", "End date": f"{end:{fmt}}"}))[0]
        assert (row["start_date"], row["end_date"]) == (start.isoformat(), end.isoformat()), fmt


@settings(max_examples=20, deadline=None)
@given(
    st.sampled_from(
        [
            "Pacific/Auckland",
            "Asia/Kolkata",
            "Europe/London",
            "America/St_Johns",
            "Pacific/Honolulu",
        ]
    ),
    st.integers(-30, 0),
    st.integers(1, 60),
)
def test_flight_days_hold_in_every_time_zone(tz: str, start: int, end: int) -> None:
    n, li, _ = one(net=Net(tz), start=start, end=end)
    f = pacing(n)[li]["flight"]
    assert (f["start"], f["end"]) == (day(start).isoformat(), day(end).isoformat())


@given(
    st.lists(
        st.tuples(st.sampled_from([0.01, 0.05, 0.1, 0.25, 0.3, 0.5, 1]), st.integers(1, 9)),
        min_size=1,
        max_size=3,
    )
)
def test_custom_buckets_match_prebids_rounding(parts: list[tuple[float, int]]) -> None:
    """Every bid, rounded the way Prebid's getCpmStringValue does it, must have a line item."""
    ranges, top = [], 0
    for inc, width in parts:
        top += width
        ranges.append({"increment": inc, "max": top})
    have = set(price_buckets("custom", ranges))
    for cents in range(0, top * 100 + 50, 7):
        bid, low = cents / 100, 0.0
        for r in ranges:
            if bid <= r["max"]:
                steps = int((round(bid - low, 6) * 10**6) // (r["increment"] * 10**6))
                assert f"{low + steps * r['increment']:.2f}" in have, (bid, ranges)
                break
            low = r["max"]
        else:
            assert f"{top:.2f}" in have


@pytest.mark.parametrize("currency", ["USD", "EUR", "INR"])
def test_currency_changes_no_verdict(currency: str) -> None:
    n, li, _ = one(6_000, net=Net(currency=currency))
    x = pacing(n)[li]
    assert (x["status"], x["revenue_at_risk"]) == (
        "under-pacing",
        {"amount": 800.0, "currency": currency},
    )
