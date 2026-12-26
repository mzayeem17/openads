/** Turn a Snapshot into a Report: a verdict, the evidence tables and a list of findings. */

import type {
  Auction,
  AuctionUnit,
  BidderResult,
  Finding,
  GptSlot,
  KeyValues,
  Report,
  SlotRow,
  Snapshot,
  UnitRow,
} from "./types.js";

/** Thresholds. The Core Web Vitals and heavy-ad numbers are Chrome's; the rest are judgement calls. */
export const LIMITS = {
  clsGood: 0.1,
  clsPoor: 0.25,
  slotShift: 0.02,
  heavyAdBytes: 4 * 1024 * 1024,
  heavyAdCpuMs: 15_000,
  adLongTaskMs: 1_000,
  slowRenderMs: 2_500,
  lateFirstRequestMs: 4_000,
  timeoutLowMs: 500,
  timeoutHighMs: 3_000,
  /** Better Ads Standards, January 2026. */
  densityDesktop: 0.5,
  densityStickyVideo: 0.3,
  densityMobile: 0.3,
  mobileWidth: 768,
} as const;

const SEVERITY_ORDER = { error: 0, warning: 1, info: 2 } as const;
const GOOGLE_CONSENT_PURPOSES = [1, 3, 4];
const GOOGLE_BASIC_PURPOSES = [2, 7, 9, 10];
export const SENSITIVE_KEY = /ppid|email|e-?mail|user_?id|uid|idfa|gaid|hashed|puid|customer/i;
const FLEXIBLE_SIZES = new Set(["fluid", "1x1", "0x0"]);

type Add = (f: Finding) => void;

export function analyze(s: Snapshot): Report {
  const findings: Finding[] = [];
  const add: Add = (f) => findings.push(f);
  const notes: string[] = [];

  const units = unitRows(s);
  const slots = (s.gpt?.slots ?? []).map((slot) => slotRow(slot, units));
  const demand = checkConsent(s, add);
  checkGpt(s, slots, add);
  checkPrebid(s, units, add);
  const adCls = checkPage(s, add);
  const adDensity = checkBetterAds(s, add);

  if (!s.recordedFromLoad) {
    notes.push(
      "The debugger was opened after the page loaded, so per-slot render times are not known. " +
        'Use "Record from page load" to reload the page and time every slot.',
    );
  }
  if (s.gpt?.slots.some((x) => x.element.iframe === "cross-origin")) {
    notes.push(
      "Creatives in cross-origin iframes (SafeFrame) cannot be weighed from the page, so heavy-ad checks " +
        "cover friendly iframes, long tasks and the interventions the browser reports.",
    );
  }

  findings.sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity]);
  const filled = slots.filter((r) => r.status === "filled").length;
  const empty = slots.filter((r) => r.status === "empty").length;
  const bidders = new Set(units.flatMap((u) => u.bidders.map((b) => b.bidder)));
  const timeouts = units.reduce((n, u) => n + u.bidders.filter((b) => b.status === "timeout").length, 0);
  const requests = s.gpt?.adRequests ?? [];
  const renders = (s.gpt?.slots ?? []).map((x) => x.timing.renderEnded).filter((x) => x !== undefined);

  const summary: Report["summary"] = {
    slots: slots.length,
    filled,
    empty,
    auctions: s.prebid.reduce((n, p) => n + p.auctions.length, 0),
    bidders: bidders.size,
    timeouts,
    cls: round(s.page.cls, 3),
    adCls: round(adCls, 3),
    adDensity: adDensity === null ? null : round(adDensity, 2),
    firstAdRequestMs: requests.length ? Math.round(Math.min(...requests.map((r) => r.start))) : null,
    firstAdRenderMs: renders.length ? Math.round(Math.min(...renders)) : null,
    consent: consentLabel(s),
    demand,
  };
  const errors = findings.filter((f) => f.severity === "error").length;
  const warnings = findings.filter((f) => f.severity === "warning").length;
  return {
    verdict: verdict(s, summary, findings, errors, warnings),
    ok: errors === 0,
    url: s.url,
    capturedAt: s.capturedAt,
    recordedFromLoad: s.recordedFromLoad,
    summary,
    slots,
    units,
    findings,
    notes,
  };
}

function verdict(
  s: Snapshot,
  sum: Report["summary"],
  findings: Finding[],
  errors: number,
  warnings: number,
): string {
  if (!s.gpt && !s.prebid.length) {
    return "No ad stack found: the page has no Google Publisher Tag and no Prebid.js (or they have not loaded yet).";
  }
  const fill = sum.slots ? `${sum.filled} of ${sum.slots} slots filled` : "no GPT slots";
  const first = findings[0];
  if (errors && first) {
    const more = errors + warnings - 1;
    return `${errors} error${errors === 1 ? "" : "s"}, ${warnings} warning${warnings === 1 ? "" : "s"} (${fill}). Start here: ${first.message}${more > 0 ? ` (+${more} more)` : ""}`;
  }
  if (warnings && first) {
    return `No errors, ${warnings} warning${warnings === 1 ? "" : "s"} (${fill}). Start here: ${first.message}`;
  }
  return `Looks healthy: ${fill}, CLS ${sum.cls}, consent: ${sum.consent}.`;
}

