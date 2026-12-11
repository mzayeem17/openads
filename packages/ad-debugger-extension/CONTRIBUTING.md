# Contributing

Thanks for helping. These rules keep the project safe to use.

## Setup

Node 22.13 or newer.

```bash
npm install
npm run typecheck
npm run lint
npm test
npm run build      # writes dist/extension, dist/cli.js and dist/demo
npm run demo       # demo pages on http://localhost:4173
```

`npm run e2e` loads the built extension in Playwright's Chromium and drives the real panel against the demo page. It is opt-in: run `npx playwright install chromium` once. CI does not run it.

`npm run e2e:toolbar` clicks the real toolbar icon (through Puppeteer) on the extension exactly as shipped, with no host permissions, and checks that the side panel opens and reads the demo page. CI runs it.

## Rules

1. **No real data.** Never commit a debug report, snapshot or screenshot from a real site, or the names, ad unit paths, line item IDs, bidder names or domains of real clients, publishers or partners. Use the synthetic scenarios in `src/core/demo.ts` with fictional names ("Acme News", "Northwind Sports") on `*.example` hosts.
2. **No secrets.** The tool needs no credentials.
3. **Read-only.** The collector only reads the page and listens. Never add code that changes the page's ad setup, calls `refresh()`, sets targeting or writes storage.
4. **Nothing leaves the browser.** No network requests from the extension, no telemetry, no remote code. Everything it runs is in the package.
5. **Minimal permissions.** The manifest asks for `activeTab`, `scripting` and `sidePanel`. A change that needs another permission or a host permission needs a very good reason in the PR.
6. **Page data is untrusted.** Every call into page objects goes through `safe()` in the collector, and the panel writes page strings as text, never as HTML.
7. **Findings lead with a verdict.** Give every new rule a stable `code`, a `fix` where there is one, and a test. Set `assumption: true` if the rule is a judgement call rather than something the page or a spec states.
8. Use conventional commits (`feat:`, `fix:`, `test:`, `docs:`) and one branch per feature.
