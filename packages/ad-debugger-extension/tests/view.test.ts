import { beforeEach, describe, expect, it } from "vitest";
import { analyze } from "../src/core/analyze.js";
import { demoSnapshot } from "../src/core/demo.js";
import type { Snapshot } from "../src/core/types.js";
import { createView, tabCount, TABS, verdictClass } from "../src/extension/view.js";
import { pb, snap } from "./helpers.js";

const view = createView(document);
let root: HTMLElement;
const show = (s: Snapshot, tab: (typeof TABS)[number]) => {
  view.content(root, analyze(s), s, tab);
  return root;
};

beforeEach(() => {
  root = document.createElement("main");
});

describe("panel view", () => {
  const broken = demoSnapshot("broken");

  it("summary shows the tiles and every finding", () => {
    const el = show(broken, "summary");
    expect(el.querySelector(".tile b")?.textContent).toBe("3 / 5");
    expect(el.querySelectorAll(".finding")).toHaveLength(analyze(broken).findings.length);
    expect(el.querySelector(".finding.error .tag")?.textContent).toMatch(/^error · /);
    expect(el.textContent).toContain("Fix: Add the div");
    expect(el.textContent).toContain("judgement call");
    expect(show(demoSnapshot("healthy"), "summary").querySelector(".note")?.textContent).toMatch(/SafeFrame/);
  });

  it("slots tab lists path, sizes, line item, creative, render time and key-values", () => {
    const card = show(broken, "slots").querySelector('[data-slot="div-mpu-1"]')!;
    const text = card.textContent ?? "";
    for (const part of [
      "/21700000000/acme_news/world/mpu",
      "300x250, 300x600",
      "6100000777",
      "138000000777",
      "350 ms to render",
      "pos=mpu1",
      "openlane 1.40 USD",
    ]) {
      expect(text).toContain(part);
    }
    expect(card.querySelector(".pill")?.textContent).toBe("filled");
    expect(root.querySelector('[data-slot="div-sticky"] .pill')?.textContent).toBe("filled · backfill");
    expect(root.querySelector('[data-slot="div-mpu-2"] .pill.bad')?.textContent).toBe("empty");
    expect(root.querySelector('[data-slot="div-footer"] .finding')?.getAttribute("data-code")).toBe(
      "slot-div-missing",
    );
    expect(root.textContent).toContain("ppid=[hidden]");
    expect(root.textContent).not.toContain("demo-user-0001");
  });

  it("prebid tab shows each bidder, the winner and why", () => {
    const card = show(broken, "prebid").querySelector('[data-unit="div-top-leaderboard"]')!;
    expect(card.querySelector(".why")?.textContent).toMatch(
      /^brightpath won\. Highest of 2 bids at 2\.10 USD/,
    );
    const rows = [...card.querySelectorAll("tbody tr")].map((tr) =>
      [...tr.querySelectorAll("td")].map((td) => td.textContent),
    );
    expect(rows[0]).toEqual(["brightpath", "bid · won", "2.10 USD", "970x250", "310 ms"]);
    expect(rows[2]).toEqual(["harborview", "timeout", "–", "–", "–"]);
    expect(card.querySelector("tr.won")).not.toBeNull();
    expect(root.textContent).toContain("rejected: Bid price floor not met");
    expect(root.textContent).toContain("deal ACME-PMP-42");
    expect(root.textContent).toContain("blocked by consent: quietbox");
  });

  it("consent tab shows TCF, GPP, US Privacy and what the request said", () => {
    const s = snap((x) => {
      x.consent.gpp = {
        gppVersion: "1.1",
        cmpStatus: "loaded",
        signalStatus: "ready",
        applicableSections: [7],
        hasGppString: true,
        optOuts: { usnat: { SaleOptOut: 1 } },
      };
      x.consent.usPrivacy = "1YNN";
      x.gpt!.adRequests[0]!.npa = true;
      pb(x).s2sBidders = ["openlane"];
    }, "broken");
    const text = show(s, "consent").textContent ?? "";
    for (const part of [
      "non-personalised",
      "1, 2, 7, 9, 10",
      "present (not stored)",
      "usnat.SaleOptOut=1",
      "1YNN",
      "npa=1",
      "consent: true",
    ]) {
      expect(text).toContain(part);
    }
    expect(show(s, "prebid").textContent).toContain("server-side: openlane");
  });

  it("page tab shows CLS, timings and the shifts with their cause", () => {
    const el = show(broken, "page");
    expect(el.textContent).toContain("0.24 · 0.21 from ad slots");
    const rows = [...el.querySelectorAll("tbody tr")].map((tr) => tr.textContent);
    expect(rows).toEqual(["1810 ms0.210div-top-leaderboard", "2600 ms0.030page content"]);
    expect(el.querySelectorAll(".finding").length).toBeGreaterThan(0);
  });

  it("has an empty state for each missing piece", () => {
    const bare = snap((x) => {
      x.gpt = null;
      x.prebid = [];
      x.consent.tcf = null;
      x.page.shifts = [];
    });
    expect(show(bare, "slots").textContent).toBe("No Google Publisher Tag on this page.");
    expect(show(bare, "prebid").textContent).toBe("No Prebid.js on this page.");
    expect(show(bare, "consent").textContent).toContain("no CMP found");
    expect(show(bare, "page").querySelector("table")).toBeNull();
    expect(
      show(
        snap((x) => (x.gpt!.slots = [])),
        "slots",
      ).textContent,
    ).toMatch(/no slots are defined yet/);
    view.message(root, "Hello");
    expect(root.querySelector(".empty")?.textContent).toBe("Hello");
  });

  it("treats page strings as text, never as HTML", () => {
    const s = snap((x) => (x.gpt!.slots[0]!.adUnitPath = '<img src=x onerror="alert(1)">'));
    const el = show(s, "slots");
    expect(el.querySelector("img")).toBeNull();
    expect(el.textContent).toContain("<img src=x");
  });

  it("draws tabs with counts and reports the tab picked", () => {
    const nav = document.createElement("nav");
    const r = analyze(broken);
    const picked: string[] = [];
    view.tabs(nav, r, "slots", (t) => picked.push(t));
    const buttons = [...nav.querySelectorAll("button")];
    expect(buttons.map((b) => b.getAttribute("data-tab"))).toEqual([...TABS]);
    expect(nav.querySelector('[aria-selected="true"]')?.getAttribute("data-tab")).toBe("slots");
    expect(buttons[0]?.querySelector(".count")?.textContent).toBe("17");
    expect(tabCount(r, "consent")).toBe(4);
    buttons[2]?.click();
    expect(picked).toEqual(["prebid"]);
    view.tabs(nav, null, "summary", () => undefined);
    expect(nav.querySelector(".count")).toBeNull();
  });

  it("colours the verdict by the worst finding", () => {
    expect(verdictClass(analyze(broken))).toBe("error");
    expect(verdictClass(analyze(demoSnapshot("healthy")))).toBe("ok");
    expect(verdictClass(analyze(snap((x) => (x.gpt!.slots[0]!.response!.isEmpty = true))))).toBe("warning");
  });
});
