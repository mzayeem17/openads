from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from openads_buyside import demo, gads
from openads_buyside.gads import (
    PLACEMENTS,
    SEARCH_TERMS,
    placement_review,
    queries,
    search_term_waste,
)
from openads_buyside.tables import read_table

Tool = Callable[[str], Callable[..., dict[str, Any]]]


def negatives(out: dict[str, Any]) -> list[str]:
    return [n["negative"] for n in out["negative_keywords"]]


def test_queries_are_valid_gaql_for_the_official_server() -> None:
    out = queries(30, "123")
    assert "google-ads-mcp" in out["verdict"] and len(out["queries"]) == 4
    for q in out["queries"]:
        assert (
            q["gaql"].startswith("SELECT ")
            and " FROM " in q["gaql"]
            and "DURING LAST_30_DAYS" in q["gaql"]
        )
    assert "campaign_id = '123'" in out["queries"][1]["gaql"]
    assert "<PMAX_CAMPAIGN_ID>" in queries(7)["queries"][1]["gaql"]
    with pytest.raises(ValueError, match="7, 14 or 30"):
        queries(90)


def test_demo_search_terms(tool: Tool) -> None:
    out = tool("google_ads_search_term_waste")("demo")
    assert out["verdict"].startswith("960.00 USD (24.2% of the total) went to 7 search term(s)")
    assert negatives(out) == [
        '"repair"',
        '"jobs"',
        "[trail running shoes]",
        "[how to clean hiking boots]",
        "[used hiking boots]",
    ]
    assert (
        out["negative_keywords"][0]["terms_covered"] == 3
        and out["negative_keywords"][0]["cost"]["amount"] == 281.4
    )
    assert [t["term"] for t in out["expensive_terms"]] == ["cheap hiking boots"]
    assert out["totals"]["cost_per_conversion"]["amount"] == 33.85
    joined = " ".join(negatives(out))
    assert "free" not in joined, "a converting term contains it"
    assert "adatum" not in joined and "meme" not in joined, (
        "brand and already-excluded terms are left alone"
    )
    assert any("already excluded" in n for n in out["notes"])


def test_target_cpa_and_brand_protection() -> None:
    table = read_table(demo.SEARCH_TERMS, SEARCH_TERMS, required=("term", "clicks"))
    strict = search_term_waste(table, target_cpa=10)
    assert "[adatum boots repair]" not in negatives(strict) and '"repair"' in negatives(strict)
    assert any("No brand_terms" in n for n in strict["notes"])
    loose = search_term_waste(table, target_cpa=500, brand_terms=("adatum",))
    assert loose["verdict"].startswith("No search term crossed") and loose["wasted_terms"] == []


def test_api_rows_in_micros_and_reports_without_conversions() -> None:
    rows = [
        {
            "searchTermView": {"searchTerm": "boot repair", "status": "NONE"},
            "metrics": {"clicks": "50", "costMicros": "60000000", "conversions": 0},
        },
        {
            "searchTermView": {"searchTerm": "shoe repair", "status": "NONE"},
            "metrics": {"clicks": "40", "costMicros": "50000000", "conversions": 0},
        },
    ]
    table = read_table(json.dumps(rows), SEARCH_TERMS, required=("term", "clicks"))
    out = search_term_waste(table)
    assert out["totals"]["cost"] == {"amount": 110.0, "currency": "USD"} and negatives(out) == [
        '"repair"'
    ]
    assert any("1% of spend" in a for a in out["assumptions"])


def test_demo_pmax_is_judged_on_clicks(tool: Tool) -> None:
    out = tool("google_ads_pmax_waste")("demo")
    assert out["verdict"].startswith("475 clicks (34.5% of the total) went to 4 search term(s)")
    assert negatives(out) == ['"repair"', "[camping recipes]", "[free stuff]"]
    assert (
        out["negative_keywords"][0]["clicks"] == 275 and "cost" not in out["negative_keywords"][0]
    )
    assert "cost" not in out["totals"] and any("campaign-level negative" in n for n in out["notes"])


