import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installFakeStack } from "../demo/fake-stack.js";
import { cumulativeLayoutShift, GLOBAL, install, snapshot, type Win } from "../src/collector/collect.js";
import { analyze } from "../src/core/analyze.js";
import { BROKEN, demoSnapshot, HEALTHY } from "../src/core/demo.js";

/* eslint-disable @typescript-eslint/no-explicit-any -- the tests fake untyped page globals */
const win = window as unknown as Win;
const PAGE_GLOBALS = [
  GLOBAL,
  "googletag",
  "pbjs",
  "_pbjsGlobals",
  "__tcfapi",
  "__gpp",
  "__uspapi",
  "apnPbjs",
];

function addDivs(ids: string[], style = ""): void {
  document.body.innerHTML =
    ids.map((id) => `<div id="${id}" style="${style}"></div>`).join("") + "<p id='story'>Story</p>";
}

function resources(
  entries: Partial<PerformanceResourceTiming>[],
  nav: Partial<PerformanceNavigationTiming> = {},
): void {
  vi.spyOn(win.performance, "getEntriesByType").mockImplementation((type: string) => {
    if (type === "resource") return entries as PerformanceEntryList;
    return type === "navigation" ? ([nav] as PerformanceEntryList) : [];
  });
}

const AD_REQUEST = (start: number, query: string): Partial<PerformanceResourceTiming> => ({
  name: `https://securepubads.g.doubleclick.net/gampad/ads?${query}`,
  startTime: start,
  duration: 180,
  transferSize: 2048,
});

