import { describe, expect, it } from "vitest";
import { analyze, showKeyValues } from "../src/core/analyze.js";
import { demoSnapshot } from "../src/core/demo.js";
import { bidders, codes, pb, slot, snap } from "./helpers.js";

describe("demo scenarios", () => {
  it("finds every planted problem on the broken page", () => {
    const r = analyze(demoSnapshot("broken"));
    const found = r.findings.map((f) => f.code);
    for (const code of [
      "slot-div-missing",
      "slot-not-requested",
      "slot-empty",
      "slow-render",
      "ad-request-before-auction-end",
      "bidder-timeout",
      "bid-rejected",
      "no-bids",
      "heavy-ad-removed",
      "prebid-bidders-blocked",
      "tcf-no-personalisation",
      "tcf-old-version",
      "npa-request",
      "high-cls",
      "slot-layout-shift",
      "ad-long-tasks",
    ]) {
      expect(found, code).toContain(code);
    }
    expect(r.ok).toBe(false);
    expect(r.verdict).toMatch(/^4 errors, 13 warnings \(3 of 5 slots filled\)\. Start here: /);
    expect(r.summary).toMatchObject({
      slots: 5,
      filled: 3,
      empty: 1,
      bidders: 4,
      timeouts: 3,
      demand: "non-personalised",
    });
    expect(r.summary.firstAdRequestMs).toBe(900);
    expect(r.findings[0]?.severity).toBe("error");
  });

  it("says a clean page is healthy", () => {
    const r = analyze(demoSnapshot("healthy"));
    expect(r.findings.filter((f) => f.severity !== "info")).toEqual([]);
    expect(r.ok).toBe(true);
    expect(r.verdict).toMatch(/^Looks healthy: 2 of 2 slots filled/);
    expect(r.summary.demand).toBe("personalised");
    expect(r.units.map((u) => u.outcome)).toEqual(["rendered", "rendered"]);
  });

  it("falls back to the broken scenario for an unknown name", () => {
    expect(demoSnapshot("nope").url).toBe(demoSnapshot("broken").url);
  });
});

describe("verdict", () => {
  it("reports a page with no ad stack", () => {
    const r = analyze(
      snap((s) => {
        s.gpt = null;
        s.prebid = [];
      }),
    );
    expect(r.verdict).toMatch(/^No ad stack found/);
    expect(r.findings.map((f) => f.code)).toEqual(expect.arrayContaining(["no-gpt", "no-prebid"]));
  });

  it("leads with warnings when there are no errors", () => {
    const r = analyze(snap((s) => (slot(s).response!.isEmpty = true)));
    expect(r.verdict).toMatch(/^No errors, 1 warning \(1 of 2 slots filled\)\. Start here: Slot div-top/);
  });

  it("notes when the debugger was opened after page load", () => {
    const r = analyze(snap((s) => (s.recordedFromLoad = false)));
    expect(r.notes.join(" ")).toMatch(/Record from page load/);
  });
});

describe("GPT checks", () => {
  it("no slots defined", () => expect(codes(snap((s) => (s.gpt!.slots = [])))).toContain("no-slots"));

  it("slot div missing", () =>
    expect(codes(snap((s) => (slot(s).element.found = false)))).toContain("slot-div-missing"));

  it("slot not requested, only when recorded from load", () => {
    const never = (s: ReturnType<typeof snap>) => {
      slot(s).response = null;
      slot(s).timing = {};
    };
    expect(codes(snap(never))).toContain("slot-not-requested");
    expect(
      codes(
        snap((s) => {
          never(s);
          s.recordedFromLoad = false;
        }),
      ),
    ).not.toContain("slot-not-requested");
  });

  it("empty slot mentions a header bid that was sent", () => {
    const r = analyze(snap((s) => (slot(s).response!.isEmpty = true)));
    expect(r.findings.find((f) => f.code === "slot-empty")?.message).toMatch(
      /even though a header bid was sent/,
    );
    expect(r.slots[0]?.status).toBe("empty");
  });

  it("status is unknown when a request was seen but no response", () => {
    const r = analyze(snap((s) => (slot(s).response = null)));
    expect(r.slots[0]?.status).toBe("unknown");
  });

  it("filled but hidden", () =>
    expect(codes(snap((s) => (slot(s).element.visible = false)))).toContain("slot-hidden"));

  it("rendered size not defined, unless the slot is fluid", () => {
    expect(codes(snap((s) => (slot(s).response!.size = "970x90")))).toContain("size-not-defined");
    expect(
      codes(
        snap((s) => {
          slot(s).response!.size = "970x90";
          slot(s).sizes.push("fluid");
        }),
      ),
    ).not.toContain("size-not-defined");
  });

  it("uses the element size when the response has none", () => {
    const r = analyze(snap((s) => (slot(s).response!.size = null)));
    expect(r.slots[0]?.rendered).toBe("728x90");
  });

  it("slow render", () =>
    expect(codes(snap((s) => (slot(s).timing.renderEnded = 9000)))).toContain("slow-render"));

  it("two slots on one div", () => {
    expect(codes(snap((s) => (slot(s, 1).elementId = "div-top")))).toContain("duplicate-slot-div");
  });

  it("one request per slot means single request is off", () => {
    const s = snap((x) => {
      x.gpt!.slots.push(structuredClone(slot(x)));
      slot(x, 2).elementId = "div-third";
      x.gpt!.adRequests = [0, 1, 2].map((i) => ({ ...x.gpt!.adRequests[0]!, start: 900 + i, slots: 1 }));
    });
    expect(codes(s)).toContain("no-single-request");
  });

  it("late first request", () => {
    expect(codes(snap((s) => (s.gpt!.adRequests[0]!.start = 6000)))).toContain("late-first-request");
  });
});

