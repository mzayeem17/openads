"""Exact limits, advice and positions: the details a "was it found?" test cannot see."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from schain_validator.models import Finding
from schain_validator.schain import parse_schain, serialize
from schain_validator.sellersjson import validate_sellers_json
from schain_validator.walk import Context, check_sellers_json, validate_chain

from .test_cases import ADS, PUB, SELLERS, A, B, C, chain, entry, node

Web = Callable[..., Context]


def routes(ads: str | None = ADS) -> dict[str, Any]:
    out: dict[str, Any] = {
        f"https://{h}/sellers.json": (200, "application/json", json.dumps({"version": "1.0", "sellers": rows}))
        for h, rows in SELLERS.items()
    }
    return out | ({f"https://{PUB}/ads.txt": (200, "text/plain", ads)} if ads else {})


def find(found: list[Finding], code: str) -> Finding:
    return next(f for f in found if f.code == code)


def file(*entries: dict[str, Any], **top: Any) -> list[Finding]:
    return validate_sellers_json(json.dumps({"version": "1.0", "sellers": list(entries), **top})).findings


def test_judgement_calls_are_marked_and_spec_rules_are_not(web: Web) -> None:
    judged = {"loop", "long-path", "owner-mismatch", "link-mismatch", "node-not-in-ads-txt", "could-be-complete"}
    ctx = web(routes())
    found: list[Finding] = []
    for source in (
        chain(A, B, A, B),
        chain(("ssp-a.example", "other")),
        chain(A, ("ssp-b.example", "x-at-b")),
        chain(A, ("ssp-b.example", "zz"), C),
        chain(A, complete=0),
        chain(node(A, hp=0), ver="2.0"),
    ):
        found += validate_chain(source, site=PUB, ctx=ctx).findings
    assert judged <= {f.code for f in found}
    assert {f.code for f in found if f.assumption} == judged

    judged = {"no-contact", "bad-tag-id", "bad-duns", "mostly-confidential"}
    ids = [{"name": "TAG-ID", "value": "x"}, {"name": "DUNS", "value": "1"}]
    found = file(entry(is_confidential=1, seller_type="x"), identifiers=ids)
    assert {f.code for f in found if f.assumption} == judged


def test_where_a_bad_node_is() -> None:
    f = find(parse_schain(chain(nodes=[node(A), "x"])).findings, "bad-node")
    assert (f.node, f.where) == (2, "nodes[1]")


def test_nodes_null_is_the_same_as_no_nodes() -> None:
    found = [f for f in parse_schain(chain(nodes=None)).findings if f.code == "no-nodes"]
    assert len(found) == 1 and "required" in found[0].message


def test_sid_limit() -> None:
    for size, bad in ((64, False), (65, True)):
        codes = {f.code for f in parse_schain(chain(("ssp-a.example", "x" * size))).findings}
        assert ("sid-too-long" in codes) == bad
        assert ("seller-id-too-long" in {f.code for f in file(entry(seller_id="x" * size))}) == bad


def test_long_path_starts_at_four_hops() -> None:
    for hops, long in ((3, False), (4, True)):
        source = chain(*[(f"ssp-{i}.example", "1") for i in range(hops)])
        assert ("long-path" in {f.code for f in parse_schain(source).findings}) == long


def test_serialized_ext_keeps_its_commas_and_is_written_back() -> None:
    got = parse_schain("1.0,1!ssp-a.example,pub1,1,r,n,d.example,a,b")
    assert got.nodes[0].ext == "a,b" and got.nodes[0].domain == "d.example"
    assert serialize(got).endswith(",d.example,a%2Cb")
    assert serialize(parse_schain("1.0,1!ssp-a.example,pub1,1")) == "1.0,1!ssp-a.example,pub1,1,,,"


def test_an_encoded_bang_inside_a_value_stays_there() -> None:
    got = parse_schain("1.0,1!ssp-a.example,pub1,1,,Wow%21!ssp-b.example,2,1")
    assert [n.name for n in got.nodes] == ["Wow!", None]


def test_confidential_share_is_over_half() -> None:
    hidden, shown = entry(is_confidential=1), entry(seller_id="2")
    assert "mostly-confidential" not in {f.code for f in file(hidden, shown)}
    f = find(file(hidden, shown, entry(seller_id="3", is_confidential=1)), "mostly-confidential")
    assert f.message.startswith("2 of 3 sellers (67%)")


def test_a_bad_flag_does_not_hide_a_seller() -> None:
    report = validate_sellers_json(
        json.dumps({"version": "1.0", "sellers": [entry(is_confidential="maybe", name="DROP")]})
    )
    assert report.confidential == 0 and report.counts["missing-name"] == 1


def test_domain_advice() -> None:
    assert (
        find(file(entry(domain="https://www.contoso.example/x")), "domain-not-domain").fix == "Use 'contoso.example'."
    )
    assert find(file(entry(domain="contoso")), "domain-not-domain").fix is None


def test_repeated_findings_are_capped_and_counted() -> None:
    rows = [entry(seller_id=str(i), name="DROP") for i in range(3)]
    body = json.dumps({"version": "1.0", "sellers": rows})
    exact, capped = (validate_sellers_json(body, examples=n) for n in (3, 2))
    assert len([f for f in exact.findings if f.code == "missing-name"]) == 3 and not exact.notes
    assert len([f for f in capped.findings if f.code == "missing-name"]) == 2 and capped.notes
    assert exact.counts["missing-name"] == capped.counts["missing-name"] == 3


@pytest.mark.parametrize(("status", "code"), [(404, "no-file"), (500, "fetch-failed")])
def test_a_missing_file_and_a_broken_server_differ(status: int, code: str, web: Web) -> None:
    ctx = web({"https://ssp-a.example/sellers.json": (status, "text/plain", "x")})
    report = check_sellers_json("ssp-a.example", ctx=ctx)
    assert report.counts == {code: 1} and [f.code for f in report.findings] == [code]
    assert ("404" in report.verdict) == (status == 404)


def test_messages_name_the_right_companies(web: Web) -> None:
    ctx = web(routes())
    f = find(validate_chain(chain(("ssp-a.example", "other")), site=PUB, ctx=ctx).findings, "owner-mismatch")
    assert f"Tailspin (tailspin.example); the publisher is {PUB}" in f.message
    f = find(validate_chain(chain(node(A, name="Someone")), site=PUB, ctx=ctx).findings, "name-domain-conflict")
    assert f"says Someone / —, but ssp-a.example's sellers.json says Contoso News / {PUB}" in f.message


def test_a_long_input_is_shortened_in_the_report(web: Web) -> None:
    ctx = web(routes())
    for extra, cut in ((0, False), (1, True)):
        text = "1.0,1!ssp-a.example,pub1,1,"
        source = text + "r" * (200 - len(text) + extra)
        got = validate_chain(source, site=PUB, ctx=ctx).source
        assert (got == source) != cut and len(got) <= 200


def test_a_shared_context_stays_open_and_a_demo_never_uses_it(web: Web) -> None:
    ctx = web(routes())
    assert validate_chain(chain(A), site=PUB, ctx=ctx).ok
    assert not ctx.fetcher.client.is_closed
    assert validate_chain("demo:clean", ctx=ctx).notes[0].startswith("Demo mode")
    assert not validate_chain(chain(A), site=PUB, ctx=ctx).notes


def test_an_unreadable_ads_txt_says_where_it_looked(web: Web) -> None:
    f = find(validate_chain(chain(A), site=PUB, ctx=web(routes(None))).findings, "no-ads-txt")
    assert PUB in (f.where or "")
