// Each case: a page (see real-stack.mjs) and the findings a person should get from it, written before the first
// run. `maybe` names findings that depend on what Google's server decides, not on the debugger.
const EU = "/6355419/Travel/Europe"; // Google's public sample ad units: these fill
const PARIS = `${EU}/France/Paris`;
const NONE = "/6355419/NoSuchUnit"; // and this never does

const slot = (id = "top", more = {}) => ({ id, path: EU, sizes: [300, 250], ...more });
const wide = (id = "top", more = {}) => slot(id, { sizes: [728, 90], style: "min-height:90px", ...more });
const empty = (id = "top", more = {}) => slot(id, { path: NONE, ...more });
const TCF = { consentManagement: { gdpr: { cmpApi: "iab", timeout: 500, defaultGdprScope: true } } };
const on = (event, code) =>
  `googletag.cmd.push(() => googletag.pubads().addEventListener("${event}", (e) => { ${code} }));`;
/** Runs code inside the ad's own iframe once it has rendered. */
const inAd = (code) =>
  on(
    "slotOnload",
    `const w = document.querySelector("#" + e.slot.getSlotElementId() + " iframe").contentWindow; ${code}`,
  );
const busy = (ms) =>
  `w.eval("setTimeout(() => { const t = performance.now(); while (performance.now() - t < ${ms}); }, 50)");`;
const ALL = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11];
const without = (...out) => ALL.filter((p) => !out.includes(p));

