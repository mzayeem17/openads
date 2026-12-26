/** What the collector reads from a page (Snapshot) and what the analysis says about it (Report). */

export const SCHEMA = 1;
export const TOOL = "ad-debugger-extension";
export const VERSION = "0.2.0";

export type KeyValues = Record<string, string[]>;

/** Everything times are measured from: the page's navigation start, in milliseconds. */
export type Ms = number;

export interface SlotResponse {
  isEmpty: boolean | null;
  lineItemId: number | null;
  creativeId: number | null;
  advertiserId: number | null;
  campaignId: number | null;
  creativeTemplateId: number | null;
  sourceAgnosticLineItemId: number | null;
  sourceAgnosticCreativeId: number | null;
  isBackfill: boolean | null;
  size: string | null;
  companyIds: number[];
  yieldGroupIds: number[];
}

export interface SlotTiming {
  requested?: Ms;
  responseReceived?: Ms;
  renderEnded?: Ms;
  loaded?: Ms;
  viewable?: Ms;
}

export interface SlotElement {
  found: boolean;
  visible: boolean;
  width: number;
  height: number;
  /** Distance from the top of the document, in CSS pixels. */
  top: number;
  inViewport: boolean;
  iframe: "none" | "friendly" | "cross-origin";
  /** min-height or height the page reserves for the slot before the ad arrives; null when none. */
  reservedHeight: number | null;
  /** Bytes loaded inside a friendly (same-origin) ad iframe; null when the iframe cannot be read. */
  bytes: number | null;
  resources: number | null;
  /** Stays on screen while the page scrolls. Absent, like the next two, in snapshots older than 0.2.0. */
  sticky?: boolean;
  /** Holds a video player the page can see; one inside a cross-origin iframe is not visible to it. */
  video?: boolean;
  /** In the site's header, footer or navigation, which the Better Ads Standards leave out. */
  outsideContent?: boolean;
}

/** The main content part of the page, in document pixels. */
export interface ContentArea {
  top: number;
  height: number;
  source: "article" | "main";
}

export interface GptSlot {
  elementId: string;
  adUnitPath: string;
  sizes: string[];
  targeting: KeyValues;
  response: SlotResponse | null;
  timing: SlotTiming;
  element: SlotElement;
  /** Long-task time the browser attributes to this slot's iframe. */
  longTaskMs: number;
  refreshCount: number;
}

/** One request to the ad server (gampad/ads), read from Resource Timing. */
export interface AdRequest {
  start: Ms;
  duration: Ms;
  slots: number;
  sizes: string[];
  gdpr: string | null;
  hasConsentString: boolean;
  gpp: boolean;
  /** npa=1: non-personalised ads were requested. */
  npa: boolean;
  /** ltd=1: Limited Ads. No programmatic demand that needs an identifier can serve. */
  ltd: boolean;
  /** rdp=1: restricted data processing (US states). */
  rdp: boolean;
  usPrivacy: string | null;
}

export interface GptSnapshot {
  version: string | null;
  pageTargeting: KeyValues;
  slots: GptSlot[];
  adRequests: AdRequest[];
}

export type BidStatus = "bid" | "no-bid" | "timeout" | "rejected" | "error" | "pending";

export interface BidderResult {
  bidder: string;
  status: BidStatus;
  cpm: number | null;
  currency: string | null;
  size: string | null;
  timeToRespond: Ms | null;
  dealId: string | null;
  mediaType: string | null;
  rejectionReason: string | null;
  /** Prebid's bidWon event fired: the ad server picked this bid and its creative rendered. */
  won: boolean;
  advertiserDomains: string[];
  source: "client" | "s2s";
}

export interface AuctionUnit {
  code: string;
  bidders: BidderResult[];
  /** The hb_pb / hb_bidder key-values Prebid sent to the ad server for this unit. */
  targeting: Record<string, string>;
}

export interface Auction {
  auctionId: string;
  start: Ms | null;
  end: Ms | null;
  timeout: Ms | null;
  units: AuctionUnit[];
}

export interface PrebidSnapshot {
  global: string;
  version: string | null;
  bidderTimeout: Ms | null;
  priceGranularity: string | null;
  consentManagement: string[];
  s2sBidders: string[];
  floors: boolean;
  auctions: Auction[];
  biddersBlockedByConsent: string[];
  storageBlockedByConsent: string[];
  renderFailures: { adUnitCode: string | null; bidder: string | null; reason: string; message: string }[];
  interventions: { adUnitCode: string | null; bidder: string | null; type: string }[];
}

