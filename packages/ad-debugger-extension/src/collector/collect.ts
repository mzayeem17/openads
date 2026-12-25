/**
 * Reads the ad stack from inside the page: GPT, Prebid.js, the CMP and the browser's performance entries.
 *
 * It runs in the page's own JavaScript world, so every call into page code is wrapped: a broken or
 * hostile page must never make the debugger throw. It only reads and listens; it changes nothing.
 */

import {
  SCHEMA,
  TOOL,
  VERSION,
  type AdRequest,
  type Auction,
  type AuctionUnit,
  type BidderResult,
  type BidStatus,
  type ContentArea,
  type ConsentSnapshot,
  type GppSnapshot,
  type GptSlot,
  type GptSnapshot,
  type KeyValues,
  type LayoutShift,
  type PageSnapshot,
  type PrebidSnapshot,
  type SlotElement,
  type SlotResponse,
  type SlotTiming,
  type Snapshot,
  type TcfSnapshot,
} from "../core/types.js";

/* eslint-disable @typescript-eslint/no-explicit-any -- page objects (googletag, pbjs, CMP) are untyped */
type Any = any;
export type Win = Window & typeof globalThis & Record<string, Any>;

import { GLOBAL } from "./global.js";
export { GLOBAL };
const GOOGLE_VENDOR_ID = 755;
const CMP_TIMEOUT_MS = 800;
const GPT_WAIT_MS = 20_000;
const MAX_SHIFTS = 40;
/** How much further than the ad's own height content may move and still be blamed on the slot. */
const SLOT_MARGIN_PX = 48;
const AD_REQUEST = /\/gampad\/ads\?/;
/** Hosts that serve ad tech, to size the ad stack's share of the page's requests. */
const AD_HOST =
  /(doubleclick\.net|googlesyndication\.com|googletagservices\.com|adservice\.google\.|amazon-adsystem\.com|adnxs\.com|rubiconproject\.com|pubmatic\.com|openx\.net|casalemedia\.com|criteo\.(com|net)|adsrvr\.org|3lift\.com|sharethrough\.com|smartadserver\.com|teads\.tv|taboola\.com|outbrain\.com|springserve\.com|prebid|adsafeprotected\.com|moatads\.com|doubleverify\.com)/i;

const STATUS_RANK: Record<BidStatus, number> = {
  bid: 5,
  rejected: 4,
  timeout: 3,
  error: 2,
  "no-bid": 1,
  pending: 0,
};

interface SlotRecord {
  timing: SlotTiming;
  response: SlotResponse | null;
  requests: number;
}

interface RawShift {
  time: number;
  value: number;
  sources: { node: Node | null; previous: DOMRectReadOnly; current: DOMRectReadOnly }[];
}

export interface Recorder {
  version: string;
  installedAt: number;
  fromLoad: boolean;
  slots: Map<string, SlotRecord>;
  shifts: RawShift[];
  longTasks: { duration: number; container: string }[];
  interventions: { id: string; message: string }[];
  gptHooked: boolean;
  /** Pull in entries the browser has queued but not delivered yet. */
  flush: (() => void)[];
  snapshot(): Promise<Snapshot>;
}

