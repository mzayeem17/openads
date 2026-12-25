from __future__ import annotations

import json
from pathlib import Path

import pytest

from openads_buyside import gads
from openads_buyside.exchanges import exchange_domain, is_domain, site_domain
from openads_buyside.tables import TableError, day, micros, norm, num, read_table

ALIASES = {
    "site": ("app url", "site"),
    "imps": ("impressions", "metrics impressions"),
    "cost": ("media cost",),
    "date": ("date",),
}


def test_headers_are_matched_ignoring_case_units_and_punctuation() -> None:
    assert norm("Media Cost (Adv Currency)") == "media cost"
    assert norm("App/URL") == "app url"
    assert norm("metrics.costMicros") == "metrics costmicros"
    t = read_table(
        'App/URL,Impressions,Media Cost (USD)\nacme-news.example,"1,200",$3.50\n',
        ALIASES,
        required=("site",),
    )
    assert t.rows == [{"site": "acme-news.example", "imps": "1,200", "cost": "$3.50"}]
    assert num(t.rows[0], "imps") == 1200 and num(t.rows[0], "cost") == 3.5
    assert num(t.rows[0], "missing") == 0.0
    assert t.has("site", "imps") and not t.has("date")


def test_title_rows_totals_and_blank_rows_are_skipped() -> None:
    text = "Report: something\nAdvertiser: Adatum\n\nSite,Impressions\nacme-news.example,10\n,\nTotal,10\n"
    t = read_table(text, ALIASES)
    assert len(t.rows) == 1
    assert any("title row" in n for n in t.notes) and any("total row" in n for n in t.notes)


def test_tabs_semicolons_and_bom() -> None:
    assert len(read_table("﻿Site\tImpressions\na.example\t5\n", ALIASES).rows) == 1
    assert read_table("Site;Impressions\na.example;7\n", ALIASES).rows[0]["imps"] == "7"


def test_json_rows_from_an_api_are_flattened() -> None:
    rows = {
        "results": [
            {
                "metrics": {"impressions": "12", "cost_micros": "2500000"},
                "site": "a.example",
                "skip": [1],
            },
            "junk",
        ]
    }
    t = read_table(json.dumps(rows), {**ALIASES, "micros": ("metrics cost micros",)})
    assert t.rows == [{"site": "a.example", "imps": "12", "micros": "2500000"}]
    assert micros(t.rows[0], "micros") == 2.5
    assert len(read_table(json.dumps([{"site": "b.example"}]), ALIASES).rows) == 1
    with pytest.raises(TableError, match="no column for: site"):
        read_table('{"not": "rows"}', ALIASES, required=("site",))


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("", "is empty"),
        ("   \n", "is empty"),
        ("Foo,Bar\n1,2\n", "no column for: site"),
        ("Site,Impressions\n", "no data rows"),
    ],
)
def test_unusable_reports_say_why(text: str, match: str) -> None:
    with pytest.raises(TableError, match=match):
        read_table(text, ALIASES, required=("site",))


def test_missing_column_lists_what_was_found() -> None:
    with pytest.raises(TableError) as err:
        read_table("Foo,Bar\n1,2\n", ALIASES, required=("site",), what="DSP report")
    assert (
        "DSP report" in str(err.value)
        and "Foo, Bar" in str(err.value)
        and "app url" in str(err.value)
    )


def test_dates() -> None:
    def days(*cells: str) -> list[str]:
        text = "Date,Impressions\n" + "".join(f"{c},1\n" for c in cells)
        aliases = {"date": ("date",), "impressions": ("impressions",)}
        return [r["date"] for r in read_table(text, aliases).rows]

    assert days("31/01/2027", "2027-01-05") == ["2027-01-31", "2027-01-05"]
    assert days("01/02/2027") == ["2027-01-02"]
    assert days("nonsense") == ["nonsense"] and day({"date": "nonsense"}) is None


def test_files_are_read_but_not_secrets(tmp_path: Path) -> None:
    good = tmp_path / "report.csv"
    good.write_text("Site,Impressions\na.example,1\n")
    assert len(read_table(str(good), ALIASES).rows) == 1
    key = tmp_path / "id_rsa"
    key.write_text("not a real key, only a file the tool must not read\n")
    with pytest.raises(ValueError, match="Refused to read"):
        read_table(str(key), ALIASES)
    hidden = tmp_path / ".aws" / "report.csv"
    hidden.parent.mkdir()
    hidden.write_text("Site\na.example\n")
    with pytest.raises(ValueError, match="hidden"):
        read_table(str(hidden), ALIASES)


def test_exchange_names_and_sites() -> None:
    names = {"SSP One": "ssp-one.example"}
    assert exchange_domain("  ssp-ONE ", names) == "ssp-one.example"
    assert exchange_domain("SSP One") is None
    assert exchange_domain("ssp-one.example") == "ssp-one.example"
    assert exchange_domain("Mystery SSP") is None and exchange_domain("") is None
    assert exchange_domain("Mystery SSP", {"mystery ssp": "Mystery.Example"}) == "mystery.example"
    assert is_domain("acme-news.example") and not is_domain("not a domain")
    assert site_domain("https://www.acme-news.example/path?x=1") == "acme-news.example"
    assert site_domain("com.contoso.streaming.tv") is None
    assert site_domain("1234567890") is None


def test_a_binary_file_is_named_as_such(tmp_path: Path) -> None:
    blob = tmp_path / "report.csv"
    blob.write_bytes(bytes(range(128, 256)) * 8)
    with pytest.raises(TableError, match="not a text file"):
        read_table(str(blob), ALIASES)


def test_google_ads_total_rows_are_not_read_as_data() -> None:
    text = (
        "Search terms report\n"
        '"December 1, 2026 - December 7, 2026"\n'
        "Search term,Match type,Added/Excluded,Ad group,Clicks,Impr.,CTR,Avg. CPC,Cost,"
        "Conv. rate,Conversions,Cost / conv.\n"
        'free hiking boots,Broad match,None,Ad group 1,"1,240","18,400",6.74%,0.52,644.80,0.00%,0.00,0.00\n'
        "boot repair jobs,Phrase match,None,Ad group 1,96,900,10.67%,0.61,58.56,0.00%,0.00, --\n"
        'Total: Search terms,,,,"1,336","19,300",6.92%,0.53,703.36,0.00%,0.00,0.00\n'
        'Total: Account,,,,"1,336","19,300",6.92%,0.53,703.36,0.00%,0.00,0.00\n'
    )
    t = read_table(text, gads.SEARCH_TERMS, required=("term", "clicks"), what="search terms report")
    assert [r["term"] for r in t.rows] == ["free hiking boots", "boot repair jobs"]
    assert t.columns["status"] == "Added/Excluded" and t.columns["impressions"] == "Impr."
    assert any("2 empty or total row" in n for n in t.notes)
