// Opt-in end-to-end check of the real toolbar click, on the extension exactly as shipped (activeTab only,
// no host permissions). Puppeteer triggers the action the way a click on the icon does; the side panel
// must open for that tab and, because the click granted activeTab, read the demo page.
//
//   npm run e2e:toolbar
import assert from "node:assert/strict";
import { resolve } from "node:path";
import { startDemoServer } from "./serve-demo.mjs";

const puppeteer = (
  await import("puppeteer").catch(() => {
    console.error("Puppeteer is not installed. Run `npm install`.");
    process.exit(2);
  })
).default;

const server = await startDemoServer(0);
const url = `http://127.0.0.1:${server.address().port}/`;
const browser = await puppeteer.launch({
  pipe: true,
  enableExtensions: true,
  headless: !process.env.HEADED,
});

try {
  const extension = await browser.installExtension(resolve("dist/extension"));
  const extensionId = extension.id;
  const page = await browser.newPage();
  await page.goto(url);
  await new Promise((r) => setTimeout(r, 6500)); // let the demo's ad stack finish, as e2e.mjs does

  const panelTarget = browser.waitForTarget(
    (t) => t.url().startsWith(`chrome-extension://${extensionId}/panel.html`),
    { timeout: 15_000 },
  );
  await page.triggerExtensionAction(extension); // one click: a second one would close the panel again

  const target = await panelTarget;
  const tabId = new URL(target.url()).searchParams.get("tab");
  assert.ok(tabId, `the panel was opened for a tab (${target.url()})`);
  console.log(`ok  toolbar click opened the side panel for tab ${tabId}`);

  const panel = await target.asPage();
  // Reading the page needs activeTab, which only the click grants: the shipped manifest has no host access.
  await panel.waitForFunction(() => globalThis.document.querySelector("#verdict")?.textContent?.trim(), {
    timeout: 20_000,
  });
  const verdict = await panel.$eval("#verdict", (el) => el.textContent.trim());
  const codes = await panel.$$eval("#content .finding", (els) => els.map((e) => e.dataset.code));
  assert.ok(codes.includes("slot-div-missing"), `the panel read the demo page (got ${codes.join(", ")})`);
  console.log(`ok  panel read the page through activeTab: ${verdict}`);
} finally {
  await browser.close();
  server.close();
}
