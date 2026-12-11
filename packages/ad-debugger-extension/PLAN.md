# Plan: P1.4 On-site Ad Debugger

Scope comes from `docs/01-brainstorm.md` (P1.4). Architecture and safety rules come from `docs/02-design.md` and the workspace brief: TypeScript, Manifest V3, no remote code, minimal permissions, works offline.

## Features, mapped to the doc's sub-points

| Sub-point                                                                                     | Where                                                                                                                      |
| --------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| Browser extension or bookmarklet for any page                                                 | Extension: `static/manifest.json`, `src/extension/background.ts`, `src/extension/panel.ts`. No bookmarklet (see Decisions) |
| Lists every GPT slot: ad unit path, sizes, key-values, line item ID, creative ID, render time | `readGpt` in `src/collector/collect.ts`; `slotRow` in `src/core/analyze.ts`; Slots tab in `src/extension/view.ts`          |
| Prebid panel: bidders called, bids, CPMs, timeouts, winner and why                            | `readPbjs` (reduces `pbjs.getEvents()`); `unitRow` explains the winner; Prebid tab                                         |
| Consent (TCF / GPP) status and whether it blocks demand                                       | `readConsent`; `checkConsent` maps consent to personalised / non-personalised / limited; Consent tab                       |
| Page impact: ad load time, layout shift (CLS), heavy ads                                      | `readPage`, `cumulativeLayoutShift`, shift attribution; `checkPage`; Page tab                                              |
| "Copy debug report" button                                                                    | `toMarkdown` and `toJson` in `src/core/format.ts`; buttons in the panel                                                    |

## Module layout

```
src/core/        pure TypeScript, no browser or chrome API
  types.ts       Snapshot (what the page said) and Report (what it means)
  analyze.ts     Snapshot -> Report: 47 checks, verdict first
  format.ts      Report -> Markdown / JSON, with identifiers masked
  demo.ts        synthetic scenarios (broken, healthy) and their reference snapshots
src/collector/   runs in the page's main world; reads, never writes
  collect.ts     install() records events; snapshot() reads GPT, Prebid, CMP, performance
src/extension/   background.ts (opens the panel), panel.ts (inject, record, copy), view.ts (DOM)
src/cli.ts       ad-debugger report | demo
src/index.ts     library entry point
demo/            fake googletag / pbjs / CMP that replay a scenario, and two demo pages
scripts/         build (esbuild), demo server, package, opt-in end-to-end run
```

## Decisions

- **Extension, not bookmarklet.** A bookmarklet cannot run on sites with a strict content security policy and cannot record from page load.
- **Side panel**, so the page stays visible while you read the report.
- **`activeTab` + `scripting` + `sidePanel`, no host permissions.** The toolbar click grants access to one tab. The collector is injected into the main world with `chrome.scripting.executeScript`.
- **Works when opened late.** The collector reads history the page still has: `pbjs.getEvents()`, `getResponseInformation()`, buffered layout-shift entries and resource timing. "Record from page load" reloads the tab and re-offers the collector until the new document has it.
- **No Python package and no MCP tool.** The data only exists in a browser tab. The same core ships as a Node CLI and library, and the JSON snapshot is the hand-off to other tools. This is an exception to the "Python API + CLI + MCP" rule for standalone tools, logged in the workspace `PROGRESS.md`.
- **Privacy by default.** No query string, no consent strings, user-identifier key-values masked.

## Test plan

- Unit tests (vitest + happy-dom): every check in `analyze.ts` by mutating a healthy snapshot; the formatter; the CLI; the panel view; the collector against the fake ad stack with fake timers, against hostile pages, and with faked performance observers. Coverage target 80% on core logic.
- The collector's findings on the replayed demo page must equal those of the reference snapshot.
- Opt-in end-to-end (`npm run e2e`): the built extension in Playwright's Chromium against the demo pages.
- CI: typecheck, lint, tests with coverage, build, CLI demo. No browser and no credentials.

## Open questions

- Chrome Web Store listing: not planned for v0.1.0. Publishing needs the owner's approval.
- Amazon TAM / other wrappers, and IMA video: later versions.