function safe<T>(fn: () => T, fallback: T): T {
  try {
    const v = fn();
    return v === undefined ? fallback : v;
  } catch {
    return fallback;
  }
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null =>
  typeof v === "string" && v ? v : typeof v === "number" ? String(v) : null;
const ids = (v: unknown): number[] =>
  Array.isArray(v) ? v.filter((x): x is number => typeof x === "number") : [];

// --- install ---------------------------------------------------------------------------------------

/** Start recording. Safe to call twice: the second call returns the first recorder. */
export function install(win: Win): Recorder {
  const existing = win[GLOBAL] as Recorder | undefined;
  if (existing && typeof existing.snapshot === "function") return existing;

  const perf = win.performance;
  const resources = safe(() => perf.getEntriesByType("resource"), [] as PerformanceEntry[]);
  const rec: Recorder = {
    version: VERSION,
    installedAt: safe(() => perf.now(), 0),
    fromLoad: !resources.some((e) => AD_REQUEST.test(e.name)),
    slots: new Map(),
    shifts: [],
    longTasks: [],
    interventions: [],
    gptHooked: false,
    flush: [],
    snapshot: () => snapshot(win, rec),
  };
  safe(
    () => Object.defineProperty(win, GLOBAL, { value: rec, configurable: true, enumerable: false }),
    undefined,
  );

  observe(win, rec, "layout-shift", (e: Any) => {
    if (e.hadRecentInput) return;
    rec.shifts.push({
      time: e.startTime,
      value: e.value,
      sources: safe(
        () =>
          [...(e.sources ?? [])].map((x: Any) => ({
            node: x.node ?? null,
            previous: x.previousRect,
            current: x.currentRect,
          })),
        [],
      ),
    });
  });
  observe(win, rec, "longtask", (e: Any) => {
    const a = safe(() => e.attribution?.[0], null as Any);
    rec.longTasks.push({
      duration: e.duration,
      container: [a?.containerId, a?.containerName, a?.containerSrc].filter(Boolean).join(" "),
    });
  });
  safe(() => {
    const RO = (win as Any).ReportingObserver;
    if (!RO) return;
    new RO(
      (reports: Any[]) => {
        for (const r of reports) {
          rec.interventions.push({
            id: String(r.body?.id ?? r.type),
            message: String(r.body?.message ?? ""),
          });
        }
      },
      { types: ["intervention"], buffered: true },
    ).observe();
  }, undefined);

  hookGpt(win, rec);
  return rec;
}

function observe(win: Win, rec: Recorder, type: string, cb: (entry: PerformanceEntry) => void): void {
  safe(() => {
    const PO = win.PerformanceObserver;
    if (!PO) return;
    const each = (entries: PerformanceEntry[]) => {
      for (const e of entries) safe(() => cb(e), undefined);
    };
    const po = new PO((list) => each(list.getEntries()));
    po.observe({ type, buffered: true });
    // Buffered entries are delivered in a later task; a snapshot taken right after install needs them now.
    rec.flush.push(() => each(safe(() => po.takeRecords(), [] as PerformanceEntry[])));
  }, undefined);
}

/** Listen to GPT's slot events. Waits for googletag to appear rather than creating it. */
function hookGpt(win: Win, rec: Recorder): void {
  const started = Date.now();
  const attach = (): boolean => {
    const gt = win.googletag;
    if (!gt || (!Array.isArray(gt.cmd) && typeof gt.cmd?.push !== "function")) return false;
    rec.gptHooked = true;
    gt.cmd.push(() => {
      const pubads = safe(() => gt.pubads(), null as Any);
      if (!pubads?.addEventListener) return;
      const now = () => win.performance.now();
      const of = (e: Any): SlotRecord | null => {
        const id = safe(() => String(e.slot.getSlotElementId()), "");
        if (!id) return null;
        let r = rec.slots.get(id);
        if (!r) rec.slots.set(id, (r = { timing: {}, response: null, requests: 0 }));
        return r;
      };
      const on = (name: string, fn: (r: SlotRecord, e: Any) => void) =>
        safe(
          () =>
            pubads.addEventListener(name, (e: Any) =>
              safe(() => {
                const r = of(e);
                if (r) fn(r, e);
              }, undefined),
            ),
          undefined,
        );
      on("slotRequested", (r) => {
        r.requests += 1;
        r.timing = { requested: now() };
        r.response = null;
      });
      on("slotResponseReceived", (r) => (r.timing.responseReceived = now()));
      on("slotRenderEnded", (r, e) => {
        r.timing.renderEnded = now();
        r.response = response(e, e.isEmpty === true);
      });
      on("slotOnload", (r) => (r.timing.loaded = now()));
      on("impressionViewable", (r) => (r.timing.viewable = now()));
    });
    return true;
  };
  if (attach()) return;
  const timer = win.setInterval(() => {
    if (attach() || Date.now() - started > GPT_WAIT_MS) win.clearInterval(timer);
  }, 50);
}

function response(src: Any, isEmpty: boolean | null): SlotResponse {
  const size = safe(() => {
    const s = src.size;
    if (Array.isArray(s) && s.length === 2) return `${s[0]}x${s[1]}`;
    return typeof s === "string" ? s : null;
  }, null);
  return {
    isEmpty,
    lineItemId: num(src.lineItemId),
    creativeId: num(src.creativeId),
    advertiserId: num(src.advertiserId),
    campaignId: num(src.campaignId),
    creativeTemplateId: num(src.creativeTemplateId),
    sourceAgnosticLineItemId: num(src.sourceAgnosticLineItemId),
    sourceAgnosticCreativeId: num(src.sourceAgnosticCreativeId),
    isBackfill: typeof src.isBackfill === "boolean" ? src.isBackfill : null,
    size,
    companyIds: ids(src.companyIds),
    yieldGroupIds: ids(src.yieldGroupIds),
  };
}

// --- snapshot --------------------------------------------------------------------------------------

export async function snapshot(win: Win, rec: Recorder = install(win)): Promise<Snapshot> {
  const perf = win.performance;
  for (const flush of rec.flush) flush();
  const consent = await readConsent(win);
  const gpt = readGpt(win, rec);
  return {
    schema: SCHEMA,
    tool: TOOL,
    version: VERSION,
    url: safe(() => win.location.origin + win.location.pathname, ""),
    title: safe(() => win.document.title, ""),
    capturedAt: new Date().toISOString(),
    at: Math.round(safe(() => perf.now(), 0)),
    recordedFromLoad: rec.fromLoad,
    viewport: { width: win.innerWidth || 0, height: win.innerHeight || 0 },
    gpt,
    prebid: readPrebid(win),
    consent,
    page: readPage(win, rec, gpt),
  };
}

function keyValues(raw: unknown): KeyValues {
  const out: KeyValues = {};
  if (!raw || typeof raw !== "object") return out;
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    const list = (Array.isArray(v) ? v : [v]).filter((x) => x !== null && x !== undefined).map(String);
    if (list.length) out[k] = list;
  }
  return out;
}

