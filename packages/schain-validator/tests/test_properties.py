"""Broken and re-written chains: never a crash, never "fine" on garbage, and writing a chain loses nothing."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from hypothesis import given
from hypothesis import strategies as st

from schain_validator.schain import parse_schain, serialize
from schain_validator.sellersjson import validate_sellers_json
from schain_validator.walk import validate_chain

JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=8),
    lambda x: st.lists(x, max_size=4) | st.dictionaries(st.text(max_size=8), x, max_size=4),
    max_leaves=12,
)
TEXT = st.text(st.characters(exclude_categories=["C", "Z"]), min_size=1, max_size=12)
NODE = st.fixed_dictionaries(
    {"asi": st.sampled_from(["a.example", "b.example"]), "sid": TEXT, "hp": st.just(1)},
    optional={"rid": TEXT, "name": TEXT, "domain": st.just("x.example")},
)
CHAIN = st.fixed_dictionaries(
    {"ver": st.just("1.0"), "complete": st.sampled_from([0, 1]), "nodes": st.lists(NODE, min_size=1, max_size=5)}
)


def problems(source: Any) -> list[tuple[str, str, int | None]]:
    return sorted((f.severity, f.code, f.node or 0) for f in parse_schain(source).findings if f.severity != "info")


@given(st.text())
def test_garbage_is_never_a_good_chain(text: str) -> None:
    if text.strip().lower().startswith("demo:"):
        return
    report = validate_chain(text, sellers=False, check_ads=False)
    assert report.verdict and not report.ok


@given(
    st.dictionaries(st.sampled_from(["ver", "complete", "nodes", "ext", "x"]), JSON),
    st.lists(st.dictionaries(st.sampled_from(["asi", "sid", "hp", "rid", "name", "domain", "ext"]), JSON), max_size=3),
)
def test_any_json_gets_an_answer(top: dict[str, Any], nodes: list[dict[str, Any]]) -> None:
    for source in (top, {**top, "nodes": nodes}, {"source": {"schain": {**top, "nodes": nodes}}}):
        assert validate_chain(source, sellers=False, check_ads=False).verdict


@given(
    st.one_of(st.text(), st.binary(), JSON.map(json.dumps), st.lists(JSON).map(lambda s: json.dumps({"sellers": s})))
)
def test_any_sellers_file_gets_an_answer_and_is_not_valid(body: str | bytes) -> None:
    report = validate_sellers_json(body)
    assert report.verdict and not report.ok  # none of these has a version


@given(CHAIN)
def test_every_way_to_send_a_chain_gives_the_same_answer(chain: dict[str, Any]) -> None:
    text = serialize(parse_schain(chain))
    back = parse_schain(text)
    assert [n.model_dump() for n in back.nodes] == [n.model_dump() for n in parse_schain(chain).nodes]
    want = problems(chain)
    assert want == problems(json.dumps(chain)) == problems(text)
    assert want == problems(f"https://ads.example/bid?a=1&schain={text}&b=2")
    assert want == problems(f"https://ads.example/bid?schain={quote(text, safe='')}")
