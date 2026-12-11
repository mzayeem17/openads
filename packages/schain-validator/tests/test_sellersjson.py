"""sellers.json 1.0 rules."""

import json
from typing import Any

import pytest
from adstxt_manager.models import Fetch

from schain_validator.sellersjson import validate_sellers_json

from .conftest import codes, seller

# The sample file from the spec (with its curly quote fixed).
SPEC_SAMPLE = {
    "contact_email": "adops@advertisingsystem.com",
    "contact_address": "Advertising System Inc., 101 Main Street, New York, NY 10101",
    "version": "1.0",
    "identifiers": [{"name": "TAG-ID", "value": "28cb65e5bbc0bd5f"}],
    "sellers": [
        {"seller_id": "1942009976", "name": "Publisher1", "domain": "publisher1.com", "seller_type": "PUBLISHER"},
        {"seller_id": "1397382429", "name": "Exchange1", "domain": "exchange1.com", "seller_type": "INTERMEDIARY"},
        {
            "seller_id": "20000000",
            "name": "Seller And Intermediary, Inc",
            "domain": "sellerandintermediary.com",
            "seller_type": "PUBLISHER",
            "comment": "NorthAmerica O&O inventory",
        },
        {
            "seller_id": "20000002",
            "name": "Seller And Intermediary, Inc",
            "domain": "sellerandintermediary.com",
            "seller_type": "INTERMEDIARY",
            "comment": "Non O&O inventory",
        },
        {"seller_id": "101010101", "name": "Hybrid Seller", "domain": "hybridseller.com", "seller_type": "BOTH"},
        {"seller_id": "00000001", "seller_type": "INTERMEDIARY", "is_confidential": 1},
        {
            "seller_id": "EB_0001",
            "name": "Passthrough Publisher",
            "domain": "passthroughpublisher.com",
            "seller_type": "PUBLISHER",
            "is_passthrough": 1,
        },
    ],
}


def run(sellers: list[Any] | None = None, **top: Any) -> Any:
    doc = {
        "version": "1.0",
        "contact_email": "a@b.example",
        "sellers": sellers if sellers is not None else [seller("1", "PUBLISHER")],
        **top,
    }
    return validate_sellers_json(json.dumps({k: v for k, v in doc.items() if v != "__drop__"}))


def test_spec_sample_is_valid() -> None:
    r = validate_sellers_json(json.dumps(SPEC_SAMPLE).encode())
    assert r.ok and r.findings == []
    assert r.verdict == "Valid: 7 sellers, sellers.json 1.0."
    assert r.by_type == {"PUBLISHER": 3, "INTERMEDIARY": 3, "BOTH": 1}
    assert (r.confidential, r.passthrough, r.contact_email) == (1, 1, "adops@advertisingsystem.com")
    assert r.identifiers == [{"name": "TAG-ID", "value": "28cb65e5bbc0bd5f"}]


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("<html><body>404</body></html>", "not-json"),
        ("{oops", "not-json"),
        ("[]", "not-object"),
        ('{"version": "1.0"}', "missing-sellers"),
        ('{"version": "1.0", "sellers": {}}', "missing-sellers"),
    ],
)
def test_broken_files(body: str, code: str) -> None:
    r = validate_sellers_json(body)
    assert code in codes(r.findings) and not r.ok and r.verdict.startswith("Broken")


@pytest.mark.parametrize(
    ("top", "code", "severity"),
    [
        ({"version": "__drop__"}, "missing-version", "error"),
        ({"version": "1.1"}, "bad-version", "error"),
        ({"version": 1}, "version-not-string", "warning"),
        ({"version": 1.0}, "version-not-string", "warning"),
        ({"contact_email": "nobody"}, "bad-contact-email", "warning"),
        ({"contact_email": "__drop__"}, "no-contact", "info"),
        ({"contact_address": 5}, "bad-type", "warning"),
        ({"ext": []}, "bad-type", "warning"),
        ({"identifiers": {"name": "TAG-ID"}}, "bad-identifiers", "warning"),
        ({"identifiers": [{"name": "TAG-ID"}]}, "bad-identifiers", "warning"),
        ({"identifiers": [{"name": "tag_id", "value": "xyz"}]}, "bad-tag-id", "warning"),
        ({"identifiers": [{"name": "DUNS", "value": "12"}]}, "bad-duns", "warning"),
        ({"sellers_count": 3}, "unknown-field", "info"),
    ],
)
def test_parent_rules(top: dict[str, Any], code: str, severity: str) -> None:
    found = {f.code: f for f in run(**top).findings}
    assert code in found, found
    assert found[code].severity == severity


def test_valid_identifiers() -> None:
    r = run(
        identifiers=[
            {"name": "TAG-ID", "value": "28cb65e5bbc0bd5f"},
            {"name": "DUNS", "value": "15-048-3782"},
            {"name": "custom", "value": "x"},
        ]
    )
    assert r.findings == [] and len(r.identifiers) == 3


