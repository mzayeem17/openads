// Known answers on real ad code, in real Chrome. Each page is built with a fault (or without one), and the
// findings expected from it are written next to it. Needs the internet; not part of CI.
//
//   npm run e2e:real              all cases
//   npm run e2e:real -- name      cases whose name contains "name"
import assert from "node:assert/strict";
import { chromium } from "playwright";
import { startRealServer } from "./real-stack.mjs";

const { analyze } = await import("../dist/index.js");
const [only = "", ...flags] = process.argv.slice(2);
const { CASES } = await import(process.env.CASES ?? "./real-case-list.mjs");

const names = Object.keys(CASES).filter((n) => new RegExp(only).test(n));
const server = await startRealServer(CASES);
const origin = `http://localhost:${server.address().port}`;
const browser = await chromium.launch({ channel: "chromium" });

/** What the page's own ad libraries say, read without the debugger. */
function direct() {
  const gt = window.googletag;
  const slots = gt?.apiReady ? gt.pubads().getSlots() : [];
  const pb = (window._pbjsGlobals ?? []).map((n) => window[n]).filter((p) => p?.getBidResponses);
  const flat = (map) => Object.values(map).flatMap((x) => x.bids ?? []);
  return {
    slots: slots.map((s) => [
      s.getSlotElementId(),
      s.getAdUnitPath(),
      s.getResponseInformation()?.lineItemId ?? null,
      s.getResponseInformation()?.creativeId ?? null,
    ]),
    bids: pb
      .flatMap((p) => flat(p.getBidResponses()).map((b) => `${b.adUnitCode} ${b.bidderCode} ${b.cpm}`))
      .sort(),
    won: pb.flatMap((p) => p.getAllWinningBids().map((b) => `${b.adUnitCode} ${b.bidderCode}`)).sort(),
  };
}

function fromSnapshot(s) {
  const units = s.prebid.flatMap((p) => p.auctions.flatMap((a) => a.units));
  const pick = (f, text) => units.flatMap((u) => u.bidders.filter(f).map((b) => text(u, b))).sort();
  return {
    slots: (s.gpt?.slots ?? []).map((x) => [
      x.elementId,
      x.adUnitPath,
      x.response?.lineItemId ?? null,
      x.response?.creativeId ?? null,
    ]),
    bids: pick(
      (b) => b.status === "bid",
      (u, b) => `${u.code} ${b.bidder} ${b.cpm}`,
    ),
    won: pick(
      (b) => b.won,
      (u, b) => `${u.code} ${b.bidder}`,
    ),
  };
}

/** Facts that follow from how the page was built, so the cases need not repeat them. */
function given(c) {
  const out = [];
  if (!c.cmp && !c.gpp) out.push("no-cmp");
  if (!c.hb) out.push("no-prebid");
  if (c.gpt?.off) out.push("no-gpt");
  return out;
}

async function run(name) {
  const c = CASES[name];
  const context = await browser.newContext({ viewport: { width: 1000, height: 900 } });
  try {
    const page = await context.newPage();
    if (!c.late) await page.addInitScript({ path: "dist/extension/collector.js" });
    if (c.block) await page.route(`**/${c.block}`, (r) => r.abort());
    if (c.ads === "abort") await page.route("**/gampad/ads*", (r) => r.abort());
    else if (c.ads)
      await page.route("**/gampad/ads*", (r) => setTimeout(() => r.continue().catch(() => {}), c.ads));
    await page.goto(`${origin}/${encodeURIComponent(name)}`);
    await page.waitForTimeout(c.settle ?? 4000);
    if (c.late) await page.addScriptTag({ path: "dist/extension/collector.js" });
    const snapshot = await page.evaluate(() => window.__openadsAdDebugger.snapshot());
    const truth = await page.evaluate(direct);
    const report = analyze(snapshot);
    const got = {
      codes: [...new Set(report.findings.map((f) => f.code))].sort(),
      status: Object.fromEntries(report.slots.map((s) => [s.elementId, s.status])),
      outcome: Object.fromEntries(report.units.map((u) => [u.code, u.outcome])),
      demand: report.summary.demand,
    };
    if (flags.includes("--show")) console.log(name, JSON.stringify({ got, snapshot }, null, 1));
    const want = [...given(c), ...(c.find?.split(" ") ?? [])];
    const allowed = c.maybe?.split(" ") ?? [];
    assert.deepEqual(
      got.codes.filter((x) => want.includes(x) || !allowed.includes(x)),
      [...new Set(want)].sort(),
    );
    for (const key of ["status", "outcome", "demand"]) if (c[key]) assert.deepEqual(got[key], c[key], key);
    if (!c.skipDirect) assert.deepEqual(fromSnapshot(snapshot), truth);
    return null;
  } catch (e) {
    return e.message;
  } finally {
    await context.close();
  }
}

let wrong = 0;
const queue = [...names];
await Promise.all(
  Array.from({ length: 6 }, async () => {
    for (let name = queue.shift(); name; name = queue.shift()) {
      const problem = await run(name);
      if (!problem) continue;
      wrong += 1;
      console.log(`WRONG ${name}: ${problem}`);
    }
  }),
);
await browser.close();
server.close();
console.log(`${names.length - wrong} of ${names.length} right`);
process.exitCode = wrong ? 1 : 0;
