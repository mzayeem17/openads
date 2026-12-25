# schain-validator

[![CI](https://github.com/mzayeem17/openads/actions/workflows/ci.yml/badge.svg)](https://github.com/mzayeem17/openads/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/mzayeem17/openads/blob/main/packages/schain-validator/LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![MCP server](https://img.shields.io/badge/MCP-server-teal.svg)

**Validate a sellers.json file, and walk an OpenRTB supply chain (schain) node by node against sellers.json and ads.txt. An open-source supply chain validator for the command line, Python and Claude (MCP).**

![Supply path for the "unauthorized" demo chain](https://raw.githubusercontent.com/mzayeem17/openads/main/packages/schain-validator/docs/demo.svg)

Part of **OpenAds by Zayeem**, open-source tools for ad ops, yield and ad troubleshooting: [OpenAds GAM](https://github.com/mzayeem17/openads/tree/main/packages/openads-gam) · [OpenAds SpringServe](https://github.com/mzayeem17/openads/tree/main/packages/openads-springserve) · [OpenAds Buy Side](https://github.com/mzayeem17/openads/tree/main/packages/openads-buyside) · [vast-inspector](https://github.com/mzayeem17/openads/tree/main/packages/vast-inspector) · [adstxt-manager](https://github.com/mzayeem17/openads/tree/main/packages/adstxt-manager) · [schain-validator](https://github.com/mzayeem17/openads/tree/main/packages/schain-validator) · [ad-debugger-extension](https://github.com/mzayeem17/openads/tree/main/packages/ad-debugger-extension) · [inapp-ad-debugger](https://github.com/mzayeem17/openads/tree/main/packages/inapp-ad-debugger) · [creative-safety-scanner](https://github.com/mzayeem17/openads/tree/main/packages/creative-safety-scanner)

> v0.1.3 · Demo mode needs no credentials and no network

## Why this exists

Buyers increasingly refuse to bid when they cannot verify who is selling. The supply chain object in a bid request is meant to prove it, but it is a string of domains and IDs that nobody can check by eye. A wrong seller ID, a hop that is missing, or a reseller the publisher never authorised lowers bids or blocks them, and the seller rarely finds out why.

`schain-validator` checks the chain the way a buyer would. Paste a bid request, an ad tag URL with `schain=`, or the chain itself. It looks up every seller ID in that system's sellers.json, checks that the hops link up and that the publisher's ads.txt authorises the path, and draws the supply path. Every result starts with a verdict, followed by the node-by-node evidence.

## What it answers

- **"Is this supply chain valid?"** Every node checked for structure, for a matching sellers.json entry and for the right seller type.
- **"Is this path authorised by the publisher?"** Each hop checked against ads.txt or app-ads.txt, with the exact line to add when one is missing.
- **"Is our sellers.json correct?"** The whole file validated against the IAB spec, including how it is served.
- **"Can I see the path?"** A diagram from publisher to buyer, as text, Mermaid or SVG.

## Who it is for

- **SSPs, exchanges and resellers** who publish a sellers.json and pass schain.
- **Publisher ad ops** checking how their inventory is represented downstream.
- **Buyers and supply path teams** verifying a path before they bid on it.

It runs three ways: as a command-line tool, as a Python library, and as an MCP server so you can ask Claude.

## 60-second quick start (demo mode: no credentials, no network)

It is on [PyPI](https://pypi.org/project/schain-validator/), so there is nothing to clone. `uvx` comes with [uv](https://docs.astral.sh/uv/) and runs the tool in its own environment. If you prefer pip: `pip install schain-validator`, then run the same commands without `uvx`.

```bash
uvx schain-validator chain demo:unauthorized
uvx schain-validator sellers demo:sloppy-exchange.example
uvx schain-validator demo                 # list every demo chain and file
```

Demo mode serves synthetic files from fictional `*.example` publishers and exchanges. The first command prints:

```text
Broken at node 3 (openlane-exchange.example, sid hv-42): Node 3 is the final seller, but
northwind-sports.example's ads.txt does not list openlane-exchange.example, hv-42. Buyers will treat
this request as unauthorised.

[ Northwind Sports ]  Publisher · northwind-sports.example
   │  ✓ node 1: sid pub-1002 · PUBLISHER · ads.txt DIRECT
   ▼
[ brightpath-ssp.example ]  SSP / exchange · Brightpath SSP
   │  ! node 2: sid bp-10 · INTERMEDIARY · not in ads.txt
   ▼
[ harborview-ads.example ]  Reseller · Harborview Ads
   │  ✗ node 3: sid hv-42 · INTERMEDIARY · not in ads.txt
   ▼
[ openlane-exchange.example ]  Reseller
   │  bid request
   ▼
[ Buyer ]  DSP
```

To check real traffic:

```bash
uvx schain-validator chain request.json                       # a bid request you captured
uvx schain-validator chain 'https://…/vast?…&schain=1.0,1!ssp.com,1234,1' --site yoursite.com
uvx schain-validator sellers yourexchange.com
```

## Features

| | What it does |
| --- | --- |
| **sellers.json validation** | Checks every field against sellers.json 1.0: `version`, `sellers`, `identifiers` (TAG-ID, DUNS), contact fields, and for each seller `seller_id`, `seller_type` (PUBLISHER / INTERMEDIARY / BOTH), `is_confidential`, `is_passthrough`, `name` and `domain`. It catches missing required fields, wrong types (a numeric `seller_id`, `"1"` as a flag), URLs or subdomains in `domain`, duplicate entries, and one `seller_id` used for two companies. It also checks how the file is served (HTTPS, Content-Type, an HTML page instead of JSON). Large files are fine: findings are capped per kind and the totals are kept. |
| **schain parsing** | Reads the chain from a bid request at `source.schain` (OpenRTB 2.6 and 3.0), `source.ext.schain` (2.5) or `ext.schain` (2.4 and earlier), from a bare schain object, from a Prebid-style config, from any URL with a `schain=` parameter, or from the serialized value. It warns when two locations disagree. `parse` converts between JSON and the URL parameter form. |
| **Structure rules** | `ver` is "1.0", `complete` is 0 or 1, every node has `asi`, `sid` and `hp`; `asi` is a bare domain, `sid` is at most 64 characters, `hp` is 1. It also flags repeated nodes, loops, unknown fields, very long paths, and a `publisher.id` that does not match the last node's `sid`. |
| **Node walk: sellers.json** | For every node it fetches that system's sellers.json (cached for 7 days) and checks that the `sid` exists. Node 1 of a complete chain must be a PUBLISHER or BOTH account; later nodes must be INTERMEDIARY or BOTH. It checks that each hop's seller is the system in the hop before it, and flags confidential sellers, systems with no sellers.json, and `name` / `domain` in a node that repeat or contradict sellers.json. |
| **Node walk: ads.txt** | Finds the publisher's ads.txt (from `--site` or `site.domain`) or app-ads.txt (from `--app`), then checks that the final seller is authorised, that every hop is listed, and that node 1 is DIRECT and later nodes are RESELLER. Each missing line comes with the exact line to add. |
| **Supply-path diagram** | Publisher → SSP → reseller → buyer, one arrow per node, marked ✓ / ! / ✗. As text in the terminal, as Mermaid for chat and Markdown (`--mermaid`), or as a standalone SVG file (`--svg path.svg`). |

Findings are **errors** (a buyer cannot verify the path, or the file breaks the spec), **warnings** (the path is weaker than it should be) or **info**. Judgement calls are marked as assumptions. Examples: "a hop's seller domain should be the previous system" and "every hop, not only the final seller, should be in ads.txt".

### Demo chains

| Target | What is planted |
| --- | --- |
| `demo:clean` | Nothing. A bid request with two hops that all check out |
| `demo:direct` | Nothing. An ad tag URL with one direct hop |
| `demo:unknown-seller` | The last node's `sid` is not in the exchange's sellers.json |
| `demo:missing-hop` | `complete=1`, but the chain starts at an intermediary |
| `demo:unauthorized` | Three hops; the publisher's ads.txt does not authorise the resellers |
| `demo:spliced` | Node 2 is another publisher's account |
| `demo:skipped-hop` | Node 2's seller is not the system in node 1 |
| `demo:incomplete` | `complete=0`: a reseller started the chain |
| `demo:malformed` | A serialized chain with a wrong version, a URL as `asi`, `hp=0` and a missing `sid` |
| `demo:ctv` | A CTV app request: chain in the OpenRTB 2.5 location, a confidential seller, a system with no sellers.json, and app-ads.txt |

## CLI

```bash
schain-validator chain SOURCE [--site DOMAIN] [--app DEVELOPER_URL | store:<listing URL>] [--ads-txt FILE_OR_URL]
                              [--mermaid] [--svg path.svg] [--json] [-q] [--no-sellers] [--no-ads-txt]
                              [--sellers-url exchange.com=https://.../sellers.json] [--no-cache]
                              [--timeout 10] [--allow-private]
schain-validator sellers TARGET... [--examples 20] [--json] [-q]
schain-validator parse SOURCE [--to json|param]      # convert; no network
schain-validator demo                                # demo chains and files
schain-validator serve                               # MCP server over stdio
```

`SOURCE` is a bid request or schain as JSON (text, a file, or `-` for stdin), a URL with `schain=`, the serialized value, or `demo:<name>`. A sellers `TARGET` is a domain, a sellers.json URL, a local file, or `demo:<domain>`. `chain` and `sellers` exit with code 1 when they find errors, so you can run them in CI.

## Python

```python
from schain_validator import Context, check_sellers_json, validate_chain

r = validate_chain("demo:unauthorized")
print(r.verdict)
for hop in r.hops:
    print(hop.node, hop.asi, hop.sid, hop.seller_type, hop.ads_txt, hop.status)
for f in r.findings:
    print(f.severity, f.node, f.code, f.message)

ctx = Context.create()  # share one sellers.json cache across many chains
r = validate_chain(bid_request_dict, site="yoursite.com", diagram="mermaid", ctx=ctx)
s = check_sellers_json("yourexchange.com", ctx=ctx)
ctx.close()
```

## MCP (Claude Desktop / Claude Code)

The server has three read-only tools: `validate_schain`, `validate_sellers_json` and `convert_schain`. They only read public files. Nothing is uploaded or changed anywhere.

Claude Code:

```bash
claude mcp add schain-validator -- uvx schain-validator serve
```

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "schain-validator": { "command": "uvx", "args": ["schain-validator", "serve"] }
  }
}
```

Then ask: *"Validate demo:spliced and show me the supply path"* or *"Is this schain authorised for mysite.com? 1.0,1!ssp.com,1234,1"*

## Configuration

No credentials are needed. One optional setting: create a `.env` file in the folder you run the command from (template: [`.env.example`](https://github.com/mzayeem17/openads/blob/main/packages/schain-validator/.env.example)) and set `SCHAIN_CACHE_DIR`, the sellers.json cache folder. It defaults to `~/.cache/schain-validator`.

## Development

```bash
git clone https://github.com/mzayeem17/openads.git
cd openads/packages/schain-validator
uv sync
uv run pytest                 # unit tests, no network
uv run pytest -m live         # opt-in: real fetches (SCHAIN_LIVE_DOMAIN=exchange.com to check a real file)
uv run ruff check . && uv run ruff format --check . && uv run mypy src
```

## Limitations

- sellers.json is fetched from `https://<asi>/sellers.json`, plus a few known exceptions (for example google.com). If a system hosts it somewhere else, pass `--sellers-url exchange.com=https://...`.
- Very large sellers.json files (some exchanges publish 100 MB or more) are downloaded once and then cached. The first run against them is slow.
- The link check between hops compares domains. A company that runs its exchange under one domain and its seller entry under another shows up as a warning, marked as a judgement call.
- ads.txt `INVENTORYPARTNERDOMAIN` is not followed. For inventory sold by a partner (common in CTV), pass the partner's file with `--ads-txt`.
- For apps, a bid request only has the bundle ID. Pass `--app` with the developer URL or `store:<listing URL>` so the tool can find app-ads.txt.
- It checks the chain a request carries. It cannot prove the request really came through that path.
- Some hosts block datacenter IPs or unknown user agents. If a fetch fails, check whether the file loads in a browser before you conclude it is missing.

## Feedback

If a chain is judged wrongly or a check you need is missing, please [open an issue](https://github.com/mzayeem17/openads/issues). A star helps other ad ops teams find the project.

## License

MIT. OpenAds by Zayeem.
