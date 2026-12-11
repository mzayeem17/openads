"""Parsing and structure rules, including every example in the IAB SupplyChain object spec."""

import json
from typing import Any

import pytest

from schain_validator.schain import parse_schain, parse_serialized, serialize

from .conftest import chain, codes

N1 = {
    "asi": "exchange1.com",
    "sid": "1234",
    "hp": 1,
    "rid": "bid-request-1",
    "name": "publisher",
    "domain": "publisher.com",
}
N2 = {
    "asi": "exchange2.com",
    "sid": "abcd",
    "hp": 1,
    "rid": "bid-request-2",
    "name": "intermediary",
    "domain": "intermediary.com",
}

# (SupplyChain, serialized value) pairs copied from the spec's examples.
SPEC_EXAMPLES: list[tuple[dict[str, Any], str]] = [
    ({"ver": "1.0", "complete": 1, "nodes": [N1]}, "1.0,1!exchange1.com,1234,1,bid-request-1,publisher,publisher.com"),
    (
        {"ver": "1.0", "complete": 1, "nodes": [{"asi": "exchange1.com", "sid": "1234", "hp": 1}]},
        "1.0,1!exchange1.com,1234,1,,,",
    ),
    (
        {"ver": "1.0", "complete": 1, "nodes": [N1, N2]},
        "1.0,1!exchange1.com,1234,1,bid-request-1,publisher,publisher.com!exchange2.com,abcd,1,bid-request-2,intermediary,intermediary.com",
    ),
    (
        {
            "ver": "1.0",
            "complete": 1,
            "nodes": [
                {"asi": "exchange1.com", "sid": "1234", "hp": 1},
                {"asi": "exchange2.com", "sid": "abcd", "hp": 1},
            ],
        },
        "1.0,1!exchange1.com,1234,1,,,!exchange2.com,abcd,1,,,",
    ),
    (
        {"ver": "1.0", "complete": 0, "nodes": [{"asi": "exchange2.com", "sid": "abcd", "hp": 1}]},
        "1.0,0!exchange2.com,abcd,1,,,",
    ),
    (
        {"ver": "1.0", "complete": 1, "nodes": [{"asi": "exchange1.com", "sid": "123,B", "hp": 1}]},
        "1.0,1!exchange1.com,123%2CB,1,,,",
    ),
]


@pytest.mark.parametrize(("obj", "value"), SPEC_EXAMPLES)
def test_spec_examples_round_trip(obj: dict[str, Any], value: str) -> None:
    from_json = parse_schain(obj)
    assert from_json.findings == []
    assert serialize(from_json) == value
    from_param = parse_schain(value)
    assert from_param.findings == []
    assert from_param.as_dict() == obj
    assert parse_schain(f"https://ads.example/tag?a=1&schain={value}&b=2").as_dict() == obj


def test_trailing_separators_are_optional() -> None:
    c = parse_serialized("1.0,1!exchange1.com,12345,1")
    assert c.as_dict() == {"ver": "1.0", "complete": 1, "nodes": [{"asi": "exchange1.com", "sid": "12345", "hp": 1}]}
    assert c.found_at == "serialized string"


def test_ext_keeps_its_commas_and_is_serialized_back() -> None:
    c = parse_serialized("1.0,1!exchange1.com,1,1,,,,a=1,b=2")
    assert c.nodes[0].ext == "a=1,b=2"
    assert codes(parse_schain("1.0,1!exchange1.com,1,1,,,,a=1,b=2").findings) == set()
    assert serialize(c).endswith(",,,,a%3D1%2Cb%3D2")


