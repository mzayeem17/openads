/**
 * Draws a report into the side panel. Page strings (ad unit paths, key-values, bidder names) are untrusted,
 * so everything goes in as text nodes: no innerHTML anywhere.
 */

import { showKeyValues } from "../core/analyze.js";
import type { Area, BidderResult, Finding, Report, Snapshot } from "../core/types.js";

export const TABS = ["summary", "slots", "prebid", "consent", "page"] as const;
export type Tab = (typeof TABS)[number];
export const TAB_LABEL: Record<Tab, string> = {
  summary: "Summary",
  slots: "Slots",
  prebid: "Prebid",
  consent: "Consent",
  page: "Page",
};
const TAB_AREA: Partial<Record<Tab, Area>> = {
  slots: "gpt",
  prebid: "prebid",
  consent: "consent",
  page: "page",
};
const AREA_LABEL: Record<Area, string> = {
  gpt: "GPT",
  prebid: "Prebid",
  consent: "Consent",
  page: "Page impact",
};

type Child = Node | string | number | null | false | undefined;
type Attrs = Record<string, string | boolean>;

export function verdictClass(r: Report): "error" | "warning" | "ok" {
  if (r.findings.some((f) => f.severity === "error")) return "error";
  return r.findings.some((f) => f.severity === "warning") ? "warning" : "ok";
}

/** Findings that are not info, per tab: the number shown next to the tab's name. */
export function tabCount(r: Report, tab: Tab): number {
  const area = TAB_AREA[tab];
  return r.findings.filter((f) => f.severity !== "info" && (!area || f.area === area)).length;
}

const ms = (v: number | null | undefined): string =>
  v === null || v === undefined ? "–" : `${Math.round(v)} ms`;
const text = (v: string | number | null | undefined): string =>
  v === null || v === undefined || v === "" ? "–" : String(v);