export interface TcfSnapshot {
  cmpId: number | null;
  tcfPolicyVersion: number | null;
  gdprApplies: boolean | null;
  eventStatus: string | null;
  cmpStatus: string | null;
  hasTcString: boolean;
  purposeConsents: number[];
  purposeLegitimateInterests: number[];
  /** Google is IAB vendor 755. */
  googleConsent: boolean | null;
  googleLegitimateInterest: boolean | null;
  vendorsConsented: number;
  hasAdditionalConsent: boolean;
}

export interface GppSnapshot {
  gppVersion: string | null;
  cmpStatus: string | null;
  signalStatus: string | null;
  applicableSections: number[];
  hasGppString: boolean;
  /** Opt-out fields per section, e.g. { usnat: { SaleOptOut: 1 } }. 1 = opted out, 2 = did not opt out. */
  optOuts: Record<string, Record<string, number>>;
}

export interface ConsentSnapshot {
  tcf: TcfSnapshot | null;
  gpp: GppSnapshot | null;
  usPrivacy: string | null;
  /** CMP APIs that exist but did not answer in time. */
  timedOut: string[];
}

export interface LayoutShift {
  time: Ms;
  value: number;
  /** The slot whose element moved or changed size in this shift, when one did. */
  slot: string | null;
  /** True when the slot itself changed height (it pushed content), not just moved. */
  slotResized: boolean;
}

export interface PageSnapshot {
  cls: number;
  shifts: LayoutShift[];
  longTasks: { count: number; totalMs: Ms; adMs: Ms };
  domContentLoaded: Ms | null;
  load: Ms | null;
  firstContentfulPaint: Ms | null;
  /** Requests to known ad hosts made by the top frame. */
  adResources: number;
  adBytes: number;
  totalResources: number;
  /** Interventions the browser reported to the top frame (e.g. heavy ad removals in same-origin frames). */
  interventions: { id: string; message: string }[];
  /** Null when the page does not mark its main content clearly. Absent in snapshots older than 0.2.0. */
  content?: ContentArea | null;
  /** Players outside GPT slots that stay on screen: they may show an ad or the site's own video. */
  stickyVideos?: number;
}

export interface Snapshot {
  schema: typeof SCHEMA;
  tool: typeof TOOL;
  version: string;
  url: string;
  title: string;
  capturedAt: string;
  /** How long after navigation start the snapshot was taken. */
  at: Ms;
  /** True when the recorder was installed before the first ad request, so event timings are complete. */
  recordedFromLoad: boolean;
  viewport: { width: number; height: number };
  gpt: GptSnapshot | null;
  prebid: PrebidSnapshot[];
  consent: ConsentSnapshot;
  page: PageSnapshot;
}

export type Severity = "error" | "warning" | "info";
export type Area = "gpt" | "prebid" | "consent" | "page";

export interface Finding {
  severity: Severity;
  area: Area;
  code: string;
  message: string;
  slot?: string;
  fix?: string;
  /** True when the rule is a judgement call, not something the page states outright. */
  assumption?: boolean;
}

export interface SlotRow {
  elementId: string;
  adUnitPath: string;
  sizes: string;
  rendered: string;
  status: "filled" | "empty" | "not requested" | "unknown";
  lineItemId: number | null;
  creativeId: number | null;
  backfill: boolean;
  /** Ad request sent → creative injected. Null when the recorder was not running from page load. */
  renderMs: Ms | null;
  /** Ad request sent → creative fully loaded. */
  loadMs: Ms | null;
  keyValues: string;
  prebidWinner: string;
}

export interface UnitRow {
  code: string;
  auctionId: string;
  bidders: BidderResult[];
  winner: BidderResult | null;
  /** Why the winner won, and what the ad server did with it. */
  why: string;
  outcome: "rendered" | "lost in ad server" | "no bids" | "sent to ad server" | "not sent";
}

export interface Report {
  verdict: string;
  ok: boolean;
  url: string;
  capturedAt: string;
  recordedFromLoad: boolean;
  summary: {
    slots: number;
    filled: number;
    empty: number;
    auctions: number;
    bidders: number;
    timeouts: number;
    cls: number;
    adCls: number;
    /** Ad height as a share of the main content's height; null when it cannot be measured. */
    adDensity: number | null;
    firstAdRequestMs: Ms | null;
    firstAdRenderMs: Ms | null;
    consent: string;
    demand: "personalised" | "non-personalised" | "limited" | "unknown";
  };
  slots: SlotRow[];
  units: UnitRow[];
  findings: Finding[];
  notes: string[];
}
