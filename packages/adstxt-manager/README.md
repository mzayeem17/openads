# adstxt-manager

[![CI](https://github.com/mzayeem17/openads/actions/workflows/ci.yml/badge.svg)](https://github.com/mzayeem17/openads/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/mzayeem17/openads/blob/main/packages/adstxt-manager/LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![MCP server](https://img.shields.io/badge/MCP-server-teal.svg)

**Check, monitor, clean up and build ads.txt and app-ads.txt files, with every line verified against the exchange's sellers.json. An open-source ads.txt validator for the command line, Python and Claude (MCP).**

![adstxt-manager on the acme-news demo](https://raw.githubusercontent.com/mzayeem17/openads/main/packages/adstxt-manager/docs/demo.svg)

Part of **OpenAds by Zayeem**, open-source tools for ad ops, yield and ad troubleshooting: [OpenAds GAM](https://github.com/mzayeem17/openads/tree/main/packages/openads-gam) · [OpenAds SpringServe](https://github.com/mzayeem17/openads/tree/main/packages/openads-springserve) · [OpenAds Buy Side](https://github.com/mzayeem17/openads/tree/main/packages/openads-buyside) · [vast-inspector](https://github.com/mzayeem17/openads/tree/main/packages/vast-inspector) · [adstxt-manager](https://github.com/mzayeem17/openads/tree/main/packages/adstxt-manager) · [schain-validator](https://github.com/mzayeem17/openads/tree/main/packages/schain-validator) · [ad-debugger-extension](https://github.com/mzayeem17/openads/tree/main/packages/ad-debugger-extension) · [inapp-ad-debugger](https://github.com/mzayeem17/openads/tree/main/packages/inapp-ad-debugger) · [creative-safety-scanner](https://github.com/mzayeem17/openads/tree/main/packages/creative-safety-scanner)

> v0.2.0 · Demo mode needs no credentials and no network

## Why this exists

An ads.txt file is a small text file that decides whether buyers will bid on your inventory. One wrong seller ID, a line marked DIRECT that should be RESELLER, or a partner line that someone deleted, and that demand stops quietly. Nobody is told. The files also grow for years: lines for partners long gone, resellers nobody uses, duplicates.

`adstxt-manager` reads the file the way a buyer's crawler does. It validates each line against ads.txt 1.1, looks up every seller ID in the exchange's sellers.json, and checks that DIRECT or RESELLER matches what the exchange says. Every result starts with a verdict, followed by the line-by-line evidence.

## What it answers

- **"Is my ads.txt correct?"** Every line checked for format and against sellers.json, with the errors a buyer would act on.
- **"Did a partner's line disappear?"** Monitoring that compares each run with the last and alerts, to Slack if you like, when a required line goes missing.
- **"What can I safely remove?"** Duplicates, broken lines, dead exchanges and unused resellers, with only provable problems marked for removal.
- **"Can you build the file for me?"** A clean file from a partner list, grouped and de-duplicated.
- **"Which AI agents may sell our ads?"** A check of `adagents.json`, the new AdCP file that lists them: who may sell what, and entries that have expired, clash, or authorise nothing. The standard is young, so each answer names the version checked (AdCP 3.3.7).
- **"Are all my sites and apps fine?"** Hundreds of domains or apps in one run, including app-ads.txt found through the store listing.

## Who it is for

- **Publisher ad ops** who own the ads.txt and app-ads.txt files.
- **Networks and sales houses** managing files across many sites.
- **Buyers and SSP teams** checking whether a seller is authorised.

It runs three ways: as a command-line tool, as a Python library, and as an MCP server so you can ask Claude.

## 60-second quick start (demo mode: no credentials, no network)

It is on [PyPI](https://pypi.org/project/adstxt-manager/), so there is nothing to clone. `uvx` comes with [uv](https://docs.astral.sh/uv/) and runs the tool in its own environment. If you prefer pip: `pip install adstxt-manager`, then run the same commands without `uvx`.

```bash
uvx adstxt-manager check demo:acme-news.example --lines
uvx adstxt-manager bulk --demo            # every demo site and app at once
uvx adstxt-manager demo                   # list the demo targets
```

Demo mode serves synthetic files from fictional `*.example` publishers and exchanges. To check a real site:

```bash
uvx adstxt-manager check yoursite.com
uvx adstxt-manager check app:https://developer.yourgame.com --lines
```

## Features

| | What it does |
| --- | --- |
| **Line-by-line validation** | Checks the field count, that the exchange domain is a bare domain (not a URL), the account ID, DIRECT/RESELLER (with typo hints) and the TAG certification ID. Checks all five variables: CONTACT, SUBDOMAIN, INVENTORYPARTNERDOMAIN, OWNERDOMAIN, and MANAGERDOMAIN with its ISO country code. Also checks the placeholder record, duplicates, case-variant IDs and lines listed as both DIRECT and RESELLER. |
| **Fetching** | Follows redirects as the spec allows: any number inside the root domain, one hop outside it. Tries HTTPS first and falls back to HTTP. Catches 404 / 401 / 403, HTML "soft 404" pages, the wrong Content-Type, empty files, non-UTF-8 files and oversize files. A subdomain is only checked separately when the root file declares it with `SUBDOMAIN=`. |
| **sellers.json cross-check** | Each exchange's sellers.json is fetched once and cached for 7 days. For each line it checks that the seller ID exists and that DIRECT ↔ PUBLISHER/BOTH and RESELLER ↔ INTERMEDIARY/BOTH. It also flags DIRECT lines whose seller domain is not yours or a declared MANAGERDOMAIN, confidential sellers, exchanges that do not answer, a missing sellers.json, and field #4 values that do not match the exchange's TAG-ID. |
| **app-ads.txt** | Give it the developer URL (`app:https://dev.example`), a store listing (`store:<url>`, read from its `appstore:developer_url` meta tags) or `bundle=<developer url>`. It follows the IAB path rules, including the parent-domain fallback. `app-path` shows where crawlers will look. |
| **Bulk mode** | Hundreds of domains, URLs or apps from a file or stdin, checked in parallel with a shared sellers.json cache. Output is a summary, the top issues, and a CSV or JSON row per target. |
| **Diff and monitor** | `diff` compares two files by meaning: lines added, removed, relationship or cert ID changed, and variables changed. Order, case and comments are ignored. `monitor` saves snapshots and compares each run with the last one. It alerts when lines are removed or a relationship flips, and raises a critical alert when a **required** partner line goes missing. Alerts can go to a Slack-compatible webhook. Exit codes are made for cron. |
| **Cleanup suggestions** | Suggests removing duplicates, fixing malformed lines (it can repair a URL in field #1 or a relationship typo), changing lines whose relationship contradicts sellers.json, and reviewing unknown seller IDs, dead exchanges and foreign DIRECT accounts. With your usage export, it also finds **unused resellers**. Outputs a cleaned file. Only provable problems are marked "remove" or "fix"; judgement calls are marked "review". |
| **Build** | Turns a partner CSV or JSON into a clean file: normalised, de-duplicated, grouped by partner, variables last, and (optionally) TAG-IDs filled in from each exchange's sellers.json. Bad rows are reported, not silently dropped. |

Findings are **errors** (crawlers or buyers will ignore the line or the file), **warnings** (spec violations, or lines buyers will not trust) or **info**. Judgement calls are marked as assumptions. Examples: "a DIRECT seller with a different domain is suspicious" and "an exchange that does not answer may be dead".

## CLI

```bash
adstxt-manager check TARGET... [--app] [--lines] [--json] [-q] [--no-sellers] [--site DOMAIN]
                               [--sellers-url exchange.com=https://.../sellers.json] [--no-cache]
                               [--timeout 10] [--allow-private]
adstxt-manager bulk targets.txt [--csv report.csv] [--workers 8] [--app] [--json]
adstxt-manager diff old.txt new.txt                  # files, domains or URLs
adstxt-manager monitor TARGET... | @targets.txt [--store snapshots] [--required must-have.txt]
                               [--webhook URL]       # exit 2 = critical, 1 = warning
adstxt-manager cleanup TARGET [--usage usage.csv] [--out cleaned.txt]
adstxt-manager build partners.csv --owner pub.com [--manager "sales.com, US"] [--contact ...]
                               [--subdomain ...] [--inventory-partner ...] [--app] [--fill-cert-ids]
adstxt-manager adagents TARGET                       # adagents.json: which AI agents may sell the ads
adstxt-manager app-path https://developer.example    # where crawlers look for app-ads.txt
adstxt-manager demo                                  # demo targets
adstxt-manager serve                                 # MCP server over stdio
```

A target is a domain, an ads.txt URL, a local file, `app:<developer URL>`, `store:<store listing URL>`, `bundle=<developer URL>` or `demo:<target>`. `check` and `bulk` exit with code 1 when a file has errors, so you can run them in CI.

Input formats:

- **Usage** (`cleanup --usage`): CSV of `domain,account_id,impressions`. Revenue works too, and the header is optional.
- **Required lines** (`monitor --required`): ads.txt syntax, e.g. `ssp.com, 12345, DIRECT`. The relationship is optional.
- **Partners** (`build`): CSV of `domain,account_id,relationship[,cert_id][,partner]` (header optional), or a JSON list.

## Python

```python
from adstxt_manager import Context, check, check_many, suggest_cleanup

r = check("demo:acme-news.example")
print(r.verdict)
for f in r.findings:
    print(f.severity, f.line, f.code, f.message)

ctx = Context.create(demo=True)  # share one sellers.json cache across many checks
reports = check_many(["demo:northwind-sports.example", "demo:litware.example"], ctx=ctx)
ctx.close()
```

## MCP (Claude Desktop / Claude Code)

The server has five read-only tools: `check_ads_txt` (one or many targets), `diff_ads_txt`, `suggest_ads_txt_cleanup`, `build_ads_txt` and `check_adagents_json`. They only read public files and return text. Nothing is ever uploaded or published.

Claude Code:

```bash
claude mcp add adstxt-manager -- uvx adstxt-manager serve
```

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "adstxt-manager": { "command": "uvx", "args": ["adstxt-manager", "serve"] }
  }
}
```

Then ask: *"Check demo:acme-news.example and tell me which lines to fix first"* or *"Build an ads.txt for these partners: …"*

## Configuration

No credentials are needed. To configure the optional settings, set them in your shell, or put them in a `.env` file (template: [`.env.example`](https://github.com/mzayeem17/openads/blob/main/packages/adstxt-manager/.env.example)) and run `uvx --env-file .env adstxt-manager ...`:

- `ADSTXT_WEBHOOK_URL`: where `monitor` posts alerts.
- `ADSTXT_CACHE_DIR`: the sellers.json cache folder. Defaults to `~/.cache/adstxt-manager`.

## Development

```bash
git clone https://github.com/mzayeem17/openads.git
cd openads/packages/adstxt-manager
uv sync
uv run pytest                 # unit tests, no network
uv run pytest -m live         # opt-in: real fetches + Google's public sellers.json (ADSTXT_LIVE_DOMAIN=site.com to check a real file)
uv run ruff check . && uv run ruff format --check . && uv run mypy src
```

## Limitations

- sellers.json is fetched from `https://<exchange>/sellers.json`, plus a few known exceptions (for example google.com). If an exchange hosts it somewhere else, pass `--sellers-url exchange.com=https://...`.
- Very large sellers.json files (some exchanges publish 100 MB or more) are downloaded once and then cached. The first run against them is slow.
- It cannot tell which resellers are "unused" without your own usage or revenue export.
- The DIRECT-domain check is a judgement call. Sales houses and multi-brand groups often run accounts under another domain, so declare them with OWNERDOMAIN or MANAGERDOMAIN.
- Store pages only work when the store publishes the `appstore:*` meta tags. Otherwise, use `app:<developer URL>`.
- Some hosts block datacenter IPs or unknown user agents. If a fetch fails, check whether the file loads in a browser before you conclude it is missing.

## Feedback

If a file is judged wrongly or a check you need is missing, please [open an issue](https://github.com/mzayeem17/openads/issues). A star helps other ad ops teams find the project.

## License

MIT. OpenAds by Zayeem.
