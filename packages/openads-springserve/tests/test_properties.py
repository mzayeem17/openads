"""Random and damaged input for the SpringServe tools: no crash, and answers that hold when only the form changes."""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
from typing import Any

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from mcp import Client
from openads_core.connectors.base import ConnectorError
from openads_core.server import build_server
from ss_world import SS
from test_cases import Shop, booked, order

from openads_springserve import ops
from openads_springserve.product import PRODUCT
from openads_springserve.vocab import RATE_METRICS, as_fractions

JSON: Any = st.recursive(
    st.none() | st.booleans() | st.integers(-5, 5) | st.text(max_size=5),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=8), inner, max_size=3)
    ),
    max_leaves=6,
)


@given(st.text(max_size=300))
def test_any_text_as_an_order_is_read_or_refused(text: str) -> None:
    with contextlib.suppress(ConnectorError, ValueError):
        ops.read_io(text + "\n")


@settings(max_examples=60, deadline=None)
@given(JSON, st.sampled_from([200, 200, 404, 500]))
def test_any_reply_is_an_answer_or_a_plain_refusal(body: Any, status: int) -> None:
    w = Shop().w
    c = w.connector()
    c.entities()
    w.fail = [httpx.Response(status, text=json.dumps(body))] * 3
    with contextlib.suppress(ConnectorError):
        c.native_report(w.day(0), w.day(0), ["supply_tag_id"], ["fill_rate"], None, "day")
    w.fail = [httpx.Response(status, text=json.dumps(body))] * 3
    with contextlib.suppress(ConnectorError):
        w.connector()._get_all("/api/v0/supply_tags")


@settings(max_examples=25, deadline=None)
@given(st.permutations(range(6)), st.sampled_from([",", ";", "\t", "|"]))
def test_column_order_and_delimiter_do_not_matter(cols: list[int], mark: str) -> None:
    s = booked(rate=11.0)
    rows = [
        r.split("\t")
        for r in order(Start=s.w.day(2), End=s.w.day(20), Impressions=500_000).splitlines()
    ]
    r = s.w.call("ss_qa_tags", io="\n".join(mark.join(row[i] for i in cols) for row in rows) + "\n")
    assert [i["check"] for t in r["tags"] for i in t["issues"]] == ["cpm"]


@given(st.lists(st.floats(0, 1), min_size=1, max_size=8), st.floats(0.02, 1))
def test_percents_become_the_same_fractions(rates: list[float], sure: float) -> None:
    """``sure``: a rate over 1.5% has to be there; without one the two styles look the same."""
    name = sorted(RATE_METRICS)[0]
    want = [*rates, sure]
    got = as_fractions([{name: 100 * r} for r in want])
    assert [r[name] for r in got] == pytest.approx(want)


@settings(max_examples=15, deadline=None)
@given(
    st.randoms(use_true_random=False),
    st.sampled_from([5.0, 11.0, 13.0]),
    st.sampled_from([0.01, 0.3]),
)
def test_the_order_of_objects_and_rows_does_not_matter(
    rnd: random.Random, floor: float, late: float
) -> None:
    def shop() -> Shop:
        return Shop(floor=floor).serve(timeouts=late)

    a, b = shop(), shop()
    for objects in b.w.objects.values():
        rnd.shuffle(objects)
    rnd.shuffle(b.w.demand_facts)
    rnd.shuffle(b.w.raw("supply_tags", b.st)["demand_tag_priorities"])
    assert a.causes() == b.causes()


@settings(max_examples=12, deadline=None)
@given(
    st.sampled_from(["Pacific/Auckland", "Asia/Kolkata", "Europe/London", "Pacific/Honolulu"]),
    st.integers(-20, 0),
)
def test_flight_days_do_not_move_with_the_time_zone(tz: str, start: int) -> None:
    s = Shop(SS(tz), goal=10_000, start=start, end=9)
    f = s.doctor()["pacing"]["flight"]
    assert (f["start"], f["end"]) == (s.w.day(start).isoformat(), s.w.day(9).isoformat())


def test_claude_and_python_give_the_same_answer() -> None:
    s = Shop(rate=7.0).serve(timeouts=0.2)

    async def ask(tool: str, args: dict[str, Any]) -> Any:
        async with Client(build_server(PRODUCT, s.w.runtime(), "all")) as client:
            return (await client.call_tool(tool, args)).structured_content

    calls: list[tuple[str, dict[str, Any]]] = [
        ("ss_delivery_doctor", {"tag": str(s.dt)}),
        ("ss_qa_tags", {}),
        ("ss_floor_audit", {}),
    ]
    for tool, args in calls:
        s.w.call(tool, **args)  # fills the cache, which some answers mention
        assert asyncio.run(ask(tool, args)) == json.loads(json.dumps(s.w.call(tool, **args)))