// --- tables ----------------------------------------------------------------------------------------

/** Mask values of key-values that usually hold a user identifier, so a pasted report does not leak one. */
export function showKeyValues(kv: KeyValues, redact = true): string {
  return Object.entries(kv)
    .filter(([, v]) => v.length)
    .map(([k, v]) => `${k}=${redact && SENSITIVE_KEY.test(k) ? "[hidden]" : v.join(",")}`)
    .join("; ");
}

function unitRows(s: Snapshot): UnitRow[] {
  const rows: UnitRow[] = [];
  for (const p of s.prebid) {
    for (const a of p.auctions) {
      for (const u of a.units) rows.push(unitRow(s, a, u));
    }
  }
  return rows;
}

/** Deals first, then price: the order Prebid's default targeting uses to pick hb_bidder. */
function best(bids: BidderResult[]): BidderResult | null {
  const live = bids.filter((b) => b.status === "bid" && b.cpm !== null);
  if (!live.length) return null;
  return [...live].sort((a, b) => (b.cpm ?? 0) - (a.cpm ?? 0))[0] ?? null;
}

function money(b: BidderResult): string {
  return `${(b.cpm ?? 0).toFixed(2)} ${b.currency ?? ""}`.trim();
}

export function slotForUnit(s: Snapshot, code: string): GptSlot | null {
  const slots = s.gpt?.slots ?? [];
  return slots.find((x) => x.elementId === code) ?? slots.find((x) => x.adUnitPath === code) ?? null;
}

function unitRow(s: Snapshot, a: Auction, u: AuctionUnit): UnitRow {
  const top = best(u.bidders);
  const won = u.bidders.find((b) => b.won) ?? null;
  const bids = u.bidders.filter((b) => b.status === "bid");
  const base = { code: u.code, auctionId: a.auctionId, bidders: u.bidders };
  if (!top) {
    const timeouts = u.bidders.filter((b) => b.status === "timeout").length;
    const why = u.bidders.length
      ? `No bids: ${u.bidders.length} bidder${u.bidders.length === 1 ? "" : "s"} called` +
        (timeouts ? `, ${timeouts} timed out` : "") +
        "."
      : "No bidders were called for this ad unit.";
    return { ...base, winner: null, why, outcome: "no bids" };
  }
  const others = bids.length - 1;
  const price = others > 0 ? `Highest of ${bids.length} bids at ${money(top)}` : `Only bid, at ${money(top)}`;
  const deal = top.dealId ? ` (deal ${top.dealId})` : "";
  if (won) {
    const beat =
      won === top ? price : `${money(won)} bid; Prebid's top bid was ${top.bidder} at ${money(top)}`;
    return {
      ...base,
      winner: won,
      why: `${won.bidder} won. ${beat}${deal}, and the ad server picked the Prebid line item, so it rendered.`,
      outcome: "rendered",
    };
  }
  const slot = slotForUnit(s, u.code);
  const sent = Object.keys(u.targeting).some((k) => k.startsWith("hb_"));
  const onSlot = slot ? Object.keys(slot.targeting).some((k) => k.startsWith("hb_")) : sent;
  const setAtAll = onSlot || Object.keys(u.targeting).length > 0;
  if (setAtAll && slot?.response && slot.response.isEmpty === false) {
    const li = slot.response.sourceAgnosticLineItemId ?? slot.response.lineItemId;
    const what = slot.response.isBackfill
      ? "backfill (AdX / Open Bidding)"
      : li
        ? `line item ${li}`
        : "another line item";
    return {
      ...base,
      winner: top,
      why:
        `${top.bidder} had Prebid's best bid. ${price}${deal}. The ad server served ${what} instead: it had a ` +
        "higher priority or a higher price than the Prebid line item.",
      outcome: "lost in ad server",
    };
  }
  if (!onSlot) {
    return {
      ...base,
      winner: top,
      why: `${top.bidder} had Prebid's best bid. ${price}${deal}, but its hb_ key-values are not on the ad request.`,
      outcome: "not sent",
    };
  }
  return {
    ...base,
    winner: top,
    why: `${top.bidder} had Prebid's best bid. ${price}${deal}. It was sent to the ad server; no render seen yet.`,
    outcome: "sent to ad server",
  };
}

