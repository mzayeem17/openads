"""Random and damaged reports for the buy-side tools: no crash, and answers that hold when only the form changes."""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from mcp import Client
from openads_core.runtime import Runtime
from openads_core.server import build_server
from test_cases import BUY, DEAL, FUNNEL, GOOD, LINE, PLACES, PUB, TERMS, call, csv, daily

from openads_buyside.product import PRODUCT

WEEKS = {
    "dsp_pacing": csv(LINE, daily(14, "Line A", 1000, 100), daily(14, "Line B", 900, 20)),
    "dsp_trends": csv(FUNNEL, daily(14, "a.example", *GOOD), daily(7, "b.example", *GOOD)),
    "dsp_deal_check": csv(DEAL, daily(14, "D 1", "Private", *GOOD), daily(7, "D 2", "Private", *GOOD)),
    "google_ads_search_term_waste": csv(TERMS, "shoe glue,None,A,20,900,90,0", "tent glue,None,A,20,900,80,0", "red shoes,None,A,90,900,80,4"),
    "google_ads_pmax_waste": csv(TERMS, "shoe glue,None,A,20,900,90,0", "tent glue,None,A,20,900,80,0", "red shoes,None,A,90,900,80,4"),
    "google_ads_placement_review": csv(PLACES, "acme-news.example,https://acme-news.example,Site,100000,300,90,5", "daily-quiz.example,https://daily-quiz.example,Site,9000,20,9,0"),
}  # fmt: skip
CELL = st.text(alphabet=st.characters(exclude_categories=("Cs",)), max_size=12) | st.sampled_from(
    ["", "--", "1,234", "1.234,56", "2026-12-01", "31/12/2026", "Total", "€5", "NaN", "inf", "1e999", '"', "-3"]
)  # fmt: skip


@settings(max_examples=60, deadline=None)
@given(st.sampled_from(sorted(WEEKS)), st.text(max_size=200))
def test_any_text_is_read_or_refused(tool: str, text: str) -> None:
    with contextlib.suppress(ValueError):
        call(tool, text + "\n")


@settings(max_examples=120, deadline=None)
@given(st.sampled_from(sorted(WEEKS)), st.lists(st.lists(CELL, max_size=8), max_size=6))
def test_any_cells_under_a_good_header(tool: str, rows: list[list[str]]) -> None:
    header = WEEKS[tool].split("\n", 1)[0]
    with contextlib.suppress(ValueError):
        json.dumps(call(tool, csv(header, *map(tuple, rows))), allow_nan=False)


@settings(max_examples=40, deadline=None)
@given(st.lists(st.lists(CELL, max_size=7), max_size=5))
def test_any_cells_in_a_deal_report(rows: list[list[str]]) -> None:
    with contextlib.suppress(ValueError):
        call("deal_debug", csv(PUB, *map(tuple, rows)), csv(BUY, "D-1,A,9,9,9,1,1"))


def facts(tool: str, text: str) -> Any:
    out = call(tool, text)
    return json.loads(json.dumps({k: v for k, v in out.items() if k != "notes"}))


@settings(max_examples=40, deadline=None)
@given(st.sampled_from(sorted(WEEKS)), st.randoms(use_true_random=False), st.sampled_from(",;\t|"))
def test_row_order_column_order_and_delimiter_do_not_matter(
    tool: str, rnd: random.Random, mark: str
) -> None:
    head, *rows = [r.split(",") for r in WEEKS[tool].splitlines()]
    cols = list(range(len(head)))
    rnd.shuffle(cols)
    rnd.shuffle(rows)
    text = "\n".join(mark.join(r[i] for i in cols) for r in [head, *rows]) + "\n"
    assert facts(tool, text) == facts(tool, WEEKS[tool])


@pytest.mark.parametrize("tool", ["supply_path_audit", "deal_debug", *sorted(WEEKS)])
def test_claude_and_python_give_the_same_answer(rt: Runtime, tool: str) -> None:
    arg = "publisher_report" if tool == "deal_debug" else "report"

    async def ask() -> Any:
        async with Client(build_server(PRODUCT, rt, "all")) as client:
            return (await client.call_tool(tool, {arg: "demo"})).structured_content

    assert asyncio.run(ask()) == json.loads(json.dumps(call(tool, "demo")))