function targetingOf(obj: Any): KeyValues {
  const viaConfig = safe(() => obj.getConfig("targeting")?.targeting, null as Any);
  if (viaConfig && typeof viaConfig === "object") return keyValues(viaConfig);
  // Older GPT builds: the getters still work but are deprecated.
  return safe(() => {
    const out: Record<string, unknown> = {};
    for (const k of obj.getTargetingKeys() as string[]) out[k] = obj.getTargeting(k);
    return keyValues(out);
  }, {});
}

function sizesOf(slot: Any): string[] {
  return safe(() => {
    const out: string[] = [];
    for (const s of slot.getSizes() as Any[]) {
      if (typeof s === "string") out.push(s);
      else if (typeof s?.getWidth === "function") out.push(`${s.getWidth()}x${s.getHeight()}`);
      else if (Array.isArray(s) && s.length === 2) out.push(`${s[0]}x${s[1]}`);
    }
    return [...new Set(out)];
  }, []);
}

function elementOf(
  win: Win,
  id: string,
): { info: SlotElement; el: HTMLElement | null; frame: HTMLIFrameElement | null } {
  const el = safe(() => win.document.getElementById(id), null);
  const none: SlotElement = {
    found: false, visible: false, width: 0, height: 0, top: 0, inViewport: false,
    iframe: "none", reservedHeight: null, bytes: null, resources: null,
  }; // prettier-ignore
  if (!el) return { info: none, el: null, frame: null };
  const rect = el.getBoundingClientRect();
  const style = safe(() => win.getComputedStyle(el), null);
  const frame = safe(() => el.querySelector("iframe"), null);
  let kind: SlotElement["iframe"] = "none";
  let bytes: number | null = null;
  let resources: number | null = null;
  if (frame) {
    kind = "cross-origin";
    safe(() => {
      const inner = frame.contentWindow as Win | null;
      if (!inner || !frame.contentDocument) return;
      kind = "friendly";
      const entries = inner.performance.getEntriesByType("resource") as PerformanceResourceTiming[];
      resources = entries.length;
      bytes = entries.reduce((n, e) => n + (e.transferSize || e.encodedBodySize || 0), 0);
    }, undefined);
  }
  const reserved = (node: Element | null): number | null => {
    const px = node ? parseFloat(safe(() => win.getComputedStyle(node).minHeight, "") || "") : NaN;
    return px > 0 ? px : null;
  };
  return {
    el,
    frame,
    info: {
      found: true,
      visible:
        rect.width > 0 &&
        rect.height > 0 &&
        style?.display !== "none" &&
        style?.visibility !== "hidden" &&
        safe(() => el.checkVisibility({ opacityProperty: true, visibilityProperty: true }), true),
      width: Math.round(rect.width),
      height: Math.round(rect.height),
      top: Math.round(rect.top + (win.scrollY || 0)),
      inViewport: rect.bottom > 0 && rect.top < (win.innerHeight || 0),
      iframe: kind,
      reservedHeight: reserved(el) ?? reserved(el.parentElement),
      bytes,
      resources,
      sticky: isSticky(win, el),
      video: hasVideo(el, frame),
      outsideContent: safe(
        () => !el.closest("main, article, [role=main]") && !!el.closest(SITE_CHROME),
        false,
      ),
    },
  };
}

