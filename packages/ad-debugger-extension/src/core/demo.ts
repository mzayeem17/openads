/**
 * Synthetic demo data. Nothing here is real: "Acme News", its ad units, line item IDs, bidders and
 * prices are invented. The same scenario feeds the panel's "Demo data" button, the CLI and the demo page.
 */

import {
  SCHEMA,
  TOOL,
  VERSION,
  type AuctionUnit,
  type BidStatus,
  type BidderResult,
  type GptSlot,
  type KeyValues,
  type Snapshot,
  type TcfSnapshot,
} from "./types.js";

export interface DemoSlot {
  id: string;
  path: string;
  sizes: string[];
  kv: KeyValues;
  /** False plants "the slot's div is missing from the page". */
  divOnPage: boolean;
  /** CSS min-height the page reserves, or null to plant a layout shift. */
  reserve: number | null;
  /** Null plants "defined but never requested". */
  served: {
    empty: boolean;
    lineItemId?: number;
    creativeId?: number;
    size?: string;
    backfill?: boolean;
  } | null;
  requestedAt: number;
  renderedAt: number;
}

export interface DemoBid {
  unit: string;
  bidder: string;
  status: BidStatus;
  cpm?: number;
  size?: string;
  ms?: number;
  dealId?: string;
  reason?: string;
  won?: boolean;
}

export interface DemoScenario {
  name: string;
  title: string;
  url: string;
  slots: DemoSlot[];
  pageKv: KeyValues;
  auction: { id: string; start: number; end: number; timeout: number };
  bids: DemoBid[];
  tcf: TcfSnapshot;
  biddersBlocked: string[];
  /** Flags on the ad request, as GPT would send them. */
  request: { npa: boolean; ltd: boolean };
  shifts: { time: number; value: number; slot: string | null }[];
  heavyAd: { unit: string; bidder: string } | null;
}

const NETWORK = "/21700000000/acme_news";
const PREBID_VERSION = "11.52.0";
const GPT_VERSION = "2026120101";

const consentAll: TcfSnapshot = {
  cmpId: 9999,
  tcfPolicyVersion: 5,
  gdprApplies: true,
  eventStatus: "useractioncomplete",
  cmpStatus: "loaded",
  hasTcString: true,
  purposeConsents: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
  purposeLegitimateInterests: [2, 7, 9, 10],
  googleConsent: true,
  googleLegitimateInterest: true,
  vendorsConsented: 148,
  hasAdditionalConsent: true,
};

/** Planted: see docs in the README's "What the demo page plants" table. */
export const BROKEN: DemoScenario = {
  name: "broken",
  title: "Acme News: demo page with planted ad problems",
  url: "https://acme-news.example/world/demo-story",
  pageKv: { section: ["world"], pagetype: ["article"], ppid: ["demo-user-0001"] },
  slots: [
    {
      id: "div-top-leaderboard",
      path: `${NETWORK}/world/top`,
      sizes: ["728x90", "970x250"],
      kv: { pos: ["top"], hb_bidder: ["brightpath"], hb_pb: ["2.10"], hb_size: ["970x250"] },
      divOnPage: true,
      reserve: null,
      served: { empty: false, lineItemId: 6100000001, creativeId: 138000000001, size: "970x250" },
      requestedAt: 1480,
      renderedAt: 1790,
    },
    {
      id: "div-mpu-1",
      path: `${NETWORK}/world/mpu`,
      sizes: ["300x250", "300x600"],
      kv: { pos: ["mpu1"], hb_bidder: ["openlane"], hb_pb: ["1.40"], hb_size: ["300x250"] },
      divOnPage: true,
      reserve: 250,
      served: { empty: false, lineItemId: 6100000777, creativeId: 138000000777, size: "300x250" },
      requestedAt: 1480,
      renderedAt: 1830,
    },
    {
      id: "div-mpu-2",
      path: `${NETWORK}/world/mpu2`,
      sizes: ["300x250"],
      kv: { pos: ["mpu2"] },
      divOnPage: true,
      reserve: 250,
      served: { empty: true },
      // Planted: this slot's request left before the auction ended.
      requestedAt: 900,
      renderedAt: 1120,
    },
    {
      id: "div-sticky",
      path: `${NETWORK}/world/sticky`,
      sizes: ["320x50", "728x90"],
      kv: { pos: ["sticky"] },
      divOnPage: true,
      reserve: 90,
      served: { empty: false, creativeId: 138000000999, size: "728x90", backfill: true },
      requestedAt: 1480,
      renderedAt: 4350,
    },
    {
      id: "div-footer",
      path: `${NETWORK}/world/footer`,
      sizes: ["728x90"],
      kv: { pos: ["footer"] },
      divOnPage: false,
      reserve: null,
      served: null,
      requestedAt: 0,
      renderedAt: 0,
    },
  ],
  auction: { id: "demo-auction-0001", start: 420, end: 1460, timeout: 1000 },
  bids: [
    {
      unit: "div-top-leaderboard",
      bidder: "brightpath",
      status: "bid",
      cpm: 2.1,
      size: "970x250",
      ms: 310,
      won: true,
    },
    { unit: "div-top-leaderboard", bidder: "openlane", status: "bid", cpm: 1.25, size: "728x90", ms: 420 },
    { unit: "div-top-leaderboard", bidder: "harborview", status: "timeout" },
    { unit: "div-mpu-1", bidder: "openlane", status: "bid", cpm: 1.4, size: "300x250", ms: 380 },
    {
      unit: "div-mpu-1",
      bidder: "brightpath",
      status: "bid",
      cpm: 0.85,
      size: "300x250",
      ms: 290,
      dealId: "ACME-PMP-42",
    },
    { unit: "div-mpu-1", bidder: "harborview", status: "timeout" },
    { unit: "div-mpu-2", bidder: "tidewater", status: "no-bid" },
    { unit: "div-mpu-2", bidder: "harborview", status: "timeout" },
    {
      unit: "div-sticky",
      bidder: "tidewater",
      status: "rejected",
      cpm: 0.12,
      reason: "Bid price floor not met",
    },
    { unit: "div-sticky", bidder: "brightpath", status: "no-bid" },
  ],
  tcf: {
    ...consentAll,
    tcfPolicyVersion: 4,
    purposeConsents: [1, 2, 7, 9, 10],
    vendorsConsented: 31,
    hasAdditionalConsent: false,
  },
  biddersBlocked: ["quietbox"],
  request: { npa: true, ltd: false },
  shifts: [
    { time: 1810, value: 0.21, slot: "div-top-leaderboard" },
    { time: 2600, value: 0.03, slot: null },
  ],
  heavyAd: { unit: "div-top-leaderboard", bidder: "brightpath" },
};