describe("Prebid checks", () => {
  it("loaded but no auction", () =>
    expect(codes(snap((s) => (pb(s).auctions = [])))).toContain("no-auction"));

  it("timeout too low or too high", () => {
    expect(codes(snap((s) => (pb(s).bidderTimeout = 200)))).toContain("timeout-low");
    expect(codes(snap((s) => (pb(s).bidderTimeout = 5000)))).toContain("timeout-high");
  });

  it("render failure and heavy-ad intervention", () => {
    const s = snap((x) => {
      pb(x).renderFailures.push({
        adUnitCode: "div-top",
        bidder: "brightpath",
        reason: "exception",
        message: "boom",
      });
      pb(x).renderFailures.push({ adUnitCode: null, bidder: null, reason: "noAd", message: "" });
      pb(x).interventions.push({ adUnitCode: null, bidder: null, type: "HeavyAdIntervention" });
    });
    const r = analyze(s);
    expect(r.findings.filter((f) => f.code === "render-failed")).toHaveLength(2);
    expect(r.findings.find((f) => f.code === "heavy-ad-removed")?.area).toBe("page");
  });

  it("rejected bid, bidder timeout and bidder error", () => {
    const s = snap((x) => {
      const b = bidders(x, 0);
      b[1] = { ...b[1]!, status: "rejected", rejectionReason: null, cpm: null };
      bidders(x, 1)[1]!.status = "timeout";
      bidders(x, 1).push({ ...bidders(x, 1)[1]!, bidder: "tidewater", status: "error" });
    });
    const r = analyze(s);
    expect(r.findings.find((f) => f.code === "bid-rejected")?.message).toMatch(/no reason given/);
    expect(r.findings.map((f) => f.code)).toEqual(expect.arrayContaining(["bidder-timeout", "bidder-error"]));
  });

  it("explains each outcome of a unit", () => {
    const lost = analyze(snap((s) => bidders(s, 0).forEach((b) => (b.won = false))));
    expect(lost.units[0]).toMatchObject({ outcome: "lost in ad server" });
    expect(lost.units[0]?.why).toMatch(/line item 6100000002 instead/);

    const backfill = analyze(
      snap((s) => {
        bidders(s, 0).forEach((b) => (b.won = false));
        slot(s).response!.isBackfill = true;
      }),
    );
    expect(backfill.units[0]?.why).toMatch(/backfill/);

    const other = analyze(
      snap((s) => {
        bidders(s, 0).forEach((b) => (b.won = false));
        slot(s).response!.lineItemId = slot(s).response!.sourceAgnosticLineItemId = null;
      }),
    );
    expect(other.units[0]?.why).toMatch(/another line item/);

    const pending = analyze(
      snap((s) => {
        bidders(s, 0).forEach((b) => (b.won = false));
        slot(s).response = null;
      }),
    );
    expect(pending.units[0]?.outcome).toBe("sent to ad server");

    const notSent = analyze(
      snap((s) => {
        bidders(s, 0).forEach((b) => (b.won = false));
        slot(s).response = null;
        slot(s).targeting = { pos: ["top"] };
      }),
    );
    expect(notSent.units[0]?.outcome).toBe("not sent");
    expect(notSent.findings.map((f) => f.code)).toContain("targeting-not-set");

    const none = analyze(snap((s) => (pb(s).auctions[0]!.units[0]!.bidders = [])));
    expect(none.units[0]?.why).toBe("No bidders were called for this ad unit.");

    const single = analyze(snap((s) => bidders(s, 1).pop()));
    expect(single.units[1]?.why).toMatch(/Only bid, at 1\.10 USD/);

    const lowWon = analyze(
      snap((s) => {
        bidders(s, 0)[0]!.won = false;
        bidders(s, 0)[1]!.won = true;
        bidders(s, 0)[0]!.dealId = "DEAL-1";
      }),
    );
    expect(lowWon.units[0]?.why).toMatch(
      /openlane won\. 1\.20 USD bid; Prebid's top bid was brightpath at 1\.80 USD \(deal DEAL-1\)/,
    );
  });

  it("no bids at all for a unit", () => {
    const s = snap((x) =>
      bidders(x, 0).forEach((b) => Object.assign(b, { status: "no-bid", cpm: null, won: false })),
    );
    expect(codes(s)).toContain("no-bids");
  });

  it("Prebid unit that matches no GPT slot, by id or path", () => {
    expect(codes(snap((s) => (pb(s).auctions[0]!.units[0]!.code = "div-unknown")))).toContain(
      "unit-without-slot",
    );
    const byPath = snap((s) => (pb(s).auctions[0]!.units[0]!.code = slot(s).adUnitPath));
    expect(codes(byPath)).not.toContain("unit-without-slot");
    expect(analyze(byPath).slots[0]?.prebidWinner).toMatch(/^brightpath 1\.80 USD/);
  });

  it("ad request before the auction ended, unless the slot was refreshed", () => {
    expect(codes(snap((s) => (slot(s).timing.requested = 500)))).toContain("ad-request-before-auction-end");
    expect(
      codes(
        snap((s) => {
          slot(s).timing.requested = 500;
          slot(s).refreshCount = 2;
        }),
      ),
    ).not.toContain("ad-request-before-auction-end");
  });
});