const SITE_CHROME = "header, footer, nav, [role=banner], [role=contentinfo], [role=navigation]";

function isSticky(win: Win, el: Element): boolean {
  for (let node: Element | null = el; node; node = node.parentElement) {
    const at = node;
    const position = safe(() => win.getComputedStyle(at).position, "");
    if (position === "fixed" || position === "sticky") return true;
  }
  return false;
}

function hasVideo(el: Element, frame: HTMLIFrameElement | null): boolean {
  return !!el.querySelector("video") || safe(() => !!frame?.contentDocument?.querySelector("video"), false);
}

/** The article when the page has one main article, else the main element, else unknown. */
function contentArea(win: Win): ContentArea | null {
  const find = (selector: string) =>
    safe(() => [...win.document.querySelectorAll(selector)], [])
      .map((el) => el.getBoundingClientRect())
      .filter((r) => r.width > 0 && r.height > 0);
  const area = (r: DOMRect, source: ContentArea["source"]): ContentArea => ({
    top: Math.round(r.top + (win.scrollY || 0)),
    height: Math.round(r.height),
    source,
  });
  const [main, ...mains] = find("main, [role=main]");
  const [article, ...articles] = find("article");
  // A lone small article is a teaser on a longer page, not the content itself.
  if (article && !articles.length && (!main || article.height >= main.height / 2))
    return area(article, "article");
  return main && !mains.length ? area(main, "main") : null;
}

function readGpt(win: Win, rec: Recorder): GptSnapshot | null {
  const gt = win.googletag;
  const pubads = safe(() => (gt?.pubadsReady || gt?.apiReady ? gt.pubads() : null), null as Any);
  if (!gt || !pubads) return null;
  const slots: GptSlot[] = [];
  for (const slot of safe(() => pubads.getSlots() as Any[], [])) {
    const elementId = safe(() => String(slot.getSlotElementId()), "");
    const r = rec.slots.get(elementId);
    const { info, el, frame } = elementOf(win, elementId);
    let resp = r?.response ?? null;
    if (!resp) {
      const ri = safe(() => slot.getResponseInformation(), null as Any);
      if (ri) resp = response(ri, false);
      // GPT stamps the div once a response arrived; no response info then means the slot is empty.
      else if (el?.hasAttribute("data-google-query-id")) resp = response({}, true);
    }
    const frameKeys = [frame?.id, frame?.name, frame?.src].filter((x): x is string => !!x);
    slots.push({
      elementId,
      adUnitPath: safe(() => String(slot.getAdUnitPath()), ""),
      sizes: sizesOf(slot),
      targeting: targetingOf(slot),
      response: resp,
      timing: { ...(r?.timing ?? {}) },
      element: info,
      longTaskMs: rec.longTasks
        .filter((t) => t.container && frameKeys.some((k) => t.container.includes(k)))
        .reduce((n, t) => n + t.duration, 0),
      refreshCount: r?.requests ?? 0,
    });
  }
  return {
    version: safe(() => str(gt.getVersion()), null),
    pageTargeting: gt.getConfig ? targetingOf(gt) : targetingOf(pubads),
    slots,
    adRequests: adRequests(win),
  };
}

function adRequests(win: Win): AdRequest[] {
  const out: AdRequest[] = [];
  for (const e of safe(() => win.performance.getEntriesByType("resource"), [] as PerformanceEntry[])) {
    if (!AD_REQUEST.test(e.name)) continue;
    const q = safe(() => new URL(e.name).searchParams, new URLSearchParams());
    const sizes = (q.get("prev_iu_szs") ?? q.get("sz") ?? "").split(",").filter(Boolean);
    out.push({
      start: Math.round(e.startTime),
      duration: Math.round(e.duration),
      slots: Math.max(1, (q.get("prev_iu_szs") ?? "").split(",").filter(Boolean).length),
      sizes,
      gdpr: q.get("gdpr"),
      hasConsentString: !!q.get("gdpr_consent"),
      gpp: !!q.get("gpp"),
      npa: q.get("npa") === "1",
      ltd: q.get("ltd") === "1",
      rdp: q.get("rdp") === "1",
      usPrivacy: q.get("us_privacy"),
    });
  }
  return out.sort((a, b) => a.start - b.start);
}

