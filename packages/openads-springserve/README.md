# OpenAds SpringServe

[![CI](https://github.com/mzayeem17/openads/actions/workflows/ci.yml/badge.svg)](https://github.com/mzayeem17/openads/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/mzayeem17/openads/blob/main/packages/openads-springserve/LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![MCP server](https://img.shields.io/badge/MCP-server-teal.svg)

**Ask Claude which demand partners are hurting fill, how your CTV pods are filling, or why VAST errors are up. An open-source MCP server and CLI for SpringServe ad ops across web video and connected TV.**

![OpenAds SpringServe](https://raw.githubusercontent.com/mzayeem17/openads/main/packages/openads-springserve/docs/social-preview.png)

Part of **OpenAds by Zayeem**, open-source tools for ad ops, yield and ad troubleshooting: [OpenAds GAM](https://github.com/mzayeem17/openads/tree/main/packages/openads-gam) · [OpenAds SpringServe](https://github.com/mzayeem17/openads/tree/main/packages/openads-springserve) · [OpenAds Buy Side](https://github.com/mzayeem17/openads/tree/main/packages/openads-buyside) · [vast-inspector](https://github.com/mzayeem17/openads/tree/main/packages/vast-inspector) · [adstxt-manager](https://github.com/mzayeem17/openads/tree/main/packages/adstxt-manager) · [schain-validator](https://github.com/mzayeem17/openads/tree/main/packages/schain-validator) · [ad-debugger-extension](https://github.com/mzayeem17/openads/tree/main/packages/ad-debugger-extension) · [inapp-ad-debugger](https://github.com/mzayeem17/openads/tree/main/packages/inapp-ad-debugger) · [creative-safety-scanner](https://github.com/mzayeem17/openads/tree/main/packages/creative-safety-scanner)

> v0.1.4 · Demo mode needs no credentials · Live connector in beta: read-only, and stays inside SpringServe's API limits

## Why this exists

Video and CTV problems are slow to diagnose. A supply tag stops filling, a partner starts timing out, pod fill slips, and the answer is spread across several reports, the waterfall settings and the change log. The reporting API also has tight limits, so pulling the numbers yourself means waiting, caching and stitching.

OpenAds SpringServe does that work. You ask the question in plain words; it pulls the right report, compares it with a sensible baseline, checks the change log, and tells you what happened, with a verdict first and the evidence behind it.

## What it does for you

| Your question | What you get |
| --- | --- |
| "Which demand partners are hurting fill?" | Bid, win, timeout, error and fill rates per partner or demand tag, the outliers against the account median, and the revenue at risk |
| "How are my CTV pods filling?" | Pod-time fill, slot fill and returned rate per supply tag and router |
| "Why are VAST errors up?" | Error codes by demand tag, with the meaning, the usual cause and the fix |
| "Why is this tag not delivering?" | Pacing against the goal and ranked causes, each with the impressions at stake per day and what to change |
| "Is this tag ready to launch?" | Launch QA: HTTPS, macros, timeout, dates, rate against the supply floors, naming, and a diff against the insertion order |
| "Are my floors right?" | Floors against what demand actually pays, plus break-even fill and a simulated revenue range for a new floor |
| "Why did revenue drop?" | A verdict, the split into requests, fill and eCPM, where and when it started, and the change that lines up |
| "Anything I should know this morning?" | A morning summary and alerts you can send to Slack or email |

Reordering a waterfall and pausing a tag are guarded writes: off by default, shown as a preview, and applied only with a confirm token.

## Who it is for

- **Video and CTV ad ops teams** running supply and demand tags in SpringServe.
- **Yield analysts** managing waterfalls, floors and partner mix.
- **Streaming publishers** who want a daily read on pods and partners without building reports.

## How it works

1. Install it and add it to Claude Desktop or Claude Code (below), or use the command line.
2. Start in demo mode, a synthetic account with planted problems to find, or connect your own account with a read-only API user.
3. Ask a question. Each answer leads with a verdict, shows the evidence, and says what it assumed.

## 60-second quick start (demo mode, no credentials)

It is on [PyPI](https://pypi.org/project/openads-springserve/), so there is nothing to clone. `uvx` comes with [uv](https://docs.astral.sh/uv/) and runs the tool in its own environment. If you prefer pip: `pip install openads-springserve`, then run the same commands without `uvx`.

```bash
uvx openads-springserve call ss_demand_scorecard '{"level": "demand_tag"}'
```

You get a verdict like:

```
"verdict": "2 of 6 demand_tags need attention. Worst: Fabrikam CTV – PMP — error rate 20.3% vs median 4.5%."
```

The numbers are synthetic: a fictional publisher group with planted problems for the tools to find.

### Use it from Claude Code

```bash
claude mcp add openads-springserve -- uvx openads-springserve serve
```

### Use it from Claude Desktop

Add this to `claude_desktop_config.json` (Settings → Developer → Edit Config), then restart Claude Desktop:

```json
{
  "mcpServers": {
    "openads-springserve": { "command": "uvx", "args": ["openads-springserve", "serve"] }
  }
}
```

## Tools

| Tool | Profile | What it does |
| --- | --- | --- |
| `ss_report` | yield, troubleshoot | SpringServe report in SpringServe's own dimension and metric names (rates as fractions) |
| `ss_supply_demand_map` | adops, troubleshoot | Which demand tags sit on which supply tags (tier, priority), with recent performance; flags paused, orphaned and idle tags |
| `ss_demand_scorecard` | yield, troubleshoot | Bid, win, timeout, error and fill rates per partner or demand tag; outliers vs the account median; revenue at risk |
| `ss_pod_performance` | yield, troubleshoot | CTV pod-time fill, slot fill and returned rate per supply tag and supply router |
| `ss_vast_errors` | troubleshoot | VAST error codes by demand tag, with meaning, usual cause and fix |
| `ss_get_demand_tag` | adops, troubleshoot | Full demand tag settings |
| `ss_update_demand_priorities` | adops | **Write, guarded.** Reorder a waterfall without dropping tags |
| `ss_delivery_doctor` | adops, troubleshoot | Why a demand tag is under-delivering, or a supply tag is not filling: pacing against the goal, then ranked causes (paused, flight over, no supply, waterfall position, narrow supply, timeouts, VAST errors, rate under the floor, low bid rate), each with the impressions at stake per day and the fix |
| `ss_qa_tags` | adops, troubleshoot | Launch QA for demand tags: HTTPS, cache-buster, app and device macros, timeout, dates, rate vs the supply floors, naming pattern, and a diff against an insertion order CSV (try `demo:sample_io`) |
| `ss_floor_audit` | yield, troubleshoot | Supply tag floors against what demand actually pays: rate under the floor, floors above or far below the clearing price, missing and inconsistent floors |
| `floor_breakeven`, `floor_landscape`, `floor_simulate`, `floor_test_review` | yield | Floor and Pricing Lab: break-even fill, where the money sits by price band, what a new floor would do (with a range), and whether a floor change paid off |
| `pause_or_resume` | adops | **Write, guarded.** Pause or resume a demand tag |
| `diagnose_revenue_drop` | yield, troubleshoot | Verdict, revenue bridge, where and when the drop started, the change that lines up, outside causes, Slack-ready summary |
| `revenue_bridge`, `detect_anomalies`, `revenue_summary`, `run_report`, `change_history` | yield, troubleshoot | Shared OpenAds analysis tools |
| `reconcile_delivery` | adops, yield, troubleshoot | Partner report (try `demo:ssp_partner_report` or `demo:verification_report`) (DSP, SSP, CM360, IAS, DV CSV) vs the ad server: matches items by ID or fuzzy name, gap per item, day, device and country, likely causes (time zone, served vs rendered, IVT, viewability, sudden change, geo, pricing), escalation note |
| `reconcile_billing` | adops, yield | Monthly billing view: what each partner should pay under the agreed terms, and the clawback risk |
| `month_close` | adops, yield | Close a month (try `io=demo:month_close`): IO, partner reports and payment file in; per line and partner: booked, delivered, partner count, payable, final, paid, the difference and its likely reason; make-goods owed, over-delivery that cannot be billed, missing files, and a CSV for finance |
| `morning_summary` | yield, troubleshoot, adops | Yesterday vs last week and the usual weekday: revenue bridge, top movers (site, ad unit, partner, device), partner mix shift, anything outside its normal range, Slack-ready text; can post it to Slack / email |
| `weekly_partner_review` | yield | Each demand partner, this week vs last: revenue, share, eCPM, fill, bid, win, timeout and error rates, with flags and one action each |
| `publisher_scorecard` | yield | Each site, this month vs last: revenue per day, fill, eCPM, RPM, viewability, top partners, a grade A–F and what moved it |
| `run_alerts` | yield, troubleshoot | Alert rules (built-in or your TOML file): a metric off its weekday baseline, too far from last week or past a line; sends new alerts to Slack / email only when asked |
| `refresh_impact` | yield | Did ad refresh or lazy-load help the page? Page RPM with viewability, impressions per page view and eCPM vs a control or the period before; per-refresh breakdown and a suggested cap (try `demo:refresh_test`, `demo:lazy_load_test`) |
| `list_accounts`, `inventory_tree`, `targeting_lookup`, `find_campaign` | all | Accounts, supply tags, pods, routers, demand |

Profiles: `all` (default), `adops`, `yield`, `troubleshoot`, for example `uvx openads-springserve serve --profile yield`.

## Live SpringServe account

Create a `.env` file in the folder you run the command from (template: [`.env.example`](https://github.com/mzayeem17/openads/blob/main/packages/openads-springserve/.env.example)). Create a **read-only** API user in SpringServe, then fill in:

```bash
OPENADS_SPRINGSERVE_MODE=live
SPRINGSERVE_EMAIL=api-user@your-company.example
SPRINGSERVE_PASSWORD=...
SPRINGSERVE_ACCOUNT_NAME=My SpringServe   # optional label
SPRINGSERVE_TIMEZONE=America/New_York     # report time zone (SpringServe's default)
```

How it handles SpringServe's API:

- **Rate limits.** It stays under 240 requests/min per account, 10 report calls/min, and 3/min for domain or app-bundle reports.
- **Caching.** Reports are cached in `~/.openads/cache.sqlite`: 15 minutes for recent days, 6 hours for older ones.
- **Large reports** run asynchronously and are paged.
- **Domain and app-bundle dimensions** only work for Today, Yesterday or the last 7 days. That's a SpringServe rule.

In Claude, the server does not start in your folder, so it will not find that `.env`. Point it there: use `uvx --directory /absolute/path/to/folder openads-springserve serve` as the command (in Claude Desktop: `"args": ["--directory", "/absolute/path/to/folder", "openads-springserve", "serve"]`).

From a clone, check your setup with `uv run pytest -m live`.

## Safety

- **Read-only by default.** Write tools are not offered at all unless `OPENADS_ENABLE_WRITES=1`.
- **HTTPS only.** `SPRINGSERVE_BASE_URL` must start with `https://`, so the password never travels in the clear.
- **Guarded file reads.** MCP tools only read `.csv`, `.tsv` and `.txt` inputs, never hidden files. Set `OPENADS_FILES_DIR` to confine reads to one folder.
- **HTTP transport needs a token** when bound beyond localhost (`OPENADS_HTTP_TOKEN`, 24+ characters).
- **Dry run first.** A write returns a diff and a `confirm_token`. Applying needs a second call with that token, which is tied to that exact change, expires in 10 minutes and works once.
- **Audit log.** Every applied write is appended to `~/.openads/audit.jsonl`.
- **No telemetry.**

## Command line

```bash
uvx openads-springserve --version
uvx openads-springserve tools [--profile yield]
uvx openads-springserve call <tool> '<json args>'
uvx openads-springserve serve [--profile adops] [--transport stdio|http] [--port 8765]
uvx openads-springserve demo export ./demo-files      # writes sample_io.csv to try ss_qa_tags with
```

### Morning summary and alerts (cron)

```bash
uvx openads-springserve morning                 # print yesterday's summary
uvx openads-springserve alerts                  # check the alert rules; exit code 1 if any fired
uvx openads-springserve alerts --send --rules alerts.toml   # post new alerts to Slack / email
```

Set `OPENADS_SLACK_WEBHOOK_URL` (a Slack incoming webhook) and/or `OPENADS_SMTP_HOST`, `OPENADS_ALERT_EMAIL_FROM` and `OPENADS_ALERT_EMAIL_TO` in `.env`. Alerts already sent for a day are not sent again. Nothing is sent without `--send` (or `send=true` from Claude).

## Development

```bash
git clone https://github.com/mzayeem17/openads.git
cd openads/packages/openads-springserve
uv sync
uv run pytest --cov
uv run ruff check . && uv run ruff format --check .
uv run mypy src
```

## Limitations

- Beta: the live connector follows SpringServe's API documentation, and demo mode is complete. If something behaves differently on your account, [open an issue](https://github.com/mzayeem17/openads/issues) and it will be fixed quickly. One known open point: whether `end_date` is inclusive in SpringServe reports; OpenAds sends `YYYY-MM-DD 23:00:00`.
- Live writes (pause, reorder) work in demo mode only for now.
- `ss_delivery_doctor` and `ss_floor_audit` read reports, so they see what happened, not why a buyer did not bid. The causes are ranked by evidence in the numbers and are a starting point for the conversation with the partner.
- `floor_simulate` estimates a price curve from eCPM per demand source unless you give it a bid-range report. Treat the result as a range and confirm with a small test (`floor_test_review`).
- Set `OPENADS_SPRINGSERVE_NAMING_PATTERN` (a regular expression) to check tag names in `ss_qa_tags`; without it the naming check is skipped.

## Feedback

If a report looks wrong or a question you ask every day is missing, please [open an issue](https://github.com/mzayeem17/openads/issues). A star helps other ad ops teams find the project.

## License

MIT — see [LICENSE](https://github.com/mzayeem17/openads/blob/main/packages/openads-springserve/LICENSE). OpenAds by Zayeem.