describe("consent checks", () => {
  it("CMP that never answers", () => {
    expect(codes(snap((s) => s.consent.timedOut.push("__tcfapi")))).toContain("cmp-no-answer");
  });

  it("no CMP: an error only when the request says GDPR applies", () => {
    const withGdpr = analyze(snap((s) => (s.consent.tcf = null)));
    expect(withGdpr.findings.find((f) => f.code === "no-cmp")?.severity).toBe("error");
    expect(withGdpr.summary.consent).toBe("no CMP found");
    const without = analyze(
      snap((s) => {
        s.consent.tcf = null;
        s.gpt!.adRequests.forEach((r) => (r.gdpr = "0"));
      }),
    );
    expect(without.findings.find((f) => f.code === "no-cmp")?.severity).toBe("info");
    expect(without.summary.demand).toBe("unknown");
  });

  it("visitor has not answered yet", () => {
    const r = analyze(snap((s) => (s.consent.tcf!.hasTcString = false)));
    expect(r.findings.map((f) => f.code)).toContain("tcf-not-ready");
    expect(r.summary.consent).toBe("TCF, no string yet");
  });

  it("maps consent to the demand Google can serve", () => {
    const demand = (mutate: Parameters<typeof snap>[0]) => {
      const r = analyze(snap(mutate));
      return [r.summary.demand, ...r.findings.filter((f) => f.area === "consent").map((f) => f.code)];
    };
    expect(demand((s) => (s.consent.tcf!.purposeConsents = [2, 3, 4]))).toEqual([
      "limited",
      "tcf-no-purpose-1",
    ]);
    expect(demand((s) => (s.consent.tcf!.googleConsent = false))).toEqual([
      "limited",
      "tcf-google-not-consented",
    ]);
    expect(
      demand((s) => {
        s.consent.tcf!.purposeConsents = [1, 3, 4];
        s.consent.tcf!.purposeLegitimateInterests = [2, 7];
      }),
    ).toEqual(["limited", "tcf-basic-purposes-missing"]);
    expect(demand((s) => (s.consent.tcf!.purposeConsents = [1, 2, 3, 7, 9, 10]))).toEqual([
      "non-personalised",
      "tcf-no-personalisation",
    ]);
    expect(demand((s) => (s.consent.tcf!.gdprApplies = false))).toEqual(["personalised"]);
  });

  it("old TCF policy version is flagged as a judgement call", () => {
    const f = analyze(snap((s) => (s.consent.tcf!.tcfPolicyVersion = 4))).findings.find(
      (x) => x.code === "tcf-old-version",
    );
    expect(f?.assumption).toBe(true);
  });

  it("Prebid without a consent module while GDPR applies", () => {
    expect(codes(snap((s) => (pb(s).consentManagement = [])))).toContain("prebid-no-consent-module");
  });

  it("GPP: not ready, opt-out, and ready with no opt-out", () => {
    const gpp = {
      gppVersion: "1.1",
      cmpStatus: "loaded",
      signalStatus: "ready",
      applicableSections: [7],
      hasGppString: true,
      optOuts: {},
    };
    const notReady = snap((s) => (s.consent.gpp = { ...gpp, signalStatus: "not ready" }));
    expect(codes(notReady)).toContain("gpp-not-ready");
    const optOut = analyze(
      snap((s) => {
        s.consent.tcf = null;
        s.consent.gpp = { ...gpp, optOuts: { usnat: { SaleOptOut: 1, SharingOptOut: 2 } } };
        s.consent.usPrivacy = "1YYN";
      }),
    );
    expect(optOut.findings.find((f) => f.code === "gpp-opt-out")?.message).toMatch(/usnat\.SaleOptOut\)/);
    expect(optOut.summary.demand).toBe("non-personalised");
    expect(optOut.summary.consent).toBe("GPP string present; US Privacy 1YYN");
    const fine = analyze(
      snap((s) => {
        s.consent.tcf = null;
        s.consent.gpp = gpp;
        s.gpt!.adRequests.forEach((r) => (r.gdpr = null));
      }),
    );
    expect(fine.summary.demand).toBe("personalised");
    const waiting = analyze(snap((s) => (s.consent.gpp = { ...gpp, hasGppString: false })));
    expect(waiting.summary.consent).toMatch(/GPP, no string yet/);
  });

  it("bidders and storage blocked by Prebid's TCF control", () => {
    const s = snap((x) => {
      pb(x).biddersBlockedByConsent = ["quietbox", "tidewater"];
      pb(x).storageBlockedByConsent = ["sharedId"];
    });
    expect(codes(s)).toEqual(expect.arrayContaining(["prebid-bidders-blocked", "prebid-storage-blocked"]));
  });

  it("what the ad request said wins over the CMP", () => {
    const ltd = analyze(snap((s) => (s.gpt!.adRequests[0]!.ltd = true)));
    expect(ltd.summary.demand).toBe("limited");
    expect(ltd.findings.map((f) => f.code)).toContain("limited-ads-request");
    const flags = analyze(
      snap((s) => {
        s.gpt!.adRequests[0]!.npa = true;
        s.gpt!.adRequests[0]!.rdp = true;
        s.gpt!.adRequests[0]!.hasConsentString = false;
      }),
    );
    expect(flags.summary.demand).toBe("non-personalised");
    expect(flags.findings.map((f) => f.code)).toEqual(
      expect.arrayContaining(["npa-request", "rdp-request", "request-without-consent-string"]),
    );
  });
});