@pytest.mark.parametrize(
    ("entry", "code", "severity"),
    [
        ("not an object", "bad-seller", "error"),
        ({"seller_type": "PUBLISHER", "name": "A", "domain": "a.example"}, "missing-seller-id", "error"),
        (seller(" ", "PUBLISHER"), "missing-seller-id", "error"),
        ({**seller("1", "PUBLISHER"), "seller_id": 1}, "seller-id-not-string", "warning"),
        (seller(" 1 ", "PUBLISHER"), "seller-id-whitespace", "warning"),
        (seller("x" * 65, "PUBLISHER"), "seller-id-too-long", "warning"),
        ({"seller_id": "1", "name": "A", "domain": "a.example"}, "missing-seller-type", "error"),
        (seller("1", "RESELLER"), "bad-seller-type", "error"),
        (seller("1", "PUBLISHER", is_confidential="1"), "flag-not-integer", "warning"),
        (seller("1", "PUBLISHER", is_passthrough=True), "flag-not-integer", "warning"),
        (seller("1", "PUBLISHER", is_confidential=2), "bad-flag", "error"),
        (seller("1", "PUBLISHER", name=None), "missing-name", "error"),
        (seller("1", "PUBLISHER", name="  "), "missing-name", "error"),
        ({**seller("1", "PUBLISHER"), "name": 5}, "bad-type", "warning"),
        (seller("1", "PUBLISHER", domain=None), "missing-domain", "warning"),
        ({**seller("1", "PUBLISHER"), "domain": 5}, "bad-type", "warning"),
        (seller("1", "PUBLISHER", domain="https://a.example/about"), "domain-not-domain", "error"),
        (seller("1", "PUBLISHER", domain="not a domain"), "domain-not-domain", "error"),
        (seller("1", "PUBLISHER", domain="www.a.example"), "domain-not-root", "warning"),
        (seller("1", "PUBLISHER", comment=1), "bad-type", "warning"),
        (seller("1", "PUBLISHER", ext="x"), "bad-type", "warning"),
        (seller("1", "PUBLISHER", directness="DIRECT"), "unknown-field", "info"),
    ],
)
def test_seller_rules(entry: Any, code: str, severity: str) -> None:
    found = {f.code: f for f in run([entry]).findings}
    assert code in found, found
    assert found[code].severity == severity


def test_things_that_are_allowed() -> None:
    ok = [
        seller("1", "publisher"),  # seller_type is case-insensitive
        seller("2", "Both", domain="a.co.uk"),
        seller("3", "INTERMEDIARY", name=None, domain=None, is_confidential=1),
        seller("4", "PUBLISHER", is_confidential=0, is_passthrough=1, comment="US", ext={"x": 1}),
    ]
    r = run(ok)
    assert r.findings == [] and r.by_type == {"PUBLISHER": 2, "INTERMEDIARY": 1, "BOTH": 1}


def test_duplicate_and_conflicting_ids() -> None:
    same = run([seller("1", "PUBLISHER"), seller("1", "PUBLISHER")])
    assert codes(same.findings) == {"duplicate-seller-id"} and same.ok
    diff = run([seller("1", "PUBLISHER"), seller("1", "PUBLISHER", name="Other Co", domain="other.example")])
    assert codes(diff.findings) == {"seller-id-conflict"} and not diff.ok
    assert diff.verdict.startswith("Invalid: 1 error(s)")


def test_empty_and_mostly_confidential() -> None:
    assert codes(run([]).findings) == {"no-sellers"}
    conf = [seller(str(i), "INTERMEDIARY", name=None, domain=None, is_confidential=1) for i in range(3)]
    r = run([*conf, seller("9", "PUBLISHER")])
    assert codes(r.findings) == {"mostly-confidential"} and r.verdict.startswith("Valid with 1 warning(s)")


def test_findings_are_capped_but_counted() -> None:
    r = validate_sellers_json(
        json.dumps(
            {"version": "1.0", "contact_email": "a@b.example", "sellers": [seller(str(i), "X") for i in range(50)]}
        ),
        examples=3,
    )
    assert len(r.findings) == 3 and r.counts == {"bad-seller-type": 50}
    assert "50 error(s)" in r.verdict and "bad-seller-type" in r.notes[0]


def test_access_checks() -> None:
    body = json.dumps(SPEC_SAMPLE)
    good = Fetch(
        url="https://exchange.example/sellers.json", status=200, content_type="application/json; charset=utf-8"
    )
    assert validate_sellers_json(body, fetch=good).findings == []
    bad = Fetch(url="http://ads.exchange.example/sellers.json", status=200, content_type=None)
    assert codes(validate_sellers_json(body, fetch=bad).findings) == {
        "not-https",
        "bad-content-type",
        "not-root-domain",
    }
    bom = validate_sellers_json(b"\xef\xbb\xbf" + body.encode())
    assert bom.ok
