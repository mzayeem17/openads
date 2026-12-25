"""P2.4 Google Ads Waste Finder: search terms, Performance Max and placements.

This builds on the official Google Ads MCP server (github.com/googleads/google-ads-mcp) and does
not replace it: that server runs the GAQL, this module reads the rows. ``google_ads_queries``
gives the GAQL to run there; the other tools take what it returns (JSON rows) or a CSV export
from the Google Ads UI. Nothing here connects to a Google Ads account or changes one.
"""

from __future__ import annotations

import itertools
import re
from collections import defaultdict
from typing import Any

from adstxt_manager.check import Context, check
from openads_core.runtime import Runtime
from openads_core.tools.base import ToolSpec, money

from openads_buyside import demo
from openads_buyside.exchanges import site_domain
from openads_buyside.tables import Aliases, Table, money_unit, num, read_table

OFFICIAL_MCP = "https://github.com/googleads/google-ads-mcp"

SEARCH_TERMS: Aliases = {
    "term": (
        "search term",
        "searchtermview searchterm",
        "search term view search term",
        "search terms",
        "query",
    ),
    "campaign": ("campaign", "campaign name", "campaign name"),
    "ad_group": ("ad group", "adgroup name", "ad group name"),
    "status": ("added excluded", "searchtermview status", "search term view status", "status"),
    "impressions": ("impressions", "impr", "metrics impressions"),
    "clicks": ("clicks", "metrics clicks"),
    "cost": ("cost", "spend", "amount spent"),
    "cost_micros": ("metrics costmicros", "metrics cost micros", "cost micros"),
    "conversions": ("conversions", "metrics conversions", "conv"),
    "value": (
        "conv value",
        "conversion value",
        "metrics conversionsvalue",
        "metrics conversions value",
        "all conv value",
    ),
}
PMAX_TERMS: Aliases = {
    "term": (
        "search category",
        "category label",
        "campaignsearchterminsight categorylabel",
        "campaign search term insight category label",
        "search term",
        "search terms",
    ),
    "campaign": ("campaign", "campaign name"),
    "impressions": ("impressions", "impr", "metrics impressions"),
    "clicks": ("clicks", "metrics clicks"),
    "conversions": ("conversions", "metrics conversions", "conv"),
    "value": (
        "conv value",
        "conversion value",
        "metrics conversionsvalue",
        "metrics conversions value",
    ),
}
PLACEMENTS: Aliases = {
    "placement": (
        "placement",
        "detailplacementview displayname",
        "detail placement view display name",
        "performancemaxplacementview displayname",
        "performance max placement view display name",
        "groupplacementview displayname",
        "placement name",
        "display name",
    ),
    "url": (
        "placement url",
        "url",
        "detailplacementview targeturl",
        "detail placement view target url",
        "performancemaxplacementview targeturl",
        "performance max placement view target url",
        "detailplacementview groupplacementtargeturl",
        "target url",
    ),
    "type": (
        "type",
        "placement type",
        "detailplacementview placementtype",
        "detail placement view placement type",
        "performancemaxplacementview placementtype",
        "performance max placement view placement type",
    ),
    "campaign": ("campaign", "campaign name"),
    "impressions": ("impressions", "impr", "metrics impressions"),
    "clicks": ("clicks", "metrics clicks"),
    "cost": ("cost", "spend"),
    "cost_micros": ("metrics costmicros", "metrics cost micros", "cost micros"),
    "conversions": ("conversions", "metrics conversions", "conv"),
}

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "best",
        "buy",
        "by",
        "for",
        "from",
        "how",
        "i",
        "in",
        "is",
        "it",
        "me",
        "my",
        "near",
        "of",
        "on",
        "or",
        "the",
        "to",
        "vs",
        "what",
        "when",
        "where",
        "which",
        "who",
        "with",
        "you",
        "your",
    ]
)
# Words that mark a visitor who will not buy. Suggested only when they also show no conversions.
INTENT_WORDS = frozenset(
    [
        "free",
        "cheap",
        "diy",
        "job",
        "jobs",
        "career",
        "careers",
        "salary",
        "intern",
        "internship",
        "login",
        "log",
        "sign",
        "signin",
        "tutorial",
        "course",
        "template",
        "pdf",
        "download",
        "wiki",
        "meaning",
        "definition",
        "example",
        "examples",
        "reddit",
        "youtube",
        "torrent",
        "crack",
        "used",
        "repair",
        "manual",
    ]
)
RISKY_TLDS = (
    ".xyz",
    ".top",
    ".click",
    ".icu",
    ".buzz",
    ".site",
    ".online",
    ".fun",
    ".live",
    ".monster",
    ".quest",
    ".cfd",
    ".sbs",
)
# Whole ideas, not letters: "celebration", "antiviral" and "trendline" are other words.
MFA_WORDS = re.compile(
    r"quiz|(?<!anti)viral|buzz|trend(s|ing)?(?![a-z])|gossip|celeb(?!rat)|listicle|top10|clickbait"
    r"|slideshow|wallpaper|horoscope|lyrics|memes"
)
APP_WORDS = (
    "game",
    "games",
    "puzzle",
    "solitaire",
    "candy",
    "kids",
    "baby",
    "toddler",
    "flashlight",
    "keyboard",
    "cleaner",
    "booster",
    "wallpaper",
    "coloring",
    "ringtone",
    "vpn",
)
KIDS_WORDS = (
    "kids",
    "nursery",
    "rhymes",
    "cartoon",
    "toys",
    "baby",
    "toddler",
    "peppa",
    "cocomelon",
)


