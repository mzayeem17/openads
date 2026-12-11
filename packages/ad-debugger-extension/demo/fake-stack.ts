/**
 * A fake ad stack for the demo page and the tests: stand-ins for googletag, pbjs and a TCF CMP that
 * replay a scenario from src/core/demo.ts. Nothing here talks to a real ad server; the "ad request"
 * goes to the local demo server so it shows up in the browser's resource timing like a real one.
 */

import { VERSIONS, type DemoBid, type DemoScenario, type DemoSlot } from "../src/core/demo.js";

/* eslint-disable @typescript-eslint/no-explicit-any -- these objects imitate untyped page globals */
type Any = any;
type Listener = (event: Any) => void;

export interface FakeOptions {
  /** Send the fake ad request to the local server (off in unit tests). */
  network?: boolean;
  /** Draw creatives into the slot divs. */
  draw?: boolean;
}

const size = (s: string): [number, number] => {
  const [w, h] = s.split("x").map(Number);
  return [w ?? 0, h ?? 0];
};

export function installFakeStack(
  win: Window & Record<string, Any>,
  sc: DemoScenario,
  opts: FakeOptions = {},
): void {
  const doc = win.document;
  const origin = win.performance.timeOrigin;
  const at = (ms: number, fn: () => void) => win.setTimeout(fn, ms);

  // --- TCF CMP ---------------------------------------------------------------------------------
  const flags = (list: number[]) => Object.fromEntries(list.map((n) => [n, true]));
  const vendors: Record<number, boolean> = {};
  for (
    let i = 1;
    Object.keys(vendors).length < sc.tcf.vendorsConsented - (sc.tcf.googleConsent ? 1 : 0);
    i++
  ) {
    if (i !== 755) vendors[i] = true;
  }
  if (sc.tcf.googleConsent) vendors[755] = true;
  const tcData = {
    tcString: sc.tcf.hasTcString ? "DEMO-NOT-A-REAL-TC-STRING" : "",
    tcfPolicyVersion: sc.tcf.tcfPolicyVersion,
    cmpId: sc.tcf.cmpId,
    cmpStatus: sc.tcf.cmpStatus,
    eventStatus: sc.tcf.eventStatus,
    gdprApplies: sc.tcf.gdprApplies,
    listenerId: 1,
    purpose: {
      consents: flags(sc.tcf.purposeConsents),
      legitimateInterests: flags(sc.tcf.purposeLegitimateInterests),
    },
    vendor: { consents: vendors, legitimateInterests: sc.tcf.googleLegitimateInterest ? { 755: true } : {} },
    ...(sc.tcf.hasAdditionalConsent ? { addtlConsent: "1~" } : {}),
  };
  win.__tcfapi = (command: string, _version: number, callback: (data: Any, ok: boolean) => void) => {
    if (command === "addEventListener") callback(tcData, true);
    else if (command === "removeEventListener") callback(true, true);
    else if (command === "ping")
      callback({ gdprApplies: tcData.gdprApplies, cmpLoaded: true, cmpStatus: "loaded" }, true);
    else callback(null, false);
  };

  // --- Google Publisher Tag --------------------------------------------------------------------
  const listeners: Record<string, Listener[]> = {};
  const info = new Map<string, Any>();
  const slots = sc.slots.map((d) => ({
    getSlotElementId: () => d.id,
    getAdUnitPath: () => d.path,
    getSizes: () => d.sizes.map(size).map(([w, h]) => ({ getWidth: () => w, getHeight: () => h })),
    getConfig: (key: string) => (key === "targeting" ? { targeting: d.kv } : {}),
    getResponseInformation: () => info.get(d.id) ?? null,
  }));
  const slotOf = (d: DemoSlot) => slots[sc.slots.indexOf(d)];
  const emit = (name: string, d: DemoSlot, extra: Record<string, unknown> = {}) => {
    for (const fn of listeners[name] ?? []) fn({ slot: slotOf(d), serviceName: "publisher_ads", ...extra });
  };
  const pubads = {
    getSlots: () => slots,
    addEventListener: (name: string, fn: Listener) => (listeners[name] ??= []).push(fn),
  };
  win.googletag = {
    apiReady: true,
    pubadsReady: true,
    cmd: { push: (fn: () => void) => fn() },
    pubads: () => pubads,
    getVersion: () => VERSIONS.gpt,
    getConfig: (key: string) => (key === "targeting" ? { targeting: sc.pageKv } : {}),
  };

  const requested = sc.slots.filter((d) => d.served);
  for (const start of new Set(requested.map((d) => d.requestedAt))) {
    const batch = requested.filter((d) => d.requestedAt === start);
    at(start, () => {
      for (const d of batch) emit("slotRequested", d);
      if (!opts.network) return;
      const q = new URLSearchParams({
        gdfp_req: "1",
        prev_iu_szs: batch.map((d) => d.sizes.join("|")).join(","),
        gdpr: sc.tcf.gdprApplies ? "1" : "0",
        gdpr_consent: "DEMO-NOT-A-REAL-TC-STRING",
      });
      if (sc.request.npa) q.set("npa", "1");
      if (sc.request.ltd) q.set("ltd", "1");
      void win.fetch(`/gampad/ads?${q.toString()}`).catch(() => undefined);
    });
  }
  for (const d of requested) {
    const s = d.served;
    if (!s) continue;
    at(d.renderedAt - 40, () => emit("slotResponseReceived", d));
    at(d.renderedAt, () => {
      const el = doc.getElementById(d.id);
      el?.setAttribute("data-google-query-id", `demo-${d.id}`);
      const ids = {
        lineItemId: s.backfill ? null : (s.lineItemId ?? null),
        creativeId: s.backfill ? null : (s.creativeId ?? null),
        sourceAgnosticLineItemId: s.lineItemId ?? null,
        sourceAgnosticCreativeId: s.creativeId ?? null,
        advertiserId: s.lineItemId ? 5100000000 + (s.lineItemId % 1000) : null,
        campaignId: s.lineItemId ? 3300000000 + (s.lineItemId % 1000) : null,
        creativeTemplateId: null,
      };
      if (!s.empty) info.set(d.id, { ...ids, isBackfill: s.backfill === true });
      if (!s.empty && el && opts.draw !== false) draw(doc, el, d, s.size ?? "300x250", "Demo creative");
      emit("slotRenderEnded", d, {
        isEmpty: s.empty,
        size: s.empty ? null : size(s.size ?? "0x0"),
        isBackfill: s.backfill === true,
        companyIds: null,
        yieldGroupIds: null,
        ...(s.empty ? {} : ids),
      });
    });
    if (!s.empty) at(d.renderedAt + 180, () => emit("slotOnload", d));
  }

  // --- Prebid.js -------------------------------------------------------------------------------
  const events: { eventType: string; args: Any }[] = [];
  const log = (ms: number, eventType: string, args: Any) => at(ms, () => events.push({ eventType, args }));
  const a = sc.auction;
  const auctionId = a.id;
  const codes = [...new Set(sc.bids.map((b) => b.unit))];
  const bidsOf = (code: string) => sc.bids.filter((b) => b.unit === code);
  win._pbjsGlobals = ["pbjs"];
  win.pbjs = {
    version: VERSIONS.prebid,
    getEvents: () => [...events],
    getConfig: () => ({
      bidderTimeout: a.timeout,
      priceGranularity: "dense",
      consentManagement: { gdpr: { cmpApi: "iab" } },
      ...(sc.bids.some((b) => b.status === "rejected")
        ? { floors: { enforcement: { enforceJS: true } } }
        : {}),
    }),
  };
  log(a.start, "auctionInit", {
    auctionId,
    timestamp: origin + a.start,
    timeout: a.timeout,
    adUnits: codes.map((code) => ({ code, bids: bidsOf(code).map((b) => ({ bidder: b.bidder })) })),
  });
  for (const bidder of new Set(sc.bids.map((b) => b.bidder))) {
    log(a.start + 5, "bidRequested", {
      auctionId,
      bidderCode: bidder,
      bids: sc.bids.filter((b) => b.bidder === bidder).map((b) => ({ adUnitCode: b.unit, bidder })),
    });
  }
  if (sc.biddersBlocked.length) {
    log(a.start + 2, "tcf2Enforcement", {
      biddersBlocked: sc.biddersBlocked,
      storageBlocked: [],
      analyticsBlocked: [],
    });
  }
  const response = (b: DemoBid) => ({
    auctionId,
    adUnitCode: b.unit,
    bidderCode: b.bidder,
    cpm: b.cpm,
    currency: "USD",
    size: b.size,
    timeToRespond: b.ms,
    dealId: b.dealId,
    mediaType: "banner",
    meta: { advertiserDomains: ["fabrikam-shoes.example"] },
  });
  for (const b of sc.bids) {
    if (b.status === "bid") log(a.start + (b.ms ?? 300), "bidResponse", response(b));
    if (b.status === "no-bid")
      log(a.start + 220, "noBid", { auctionId, adUnitCode: b.unit, bidder: b.bidder });
    if (b.status === "rejected") {
      log(a.start + 260, "bidRejected", {
        auctionId,
        adUnitCode: b.unit,
        bidderCode: b.bidder,
        cpm: b.cpm,
        currency: "USD",
        rejectionReason: b.reason,
      });
    }
  }
  const late = sc.bids.filter((b) => b.status === "timeout");
  if (late.length) {
    log(
      a.end - 1,
      "bidTimeout",
      late.map((b) => ({ auctionId, adUnitCode: b.unit, bidder: b.bidder })),
    );
  }
  log(a.end, "auctionEnd", { auctionId, auctionEnd: origin + a.end });
  const targeting: Record<string, Record<string, string>> = {};
  for (const code of codes) {
    const kv = sc.slots.find((d) => d.id === code)?.kv ?? {};
    const hb = Object.entries(kv).filter(([k]) => k.startsWith("hb_"));
    if (hb.length) targeting[code] = Object.fromEntries(hb.map(([k, v]) => [k, v.join(",")]));
  }
  log(a.end + 5, "setTargeting", targeting);
  for (const b of sc.bids.filter((x) => x.won)) {
    const d = sc.slots.find((x) => x.id === b.unit);
    if (d) log(d.renderedAt + 20, "bidWon", response(b));
  }
  if (sc.heavyAd) {
    const heavy = sc.heavyAd;
    const d = sc.slots.find((x) => x.id === heavy.unit);
    const when = (d?.renderedAt ?? a.end) + 1500;
    log(when, "browserIntervention", {
      bid: { adUnitCode: heavy.unit, bidderCode: heavy.bidder },
      intervention: {
        id: "HeavyAdIntervention",
        message: "Ad was removed because its CPU usage exceeded the limit.",
      },
    });
    at(when, () => {
      const el = doc.getElementById(heavy.unit);
      if (el && d?.served?.size && opts.draw !== false)
        draw(doc, el, d, d.served.size, "Ad removed by the browser (heavy ad)");
    });
  }
}

/** Draw a placeholder creative in a same-origin iframe, the way GPT renders a friendly-iframe ad. */
function draw(doc: Document, el: HTMLElement, d: DemoSlot, dims: string, label: string): void {
  const [w, h] = size(dims);
  el.replaceChildren();
  const frame = doc.createElement("iframe");
  frame.id = `google_ads_iframe_${d.path}_0`;
  frame.title = "Demo advertisement";
  frame.width = String(w);
  frame.height = String(h);
  frame.style.border = "0";
  frame.style.display = "block";
  frame.style.margin = "0 auto";
  frame.srcdoc =
    `<body style="margin:0;display:grid;place-items:center;height:${h}px;font:14px system-ui;` +
    `background:repeating-linear-gradient(45deg,#e8eefc,#e8eefc 12px,#dbe5fb 12px,#dbe5fb 24px);color:#23408f">` +
    `<div style="text-align:center"><b>${label}</b><br>${dims} &middot; Fabrikam Shoes (fictional)</div></body>`;
  el.append(frame);
}
