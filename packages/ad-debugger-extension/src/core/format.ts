/** The "Copy debug report" text: Markdown that reads well in a ticket, an email or a chat. */

import type { BidderResult, Finding, KeyValues, Report, Snapshot } from "./types.js";
import { TOOL, VERSION } from "./types.js";
import { SENSITIVE_KEY, showKeyValues } from "./analyze.js";

const ICON = { error: "✗", warning: "!", info: "·" } as const;
const AREA = { gpt: "GPT", prebid: "Prebid", consent: "Consent", page: "Page impact" } as const;

const ms = (v: number | null): string => (v === null ? "–" : `${v} ms`);
const cell = (v: string | number | null): string =>
  v === null || v === "" ? "–" : String(v).replace(/\|/g, "\\|");

function table(head: string[], rows: (string | number | null)[][]): string[] {
  if (!rows.length) return [];
  return [
    `| ${head.join(" | ")} |`,
    `| ${head.map(() => "---").join(" | ")} |`,
    ...rows.map((r) => `| ${r.map(cell).join(" | ")} |`),
  ];
}

export function bidLine(b: BidderResult): string {
  const price = b.cpm !== null ? `${b.cpm.toFixed(2)} ${b.currency ?? ""}`.trim() : "";
  const bits = [
    b.status === "bid" ? price : b.status,
    b.status !== "bid" && price ? price : "",
    b.size ?? "",
    b.timeToRespond !== null ? `${b.timeToRespond} ms` : "",
    b.dealId ? `deal ${b.dealId}` : "",
    b.rejectionReason ?? "",
    b.source === "s2s" ? "server-side" : "",
    b.won ? "WON" : "",
  ].filter(Boolean);
  return `${b.bidder}: ${bits.join(", ")}`;
}

export function findingLine(f: Finding): string {
  const assumed = f.assumption ? " (judgement call)" : "";
  return `${ICON[f.severity]} ${f.severity.toUpperCase()} [${AREA[f.area]}] ${f.message}${assumed}`;
}

