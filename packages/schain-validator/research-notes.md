# Research notes

Specs and libraries this tool is built against, checked on 2026-12-06.

| Spec / library | Version | Source |
| --- | --- | --- |
| sellers.json | **1.0** (July 2019; `version` must be "1.0") | https://github.com/InteractiveAdvertisingBureau/Supply-Chain-Validation/blob/main/sellers-json.md |
| SupplyChain object | **1.0** (`ver` must be "1.0") | https://github.com/InteractiveAdvertisingBureau/openrtb/blob/main/supplychainobject.md |
| OpenRTB | 2.6 (`source.schain`), 2.5 (`source.ext.schain`), ≤ 2.4 (`ext.schain`), 3.0 (`source.schain`) | https://github.com/InteractiveAdvertisingBureau/openrtb2.x |
| ads.txt / app-ads.txt | 1.1 / 1.0, through `adstxt-manager` v0.1.0 | https://github.com/mzayeem17/openads-core-v1/tree/main/packages/adstxt-manager |
| MCP Python SDK | `mcp` 2.3.0 (`MCPServer`) | https://github.com/modelcontextprotocol/python-sdk |

## Rules used (sellers.json 1.0)

- **Location:** `/sellers.json` on the advertising system's root domain (public suffix + 1), HTTPS preferred, `Content-Type: application/json`. Redirect rules are the same as ads.txt. Cache for 7 days unless HTTP headers say otherwise.
- **Parent:** `sellers` (array, required; every seller must be listed, even confidential ones), `version` (string, required, only "1.0"), `identifiers`, `contact_email`, `contact_address`, `ext` (all optional).
- **Identifier:** `name` and `value`, both required strings. Standard names are `TAG-ID` and `DUNS`.
- **Seller:**
  - `seller_id`: string, required. The same value as in ads.txt and in a schain node's `sid`. One ID maps to one entity; one entity may have many IDs.
  - `seller_type`: required; `PUBLISHER`, `INTERMEDIARY` or `BOTH`, case-insensitive.
  - `is_confidential`, `is_passthrough`: integer 0 or 1, default 0.
  - `name`: required unless `is_confidential` is 1.
  - `domain`: required unless the seller is confidential or has no web presence. A root domain, not a URL. For `INTERMEDIARY` and `BOTH` it should be the root domain of the seller's own sellers.json.
  - `comment`, `ext`: optional.

## Rules used (SupplyChain object 1.0)

- **SupplyChain:** `complete` (integer 0 or 1, required), `nodes` (array, required), `ver` (string, required), `ext`.
- **Node:** `asi` (required; the system's canonical domain, the same value as in ads.txt), `sid` (required; at most 64 characters; the same value as `publisher.id` in the request that system sends), `hp` (required; should be 1 in version 1.0), `rid`, `name`, `domain`, `ext`. `name` and `domain` should be left out when sellers.json already has them.
- **Order:** in a complete chain the first node is the owner's direct account and the last node is the system that sends the request. Every reseller appends its own node. A reseller that starts a chain where none existed sets `complete` to 0.
- **URL parameter** (suggested name `schain`): `{ver},{complete}!{asi},{sid},{hp},{rid},{name},{domain}[,{ext}]!…`. Optional values may be empty and trailing commas may be dropped. Values are URL-encoded when they need it or hold `,` or `!`; the separating commas are not encoded.

## What follows from the two specs together

These are how the node walk decides, since neither spec has a single "how to verify a chain" section:

- Node 1 of a complete chain is the inventory owner, so its seller entry is `PUBLISHER` or `BOTH`.
- Node N > 1 says "the system at node N-1 sells through this system", so its seller entry is `INTERMEDIARY` or `BOTH`, and its `domain` should be node N-1's domain. This second part is reported as a judgement call, because companies own several domains.
- The publisher's ads.txt must authorise the final seller (last node). Listing every hop is common practice but not required by the spec, so a missing middle hop is a warning marked as a judgement call.
- A node-1 account is the owner's own, so ads.txt should list it as DIRECT; later nodes are RESELLER.

## Tried on real files

The sellers.json validator was run against three large exchanges' public files (4,000 to 8,000 sellers each, about 1 to 4 seconds). It found real issues of the kinds the rules describe: URLs and subdomains in `domain`, invalid `seller_type` values, and missing names. No results from those files are stored in this repo.