beforeEach(() => {
  vi.useFakeTimers({
    toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date", "performance"],
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  for (const name of PAGE_GLOBALS) delete (win as any)[name];
  document.body.innerHTML = "";
});

/** Replays a scenario with the recorder installed first, as "Record from page load" does. */
async function replay(sc: typeof BROKEN, queryFor: (start: number) => string) {
  addDivs(sc.slots.filter((d) => d.divOnPage).map((d) => d.id));
  const rec = install(win);
  installFakeStack(win as any, sc, { draw: true });
  await vi.advanceTimersByTimeAsync(7000);
  const starts = [...new Set(sc.slots.filter((d) => d.served).map((d) => d.requestedAt))];
  resources(
    starts.map((t) => AD_REQUEST(t, queryFor(t))),
    { domContentLoadedEventEnd: 640, loadEventEnd: 2100 },
  );
  return snapshot(win, rec);
}

describe("collector on the demo page's fake ad stack", () => {
  it("reads slots, bids and consent, and reaches the same findings as the reference snapshot", async () => {
    const s = await replay(BROKEN, (t) =>
      t === 900
        ? "prev_iu_szs=300x250&gdpr=1&gdpr_consent=X&npa=1"
        : "prev_iu_szs=728x90|970x250,300x250|300x600,320x50|728x90&gdpr=1&gdpr_consent=X&npa=1",
    );
    expect(s.recordedFromLoad).toBe(true);
    expect(s.url).not.toContain("?");
    expect(s.gpt?.version).toBe("2026120101");
    expect(s.gpt?.pageTargeting.section).toEqual(["world"]);

    const top = s.gpt!.slots[0]!;
    expect(top).toMatchObject({
      elementId: "div-top-leaderboard",
      adUnitPath: "/21700000000/acme_news/world/top",
      sizes: ["728x90", "970x250"],
      refreshCount: 1,
    });
    expect(top.response).toMatchObject({
      isEmpty: false,
      lineItemId: 6100000001,
      creativeId: 138000000001,
      size: "970x250",
      isBackfill: false,
    });
    expect(top.timing).toMatchObject({
      requested: 1480,
      responseReceived: 1750,
      renderEnded: 1790,
      loaded: 1970,
    });
    expect(top.element).toMatchObject({ found: true, iframe: "friendly" });
    expect(s.gpt!.slots[2]!.response?.isEmpty).toBe(true);
    expect(s.gpt!.slots[3]!.response).toMatchObject({ isBackfill: true, lineItemId: null });
    expect(s.gpt!.slots[4]).toMatchObject({ response: null, timing: {}, element: { found: false } });
    expect(s.gpt!.adRequests).toEqual([
      expect.objectContaining({ start: 900, slots: 1, npa: true, gdpr: "1", hasConsentString: true }),
      expect.objectContaining({
        start: 1480,
        slots: 3,
        sizes: ["728x90|970x250", "300x250|300x600", "320x50|728x90"],
      }),
    ]);

    const p = s.prebid[0]!;
    expect(p).toMatchObject({
      global: "pbjs",
      version: "11.52.0",
      bidderTimeout: 1000,
      priceGranularity: "dense",
      consentManagement: ["gdpr"],
      floors: true,
    });
    expect(p.biddersBlockedByConsent).toEqual(["quietbox"]);
    expect(p.interventions).toEqual([
      { adUnitCode: "div-top-leaderboard", bidder: "brightpath", type: "HeavyAdIntervention" },
    ]);
    const a = p.auctions[0]!;
    expect(a).toMatchObject({ auctionId: "demo-auction-0001", start: 420, end: 1460, timeout: 1000 });
    const byUnit = Object.fromEntries(
      a.units.map((u) => [u.code, Object.fromEntries(u.bidders.map((b) => [b.bidder, b]))]),
    );
    expect(byUnit["div-top-leaderboard"]!.brightpath).toMatchObject({
      status: "bid",
      cpm: 2.1,
      currency: "USD",
      size: "970x250",
      timeToRespond: 310,
      won: true,
    });
    expect(byUnit["div-top-leaderboard"]!.harborview!.status).toBe("timeout");
    expect(byUnit["div-mpu-1"]!.brightpath!.dealId).toBe("ACME-PMP-42");
    expect(byUnit["div-mpu-2"]!.tidewater!.status).toBe("no-bid");
    expect(byUnit["div-sticky"]!.tidewater).toMatchObject({
      status: "rejected",
      cpm: 0.12,
      rejectionReason: "Bid price floor not met",
    });
    expect(a.units[0]!.targeting).toEqual({ hb_bidder: "brightpath", hb_pb: "2.10", hb_size: "970x250" });

    expect(s.consent.tcf).toMatchObject({
      gdprApplies: true,
      tcfPolicyVersion: 4,
      hasTcString: true,
      purposeConsents: [1, 2, 7, 9, 10],
      googleConsent: true,
      vendorsConsented: 31,
    });
    expect(JSON.stringify(s)).not.toContain("DEMO-NOT-A-REAL-TC-STRING");

    // happy-dom has no layout, so the findings that need real layout shifts and long tasks are out of reach here.
    const needsLayout = new Set(["high-cls", "slot-layout-shift", "ad-long-tasks", "slot-hidden"]);
    const got = new Set(
      analyze(s)
        .findings.map((f) => f.code)
        .filter((c) => !needsLayout.has(c)),
    );
    const want = new Set(
      analyze(demoSnapshot("broken"))
        .findings.map((f) => f.code)
        .filter((c) => !needsLayout.has(c)),
    );
    expect([...got].sort()).toEqual([...want].sort());
  });

  it("reads the healthy page as healthy", async () => {
    const s = await replay(HEALTHY, () => "prev_iu_szs=728x90,300x250&gdpr=1&gdpr_consent=X");
    const r = analyze(s);
    expect(r.findings.filter((f) => f.severity === "error")).toEqual([]);
    expect(r.units.map((u) => u.outcome)).toEqual(["rendered", "rendered"]);
    expect(r.summary.demand).toBe("personalised");
  });

  it("still reads the page when opened after everything happened", async () => {
    addDivs(BROKEN.slots.filter((d) => d.divOnPage).map((d) => d.id));
    installFakeStack(win as any, BROKEN, { draw: true });
    await vi.advanceTimersByTimeAsync(7000);
    resources([AD_REQUEST(900, "sz=300x250&gdpr=1")]);
    const rec = install(win);
    expect(install(win)).toBe(rec);
    const s = await rec.snapshot();
    expect(s.recordedFromLoad).toBe(false);
    expect(s.gpt!.slots.map((x) => x.response?.isEmpty ?? null)).toEqual([false, false, true, false, null]);
    expect(s.gpt!.slots[0]!.response?.lineItemId).toBe(6100000001);
    expect(s.gpt!.slots[0]!.timing).toEqual({});
    expect(s.gpt!.adRequests[0]).toMatchObject({ sizes: ["300x250"], slots: 1, hasConsentString: false });
    const r = analyze(s);
    expect(r.slots[0]?.renderMs).toBeNull();
    expect(r.notes.join(" ")).toMatch(/opened after the page loaded/);
  });
});

describe("collector on other pages", () => {
  it("returns an empty snapshot on a page with no ad stack", async () => {
    const s = await snapshot(win);
    expect(s).toMatchObject({
      gpt: null,
      prebid: [],
      consent: { tcf: null, gpp: null, usPrivacy: null, timedOut: [] },
    });
    expect(analyze(s).verdict).toMatch(/^No ad stack found/);
  });

  it("hooks GPT when it loads after the collector, and counts refreshes", async () => {
    addDivs(["div-a"]);
    const rec = install(win);
    const listeners: Record<string, (e: unknown) => void> = {};
    const slotA = {
      getSlotElementId: () => "div-a",
      getAdUnitPath: () => "/1/a",
      getSizes: () => [[300, 250], "fluid"],
      getTargetingKeys: () => ["pos"],
      getTargeting: () => ["top"],
    };
    await vi.advanceTimersByTimeAsync(200);
    expect(rec.gptHooked).toBe(false);
    win.googletag = {
      apiReady: true,
      cmd: [],
      pubads: () => ({
        getSlots: () => [slotA],
        addEventListener: (n: string, fn: (e: unknown) => void) => (listeners[n] = fn),
        getTargetingKeys: () => [],
      }),
      getVersion: () => 2026120101,
    };
    await vi.advanceTimersByTimeAsync(60);
    expect(rec.gptHooked).toBe(true);
    for (const fn of win.googletag.cmd) fn();
    for (let i = 0; i < 2; i++) {
      listeners.slotRequested!({ slot: slotA });
      listeners.slotResponseReceived!({ slot: slotA });
      listeners.slotRenderEnded!({
        slot: slotA,
        isEmpty: false,
        size: "fluid",
        lineItemId: 7,
        companyIds: [1, "x"],
        yieldGroupIds: [9],
      });
      listeners.slotOnload!({ slot: slotA });
      listeners.impressionViewable!({ slot: slotA });
    }
    listeners.slotRequested!({ slot: { getSlotElementId: () => "" } });
    const s = await snapshot(win, rec);
    expect(s.gpt?.version).toBe("2026120101");
    const got = s.gpt!.slots[0]!;
    expect(got).toMatchObject({ sizes: ["300x250", "fluid"], targeting: { pos: ["top"] }, refreshCount: 2 });
    expect(got.response).toMatchObject({ size: "fluid", lineItemId: 7, companyIds: [1], yieldGroupIds: [9] });
    expect(Object.keys(got.timing).sort()).toEqual([
      "loaded",
      "renderEnded",
      "requested",
      "responseReceived",
      "viewable",
    ]);
  });

  it("never throws on a hostile page", async () => {
    const boom = () => {
      throw new Error("boom");
    };
    win.googletag = {
      apiReady: true,
      cmd: { push: (fn: () => void) => fn() },
      pubads: () => ({
        getSlots: () => [
          {
            getSlotElementId: boom,
            getAdUnitPath: boom,
            getSizes: boom,
            getConfig: boom,
            getResponseInformation: boom,
          },
        ],
        addEventListener: boom,
      }),
      getVersion: boom,
      getConfig: boom,
    };
    win.pbjs = {
      getEvents: () => [
        { eventType: "bidResponse", args: null },
        { eventType: "auctionInit", args: { auctionId: 1, adUnits: [null] } },
        null,
      ],
      getConfig: boom,
      version: 11,
    };
    win.__tcfapi = boom;
    win.__gpp = boom;
    win.__uspapi = boom;
    const s = await snapshot(win);
    expect(s.gpt!.slots[0]).toMatchObject({ elementId: "", adUnitPath: "", sizes: [], targeting: {} });
    expect(s.prebid[0]).toMatchObject({ version: "11", bidderTimeout: null });
    expect(s.consent.timedOut).toEqual(["__tcfapi", "__gpp"]);
  });

  it("reads Prebid under another global name, with server-side bids, errors and render failures", async () => {
    win._pbjsGlobals = ["apnPbjs"];
    const origin = win.performance.timeOrigin;
    const id = "a1";
    win.apnPbjs = {
      version: "v11.0.0",
      getConfig: () => ({
        bidderTimeout: 800,
        priceGranularity: { buckets: [] },
        s2sConfig: [{ bidders: ["openlane"] }],
        consentManagement: { gdpr: {}, usp: {} },
      }),
      getEvents: () => [
        {
          eventType: "auctionInit",
          args: {
            auctionId: id,
            timestamp: origin + 100,
            timeout: 800,
            adUnits: [
              {
                code: "u1",
                bids: [{ bidder: "openlane" }, { bidder: "tidewater" }, { bidder: "harborview" }],
              },
            ],
          },
        },
        {
          eventType: "bidRequested",
          args: { auctionId: id, bidderCode: "openlane", src: "s2s", bids: [{ adUnitCode: "u1" }] },
        },
        {
          eventType: "bidResponse",
          args: {
            auctionId: id,
            adUnitCode: "u1",
            bidderCode: "openlane",
            cpm: 1,
            currency: "EUR",
            width: 300,
            height: 250,
            source: "s2s",
          },
        },
        {
          eventType: "bidResponse",
          args: {
            auctionId: id,
            adUnitCode: "u1",
            bidderCode: "openlane",
            cpm: 3,
            currency: "EUR",
            width: 300,
            height: 600,
          },
        },
        {
          eventType: "bidResponse",
          args: {
            auctionId: id,
            adUnitCode: "u1",
            bidderCode: "openlane",
            cpm: 2,
            currency: "EUR",
            width: 160,
            height: 600,
          },
        },
        {
          eventType: "bidderError",
          args: { bidderRequest: { auctionId: id, bidderCode: "tidewater", bids: [{ adUnitCode: "u1" }] } },
        },
        {
          eventType: "adRenderFailed",
          args: { bid: { adUnitCode: "u1", bidderCode: "openlane" }, reason: "exception", message: "boom" },
        },
        { eventType: "tcf2Enforcement", args: { storageBlocked: ["sharedId", "sharedId"] } },
        { eventType: "auctionEnd", args: { auctionId: id } },
        { eventType: "setTargeting", args: { u1: { hb_pb: ["3.00"] }, other: { hb_pb: "1" }, bad: null } },
        { eventType: "somethingElse", args: {} },
      ],
    };
    const p = (await snapshot(win)).prebid[0]!;
    expect(p).toMatchObject({
      global: "apnPbjs",
      priceGranularity: "custom",
      s2sBidders: ["openlane"],
      consentManagement: ["gdpr", "usp"],
      storageBlockedByConsent: ["sharedId"],
    });
    expect(p.renderFailures).toEqual([
      { adUnitCode: "u1", bidder: "openlane", reason: "exception", message: "boom" },
    ]);
    const b = Object.fromEntries(p.auctions[0]!.units[0]!.bidders.map((x) => [x.bidder, x]));
    expect(b.openlane).toMatchObject({ status: "bid", cpm: 3, size: "300x600", source: "s2s" });
    expect(b.tidewater!.status).toBe("error");
    expect(b.harborview!.status).toBe("no-bid"); // never answered before auctionEnd
    expect(p.auctions[0]!.end).not.toBeNull();
    expect(p.auctions[0]!.units[0]!.targeting).toEqual({ hb_pb: "3.00" });
  });

  it("reads GPP and US Privacy, and reports a CMP that stays silent", async () => {
    win.__gpp = (_cmd: string, cb: (d: unknown) => void) =>
      cb({
        gppVersion: "1.1",
        cmpStatus: "loaded",
        signalStatus: "ready",
        applicableSections: [7],
        gppString: "DBABL~x",
        parsedSections: {
          usnat: [{ SaleOptOut: 1, SharingOptOut: 2, Version: 1 }],
          usca: [{ SaleOptOut: 2 }, { SubsectionType: 1, Gpc: true }],
          junk: [null],
        },
      });
    win.__uspapi = (_cmd: string, _v: number, cb: (d: unknown) => void) => cb({ uspString: "1YNN" });
    win.__tcfapi = () => undefined;
    const pending = snapshot(win);
    await vi.advanceTimersByTimeAsync(1000);
    const c = (await pending).consent;
    expect(c.timedOut).toEqual(["__tcfapi"]);
    expect(c.gpp).toEqual({
      gppVersion: "1.1",
      cmpStatus: "loaded",
      signalStatus: "ready",
      applicableSections: [7],
      hasGppString: true,
      optOuts: { usnat: { SaleOptOut: 1, SharingOptOut: 2 }, usca: { SaleOptOut: 2, Gpc: 1 } },
    });
    expect(c.usPrivacy).toBe("1YNN");
  });

  it("accepts a GPP 1.0 CMP that answers synchronously, and a TCF CMP that reports failure", async () => {
    win.__gpp = () => ({ gppVersion: "1.0", cmpStatus: "loaded" });
    win.__tcfapi = (_c: string, _v: number, cb: (d: unknown, ok: boolean) => void) => cb(null, false);
    const c = (await snapshot(win)).consent;
    expect(c.gpp).toMatchObject({ gppVersion: "1.0", hasGppString: false, optOuts: {} });
    expect(c.tcf).toBeNull();
  });
});

describe("page impact", () => {
  it("computes CLS as the worst session window", () => {
    expect(cumulativeLayoutShift([])).toBe(0);
    expect(
      cumulativeLayoutShift([
        { time: 100, value: 0.1 },
        { time: 600, value: 0.05 },
      ]),
    ).toBeCloseTo(0.15);
    // A gap over one second starts a new window.
    expect(
      cumulativeLayoutShift([
        { time: 100, value: 0.1 },
        { time: 1500, value: 0.2 },
        { time: 1900, value: 0.02 },
      ]),
    ).toBeCloseTo(0.22);
    // A window never lasts longer than five seconds.
    const steady = Array.from({ length: 8 }, (_, i) => ({ time: i * 900, value: 0.01 }));
    expect(cumulativeLayoutShift(steady)).toBeCloseTo(0.06);
  });

  it("attributes layout shifts, long tasks and resources to ad slots", async () => {
    const observers: Record<string, (entries: unknown[]) => void> = {};
    class FakeObserver {
      constructor(private cb: (list: { getEntries(): unknown[] }) => void) {}
      observe(opts: { type: string }) {
        observers[opts.type] = (entries) => this.cb({ getEntries: () => entries });
      }
    }
    const reports: ((r: unknown[]) => void)[] = [];
    class FakeReporting {
      constructor(cb: (r: unknown[]) => void) {
        reports.push(cb);
      }
      observe() {}
    }
    vi.stubGlobal("PerformanceObserver", FakeObserver);
    vi.stubGlobal("ReportingObserver", FakeReporting);
    addDivs(["div-top", "div-mpu"]);
    const rec = install(win);
    installFakeStack(win as any, HEALTHY, { draw: true });
    await vi.advanceTimersByTimeAsync(3000);

    const topDiv = document.getElementById("div-top")!;
    const frame = topDiv.querySelector("iframe")!;
    const story = document.getElementById("story")!;
    const rect = (top: number, height: number) => ({ top, height }) as DOMRectReadOnly;
    observers["layout-shift"]!([
      {
        startTime: 1160,
        value: 0.2,
        hadRecentInput: false,
        sources: [{ node: frame, previousRect: rect(0, 0), currentRect: rect(0, 90) }],
      },
      {
        startTime: 1200,
        value: 0.05,
        hadRecentInput: false,
        sources: [{ node: story, previousRect: rect(0, 20), currentRect: rect(90, 20) }],
      },
      {
        startTime: 5200,
        value: 0.03,
        hadRecentInput: false,
        sources: [{ node: document.body, previousRect: rect(0, 20), currentRect: rect(40, 20) }],
      },
      {
        // Something above the ad pushed it down: the ad only moved.
        startTime: 5250,
        value: 0.02,
        hadRecentInput: false,
        sources: [{ node: topDiv, previousRect: rect(0, 90), currentRect: rect(300, 90) }],
      },
      { startTime: 5300, value: 0.5, hadRecentInput: true, sources: [] },
      { startTime: 5400, value: 0.01, hadRecentInput: false },
    ]);
    observers.longtask!([
      { duration: 400, attribution: [{ containerId: frame.id, containerName: "", containerSrc: "" }] },
      { duration: 120, attribution: [] },
    ]);
    reports[0]!([{ type: "intervention", body: { id: "HeavyAdIntervention", message: "Ad was removed." } }]);
    resources(
      [
        AD_REQUEST(
          900,
          "prev_iu_szs=728x90,300x250&gdpr=1&gdpr_consent=X&ltd=1&rdp=1&us_privacy=1YNN&gpp=DBABL",
        ),
        { name: "https://ib.adnxs.com/ut/v3/prebid", startTime: 400, duration: 200, transferSize: 1000 },
        {
          name: "https://northwind-sports.example/app.js",
          startTime: 50,
          duration: 30,
          transferSize: 90_000,
        },
        { name: "not a url", startTime: 1, duration: 1, transferSize: 5 },
      ],
      { domContentLoadedEventEnd: 640.4, loadEventEnd: 0 },
    );

    const s = await snapshot(win, rec);
    expect(s.page.shifts).toEqual([
      { time: 1160, value: 0.2, slot: "div-top", slotResized: true },
      { time: 1200, value: 0.05, slot: "div-top", slotResized: true },
      { time: 5200, value: 0.03, slot: null, slotResized: false },
      { time: 5250, value: 0.02, slot: null, slotResized: false },
      { time: 5400, value: 0.01, slot: null, slotResized: false },
    ]);
    expect(s.page.cls).toBeCloseTo(0.25);
    expect(s.page.longTasks).toEqual({ count: 2, totalMs: 520, adMs: 400 });
    expect(s.gpt!.slots[0]!.longTaskMs).toBe(400);
    expect(s.page).toMatchObject({
      adResources: 2,
      adBytes: 3048,
      totalResources: 4,
      domContentLoaded: 640,
      load: null,
    });
    expect(s.page.interventions).toEqual([{ id: "HeavyAdIntervention", message: "Ad was removed." }]);
    expect(s.gpt!.adRequests[0]).toMatchObject({ ltd: true, rdp: true, gpp: true, usPrivacy: "1YNN" });
    expect(s.recordedFromLoad).toBe(true);

    const found = analyze(s).findings.map((f) => f.code);
    expect(found).toEqual(
      expect.arrayContaining([
        "high-cls",
        "slot-layout-shift",
        "limited-ads-request",
        "browser-intervention",
      ]),
    );
  });
});
