import pytest

from adstxt_manager.parse import parse_ads_txt
from adstxt_manager.validate import validate
from tests.conftest import codes


def run(text: str, host: str | None = "example.com", kind: str = "ads.txt") -> set[str]:
    return codes(validate(parse_ads_txt(text, kind), host))  # type: ignore[arg-type]


def test_clean_file_has_no_findings() -> None:
    assert run("ssp.example, 1, DIRECT\nOWNERDOMAIN=example.com\n") == set()


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("", "empty-file"),
        ("# only comments\n", "empty-file"),
        ("ssp.example, 1, RESELER\nOWNERDOMAIN=example.com\n", "no-valid-records"),
        ("ssp.example, 1, DIRECT\nssp.example, 1, DIRECT\n", "duplicate-line"),
        ("ssp.example, AbC, DIRECT\nssp.example, abc, DIRECT\n", "case-variant-id"),
        ("ssp.example, 1, DIRECT\nssp.example, 1, RESELLER\n", "conflicting-relationship"),
        ("placeholder.example.com, placeholder, DIRECT, placeholder\n", "placeholder-only"),
        (
            "placeholder.example.com, placeholder, DIRECT, placeholder\nssp.example, 1, DIRECT\n",
            "placeholder-with-records",
        ),
        ("ssp.example, 1, DIRECT\nOWNERDOMAIN=example.com\nOWNERDOMAIN=other.com\n", "multiple-ownerdomain"),
        ("ssp.example, 1, DIRECT\nOWNERDOMAIN=www.example.com\n", "ownerdomain-not-root"),
        ("ssp.example, 1, DIRECT\n", "no-ownerdomain"),
        (
            "ssp.example, 1, DIRECT\nMANAGERDOMAIN=m.example\nMANAGERDOMAIN=m.example\n",
            "duplicate-managerdomain",
        ),
        ("ssp.example, 1, DIRECT\nMANAGERDOMAIN=www.manager.example\n", "managerdomain-not-root"),
        ("ssp.example, 1, DIRECT\nSUBDOMAIN=news.other.com\n", "subdomain-outside-root"),
        ("ssp.example, 1, RESELLER\nOWNERDOMAIN=example.com\n", "no-direct"),
    ],
)
def test_file_level_rules(text: str, code: str) -> None:
    assert code in run(text)


def test_subdomain_rules() -> None:
    assert "subdomain-from-subdomain" in run("ssp.example, 1, DIRECT\nSUBDOMAIN=a.example.com\n", host="b.example.com")
    assert "subdomain-in-app-ads" in run("ssp.example, 1, DIRECT\nSUBDOMAIN=a.example.com\n", kind="app-ads.txt")
    assert "subdomain-outside-root" not in run("ssp.example, 1, DIRECT\nSUBDOMAIN=news.example.com\n")


def test_placeholder_only_is_info_not_error() -> None:
    doc = parse_ads_txt("placeholder.example.com, placeholder, DIRECT, placeholder\n")
    f = next(f for f in validate(doc, "example.com") if f.code == "placeholder-only")
    assert f.severity == "info"


def test_variables_only_is_no_records() -> None:
    assert "no-records" in run("OWNERDOMAIN=example.com\n")