def _cost(row: dict[str, str]) -> float:
    if row.get("cost_micros"):
        return num(row, "cost_micros") / 1_000_000
    return num(row, "cost")


def queries(days: int = 30, pmax_campaign_id: str | None = None) -> dict[str, Any]:
    if days not in (7, 14, 30):
        raise ValueError(
            "days must be 7, 14 or 30 (GAQL has LAST_7_DAYS, LAST_14_DAYS and LAST_30_DAYS)"
        )
    during = f"segments.date DURING LAST_{days}_DAYS"
    campaign = pmax_campaign_id or "<PMAX_CAMPAIGN_ID>"
    return {
        "verdict": f"Run these GAQL queries with the official Google Ads MCP server's search tool (search_search), then pass the rows to the matching tool here. Reference: {OFFICIAL_MCP}",
        "queries": [
            {
                "name": "search terms",
                "then_call": "google_ads_search_term_waste",
                "gaql": "SELECT search_term_view.search_term, search_term_view.status, campaign.name, ad_group.name, metrics.impressions, metrics.clicks, metrics.cost_micros, metrics.conversions, metrics.conversions_value "
                f"FROM search_term_view WHERE {during} AND metrics.clicks > 0 ORDER BY metrics.cost_micros DESC LIMIT 5000",
            },
            {
                "name": "Performance Max search categories",
                "then_call": "google_ads_pmax_waste",
                "gaql": "SELECT campaign_search_term_insight.category_label, campaign_search_term_insight.id, metrics.impressions, metrics.clicks, metrics.conversions, metrics.conversions_value "
                f"FROM campaign_search_term_insight WHERE {during} AND campaign_search_term_insight.campaign_id = '{campaign}'",
                "note": "One Performance Max campaign per query. Google reports no cost at this level, only clicks and conversions.",
            },
            {
                "name": "Performance Max placements",
                "then_call": "google_ads_placement_review",
                "gaql": "SELECT performance_max_placement_view.display_name, performance_max_placement_view.placement, performance_max_placement_view.placement_type, performance_max_placement_view.target_url, campaign.name, metrics.impressions "
                f"FROM performance_max_placement_view WHERE {during} ORDER BY metrics.impressions DESC LIMIT 5000",
                "note": "Google reports impressions only for Performance Max placements.",
            },
            {
                "name": "Display and Video placements",
                "then_call": "google_ads_placement_review",
                "gaql": "SELECT detail_placement_view.display_name, detail_placement_view.placement_type, detail_placement_view.target_url, campaign.name, metrics.impressions, metrics.clicks, metrics.cost_micros, metrics.conversions "
                f"FROM detail_placement_view WHERE {during} ORDER BY metrics.cost_micros DESC LIMIT 5000",
            },
        ],
        "notes": [
            "cost_micros is in millionths of the account currency; the tools here convert it.",
            "A CSV export of the same report from the Google Ads UI works too.",
        ],
    }


