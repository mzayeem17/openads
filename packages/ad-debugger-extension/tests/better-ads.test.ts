/**
 * Known answers for the Better Ads check (January 2026 standards), written from betterads.org before the check ran.
 * Each page has a main content area 1,000 px high from 100 px down, so a 250 px ad is 25 %.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { install, snapshot, type Win } from "../src/collector/collect.js";
import { analyze } from "../src/core/analyze.js";
import type { ContentArea, GptSlot, Snapshot } from "../src/core/types.js";
import { slot, snap } from "./helpers.js";

interface Ad {
  size?: string;
  /** Element size when it differs from the creative. */
  box?: [number, number];
  top?: number;
  sticky?: boolean;
  video?: boolean;
  header?: boolean;
  empty?: boolean;
  hidden?: boolean;
  pending?: boolean;
}
interface Page {
  mobile?: boolean;
  content?: ContentArea | null;
  players?: number;
}
const AREA: ContentArea = { top: 100, height: 1000, source: "article" };
const D = "better-ads-density";
const V = "better-ads-density-sticky-video";
const L = "better-ads-sticky-video-large-ad";
const HAND = "better-ads-check-by-hand";

function page(ads: Ad[], p: Page = {}): Snapshot {
  return snap((s) => {
    const base = slot(s);
    s.gpt!.slots = ads.map((a, i): GptSlot => {
      const size = a.size ?? "300x250";
      const [w, h] = a.box ?? (size.split("x").map(Number) as [number, number]);
      const copy = structuredClone(base);
      copy.elementId = `ad-${i}`;
      copy.response = a.pending ? null : { ...base.response!, size, isEmpty: a.empty ?? false };
      copy.element = {
        ...base.element,
        width: w,
        height: h,
        top: a.top ?? 200,
        visible: !a.hidden,
        sticky: a.sticky ?? false,
        video: a.video ?? false,
        outsideContent: a.header ?? false,
      };
      return copy;
    });
    s.viewport = p.mobile ? { width: 390, height: 800 } : { width: 1280, height: 800 };
    s.page.content = p.content === undefined ? AREA : p.content;
    s.page.stickyVideos = p.players ?? 0;
  });
}
const ad = (n: number, a: Ad = {}): Ad[] => Array.from({ length: n }, () => a);
const player: Ad = { size: "400x225", sticky: true, video: true };
const mobile: Page = { mobile: true };

/** name, ads, page, expected finding, expected density */
type Case = [string, Ad[], Page, string, number | null];

const FIRST: Case[] = [
  ["one ad", ad(1), {}, "", 0.25],
  ["half is allowed", ad(2), {}, "", 0.5],
  ["three quarters", ad(3), {}, D, 0.75],
  ["just over half", [...ad(2), { size: "320x50" }], {}, D, 0.55],
  ["no ads", [], {}, "", 0],
  ["empty slots do not count", [...ad(1), ...ad(2, { empty: true })], {}, "", 0.25],
  ["hidden slots do not count", [...ad(1), ...ad(2, { hidden: true })], {}, "", 0.25],
  ["ads below the content do not count", [...ad(1), ...ad(2, { top: 1500 })], {}, "", 0.25],
  ["ads above the content do not count", [...ad(1), { size: "728x90", top: 0 }], {}, "", 0.25],
  ["ads in the header do not count", [...ad(2), { size: "728x90", header: true }], {}, "", 0.5],
  ["a sticky ad counts once wherever it is", [...ad(2), { size: "728x90", top: 5000, sticky: true }], {}, D, 0.59],
  ["sticky video under 30 %", [player], {}, "", 0.23],
  ["sticky video over 30 %", [...ad(1), player], {}, V, 0.48],
  ["sticky video over 50 %", [...ad(2), player], {}, D, 0.73],
  ["video that scrolls away", [...ad(1), { ...player, sticky: false }], {}, "", 0.48],
  ["sticky banner is not a video", [...ad(1), { size: "728x90", sticky: true }], {}, "", 0.34],
  ["unknown player over 30 %", [...ad(1), { size: "728x90" }], { players: 1 }, HAND, 0.34],
  ["unknown player under 30 %", ad(1), { players: 1 }, "", 0.25],
  ["mobile one ad", ad(1), mobile, "", 0.25],
  ["mobile over 30 %", [...ad(1), { size: "320x100" }], mobile, D, 0.35],
  ["mobile 30 % is allowed", [...ad(1), { size: "320x50" }], mobile, "", 0.3],
  ["mobile sticky video alone", [player], mobile, HAND, 0.23],
  ["mobile unknown player", ad(1), { mobile: true, players: 1 }, HAND, 0.25],
  ["content not marked", ad(1), { content: null }, HAND, null],
  ["content not marked and no ads", [], { content: null }, "", null],
]; // prettier-ignore