/** GPT gives up on a failed request by reporting an empty slot, but no response was ever received. */
function requestFailed(slot: GptSlot): boolean {
  const t = slot.timing;
  return slot.response?.isEmpty === true && t.requested !== undefined && t.responseReceived === undefined;
}

function slotRow(slot: GptSlot, units: UnitRow[]): SlotRow {
  const r = requestFailed(slot) ? null : slot.response;
  const t = slot.timing;
  const status: SlotRow["status"] =
    r === null
      ? t.requested === undefined
        ? "not requested"
        : "unknown"
      : r.isEmpty === true
        ? "empty"
        : r.isEmpty === false || r.lineItemId !== null || r.sourceAgnosticLineItemId !== null
          ? "filled"
          : "unknown";
  const unit = [...units].reverse().find((u) => u.code === slot.elementId || u.code === slot.adUnitPath);
  const since = (end: number | undefined) =>
    end !== undefined && t.requested !== undefined ? Math.max(0, Math.round(end - t.requested)) : null;
  return {
    elementId: slot.elementId,
    adUnitPath: slot.adUnitPath,
    sizes: slot.sizes.join(", "),
    rendered:
      r?.size ??
      (slot.element.found && status === "filled" ? `${slot.element.width}x${slot.element.height}` : ""),
    status,
    lineItemId: r?.sourceAgnosticLineItemId ?? r?.lineItemId ?? null,
    creativeId: r?.sourceAgnosticCreativeId ?? r?.creativeId ?? null,
    backfill: r?.isBackfill === true,
    renderMs: since(t.renderEnded),
    loadMs: since(t.loaded),
    keyValues: showKeyValues(slot.targeting),
    prebidWinner: unit?.winner ? `${unit.winner.bidder} ${money(unit.winner)} (${unit.outcome})` : "",
  };
}

// --- GPT -------------------------------------------------------------------------------------------

function checkGpt(s: Snapshot, rows: SlotRow[], add: Add): void {
  const gpt = s.gpt;
  if (!gpt) {
    add({
      severity: "info",
      area: "gpt",
      code: "no-gpt",
      message: "Google Publisher Tag is not on this page.",
    });
    return;
  }
  if (!gpt.slots.length) {
    add({
      severity: "warning",
      area: "gpt",
      code: "no-slots",
      message:
        "GPT is loaded but no slots are defined. Ads cannot be requested until googletag.defineSlot runs.",
    });
    return;
  }
  const seen = new Map<string, number>();
  for (const [i, slot] of gpt.slots.entries()) {
    const row = rows[i];
    if (!row) continue;
    const id = slot.elementId;
    seen.set(id, (seen.get(id) ?? 0) + 1);
    if (!slot.element.found) {
      add({
        severity: "error",
        area: "gpt",
        code: "slot-div-missing",
        slot: id,
        message: `Slot ${id} (${slot.adUnitPath}) has no <div id="${id}"> on the page, so its ad has nowhere to render.`,
        fix: "Add the div, or define the slot only on pages that have it.",
      });
    }
    if (row.status === "not requested" && s.recordedFromLoad) {
      add({
        severity: "warning",
        area: "gpt",
        code: "slot-not-requested",
        slot: id,
        message: `Slot ${id} is defined but no ad was requested for it. googletag.display() or refresh() never ran for it.`,
        fix: "Call googletag.display(id), or refresh the slot if initial load is disabled.",
      });
    }
    const waited = slot.timing.requested === undefined ? 0 : s.at - slot.timing.requested;
    if (row.status === "unknown" && (requestFailed(slot) || waited > LIMITS.slowRenderMs)) {
      add({
        severity: "error",
        area: "gpt",
        code: "slot-no-response",
        slot: id,
        message: `Slot ${id} (${slot.adUnitPath}) was requested but no answer came back from the ad server.`,
        fix: "Look for blocked or failed gampad/ads requests in the network tab: an ad blocker, a content security policy or the network.",
      });
    }
    if (row.status === "empty") {
      const hb = Object.keys(slot.targeting).some((k) => k.startsWith("hb_"));
      add({
        severity: "warning",
        area: "gpt",
        code: "slot-empty",
        slot: id,
        message:
          `Slot ${id} (${slot.adUnitPath}) came back empty: no line item was eligible for sizes ${row.sizes || "?"}` +
          (hb ? ", even though a header bid was sent with the request." : "."),
        fix: "Check the ad unit path, sizes and key-values against the line items that should serve here.",
      });
    }
    if (row.status === "filled" && slot.element.found && !slot.element.visible) {
      add({
        severity: "warning",
        area: "gpt",
        code: "slot-hidden",
        slot: id,
        message: `Slot ${id} is filled but not visible (${slot.element.width}x${slot.element.height}). The impression counts but nobody can see it.`,
        fix: "Check the CSS on the slot's container (display, height, overflow).",
      });
    }
    const size = slot.response?.size;
    if (size && slot.sizes.length && !slot.sizes.includes(size) && !FLEXIBLE_SIZES.has(size)) {
      if (!slot.sizes.some((x) => FLEXIBLE_SIZES.has(x))) {
        add({
          severity: "info",
          area: "gpt",
          code: "size-not-defined",
          slot: id,
          message: `Slot ${id} rendered a ${size} creative, which is not one of its defined sizes (${row.sizes}).`,
          assumption: true,
        });
      }
    }
    if (row.renderMs !== null && row.renderMs > LIMITS.slowRenderMs) {
      add({
        severity: "warning",
        area: "gpt",
        code: "slow-render",
        slot: id,
        message: `Slot ${id} took ${row.renderMs} ms from ad request to render.`,
        assumption: true,
      });
    }
  }
  for (const [id, n] of seen) {
    if (n > 1) {
      add({
        severity: "error",
        area: "gpt",
        code: "duplicate-slot-div",
        slot: id,
        message: `${n} slots are defined for the same div (${id}). Only one of them can render.`,
        fix: "Destroy the old slot before defining a new one for the same div.",
      });
    }
  }
  const reqs = gpt.adRequests;
  const requested = gpt.slots.filter((x) => x.timing.requested !== undefined || x.response).length;
  if (reqs.length >= 3 && reqs.every((r) => r.slots <= 1) && requested >= 3) {
    add({
      severity: "info",
      area: "gpt",
      code: "no-single-request",
      message: `${reqs.length} separate ad requests were made, one per slot. Single Request Architecture is off, so roadblocks and competitive exclusions cannot be guaranteed.`,
      fix: "Call googletag.setConfig({ singleRequest: true }) before enabling services.",
    });
  }
  const first = reqs.length ? Math.min(...reqs.map((r) => r.start)) : null;
  if (first !== null && first > LIMITS.lateFirstRequestMs) {
    add({
      severity: "warning",
      area: "gpt",
      code: "late-first-request",
      message: `The first ad request left ${Math.round(first)} ms after the page started loading. Above-the-fold viewability suffers when ads start this late.`,
      assumption: true,
    });
  }
}