const FIRST = {
  // Google Publisher Tag
  "clean-one-slot": { slots: [slot()], status: { top: "filled" } },
  "clean-three-slots": { slots: [slot("a"), slot("b"), wide("c")], status: { a: "filled", b: "filled", c: "filled" } },
  "clean-one-by-one-two-slots": { slots: [slot("a"), slot("b")], gpt: { single: false } },
  "clean-page-key-values": { slots: [slot("top", { kv: { pos: ["1"] } })], gpt: { kv: { section: ["news"] } } },
  "clean-refreshed": { slots: [slot()], gpt: { then: "setTimeout(() => googletag.pubads().refresh(), 1500);" } },
  "clean-read-late": { slots: [slot()], late: true, status: { top: "filled" } },
  "clean-initial-load-off": { slots: [slot()], gpt: { noInitialLoad: true, then: "googletag.pubads().refresh();" } },
  "empty-slot": { slots: [empty()], find: "slot-empty", status: { top: "empty" } },
  "empty-read-late": { slots: [empty()], late: true, find: "slot-empty", status: { top: "empty" } },
  "one-of-two-empty": { slots: [slot("a"), empty("b")], find: "slot-empty", status: { a: "filled", b: "empty" } },
  "div-missing": { slots: [slot("a"), slot("b", { div: false })], find: "slot-div-missing", maybe: "slot-not-requested slot-empty" },
  "never-displayed": { slots: [slot("a"), slot("b", { display: false })], gpt: { single: false }, find: "slot-not-requested", status: { a: "filled", b: "not requested" } },
  "refresh-forgotten": { slots: [slot()], gpt: { noInitialLoad: true }, find: "slot-not-requested" },
  "hidden-by-display": { slots: [slot("top")], script: "document.head.insertAdjacentHTML('beforeend', '<style>#top{display:none!important}</style>');", find: "slot-hidden" },
  "hidden-by-visibility": { slots: [slot("top", { style: "min-height:250px;visibility:hidden" })], find: "slot-hidden" },
  "hidden-by-opacity": { slots: [slot("top", { style: "min-height:250px;opacity:0" })], find: "slot-hidden" },
  "hidden-by-height": { slots: [slot("top", { style: "height:0;overflow:hidden" })], find: "slot-hidden" },
  "no-slots-defined": { slots: [], find: "no-slots" },
  "no-ads-at-all": { gpt: { off: true } },
  "three-requests": { slots: [slot("a"), slot("b"), slot("c")], gpt: { single: false }, find: "no-single-request" },
  "late-start": { slots: [slot()], gpt: { wait: 4500 }, settle: 6500, find: "late-first-request" },
  "slow-ad-server": { slots: [slot()], ads: 3000, settle: 5500, find: "slow-render" },
  "ad-request-blocked": { slots: [slot()], ads: "abort", find: "slot-no-response" },
  // page impact
  "no-space-reserved": { slots: [slot("top", { style: "" })], find: "high-cls slot-layout-shift" },
  "no-space-reserved-read-late": { slots: [slot("top", { style: "" })], late: true, find: "high-cls slot-layout-shift" },
  "shift-not-from-ads": { slots: [slot()], script: "setTimeout(() => { const d = document.createElement('div'); d.style.height = '300px'; document.body.prepend(d); }, 2500);", find: "high-cls" },
  "clean-space-below": { slots: [slot("top", { style: "min-height:260px" })] },
  "heavy-ad": { slots: [slot()], script: inAd("w.fetch(top.location.origin + '/bytes-5000000');"), find: "heavy-ad-network" },
  "clean-two-megabytes": { slots: [slot()], script: inAd("w.fetch(top.location.origin + '/bytes-2000000');") },
  "busy-ad": { slots: [slot()], script: inAd(busy(1500)), find: "ad-long-tasks" },
  "clean-busy-page": { slots: [slot()], script: "setTimeout(() => { const t = performance.now(); while (performance.now() - t < 1500); }, 2500);" },
  // Prebid
  "clean-header-bidding": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2 }, tailspin: { cpm: 1 } } }, outcome: { top: "lost in ad server" } },
  "clean-prebid-won": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2 }, tailspin: {} }, win: true }, outcome: { top: "rendered" } },
  "clean-deal": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2, deal: "D-1" } } } },
  "clean-two-units": { slots: [slot("a"), slot("b")], hb: { bids: { brightpath: { cpm: 2 }, tailspin: { cpm: 3, only: ["a"] } } } },
  "clean-other-global": { slots: [slot()], hb: { global: "acmePbjs", bids: { brightpath: { cpm: 2 } } } },
  "clean-header-bidding-read-late": { slots: [slot()], late: true, hb: { bids: { brightpath: { cpm: 2 } } } },
  "bidder-times-out": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2 }, tailspin: { cpm: 9, delay: 2500 } } }, find: "bidder-timeout" },
  "everyone-times-out": { slots: [slot()], hb: { bids: { tailspin: { cpm: 9, delay: 2500 } } }, find: "bidder-timeout no-bids", outcome: { top: "no bids" } },
  "nobody-bids": { slots: [slot()], hb: { bids: { brightpath: {}, tailspin: {} } }, find: "no-bids" },
  "bidder-fails": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2 }, tailspin: { cpm: 3, status: 500 } } }, find: "bidder-error" },
  "bid-under-floor": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2 }, tailspin: { cpm: 0.5 } }, floor: 1 }, find: "bid-rejected" },
  "targeting-forgotten": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2 } }, forgetTargeting: true }, find: "targeting-not-set", outcome: { top: "not sent" } },
  "ads-do-not-wait": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2, delay: 1500 } }, timeout: 2500, race: true }, find: "ad-request-before-auction-end" },
  "unit-matches-no-slot": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2 } }, units: ["top", "sidebar"] }, find: "unit-without-slot", maybe: "targeting-not-set" },
  "prebid-idle": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2 } }, idle: true }, find: "no-auction" },
  "timeout-very-short": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2 } }, timeout: 300 }, find: "timeout-low" },
  "timeout-very-long": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2 } }, timeout: 5000 }, find: "timeout-high" },
  "render-of-missing-ad": { slots: [slot()], hb: { bids: { brightpath: { cpm: 2 } }, win: "missing" }, find: "render-failed" },
  "bid-but-slot-empty": { slots: [empty()], hb: { bids: { brightpath: { cpm: 2 } } }, find: "slot-empty", outcome: { top: "sent to ad server" } },
  // consent
  "clean-full-consent": { slots: [slot()], cmp: {}, demand: "personalised" },
  "clean-gdpr-does-not-apply": { slots: [slot()], cmp: { applies: false }, demand: "personalised" },
  "clean-consent-with-prebid": { slots: [slot()], cmp: {}, hb: { bids: { brightpath: { cpm: 2 }, tailspin: { cpm: 1 } }, config: TCF }, demand: "personalised" },
  "no-answer-yet": { slots: [slot()], cmp: { answered: false }, find: "tcf-not-ready", maybe: "slot-empty slot-not-requested" },
  "all-refused": { slots: [slot()], cmp: { purposes: [], li: [], vendors: [] }, find: "tcf-no-purpose-1", maybe: "slot-empty", demand: "limited" },
  "google-refused": { slots: [slot()], cmp: { vendors: [1, 10] }, find: "tcf-google-not-consented", maybe: "slot-empty", demand: "limited" },
  "basic-purpose-missing": { slots: [slot()], cmp: { purposes: without(7), li: [2, 9, 10] }, find: "tcf-basic-purposes-missing", maybe: "slot-empty", demand: "limited" },
  "not-personalised": { slots: [slot()], cmp: { purposes: without(3, 4) }, find: "tcf-no-personalisation", maybe: "npa-request slot-empty", demand: "non-personalised" },
  "old-consent-version": { slots: [slot()], cmp: { policy: 4 }, find: "tcf-old-version", maybe: "slot-empty" },
  "silent-cmp": { slots: [slot()], cmp: "silent", find: "cmp-no-answer", maybe: "slot-not-requested slot-empty" },
  "prebid-not-told-of-consent": { slots: [slot()], cmp: {}, hb: { bids: { brightpath: { cpm: 2 } } }, find: "prebid-no-consent-module" },
  "bidder-not-in-cmp": { slots: [slot()], cmp: { vendors: [1, 755] }, hb: { bids: { brightpath: { cpm: 2 }, tailspin: { cpm: 1 } }, config: TCF }, find: "prebid-bidders-blocked" },
  "sale-opt-out": { slots: [slot()], gpp: { sections: { usnat: { SaleOptOut: 1 } } }, find: "gpp-opt-out", demand: "non-personalised" },
  "clean-gpp": { slots: [slot()], gpp: { sections: { usnat: { SaleOptOut: 2, SharingOptOut: 2, TargetedAdvertisingOptOut: 2 } } }, demand: "personalised" },
  "gpp-still-loading": { slots: [slot()], gpp: { ready: false }, find: "gpp-not-ready", maybe: "slot-not-requested" },
  "browser-privacy-signal": { slots: [slot()], gpp: { sections: { usnat: { SaleOptOut: 2, Gpc: true, GpcSegmentIncluded: true } } }, find: "gpp-opt-out", demand: "non-personalised" },
  "npa-set-by-page": { slots: [slot()], gpt: { privacy: { nonPersonalizedAds: true } }, find: "npa-request", demand: "non-personalised" },
  "rdp-set-by-page": { slots: [slot()], gpt: { privacy: { restrictDataProcessing: true } }, find: "rdp-request", demand: "non-personalised" },
  "us-privacy-opt-out": { slots: [slot("a")], script: "window.__uspapi = (c, v, cb) => cb({ uspString: '1YYN' }, true);", find: "us-privacy-opt-out", demand: "non-personalised" },
  "limited-ads": { slots: [slot()], gpt: { limited: true, privacy: { limitedAds: true } }, find: "limited-ads-request", maybe: "slot-empty", demand: "limited" },
}; // prettier-ignore