const LONG: ContentArea = { top: 100, height: 10_000, source: "main" };
const HELD_BACK: Case[] = [
  ["long page", ad(8), { content: LONG }, "", 0.2],
  ["long page full of ads", ad(21), { content: LONG }, D, 0.53],
  ["short page, one half-page ad", [{ size: "300x600" }], {}, D, 0.6],
  ["very short page", ad(1), { content: { ...AREA, height: 300 } }, D, 0.83],
  ["fluid ad uses its box", [{ size: "0x0", box: [600, 400] }], {}, "", 0.4],
  ["1x1 creative uses its box", [{ size: "1x1", box: [300, 600] }], {}, D, 0.6],
  ["tall wrapper around a small ad", [{ size: "300x250", box: [300, 900] }], {}, "", 0.25],
  ["not answered yet", [...ad(1), ...ad(2, { pending: true })], {}, "", 0.25],
  ["ad crossing the end of the content", [...ad(2), { top: 1090 }], {}, "", 0.5],
  ["ad mostly inside", [...ad(2), { top: 900 }], {}, D, 0.75],
  ["ad before a page further down", ad(3, { top: 200 }), { content: { ...AREA, top: 900 } }, "", 0],
  ["sidebar ads count", [...ad(1), { size: "160x600" }], {}, D, 0.85],
  ["hidden sticky video", [...ad(1), { size: "728x90" }, { ...player, hidden: true }], {}, "", 0.34],
  ["empty sticky video", [...ad(1), { size: "728x90" }, { ...player, empty: true }], {}, "", 0.34],
  ["sticky video, exactly 30 %", [{ ...player, size: "400x300" }], {}, "", 0.3],
  ["sticky video, long page", [...ad(8), player], { content: LONG }, "", 0.22],
  ["known video beats unknown player", [...ad(1), player], { players: 1 }, V, 0.48],
  ["unknown player over 50 %", ad(3), { players: 1 }, D, 0.75],
  ["header ad with content on top of it", ad(3, { header: true }), {}, "", 0],
  ["mobile, half the page", ad(2), mobile, D, 0.5],
  ["mobile, large ad alone on a long page", [{ size: "300x600" }], { mobile: true, content: LONG }, "", 0.06],
  ["mobile, sticky video and large ad", [player, { size: "300x600" }], { mobile: true, content: LONG }, L, 0.08],
  ["mobile, sticky video and larger ad", [player, { size: "320x640" }], { mobile: true, content: LONG }, L, 0.09],
  ["mobile, sticky video and narrow tall ad", [player, { size: "160x600" }], { mobile: true, content: LONG }, HAND, 0.08],
  ["mobile, sticky video and 300x250", [player, ...ad(1)], { mobile: true, content: LONG }, HAND, 0.05],
  ["mobile, sticky banner and large ad", [{ size: "320x50", sticky: true }, { size: "300x600" }], { mobile: true, content: LONG }, "", 0.07],
  ["mobile, video in the page and large ad", [{ ...player, sticky: false }, { size: "300x600" }], { mobile: true, content: LONG }, "", 0.08],
  ["mobile, both problems", [player, { size: "300x600" }], mobile, `${D} ${L}`, 0.83],
  ["mobile, no marked content but a pair", [player, { size: "300x600" }], { mobile: true, content: null }, `${HAND} ${L}`, null],
  ["desktop, sticky video and large ad on a long page", [player, { size: "300x600" }], { content: LONG }, "", 0.08],
]; // prettier-ignore