// --- Prebid ----------------------------------------------------------------------------------------

function checkPrebid(s: Snapshot, units: UnitRow[], add: Add): void {
  if (!s.prebid.length) {
    add({ severity: "info", area: "prebid", code: "no-prebid", message: "Prebid.js is not on this page." });
    return;
  }
  for (const p of s.prebid) {
    if (!p.auctions.length) {
      add({
        severity: "info",
        area: "prebid",
        code: "no-auction",
        message: `Prebid ${p.version ?? ""} (${p.global}) is loaded but has not run an auction yet.`.replace(
          "  ",
          " ",
        ),
      });
    }
    const t = p.bidderTimeout;
    if (t !== null && (t < LIMITS.timeoutLowMs || t > LIMITS.timeoutHighMs)) {
      add({
        severity: "info",
        area: "prebid",
        code: t < LIMITS.timeoutLowMs ? "timeout-low" : "timeout-high",
        message:
          t < LIMITS.timeoutLowMs
            ? `The Prebid timeout is ${t} ms. Most bidders need longer, so many bids will arrive too late.`
            : `The Prebid timeout is ${t} ms. Ads wait that long for slow bidders, which delays every slot.`,
        assumption: true,
      });
    }
    for (const f of p.renderFailures) {
      add({
        severity: "error",
        area: "prebid",
        code: "render-failed",
        ...(f.adUnitCode ? { slot: f.adUnitCode } : {}),
        message: `Prebid could not render ${f.bidder ?? "a"} bid${f.adUnitCode ? ` on ${f.adUnitCode}` : ""}: ${f.reason}${f.message ? ` (${f.message})` : ""}. The impression was lost after it was won.`,
      });
    }
    for (const i of p.interventions) {
      add({
        severity: "error",
        area: "page",
        code: "heavy-ad-removed",
        ...(i.adUnitCode ? { slot: i.adUnitCode } : {}),
        message: `The browser removed ${i.bidder ?? "a"} creative${i.adUnitCode ? ` on ${i.adUnitCode}` : ""} (${i.type}). Chrome unloads ads that use more than 4 MB of network or 15 s of CPU in 30 s.`,
        fix: "Report the creative to the bidder; ask them to block it.",
      });
    }
    for (const a of p.auctions) {
      for (const u of a.units) checkTiming(s, a, u, add);
    }
  }

  // Per bidder, across every auction.
  const stats = new Map<string, { called: number; timeouts: number; errors: number }>();
  for (const u of units) {
    for (const b of u.bidders) {
      const st = stats.get(b.bidder) ?? { called: 0, timeouts: 0, errors: 0 };
      st.called += 1;
      if (b.status === "timeout") st.timeouts += 1;
      if (b.status === "error") st.errors += 1;
      stats.set(b.bidder, st);
      if (b.status === "rejected") {
        add({
          severity: "warning",
          area: "prebid",
          code: "bid-rejected",
          slot: u.code,
          message: `Prebid rejected ${b.bidder}'s bid on ${u.code}${b.cpm !== null ? ` (${money(b)})` : ""}: ${b.rejectionReason ?? "no reason given"}.`,
        });
      }
    }
  }
  for (const [bidder, st] of stats) {
    if (st.timeouts) {
      add({
        severity: "warning",
        area: "prebid",
        code: "bidder-timeout",
        message: `${bidder} timed out in ${st.timeouts} of ${st.called} ad unit${st.called === 1 ? "" : "s"}. Its bids, if any, arrived too late to compete.`,
        fix: "Check the bidder's response times in your Prebid analytics; move slow bidders server-side or drop them.",
      });
    }
    if (st.errors) {
      add({
        severity: "warning",
        area: "prebid",
        code: "bidder-error",
        message: `${bidder}'s request failed in ${st.errors} of ${st.called} ad unit${st.called === 1 ? "" : "s"} (network or adapter error).`,
      });
    }
  }
  for (const u of units) {
    if (u.outcome === "no bids" && u.bidders.length) {
      add({
        severity: "warning",
        area: "prebid",
        code: "no-bids",
        slot: u.code,
        message: `${u.code}: ${u.why}`,
      });
    }
    if (u.outcome === "not sent") {
      add({
        severity: "error",
        area: "prebid",
        code: "targeting-not-set",
        slot: u.code,
        message: `${u.code}: ${u.why} The ad server never saw the bid.`,
        fix: "Call pbjs.setTargetingForGPTAsync() in the bidsBackHandler, before googletag.pubads().refresh().",
      });
    }
    if (s.gpt && !slotForUnit(s, u.code)) {
      add({
        severity: "warning",
        area: "prebid",
        code: "unit-without-slot",
        slot: u.code,
        message: `Prebid ad unit ${u.code} matches no GPT slot (by div id or ad unit path), so its bids cannot reach the ad server.`,
        fix: "Make the Prebid ad unit code equal the GPT slot's div id.",
      });
    }
  }
}

