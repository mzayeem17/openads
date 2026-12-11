# Plan: inapp-ad-debugger (P1.5)

## Scope (from docs/01-brainstorm.md, P1.5 "extends #9")

| Sub-feature in the doc | Where it lives |
| --- | --- |
| Reads app-ads.txt for a bundle and checks it against store developer URLs | `appads.py` (uses `adstxt-manager` for the store lookup, fetch and parse); CLI `appads`, `inspect --app-ads`; MCP `check_app_ads` |
| Inspects proxied ad requests (Charles / mitmproxy export) for SDK, mediation waterfall and bid data | `capture.py` (HAR, Charles JSON), `sdks.py` (catalogue), `extract.py` (OpenRTB and vendor fields, bids), `inspect.py` (sessions) |
| Flags missing IDFA / GAID, consent strings and app bundle mismatches | `inspect.py` checks: `ids`, `consent`, `bundle` |

Added because a capture makes them cheap: delivery findings (cleartext, failed, slow, bid under floor, no fill) and the comparison of the capture's networks and seller IDs with app-ads.txt.

## Modules

```
src/inapp_ad_debugger/
  models.py    pydantic models: Report, Finding, AdCall, Session, AppAdsCheck
  capture.py   HAR 1.2 and Charles JSON -> Exchange list; refuses other formats with a hint
  sdks.py      catalogue of SDK hosts by role; user-extendable
  extract.py   one request -> signals (bundle, ID, LMT, ATT, consent, schain), one response -> bids
  inspect.py   classify, group into ad opportunities, run the checks, write the verdict
  appads.py    locate and read app-ads.txt, compare with the capture
  render.py    text report
  demo.py      two synthetic captures and an in-memory web
  cli.py       typer CLI
  server.py    MCP server (read-only)
```

## Test plan

- Capture formats: HAR, Charles JSON, encoded bodies, every refused format.
- One test per finding code, each from a minimal synthetic capture, plus the healthy case.
- Sessions: gap split, waterfall vs bidding, fill and no fill.
- app-ads.txt on an in-memory web: found, not found, listing without a developer URL, file errors, missing network, missing seller.
- CLI and MCP server end to end on the demo captures.
- Opt-in live tests (`-m live`) for a real store lookup and the user's own capture.
- Target: at least 80% coverage (currently 97%).

## Decisions

- **HAR first.** Native Charles sessions and mitmproxy flow files are binary and version-bound; both tools export HAR.
- **No decryption, no replay.** The tool reads what the proxy already decrypted.
- **Mask by default.** A capture is personal data.
- **Best-effort catalogue.** SDK hosts change; the list is data, not logic, and users can extend it.
- **Session heuristic.** A mediation call or a 5 s gap starts a new ad opportunity. Marked as a judgement call where it drives a finding.