def _words(term: str) -> list[str]:
    """The words of a search in any script; Google reads most punctuation as a space."""
    return re.findall(r"[^\s\-/,.!?+\"()\[\]:;|]+", term.lower())


def _ngrams(term: str) -> set[str]:
    """Words, and pairs that stand next to each other: a phrase negative matches nothing else."""
    words = _words(term)
    telling = {w for w in words if w not in STOPWORDS and len(w) > 1}
    pairs = itertools.pairwise(words)
    return telling | {f"{a} {b}" for a, b in pairs if a in telling and b in telling}


def _blocks(negative: str, term: str) -> bool:
    return f" {negative} " in f" {' '.join(_words(term))} "


def search_term_waste(
    table: Table,
    *,
    target_cpa: float | None = None,
    brand_terms: tuple[str, ...] = (),
    currency: str = "USD",
    has_cost: bool = True,
    top: int = 40,
) -> dict[str, Any]:
    terms: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    excluded: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for row in table.rows:
        term = row.get("term", "").strip().lower()
        if not term:
            continue
        # Excluded in one campaign, a term can still spend in another.
        t = (excluded if "exclud" in row.get("status", "").lower() else terms)[term]
        t["clicks"] += num(row, "clicks")
        t["impressions"] += num(row, "impressions")
        t["cost"] += _cost(row)
        t["conversions"] += num(row, "conversions")
        t["value"] += num(row, "value")
    everything = [*terms.values(), *excluded.values()]
    if not everything:
        raise ValueError("the report has no search terms")
    spend = sum(t["cost"] for t in everything)
    clicks = sum(t["clicks"] for t in everything)
    conv = sum(t["conversions"] for t in everything)
    avg_cpa = spend / conv if conv else None
    weight = "cost" if has_cost and spend > 0 else "clicks"
    total = spend if weight == "cost" else clicks
    notes = list(table.notes)
    assumptions: list[str] = []
    if weight == "cost":
        threshold = target_cpa or avg_cpa or max(total * 0.01, 1.0)
        how = (
            "the target CPA"
            if target_cpa
            else "the account's average cost per conversion"
            if avg_cpa
            else "1% of spend (the report has no conversions at all)"
        )
        assumptions.append(
            f"A term is called waste when it has no conversions and has cost at least {threshold:,.2f} {currency} ({how}). Below that there is too little data to judge."
        )
    else:
        avg_clicks = clicks / conv if conv else None
        threshold = max(avg_clicks or 0.0, 10.0)
        assumptions.append(
            f"No cost in the report, so waste is judged on clicks: no conversions after at least {threshold:,.0f} click(s)."
        )
    brands = tuple(b.strip().lower() for b in brand_terms if b.strip())

    def is_brand(text: str) -> bool:
        # A short name must stand alone ("ada" is not in "canada"); a longer one may be run together.
        return any(b in text if len(b) > 4 else _blocks(b, text) for b in brands)

    def view(name: str, t: dict[str, float], why: str) -> dict[str, Any]:
        out: dict[str, Any] = {
            "term": name,
            "clicks": round(t["clicks"]),
            "conversions": round(t["conversions"], 2),
            "why": why,
        }
        if weight == "cost":
            out["cost"] = money(t["cost"], currency)
        return out

    wasted: list[tuple[str, dict[str, float]]] = []
    dear: list[tuple[str, dict[str, float]]] = []
    for name, t in terms.items():
        if is_brand(name):
            continue
        if t["conversions"] == 0 and t[weight] >= threshold:
            wasted.append((name, t))
        elif (
            weight == "cost"
            and t["conversions"] > 0
            and t["cost"] / t["conversions"] > 2 * threshold
        ):
            dear.append((name, t))
    wasted.sort(key=lambda kv: -kv[1][weight])
    dear.sort(key=lambda kv: -kv[1]["cost"])

    # N-grams: a word or pair that never converts across several terms is a better negative than
    # the terms one by one, as long as no converting term contains it.
    gram: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    converting: set[str] = set()
    for name, t in terms.items():
        for g in _ngrams(name):
            if t["conversions"] > 0:
                converting.add(g)
            gram[g]["cost"] += t["cost"]
            gram[g]["clicks"] += t["clicks"]
            gram[g]["terms"] += 1
    negatives: list[dict[str, Any]] = []
    covered: set[str] = set()
    for g, t in sorted(gram.items(), key=lambda kv: (-kv[1][weight], len(kv[0].split()))):
        if g in converting or is_brand(g) or t["terms"] < 2:
            continue
        intent = any(w in INTENT_WORDS for w in g.split())
        if t[weight] < threshold and not (intent and t[weight] >= threshold / 4):
            continue
        if any(_blocks(c, g) for c in covered):
            continue  # a shorter negative already covers it
        covered.add(g)
        entry: dict[str, Any] = {
            "negative": f'"{g}"',
            "match_type": "phrase",
            "terms_covered": int(t["terms"]),
            "clicks": round(t["clicks"]),
            "why": "a low-intent word that never converted"
            if intent
            else "never converted in any term that contains it",
        }
        if weight == "cost":
            entry["cost"] = money(t["cost"], currency)
        negatives.append(entry)
    for name, t in wasted:
        if not any(_blocks(c, name) for c in covered):
            entry = {
                "negative": f"[{name}]",
                "match_type": "exact",
                "terms_covered": 1,
                "clicks": round(t["clicks"]),
                "why": "no conversions at this volume",
            }
            if weight == "cost":
                entry["cost"] = money(t["cost"], currency)
            negatives.append(entry)
    waste_total = sum(t[weight] for _, t in wasted)
    unit = currency if weight == "cost" else "clicks"
    if wasted:
        verdict = f"{waste_total:,.2f} {unit} ({waste_total / total:.1%} of the total) went to {len(wasted)} search term(s) with no conversions. {len(negatives)} negative keyword(s) suggested."
        if weight == "clicks":
            verdict = f"{waste_total:,.0f} clicks ({waste_total / total:.1%} of the total) went to {len(wasted)} search term(s) with no conversions. {len(negatives)} negative keyword(s) suggested."
    else:
        verdict = f"No search term crossed the waste threshold across {len(terms.keys() | excluded.keys())} term(s)."
    if dear:
        verdict += (
            f" {len(dear)} converting term(s) cost more than twice the benchmark per conversion."
        )
    if not brands:
        notes.append(
            "No brand_terms were given, so brand searches are judged like any other term. Pass your brand names to protect them."
        )
    if excluded:
        notes.append(
            f"{len(excluded)} term(s) already excluded were left out where they are excluded."
        )
    assumptions.append(
        "Conversions are whatever the report's Conversions column counts. If a conversion action is missing or delayed, a 'wasted' term may still be working: check before adding negatives."
    )
    assumptions.append(
        "Phrase negatives are suggested only for words that appear in at least two terms and in no converting term in this report. A longer date range makes that safer."
    )
    totals: dict[str, Any] = {
        "terms": len(terms.keys() | excluded.keys()),
        "clicks": round(clicks),
        "conversions": round(conv, 2),
    }
    if weight == "cost":
        totals.update(
            cost=money(spend, currency),
            wasted=money(waste_total, currency),
            cost_per_conversion=money(avg_cpa, currency) if avg_cpa else None,
        )
    return {
        "verdict": verdict,
        "totals": totals,
        "negative_keywords": negatives[:top],
        "wasted_terms": [view(n, t, "no conversions") for n, t in wasted[:top]],
        "expensive_terms": [
            view(n, t, f"{t['cost'] / t['conversions']:,.2f} {currency} per conversion")
            for n, t in dear[:top]
        ],
        "notes": notes,
        "assumptions": assumptions,
    }