/** The classic race: the ad request leaves before the auction is over. */
function checkTiming(s: Snapshot, a: Auction, u: AuctionUnit, add: Add): void {
  const slot = slotForUnit(s, u.code);
  const requested = slot?.timing.requested;
  if (a.end === null || requested === undefined || slot === null) return;
  if (requested < a.end && slot.refreshCount <= 1) {
    add({
      severity: "error",
      area: "prebid",
      code: "ad-request-before-auction-end",
      slot: u.code,
      message: `The ad request for ${u.code} left at ${Math.round(requested)} ms, but its Prebid auction ended at ${Math.round(a.end)} ms. The bids could not compete in the ad server.`,
      fix: "Disable GPT's initial load and call refresh() from the bidsBackHandler.",
    });
  }
}

// --- consent ---------------------------------------------------------------------------------------

function consentLabel(s: Snapshot): string {
  const { tcf, gpp, usPrivacy } = s.consent;
  const parts: string[] = [];
  if (tcf)
    parts.push(
      tcf.gdprApplies === false
        ? "TCF (GDPR does not apply)"
        : tcf.hasTcString
          ? "TCF string present"
          : "TCF, no string yet",
    );
  if (gpp) parts.push(gpp.hasGppString ? "GPP string present" : "GPP, no string yet");
  if (usPrivacy) parts.push(`US Privacy ${usPrivacy}`);
  return parts.length ? parts.join("; ") : "no CMP found";
}

