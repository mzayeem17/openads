# Research notes

Specs and libraries this tool is built against, checked on 2026-12-06.

| Spec / library | Version | Source |
| --- | --- | --- |
| ads.txt | **1.1** (final July/August 2022; text last edited 2026-03, no version change) | https://github.com/InteractiveAdvertisingBureau/Supply-Chain-Validation/blob/main/ads.txt%20v1.1.md · https://iabtechlab.com/ads-txt/ |
| app-ads.txt | 1.0 (text last edited 2026-03) | https://github.com/InteractiveAdvertisingBureau/Supply-Chain-Validation/blob/main/app-ads.txt.md |
| sellers.json | **1.0** (`version` must be "1.0"; text last edited 2026-04) | https://github.com/InteractiveAdvertisingBureau/Supply-Chain-Validation/blob/main/sellers-json.md |
| ads.txt 1.1 implementation guide | 2022 | https://iabtechlab.com/wp-content/uploads/2022/04/Ads.txt-1.1-Implementation-Guide.pdf |
| Public Suffix List | `publicsuffixlist` 1.1.2.20261206 (list bundled, no network) | https://pypi.org/project/publicsuffixlist/ · https://publicsuffix.org |
| MCP Python SDK | `mcp` 2.3.0 (`MCPServer`) | https://github.com/modelcontextprotocol/python-sdk |

## Rules used (ads.txt 1.1)

- **File location:** `/ads.txt` on the root domain (public suffix + 1). Subdomains have their own files only when the root file declares them with `SUBDOMAIN=` (§3.1, §5.5). Prefer HTTPS and fall back to HTTP.
- **Redirects (§3.1):** follow any number of redirects that stay inside the original root domain. **One** redirect outside it is allowed. If the third-party location redirects again, that is an error.
- **Status codes:** 2xx means read the file; 404 means "no file", so no seller is authorised; 401 means restricted; any other error means keep the last good copy.
- **Content type (§3.2):** must be `text/plain`. Anything else is an error and the content is ignored. This catches HTML error pages served with status 200.
- **Empty file (§3.2.1):** an empty file is deprecated since 2020-03-01. Use the placeholder `placeholder.example.com, placeholder, DIRECT, placeholder`.
- **Record:** `<domain>, <account id>, <DIRECT|RESELLER>[, <cert authority id>]`.
  - Field 1 is an RFC 1123 domain name.
  - The relationship is case-insensitive.
  - Field 4 (the TAG ID) is optional and may be deprecated; sellers.json `identifiers` supersede it.
  - Extension data follows `;`. Whitespace is ignored. CR, LF and CRLF are all valid line ends. `#` starts a comment anywhere on a line.
- **Variables (§3.5.1):**
  - `CONTACT`.
  - `SUBDOMAIN`: root file only; it must be a subdomain of the root and must not point onward to another subdomain.
  - `INVENTORYPARTNERDOMAIN`: one hop only, and points to an ads.txt (not app-ads.txt).
  - `OWNERDOMAIN`: PSL+1, recommended; only the first one counts; it should equal the publisher's `sellers.domain`.
  - `MANAGERDOMAIN`: `PSL+1[, ISO-3166-1 alpha-2]`; one per country at most, plus one global.
  - Repeated variables are all kept, except `OWNERDOMAIN`, where only the first counts.
- **Expiry (§3.6):** honour HTTP cache headers, otherwise 7 days. The sellers.json cache uses the same default.

## Rules used (app-ads.txt)

- **Where the file lives:** store listing → developer URL → `/app-ads.txt`.
  - Keep at most the first subdomain before the registrable domain, then strip `www.` or `m.`.
  - Fetch the subdomain's file first and fall back to the parent domain's.
  - HTTPS first, then HTTP. Appendix A and B test cases are copied into the unit tests.
- **SUBDOMAIN** is unused in app-ads.txt and ignored.
- **Store listing meta tags:** `appstore:developer_url`, `appstore:bundle_id` and `appstore:store_id`. Many stores don't publish them yet, so the developer URL can also be given directly (`bundle=https://developer.example`).

## Rules used (sellers.json 1.0)

- **Location:** `https://{advertising system domain}/sellers.json`, with the same redirect rules as ads.txt.
- **Seller object:** `seller_id` (string) and `seller_type` (PUBLISHER, INTERMEDIARY or BOTH). `name` and `domain` are required unless `is_confidential=1`.
- **ads.txt ↔ sellers.json consistency:** this is the usual reading of the spec, as in the IAB Europe study and sellers.json §"seller_type":
  - DIRECT should map to PUBLISHER or BOTH.
  - RESELLER should map to INTERMEDIARY or BOTH.
  - A DIRECT line whose sellers.json domain differs from the file's OWNERDOMAIN, or from the site's root domain, is flagged as an **assumption-level** warning, because sales houses legitimately use MANAGERDOMAIN.
- **Exchanges that host sellers.json somewhere else:** looked up from a small public override table that users can extend (`--sellers-url domain=url`). The table holds only publicly documented locations.

## adagents.json (AdCP 3.3.7, read on 2026-12-26)

- Schema: https://adcontextprotocol.org/schemas/3.3.7/adagents.json and its `core/` and `enums/` parts. Text: https://github.com/adcontextprotocol/adcp/blob/main/docs/governance/property/adagents.mdx
- **Location:** `https://{domain}/.well-known/adagents.json`, at most 3 redirects, HTTPS only, inside the same root domain. A 404 is not a fault.
- **`authoritative_location`:** must be HTTPS, must not redirect, and must not point to another pointer.
- **Served as** `application/json`; anything else fails validation.
- **A broken property is skipped,** not the whole file. A missing `authorized_agents` makes the file unusable.
- **An agent address without a path** covers every path on that host. That is how the "exclusive" check decides that two entries are the same agent.
- **Not checked:** the content of `formats`, `collections` and `signals`, signing keys, other publishers' files named in `publisher_properties`, and the fallback through the MANAGERDOMAIN line in ads.txt.

## Decisions

- **No live writes anywhere:** the tool reads public files and writes local files (snapshots and built ads.txt) only.
- **Bulk mode:** a thread pool, with per-host politeness: one request in flight per host and an 8-way global concurrency. sellers.json is fetched once per exchange per run and cached on disk.
- **Size caps:** ads.txt 5 MB; sellers.json 300 MB (some exchanges publish very large files). Both are streamed with a cap.
- **Safe fetching:** the same internal-address guard as vast-inspector. `localhost` and private IPs are refused unless `allow_private` is set.
- **Monitoring:** local JSON snapshots, a diff between them, and a "required lines" watch list. Alerts go to stdout/JSON with a non-zero exit code for cron, and optionally to a webhook the user sets. No hosted service.
- **"Unused resellers":** this needs the user's own usage data, a CSV of `domain,account_id[,impressions|revenue]` exported from their SSP reports. Without it, the cleanup lists only what can be proven from public files.
- **Demo mode:** a synthetic world with fictional `*.example` publishers and exchanges and planted problems, served from an in-memory HTTP transport. No network.
