# Plan: P1.3 sellers.json + schain Validator

## Features → modules

| # | Brainstorm sub-feature | Module | Notes |
| --- | --- | --- | --- |
| 1 | Validates a sellers.json file against the IAB spec | `sellersjson.py` | Every Parent / Identifier / Seller field: required, type, enum, confidential rules, root domains, duplicate or conflicting seller IDs. Access checks (HTTPS, Content-Type). Findings are capped per kind and counted, because real files hold 100,000+ sellers |
| 2 | Parses an OpenRTB schain object (from a bid request or a URL parameter) | `schain.py` | `source.schain` (2.6 / 3.0), `source.ext.schain` (2.5), `ext.schain` (≤ 2.4), the OpenRTB 3.0 envelope, a bare object, a `{"schain": …}` wrapper, the Prebid config form, a URL with `schain=`, and the serialized value. Field-level rules. `serialize()` goes back the other way |
| 3 | Walks each node: is the seller in that ASI's sellers.json, is the chain complete, is it consistent with ads.txt? | `walk.py` | Per node: sellers.json lookup, seller type by position, link between hops, inline name/domain, owner check. ads.txt / app-ads.txt: final seller authorised, every hop listed, DIRECT vs RESELLER |
| 4 | Visual supply-path diagram: publisher → SSP → reseller → DSP | `diagram.py` | Text (terminal), Mermaid (chat / Markdown) and standalone SVG; each arrow is one node, coloured by its status |

Shared: `models.py`, `render.py` (terminal text), `demo.py` (synthetic world), `cli.py`, `server.py` (MCP).

Reused from `adstxt-manager` (pinned at v0.1.0): the fetcher (redirect rules, size caps, internal-address guard), the sellers.json cache and index, the ads.txt / app-ads.txt parser and locator, and the public-suffix helpers.

## Interfaces

- Python: `validate_chain(source, site=…, app=…)`, `check_sellers_json(target)`, `validate_sellers_json(body)`, `parse_schain(source)`, `serialize(chain)`, `text_diagram / mermaid / svg(report)`.
- CLI: `schain-validator chain | sellers | parse | demo | serve`.
- MCP (read-only): `validate_schain`, `validate_sellers_json`, `convert_schain`.

## Test plan

- Parser: every example in the SupplyChain spec, round-tripped both ways; each location in a bid request; each structure rule.
- sellers.json: the spec's sample file is valid; one test per rule; cap and totals; access checks.
- Walk: an in-memory web per test; every demo chain finds exactly its planted problems.
- Diagram, CLI and MCP (in-process client) smoke tests; ≥ 80 % coverage.
- Opt-in live tests (`-m live`): a real sellers.json (`SCHAIN_LIVE_DOMAIN`).

## Open questions

None blocking. Two things are judgement calls and are marked as assumptions in the output: "the seller's domain at hop N should be the system at hop N-1", and "every hop, not only the final seller, should be in ads.txt".