function checkConsent(s: Snapshot, add: Add): Report["summary"]["demand"] {
  const { tcf, gpp } = s.consent;
  const reqs = s.gpt?.adRequests ?? [];
  let demand: Report["summary"]["demand"] = "unknown";

  for (const api of s.consent.timedOut) {
    add({
      severity: "warning",
      area: "consent",
      code: "cmp-no-answer",
      message: `${api} exists but did not answer. Ad tags that wait for it will stall or run without consent.`,
    });
  }
  if (!tcf && !gpp && !s.consent.timedOut.length) {
    const needs = reqs.some((r) => r.gdpr === "1");
    add({
      severity: needs ? "error" : "info",
      area: "consent",
      code: "no-cmp",
      message: needs
        ? "The ad request says GDPR applies (gdpr=1), but no TCF CMP is on the page. Without a TC string Google serves Limited Ads only."
        : "No consent platform (TCF or GPP) found on this page. That is fine only where no consent law applies to the visitor.",
    });
  }

  if (tcf && tcf.gdprApplies !== false) {
    if (!tcf.hasTcString) {
      add({
        severity: "warning",
        area: "consent",
        code: "tcf-not-ready",
        message: `The CMP has no TC string yet (status: ${tcf.eventStatus ?? tcf.cmpStatus ?? "unknown"}). The visitor has not answered, so auctions run now have no consent.`,
        fix: "Make ad calls wait for the CMP (Prebid consentManagement, GPT waits by itself).",
      });
    } else {
      const has = (p: number) => tcf.purposeConsents.includes(p);
      const basic = (p: number) => has(p) || tcf.purposeLegitimateInterests.includes(p);
      const missingBasic = GOOGLE_BASIC_PURPOSES.filter((p) => !basic(p));
      if (!has(1)) {
        demand = "limited";
        add({
          severity: "error",
          area: "consent",
          code: "tcf-no-purpose-1",
          message:
            "The visitor did not consent to Purpose 1 (store and access information on a device). Google serves Limited Ads only, and Prebid's TCF control blocks bidders and user IDs.",
        });
      } else if (tcf.googleConsent === false) {
        demand = "limited";
        add({
          severity: "error",
          area: "consent",
          code: "tcf-google-not-consented",
          message:
            "Google (vendor 755) has no consent in the TC string. AdX and Open Bidding demand cannot serve; Limited Ads only.",
          fix: "Check that Google is in the CMP's vendor list.",
        });
      } else if (missingBasic.length) {
        demand = "limited";
        add({
          severity: "error",
          area: "consent",
          code: "tcf-basic-purposes-missing",
          message: `Purposes ${missingBasic.join(", ")} have neither consent nor legitimate interest. Google needs 2, 7, 9 and 10 for any non-limited ad.`,
        });
      } else if (GOOGLE_CONSENT_PURPOSES.some((p) => !has(p))) {
        demand = "non-personalised";
        const missing = GOOGLE_CONSENT_PURPOSES.filter((p) => !has(p));
        add({
          severity: "warning",
          area: "consent",
          code: "tcf-no-personalisation",
          message: `No consent for Purpose${missing.length > 1 ? "s" : ""} ${missing.join(" and ")} (personalised ads). Google serves non-personalised ads, which usually pay less.`,
        });
      } else {
        demand = "personalised";
      }
      if (tcf.tcfPolicyVersion !== null && tcf.tcfPolicyVersion < 5) {
        add({
          severity: "warning",
          area: "consent",
          code: "tcf-old-version",
          message: `The CMP reports tcfPolicyVersion ${tcf.tcfPolicyVersion}. TCF 2.3 (policy version 5) is required for strings created since 1 March 2026; Google can treat older ones as Limited Ads.`,
          fix: "Ask the CMP vendor to move this property to TCF 2.3.",
          assumption: true,
        });
      }
    }
    for (const p of s.prebid) {
      if (p.auctions.length && !p.consentManagement.includes("gdpr")) {
        add({
          severity: "warning",
          area: "consent",
          code: "prebid-no-consent-module",
          message: `GDPR applies, but Prebid (${p.global}) has no consentManagement config for TCF. Bidders get no TC string and most will not bid.`,
          fix: "Add the consentManagementTcf module and pbjs.setConfig({ consentManagement: { gdpr: { ... } } }).",
          assumption: true,
        });
      }
    }
  } else if (tcf && tcf.gdprApplies === false) {
    demand = "personalised";
  }

  if (gpp) {
    if (gpp.signalStatus !== null && gpp.signalStatus !== "ready") {
      add({
        severity: "warning",
        area: "consent",
        code: "gpp-not-ready",
        message: `The GPP signal is "${gpp.signalStatus}". Ad calls made now carry no usable GPP string.`,
      });
    }
    const out: string[] = [];
    for (const [section, fields] of Object.entries(gpp.optOuts)) {
      for (const [field, value] of Object.entries(fields)) if (value === 1) out.push(`${section}.${field}`);
    }
    if (out.length) {
      if (demand !== "limited") demand = "non-personalised";
      add({
        severity: "warning",
        area: "consent",
        code: "gpp-opt-out",
        message: `The visitor opted out (${out.join(", ")}). Buyers must restrict data use, so personalised demand does not bid.`,
      });
    } else if (demand === "unknown" && gpp.hasGppString) {
      demand = "personalised";
    }
  }

  // "1YYN": version, notice given, opted out of sale, LSPA.
  if (/^1.Y/i.test(s.consent.usPrivacy ?? "")) {
    if (demand !== "limited") demand = "non-personalised";
    add({
      severity: "warning",
      area: "consent",
      code: "us-privacy-opt-out",
      message: `The visitor opted out of the sale of their data (US Privacy ${s.consent.usPrivacy}). Personalised demand does not bid.`,
    });
  }

  for (const p of s.prebid) {
    if (p.biddersBlockedByConsent.length) {
      add({
        severity: "error",
        area: "consent",
        code: "prebid-bidders-blocked",
        message: `Prebid's TCF control blocked ${p.biddersBlockedByConsent.length} bidder${p.biddersBlockedByConsent.length === 1 ? "" : "s"} for lack of consent: ${p.biddersBlockedByConsent.join(", ")}.`,
        fix: "Check that each bidder is in the CMP's vendor list with the right GVL ID.",
      });
    }
    if (p.storageBlockedByConsent.length) {
      add({
        severity: "warning",
        area: "consent",
        code: "prebid-storage-blocked",
        message: `Prebid blocked device storage for: ${p.storageBlockedByConsent.join(", ")}. User ID modules among them cannot set IDs, which lowers bid rates.`,
      });
    }
  }

  // What actually went to the ad server beats what the CMP says.
  if (reqs.some((r) => r.ltd)) {
    demand = "limited";
    add({
      severity: "error",
      area: "consent",
      code: "limited-ads-request",
      message:
        "The ad request was sent with ltd=1 (Limited Ads). No cookies or IDs are used, so programmatic demand that needs them cannot serve.",
    });
  } else if (reqs.some((r) => r.npa)) {
    if (demand !== "limited") demand = "non-personalised";
    add({
      severity: "warning",
      area: "consent",
      code: "npa-request",
      message: "The ad request was sent with npa=1 (non-personalised ads).",
    });
  }
  if (reqs.some((r) => r.rdp)) {
    if (demand !== "limited") demand = "non-personalised";
    add({
      severity: "warning",
      area: "consent",
      code: "rdp-request",
      message: "The ad request was sent with rdp=1 (restricted data processing).",
    });
  }
  if (reqs.some((r) => r.gdpr === "1" && !r.hasConsentString)) {
    add({
      severity: "error",
      area: "consent",
      code: "request-without-consent-string",
      message: "An ad request went out with gdpr=1 but no gdpr_consent string.",
    });
  }
  return demand;
}