// --- Prebid ----------------------------------------------------------------------------------------

function readPrebid(win: Win): PrebidSnapshot[] {
  const names = safe(() => (Array.isArray(win._pbjsGlobals) ? [...win._pbjsGlobals] : []), [] as string[]);
  if (!names.includes("pbjs")) names.push("pbjs");
  const out: PrebidSnapshot[] = [];
  for (const name of new Set(names)) {
    const pbjs = safe(() => win[name], null as Any);
    if (!pbjs || typeof pbjs.getEvents !== "function") continue;
    out.push(readPbjs(win, name, pbjs));
  }
  return out;
}

function readPbjs(win: Win, name: string, pbjs: Any): PrebidSnapshot {
  const origin = safe(() => win.performance.timeOrigin, 0);
  const rel = (epoch: unknown): number | null =>
    typeof epoch === "number" && origin ? Math.round(epoch - origin) : null;
  const cfg = safe(() => pbjs.getConfig() ?? {}, {} as Any);
  const snap: PrebidSnapshot = {
    global: name,
    version: str(pbjs.version),
    bidderTimeout: num(cfg.bidderTimeout),
    priceGranularity:
      typeof cfg.priceGranularity === "string"
        ? cfg.priceGranularity
        : cfg.priceGranularity
          ? "custom"
          : null,
    consentManagement:
      cfg.consentManagement && typeof cfg.consentManagement === "object"
        ? Object.keys(cfg.consentManagement)
        : [],
    s2sBidders: safe(() => [cfg.s2sConfig].flat().flatMap((c: Any) => (c?.bidders ?? []) as string[]), []),
    floors: !!cfg.floors,
    auctions: [],
    biddersBlockedByConsent: [],
    storageBlockedByConsent: [],
    renderFailures: [],
    interventions: [],
  };
  const auctions = new Map<string, Auction>();
  const auction = (id: unknown): Auction => {
    const key = String(id ?? "unknown");
    let a = auctions.get(key);
    if (!a) auctions.set(key, (a = { auctionId: key, start: null, end: null, timeout: null, units: [] }));
    return a;
  };
  const unit = (a: Auction, code: unknown): AuctionUnit => {
    const key = String(code ?? "unknown");
    let u = a.units.find((x) => x.code === key);
    if (!u) a.units.push((u = { code: key, bidders: [], targeting: {} }));
    return u;
  };
  const bidder = (
    u: AuctionUnit,
    code: unknown,
    status: BidStatus,
    patch: Partial<BidderResult> = {},
  ): BidderResult => {
    const key = String(code ?? "unknown");
    let b = u.bidders.find((x) => x.bidder === key);
    if (!b) {
      b = {
        bidder: key, status: "pending", cpm: null, currency: null, size: null, timeToRespond: null, dealId: null,
        mediaType: null, rejectionReason: null, won: false, advertiserDomains: [], source: "client",
      }; // prettier-ignore
      u.bidders.push(b);
    }
    const better = STATUS_RANK[status] > STATUS_RANK[b.status];
    const higherBid = status === "bid" && b.status === "bid" && (patch.cpm ?? 0) > (b.cpm ?? 0);
    if (better || higherBid) Object.assign(b, patch, { status });
    else if (status === "pending" && patch.source) b.source = patch.source;
    return b;
  };
  const unitsByCode = new Map<string, AuctionUnit>();

  for (const ev of safe(() => pbjs.getEvents() as Any[], [])) {
    safe(() => {
      const a = ev.args ?? {};
      switch (ev.eventType) {
        case "auctionInit": {
          const au = auction(a.auctionId);
          au.start = rel(a.timestamp);
          au.timeout = num(a.timeout);
          for (const u of a.adUnits ?? []) {
            const row = unit(au, u.code);
            unitsByCode.set(row.code, row);
            for (const b of u.bids ?? []) if (b?.bidder) bidder(row, b.bidder, "pending");
          }
          break;
        }
        case "bidRequested":
          for (const b of a.bids ?? []) {
            const row = unit(auction(a.auctionId), b.adUnitCode);
            unitsByCode.set(row.code, row);
            bidder(row, a.bidderCode ?? b.bidder, "pending", { source: a.src === "s2s" ? "s2s" : "client" });
          }
          break;
        case "bidResponse": {
          const row = unit(auction(a.auctionId), a.adUnitCode);
          bidder(row, a.bidderCode ?? a.bidder, "bid", {
            cpm: num(a.cpm),
            currency: str(a.currency),
            size: str(a.size) ?? (a.width && a.height ? `${a.width}x${a.height}` : null),
            timeToRespond: num(a.timeToRespond),
            dealId: str(a.dealId),
            mediaType: str(a.mediaType),
            advertiserDomains: Array.isArray(a.meta?.advertiserDomains)
              ? a.meta.advertiserDomains.map(String)
              : [],
            ...(a.source === "s2s" ? { source: "s2s" as const } : {}),
          });
          break;
        }
        case "noBid":
          bidder(unit(auction(a.auctionId), a.adUnitCode), a.bidder ?? a.bidderCode, "no-bid");
          break;
        case "bidTimeout":
          for (const b of Array.isArray(a) ? a : [])
            bidder(unit(auction(b.auctionId), b.adUnitCode), b.bidder ?? b.bidderCode, "timeout");
          break;
        case "bidRejected":
          bidder(unit(auction(a.auctionId), a.adUnitCode), a.bidderCode ?? a.bidder, "rejected", {
            cpm: num(a.cpm),
            currency: str(a.currency),
            rejectionReason: str(a.rejectionReason),
          });
          break;
        case "bidderError":
          for (const b of a.bidderRequest?.bids ?? []) {
            bidder(
              unit(auction(a.bidderRequest.auctionId), b.adUnitCode),
              a.bidderRequest.bidderCode ?? b.bidder,
              "error",
            );
          }
          break;
        case "bidWon": {
          const b = unit(auction(a.auctionId), a.adUnitCode).bidders.find(
            (x) => x.bidder === String(a.bidderCode ?? a.bidder),
          );
          if (b) b.won = true;
          break;
        }
        case "auctionEnd":
          auction(a.auctionId).end = rel(a.auctionEnd) ?? rel(Date.now());
          break;
        case "setTargeting":
          for (const [code, kv] of Object.entries(a as Record<string, Record<string, unknown>>)) {
            const row = unitsByCode.get(code);
            if (!row || !kv || typeof kv !== "object") continue;
            for (const [k, v] of Object.entries(kv))
              row.targeting[k] = Array.isArray(v) ? v.join(",") : String(v);
          }
          break;
        case "adRenderFailed":
          snap.renderFailures.push({
            adUnitCode: str(a.bid?.adUnitCode),
            bidder: str(a.bid?.bidderCode ?? a.bid?.bidder),
            reason: String(a.reason ?? "unknown"),
            message: String(a.message ?? ""),
          });
          break;
        case "browserIntervention":
          snap.interventions.push({
            adUnitCode: str(a.bid?.adUnitCode),
            bidder: str(a.bid?.bidderCode ?? a.bid?.bidder),
            type: String(a.intervention?.id ?? a.intervention?.type ?? "intervention"),
          });
          break;
        case "tcf2Enforcement":
          snap.biddersBlockedByConsent.push(...((a.biddersBlocked ?? []) as string[]));
          snap.storageBlockedByConsent.push(...((a.storageBlocked ?? []) as string[]));
          break;
      }
    }, undefined);
  }
  snap.biddersBlockedByConsent = [...new Set(snap.biddersBlockedByConsent)];
  snap.storageBlockedByConsent = [...new Set(snap.storageBlockedByConsent)];
  snap.auctions = [...auctions.values()];
  // Bidders still pending when the auction is over never answered.
  for (const a of snap.auctions) {
    if (a.end === null) continue;
    for (const u of a.units) for (const b of u.bidders) if (b.status === "pending") b.status = "no-bid";
  }
  return snap;
}