def test_search_term_errors(tool: Tool) -> None:
    with pytest.raises(ValueError, match="no column for: term"):
        tool("google_ads_search_term_waste")("Keyword,Clicks\nx,1\n")
    with pytest.raises(ValueError, match="above 0"):
        tool("google_ads_search_term_waste")("demo", target_cpa=0)
    with pytest.raises(ValueError, match="no search terms"):
        search_term_waste(read_table("Search term,Clicks\n,5\n", SEARCH_TERMS))


def test_demo_placements(tool: Tool) -> None:
    out = tool("google_ads_placement_review")("demo")
    assert out["exclude_candidates"] == [
        "Viral Quiz Daily",
        "Candy Puzzle Kids",
        "Fabrikam Slides",
        "Tiny Toys Nursery Rhymes",
        "Tailspin Travel",
    ]
    flags = {p["placement"]: " | ".join(p["flags"]) for p in out["placements"]}
    assert (
        "made-for-advertising site (quiz" in flags["Viral Quiz Daily"]
        and "click rate of 4.0%" in flags["Viral Quiz Daily"]
    )
    assert "400 lines, 98% of them resellers" in flags["Fabrikam Slides"]
    assert "no usable ads.txt" in flags["Tailspin Travel"]
    assert "game, kids or utility app" in flags["Candy Puzzle Kids"]
    assert "children's content" in flags["Tiny Toys Nursery Rhymes"]
    assert (
        flags["Acme News"] == ""
        and flags["Contoso Weather"] == ""
        and flags["Northwind Trail Reviews"] == ""
    )
    assert out["verdict"].startswith("5 of 9 placement(s) look low quality, carrying 1,770.00 USD")


def test_placements_without_cost_or_lookups(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gads, "RISKY_TLDS", (".test",))
    rows = {
        "results": [
            {
                "performance_max_placement_view": {
                    "display_name": "Throwaway",
                    "target_url": "throwaway.test",
                    "placement_type": "WEBSITE",
                },
                "metrics": {"impressions": "900"},
            },
            {
                "performance_max_placement_view": {
                    "display_name": "Fine",
                    "target_url": "acme-news.example",
                    "placement_type": "WEBSITE",
                },
                "metrics": {"impressions": "100"},
            },
        ]
    }
    out = placement_review(read_table(json.dumps(rows), PLACEMENTS))
    assert (
        out["exclude_candidates"] == ["Throwaway"]
        and "900 impressions (90.0% of the total)" in out["verdict"]
    )
    assert "cost" not in out["placements"][0] and "clicks" not in out["placements"][0]
    joined = " ".join(out["notes"])
    assert "ads.txt was not checked" in joined and "no cost" in joined


def test_app_with_clicks_and_clean_report() -> None:
    text = "Placement,Type,Impr.,Clicks,Cost,Conversions\nContoso Notes,Mobile application,5000,40,20,0\nAcme News,Website,5000,10,9,1\n"
    out = placement_review(read_table(text, PLACEMENTS))
    assert out["placements"][0]["flags"] == ["a mobile app with clicks and no conversions"]
    clean = placement_review(
        read_table("Placement,Impr.,Clicks,Cost,Conversions\nAcme News,5000,10,9,1\n", PLACEMENTS)
    )
    assert clean["verdict"].startswith("None of the 1 placement(s)")


def test_ads_txt_signals_and_errors(tool: Tool) -> None:
    assert "made-for-advertising" in (gads._mfa_file_signal(400, 10, 390) or "")
    assert "only 2 direct" in (gads._mfa_file_signal(200, 2, 150) or "")
    assert gads._mfa_file_signal(40, 10, 30) is None
    with pytest.raises(ValueError, match="no placement or URL column"):
        tool("google_ads_placement_review")("Campaign,Impr.\nx,1\n")
    with pytest.raises(ValueError, match="at least 1"):
        tool("google_ads_placement_review")("demo", max_lookups=0)
    with pytest.raises(ValueError, match="no placements"):
        placement_review(read_table("Placement,Impr.\n,5\n", PLACEMENTS))
