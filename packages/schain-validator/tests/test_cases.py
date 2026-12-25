"""Known answers for supply chains and sellers.json files.

Expected results were written from the IAB SupplyChain object, sellers.json and ads.txt specs before running the tool.
Errors and warnings must match exactly, with the node they belong to, so a missed problem and a false alarm both fail.
`HELD_BACK` was first run after the bugs found by `FIRST` were fixed. scripts/scorecard.py makes the confidence score.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest

from schain_validator.sellersjson import validate_sellers_json
from schain_validator.walk import Context, validate_chain

PUB = "contoso-news.example"
# contoso-news.example → ssp-a → ssp-b → ssp-c, all consistent
SELLERS: dict[str, list[dict[str, Any]]] = {
    "ssp-a.example": [
        {"seller_id": "pub1", "seller_type": "PUBLISHER", "name": "Contoso News", "domain": PUB},
        {"seller_id": "both1", "seller_type": "BOTH", "name": "Contoso News", "domain": PUB},
        {"seller_id": "other", "seller_type": "PUBLISHER", "name": "Tailspin", "domain": "tailspin.example"},
        {"seller_id": "net1", "seller_type": "INTERMEDIARY", "name": "Fabrikam", "domain": "fabrikam.example"},
        {"seller_id": "hidden", "seller_type": "PUBLISHER", "is_confidential": 1},
    ],
    "ssp-b.example": [
        {"seller_id": "a-at-b", "seller_type": "INTERMEDIARY", "name": "SSP A", "domain": "ssp-a.example"},
        {"seller_id": "a-both", "seller_type": "BOTH", "name": "SSP A", "domain": "ssp-a.example"},
        {"seller_id": "x-at-b", "seller_type": "INTERMEDIARY", "name": "Fabrikam", "domain": "fabrikam.example"},
        {"seller_id": "pub-b", "seller_type": "PUBLISHER", "name": "Contoso News", "domain": PUB},
    ],
    "ssp-c.example": [
        {"seller_id": "b-at-c", "seller_type": "INTERMEDIARY", "name": "SSP B", "domain": "ssp-b.example"},
    ],
}
ADS = f"""OWNERDOMAIN={PUB}
ssp-a.example, pub1, DIRECT
ssp-a.example, both1, DIRECT
ssp-a.example, other, DIRECT
ssp-a.example, net1, RESELLER
ssp-a.example, hidden, DIRECT
ssp-b.example, a-at-b, RESELLER
ssp-b.example, a-both, RESELLER
ssp-b.example, x-at-b, RESELLER
ssp-b.example, pub-b, DIRECT
ssp-c.example, b-at-c, RESELLER
"""
A, B, C = ("ssp-a.example", "pub1"), ("ssp-b.example", "a-at-b"), ("ssp-c.example", "b-at-c")


@dataclass
class Case:
    """`source` is what the user pastes; `expect` lists "code" or "code:node" for every error and warning."""

    source: Any
    expect: str = ""
    ads: str | None = ADS
    down: str = ""  # a system whose sellers.json does not answer
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class File:
    """A sellers.json file; `expect` lists every error and warning code, once each."""

    body: Any
    expect: str = ""


def node(at: tuple[str, str], **kw: Any) -> dict[str, Any]:
    out = {"asi": at[0], "sid": at[1], "hp": 1, **kw}
    return {k: v for k, v in out.items() if v != "DROP"}


def chain(*nodes: Any, **kw: Any) -> dict[str, Any]:
    out = {"ver": "1.0", "complete": 1, "nodes": [node(n) if isinstance(n, tuple) else n for n in nodes], **kw}
    return {k: v for k, v in out.items() if v != "DROP"}


def entry(**kw: Any) -> dict[str, Any]:
    out = {"seller_id": "1", "seller_type": "PUBLISHER", "name": "Contoso", "domain": PUB, **kw}
    return {k: v for k, v in out.items() if v != "DROP"}


def sellers(*entries: Any, **kw: Any) -> File:
    expect = kw.pop("expect", "")
    out = {"version": "1.0", "contact_email": "ads@ssp.example", "sellers": list(entries), **kw}
    return File({k: v for k, v in out.items() if v != "DROP"}, expect)


SITE = {"site": {"domain": PUB}}
FIRST: dict[str, Case | File] = {
    # clean
    "clean-one-hop": Case(chain(A)),
    "clean-two-hops": Case(chain(A, B)),
    "clean-three-hops": Case(chain(A, B, C)),
    "clean-both-first": Case(chain(("ssp-a.example", "both1"), B)),
    "clean-both-later": Case(chain(A, ("ssp-b.example", "a-both"))),
    "clean-openrtb26": Case({"id": "1", "source": {"schain": chain(A, B)}, **SITE}),
    "clean-openrtb25": Case({"id": "1", "source": {"ext": {"schain": chain(A)}}, **SITE}),
    "clean-json-text": Case(json.dumps(chain(A))),
    "clean-serialized": Case("1.0,1!ssp-a.example,pub1,1"),
    "clean-serialized-empty-fields": Case("1.0,1!ssp-a.example,pub1,1,,,!ssp-b.example,a-at-b,1,,,"),
    "clean-url": Case("https://ads.example/bid?w=300&schain=1.0,1!ssp-a.example,pub1,1&h=250"),
    "clean-url-encoded": Case("https://ads.example/bid?schain=1.0%2C1%21ssp-a.example%2Cpub1%2C1"),
    "clean-prebid-config": Case({"validation": "strict", "config": chain(A)}),
    "clean-with-rid": Case(chain(node(A, rid="req-1"), B)),
    "clean-ext": Case(chain(node(A, ext={"x": 1}), ext={"y": 2})),
    "clean-owner-with-www": Case(chain(A), ads=ADS.replace(f"OWNERDOMAIN={PUB}", f"OWNERDOMAIN=www.{PUB}")),
    "clean-manager": Case(chain(("ssp-a.example", "other")), ads=ADS + "MANAGERDOMAIN=www.tailspin.example\n"),
    "clean-file": sellers(entry()),
    "clean-file-confidential": sellers(
        entry(), entry(seller_id="3"), entry(seller_id="2", is_confidential=1, name="DROP", domain="DROP")
    ),
    "clean-file-identifiers": sellers(entry(), identifiers=[{"name": "TAG-ID", "value": "0123456789abcdef"}]),
    "clean-file-types": sellers(entry(seller_type="intermediary"), entry(seller_id="2", seller_type="BOTH")),
    # the chain's own fields
    "no-ver": Case(chain(A, ver="DROP"), "missing-ver"),
    "ver-2": Case(chain(A, ver="2.0"), "bad-ver"),
    "ver-number": Case(chain(A, ver=1.0), "ver-not-string"),
    "no-complete": Case(chain(A, complete="DROP"), "missing-complete"),
    "complete-true": Case(chain(A, complete=True), "complete-not-integer"),
    "complete-2": Case(chain(A, complete=2), "bad-complete"),
    "no-nodes": Case(chain(), "no-nodes"),
    "nodes-object": Case(chain(nodes={"asi": "x"}), "no-nodes"),
    "no-asi": Case(chain(node(A, asi="DROP")), "missing-asi:1"),
    "asi-url": Case(chain(node(A, asi="https://ssp-a.example")), "asi-not-domain:1"),
    "asi-ip": Case(chain(node(A, asi="192.0.2.1")), "asi-not-domain:1"),
    "no-sid": Case(chain(A, node(B, sid="DROP")), "missing-sid:2"),
    "sid-number": Case(
        chain(node(("ssp-a.example", "x"), sid=77)),
        "sid-not-string:1 sid-not-in-sellers-json:1 seller-not-authorized:1",
    ),
    "no-hp": Case(chain(node(A, hp="DROP")), "missing-hp:1"),
    "hp-0": Case(chain(node(A, hp=0)), "hp-not-1:1"),
    "hp-text": Case(chain(node(A, hp="1")), "hp-not-integer:1"),
    "hp-3": Case(chain(node(A, hp=3)), "bad-hp:1"),
    "node-domain-url": Case(
        chain(node(A, domain="http://contoso.example/")), "node-domain-not-domain:1 name-domain-conflict:1"
    ),
    "same-node-twice": Case(chain(A, A), "duplicate-node:2 reseller-node-is-publisher:2 relationship-mismatch:2"),
    "request-without-chain": Case({"id": "1", "imp": [], **SITE}, "no-schain"),
    "url-without-chain": Case("https://ads.example/bid?w=300", "no-schain"),
    "broken-json": Case('{"ver": "1.0", ', "not-json"),
    "empty": Case("", "no-schain"),
    "two-different-chains": Case(
        {"source": {"schain": chain(A), "ext": {"schain": chain(A, B)}}, **SITE}, "conflicting-schain"
    ),
    "publisher-id-differs": Case(
        {"source": {"schain": chain(A)}, "site": {"domain": PUB, "publisher": {"id": "zzz"}}}, "publisher-id-mismatch:1"
    ),
    # the chain against sellers.json
    "sid-unknown": Case(chain(A, ("ssp-b.example", "nope")), "sid-not-in-sellers-json:2 seller-not-authorized:2"),
    "complete-but-starts-with-reseller": Case(
        chain(("ssp-a.example", "net1")), "first-node-not-publisher:1 relationship-mismatch:1"
    ),
    "publisher-account-in-the-middle": Case(
        chain(A, ("ssp-b.example", "pub-b")), "reseller-node-is-publisher:2 relationship-mismatch:2"
    ),
    "hops-do-not-link": Case(chain(A, ("ssp-b.example", "x-at-b")), "link-mismatch:2"),
    "first-node-someone-else": Case(chain(("ssp-a.example", "other")), "owner-mismatch:1"),
    "confidential": Case(chain(("ssp-a.example", "hidden")), "confidential-seller:1"),
    "sellers-file-missing": Case(chain(A, B), "no-sellers-json:2", down="ssp-b.example"),
    "name-conflict": Case(chain(node(A, name="Someone")), "name-domain-conflict:1"),
    "incomplete": Case(chain(B, C, complete=0), "incomplete-chain"),
    # the chain against ads.txt
    "last-hop-not-in-ads-txt": Case(
        chain(A, B), "seller-not-authorized:2", ads=ADS.replace("ssp-b.example, a-at-b", "#")
    ),
    "middle-hop-not-in-ads-txt": Case(
        chain(A, B, C), "node-not-in-ads-txt:2", ads=ADS.replace("ssp-b.example, a-at-b", "#")
    ),
    "ads-txt-other-case": Case(chain(A), "sid-case-mismatch:1", ads=ADS.replace("pub1", "PUB1")),
    "owner-listed-as-reseller": Case(
        chain(A), "relationship-mismatch:1", ads=ADS.replace("pub1, DIRECT", "pub1, RESELLER")
    ),
    "no-ads-txt": Case(chain(A), "no-ads-txt", ads=None),
    # sellers.json files
    "file-no-version": sellers(entry(), version="DROP", expect="missing-version"),
    "file-version-number": sellers(entry(), version=1.0, expect="version-not-string"),
    "file-no-sellers": sellers(sellers="DROP", expect="missing-sellers"),
    "file-empty": sellers(expect="no-sellers"),
    "file-no-id": sellers(entry(seller_id="DROP"), expect="missing-seller-id"),
    "file-id-number": sellers(entry(seller_id=5), expect="seller-id-not-string"),
    "file-no-type": sellers(entry(seller_type="DROP"), expect="missing-seller-type"),
    "file-type-typo": sellers(entry(seller_type="RESELLER"), expect="bad-seller-type"),
    "file-no-name": sellers(entry(name="DROP"), expect="missing-name"),
    "file-no-domain": sellers(entry(domain="DROP"), expect="missing-domain"),
    "file-domain-url": sellers(entry(domain="https://contoso.example"), expect="domain-not-domain"),
    "file-domain-www": sellers(entry(domain="www.contoso.example"), expect="domain-not-root"),
    "file-same-id-twice": sellers(entry(), entry(), expect="duplicate-seller-id"),
    "file-id-conflict": sellers(entry(), entry(name="Tailspin"), expect="seller-id-conflict"),
    "file-html": File("<html></html>", "not-json"),
    "file-list": File([entry()], "not-object"),
}

HELD_BACK: dict[str, Case | File] = {
    # clean
    "clean-asi-upper-case": Case(chain(("SSP-A.example", "pub1"))),
    "clean-openrtb24": Case({"id": "1", "ext": {"schain": chain(A)}, **SITE}),
    "clean-openrtb3": Case({"openrtb": {"request": {"id": "1", "source": {"schain": chain(A, B)}}}}),
    "clean-both-places-same": Case({"source": {"schain": chain(A), "ext": {"schain": chain(A)}}, **SITE}),
    "clean-publisher-id-same": Case(
        {"source": {"schain": chain(A)}, "site": {"domain": PUB, "publisher": {"id": "pub1"}}}
    ),
    "clean-site-from-page": Case({"source": {"schain": chain(A)}, "site": {"page": f"https://www.{PUB}/x"}}),
    "clean-wrapper-key": Case({"schain": chain(A, B)}),
    "clean-serialized-two": Case("1.0,1!ssp-a.example,pub1,1,r1!ssp-b.example,a-at-b,1,r2"),
    "clean-serialized-bang-encoded": Case("1.0,1%21ssp-a.example,pub1,1"),
    "clean-url-with-fragment": Case("https://ads.example/?schain=1.0,1!ssp-a.example,pub1,1#top"),
    "clean-query-only": Case("?schain=1.0,1!ssp-a.example,pub1,1"),
    "clean-json-with-bom": Case("\ufeff" + json.dumps(chain(A))),
    "clean-no-owner-line": Case(chain(A), ads=ADS.split("\n", 1)[1]),
    "clean-listed-both-ways": Case(chain(A), ads=ADS + "ssp-a.example, pub1, RESELLER\n"),
    "clean-ads-spacing": Case(chain(A, B), ads=ADS.replace(", ", ",").lower().replace("ownerdomain", "OWNERDOMAIN")),
    "clean-skip-ads": Case(chain(A), ads=None, options={"check_ads": False}),
    "clean-skip-sellers": Case(chain(A), down="ssp-a.example", options={"sellers": False}),
    "clean-file-address": sellers(entry(), contact_address="1 Main St", ext={"a": 1}),
    "clean-file-passthrough": sellers(entry(is_passthrough=1, comment="x")),
    "clean-file-flags-0": sellers(entry(is_confidential=0, is_passthrough=0)),
    "clean-file-same-company-two-ids": sellers(entry(), entry(seller_id="2")),
    "clean-file-duns": sellers(entry(), identifiers=[{"name": "DUNS", "value": "123456789"}]),
    # chains
    "ver-text": Case(chain(A, ver="one"), "bad-ver"),
    "complete-text": Case(chain(A, complete="1"), "complete-not-integer"),
    "complete-word": Case(chain(A, complete="yes"), "bad-complete"),
    "nodes-missing": Case({"ver": "1.0", "complete": 1}, "no-nodes"),
    "node-is-text": Case(chain(nodes=["ssp-a.example"]), "bad-node:1"),
    "second-node-no-asi": Case(chain(A, node(B, asi="DROP")), "missing-asi:2"),
    "asi-path": Case(chain(node(A, asi="ssp-a.example/x")), "asi-not-domain:1"),
    "asi-word": Case(chain(node(A, asi="sspa")), "asi-not-domain:1"),
    "asi-number": Case(chain(node(A, asi=5)), "asi-not-domain:1"),
    "sid-blank": Case(chain(node(A, sid="")), "missing-sid:1"),
    "sid-65": Case(
        chain(("ssp-a.example", "x" * 65)), "sid-too-long:1 sid-not-in-sellers-json:1 seller-not-authorized:1"
    ),
    "hp-true": Case(chain(node(A, hp=True)), "hp-not-integer:1"),
    "hp-negative": Case(chain(node(A, hp=-1)), "bad-hp:1"),
    "rid-number": Case(chain(node(A, rid=9)), "bad-type:1"),
    "ext-text": Case(chain(A, ext="x"), "bad-type"),
    "loop": Case(
        chain(A, B, A),
        "loop:3 reseller-node-is-publisher:3 relationship-mismatch:3",
    ),
    "serialized-no-complete": Case("1.0!ssp-a.example,pub1,1", "bad-serialization missing-complete"),
    "serialized-stray-bang": Case("1.0,1!!ssp-a.example,pub1,1", "empty-node:1"),
    "serialized-no-hp": Case("1.0,1!ssp-a.example,pub1", "missing-hp:1"),
    "serialized-head-only": Case("1.0,1", "no-nodes"),
    "url-empty-chain": Case("https://ads.example/?schain=&w=1", "no-schain"),
    "json-list": Case("[1]", "no-schain"),
    "json-unrelated": Case('{"a": 1}', "no-schain"),
    "schain-null": Case({"id": "1", "source": {"schain": None}}, "no-schain"),
    "sid-case": Case(chain(("ssp-a.example", "PUB1")), "sid-not-in-sellers-json:1 sid-case-mismatch:1"),
    "system-unknown": Case(
        chain(A, ("ssp-z.example", "1")), "no-sellers-json:2 seller-not-authorized:2"
    ),
    "all-systems-down": Case(chain(A), "no-sellers-json:1", down="ssp-a.example"),
    "incomplete-one-hop": Case(chain(A, complete=0), "incomplete-chain"),
    "incomplete-later-link": Case(chain(B, ("ssp-c.example", "nope"), complete=0), "incomplete-chain sid-not-in-sellers-json:2 seller-not-authorized:2"),
    "domain-conflict": Case(chain(node(A, domain="tailspin.example")), "name-domain-conflict:1"),
    "reseller-listed-as-direct": Case(
        chain(A, B), "relationship-mismatch:2", ads=ADS.replace("a-at-b, RESELLER", "a-at-b, DIRECT")
    ),
    "empty-ads-txt": Case(chain(A), "seller-not-authorized:1", ads="# none\n"),
    # files
    "file-version-2": sellers(entry(), version="2.0", expect="bad-version"),
    "file-sellers-object": sellers(sellers={"1": {}}, expect="missing-sellers"),
    "file-seller-text": sellers(entry(), "x", expect="bad-seller"),
    "file-blank-id": sellers(entry(seller_id=" "), expect="missing-seller-id"),
    "file-id-spaces": sellers(entry(seller_id=" 1 "), expect="seller-id-whitespace"),
    "file-id-long": sellers(entry(seller_id="x" * 65), expect="seller-id-too-long"),
    "file-flag-text": sellers(entry(is_confidential="1", name="DROP"), entry(seller_id="2"), expect="flag-not-integer"),
    "file-flag-word": sellers(entry(is_passthrough="yes"), expect="bad-flag"),
    "file-email": sellers(entry(), contact_email="call us", expect="bad-contact-email"),
    "file-tag-id": sellers(entry(), identifiers=[{"name": "TAG-ID", "value": "xyz"}], expect="bad-tag-id"),
    "file-duns-short": sellers(entry(), identifiers=[{"name": "DUNS", "value": "123"}], expect="bad-duns"),
    "file-identifier-no-value": sellers(entry(), identifiers=[{"name": "DUNS"}], expect="bad-identifiers"),
    "file-mostly-hidden": sellers(entry(), entry(seller_id="2", is_confidential=1), entry(seller_id="3", is_confidential=1), expect="mostly-confidential"),
    "file-domain-ip": sellers(entry(domain="192.0.2.1"), expect="domain-not-domain"),
    "file-cut-off": File('{"version": "1.0", "sellers": [{"seller_', "not-json"),
    "file-type-conflict": sellers(entry(), entry(seller_type="INTERMEDIARY"), expect="seller-id-conflict"),
}  # fmt: skip


def run(case: Case | File, web: Callable[..., Context]) -> None:
    if isinstance(case, File):
        body = case.body if isinstance(case.body, str) else json.dumps(case.body)
        report = validate_sellers_json(body)
        found = {f.code for f in report.findings if f.severity != "info"}
        assert found == set(case.expect.split()), report.findings
        assert report.ok == (not any(f.severity == "error" for f in report.findings))
        return
    routes: dict[str, Any] = {
        f"https://{host}/sellers.json": None
        if host == case.down
        else (200, "application/json", json.dumps({"version": "1.0", "sellers": rows}))
        for host, rows in SELLERS.items()
    }
    if case.ads is not None:
        routes[f"https://{PUB}/ads.txt"] = (200, "text/plain", case.ads)
    chain_report = validate_chain(case.source, site=PUB, ctx=web(routes), **case.options)
    got = [f for f in chain_report.findings if f.severity != "info"]
    assert sorted(f"{f.code}:{f.node}" if f.node else f.code for f in got) == sorted(case.expect.split()), got
    assert chain_report.ok == (not any(f.severity == "error" for f in got)), chain_report.verdict


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str, web: Callable[..., Context]) -> None:
    run(FIRST[name], web)


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str, web: Callable[..., Context]) -> None:
    run(HELD_BACK[name], web)
