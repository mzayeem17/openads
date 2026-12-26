# Changelog

## v0.2.0 (2026-12-27)

- New Better Ads check: ad density on desktop and mobile, and video ads that stay on screen, against the January 2026 standards. Pages whose main content or video player is unclear say "check by hand".

## v0.1.1 (2026-12-26)

Fixes found by running it on 135 pages in real Chrome with Google's ad tag, Prebid.js and the IAB consent libraries.

- A failed or blocked ad request is reported as "no response", not as an empty slot.
- Prebid key-values that were never set are reported even when another ad filled the slot.
- Fully transparent slots no longer count as visible.
- A slot pushed down by the page is no longer blamed for the layout shift.
- A consent tool that does not answer is no longer also reported as missing.
- The browser's opt-out signal (GPC) and a US Privacy opt-out are taken into account.
- The command line gives a clear message for a damaged snapshot file.

## v0.1.0 (2026-12-07)

First release.

- **Chrome extension (Manifest V3)** with a side panel. Permissions: `activeTab`, `scripting`, `sidePanel`. No host permissions, no network requests, no remote code.
- **GPT slots**: ad unit path, sizes, key-values, line item ID, creative ID, rendered size, backfill, and render and load time per slot.
- **Prebid panel**: bidders called, bids, CPMs, response times, timeouts, rejected bids, the winner, why it won and what the ad server did with it.
- **Consent**: TCF and GPP status, US Privacy, the flags on the ad request, and which demand the consent allows (personalised, non-personalised or limited).
- **Page impact**: Cumulative Layout Shift and which slot caused it, ad load timings, long tasks, heavy-ad removals and other browser interventions.
- **Copy debug report** (Markdown) and **Copy JSON**, with user-identifier key-values masked and no consent string.
- **Record from page load**, which reloads the tab and times every slot from the start.
- 47 checks with stable codes; judgement calls are marked.
- `ad-debugger` CLI and a small library entry point for reports from a saved snapshot.
- Demo mode: two synthetic pages with a fake ad stack, and built-in demo data in the panel and the CLI.
- 76 unit tests (98% line coverage on core logic) and an opt-in end-to-end run of the real extension in Chromium.
