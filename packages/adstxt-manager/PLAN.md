# Plan: P1.2 ads.txt / app-ads.txt Manager

## Features → modules

| # | Brainstorm sub-feature | Module | Notes |
| --- | --- | --- | --- |
| 1 | Validate syntax line by line: fields, relationship, cert ID, variables (MANAGERDOMAIN …) | `parse.py`, `validate.py` | Liberal parser (spec §5.3), per-line findings with line numbers; all 5 variables; placeholder record; HTML / wrong content type / empty file |
| 2 | Cross-check each line against the exchange's sellers.json: seller ID exists, DIRECT/RESELLER ↔ PUBLISHER/INTERMEDIARY | `sellers.py`, `crosscheck.py` | Fetch + cache sellers.json per exchange; seller_type match; OWNERDOMAIN ↔ sellers.domain; confidential sellers; dead exchanges |
| 3 | Bulk mode: hundreds of domains or app bundles | `bulk.py`, `apps.py` | Thread pool, per-host politeness, shared sellers.json cache; inputs: domains, URLs, store URLs, `bundle=developer-url`; CSV/JSON report |
| 4 | Diff and monitor: alert when a file changes or a partner line disappears | `diff.py`, `monitor.py` | Local JSON snapshots; semantic diff (records, variables); required-lines watch list; exit code + optional webhook |
| 5 | Cleanup suggestions: duplicates, dead exchanges, unused resellers | `cleanup.py` | Duplicates / conflicts / malformed / unknown seller IDs / dead exchanges; unused resellers from an optional usage CSV; outputs a cleaned file + reasons |
| 6 | Build the correct file from a list of partners | `build.py` | CSV/JSON partner list → canonical file; dedupe, normalise, group, variables last; optional cert IDs from sellers.json `identifiers` |

Shared: `fetch.py` (spec redirect rules, size cap, internal-address guard), `domains.py` (PSL root domain, app-ads.txt path), `models.py`, `demo.py` (synthetic world), `cli.py`, `server.py` (MCP).

## Interfaces

- Python: `check(target, ...)`, `check_many(targets, ...)`, `parse_ads_txt(text)`, `diff(old, new)`, `suggest_cleanup(...)`, `build_ads_txt(partners, ...)`.
- CLI: `adstxt-manager check | bulk | diff | monitor | cleanup | build | app-path | demo | serve`.
- MCP (read-only, local files only): `check_ads_txt` (one or many targets), `diff_ads_txt`, `suggest_ads_txt_cleanup`, `build_ads_txt`.

## Test plan

- Unit tests per rule with synthetic lines; IAB app-ads.txt Appendix A/B canonicalisation cases; redirect-rule matrix; sellers.json mismatches; diff/monitor/cleanup/build round trips (build → parse → validate clean).
- Demo world end to end (in-memory HTTP), CLI and MCP smoke tests; ≥ 80 % coverage.
- Opt-in live tests (`-m live`): a real fetch, an optional real ads.txt (ADSTXT_LIVE_DOMAIN) and a public exchange sellers.json.

## Open questions

None blocking. "Unused resellers" needs user-supplied usage data (documented).
