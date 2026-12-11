import { describe, expect, it } from "vitest";
import { analyze } from "../src/core/analyze.js";
import { demoSnapshot } from "../src/core/demo.js";
import { bidLine, findingLine, redactSnapshot, toJson, toMarkdown } from "../src/core/format.js";
import { pb, snap } from "./helpers.js";

describe("toMarkdown", () => {
  const s = demoSnapshot("broken");
  const md = toMarkdown(analyze(s), s);

  it("leads with the verdict, then the evidence", () => {
    const lines = md.split("\n");
    expect(lines[0]).toBe("# Ad debug report");
    expect(lines[2]).toMatch(/^\*\*4 errors, 13 warnings/);
    for (const h of [
      "## Findings",
      "## GPT slots (GPT 2026120101)",
      "## Prebid (11.52.0, timeout 1000 ms)",
      "## Consent",
      "## Page impact",
    ]) {
      expect(md).toContain(h);
    }
  });

  it("lists slots with line item, creative and render time", () => {
    expect(md).toContain(
      "| div-mpu-1 | /21700000000/acme_news/world/mpu | 300x250, 300x600 | filled | 300x250 | 6100000777 | 138000000777 | 350 ms |",
    );
    expect(md).toContain("filled (backfill)");
  });

  it("shows bids, the winner and why", () => {
    expect(md).toContain("- brightpath: 2.10 USD, 970x250, 310 ms, WON");
    expect(md).toContain("- tidewater: rejected, 0.12 USD, Bid price floor not met");
    expect(md).toContain("- brightpath: 0.85 USD, 300x250, 290 ms, deal ACME-PMP-42");
  });

  it("never leaks user identifiers or a consent string", () => {
    expect(md).toContain("ppid=[hidden]");
    expect(md).not.toContain("demo-user-0001");
    expect(toJson(analyze(s), s)).not.toContain("demo-user-0001");
    expect(md).toContain("the consent string itself is never included");
  });

  it("flags judgement calls and prints fixes", () => {
    expect(md).toMatch(/tcfPolicyVersion 4.*\(judgement call\)/);
    expect(md).toContain("  - Fix: Add the div, or define the slot only on pages that have it.");
  });

  it("covers GPP, US Privacy and a page with no CMP", () => {
    const gpp = snap((x) => {
      x.consent.gpp = {
        gppVersion: "1.1",
        cmpStatus: "loaded",
        signalStatus: "ready",
        applicableSections: [7],
        hasGppString: true,
        optOuts: { usnat: { SaleOptOut: 1 } },
      };
      x.consent.usPrivacy = "1YNN";
    });
    const text = toMarkdown(analyze(gpp), gpp);
    expect(text).toContain("- GPP 1.1: signal ready, sections 7, usnat.SaleOptOut=1");
    expect(text).toContain("- US Privacy string: 1YNN");
    const none = snap((x) => {
      x.consent.tcf = null;
      x.gpt = null;
      x.prebid = [];
    });
    const bare = toMarkdown(analyze(none), none);
    expect(bare).toContain("- No consent platform found.");
    expect(bare).not.toContain("## GPT slots");
  });
});

describe("toJson and redactSnapshot", () => {
  it("round-trips the report and the snapshot", () => {
    const s = demoSnapshot("healthy");
    const parsed = JSON.parse(toJson(analyze(s), s));
    expect(parsed.snapshot.tool).toBe("ad-debugger-extension");
    expect(parsed.report.ok).toBe(true);
  });

  it("leaves a snapshot without GPT alone", () => {
    const s = snap((x) => (x.gpt = null));
    expect(redactSnapshot(s)).toBe(s);
  });
});

describe("lines", () => {
  it("bidLine covers server-side and bare statuses", () => {
    const b = pb(demoSnapshot("healthy")).auctions[0]!.units[1]!.bidders;
    expect(bidLine({ ...b[0]!, source: "s2s" })).toBe(
      "openlane: 1.10 USD, 300x250, 330 ms, server-side, WON",
    );
    expect(bidLine(b[1]!)).toBe("brightpath: no-bid");
  });

  it("findingLine names severity and area", () => {
    expect(findingLine({ severity: "info", area: "gpt", code: "x", message: "Hello." })).toBe(
      "· INFO [GPT] Hello.",
    );
  });
});
