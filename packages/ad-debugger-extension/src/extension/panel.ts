/**
 * The side panel. It injects the collector into the tab the user clicked the toolbar icon on (activeTab),
 * asks it for a snapshot, and draws the report. Nothing leaves the browser.
 */

import { GLOBAL } from "../collector/global.js";
import { analyze } from "../core/analyze.js";
import { demoSnapshot } from "../core/demo.js";
import { toJson, toMarkdown } from "../core/format.js";
import type { Report, Snapshot } from "../core/types.js";
import { createView, verdictClass, type Tab } from "./view.js";

/** How long after the page's load event to wait for late ads before reading the page. */
const SETTLE_MS = 2500;
const REINJECT_MS = 25;
const RECORD_LIMIT_MS = 45_000;

const $ = <T extends HTMLElement>(id: string): T => document.getElementById(id) as T;
const view = createView(document);
const live = typeof chrome !== "undefined" && !!chrome.scripting;
const state: { snapshot: Snapshot | null; report: Report | null; tab: Tab; busy: boolean } = {
  snapshot: null,
  report: null,
  tab: "summary",
  busy: false,
};

function status(text: string): void {
  $("status").textContent = text;
}

function draw(): void {
  const { report, snapshot } = state;
  view.tabs($("tabs"), report, state.tab, (tab) => {
    state.tab = tab;
    draw();
  });
  const verdict = $("verdict");
  verdict.hidden = !report;
  for (const id of ["copy", "copy-json"]) $<HTMLButtonElement>(id).disabled = !report;
  for (const id of ["refresh", "record"]) $<HTMLButtonElement>(id).disabled = !live || state.busy;
  if (!report || !snapshot) return;
  verdict.textContent = report.verdict;
  verdict.className = `verdict ${verdictClass(report)}`;
  view.content($("content"), report, snapshot, state.tab);
}

function show(snapshot: Snapshot, note: string): void {
  state.snapshot = snapshot;
  state.report = analyze(snapshot);
  status(note);
  draw();
}

async function tabId(): Promise<number> {
  const fromUrl = Number(new URLSearchParams(location.search).get("tab"));
  if (Number.isInteger(fromUrl) && fromUrl > 0) return fromUrl;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab?.id === undefined) throw new Error("No tab to read.");
  return tab.id;
}

async function inject(id: number, immediately = false): Promise<void> {
  await chrome.scripting.executeScript({
    target: { tabId: id },
    files: ["collector.js"],
    world: "MAIN",
    injectImmediately: immediately,
  });
}

async function capture(): Promise<Snapshot> {
  const id = await tabId();
  await inject(id);
  const [res] = await chrome.scripting.executeScript({
    target: { tabId: id },
    world: "MAIN",
    args: [GLOBAL],
    // Runs in the page: only the argument is available here, nothing from this file.
    func: (name: string) =>
      (window as unknown as Record<string, { snapshot(): Promise<unknown> }>)[name]?.snapshot(),
  });
  const snap = res?.result as Snapshot | undefined;
  if (!snap || snap.schema !== 1) throw new Error("The page did not answer.");
  return snap;
}

function explain(err: unknown): string {
  const msg = err instanceof Error ? err.message : String(err);
  if (/cannot access|permission|chrome:\/\/|extensions gallery|cannot be scripted/i.test(msg)) {
    return "Chrome does not let the debugger read this tab yet. Click the Ad Debugger toolbar icon on the tab you want to check (browser pages such as chrome:// can never be read).";
  }
  return `Could not read the page: ${msg}`;
}

async function refresh(): Promise<void> {
  if (!live || state.busy) return;
  state.busy = true;
  status("Reading the page…");
  draw();
  try {
    const snap = await capture();
    show(
      snap,
      snap.recordedFromLoad
        ? "Recorded from page load."
        : "Read after page load. Use Record from page load for slot timings.",
    );
  } catch (err) {
    if (!state.report) view.message($("content"), explain(err));
    status(explain(err));
  } finally {
    state.busy = false;
    draw();
  }
}

/** Reload the tab and keep injecting the collector until the new document has it, so no ad event is missed. */
async function record(): Promise<void> {
  if (!live || state.busy) return;
  state.busy = true;
  status("Reloading the page and recording…");
  draw();
  try {
    const id = await tabId();
    await new Promise<void>((resolve, reject) => {
      // A reload swaps the document at a moment we cannot observe without more permissions, so keep
      // offering the collector: it installs once per document and ignores repeats.
      const offer = () => void inject(id, true).catch(() => undefined);
      const timer = setInterval(offer, REINJECT_MS);
      const stop = () => {
        clearInterval(timer);
        clearTimeout(limit);
        chrome.tabs.onUpdated.removeListener(onUpdated);
      };
      const limit = setTimeout(() => {
        stop();
        resolve(); // a page that never finishes loading still gets read
      }, RECORD_LIMIT_MS);
      let loading = false;
      const onUpdated = (changed: number, info: { status?: string }) => {
        if (changed !== id) return;
        offer();
        if (info.status === "loading") loading = true;
        if (info.status === "complete" && loading) {
          stop();
          // A fast page can finish loading between two offers; make sure the new document has the collector.
          void inject(id, true).then(resolve, () => resolve());
        }
      };
      chrome.tabs.onUpdated.addListener(onUpdated);
      chrome.tabs.reload(id).catch((err: unknown) => {
        stop();
        reject(err instanceof Error ? err : new Error(String(err)));
      });
    });
    status("Page loaded. Waiting a moment for late ads…");
    await new Promise((r) => setTimeout(r, SETTLE_MS));
    const snap = await capture();
    show(
      snap,
      snap.recordedFromLoad
        ? "Recorded from page load. Press Refresh if ads are still arriving."
        : "The page requested ads before the recorder could attach, so slot timings are partial.",
    );
  } catch (err) {
    status(explain(err));
  } finally {
    state.busy = false;
    draw();
  }
}

async function copy(textValue: string, what: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(textValue);
    status(`${what} copied.`);
  } catch {
    status("Could not copy: the clipboard is not available here.");
  }
}

$("refresh").addEventListener("click", () => void refresh());
$("record").addEventListener("click", () => void record());
$("demo").addEventListener("click", () =>
  show(demoSnapshot("broken"), "Showing synthetic demo data, not this page."),
);
$("copy").addEventListener("click", () => {
  if (state.report && state.snapshot) void copy(toMarkdown(state.report, state.snapshot), "Debug report");
});
$("copy-json").addEventListener("click", () => {
  if (state.report && state.snapshot) void copy(toJson(state.report, state.snapshot), "JSON");
});

draw();
if (live) void refresh();
else show(demoSnapshot("broken"), "Preview outside the extension: showing synthetic demo data.");
