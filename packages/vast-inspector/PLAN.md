# Plan — VAST Inspector (P1.1)

Standalone tool: Python package, CLI and MCP server. OpenAds core will later import it (Delivery Doctor, SpringServe Copilot's `inspect_vast_tag`).

## Features → brainstorm sub-points

| # | Sub-point | How | Module |
| --- | --- | --- | --- |
| 1 | Paste a VAST or VMAP tag, or a SpringServe demand tag ID | Input is a URL, raw XML, a file, `demo:<scenario>`, or `springserve:<id>` (reads `vast_endpoint_url` through the SpringServe API) | `inspector`, `springserve` |
| 2 | Follow the wrapper chain hop by hop, time per hop and total | httpx fetcher with timing, size cap, loop and depth detection (default limit 5), every wrapper path in a pod followed; trackers merged down the chain | `fetch`, `chain` |
| 3 | Validate VAST 2.0–4.4 | Version-aware rules from the spec: required elements, media files, durations, MIME types, tracking events, pods, categories | `parse`, `rules` |
| 4 | CTV checks | Mezzanine, renditions and bitrates, SSAI-safe (no VPAID / JS), UniversalAdId, aspect ratio, pod sequence and fit into a break | `ctv` |
| 5 | Macro check | Unreplaced macros (IAB `[X]`, `{{X}}`, `%%X%%`, `${X}`), device ID / IFA type / bundle / IP / UA / LMT / privacy params present and well-formed | `macros` |
| 6 | CTV request emulator | Roku, Fire TV, Android TV profiles: fill macros, send as the device (UA) or as SSAI (`X-Device-*` headers) | `devices` |
| 7 | Error code explainer | 100–902: meaning, usual cause, fix | `errors` |
| 8 | Tracker checks | Impression, quartiles, error URL present and well-formed; optional `--fire-trackers` to call them and time each | `trackers` |

Every result leads with a **verdict**, then evidence; assumed thresholds are labelled.

## Interfaces

- Python: `inspect_tag(tag, ...) -> Inspection`, `inspect_xml(xml)`, `explain_error(code)`, `check_macros(url)`.
- CLI: `vast-inspector inspect|explain|macros|devices|demo|serve`.
- MCP tools: `inspect_vast_tag`, `explain_vast_error`, `check_vast_macros`, `list_ctv_devices`.

## Tests

Synthetic fixtures (fictional `*.example` hosts) for every rule; httpx MockTransport for chains (slow hops, timeouts, loops, 404s, oversize, empty, broken XML); malformed input; CLI and MCP smoke tests; ≥ 80 % coverage. Opt-in `live` tests against Google's public IMA sample tags and (with credentials) SpringServe.

## Open questions

- None blocking. Thresholds for CTV renditions are configurable and flagged as assumptions.