describe("page impact checks", () => {
  it("high CLS is a warning, then an error", () => {
    const sev = (cls: number) =>
      analyze(snap((s) => (s.page.cls = cls))).findings.find((f) => f.code === "high-cls")?.severity;
    expect(sev(0.05)).toBeUndefined();
    expect(sev(0.15)).toBe("warning");
    expect(sev(0.4)).toBe("error");
  });

  it("layout shift caused by a slot, with and without reserved space", () => {
    const shift = { time: 1200, value: 0.12, slot: "div-top", slotResized: true };
    const reserved = analyze(snap((s) => s.page.shifts.push(shift)));
    expect(reserved.findings.find((f) => f.code === "slot-layout-shift")?.fix).toMatch(
      /min-height: 90px on #div-top/,
    );
    expect(reserved.summary.adCls).toBe(0.12);
    const unreserved = analyze(
      snap((s) => {
        s.page.shifts.push(shift, { ...shift, value: 0.001, slot: "div-mpu" });
        slot(s).element.reservedHeight = null;
        slot(s).response!.size = null;
      }),
    );
    const f = unreserved.findings.filter((x) => x.code === "slot-layout-shift");
    expect(f).toHaveLength(1);
    expect(f[0]?.message).toMatch(/reserves no height/);
    expect(f[0]?.fix).toBe("Reserve the space with CSS min-height on #div-top.");
  });

  it("heavy ads by network and CPU, long tasks and browser interventions", () => {
    const s = snap((x) => {
      slot(x).element.bytes = 6 * 1024 * 1024;
      slot(x).longTaskMs = 16_000;
      slot(x, 1).longTaskMs = 1500;
      x.page.interventions.push({ id: "HeavyAdIntervention", message: "Ad was removed." });
    });
    const r = analyze(s);
    expect(r.findings.map((f) => f.code)).toEqual(
      expect.arrayContaining(["heavy-ad-network", "heavy-ad-cpu", "ad-long-tasks", "browser-intervention"]),
    );
    expect(r.findings.find((f) => f.code === "heavy-ad-network")?.message).toMatch(/6\.0 MB/);
  });
});

describe("showKeyValues", () => {
  it("hides values that look like user identifiers", () => {
    const kv = { pos: ["top"], ppid: ["abc"], hashed_email: ["x"], user_id: ["1"], empty: [] };
    expect(showKeyValues(kv)).toBe("pos=top; ppid=[hidden]; hashed_email=[hidden]; user_id=[hidden]");
    expect(showKeyValues(kv, false)).toContain("ppid=abc");
  });
});