export const HEALTHY: DemoScenario = {
  name: "healthy",
  title: "Northwind Sports: demo page with a clean ad setup",
  url: "https://northwind-sports.example/scores",
  pageKv: { section: ["scores"] },
  slots: [
    {
      id: "div-top",
      path: "/21700000000/northwind_sports/scores/top",
      sizes: ["728x90"],
      kv: { pos: ["top"], hb_bidder: ["brightpath"], hb_pb: ["1.80"], hb_size: ["728x90"] },
      divOnPage: true,
      reserve: 90,
      served: { empty: false, lineItemId: 6100000002, creativeId: 138000000002, size: "728x90" },
      requestedAt: 900,
      renderedAt: 1150,
    },
    {
      id: "div-mpu",
      path: "/21700000000/northwind_sports/scores/mpu",
      sizes: ["300x250"],
      kv: { pos: ["mpu"], hb_bidder: ["openlane"], hb_pb: ["1.10"], hb_size: ["300x250"] },
      divOnPage: true,
      reserve: 250,
      served: { empty: false, lineItemId: 6100000003, creativeId: 138000000003, size: "300x250" },
      requestedAt: 900,
      renderedAt: 1190,
    },
  ],
  auction: { id: "demo-auction-0002", start: 300, end: 880, timeout: 1000 },
  bids: [
    { unit: "div-top", bidder: "brightpath", status: "bid", cpm: 1.8, size: "728x90", ms: 240, won: true },
    { unit: "div-top", bidder: "openlane", status: "bid", cpm: 1.2, size: "728x90", ms: 310 },
    { unit: "div-mpu", bidder: "openlane", status: "bid", cpm: 1.1, size: "300x250", ms: 330, won: true },
    { unit: "div-mpu", bidder: "brightpath", status: "no-bid" },
  ],
  tcf: consentAll,
  biddersBlocked: [],
  request: { npa: false, ltd: false },
  shifts: [{ time: 400, value: 0.01, slot: null }],
  heavyAd: null,
};

export const SCENARIOS: Record<string, DemoScenario> = { broken: BROKEN, healthy: HEALTHY };
export const VERSIONS = { prebid: PREBID_VERSION, gpt: GPT_VERSION };

export function demoBidders(sc: DemoScenario, unit: string): BidderResult[] {
  return sc.bids
    .filter((b) => b.unit === unit)
    .map((b) => ({
      bidder: b.bidder,
      status: b.status,
      cpm: b.cpm ?? null,
      currency: b.cpm !== undefined ? "USD" : null,
      size: b.size ?? null,
      timeToRespond: b.ms ?? null,
      dealId: b.dealId ?? null,
      mediaType: b.status === "bid" ? "banner" : null,
      rejectionReason: b.reason ?? null,
      won: b.won === true,
      advertiserDomains: b.status === "bid" ? ["fabrikam-shoes.example"] : [],
      source: "client" as const,
    }));
}

