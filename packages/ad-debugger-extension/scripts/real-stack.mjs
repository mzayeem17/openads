// Pages for the real-Chrome cases: Google's own gpt.js with its public sample ad units, the full Prebid.js build
// from the project's CDN, and the IAB's own TCF and GPP CMP libraries. The bidders, the page and the consent
// choices are ours; everything the debugger reads is produced by the real code.
import { build } from "esbuild";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { homedir } from "node:os";
import { join } from "node:path";

const PREBID = "11.61.0";
const CACHE = join(homedir(), ".cache/openads-corpus/prebid-js");

async function prebid() {
  const file = join(CACHE, `prebid-${PREBID}.js`);
  try {
    return await readFile(file, "utf8");
  } catch {
    const url = `https://cdn.jsdelivr.net/npm/prebid.js@${PREBID}/dist/not-for-prod/prebid.js`;
    const res = await fetch(url);
    if (!res.ok) throw new Error(`Prebid.js ${PREBID}: HTTP ${res.status}`);
    const text = await res.text();
    await mkdir(CACHE, { recursive: true });
    await writeFile(file, text);
    return text;
  }
}

async function cmpLibraries() {
  const out = await build({
    stdin: {
      contents: `import { TCModel, TCString, GVL } from "@iabtcf/core";
        import { CmpApi as Tcf } from "@iabtcf/cmpapi";
        import { CmpApi as Gpp } from "@iabgpp/cmpapi";
        window.iab = { TCModel, TCString, GVL, Tcf, Gpp };`,
      resolveDir: process.cwd(),
    },
    bundle: true,
    write: false,
    format: "iife",
    platform: "browser",
    logLevel: "error",
  });
  return out.outputFiles[0].text;
}