const HELD_BACK = {
  // Google Publisher Tag
  "held-clean-paris": { slots: [slot("ad-1", { path: PARIS })], status: { "ad-1": "filled" } },
  "held-clean-multi-size": { slots: [slot("m", { sizes: [[300, 250], [728, 90]] })], status: { m: "filled" } },
  "held-clean-wide": { slots: [wide("lead")] },
  "held-clean-below-fold": { slots: [slot("low", { style: "min-height:250px;margin-top:1500px" })] },
  "held-clean-inside-hidden-overflow": { slots: [slot("box", { style: "height:250px;overflow:hidden" })] },
  "held-clean-half-opacity": { slots: [slot("dim", { style: "min-height:250px;opacity:.6" })] },
  "held-clean-slot-destroyed": { slots: [slot("a"), slot("b")], gpt: { then: "setTimeout(() => googletag.destroySlots([googletag.pubads().getSlots()[1]]), 2000);" }, status: { a: "filled" } },
  "held-clean-added-later": { slots: [slot("a")], gpt: { then: `setTimeout(() => { const d = document.createElement("div"); d.id = "z"; d.style.minHeight = "250px"; document.body.append(d); googletag.defineSlot("${EU}", [300, 250], "z").addService(googletag.pubads()); googletag.display("z"); }, 1500);` }, status: { a: "filled", z: "filled" } },
  "held-clean-refresh-one": { slots: [slot("a"), slot("b")], gpt: { then: "setTimeout(() => googletag.pubads().refresh([googletag.pubads().getSlots()[0]]), 1500);" } },
  "held-empty-after-refresh": { slots: [empty("e")], gpt: { then: "setTimeout(() => googletag.pubads().refresh(), 1200);" }, find: "slot-empty" },
  "held-two-empty": { slots: [empty("a"), empty("b", { path: `${NONE}/2` })], find: "slot-empty", status: { a: "empty", b: "empty" } },
  "held-wrong-size": { slots: [slot("s", { sizes: [123, 456] })], find: "slot-empty" },
  "held-div-removed": { slots: [slot("a"), slot("b")], script: "setTimeout(() => document.getElementById('b').remove(), 2500);", find: "high-cls slot-div-missing" },
  "held-display-forgotten-everywhere": { slots: [slot("a", { display: false }), slot("b", { display: false })], find: "slot-not-requested", status: { a: "not requested", b: "not requested" } },
  "held-clean-not-displayed-read-late": { slots: [slot("a"), slot("b", { display: false })], gpt: { single: false }, late: true, status: { a: "filled", b: "not requested" } },
  "held-parent-hidden": { slots: [slot("a")], script: "document.getElementById('a').outerHTML = '<div style=\"display:none\">' + document.getElementById('a').outerHTML + '</div>';", find: "slot-hidden" },
  "held-parent-transparent": { slots: [slot("a")], script: "document.getElementById('a').outerHTML = '<div style=\"opacity:0\">' + document.getElementById('a').outerHTML + '</div>';", find: "slot-hidden" },
  "held-hidden-after-render": { slots: [slot("a")], script: on("slotOnload", "document.getElementById('a').style.display = 'none';"), find: "slot-hidden", maybe: "high-cls slot-layout-shift" },
  "held-gpt-blocked": { slots: [slot("a")], block: "gpt.js", hb: undefined, find: "no-gpt" },
  "held-four-requests": { slots: [slot("a"), slot("b"), slot("c"), wide("d")], gpt: { single: false }, find: "no-single-request" },
  "held-very-late-start": { slots: [slot("a")], gpt: { wait: 5500 }, settle: 7500, find: "late-first-request" },
  "held-ad-server-hangs": { slots: [slot("a")], ads: 60000, find: "slot-no-response" },
  "held-clean-one-second-ad-server": { slots: [slot("a")], ads: 1000 },
  "held-blocked-two-slots": { slots: [slot("a"), wide("b")], ads: "abort", find: "slot-no-response" },
  // page impact
  "held-wide-no-space": { slots: [wide("lead", { style: "" })], find: "slot-layout-shift", maybe: "high-cls" },
  "held-too-little-space": { slots: [slot("a", { style: "min-height:50px" })], find: "high-cls slot-layout-shift" },
  "held-clean-shift-out-of-view": { slots: [slot("a", { style: "margin-top:2000px" })] },
  "held-clean-page-shift-small": { slots: [slot("a")], script: "setTimeout(() => { const d = document.createElement('div'); d.style.height = '20px'; document.body.prepend(d); }, 2500);" },
  "held-heavy-in-parts": { slots: [slot("a")], script: inAd("for (let i = 0; i < 5; i++) w.fetch(top.location.origin + '/bytes-1000000?' + i);"), find: "heavy-ad-network" },
  "held-heavy-one-of-two": { slots: [slot("a"), slot("b")], script: inAd("if (e.slot.getSlotElementId() === 'b') w.fetch(top.location.origin + '/bytes-6000000');"), find: "heavy-ad-network" },
  "held-clean-heavy-page-not-ad": { slots: [slot("a")], script: "fetch('/bytes-6000000');" },
  "held-busy-in-parts": { slots: [slot("a")], script: inAd(busy(700) + busy(700)), find: "ad-long-tasks" },
  "held-clean-ad-half-second": { slots: [slot("a")], script: inAd(busy(500)) },
  // Prebid
  "held-clean-three-bidders": { slots: [slot("a")], hb: { bids: { brightpath: { cpm: 1 }, tailspin: { cpm: 4 }, northwind: { cpm: 2 } } } },
  "held-clean-no-bid-from-one": { slots: [slot("a")], hb: { bids: { brightpath: { cpm: 1 }, tailspin: {} } } },
  "held-clean-floor-passed": { slots: [slot("a")], hb: { bids: { brightpath: { cpm: 1.5 } }, floor: 1 } },
  "held-clean-unit-by-path": { slots: [slot("a")], hb: { bids: { brightpath: { cpm: 2 } }, units: [EU] } },
  "held-clean-lower-bid-renders": { slots: [slot("a")], hb: { bids: { brightpath: { cpm: 1 } }, win: true }, outcome: { a: "rendered" } },
  "held-clean-slow-but-in-time": { slots: [slot("a")], hb: { bids: { brightpath: { cpm: 2, delay: 700 } }, timeout: 1500 } },
  "held-clean-slot-then-prebid-refresh": { slots: [slot("a")], hb: { bids: { brightpath: { cpm: 2 } } }, gpt: { then: "setTimeout(() => googletag.pubads().refresh(), 2000);" } },
  "held-timeouts-in-two-units": { slots: [slot("a"), slot("b")], hb: { bids: { brightpath: { cpm: 2 }, tailspin: { cpm: 5, delay: 2800 } } }, find: "bidder-timeout" },
  "held-one-unit-no-bids": { slots: [slot("a"), slot("b")], hb: { bids: { brightpath: { cpm: 2, only: ["a"] } } }, find: "no-bids", outcome: { a: "lost in ad server", b: "no bids" } },
  "held-all-under-floor": { slots: [slot("a")], hb: { bids: { brightpath: { cpm: 0.4 }, tailspin: { cpm: 0.5 } }, floor: 2 }, find: "bid-rejected no-bids" },
  "held-bidder-404": { slots: [slot("a")], hb: { bids: { brightpath: { cpm: 2 }, tailspin: { cpm: 2, status: 404 } } }, find: "bidder-error" },
  "held-forgotten-two-units": { slots: [slot("a"), slot("b")], hb: { bids: { brightpath: { cpm: 2 } }, forgetTargeting: true }, find: "targeting-not-set", outcome: { a: "not sent", b: "not sent" } },
  "held-forgotten-and-empty": { slots: [empty("a")], hb: { bids: { brightpath: { cpm: 2 } }, forgetTargeting: true }, find: "slot-empty targeting-not-set" },
  "held-auction-starts-late": { slots: [slot("a")], hb: { bids: { brightpath: { cpm: 2 } }, race: true, wait: 2000 }, find: "ad-request-before-auction-end" },
  "held-other-global-times-out": { slots: [slot("a")], hb: { global: "newsBids", bids: { tailspin: { cpm: 1, delay: 3000 }, brightpath: { cpm: 1 } } }, find: "bidder-timeout" },
  "held-render-missing-two": { slots: [slot("a"), slot("b")], hb: { bids: { brightpath: { cpm: 2 } }, win: "missing" }, find: "render-failed" },
  "held-timeout-read-late": { slots: [slot("a")], late: true, hb: { bids: { brightpath: { cpm: 2 }, tailspin: { cpm: 9, delay: 2500 } } }, find: "bidder-timeout" },
  "held-floor-read-late": { slots: [slot("a")], late: true, hb: { bids: { brightpath: { cpm: 2 }, tailspin: { cpm: 0.1 } }, floor: 1 }, find: "bid-rejected" },
  // consent
  "held-clean-consent-read-late": { slots: [slot("a")], late: true, cmp: {}, demand: "personalised" },
  "held-clean-legitimate-interest": { slots: [slot("a")], cmp: { purposes: [1, 3, 4] }, demand: "personalised" },
  "held-clean-both-frameworks": { slots: [slot("a")], cmp: { applies: false }, gpp: { sections: { usnat: { SaleOptOut: 2 } } }, demand: "personalised" },
  "held-only-storage-refused": { slots: [slot("a")], cmp: { purposes: without(1) }, find: "tcf-no-purpose-1", maybe: "slot-empty", demand: "limited" },
  "held-two-basic-missing": { slots: [slot("a")], cmp: { purposes: without(9, 10), li: [2, 7] }, find: "tcf-basic-purposes-missing", maybe: "slot-empty", demand: "limited" },
  "held-one-personal-purpose": { slots: [slot("a")], cmp: { purposes: without(4) }, find: "tcf-no-personalisation", maybe: "npa-request slot-empty", demand: "non-personalised" },
  "held-old-version-and-refused": { slots: [slot("a")], cmp: { policy: 4, purposes: [], li: [] }, find: "tcf-no-purpose-1 tcf-old-version", maybe: "slot-empty", demand: "limited" },
  "held-prebid-blocked-everyone": { slots: [slot("a")], cmp: { vendors: [755] }, hb: { bids: { brightpath: { cpm: 2 }, tailspin: { cpm: 1 } }, config: TCF }, find: "prebid-bidders-blocked", maybe: "no-bids" },
  "held-sharing-opt-out": { slots: [slot("a")], gpp: { sections: { usnat: { SharingOptOut: 1 } } }, find: "gpp-opt-out", demand: "non-personalised" },
  "held-targeting-opt-out": { slots: [slot("a")], gpp: { sections: { usnat: { TargetedAdvertisingOptOut: 1 } } }, find: "gpp-opt-out", demand: "non-personalised" },
  "held-california-opt-out": { slots: [slot("a")], gpp: { sections: { usca: { SaleOptOut: 1 } }, applicable: [8] }, find: "gpp-opt-out", demand: "non-personalised" },
  "held-california-privacy-signal": { slots: [slot("a")], gpp: { sections: { usca: { SaleOptOut: 2, Gpc: true, GpcSegmentIncluded: true } }, applicable: [8] }, find: "gpp-opt-out", demand: "non-personalised" },
  "held-clean-us-privacy": { slots: [slot("a")], script: "window.__uspapi = (c, v, cb) => cb({ uspString: '1YNN' }, true);" },
  "held-npa-and-rdp": { slots: [slot("a")], gpt: { privacy: { nonPersonalizedAds: true, restrictDataProcessing: true } }, find: "npa-request rdp-request", demand: "non-personalised" },
}; // prettier-ignore

export const CASES = { ...FIRST, ...HELD_BACK };