export function toMarkdown(r: Report, s: Snapshot): string {
  const sum = r.summary;
  const out: string[] = [
    "# Ad debug report",
    "",
    `**${r.verdict}**`,
    "",
    `- Page: ${r.url}`,
    `- Captured: ${r.capturedAt} (${s.at} ms after navigation; ${r.recordedFromLoad ? "recorded from page load" : "opened after page load"})`,
    `- Slots: ${sum.filled} filled, ${sum.empty} empty, ${sum.slots} defined`,
    `- Prebid: ${sum.auctions} auction${sum.auctions === 1 ? "" : "s"}, ${sum.bidders} bidder${sum.bidders === 1 ? "" : "s"}, ${sum.timeouts} timeout${sum.timeouts === 1 ? "" : "s"}`,
    `- Consent: ${sum.consent}; demand allowed: ${sum.demand}`,
    `- Page impact: CLS ${sum.cls} (${sum.adCls} from ad slots); first ad request ${ms(sum.firstAdRequestMs)}; first ad render ${ms(sum.firstAdRenderMs)}`,
  ];

  if (r.findings.length) {
    out.push("", "## Findings", "");
    for (const f of r.findings) {
      out.push(`- ${findingLine(f)}`);
      if (f.fix) out.push(`  - Fix: ${f.fix}`);
    }
  }

  if (r.slots.length) {
    out.push("", `## GPT slots${s.gpt?.version ? ` (GPT ${s.gpt.version})` : ""}`, "");
    out.push(
      ...table(
        [
          "Div",
          "Ad unit path",
          "Sizes",
          "Status",
          "Rendered",
          "Line item",
          "Creative",
          "Render",
          "Key-values",
        ],
        r.slots.map((x) => [
          x.elementId,
          x.adUnitPath,
          x.sizes,
          x.status + (x.backfill ? " (backfill)" : ""),
          x.rendered,
          x.lineItemId,
          x.creativeId,
          ms(x.renderMs),
          x.keyValues,
        ]),
      ),
    );
    const page = showKeyValues(s.gpt?.pageTargeting ?? {});
    if (page) out.push("", `Page-level key-values: ${page}`);
  }

  if (r.units.length) {
    const p = s.prebid[0];
    out.push("", `## Prebid${p?.version ? ` (${p.version}, timeout ${p.bidderTimeout ?? "?"} ms)` : ""}`, "");
    for (const u of r.units) {
      out.push(`### ${u.code}`, "", `${u.why}`, "");
      for (const b of u.bidders) out.push(`- ${bidLine(b)}`);
      out.push("");
    }
    out.pop();
  }

  out.push("", "## Consent", "");
  const { tcf, gpp, usPrivacy } = s.consent;
  if (tcf) {
    out.push(
      `- TCF: gdprApplies=${tcf.gdprApplies}, status ${tcf.eventStatus ?? tcf.cmpStatus ?? "?"}, policy version ${tcf.tcfPolicyVersion ?? "?"}, CMP ${tcf.cmpId ?? "?"}`,
      `- Purposes with consent: ${tcf.purposeConsents.join(", ") || "none"}; with legitimate interest: ${tcf.purposeLegitimateInterests.join(", ") || "none"}`,
      `- Google (vendor 755) consent: ${tcf.googleConsent ?? "unknown"}; vendors with consent: ${tcf.vendorsConsented}`,
    );
  }
  if (gpp) {
    const outs = Object.entries(gpp.optOuts).flatMap(([sec, f]) =>
      Object.entries(f).map(([k, v]) => `${sec}.${k}=${v}`),
    );
    out.push(
      `- GPP ${gpp.gppVersion ?? ""}: signal ${gpp.signalStatus ?? "?"}, sections ${gpp.applicableSections.join(", ") || "none"}${outs.length ? `, ${outs.join(", ")}` : ""}`,
    );
  }
  if (usPrivacy) out.push(`- US Privacy string: ${usPrivacy}`);
  if (!tcf && !gpp && !usPrivacy) out.push("- No consent platform found.");
  const flags = (s.gpt?.adRequests ?? []).flatMap((q) => [
    q.ltd ? "ltd=1" : "",
    q.npa ? "npa=1" : "",
    q.rdp ? "rdp=1" : "",
  ]);
  const set = [...new Set(flags.filter(Boolean))];
  if (set.length) out.push(`- Ad request flags: ${set.join(", ")}`);

  const page = s.page;
  out.push(
    "",
    "## Page impact",
    "",
    `- CLS ${sum.cls}; ${page.shifts.length} layout shift${page.shifts.length === 1 ? "" : "s"} recorded, ${sum.adCls} caused by ad slots`,
    `- Ad density: ${sum.adDensity === null ? "not measured" : `${Math.round(sum.adDensity * 100)} % of the main content's height`}`,
    `- Ad requests: ${s.gpt?.adRequests.length ?? 0}; first sent at ${ms(sum.firstAdRequestMs)}; first ad rendered at ${ms(sum.firstAdRenderMs)}`,
    `- Page: DOM ready ${ms(page.domContentLoaded)}, load ${ms(page.load)}, first contentful paint ${ms(page.firstContentfulPaint)}`,
    `- Ad tech requests from the page: ${page.adResources} of ${page.totalResources} (${(page.adBytes / 1024).toFixed(0)} KB)`,
    `- Long tasks: ${page.longTasks.count} (${page.longTasks.totalMs} ms), ${page.longTasks.adMs} ms inside ad iframes`,
  );

  if (r.notes.length) out.push("", ...r.notes.map((n) => `> ${n}`));
  out.push("", `_${TOOL} ${VERSION} · OpenAds by Zayeem · the consent string itself is never included_`);
  return out.join("\n");
}

/** A copy of the snapshot with user-identifier key-values masked, safe to paste into a ticket. */
export function redactSnapshot(s: Snapshot): Snapshot {
  if (!s.gpt) return s;
  const mask = (kv: KeyValues): KeyValues =>
    Object.fromEntries(Object.entries(kv).map(([k, v]) => [k, SENSITIVE_KEY.test(k) ? ["[hidden]"] : v]));
  return {
    ...s,
    gpt: {
      ...s.gpt,
      pageTargeting: mask(s.gpt.pageTargeting),
      slots: s.gpt.slots.map((x) => ({ ...x, targeting: mask(x.targeting) })),
    },
  };
}

/** The snapshot and the report together, for people who want to post-process it. */
export function toJson(r: Report, s: Snapshot): string {
  return JSON.stringify({ report: r, snapshot: redactSnapshot(s) }, null, 2);
}