// --- page impact -----------------------------------------------------------------------------------

function checkPage(s: Snapshot, add: Add): number {
  const page = s.page;
  const bySlot = new Map<string, { value: number; resized: boolean }>();
  for (const sh of page.shifts) {
    if (!sh.slot) continue;
    const cur = bySlot.get(sh.slot) ?? { value: 0, resized: false };
    cur.value += sh.value;
    cur.resized ||= sh.slotResized;
    bySlot.set(sh.slot, cur);
  }
  const adCls = [...bySlot.values()].reduce((n, x) => n + x.value, 0);

  if (page.cls > LIMITS.clsGood) {
    const share = page.cls ? Math.round((adCls / page.cls) * 100) : 0;
    add({
      severity: page.cls > LIMITS.clsPoor ? "error" : "warning",
      area: "page",
      code: "high-cls",
      message: `Cumulative Layout Shift is ${round(page.cls, 3)} (good is ${LIMITS.clsGood} or less). Ad slots account for ${share} % of it.`,
    });
  }
  for (const [id, x] of bySlot) {
    if (x.value < LIMITS.slotShift) continue;
    const slot = s.gpt?.slots.find((g) => g.elementId === id);
    const reserved = slot?.element.reservedHeight;
    add({
      severity: "warning",
      area: "page",
      code: "slot-layout-shift",
      slot: id,
      message:
        `Slot ${id} shifted the layout by ${round(x.value, 3)}` +
        (reserved ? "." : ": its container reserves no height, so content jumps when the ad arrives."),
      fix: slot?.response?.size
        ? `Reserve the space with CSS, e.g. min-height: ${slot.response.size.split("x")[1] ?? "250"}px on #${id}.`
        : `Reserve the space with CSS min-height on #${id}.`,
    });
  }

  for (const slot of s.gpt?.slots ?? []) {
    const id = slot.elementId;
    if (slot.element.bytes !== null && slot.element.bytes > LIMITS.heavyAdBytes) {
      add({
        severity: "error",
        area: "page",
        code: "heavy-ad-network",
        slot: id,
        message: `The creative in ${id} loaded ${mb(slot.element.bytes)} MB. Chrome removes ads that use more than 4 MB of network before the user interacts.`,
        fix: `Report creative ${slot.response?.sourceAgnosticCreativeId ?? slot.response?.creativeId ?? "?"} to its buyer.`,
      });
    }
    if (slot.longTaskMs > LIMITS.heavyAdCpuMs) {
      add({
        severity: "error",
        area: "page",
        code: "heavy-ad-cpu",
        slot: id,
        message: `The creative in ${id} blocked the main thread for ${Math.round(slot.longTaskMs)} ms. Chrome removes ads that use 15 s of CPU in 30 s.`,
      });
    } else if (slot.longTaskMs > LIMITS.adLongTaskMs) {
      add({
        severity: "warning",
        area: "page",
        code: "ad-long-tasks",
        slot: id,
        message: `The creative in ${id} blocked the main thread for ${Math.round(slot.longTaskMs)} ms in long tasks.`,
        assumption: true,
      });
    }
  }
  for (const i of page.interventions) {
    add({
      severity: "error",
      area: "page",
      code: "browser-intervention",
      message: `The browser intervened (${i.id}): ${i.message}`,
    });
  }
  return adCls;
}