// --- consent ---------------------------------------------------------------------------------------

function ask<T>(win: Win, run: (done: (v: T) => void) => void): Promise<T | "timeout"> {
  return new Promise((resolve) => {
    const timer = win.setTimeout(() => resolve("timeout"), CMP_TIMEOUT_MS);
    try {
      run((v) => {
        win.clearTimeout(timer);
        resolve(v);
      });
    } catch {
      win.clearTimeout(timer);
      resolve("timeout");
    }
  });
}

async function readConsent(win: Win): Promise<ConsentSnapshot> {
  const out: ConsentSnapshot = { tcf: null, gpp: null, usPrivacy: null, timedOut: [] };

  if (typeof win.__tcfapi === "function") {
    // getTCData is deprecated since TCF 2.2: listen once, then remove the listener.
    const tc = await ask<Any>(win, (done) =>
      win.__tcfapi("addEventListener", 2, (data: Any, ok: boolean) => {
        safe(() => win.__tcfapi("removeEventListener", 2, () => undefined, data?.listenerId), undefined);
        done(ok === false ? null : data);
      }),
    );
    if (tc === "timeout") out.timedOut.push("__tcfapi");
    else if (tc) out.tcf = tcf(tc);
  }
  if (typeof win.__gpp === "function") {
    const ping = await ask<Any>(win, (done) => {
      const sync = win.__gpp("ping", (data: Any) => done(data));
      if (sync && typeof sync === "object") done(sync); // GPP 1.0 answered synchronously
    });
    if (ping === "timeout") out.timedOut.push("__gpp");
    else if (ping) out.gpp = gpp(ping);
  }
  if (typeof win.__uspapi === "function") {
    const usp = await ask<Any>(win, (done) => win.__uspapi("getUSPData", 1, (data: Any) => done(data)));
    if (usp !== "timeout") out.usPrivacy = str(usp?.uspString);
  }
  return out;
}