/** The snapshot the collector would produce on the demo page, built straight from the scenario. */
export function demoSnapshot(name = "broken"): Snapshot {
  const sc = SCENARIOS[name] ?? BROKEN;
  const slots: GptSlot[] = sc.slots.map((d) => {
    const s = d.served;
    const [w, h] = (s?.size ?? "0x0").split("x").map(Number);
    return {
      elementId: d.id,
      adUnitPath: d.path,
      sizes: d.sizes,
      targeting: d.kv,
      response: s
        ? {
            isEmpty: s.empty,
            lineItemId: s.backfill ? null : (s.lineItemId ?? null),
            creativeId: s.backfill ? null : (s.creativeId ?? null),
            advertiserId: s.lineItemId ? 5100000000 + (s.lineItemId % 1000) : null,
            campaignId: s.lineItemId ? 3300000000 + (s.lineItemId % 1000) : null,
            creativeTemplateId: null,
            sourceAgnosticLineItemId: s.lineItemId ?? null,
            sourceAgnosticCreativeId: s.creativeId ?? null,
            isBackfill: s.empty ? null : s.backfill === true,
            size: s.size ?? null,
            companyIds: [],
            yieldGroupIds: [],
          }
        : null,
      timing: s
        ? {
            requested: d.requestedAt,
            responseReceived: d.renderedAt - 40,
            renderEnded: d.renderedAt,
            ...(s.empty ? {} : { loaded: d.renderedAt + 180 }),
          }
        : {},
      element: {
        found: d.divOnPage,
        visible: d.divOnPage && !!s && !s.empty,
        width: s && !s.empty ? (w ?? 0) : 0,
        height: s && !s.empty ? (h ?? 0) : (d.reserve ?? 0),
        top: 120 + sc.slots.indexOf(d) * 700,
        inViewport: sc.slots.indexOf(d) === 0,
        iframe: s && !s.empty ? "cross-origin" : "none",
        reservedHeight: d.reserve,
        bytes: null,
        resources: null,
        sticky: false,
        video: false,
        outsideContent: false,
      },
      longTaskMs: sc.heavyAd?.unit === d.id ? 1840 : 0,
      refreshCount: s ? 1 : 0,
    };
  });
  const requested = sc.slots.filter((d) => d.served);
  const starts = [...new Set(requested.map((d) => d.requestedAt))].sort((a, b) => a - b);
  const units: AuctionUnit[] = [...new Set(sc.bids.map((b) => b.unit))].map((code) => {
    const kv = sc.slots.find((d) => d.id === code)?.kv ?? {};
    return {
      code,
      bidders: demoBidders(sc, code),
      targeting: Object.fromEntries(
        Object.entries(kv)
          .filter(([k]) => k.startsWith("hb_"))
          .map(([k, v]) => [k, v.join(",")]),
      ),
    };
  });
  return {
    schema: SCHEMA,
    tool: TOOL,
    version: VERSION,
    url: sc.url,
    title: sc.title,
    capturedAt: "2026-12-07T09:00:00.000Z",
    at: 6200,
    recordedFromLoad: true,
    viewport: { width: 1280, height: 800 },
    gpt: {
      version: GPT_VERSION,
      pageTargeting: sc.pageKv,
      slots,
      adRequests: starts.map((start) => {
        const mine = requested.filter((d) => d.requestedAt === start);
        return {
          start,
          duration: 180,
          slots: mine.length,
          sizes: mine.map((d) => d.sizes.join("|")),
          gdpr: sc.tcf.gdprApplies ? "1" : "0",
          hasConsentString: sc.tcf.hasTcString,
          gpp: false,
          npa: sc.request.npa,
          ltd: sc.request.ltd,
          rdp: false,
          usPrivacy: null,
        };
      }),
    },
    prebid: [
      {
        global: "pbjs",
        version: PREBID_VERSION,
        bidderTimeout: sc.auction.timeout,
        priceGranularity: "dense",
        consentManagement: ["gdpr"],
        s2sBidders: [],
        floors: sc.bids.some((b) => b.status === "rejected"),
        auctions: [
          {
            auctionId: sc.auction.id,
            start: sc.auction.start,
            end: sc.auction.end,
            timeout: sc.auction.timeout,
            units,
          },
        ],
        biddersBlockedByConsent: sc.biddersBlocked,
        storageBlockedByConsent: [],
        renderFailures: [],
        interventions: sc.heavyAd
          ? [{ adUnitCode: sc.heavyAd.unit, bidder: sc.heavyAd.bidder, type: "HeavyAdIntervention" }]
          : [],
      },
    ],
    consent: { tcf: sc.tcf, gpp: null, usPrivacy: null, timedOut: [] },
    page: {
      cls: sc.shifts.reduce((n, s) => n + s.value, 0),
      shifts: sc.shifts.map((s) => ({ ...s, slotResized: s.slot !== null })),
      longTasks: { count: sc.heavyAd ? 9 : 2, totalMs: sc.heavyAd ? 2310 : 140, adMs: sc.heavyAd ? 1840 : 0 },
      domContentLoaded: 640,
      load: 2100,
      firstContentfulPaint: 520,
      adResources: 14 + requested.length * 6,
      adBytes: 412_000 + requested.length * 96_000,
      totalResources: 96,
      interventions: [],
      content: { top: 100, height: 3600, source: "article" },
      stickyVideos: 0,
    },
  };
}
