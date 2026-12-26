# ad-debugger-extension

[![CI](https://github.com/mzayeem17/openads/actions/workflows/ci.yml/badge.svg)](https://github.com/mzayeem17/openads/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Chrome extension](https://img.shields.io/badge/Chrome-Manifest%20V3-teal.svg)

**See why an ad did or did not show on any page: every GPT slot, the Prebid auction, consent status and page impact, in one side panel, with a debug report you can paste into a ticket. An open-source Chrome extension for ad ops.**

<p>
  <img src="docs/panel-slots.png" alt="Slots tab: ad unit path, sizes, line item ID, creative ID, render time and key-values for each slot" width="330" />
  <img src="docs/panel-prebid.png" alt="Prebid tab: bidders, bids, CPMs, timeouts, the winner and why" width="330" />
</p>

The screenshots show the built-in demo page. Every name, ID and price on it is fictional.

Part of **OpenAds by Zayeem**, open-source tools for ad ops, yield and ad troubleshooting: [OpenAds GAM](https://github.com/mzayeem17/openads/tree/main/packages/openads-gam) · [OpenAds SpringServe](https://github.com/mzayeem17/openads/tree/main/packages/openads-springserve) · [OpenAds Buy Side](https://github.com/mzayeem17/openads/tree/main/packages/openads-buyside) · [vast-inspector](https://github.com/mzayeem17/openads/tree/main/packages/vast-inspector) · [adstxt-manager](https://github.com/mzayeem17/openads/tree/main/packages/adstxt-manager) · [schain-validator](https://github.com/mzayeem17/openads/tree/main/packages/schain-validator) · [ad-debugger-extension](https://github.com/mzayeem17/openads/tree/main/packages/ad-debugger-extension) · [inapp-ad-debugger](https://github.com/mzayeem17/openads/tree/main/packages/inapp-ad-debugger) · [creative-safety-scanner](https://github.com/mzayeem17/openads/tree/main/packages/creative-safety-scanner)

> v0.2.0 · Manifest V3 · Only reads the page: no credentials, no network requests, no telemetry

## Why this exists

"The ad is not showing" is the most common ticket in ad ops, and answering it means opening the browser console, typing commands from memory, reading raw objects and copying the results into a ticket by hand. The Google and Prebid consoles each show part of the picture, and neither shows consent or what the ads cost the page.

This extension puts it in one panel. Open it on any page and it lists every slot with what filled it, replays the Prebid auction with who bid, who timed out and why the winner won, shows the consent status, and writes a report you can paste straight into a ticket.

## What it answers

- **"Why is this slot empty?"** The slot's ad unit path, sizes and targeting, whether it was requested and rendered, and the line item and creative that served.
- **"Who won the auction, and why?"** Each bidder's bid, CPM and response time, timeouts, and the winner.
- **"Is consent blocking ads?"** The consent status the page is sending.
- **"Are ads slowing the page?"** The impact of ads on the page.
- **"What do I put in the ticket?"** A debug report ready to paste.

## Who it is for

- **Ad ops and support teams** answering "why is this ad not showing".
- **Publisher developers** setting up Google Publisher Tag and Prebid.
- **Sales engineers and account managers** checking a partner's page.

## Quick start (60 seconds, no credentials)

You need Node 22.13 or newer and Chrome 120 or newer.

```bash
git clone https://github.com/mzayeem17/openads.git
cd openads/packages/ad-debugger-extension
npm install
npm run build
npm run demo
```

Then:

1. Open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and pick the `dist/extension` folder.
2. Open <http://localhost:4173>. This is a fictional news page with planted ad problems.
3. Click the **Ad Debugger** toolbar icon (pin it from the puzzle-piece menu first). The side panel opens.
4. Click **Record from page load**. The page reloads and the panel lists what is wrong.
5. Click **Copy debug report** and paste it anywhere.

To skip the build, download the zip from the [latest release](https://github.com/mzayeem17/openads/releases/tag/ad-debugger-extension-v0.2.0), unzip it and load that folder.

No browser at hand? The same report comes from the command line:

```bash
node dist/cli.js demo
```

The panel's **Demo data** button shows the same synthetic example on any tab.

## What it shows

| Tab         | What you get                                                                                                                                                                   |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Summary** | A one-line verdict, then every finding, worst first, each with a fix where there is one                                                                                        |
| **Slots**   | Every GPT slot: div id, ad unit path, sizes, rendered size, line item ID, creative ID, backfill, render and load time, key-values, and the Prebid bid that went with it        |
| **Prebid**  | Every ad unit of every auction: bidders called, bids, CPMs, sizes, response times, timeouts, rejected bids, deals, the winner, why it won, and whether the ad server served it |
| **Consent** | TCF status, purposes and Google's vendor consent, GPP sections and opt-outs, US Privacy, the flags the ad request carried (`npa`, `ltd`, `rdp`), and which demand that allows  |
| **Page**    | Cumulative Layout Shift and the slot behind each shift, first ad request and render, page timings, ad tech requests, long tasks, heavy-ad removals                             |

Two buttons at the top:

- **Copy debug report** copies a Markdown report: verdict, findings, slot table, bids, consent and page impact.
- **Copy JSON** copies the raw snapshot and the report, for scripts and for the CLI.

### The checks

51 checks, each with a stable code. Some examples:

- **GPT:** slot div missing, slot defined but never requested, empty slot, filled but hidden, slow render, two slots on one div, single request off, late first ad request
- **Prebid:** ad request sent before the auction ended, bids never set as targeting, bidder timeouts and errors, bid rejected (for example under the floor), no bids, render failed, ad unit that matches no GPT slot
- **Consent:** no CMP while `gdpr=1`, no Purpose 1, Google not consented, purposes missing for personalised ads, old TCF policy version, Prebid without a consent module, bidders blocked by Prebid's TCF control, GPP opt-out, Limited Ads or non-personalised request
- **Page impact:** high CLS, layout shift caused by a slot with no reserved height, heavy ad by network or CPU, ad long tasks, browser interventions
- **Better Ads Standards (January 2026):** ads over 50 % of the main content's height on desktop or 30 % on mobile, over 30 % on desktop with a video ad that stays on screen, and a sticky video ad beside a large ad on mobile

Findings marked "judgement call" are thresholds or heuristics, not something the page or a spec states outright.

### Two ways to read a page

- **Open the panel on a loaded page.** It reads what GPT, Prebid and the browser still remember: slots, line items, the whole auction, consent, layout shifts. Per-slot render times are not known.
- **Record from page load.** The tab reloads with the recorder attached before the ad stack starts, so every slot is timed from its request to its render.

## What the demo page plants

`npm run demo` serves two pages built on a fake ad stack (stand-ins for `googletag`, `pbjs` and a TCF CMP; no real ad server is called).

| Planted on <http://localhost:4173>                                                           | Finding                                                                              |
| -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| Leaderboard with no reserved height                                                          | `slot-layout-shift`, `high-cls`                                                      |
| A slot whose ad request leaves before the auction ends                                       | `ad-request-before-auction-end`                                                      |
| A slot that comes back empty                                                                 | `slot-empty`, `no-bids`                                                              |
| A slot that renders 2.9 s after its request                                                  | `slow-render`                                                                        |
| A slot defined with no div on the page                                                       | `slot-div-missing`, `slot-not-requested`                                             |
| A bidder that times out on every ad unit                                                     | `bidder-timeout`                                                                     |
| A bid under the price floor                                                                  | `bid-rejected`                                                                       |
| A bid that wins in Prebid but loses in the ad server                                         | shown as "lost in ad server"                                                         |
| A creative the browser removes as a heavy ad                                                 | `heavy-ad-removed`                                                                   |
| Consent without Purposes 3 and 4, an old TCF policy version, a bidder with no vendor consent | `tcf-no-personalisation`, `tcf-old-version`, `npa-request`, `prebid-bidders-blocked` |

<http://localhost:4173/healthy.html> is the same site done right, and reports no errors.

## Command line

The CLI turns a saved snapshot into the same report, offline. Use it to attach a report to a ticket later, or to post-process snapshots.

```bash
node dist/cli.js report snapshot.json          # snapshot.json is what "Copy JSON" gave you
node dist/cli.js report snapshot.json --json
node dist/cli.js demo                          # built-in synthetic data: broken (default) or healthy
node dist/cli.js demo broken --snapshot        # print the synthetic snapshot itself
```

Exit code: 0 when the report has no errors, 1 when it has, 2 for a usage or input problem.

The analysis is also a small library with no browser dependencies:

```js
import { analyze, toMarkdown, demoSnapshot } from "./dist/index.js";

const snapshot = demoSnapshot("broken");
const report = analyze(snapshot);
console.log(report.verdict);
console.log(toMarkdown(report, snapshot));
```

There is no Python package and no MCP tool for this project: its data only exists inside a browser tab. The JSON snapshot is the hand-off point to other tools.

## Privacy and permissions

- **Permissions:** `activeTab`, `scripting`, `sidePanel`. No host permissions: the extension can read a tab only after you click its icon on that tab.
- **Network:** none. Nothing is sent anywhere. There is no remote code.
- **Read-only:** it reads `googletag`, `pbjs`, the consent APIs and performance entries. It never changes slots, targeting, consent or storage.
- **Left out of reports:** the URL's query string, the TC and GPP strings themselves, and the values of key-values that look like user identifiers (`ppid`, `email`, `user_id` and similar show as `[hidden]`).

A report still names the page, its ad units, line items, bidders and prices. Check it before you share it outside your team. See [SECURITY.md](SECURITY.md).

## Development

```bash
npm run typecheck
npm run lint
npm test               # unit tests (vitest + happy-dom), no browser
npm run coverage
npm run e2e            # opt-in: the real extension in Playwright's Chromium (npx playwright install chromium)
npm run e2e:real       # opt-in, needs the internet: known answers on real GPT, Prebid.js and IAB consent code
npm run e2e:toolbar    # the real toolbar click on the extension as shipped (Puppeteer; CI runs it)
npm run package        # zips dist/extension
```

## Limitations

- **Chrome only**, version 120 or newer. Other Chromium browsers that have the side panel API may work but are not tested. There is no Firefox or Safari build, and no bookmarklet (many sites block bookmarklets with their content security policy).
- **GPT and Prebid.js only.** Other header bidding wrappers and ad servers are not read. Video players (IMA) are out of scope; use [vast-inspector](https://github.com/mzayeem17/openads/tree/main/packages/vast-inspector) for video tags.
- **Top frame only.** Ads set up inside an iframe on the page are not read.
- **Cross-origin creatives (SafeFrame) cannot be weighed.** Heavy-ad checks rely on friendly iframes, long tasks and the removals the browser or Prebid reports.
- **The Better Ads check is an estimate, not a certification.** It counts GPT slots loaded so far, inside the page's `article` or `main` element. It cannot see a video inside a cross-origin iframe, or tell an ad from the site's own video player; it then says "check by hand". Scroll through the page before you read it, so lazy slots are counted.
- **Line item and creative IDs** are what GPT exposes. For AdX and Open Bidding backfill they are empty.
- **Consent** is read from the CMP's API, not by decoding the TC string. The mapping to personalised, non-personalised or limited demand follows Google's published rules for vendor 755; it does not check publisher restrictions or each bidder's own vendor consent (only what Prebid reports as blocked).
- **Layout shift attribution is a heuristic.** A shift is blamed on a slot when the slot's own element moved, or content after it moved right after it rendered, or moved by about the slot's height with no space reserved.
- **A tab in the background records no layout shifts**, because the browser does not paint it.
- **Opened after page load,** the panel knows what Prebid still holds in `getEvents()` and what the browser buffered. Use Record from page load for a complete picture.
- **The fix lines are starting points**, not a diagnosis of your ad server setup. The panel cannot see line item priorities or targeting.

## Feedback

If a page is read wrongly or something you need is missing, please [open an issue](https://github.com/mzayeem17/openads/issues). A star helps other ad ops teams find the project.

## License

MIT. OpenAds by Zayeem.