@pytest.mark.parametrize(
    ("request_json", "found_at", "extra"),
    [
        ({"id": "1", "source": {"schain": chain(("a.example", "1"))}}, "source.schain", set()),
        (
            {"id": "1", "source": {"ext": {"schain": chain(("a.example", "1"))}}},
            "source.ext.schain",
            {"legacy-location"},
        ),
        ({"id": "1", "ext": {"schain": chain(("a.example", "1"))}}, "ext.schain", {"legacy-location"}),
        (
            {"openrtb": {"ver": "3.0", "request": {"source": {"schain": chain(("a.example", "1"))}}}},
            "source.schain",
            set(),
        ),
        ({"schain": chain(("a.example", "1"))}, "schain", set()),
        ({"schain": {"validation": "strict", "config": chain(("a.example", "1"))}}, "schain.config", set()),
        ({"validation": "strict", "config": chain(("a.example", "1"))}, "schain object.config", set()),
        (chain(("a.example", "1")), "schain object", set()),
    ],
)
def test_locations(request_json: dict[str, Any], found_at: str, extra: set[str]) -> None:
    for source in (request_json, json.dumps(request_json)):
        c = parse_schain(source)
        assert c.found_at == found_at
        assert [n.asi for n in c.nodes] == ["a.example"]
        assert codes(c.findings) == extra


def test_conflicting_locations() -> None:
    same = {"source": {"schain": chain(("a.example", "1")), "ext": {"schain": chain(("a.example", "1"))}}}
    assert codes(parse_schain(same).findings) == set()
    diff = {"source": {"schain": chain(("a.example", "1")), "ext": {"schain": chain(("b.example", "2"))}}}
    c = parse_schain(diff)
    assert codes(c.findings) == {"conflicting-schain"} and c.nodes[0].asi == "a.example"


def test_context_from_bid_request() -> None:
    c = parse_schain(
        {
            "site": {"page": "https://www.acme.example/a", "publisher": {"id": 77}},
            "source": {"schain": chain(("a.example", "77"))},
        }
    )
    assert (c.site_domain, c.publisher_id) == ("www.acme.example", "77")
    assert "publisher-id-mismatch" not in codes(c.findings)
    c = parse_schain(
        {
            "app": {"bundle": "com.acme.tv", "storeurl": "https://store.example/x", "publisher": {"id": "zz"}},
            "source": {"schain": chain(("a.example", "77"))},
        }
    )
    assert (c.app_bundle, c.app_store_url) == ("com.acme.tv", "https://store.example/x")
    assert "publisher-id-mismatch" in codes(c.findings)


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("", "no-schain"),
        ("   ", "no-schain"),
        ("{not json", "not-json"),
        ("[1, 2]", "no-schain"),
        ('{"id": "1", "imp": []}', "no-schain"),
        ('{"hello": 1}', "no-schain"),
        ("https://ads.example/tag?w=1&h=2", "no-schain"),
        ("https://ads.example/tag?schain=", "no-schain"),
        ("w=1&h=2", "no-schain"),
        ("1.0!a.example,1,1", "bad-serialization"),
        ("1.0,1,9!a.example,1,1", "bad-serialization"),
        ("1.0,1", "no-nodes"),
        ('{"ver": "1.0", "complete": 1, "nodes": []}', "no-nodes"),
        ('{"ver": "1.0", "complete": 1, "nodes": {"asi": "a"}}', "no-nodes"),
        ('{"ver": "1.0", "complete": 1, "nodes": ["a.example"]}', "bad-node"),
    ],
)
def test_unreadable_input(source: str, code: str) -> None:
    c = parse_schain(source)
    assert code in codes(c.findings)
    if code != "bad-serialization":
        assert c.nodes == []


def test_stray_bang_and_encoded_separators() -> None:
    c = parse_schain("1.0,1!a.example,1,1!!b.example,2,1")
    assert "empty-node" in codes(c.findings) and len(c.nodes) == 2
    c = parse_schain("https://x.example/t?schain=1.0%2C1%21a.example%2C1%2C1")
    assert codes(c.findings) == {"encoded-separators"} and c.nodes[0].sid == "1"
    c = parse_schain("https://x.example/t?schain=1.0,1%21a.example,1,1")
    assert c.findings == [] and c.nodes[0].asi == "a.example"


