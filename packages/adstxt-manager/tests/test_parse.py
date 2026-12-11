import pytest

from adstxt_manager.parse import ISO_COUNTRIES, parse_ads_txt
from tests.conftest import codes

GOOD = """# comment line
greenadexchange.example, 12345, DIRECT, d75815a79
blueadexchange.example, XF436, DIRECT   # trailing comment
silverssp.example, 9675, RESELLER, f496211 ; ext=1
CONTACT=adops@example.com
OWNERDOMAIN=example.com
MANAGERDOMAIN=manager.example, US
SUBDOMAIN=news.example.com
"""


def test_parses_records_and_variables() -> None:
    doc = parse_ads_txt(GOOD)
    assert len(doc.records) == 3
    r0, r1, r2 = doc.records
    assert (r0.domain, r0.account_id, r0.relationship, r0.cert_id) == (
        "greenadexchange.example",
        "12345",
        "DIRECT",
        "d75815a79",
    )
    assert r1.cert_id is None
    assert r2.extension == "ext=1"
    assert doc.owner_domain == "example.com"
    assert doc.manager_domains == [("manager.example", "US")]
    assert doc.var("contact") == ["adops@example.com"]
    assert doc.comment_lines == 1
    # The short cert IDs are only a judgement-call warning.
    assert codes(doc.findings) <= {"bad-cert-id"}


def test_case_and_whitespace_normalised() -> None:
    doc = parse_ads_txt("  SSP.Example ,  abc ,  direct  \r\n")
    rec = doc.records[0]
    assert (rec.domain, rec.account_id, rec.relationship) == ("ssp.example", "abc", "DIRECT")
    assert rec.key == ("ssp.example", "abc")
    assert "ssp.example, abc, DIRECT" in rec.text()


@pytest.mark.parametrize(
    ("line", "code"),
    [
        ("ssp.example, 1", "too-few-fields"),
        ("ssp.example, 1, DIRECT, abc, extra", "too-many-fields"),
        (", 1, DIRECT", "missing-domain"),
        ("https://ssp.example/x, 1, DIRECT", "domain-is-url"),
        ("not a domain, 1, DIRECT", "bad-domain"),
        ("ssp.example, , DIRECT", "missing-account-id"),
        ("ssp.example, 1 2, DIRECT", "account-id-whitespace"),
        ("ssp.example, 1, RESELER", "bad-relationship"),
        ("ssp.example, 1, DIRECT, not-a-tag!", "bad-cert-id"),
        ("FOO=bar", "unknown-variable"),
        ("CONTACT=", "empty-variable"),
        ("OWNERDOMAIN=not a domain", "bad-variable-domain"),
        ("MANAGERDOMAIN=", "empty-variable"),
        ("MANAGERDOMAIN=manager.example, XX", "bad-managerdomain-country"),
        ("MANAGERDOMAIN=bad domain, US", "bad-managerdomain"),
    ],
)
def test_line_errors(line: str, code: str) -> None:
    doc = parse_ads_txt(line + "\n")
    assert code in codes(doc.findings), [f.code for f in doc.findings]
    found = next(f for f in doc.findings if f.code == code)
    assert found.line == 1


def test_bad_lines_left_out_of_records() -> None:
    doc = parse_ads_txt("ssp.example, 1, DIRECT\nssp.example, 2, RESELER\n")
    assert [r.account_id for r in doc.records] == ["1"]


def test_typo_hint() -> None:
    doc = parse_ads_txt("ssp.example, 1, RESELER\n")
    f = next(f for f in doc.findings if f.code == "bad-relationship")
    assert f.fix and "RESELLER" in f.fix


def test_placeholder_not_flagged_for_cert() -> None:
    doc = parse_ads_txt("placeholder.example.com, placeholder, DIRECT, placeholder\n")
    assert doc.records[0].is_placeholder
    assert "bad-cert-id" not in codes(doc.findings)
    assert doc.real_records == []


def test_bom_and_latin1() -> None:
    assert parse_ads_txt(b"\xef\xbb\xbfssp.example, 1, DIRECT\n").records[0].domain == "ssp.example"
    doc = parse_ads_txt(b"# caf\xe9\nssp.example, 1, DIRECT\n")
    assert "not-utf8" in codes(doc.findings)
    assert len(doc.records) == 1


def test_binary_content() -> None:
    doc = parse_ads_txt(b"\x89PNG\r\n\x1a\n\x00\x00\x00binary")
    assert "binary-content" in codes(doc.findings)
    assert doc.records == []


def test_never_raises_on_garbage() -> None:
    for junk in ["", "\n\n\n", ",,,,", "=", "a=b=c", "\t\t", "#", ";", "x" * 10_000]:
        parse_ads_txt(junk)


def test_iso_list() -> None:
    assert {"US", "GB", "FR", "IN", "JP"} <= ISO_COUNTRIES
    assert "XX" not in ISO_COUNTRIES
    assert len(ISO_COUNTRIES) == 249


def test_app_ads_kind() -> None:
    doc = parse_ads_txt("ssp.example, 1, DIRECT\n", "app-ads.txt")
    assert doc.kind == "app-ads.txt"