export function createView(doc: Document) {
  function h(tag: string, attrs: Attrs = {}, ...kids: Child[]): HTMLElement {
    const el = doc.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === false) continue;
      el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.append(typeof kid === "object" ? kid : doc.createTextNode(String(kid)));
    }
    return el;
  }

  const dl = (rows: [string, Child][]): HTMLElement =>
    h("dl", {}, ...rows.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v === "" ? "–" : v)]));

  function findings(list: Finding[], showArea: boolean): HTMLElement | null {
    if (!list.length) return null;
    return h(
      "ul",
      { class: "findings" },
      ...list.map((f) =>
        h(
          "li",
          { class: `finding ${f.severity}`, "data-code": f.code },
          h(
            "span",
            { class: "tag" },
            f.severity,
            showArea ? ` · ${AREA_LABEL[f.area]}` : "",
            f.assumption ? " · judgement call" : "",
          ),
          h("p", {}, f.message),
          f.fix ? h("p", { class: "fix" }, `Fix: ${f.fix}`) : null,
        ),
      ),
    );
  }

  function summary(r: Report): HTMLElement[] {
    const s = r.summary;
    const tiles: [string, string][] = [
      ["slots filled", `${s.filled} / ${s.slots}`],
      ["bidders", String(s.bidders)],
      ["bid timeouts", String(s.timeouts)],
      ["CLS", `${s.cls}`],
      ["first ad request", ms(s.firstAdRequestMs)],
      ["demand allowed", s.demand],
    ];
    return [
      h(
        "div",
        { class: "tiles" },
        ...tiles.map(([label, value]) =>
          h("div", { class: "tile" }, h("b", {}, value), h("span", {}, label)),
        ),
      ),
      h("h2", {}, `Findings (${r.findings.length})`),
      findings(r.findings, true) ?? h("p", { class: "muted" }, "Nothing to flag."),
      ...r.notes.map((n) => h("p", { class: "note" }, n)),
    ];
  }

  function slots(r: Report, s: Snapshot): HTMLElement[] {
    if (!s.gpt) return [h("p", { class: "empty" }, "No Google Publisher Tag on this page.")];
    if (!r.slots.length) return [h("p", { class: "empty" }, "GPT is loaded, but no slots are defined yet.")];
    const pageKv = showKeyValues(s.gpt.pageTargeting);
    return [
      h(
        "p",
        { class: "muted" },
        `GPT ${text(s.gpt.version)} · ${s.gpt.adRequests.length} ad request(s)`,
        pageKv ? ` · page key-values: ${pageKv}` : "",
      ),
      ...r.slots.map((row) => {
        const pill = row.status === "filled" ? "good" : row.status === "empty" ? "bad" : "warn";
        return h(
          "section",
          { class: "card", "data-slot": row.elementId },
          h(
            "header",
            {},
            h("h3", {}, row.elementId),
            h("span", { class: `pill ${pill}` }, row.status + (row.backfill ? " · backfill" : "")),
          ),
          dl([
            ["Ad unit path", row.adUnitPath],
            ["Sizes", row.sizes],
            ["Rendered", row.rendered],
            ["Line item ID", text(row.lineItemId)],
            ["Creative ID", text(row.creativeId)],
            [
              "Render time",
              row.renderMs === null
                ? "– (record from page load)"
                : `${ms(row.renderMs)} to render, ${ms(row.loadMs)} to load`,
            ],
            ["Key-values", row.keyValues],
            ["Prebid", row.prebidWinner],
          ]),
          findings(
            r.findings.filter((f) => f.slot === row.elementId),
            false,
          ),
        );
      }),
    ];
  }

  function bidRow(b: BidderResult): HTMLElement {
    const status = b.status === "rejected" && b.rejectionReason ? `rejected: ${b.rejectionReason}` : b.status;
    return h(
      "tr",
      { class: b.won ? "won" : "" },
      h("td", {}, b.bidder, b.source === "s2s" ? " (server)" : "", b.dealId ? ` · deal ${b.dealId}` : ""),
      h("td", {}, b.won ? `${status} · won` : status),
      h("td", { class: "num" }, b.cpm === null ? "–" : `${b.cpm.toFixed(2)} ${b.currency ?? ""}`.trim()),
      h("td", {}, text(b.size)),
      h("td", { class: "num" }, ms(b.timeToRespond)),
    );
  }

  function prebid(r: Report, s: Snapshot): HTMLElement[] {
    if (!s.prebid.length) return [h("p", { class: "empty" }, "No Prebid.js on this page.")];
    const out: HTMLElement[] = [];
    for (const p of s.prebid) {
      out.push(
        h(
          "p",
          { class: "muted" },
          `${p.global} ${text(p.version)} · timeout ${text(p.bidderTimeout)} ms · ${p.auctions.length} auction(s)`,
          p.priceGranularity ? ` · price granularity ${p.priceGranularity}` : "",
          p.s2sBidders.length ? ` · server-side: ${p.s2sBidders.join(", ")}` : "",
          p.biddersBlockedByConsent.length
            ? ` · blocked by consent: ${p.biddersBlockedByConsent.join(", ")}`
            : "",
        ),
      );
    }
    for (const u of r.units) {
      const pill = u.outcome === "rendered" ? "good" : u.outcome === "sent to ad server" ? "" : "warn";
      out.push(
        h(
          "section",
          { class: "card", "data-unit": u.code },
          h("header", {}, h("h3", {}, u.code), h("span", { class: `pill ${pill}` }, u.outcome)),
          h("p", { class: "why" }, u.why),
          h(
            "table",
            {},
            h(
              "thead",
              {},
              h(
                "tr",
                {},
                h("th", {}, "Bidder"),
                h("th", {}, "Result"),
                h("th", { class: "num" }, "CPM"),
                h("th", {}, "Size"),
                h("th", { class: "num" }, "Time"),
              ),
            ),
            h("tbody", {}, ...u.bidders.map(bidRow)),
          ),
        ),
      );
    }
    const mine = findings(
      r.findings.filter((f) => f.area === "prebid"),
      false,
    );
    if (mine) out.push(h("h2", {}, "Findings"), mine);
    return out;
  }

  function consent(r: Report, s: Snapshot): HTMLElement[] {
    const { tcf, gpp, usPrivacy } = s.consent;
    const out: HTMLElement[] = [dl([["Status", r.summary.consent], ["Demand allowed", r.summary.demand]])]; // prettier-ignore
    if (tcf) {
      out.push(
        h("h2", {}, "TCF"),
        dl([
          ["GDPR applies", text(tcf.gdprApplies === null ? null : String(tcf.gdprApplies))],
          ["CMP", `ID ${text(tcf.cmpId)} · ${text(tcf.eventStatus ?? tcf.cmpStatus)}`],
          ["Policy version", text(tcf.tcfPolicyVersion)],
          ["Consent string", tcf.hasTcString ? "present (not stored)" : "missing"],
          ["Purposes: consent", tcf.purposeConsents.join(", ") || "none"],
          ["Purposes: legitimate interest", tcf.purposeLegitimateInterests.join(", ") || "none"],
          [
            "Google (vendor 755)",
            `consent: ${text(tcf.googleConsent === null ? null : String(tcf.googleConsent))}`,
          ],
          ["Vendors with consent", String(tcf.vendorsConsented)],
        ]),
      );
    }
    if (gpp) {
      const outs = Object.entries(gpp.optOuts).flatMap(([sec, f]) =>
        Object.entries(f).map(([k, v]) => `${sec}.${k}=${v}`),
      );
      out.push(
        h("h2", {}, "GPP"),
        dl([
          ["Version", text(gpp.gppVersion)],
          ["Signal", text(gpp.signalStatus ?? gpp.cmpStatus)],
          ["Sections", gpp.applicableSections.join(", ") || "none"],
          ["Opt-outs", outs.join(", ") || "none"],
        ]),
      );
    }
    if (usPrivacy) out.push(h("h2", {}, "US Privacy"), dl([["String", usPrivacy]]));
    const req = s.gpt?.adRequests ?? [];
    if (req.length) {
      const flag = (k: "ltd" | "npa" | "rdp") => (req.some((q) => q[k]) ? `${k}=1` : "");
      out.push(
        h("h2", {}, "What the ad request said"),
        dl([
          ["gdpr", [...new Set(req.map((q) => q.gdpr ?? "not set"))].join(", ")],
          [
            "Consent string sent",
            req.every((q) => q.hasConsentString)
              ? "yes"
              : req.some((q) => q.hasConsentString)
                ? "on some requests"
                : "no",
          ],
          ["Flags", [flag("ltd"), flag("npa"), flag("rdp")].filter(Boolean).join(", ") || "none"],
        ]),
      );
    }
    const mine = findings(
      r.findings.filter((f) => f.area === "consent"),
      false,
    );
    if (mine) out.push(h("h2", {}, "Findings"), mine);
    return out;
  }

  function page(r: Report, s: Snapshot): HTMLElement[] {
    const p = s.page;
    const out: HTMLElement[] = [
      dl([
        ["Layout shift (CLS)", `${r.summary.cls} · ${r.summary.adCls} from ad slots`],
        [
          "Ad density",
          r.summary.adDensity === null
            ? "not measured"
            : `${Math.round(r.summary.adDensity * 100)} % of the main content's height`,
        ],
        ["First ad request", ms(r.summary.firstAdRequestMs)],
        ["First ad rendered", ms(r.summary.firstAdRenderMs)],
        [
          "Page timings",
          `DOM ready ${ms(p.domContentLoaded)} · load ${ms(p.load)} · first paint ${ms(p.firstContentfulPaint)}`,
        ],
        ["Ad tech requests", `${p.adResources} of ${p.totalResources} (${Math.round(p.adBytes / 1024)} KB)`],
        [
          "Long tasks",
          `${p.longTasks.count} (${p.longTasks.totalMs} ms) · ${p.longTasks.adMs} ms in ad iframes`,
        ],
        [
          "Browser interventions",
          String(p.interventions.length + s.prebid.reduce((n, x) => n + x.interventions.length, 0)),
        ],
      ]),
    ];
    if (p.shifts.length) {
      out.push(
        h("h2", {}, "Layout shifts"),
        h(
          "table",
          {},
          h(
            "thead",
            {},
            h(
              "tr",
              {},
              h("th", { class: "num" }, "At"),
              h("th", { class: "num" }, "Score"),
              h("th", {}, "Caused by"),
            ),
          ),
          h(
            "tbody",
            {},
            ...p.shifts.map((x) =>
              h(
                "tr",
                {},
                h("td", { class: "num" }, ms(x.time)),
                h("td", { class: "num" }, x.value.toFixed(3)),
                h("td", {}, x.slot ?? "page content"),
              ),
            ),
          ),
        ),
      );
    }
    const mine = findings(
      r.findings.filter((f) => f.area === "page"),
      false,
    );
    if (mine) out.push(h("h2", {}, "Findings"), mine);
    return out;
  }

  return {
    h,
    tabs(nav: HTMLElement, r: Report | null, active: Tab, onPick: (tab: Tab) => void): void {
      nav.replaceChildren(
        ...TABS.map((tab) => {
          const n = r ? tabCount(r, tab) : 0;
          const b = h(
            "button",
            { type: "button", role: "tab", "aria-selected": String(tab === active), "data-tab": tab },
            TAB_LABEL[tab],
            n ? h("span", { class: "count" }, n) : null,
          );
          b.addEventListener("click", () => onPick(tab));
          return b;
        }),
      );
    },
    content(root: HTMLElement, r: Report, s: Snapshot, tab: Tab): void {
      const body = { summary: () => summary(r), slots: () => slots(r, s), prebid: () => prebid(r, s), consent: () => consent(r, s), page: () => page(r, s) }[tab](); // prettier-ignore
      root.replaceChildren(...body);
    },
    message(root: HTMLElement, textValue: string): void {
      root.replaceChildren(h("p", { class: "empty" }, textValue));
    },
  };
}