def node(**kw: Any) -> dict[str, Any]:
    return {"ver": "1.0", "complete": 1, "nodes": [{"asi": "a.example", "sid": "1", "hp": 1, **kw}]}


@pytest.mark.parametrize(
    ("obj", "code", "severity"),
    [
        ({"complete": 1, "nodes": node()["nodes"]}, "missing-ver", "error"),
        ({**node(), "ver": "2.0"}, "bad-ver", "error"),
        ({**node(), "ver": 1.0}, "ver-not-string", "warning"),
        ({"ver": "1.0", "nodes": node()["nodes"]}, "missing-complete", "error"),
        ({**node(), "complete": "1"}, "complete-not-integer", "warning"),
        ({**node(), "complete": True}, "complete-not-integer", "warning"),
        ({**node(), "complete": 2}, "bad-complete", "error"),
        ({**node(), "complete": 1.0}, "bad-complete", "error"),
        ({**node(), "ext": "x"}, "bad-type", "warning"),
        ({**node(), "source": "x"}, "unknown-field", "info"),
        (node(asi=None), "missing-asi", "error"),
        (node(asi=12), "asi-not-domain", "error"),
        (node(asi="https://a.example/x"), "asi-not-domain", "error"),
        (node(asi="exchange"), "asi-not-domain", "error"),
        (node(sid=None), "missing-sid", "error"),
        (node(sid=""), "missing-sid", "error"),
        (node(sid=1234), "sid-not-string", "warning"),
        (node(sid="x" * 65), "sid-too-long", "error"),
        (node(hp=None), "missing-hp", "error"),
        (node(hp="1"), "hp-not-integer", "warning"),
        (node(hp=True), "hp-not-integer", "warning"),
        (node(hp=0), "hp-not-1", "warning"),
        (node(hp=2), "bad-hp", "error"),
        (node(rid=5), "bad-type", "warning"),
        (node(domain="https://acme.example"), "node-domain-not-domain", "warning"),
        (node(ext=[1]), "bad-type", "warning"),
        (node(seller="x"), "unknown-field", "info"),
    ],
)
def test_structure_rules(obj: dict[str, Any], code: str, severity: str) -> None:
    found = {f.code: f for f in parse_schain(obj).findings}
    assert code in found, found
    assert found[code].severity == severity


def test_asi_fix_and_sid_at_limit() -> None:
    f = next(x for x in parse_schain(node(asi="https://WWW.a.example/x")).findings if x.code == "asi-not-domain")
    assert f.fix == "Use 'www.a.example'." and f.node == 1 and f.where == "nodes[0].asi"
    assert parse_schain(node(sid="x" * 64)).findings == []


def test_duplicate_loop_and_long_path() -> None:
    assert "duplicate-node" in codes(parse_schain(chain(("a.example", "1"), ("a.example", "1"))).findings)
    # the same system twice in a row with different accounts is normal (two seats)
    assert parse_schain(chain(("a.example", "1"), ("a.example", "2"))).findings == []
    loop = parse_schain(chain(("a.example", "1"), ("b.example", "2"), ("a.example", "3")))
    assert codes(loop.findings) == {"loop"} and loop.findings[0].assumption
    long = parse_schain(chain(*[(f"s{i}.example", "1") for i in range(4)]))
    assert codes(long.findings) == {"long-path"}


def test_serialized_types_match_json() -> None:
    c = parse_schain("1.0,x!a.example,1,yes")
    assert codes(c.findings) == {"bad-complete", "bad-hp"}
    c = parse_schain("1.0,1!a.example,1")
    assert codes(c.findings) == {"missing-hp"}
    assert serialize(parse_schain(chain(("a.example", "a b!c")))) == "1.0,1!a.example,a%20b%21c,1,,,"