function trueKeys(obj: unknown): number[] {
  if (!obj || typeof obj !== "object") return [];
  return Object.entries(obj as Record<string, unknown>)
    .filter(([, v]) => v === true)
    .map(([k]) => Number(k))
    .filter((n) => Number.isInteger(n))
    .sort((a, b) => a - b);
}

function tcf(d: Any): TcfSnapshot {
  const vendors = d.vendor?.consents;
  const flag = (obj: Any): boolean | null =>
    obj && typeof obj === "object" ? obj[GOOGLE_VENDOR_ID] === true : null;
  return {
    cmpId: num(d.cmpId),
    tcfPolicyVersion: num(d.tcfPolicyVersion),
    gdprApplies: typeof d.gdprApplies === "boolean" ? d.gdprApplies : null,
    eventStatus: str(d.eventStatus),
    cmpStatus: str(d.cmpStatus),
    hasTcString: typeof d.tcString === "string" && d.tcString.length > 0,
    purposeConsents: trueKeys(d.purpose?.consents),
    purposeLegitimateInterests: trueKeys(d.purpose?.legitimateInterests),
    googleConsent: flag(vendors),
    googleLegitimateInterest: flag(d.vendor?.legitimateInterests),
    vendorsConsented: trueKeys(vendors).length,
    hasAdditionalConsent: typeof d.addtlConsent === "string" && d.addtlConsent.length > 0,
  };
}

function gpp(d: Any): GppSnapshot {
  const optOuts: Record<string, Record<string, number>> = {};
  for (const [section, parsed] of Object.entries((d.parsedSections ?? {}) as Record<string, unknown>)) {
    const fields: Record<string, number> = {};
    for (const part of Array.isArray(parsed) ? parsed : [parsed]) {
      if (!part || typeof part !== "object") continue;
      for (const [k, v] of Object.entries(part as Record<string, unknown>)) {
        if (/OptOut$/.test(k) && typeof v === "number") fields[k] = v;
        if (k === "Gpc" && v === true) fields[k] = 1; // the browser's own opt-out signal
      }
    }
    if (Object.keys(fields).length) optOuts[section] = fields;
  }
  return {
    gppVersion: str(d.gppVersion),
    cmpStatus: str(d.cmpStatus),
    signalStatus: str(d.signalStatus),
    applicableSections: ids(d.applicableSections),
    hasGppString: typeof d.gppString === "string" && d.gppString.length > 0,
    optOuts,
  };
}

// --- page impact -----------------------------------------------------------------------------------

