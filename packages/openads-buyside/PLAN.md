# Plan — OpenAds Buy Side (Phase 2: P2.1 to P2.4)

One product repo on openads-core, like openads-gam and openads-springserve. The buy-side tools work from report exports, so there is no connector; the brief's "modules inside openads" became one product because openads itself was split into core + products.

| Doc sub-point | Where | Status |
| --- | --- | --- |
| P2.1.1 Takes a DSP log-level or domain/app report | `tables.py`, `spo.collect` | done |
| P2.1.2 Rebuilds each path with ads.txt, sellers.json and schain (reuses P1.2, P1.3) | `spo.classify` (adstxt-manager, schain-validator) | done |
| P2.1.3 Flags unauthorised resellers, long chains, duplicate paths | `spo.classify`, `spo.recommend` | done |
| P2.1.4 Suggests which SSPs to keep per top publisher (SPO list) | `spo.audit` → `spo_list`, `by_exchange` | done |
| P2.1.5 Publisher-side edge | seller-type mismatch, soft-404 and missing files, DIRECT lines that are really intermediaries | done |
| P2.2.1 Pacing vs goal with end-date projection | `health.pacing` | done |
| P2.2.2 Win rate, bid rate, CPM trend by exchange and deal | `health.trends` | done |
| P2.2.3 Deal troubleshooting matching publisher-side checks | `health.deal_check` | done |
| P2.2.4 CSV exports first (DV360, TTD, Amazon DSP), APIs later | aliases in `health.DELIVERY` | CSV done; APIs deferred (no test seat exists) |
| P2.3.1 Publisher view next to buyer view | `deals.debug` | done from two exports; pulling the publisher side straight from GAM / SpringServe is deferred |
| P2.3.2 Finds where bids are lost: ID mismatch, floor above bid, targeting, creative not approved | `deals.judge` | done |
| P2.3.3 One shared report | `shared_report` (markdown table) | done |
| P2.4.1 Builds on the official Google Ads MCP | `gads.queries` gives GAQL for its search tool | done |
| P2.4.2 Search-term and PMax waste, negative keyword suggestions | `gads.search_term_waste` | done |
| P2.4.3 Placement review with a publisher's eye (low quality, MFA) | `gads.placement_review`, optional ads.txt read | done |

## Tests

Unit tests per module on synthetic exports and on the demo samples (every planted problem is asserted), malformed input, the file-read guard, MCP listing and calls, profiles and the CLI. Coverage target 80%; currently 98%.

## Open questions

- DSP API connectors need a seat; none can be created for testing.
- The Google Ads tools have not been run on rows from a live account.