/** Ad density and sticky video, the parts of the Better Ads Standards a snapshot can show. */
function checkBetterAds(s: Snapshot, add: Add): number | null {
  const { content, stickyVideos } = s.page;
  if (content === undefined) return null; // a snapshot from before 0.1.2
  const ads = (s.gpt?.slots ?? []).filter(
    (x) => x.element.visible && x.element.height > 1 && x.response && x.response.isEmpty !== true,
  );
  const mobile = s.viewport.width > 0 && s.viewport.width < LIMITS.mobileWidth;
  const video = ads.find((x) => x.element.sticky && x.element.video);
  const maybeVideo = !video && !!stickyVideos;
  const base = { area: "page", assumption: true } as const;
  const byHand = (message: string) =>
    add({ ...base, severity: "info", code: "better-ads-check-by-hand", message });

  if (mobile && video) {
    const large = ads.find((x) => !x.element.sticky && x.element.width >= 300 && adHeight(x) >= 600);
    if (large) {
      add({
        ...base,
        severity: "warning",
        code: "better-ads-sticky-video-large-ad",
        slot: video.elementId,
        message: `A video ad in ${video.elementId} stays on screen while ${large.elementId} shows a large ad (300x600 or more). The Better Ads Standards list this pair for mobile.`,
        fix: "Drop one of the two on mobile.",
      });
    } else {
      byHand(
        `A video ad in ${video.elementId} stays on screen. The Better Ads Standards do not allow it on mobile if it starts in the page and pops out when scrolled away.`,
      );
    }
  } else if (mobile && maybeVideo) {
    byHand(
      "A video player stays on screen on mobile. If it shows an ad that pops out of the page, the Better Ads Standards do not allow it.",
    );
  }

  if (!content) {
    if (ads.length)
      byHand(
        "Ad density could not be measured: the page does not mark its main content with one article or main element.",
      );
    return null;
  }
  const end = content.top + content.height;
  const height = ads
    .filter((x) => {
      const middle = x.element.top + adHeight(x) / 2;
      return x.element.sticky || (!x.element.outsideContent && middle >= content.top && middle <= end);
    })
    .reduce((n, x) => n + adHeight(x), 0);
  const density = height / content.height;
  const share = `${round(density * 100, 1)} %`;
  const measured = `Ads take up ${share} of the height of the main content (GPT slots loaded so far; other ads would add to it).`;
  const fix = "Remove or shrink slots, or load them only on longer pages.";
  const limit = mobile ? LIMITS.densityMobile : LIMITS.densityDesktop;
  if (density > limit) {
    add({
      ...base,
      severity: "warning",
      code: "better-ads-density",
      message: `${measured} The Better Ads Standards allow ${limit * 100} % on ${mobile ? "mobile" : "desktop"}. Chrome can block ads on sites that fail them.`,
      fix,
    });
  } else if (!mobile && density > LIMITS.densityStickyVideo && video) {
    add({
      ...base,
      severity: "warning",
      code: "better-ads-density-sticky-video",
      slot: video.elementId,
      message: `${measured} With a video ad that stays on screen, the Better Ads Standards allow ${LIMITS.densityStickyVideo * 100} % on desktop.`,
      fix,
    });
  } else if (!mobile && density > LIMITS.densityStickyVideo && maybeVideo) {
    byHand(
      `${measured} That is over the ${LIMITS.densityStickyVideo * 100} % allowed on desktop if the video player that stays on screen shows ads.`,
    );
  }
  return density;
}

/** The creative's own height; the element's when the ad reported none (fluid, 1x1). */
function adHeight(slot: GptSlot): number {
  const reported = Number(slot.response?.size?.split("x")[1]);
  return reported > 1 ? reported : slot.element.height;
}

function round(n: number, places: number): number {
  const f = 10 ** places;
  return Math.round(n * f) / f;
}

function mb(bytes: number): string {
  return (bytes / (1024 * 1024)).toFixed(1);
}
