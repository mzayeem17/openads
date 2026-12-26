# Research notes

Checked on 2026-12-07. These are the APIs and spec versions this tool is built against.

## Google Publisher Tag (GPT)

- Reference: https://developers.google.com/publisher-tag/reference
- `Slot.getTargeting`, `getTargetingKeys` and the service-level versions are deprecated. The collector reads `slot.getConfig("targeting")` and `googletag.getConfig("targeting")` first and falls back to the old getters.
- `Slot.getSizes` is no longer in the reference, so it is called defensively.
- `Slot.getResponseInformation()` returns `advertiserId`, `campaignId`, `creativeId`, `creativeTemplateId` and `lineItemId`. It is how line items are read when the panel opens after the page loaded.
- Events used: `slotRequested`, `slotResponseReceived`, `slotRenderEnded` (`isEmpty`, `isBackfill`, `size`, `lineItemId`, `creativeId`, `sourceAgnosticLineItemId`, `sourceAgnosticCreativeId`, `companyIds`, `yieldGroupIds`), `slotOnload`, `impressionViewable`.
- Ad request URL parameters read from resource timing (`/gampad/ads?`): `prev_iu_szs`, `sz`, `gdpr`, `gdpr_consent`, `gpp`, `npa`, `ltd`, `rdp`, `us_privacy`. These are not a documented API; they are what GPT sends today.

## Prebid.js

- Built against Prebid.js 11.x. Reference: https://docs.prebid.org/dev-docs/publisher-api-reference/getEvents.html
- `pbjs.getEvents()` gives the event history, so the auction can be rebuilt after the fact. Events used: `auctionInit`, `bidRequested`, `bidResponse`, `noBid`, `bidTimeout`, `bidRejected`, `bidderError`, `bidWon`, `auctionEnd`, `setTargeting`, `adRenderFailed`, `browserIntervention`, `tcf2Enforcement`.
- `window._pbjsGlobals` lists the Prebid instances on the page (the global is not always `pbjs`).
- `pbjs.getConfig()` for `bidderTimeout`, `priceGranularity`, `consentManagement`, `s2sConfig`, `floors`.

## Consent

- IAB TCF CMP API v2: https://github.com/InteractiveAdvertisingBureau/GDPR-Transparency-and-Consent-Framework. `getTCData` is deprecated since TCF 2.2; the collector uses `addEventListener` and removes its listener straight away.
- TCF 2.3 is mandatory for TC strings created since 1 March 2026. The check for an old version assumes `tcfPolicyVersion` 5 means TCF 2.3; the finding is marked as a judgement call.
- Google's requirements for vendor 755: https://support.google.com/admanager/answer/9805023. Personalised ads need consent for Purposes 1, 3 and 4 and consent or legitimate interest for 2, 7, 9 and 10. Non-personalised ads need consent for Purpose 1 and consent or legitimate interest for 2, 7, 9 and 10. Without Purpose 1 or with an invalid string, Google serves Limited Ads.
- IAB GPP CMP API 1.1: https://github.com/InteractiveAdvertisingBureau/Global-Privacy-Platform. The collector sends `ping` and reads `signalStatus`, `applicableSections` and the `*OptOut` fields of `parsedSections`. A GPP 1.0 CMP that answers synchronously is accepted too.
- US Privacy (`__uspapi`, `getUSPData`) is read when present. It is deprecated in favour of GPP.

## Page impact

- Cumulative Layout Shift: https://web.dev/articles/cls. CLS is the largest session window of shifts (gaps under 1 s, at most 5 s long); 0.1 or less is good, above 0.25 is poor. Entries come from the Layout Instability API (`layout-shift`, with `sources`).
- Chrome heavy ad intervention: https://developer.chrome.com/blog/heavy-ad-interventions. An ad is unloaded when it uses 4 MB of network data, 15 s of CPU in any 30 s window, or 60 s of CPU in total, before the user interacts with it. Removals reach the page through the Reporting API (`intervention` reports) and Prebid's `browserIntervention` event.
- Long Tasks API (`longtask` entries with container attribution) for main-thread time spent in ad iframes.

## Better Ads Standards

Read on 2026-12-26. Added in January 2026; the certification programme assesses them from 14 May 2026 at the earliest.

- Desktop density over 50 %: https://www.betterads.org/desktop-ad-density-over-50-percent. Ad heights in the main content divided by its height. Side rails count; headers, footers, navigation and ads below the content do not. Each sticky ad counts once.
- Desktop density over 30 % with a sticky video ad: https://www.betterads.org/desktop-ad-density-above-30-percent-sticky-video
- Mobile density over 30 % (2018): https://www.betterads.org/mobile-ad-density-higher-than-30/
- Mobile video ad that pops out and sticks: https://www.betterads.org/mobile-sticky-pop-out-video-ads. A snapshot cannot see the pop-out, so this is always "check by hand".
- Mobile sticky video ad with an inline ad of 300x600 or more: https://www.betterads.org/mobile-sticky-video-large-inline-ad

Our choices: mobile means a viewport under 768 px, and the main content is the only `article` (at least half as tall as `main`), else the only `main`.

## Chrome extension platform

- Manifest V3. Side panel: https://developer.chrome.com/docs/extensions/reference/api/sidePanel (Chrome 114+; `sidePanel.open` needs 116+). The manifest sets `minimum_chrome_version` to 120.
- `chrome.scripting.executeScript` with `world: "MAIN"` and `injectImmediately`: https://developer.chrome.com/docs/extensions/reference/api/scripting
- `activeTab`: https://developer.chrome.com/docs/extensions/develop/concepts/activeTab. Access to the tab is granted by the toolbar click and lasts until the tab navigates to another origin.

## Tooling

TypeScript 6.0, esbuild 0.28, vitest 5.1 with happy-dom 21, eslint 10 with typescript-eslint 8, prettier 3, Playwright 1.65 (opt-in end-to-end only).
