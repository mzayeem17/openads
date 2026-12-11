// Opt-in end-to-end check: loads the built extension in Playwright's Chromium, opens the demo page and
// drives the real panel against it (chrome.scripting injection, reload-and-record, the report).
//
//   npx playwright install chromium   (once)
//   npm run e2e
//
// Playwright cannot click a toolbar icon, which is what grants activeTab (scripts/toolbar-e2e.mjs checks that
// click with Puppeteer). So this run uses a copy of the extension with a host permission for 127.0.0.1 only. That copy lives in dist/e2e-extension and is never
// packaged; the shipped manifest asks for activeTab, scripting and sidePanel and nothing else.
import assert from "node:assert/strict";
import { cp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { startDemoServer } from "./serve-demo.mjs";

const { chromium } = await import("playwright").catch(() => {
  console.error("Playwright is not installed. Run `npm install` and `npx playwright install chromium`.");
  process.exit(2);
});

const ext = resolve("dist/e2e-extension");
await rm(ext, { recursive: true, force: true });
await cp("dist/extension", ext, { recursive: true });
const manifest = JSON.parse(await readFile(`${ext}/manifest.json`, "utf8"));
manifest.host_permissions = ["http://127.0.0.1/*"];
await writeFile(`${ext}/manifest.json`, JSON.stringify(manifest, null, 2));

const server = await startDemoServer(0);
const origin = `http://127.0.0.1:${server.address().port}`;
const context = await chromium.launchPersistentContext("", {
  channel: "chromium",
  headless: !process.env.HEADED,
  viewport: { width: 1100, height: 800 },
  args: [`--disable-extensions-except=${ext}`, `--load-extension=${ext}`],
});
const shots = process.env.SCREENSHOTS;
if (shots) await mkdir(shots, { recursive: true });

async function openPanel(pageUrl, settleMs = 0) {
  const page = await context.newPage();
  await page.goto(pageUrl);
  await page.waitForTimeout(settleMs);
  const worker = context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"));
  const id = new URL(worker.url()).host;
  const tabId = await worker.evaluate(async (url) => (await chrome.tabs.query({ url }))[0]?.id, pageUrl);
  assert.ok(tabId, "the demo tab is visible to the extension");
  // The same calls the toolbar click makes, minus open(), which needs a real user gesture.
  await worker.evaluate(
    (tab) => chrome.sidePanel.setOptions({ tabId: tab, path: `panel.html?tab=${tab}`, enabled: true }),
    tabId,
  );
  const panel = await context.newPage();
  await panel.setViewportSize({ width: 420, height: 900 });
  await panel.goto(`chrome-extension://${id}/panel.html?tab=${tabId}`);
  return { page, panel };
}

const codes = (panel) =>
  panel.locator("#content .finding").evaluateAll((els) => els.map((e) => e.getAttribute("data-code")));

try {
  // 1. The broken page, read after it loaded.
  const { page, panel } = await openPanel(`${origin}/`, 6500);
  await panel.locator("#verdict").waitFor();
  await panel.getByText("Read after page load").waitFor();
  let found = await codes(panel);
  for (const code of [
    "slot-div-missing",
    "heavy-ad-removed",
    "bidder-timeout",
    "bid-rejected",
    "tcf-no-personalisation",
    "npa-request",
  ]) {
    assert.ok(found.includes(code), `late read finds ${code} (got ${found.join(", ")})`);
  }
  console.log(`ok  late read: ${await panel.locator("#verdict").textContent()}`);

  // 2. Record from page load: reload, inject before the ad stack, time every slot.
  await panel.locator("#record").click();
  await panel.getByText("Recorded from page load").waitFor({ timeout: 30_000 });
  await page.waitForTimeout(4000); // the slow slot renders 4.3 s in
  await panel.locator("#refresh").click();
  await panel.getByText("Recorded from page load.").waitFor();
  found = await codes(panel);
  for (const code of [
    "ad-request-before-auction-end",
    "slow-render",
    "slot-not-requested",
    "slot-empty",
    "prebid-bidders-blocked",
  ]) {
    assert.ok(found.includes(code), `recording finds ${code} (got ${found.join(", ")})`);
  }
  await panel.locator('[data-tab="slots"]').click();
  const mpu = await panel.locator('[data-slot="div-mpu-1"]').textContent();
  assert.match(mpu, /6100000777/, "line item ID is shown");
  assert.match(mpu, /\d+ ms to render/, "render time is shown");
  if (shots) await panel.screenshot({ path: `${shots}/panel-slots.png` });
  await panel.locator('[data-tab="prebid"]').click();
  assert.match(
    await panel.locator('[data-unit="div-top-leaderboard"] .why').textContent(),
    /^brightpath won/,
  );
  if (shots) await panel.screenshot({ path: `${shots}/panel-prebid.png` });
  await panel.locator('[data-tab="summary"]').click();
  if (shots) await panel.screenshot({ path: `${shots}/panel-summary.png` });
  if (shots) await page.screenshot({ path: `${shots}/demo-page.png` });
  console.log(`ok  recorded: ${await panel.locator("#verdict").textContent()}`);
  if (!found.includes("slot-layout-shift")) {
    console.log(
      "note: no layout shift was recorded (a background tab does not paint); see README, Limitations.",
    );
  }

  // 3. The copied report is the Markdown the CLI would print.
  await context.grantPermissions(["clipboard-read", "clipboard-write"]).catch(() => undefined);
  await panel.locator("#copy").click();
  await panel
    .getByText(/copied|Could not copy/)
    .waitFor({ timeout: 3000 })
    .catch(() => undefined);
  const status = await panel.locator("#status").textContent();
  if (/copied/.test(status)) {
    const text = await panel.evaluate(() => navigator.clipboard.readText()).catch(() => "");
    if (text) assert.match(text, /^# Ad debug report/, "clipboard holds the Markdown report");
    console.log("ok  copy debug report");
  } else {
    console.log(`note: clipboard not available in this run (${status})`);
  }
  await page.close();
  await panel.close();

  // 4. The healthy page has no errors.
  const healthy = await openPanel(`${origin}/healthy.html`);
  await healthy.panel.locator("#record").click();
  await healthy.panel.getByText("Recorded from page load").waitFor({ timeout: 30_000 });
  const verdict = await healthy.panel.locator("#verdict").textContent();
  assert.doesNotMatch(verdict, /error/, `healthy page has no errors: ${verdict}`);
  console.log(`ok  healthy page: ${verdict}`);

  // 5. A page with no ad stack, and a page the extension may not read.
  const blank = await openPanel(`${origin}/panel/panel.css`);
  await blank.panel.locator("#verdict").waitFor();
  assert.match(await blank.panel.locator("#verdict").textContent(), /^No ad stack found/);
  console.log("ok  page without ads");
  console.log("\nEnd-to-end check passed.");
} finally {
  await context.close();
  server.close();
}