/** Runs in the page: a CMP built on the IAB libraries, from {purposes, li, vendors, policy, answered, applies}. */
function startCmp(c) {
  const { TCModel, TCString, GVL, Tcf } = window.iab;
  const api = new Tcf(300, 1, true);
  if (c.applies === false) return api.update(null, false);
  if (c.answered === false) return api.update("", true);
  const list = (n) =>
    Object.fromEntries([...Array(n)].map((_, i) => [i + 1, { id: i + 1, name: `P${i + 1}` }]));
  const vendor = (id) => ({
    id, name: `V${id}`, purposes: [1, 3, 4], legIntPurposes: [2, 7, 9, 10], flexiblePurposes: [2, 7, 9, 10],
    specialPurposes: [], features: [], specialFeatures: [],
  }); // prettier-ignore
  const model = new TCModel(
    new GVL({
      gvlSpecificationVersion: 3, vendorListVersion: 1, tcfPolicyVersion: c.policy ?? 5,
      lastUpdated: "2026-12-01T00:00:00Z", purposes: list(11), specialPurposes: list(3), features: list(3),
      specialFeatures: list(2), stacks: {}, vendors: Object.fromEntries([1, 10, 755].map((id) => [id, vendor(id)])),
    }),
  ); // prettier-ignore
  model.cmpId = 300;
  model.cmpVersion = 1;
  model.isServiceSpecific = true;
  model.publisherCountryCode = "FR";
  model.policyVersion = c.policy ?? 5;
  model.purposeConsents.set(c.purposes ?? [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
  model.purposeLegitimateInterests.set(c.li ?? [2, 7, 9, 10]);
  model.vendorConsents.set(c.vendors ?? [1, 10, 755]);
  model.vendorLegitimateInterests.set(c.vendors ?? [1, 10, 755]);
  api.update(TCString.encode(model), false);
}

function startGpp(g) {
  const api = new window.iab.Gpp(300, 1);
  for (const [section, fields] of Object.entries(g.sections ?? {})) {
    for (const [name, value] of Object.entries(fields)) api.setFieldValue(section, name, value);
    api.fireSectionChange(section);
  }
  api.setApplicableSections(g.applicable ?? [7]);
  api.setCmpStatus("loaded");
  api.setSignalStatus(g.ready === false ? "not ready" : "ready");
}

/** Runs in the page: Prebid with our own bidders, wired to GPT the way Prebid's docs show. */
function startPrebid(h, slotIds) {
  const pbjs = (window[h.global ?? "pbjs"] ||= { que: [] });
  pbjs.que.push(() => {
    for (const [code, bid] of Object.entries(h.bids)) {
      pbjs.registerBidAdapter(null, code, {
        code,
        gvlid: { brightpath: 1, tailspin: 10 }[code],
        supportedMediaTypes: ["banner"],
        isBidRequestValid: () => true,
        buildRequests: (valid) =>
          valid.map((b) => ({ method: "GET", url: `/bid?delay=${bid.delay ?? 20}&status=${bid.status ?? 200}`, bid: b })),
        interpretResponse: (_res, req) =>
          bid.cpm === undefined || (bid.only && !bid.only.includes(req.bid.adUnitCode))
            ? []
            : [{
                requestId: req.bid.bidId, cpm: bid.cpm, width: 300, height: 250, creativeId: "c1", ttl: 300,
                netRevenue: true, currency: "USD", ad: "<b>Synthetic creative</b>", dealId: bid.deal,
                meta: { advertiserDomains: ["contoso.example"] },
              }],
      }); // prettier-ignore
    }
    pbjs.setConfig({ bidderTimeout: h.timeout ?? 1000, ...(h.floor ? { floors: {} } : {}), ...h.config });
    pbjs.addAdUnits(
      (h.units ?? slotIds).map((code) => ({
        code,
        mediaTypes: { banner: { sizes: [[300, 250]] } },
        bids: Object.keys(h.bids).map((bidder) => ({ bidder, params: {} })),
        ...(h.floor
          ? { floors: { currency: "USD", schema: { fields: ["mediaType"] }, values: { banner: h.floor } } }
          : {}),
      })),
    );
    if (h.idle) return;
    const auction = () =>
      pbjs.requestBids({
        bidsBackHandler: () =>
          window.googletag.cmd.push(() => {
            if (!h.forgetTargeting) pbjs.setTargetingForGPTAsync();
            if (h.win) {
              for (const code of slotIds) {
                const top = pbjs.getHighestCpmBids(code)[0];
                const frame = document.createElement("iframe");
                document.getElementById("story").append(frame);
                if (top) pbjs.renderAd(frame.contentDocument, h.win === "missing" ? "no-such-ad" : top.adId);
              }
            }
            if (!h.race) window.googletag.pubads().refresh();
          }),
      });
    setTimeout(auction, h.wait ?? 0);
  });
}

function page(c) {
  const json = JSON.stringify;
  const slots = c.slots ?? [];
  const h = c.hb;
  const gpt = c.gpt ?? {};
  const waits = h && !h.race && !h.idle;
  const define = slots.map((s) => {
    const kv = json(s.kv ?? {});
    return `{ const s = googletag.defineSlot(${json(s.path)}, ${json(s.sizes)}, ${json(s.id)});
      if (s) { s.addService(googletag.pubads()); s.setConfig({ targeting: ${kv} }); } }`;
  });
  const show = slots.filter((s) => s.display !== false).map((s) => `googletag.display(${json(s.id)});`);
  const divs = [...new Set(slots.filter((s) => s.div !== false).map((s) => s.id))].map((id) => {
    const s = slots.find((x) => x.id === id);
    return `<div id="${id}" style="${s.style ?? "min-height:250px"}"></div>`;
  });
  return `<!doctype html><title>Synthetic page</title>
    <script>window.googletag = window.googletag || { cmd: [] }; window.${h?.global ?? "pbjs"} = window.${h?.global ?? "pbjs"} || { que: [] };</script>
    ${c.cmp || c.gpp ? `<script src="/cmp.js"></script>` : ""}
    ${c.cmp && c.cmp !== "silent" ? `<script>(${startCmp})(${json(c.cmp)})</script>` : ""}
    ${c.cmp === "silent" ? "<script>window.__tcfapi = function () {}</script>" : ""}
    ${c.gpp ? `<script>(${startGpp})(${json(c.gpp)})</script>` : ""}
    ${gpt.off ? "" : `<script async src="https://${gpt.limited ? "pagead2.googlesyndication.com" : "securepubads.g.doubleclick.net"}/tag/js/gpt.js"></script>`}
    ${h ? `<script async src="/${h.global ?? "pbjs"}.js"></script>` : ""}
    <body style="margin:0">${divs.join("\n")}<div id="story" style="height:600px;background:#eee">Story</div>
    <script>
    ${
      gpt.off
        ? ""
        : `const startAds = () => googletag.cmd.push(() => {
      ${define.join("\n")}
      googletag.setConfig({ singleRequest: ${gpt.single !== false}, disableInitialLoad: ${!!waits || !!gpt.noInitialLoad}, targeting: ${json(gpt.kv ?? {})} });
      ${gpt.privacy ? `googletag.pubads().setPrivacySettings(${json(gpt.privacy)});` : ""}
      googletag.enableServices();
      ${show.join("\n")}
      ${gpt.then ?? ""}
    });
    ${gpt.wait ? `setTimeout(startAds, ${gpt.wait})` : "startAds()"};`
    }
    ${h ? `(${startPrebid})(${json(h)}, ${json(slots.map((s) => s.id))});` : ""}
    ${c.script ?? ""}
    </script>`;
}

/** Serves /<case name> on localhost. */
export async function startRealServer(cases) {
  const [bundle, cmp] = [await prebid(), await cmpLibraries()];
  const server = createServer((req, res) => {
    const url = new URL(req.url, "http://localhost");
    const name = decodeURIComponent(url.pathname.slice(1));
    const send = (type, body, status = 200) => res.writeHead(status, { "content-type": type }).end(body);
    if (name === "bid") {
      setTimeout(
        () => send("application/json", "{}", Number(url.searchParams.get("status"))),
        Number(url.searchParams.get("delay")),
      );
    } else if (name === "cmp.js") send("text/javascript", cmp);
    else if (name.endsWith(".js"))
      send("text/javascript", name === "pbjs.js" ? bundle : bundle.replace(/(?<!_)pbjs/g, name.slice(0, -3)));
    else if (name.startsWith("bytes-"))
      send("application/octet-stream", Buffer.alloc(Number(name.slice(6)), 7));
    else if (cases[name]) send("text/html; charset=utf-8", page(cases[name]));
    else send("text/plain", "", 404);
  });
  return new Promise((done) => server.listen(0, "127.0.0.1", () => done(server)));
}
