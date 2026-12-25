# OpenAds Buy Side

[![CI](https://github.com/mzayeem17/openads/actions/workflows/ci.yml/badge.svg)](https://github.com/mzayeem17/openads/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/mzayeem17/openads/blob/main/packages/openads-buyside/LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![MCP server](https://img.shields.io/badge/MCP-server-teal.svg)

**Ask Claude where your programmatic budget is leaking. An open-source MCP server and CLI for media buyers: supply path optimization (SPO), DSP pacing and deal troubleshooting, and Google Ads waste, all from the reports you already export.**

![OpenAds Buy Side](https://raw.githubusercontent.com/mzayeem17/openads/main/packages/openads-buyside/docs/social-preview.png)

*OpenAds by Zayeem.* Part of the OpenAds family: [OpenAds GAM](https://github.com/mzayeem17/openads/tree/main/packages/openads-gam), [OpenAds SpringServe](https://github.com/mzayeem17/openads/tree/main/packages/openads-springserve), [OpenAds core](https://github.com/mzayeem17/openads/tree/main/packages/openads-core), [adstxt-manager](https://github.com/mzayeem17/openads/tree/main/packages/adstxt-manager) and [schain-validator](https://github.com/mzayeem17/openads/tree/main/packages/schain-validator).

> v0.1.4 · Read-only · No credentials: every tool works from a CSV, TSV or JSON export · Demo mode runs on synthetic data with no network

## Why this exists

A buyer sees half of every deal and half of every supply path. The DSP shows what you bid on and what you won. It does not show whether the seller was allowed to sell that site, how many resellers sat in between, or why a private deal that looks fine on your side never spends.

The answers are on the sell side: in ads.txt, sellers.json, the supply chain object, and the checks a publisher's ad ops team runs every day. Most buying teams have no time to read those by hand for hundreds of sites and dozens of deals, so the money keeps going to resellers, dead deals and made-for-advertising pages.

OpenAds Buy Side brings that sell-side knowledge to the buyer. It is built with a publisher's eye, and it does the cross-checking in seconds.

## What it does for you

| Your question | What you get | Tool |
| --- | --- | --- |
| "Which exchanges should I keep for each site?" | Every path checked against the publisher's ads.txt and the exchange's sellers.json. Unauthorised sellers, duplicate reseller routes and long chains flagged, with a keep / drop list per site | `supply_path_audit` |
| "Will this campaign hit its budget?" | Pacing per line, an end-of-flight projection, the daily rate needed and the day the budget runs out | `dsp_pacing` |
| "What changed this week?" | Win rate, bid rate and CPM by exchange or deal, this period against the last | `dsp_trends` |
| "Why is this PMP or PG deal not spending?" | The step where each deal stops (no requests, not bidding, not winning) and what to ask the publisher to check | `dsp_deal_check` |
| "The publisher says the deal is fine. Who is right?" | Both reports side by side: deal ID mismatches, a floor above your bid, blocked creatives, impression gaps, and one table both sides can read | `deal_debug` |
| "Where is Google Ads wasting money?" | Search terms and Performance Max categories that take spend and never convert, the negative keywords to add, and placements on made-for-advertising sites, game apps and kids' content | `google_ads_*` |

## Who it is for

- **Programmatic traders and media buyers** running DV360, The Trade Desk, Amazon DSP or any DSP that exports a report.
- **Agencies and in-house teams** that need an SPO list or a deal diagnosis without building a data pipeline.
- **Paid search and Performance Max managers** who want a second opinion on wasted spend.
- **Publisher ad ops** who want to send a buyer one clear table about a deal instead of a week of emails.

## How it works

1. Export a report from your DSP or Google Ads, the same one you already look at.
2. Give the file to Claude (through MCP) or to the command line.
3. The tool matches the columns for you, fetches the public ads.txt and sellers.json files where they are needed, and answers with a verdict first, then the evidence.

Nothing is changed in any platform, and no login or API key is asked for.

## 60-second quick start (demo mode, no credentials)

It is on [PyPI](https://pypi.org/project/openads-buyside/), so there is nothing to clone. `uvx` comes with [uv](https://docs.astral.sh/uv/) and runs the tool in its own environment. If you prefer pip: `pip install openads-buyside`, then run the same commands without `uvx`.

```bash
uvx openads-buyside call supply_path_audit '{"report": "demo"}'
```

You get a verdict like:

```
"verdict": "2 unauthorised path(s) carrying 662.00 USD (5.3% of the report): the sites' ads.txt files do not list these sellers. 13 path(s) across 5 site(s); 59% direct, 20% reseller, 15% not verifiable. 1 path(s) have more than 3 hops."
```

followed by a keep / drop list per site. The data is synthetic: fictional publishers and exchanges on `*.example` hosts, with planted problems for the tools to find.

Every tool takes `"demo"` as its report. To see the files behind the demo, or to use them as column templates:

```bash
uvx openads-buyside demo export samples
```

### Use it from Claude Code

```bash
claude mcp add openads-buyside -- uvx openads-buyside serve
```

### Use it from Claude Desktop

Add this to `claude_desktop_config.json` (Settings → Developer → Edit Config), then restart Claude Desktop:

```json
{
  "mcpServers": {
    "openads-buyside": { "command": "uvx", "args": ["openads-buyside", "serve"] }
  }
}
```

Then ask: "Audit the supply paths in this DSP report", "Which of my deals are not spending and why?", "Compare the publisher's deal report with mine", or "Where is this Google Ads account wasting money?"

## Tools

| Tool | Profile | What it does |
| --- | --- | --- |
| `supply_path_audit` | trader | Rebuilds each path in a DSP domain / app report from the publisher's ads.txt, the exchange's sellers.json and the schain. Flags unauthorised sellers, long chains and duplicate paths, and gives a keep / drop list per site (a simple SPO list) |
| `dsp_pacing` | trader | Pacing vs budget or impression goal per line, with an end-of-flight projection, the daily rate needed, and the day the budget runs out |
| `dsp_trends` | trader | Win rate, bid rate and CPM by exchange or deal: the last N days against the N before |
| `dsp_deal_check` | trader | Which PMP / PG deals are not spending and at which step they stop (no requests, not bidding, not winning), with the checks a publisher would run |
| `deal_debug` | trader | The publisher's deal report next to the buyer's: finds deal ID mismatches, requests that never arrive, a floor above the bid, blocked creatives and impression gaps, and writes one table both sides can read |
| `google_ads_queries` | search | The GAQL to run with the [official Google Ads MCP server](https://github.com/googleads/google-ads-mcp), one query per tool below |
| `google_ads_search_term_waste` | search | Spend on search terms that never convert, and the negative keywords to add (phrase negatives only for words no converting term contains) |
| `google_ads_pmax_waste` | search | Performance Max search categories that take clicks and never convert |
| `google_ads_placement_review` | search | Where Display, Video and Performance Max ads ran: flags made-for-advertising sites, game and kids apps, children's video and unreal click rates; can read each site's ads.txt |

Profiles: `serve --profile trader` exposes the first five, `--profile search` the Google Ads four, `all` (default) everything. The `trader` tools are also in `troubleshoot`.

## What each report needs

Column names are matched loosely (case, punctuation and units such as "(USD)" are ignored), and each answer lists which column was read as what.

| Tool | Needs | Better with |
| --- | --- | --- |
| `supply_path_audit` | Site (App/URL, Domain), Exchange (Supply Vendor, SSP) | Seller / Publisher ID (makes the check exact), Supply Chain, Impressions, spend |
| `dsp_pacing` | Date, a line column (Line Item, Insertion Order, Campaign), Impressions or spend | Budget or Impression goal, Start date, End date (in the report or in a separate `plan`) |
| `dsp_trends` | Date, Exchange or a deal column, Impressions, spend | Bids, Bid requests |
| `dsp_deal_check` | Date, a deal column (Inventory Source, Deal) | Bid requests, Bids, Inventory Source Type |
| `deal_debug` | Deal ID on both reports | Bid requests, Bids, Impressions, Floor, Average bid CPM, Bids below floor, Creative blocked |
| Google Ads tools | The rows from `google_ads_queries`, or the same report exported from the Google Ads UI | |

Exports from DV360, The Trade Desk and Amazon DSP load without a mapping in most cases. The supply path audit needs each exchange's ads.txt domain. No vendor list is built in: pass `exchange_map`, a JSON object of exchange name → domain (for example `{"SSP One": "ssp-one.example"}`), or use a report whose exchange column already holds domains. Exchanges without a domain are reported as not verifiable and named in the output.

## With the official Google Ads MCP

This server does not connect to Google Ads. Install Google's own server for that, then:

1. `google_ads_queries` returns the GAQL for search terms, Performance Max search categories and placements.
2. Run each query with Google's `search_search` tool.
3. Pass the rows to `google_ads_search_term_waste`, `google_ads_pmax_waste` or `google_ads_placement_review`.

A CSV export from the Google Ads UI works the same way.

## Command line

```bash
uvx openads-buyside tools                       # list the tools
uvx openads-buyside call dsp_deal_check '{"report": "exports/dv360_daily.csv"}'
uvx openads-buyside call deal_debug '{"publisher_report": "pub.csv", "buyer_report": "dsp.csv"}'
uvx openads-buyside serve --profile trader      # MCP over stdio
```

## Safety

- **Read-only.** No tool changes anything in a DSP, an ad server or Google Ads. There are no write tools.
- **No credentials.** Tools read report exports. The only network use is fetching public ads.txt and sellers.json files (in `supply_path_audit`, and in `google_ads_placement_review` when `check_ads_txt` is set).
- **Guarded network.** Those fetches refuse private, loopback and link-local addresses, including through redirects.
- **Guarded file reads.** MCP tools only read `.csv`, `.tsv`, `.txt` and `.json` files, never hidden files. Set `OPENADS_FILES_DIR` to confine reads to one folder.
- **HTTP transport needs a token** when bound beyond localhost (`OPENADS_HTTP_TOKEN`, 24+ characters).
- **No telemetry.**

## Limitations

- Works from report exports only. There are no DSP API connectors yet, so nothing is pulled from your account automatically.
- `supply_path_audit` judges web inventory. Apps are listed as not checked: app-ads.txt needs the store listing, which a DSP report does not carry ([inapp-ad-debugger](https://github.com/mzayeem17/openads/tree/main/packages/inapp-ad-debugger) does that lookup).
- Without a seller ID column, a path is judged by exchange only. Without a schain column, hop counts are a lower bound.
- The keep / drop list assumes a publisher's own account is the best route. Check deal terms and reach before blocking anything.
- Deal diagnoses name the usual cause for each step; the reports alone cannot always prove which one applies.
- Google reports no cost for Performance Max search categories or placements, so those are judged on clicks and impressions.
- The made-for-advertising signals are warning signs for review, not an industry classification.

## Development

```bash
git clone https://github.com/mzayeem17/openads.git
cd openads/packages/openads-buyside
uv sync
uv run pytest --cov
uv run ruff check . && uv run ruff format --check .
uv run mypy src
```

See [CONTRIBUTING.md](https://github.com/mzayeem17/openads/blob/main/packages/openads-buyside/CONTRIBUTING.md) and [SECURITY.md](https://github.com/mzayeem17/openads/blob/main/packages/openads-buyside/SECURITY.md).

## Feedback

If a report from your DSP does not load, or a diagnosis looks wrong, please [open an issue](https://github.com/mzayeem17/openads/issues). A star helps other buyers find the project.

## License

MIT. OpenAds by Zayeem.
