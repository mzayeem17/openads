/** Problems found by the real-Chrome cases (scripts/real-case-list.mjs), kept here so CI catches them too. */
import { describe, expect, it } from "vitest";
import { analyze, LIMITS } from "../src/core/analyze.js";
import { bidders, codes, pb, slot, snap } from "./helpers.js";

describe("found on real pages", () => {
  it("a bid whose key-values were never set is reported even when another ad filled the slot", () => {
    const forgotten = snap((s) => {
      pb(s).auctions[0]!.units[0]!.targeting = {};
      for (const b of bidders(s)) b.won = false;
      for (const k of Object.keys(slot(s).targeting)) if (k.startsWith("hb_")) delete slot(s).targeting[k];
    });
    expect(analyze(forgotten).units[0]!.outcome).toBe("not sent");
    expect(codes(forgotten)).toContain("targeting-not-set");
    // Pages that clear the key-values after the request did send them: Prebid's own event says so.
    const cleared = snap((s) => {
      for (const b of bidders(s)) b.won = false;
      for (const k of Object.keys(slot(s).targeting)) if (k.startsWith("hb_")) delete slot(s).targeting[k];
    });
    expect(analyze(cleared).units[0]!.outcome).toBe("lost in ad server");
  });

  it("a failed ad request is not called an empty slot", () => {
    const failed = snap((s) => {
      slot(s).response!.isEmpty = true;
      slot(s).timing = { requested: 500, renderEnded: 503 };
    });
    expect(codes(failed)).toContain("slot-no-response");
    expect(codes(failed)).not.toContain("slot-empty");
    expect(analyze(failed).slots[0]!.status).toBe("unknown");
  });

  it("a request that hangs is reported only once it is slow", () => {
    const waiting = (ms: number) =>
      codes(
        snap((s) => {
          slot(s).response = null;
          slot(s).timing = { requested: 500 };
          s.at = 500 + ms;
        }),
      );
    expect(waiting(LIMITS.slowRenderMs)).not.toContain("slot-no-response");
    expect(waiting(LIMITS.slowRenderMs + 1)).toContain("slot-no-response");
  });

  it("a silent CMP is not also called missing", () => {
    const silent = codes(
      snap((s) => (s.consent = { tcf: null, gpp: null, usPrivacy: null, timedOut: ["__tcfapi"] })),
    );
    expect(silent).toContain("cmp-no-answer");
    expect(silent).not.toContain("no-cmp");
  });

  it("US Privacy opt-out", () => {
    const usp = (v: string) =>
      snap((s) => (s.consent = { tcf: null, gpp: null, usPrivacy: v, timedOut: [] }));
    expect(codes(usp("1YYN"))).toContain("us-privacy-opt-out");
    expect(analyze(usp("1YYN")).summary.demand).toBe("non-personalised");
    for (const v of ["1YNN", "1---", "1YN-"]) expect(codes(usp(v))).not.toContain("us-privacy-opt-out");
  });
});
