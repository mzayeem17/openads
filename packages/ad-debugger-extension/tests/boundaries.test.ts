/** Exact limits and wording. The numbers are written out: a changed limit must fail here. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { GLOBAL, install, snapshot, type Win } from "../src/collector/collect.js";
import { analyze } from "../src/core/analyze.js";
import type { Snapshot } from "../src/core/types.js";
import { bidders, codes, pb, slot, snap } from "./helpers.js";

const has = (code: string, change: (s: Snapshot) => void) => codes(snap(change)).includes(code);
const message = (code: string, change: (s: Snapshot) => void) =>
  analyze(snap(change)).findings.find((f) => f.code === code)?.message ?? "";

describe("limits", () => {
  it.each<[string, number, number, (s: Snapshot, v: number) => void]>([
    // finding, a value that is fine, a value that is not, where it goes
    ["slow-render", 2500, 2501, (s, v) => (slot(s).timing = { requested: 100, responseReceived: 200, renderEnded: 100 + v })],
    ["late-first-request", 4000, 4001, (s, v) => s.gpt!.adRequests.forEach((r) => (r.start = v))],
    ["timeout-high", 3000, 3001, (s, v) => (pb(s).bidderTimeout = v)],
    ["timeout-low", 500, 499, (s, v) => (pb(s).bidderTimeout = v)],
    ["high-cls", 0.1, 0.101, (s, v) => (s.page.cls = v)],
    ["heavy-ad-network", 4 * 1024 * 1024, 4 * 1024 * 1024 + 1, (s, v) => (slot(s).element.bytes = v)],
    ["heavy-ad-cpu", 15_000, 15_001, (s, v) => (slot(s).longTaskMs = v)],
    ["ad-long-tasks", 1000, 1001, (s, v) => (slot(s).longTaskMs = v)],
    ["slot-layout-shift", 0.019, 0.02, (s, v) => (s.page.shifts = [{ time: 1, value: v, slot: slot(s).elementId, slotResized: true }])],
    ["tcf-old-version", 5, 4, (s, v) => (s.consent.tcf!.tcfPolicyVersion = v)],
  ])("%s", (code, fine, bad, set) => {
    expect(has(code, (s) => set(s, fine))).toBe(false);
    expect(has(code, (s) => set(s, bad))).toBe(true);
  }); // prettier-ignore

  it("CLS severity, share and rounding", () => {
    const at = (cls: number) =>
      analyze(
        snap((s) => {
          s.page.cls = cls;
          s.page.shifts = [{ time: 1, value: cls / 4, slot: slot(s).elementId, slotResized: true }];
        }),
      );
    const f = (cls: number) => at(cls).findings.find((x) => x.code === "high-cls")!;
    expect([f(0.25).severity, f(0.2501).severity]).toEqual(["warning", "error"]);
    expect(f(0.21239).message).toContain(
      "Shift is 0.212 (good is 0.1 or less). Ad slots account for 25 % of it.",
    );
    expect(at(0.21239).summary).toMatchObject({ cls: 0.212, adCls: 0.053 });
  });

  it("the auction and the ad request at the same moment is not a race; a refreshed slot is not either", () => {
    const race = (requested: number, refreshCount: number) =>
      has("ad-request-before-auction-end", (s) => {
        pb(s).auctions[0]!.end = 900;
        slot(s).timing = { requested, responseReceived: 950, renderEnded: 960 };
        slot(s).refreshCount = refreshCount;
      });
    expect([race(900, 1), race(899, 1), race(899, 2)]).toEqual([false, true, false]);
  });

  it("each purpose Google needs is checked by itself", () => {
    const tcf = (purposes: number[], li: number[] = []) => {
      const r = analyze(
        snap((s) => {
          s.consent.tcf!.purposeConsents = purposes;
          s.consent.tcf!.purposeLegitimateInterests = li;
        }),
      );
      return r.summary.demand;
    };
    expect(tcf([1, 2, 3, 4, 7, 9, 10])).toBe("personalised");
    expect(tcf([1, 3, 4], [2, 7, 9, 10])).toBe("personalised");
    for (const p of [2, 7, 9, 10]) expect(tcf([1, 2, 3, 4, 7, 9, 10].filter((x) => x !== p))).toBe("limited");
    for (const p of [3, 4])
      expect(tcf([1, 2, 3, 4, 7, 9, 10].filter((x) => x !== p))).toBe("non-personalised");
    expect(tcf([2, 3, 4, 7, 9, 10], [1])).toBe("limited");
  });

  it("single request is off only from three separate requests for three slots", () => {
    const srq = (requests: number, slots: number) =>
      has("no-single-request", (s) => {
        const one = s.gpt!.adRequests[0]!;
        s.gpt!.adRequests = Array.from({ length: requests }, () => ({ ...one, slots: 1 }));
        s.gpt!.slots = Array.from({ length: slots }, (_, i) => ({ ...slot(s), elementId: `x${i}` }));
      });
    expect([srq(3, 3), srq(2, 3), srq(3, 2)]).toEqual([true, false, false]);
  });

  it("a GPP string without opt-outs means personalised only when nothing else was said", () => {
    const gpp = {
      gppVersion: "1.1",
      cmpStatus: "loaded",
      signalStatus: "ready",
      applicableSections: [7],
      optOuts: {},
    };
    const demand = (hasGppString: boolean) =>
      analyze(
        snap(
          (s) => (s.consent = { tcf: null, gpp: { ...gpp, hasGppString }, usPrivacy: null, timedOut: [] }),
        ),
      ).summary.demand;
    expect([demand(true), demand(false)]).toEqual(["personalised", "unknown"]);
  });
});

describe("wording and order", () => {
  it("counts bidders, units and megabytes", () => {
    const all = (status: "timeout" | "error") => (s: Snapshot) => {
      for (const u of pb(s).auctions[0]!.units)
        for (const b of u.bidders) b.status = b === u.bidders[0] ? status : "bid";
    };
    const one = (status: "timeout" | "error") => (s: Snapshot) => {
      pb(s).auctions[0]!.units.length = 1;
      all(status)(s);
    };
    expect(message("bidder-timeout", one("timeout"))).toMatch(/timed out in 1 of 1 ad unit\. /);
    expect(message("bidder-timeout", all("timeout"))).toMatch(/of [2-9] ad units\. /);
    expect(message("bidder-error", one("error"))).toMatch(/failed in 1 of 1 ad unit \(/);
    expect(message("bidder-error", all("error"))).toMatch(/of [2-9] ad units \(/);
    const blocked = (...names: string[]) =>
      message("prebid-bidders-blocked", (s) => (pb(s).biddersBlockedByConsent = names));
    expect(blocked("a")).toContain("blocked 1 bidder for lack of consent: a.");
    expect(blocked("a", "b")).toContain("blocked 2 bidders for lack of consent: a, b.");
    expect(message("heavy-ad-network", (s) => (slot(s).element.bytes = 5.5 * 1024 * 1024))).toContain(
      "5.5 MB",
    );
  });

  it("lists errors first, then warnings, then notes", () => {
    const order = { error: 0, warning: 1, info: 2 };
    const seen = analyze(snap(undefined, "broken")).findings.map((f) => order[f.severity]);
    expect(seen).toEqual([...seen].sort((a, b) => a - b));
    expect(new Set(seen).size).toBeGreaterThan(1);
  });

  it("names the highest bid as the winner, whatever the order", () => {
    for (const cpms of [[1, 3, 2], [3, 2, 1], [1, 2, 3]]) {
      const r = analyze(
        snap((s) => {
          const base = { ...bidders(s)[0]!, status: "bid" as const, won: false };
          pb(s).auctions[0]!.units[0]!.bidders = cpms.map((cpm) => ({ ...base, bidder: `b${cpm}`, cpm }));
        }),
      );
      expect(r.units[0]!.winner!.bidder).toBe("b3");
    }
  }); // prettier-ignore
});

/* eslint-disable @typescript-eslint/no-explicit-any -- the page globals are faked */
describe("reading the page", () => {
  const win = window as unknown as Win;
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    for (const k of [GLOBAL, "googletag", "__tcfapi", "pbjs"]) delete (win as any)[k];
    document.body.innerHTML = "";
  });

  function page(box: { top?: number; width?: number; height?: number }, style = "") {
    document.body.innerHTML = `<div id="ad" style="${style}"></div><p id="story"></p>`;
    const el = document.getElementById("ad")!;
    const { top = 0, width = 300, height = 250 } = box;
    vi.spyOn(el, "getBoundingClientRect").mockReturnValue({
      top,
      width,
      height,
      bottom: top + height,
    } as DOMRect);
    const gptSlot = {
      getSlotElementId: () => "ad",
      getAdUnitPath: () => "/1/x",
      getSizes: () => [[300, 250]],
    };
    const heard: Record<string, (e: unknown) => void> = {};
    const pubads = {
      getSlots: () => [gptSlot],
      addEventListener: (n: string, f: (e: unknown) => void) => (heard[n] = f),
    };
    (win as any).googletag = { apiReady: true, cmd: { push: (f: () => void) => f() }, pubads: () => pubads };
    return { el, emit: (n: string) => heard[n]!({ slot: gptSlot, isEmpty: false }) };
  }

  it("position, size and visibility of the slot", async () => {
    const read = async (box: Parameters<typeof page>[0], style = "", check = true) => {
      const { el } = page(box, style);
      (el as any).checkVisibility = (o: any) => check || !(o.opacityProperty && o.visibilityProperty);
      const s = await snapshot(win);
      return s.gpt!.slots[0]!.element;
    };
    vi.stubGlobal("innerHeight", 900);
    expect(await read({ top: 10.4 })).toMatchObject({
      found: true,
      visible: true,
      top: 10,
      width: 300,
      height: 250,
      inViewport: true,
    });
    expect((await read({ width: 0 })).visible).toBe(false);
    expect((await read({ height: 0 })).visible).toBe(false);
    expect((await read({ width: 1, height: 1 })).visible).toBe(true);
    expect((await read({}, "display:none")).visible).toBe(false);
    expect((await read({}, "", false)).visible).toBe(false);
    expect((await read({ top: 900 })).inViewport).toBe(false);
    expect((await read({ top: 899 })).inViewport).toBe(true);
    expect((await read({ top: -250 })).inViewport).toBe(false);
    expect((await read({}, "min-height:1px")).reservedHeight).toBe(1);
    expect((await read({}, "min-height:0px")).reservedHeight).toBe(null);
  });

  it("blames a slot for a shift only when it grew or pushed what is below it", async () => {
    const blame = async (
      shift: { at: number; from: number; to: number; node?: "ad" | "story" | "above" },
      style = "",
    ) => {
      vi.spyOn(win.performance, "now").mockReturnValue(1000);
      let report: (list: unknown) => void = () => undefined;
      vi.stubGlobal(
        "PerformanceObserver",
        class {
          constructor(private cb: (l: unknown) => void) {}
          observe(o: { type: string }) {
            if (o.type === "layout-shift") report = this.cb;
          }
        },
      );
      delete (win as any)[GLOBAL];
      const { emit } = page({ height: 250 }, style);
      document.body.insertAdjacentHTML("afterbegin", '<p id="above"></p>');
      const rec = install(win);
      emit("slotRequested");
      emit("slotRenderEnded"); // at 1000 ms
      const rect = (top: number) => ({ top, height: 20 });
      const sources = [
        {
          node: document.getElementById(shift.node ?? "story"),
          previousRect: rect(shift.from),
          currentRect: rect(shift.to),
        },
      ];
      report({ getEntries: () => [{ startTime: shift.at, value: 0.1, sources }] });
      return (await snapshot(win, rec)).page.shifts[0]!.slot;
    };
    // just after the ad rendered: from 50 ms before to 600 ms after
    expect(await blame({ at: 950, from: 0, to: 5 })).toBe("ad");
    expect(await blame({ at: 949, from: 0, to: 5 })).toBe(null);
    expect(await blame({ at: 1599, from: 0, to: 5 })).toBe("ad");
    expect(await blame({ at: 1600, from: 0, to: 5 })).toBe(null);
    // much later: only when moved by about the ad's height (250, up to 48 more), with no space reserved
    expect(await blame({ at: 5000, from: 10, to: 258 })).toBe("ad");
    expect(await blame({ at: 5000, from: 10, to: 257 })).toBe(null);
    expect(await blame({ at: 5000, from: 10, to: 308 })).toBe("ad");
    expect(await blame({ at: 5000, from: 10, to: 309 })).toBe(null);
    expect(await blame({ at: 5000, from: 10, to: 260 }, "min-height:250px")).toBe(null);
    // never for what is above the ad, or for the ad merely moving
    expect(await blame({ at: 1000, from: 0, to: 250, node: "above" })).toBe(null);
    expect(await blame({ at: 1000, from: 0, to: 250, node: "ad" })).toBe(null);
  });

  it("asks the CMP with the documented version and reads empty strings as missing", async () => {
    const asked: unknown[] = [];
    (win as any).__tcfapi = (cmd: string, version: number, cb: (d: unknown, ok: boolean) => void) => {
      asked.push([cmd, version]);
      cb({ tcString: "", addtlConsent: "", listenerId: 1, purpose: null, vendor: { consents: null } }, true);
    };
    const { tcf } = (await snapshot(win)).consent;
    expect(asked).toEqual([["addEventListener", 2], ["removeEventListener", 2]]); // prettier-ignore
    expect(tcf).toMatchObject({
      hasTcString: false,
      hasAdditionalConsent: false,
      googleConsent: null,
      purposeConsents: [],
    });
  });

  it("keeps a bidder's best bid, and reads a bid answered from the server", async () => {
    const bid = (cpm: number) => ({
      eventType: "bidResponse",
      args: { auctionId: "1", adUnitCode: "ad", bidderCode: "b", cpm, dealId: `d${cpm}` },
    });
    (win as any).pbjs = {
      getConfig: () => ({}),
      getEvents: () => [
        { eventType: "bidRequested", args: { auctionId: "1", src: "s2s", bidderCode: "b", bids: [{ adUnitCode: "ad" }] } },
        bid(1), bid(3), bid(2), { ...bid(3), args: { ...bid(3).args, dealId: "later" } },
      ],
    }; // prettier-ignore
    const b = (await snapshot(win)).prebid[0]!.auctions[0]!.units[0]!.bidders;
    expect(b).toHaveLength(1);
    expect(b[0]).toMatchObject({ cpm: 3, dealId: "d3", source: "s2s", won: false });
  });
});