/** CLS as Chrome defines it: the worst burst of shifts (gaps under 1 s, at most 5 s long). */
export function cumulativeLayoutShift(shifts: { time: number; value: number }[]): number {
  let max = 0;
  let current = 0;
  let first = 0;
  let last = -Infinity;
  for (const s of [...shifts].sort((a, b) => a.time - b.time)) {
    if (s.time - last > 1000 || s.time - first > 5000) {
      current = 0;
      first = s.time;
    }
    current += s.value;
    last = s.time;
    max = Math.max(max, current);
  }
  return max;
}

function attribute(
  win: Win,
  raw: RawShift,
  slots: { id: string; el: HTMLElement; slot: GptSlot }[],
): Pick<LayoutShift, "slot" | "slotResized"> {
  for (const { id, el, slot } of slots) {
    const rect = safe(() => el.getBoundingClientRect(), null);
    const rendered = slot.timing.renderEnded ?? slot.timing.loaded;
    for (const src of raw.sources) {
      const node = src.node;
      if (!node || !src.previous || !src.current) continue;
      // 1. The slot's own element (or something in it) moved or changed size.
      if (node === el || safe(() => el.contains(node), false)) {
        // Moved but the same height: something above pushed it, so the slot is not the cause.
        if (Math.abs(src.previous.height - src.current.height) > 1) return { slot: id, slotResized: true };
        continue;
      }
      const below = safe(() => !!(el.compareDocumentPosition(node) & 4 /* FOLLOWING */), false);
      if (!below) continue;
      // 2. Content after the slot moved just after the slot rendered.
      if (rendered !== undefined && raw.time >= rendered - 50 && raw.time - rendered < 600) {
        return { slot: id, slotResized: true };
      }
      // 3. Content after the slot moved down by about the slot's height (plus its margins), and the page
      //    reserved no space for it.
      const moved = src.current.top - src.previous.top;
      const fits =
        rect && rect.height > 1 && moved >= rect.height - 2 && moved <= rect.height + SLOT_MARGIN_PX;
      if (fits && slot.element.reservedHeight === null) return { slot: id, slotResized: true };
    }
  }
  return { slot: null, slotResized: false };
}

function readPage(win: Win, rec: Recorder, gpt: GptSnapshot | null): PageSnapshot {
  const perf = win.performance;
  const slots = (gpt?.slots ?? []).flatMap((slot) => {
    const el = safe(() => win.document.getElementById(slot.elementId), null);
    return el ? [{ id: slot.elementId, el, slot }] : [];
  });
  const shifts: LayoutShift[] = rec.shifts.map((raw) => ({
    time: Math.round(raw.time),
    value: raw.value,
    ...attribute(win, raw, slots),
  }));
  const resources = safe(() => perf.getEntriesByType("resource") as PerformanceResourceTiming[], []);
  const ads = resources.filter((e) => AD_HOST.test(safe(() => new URL(e.name).hostname, "")));
  const nav = safe(
    () => perf.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined,
    undefined,
  );
  const fcp = safe(() => perf.getEntriesByName("first-contentful-paint")[0]?.startTime, undefined);
  const ms = (v: number | undefined): number | null =>
    typeof v === "number" && v > 0 ? Math.round(v) : null;
  const adMs = (gpt?.slots ?? []).reduce((n, s) => n + s.longTaskMs, 0);
  return {
    cls: cumulativeLayoutShift(rec.shifts),
    shifts: [...shifts]
      .sort((a, b) => b.value - a.value)
      .slice(0, MAX_SHIFTS)
      .sort((a, b) => a.time - b.time),
    longTasks: {
      count: rec.longTasks.length,
      totalMs: Math.round(rec.longTasks.reduce((n, t) => n + t.duration, 0)),
      adMs: Math.round(adMs),
    },
    domContentLoaded: ms(nav?.domContentLoadedEventEnd),
    load: ms(nav?.loadEventEnd),
    firstContentfulPaint: ms(fcp),
    adResources: ads.length,
    adBytes: ads.reduce((n, e) => n + (e.transferSize || 0), 0),
    totalResources: resources.length,
    interventions: [...rec.interventions],
    content: contentArea(win),
    stickyVideos: safe(() => [...win.document.querySelectorAll("video")], []).filter(
      (v) => v.getBoundingClientRect().height > 0 && !slots.some((s) => s.el.contains(v)) && isSticky(win, v),
    ).length,
  };
}