function check([, ads, p, want, density]: Case): void {
  const r = analyze(page(ads, p));
  const got = r.findings.filter((f) => f.code.startsWith("better-ads")).map((f) => f.code);
  expect(got.sort().join(" ")).toBe(want);
  expect(r.summary.adDensity).toBe(density);
}

describe("Better Ads, first set", () => {
  it.each(FIRST)("%s", (...c) => check(c));
});
describe("Better Ads, held back", () => {
  it.each(HELD_BACK)("%s", (...c) => check(c));
  it("says nothing about a snapshot from before 0.1.2", () => {
    const s = page(ad(3));
    delete s.page.content;
    expect(analyze(s).findings.some((f) => f.code.startsWith("better-ads"))).toBe(false);
    expect(analyze(s).summary.adDensity).toBeNull();
  });
});

describe("what the collector reads", () => {
  const win = window as unknown as Win;
  /** happy-dom has no layout, so each element carries its own box in data-box="top,height". */
  async function read(html: string): Promise<Snapshot> {
    document.body.innerHTML = html;
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      const [top, height] = (this.getAttribute("data-box") ?? "0,0").split(",").map(Number) as [
        number,
        number,
      ];
      return { top, height, width: height ? 300 : 0, left: 0, right: 300, bottom: top + height } as DOMRect;
    });
    const ids = [...document.querySelectorAll("[id^=ad]")].map((e) => e.id);
    (win as Record<string, unknown>).googletag = {
      apiReady: true,
      pubads: () => ({ getSlots: () => ids.map((id) => ({ getSlotElementId: () => id })) }),
    };
    return snapshot(win, install(win));
  }
  afterEach(() => {
    vi.restoreAllMocks();
    delete (win as Record<string, unknown>).googletag;
    document.body.innerHTML = "";
  });
  const area = async (html: string) => (await read(html)).page.content;

  it("finds the main content", async () => {
    expect(await area(`<main data-box="90,2000"><article data-box="120,1800"></article></main>`)).toEqual({
      top: 120, height: 1800, source: "article",
    }); // prettier-ignore
    expect(await area(`<main data-box="90,2000"><article data-box="120,300"></article></main>`)).toMatchObject({
      height: 2000, source: "main",
    }); // prettier-ignore
    const cards = `<article data-box="100,900"></article><article data-box="1000,900"></article>`;
    expect(await area(`<main data-box="90,2000">${cards}</main>`)).toMatchObject({ source: "main" });
    expect(await area(cards)).toBeNull();
    expect(await area(`<div role="main" data-box="5,700"></div>`)).toMatchObject({ top: 5, height: 700 });
    expect(await area(`<main data-box="0,0"></main><div data-box="0,900"></div>`)).toBeNull();
    expect(await area(`<main data-box="0,500"></main><main data-box="500,500"></main>`)).toBeNull();
  });

  it("knows sticky slots, videos and the site header", async () => {
    const s = await read(`
      <header><div id="ad-head" data-box="0,90"></div></header>
      <article data-box="100,900"><header><div id="ad-in" data-box="120,250"><video></video></div></header></article>
      <div style="position:fixed"><p><span id="ad-fixed" data-box="700,90"></span></p></div>
      <div id="ad-rail" style="position:sticky" data-box="100,600"></div>`);
    const el = Object.fromEntries(s.gpt!.slots.map((x) => [x.elementId, x.element]));
    expect(el["ad-head"]).toMatchObject({ sticky: false, video: false, outsideContent: true });
    expect(el["ad-in"]).toMatchObject({ sticky: false, video: true, outsideContent: false });
    expect(el["ad-fixed"]).toMatchObject({ sticky: true, outsideContent: false });
    expect(el["ad-rail"]!.sticky).toBe(true);
  });

  it("counts players that stay on screen outside the slots", async () => {
    const s = await read(`
      <div style="position:fixed"><video data-box="500,200"></video><video data-box="0,0"></video></div>
      <video data-box="10,200"></video>
      <div id="ad-1" style="position:fixed"><video data-box="10,200"></video></div>`);
    expect(s.page.stickyVideos).toBe(1);
  });
});