def _mfa_file_signal(lines: int, direct: int, reseller: int) -> str | None:
    """A publisher's eye on an ads.txt: sites built to arbitrage ads list everyone and own nothing."""
    if lines >= 300 and reseller / max(lines, 1) >= 0.85:
        return f"its ads.txt has {lines} lines, {reseller / lines:.0%} of them resellers: the pattern of a made-for-advertising site"
    if lines >= 150 and direct <= 3:
        return f"its ads.txt has {lines} lines and only {direct} direct account(s)"
    return None


def placement_review(
    table: Table,
    *,
    ctx: Context | None = None,
    max_lookups: int = 15,
    currency: str = "USD",
    top: int = 50,
) -> dict[str, Any]:
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for row in table.rows:
        name = (row.get("placement") or row.get("url") or "").strip()
        if not name:
            continue
        r = rows.setdefault(
            (name.lower(), row.get("url", "").strip().lower()),
            {
                "placement": name,
                "url": row.get("url", "").strip(),
                "type": row.get("type", "").strip().upper(),
                "impressions": 0.0,
                "clicks": 0.0,
                "cost": 0.0,
                "conversions": 0.0,
            },
        )
        r["impressions"] += num(row, "impressions")
        r["clicks"] += num(row, "clicks")
        r["cost"] += _cost(row)
        r["conversions"] += num(row, "conversions")
    if not rows:
        raise ValueError("the report has no placements")
    has_cost = any(r["cost"] for r in rows.values())
    has_clicks = any(r["clicks"] for r in rows.values())
    weight = "cost" if has_cost else "impressions"
    total = sum(r[weight] for r in rows.values()) or 1.0
    imps = sum(r["impressions"] for r in rows.values())
    clicks = sum(r["clicks"] for r in rows.values())
    avg_ctr = clicks / imps if imps else 0.0
    notes = list(table.notes)
    ranked = sorted(rows.values(), key=lambda r: -r[weight])
    lookups = 0
    for r in ranked:
        flags: list[str] = []
        text = f"{r['placement']} {r['url']}".lower()
        kind = r["type"].replace(
            " ", "_"
        )  # "Mobile application" in a UI export, MOBILE_APPLICATION from the API
        is_app = (
            "MOBILE_APP" in kind
            or "mobileapp::" in text
            or "play.google.com" in text
            or "apps.apple.com" in text
            or "itunes.apple.com" in text
        )
        is_youtube = "YOUTUBE" in kind or "youtube.com" in text
        domain = None if is_app or is_youtube else site_domain(r["url"] or r["placement"])
        ctr = r["clicks"] / r["impressions"] if r["impressions"] else 0.0
        if is_app:
            if any(re.search(rf"\b{w}\b", text) for w in APP_WORDS):
                flags.append("a game, kids or utility app: clicks there are often accidental")
            elif has_clicks and r["clicks"] >= 20 and r["conversions"] == 0:
                flags.append("a mobile app with clicks and no conversions")
        if is_youtube and any(re.search(rf"\b{w}\b", text) for w in KIDS_WORDS):
            flags.append("looks like children's content: the viewer is rarely the buyer")
        if domain:
            if domain.endswith(RISKY_TLDS):
                flags.append(
                    f"a low-cost domain ending ({'.' + domain.rsplit('.', 1)[1]}) common among throwaway sites"
                )
            if MFA_WORDS.search(domain):
                flags.append(
                    "the name reads like a made-for-advertising site (quiz, viral, gossip, slideshow content)"
                )
        if (
            has_clicks
            and r["impressions"] >= 500
            and avg_ctr > 0
            and ctr > max(3 * avg_ctr, 0.02)
            and r["conversions"] == 0
        ):
            flags.append(
                f"click rate of {ctr:.1%} against {avg_ctr:.2%} overall, with no conversions: accidental or incentivised clicks"
            )
        if ctx is not None and domain and lookups < max_lookups:
            lookups += 1
            report = check(domain, ctx=ctx)
            if report.file is None or not report.file.records:
                flags.append("no usable ads.txt: buyers cannot verify who may sell this site")
            else:
                signal = _mfa_file_signal(report.records, report.direct, report.reseller)
                if signal:
                    flags.append(signal)
        r["flags"] = flags
        r["domain"] = domain
    cost, conv = (sum(r[k] for r in ranked) for k in ("cost", "conversions"))

    def earns(r: dict[str, Any]) -> bool:
        """Three or more conversions at the average cost or better outweigh a warning sign."""
        return bool(r["conversions"] >= 3 and r["cost"] * conv <= cost * r["conversions"])

    flagged = [r for r in ranked if r["flags"] and not earns(r)]
    if kept := [r["placement"] for r in ranked if r["flags"] and earns(r)]:
        notes.append(
            f"{len(kept)} placement(s) have a warning sign but convert at or below the average cost, so they are not suggested for exclusion: {', '.join(kept[:5])}."
        )
    waste = sum(r[weight] for r in flagged)

    def view(r: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {
            "placement": r["placement"],
            "type": r["type"] or None,
            "impressions": round(r["impressions"]),
            "flags": r["flags"],
        }
        if has_clicks:
            out.update(clicks=round(r["clicks"]), conversions=round(r["conversions"], 2))
        if has_cost:
            out["cost"] = money(r["cost"], currency)
        return {k: v for k, v in out.items() if v is not None}

    unit = f"{waste:,.2f} {currency}" if has_cost else f"{waste:,.0f} impressions"
    if flagged:
        verdict = f"{len(flagged)} of {len(rows)} placement(s) look low quality, carrying {unit} ({waste / total:.1%} of the total). Review them, then add the ones you agree with as placement exclusions."
    else:
        verdict = f"None of the {len(rows)} placement(s) tripped a low-quality check."
    if ctx is None:
        notes.append(
            "ads.txt was not checked. Pass check_ads_txt=true to read each top site's ads.txt (one network fetch per site)."
        )
    elif lookups:
        notes.append(f"Read ads.txt for the top {lookups} site(s) by {weight}.")
    if not has_cost:
        notes.append(
            "The report has no cost (Performance Max reports impressions only), so shares are by impressions."
        )
    return {
        "verdict": verdict,
        "totals": {"placements": len(rows), "flagged": len(flagged), "impressions": round(imps)},
        "exclude_candidates": [r["placement"] for r in flagged[:top]],
        "placements": [view(r) for r in (flagged + [r for r in ranked if r not in flagged])[:top]],
        "notes": notes,
        "assumptions": [
            "These are warning signs a publisher-side reviewer would look at, not proof. A flagged placement that converts well should stay.",
            "The made-for-advertising signal from ads.txt (hundreds of lines, nearly all resellers) is a judgement call, not an industry rule.",
        ],
    }


def build(rt: Runtime) -> list[ToolSpec]:
    def google_ads_queries(days: int = 30, pmax_campaign_id: str | None = None) -> dict[str, Any]:
        """The GAQL queries that feed the Google Ads waste tools, to run with the official Google
        Ads MCP server (its search tool). Use this first when that server is connected.

        days: 7, 14 or 30. pmax_campaign_id: the Performance Max campaign to read search
        categories for (that report takes one campaign at a time).
        """
        return queries(days, pmax_campaign_id)

    def google_ads_search_term_waste(
        report: str,
        target_cpa: float | None = None,
        brand_terms: str | None = None,
        currency: str | None = None,
    ) -> dict[str, Any]:
        """Search-term waste: spend on terms that never convert, and the negative keywords to add.

        report: the search terms report as JSON rows from the official Google Ads MCP (see
        google_ads_queries), a CSV export from the Google Ads UI, a file path, or "demo".
        target_cpa: what a conversion may cost; default is the report's own average.
        brand_terms: comma-separated brand names that must never be suggested as negatives.
        """
        text = demo.SEARCH_TERMS if report.strip().lower() == "demo" else report
        table = read_table(
            text, SEARCH_TERMS, required=("term", "clicks"), what="search terms report"
        )
        brands = tuple((brand_terms or "").split(","))
        if report.strip().lower() == "demo" and not brand_terms:
            brands = ("adatum",)
        if target_cpa is not None and target_cpa <= 0:
            raise ValueError("target_cpa must be above 0")
        return search_term_waste(
            table,
            target_cpa=target_cpa,
            brand_terms=brands,
            currency=money_unit(currency, table),
            has_cost=table.has("cost") or table.has("cost_micros"),
        )

    def google_ads_pmax_waste(report: str, brand_terms: str | None = None) -> dict[str, Any]:
        """Performance Max search waste: search categories that take clicks and never convert.

        Google gives no cost at this level, so waste is judged on clicks. Suggestions are
        campaign-level negative keywords for the Performance Max campaign.
        report: campaign_search_term_insight rows as JSON from the official Google Ads MCP, a CSV
        export of the Insights "Search terms" table, a file path, or "demo".
        """
        text = demo.PMAX_TERMS if report.strip().lower() == "demo" else report
        table = read_table(
            text, PMAX_TERMS, required=("term", "clicks"), what="Performance Max search report"
        )
        brands = tuple((brand_terms or "").split(","))
        if report.strip().lower() == "demo" and not brand_terms:
            brands = ("adatum",)
        out = search_term_waste(table, brand_terms=brands, has_cost=False)
        out["notes"].append(
            "Performance Max: add these as campaign-level negative keywords. Category labels group many searches, so read a few of the searches behind a label before excluding it."
        )
        return out

    def google_ads_placement_review(
        report: str, check_ads_txt: bool = False, max_lookups: int = 15, currency: str | None = None
    ) -> dict[str, Any]:
        """Review where Display, Video and Performance Max ads ran, with a publisher's eye: flags
        made-for-advertising sites, throwaway domains, game and kids apps, children's video, and
        placements whose click rate is too good to be real.

        report: placement rows as JSON from the official Google Ads MCP, a CSV export of "Where
        ads showed", a file path, or "demo".
        check_ads_txt: also read each top site's ads.txt (a network fetch per site, up to
        max_lookups): no ads.txt, or one that is nearly all resellers, is a strong warning sign.
        """
        if max_lookups < 1:
            raise ValueError("max_lookups must be at least 1")
        is_demo = report.strip().lower() == "demo"
        table = read_table(
            demo.PLACEMENTS if is_demo else report, PLACEMENTS, what="placement report"
        )
        if not (table.has("placement") or table.has("url")):
            raise ValueError("the placement report has no placement or URL column")
        ctx = None
        if is_demo:
            ctx = demo.placement_context()
        elif check_ads_txt:
            ctx = Context.create()
        try:
            out = placement_review(
                table, ctx=ctx, max_lookups=max_lookups, currency=money_unit(currency, table)
            )
        finally:
            if ctx is not None:
                ctx.close()
        if is_demo:
            out["notes"].insert(
                0,
                "Demo mode: synthetic placements and synthetic ads.txt files on *.example hosts. No network was used.",
            )
        return out

    return [
        ToolSpec(
            "google_ads_queries",
            google_ads_queries,
            ("search",),
            title="GAQL for the Google Ads waste tools",
        ),
        ToolSpec(
            "google_ads_search_term_waste",
            google_ads_search_term_waste,
            ("search",),
            title="Google Ads search-term waste",
        ),
        ToolSpec(
            "google_ads_pmax_waste",
            google_ads_pmax_waste,
            ("search",),
            title="Performance Max search waste",
        ),
        ToolSpec(
            "google_ads_placement_review",
            google_ads_placement_review,
            ("search",),
            title="Google Ads placement review",
        ),
    ]
