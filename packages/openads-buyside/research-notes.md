# Research notes — OpenAds Buy Side

What these tools were built against, checked on 2026-12-07. Re-check before adding API connectors.

| Item | Finding | Source |
| --- | --- | --- |
| Official Google Ads MCP | Tools: `search_search` (GAQL), `metadata_get_resource_metadata`, `customers_list_accessible_customers`, plus guarded asset and label mutations. No waste analysis, so this project supplies GAQL and reads the rows; it does not duplicate the connection. | https://github.com/googleads/google-ads-mcp |
| Search terms | `search_term_view` with `search_term`, `status`, `metrics.cost_micros`, `metrics.conversions`. Money is in micros. | Google Ads API field reference (the page itself was not opened; field names as used in Google's examples) |
| Performance Max search | `campaign_search_term_insight` (`category_label`), one campaign per query, no cost metrics. | https://developers.google.com/google-ads/api/fields/v26/campaign_search_term_insight |
| Performance Max placements | `performance_max_placement_view` (`display_name`, `placement`, `placement_type`, `target_url`), impressions only. | https://developers.google.com/google-ads/api/fields/v24/performance_max_placement_view |
| Display / Video placements | `detail_placement_view` with clicks, cost and conversions. | https://developers.google.com/google-ads/api/fields/v26/detail_placement_view |
| Google Ads API version | Field pages checked at v26; the GAQL here uses only fields present in v24 to v26. | same |
| DV360 report columns | App/URL, Exchange, Inventory Source, Inventory Source ID (External), Inventory Source Type; metrics carry a currency suffix such as "(Adv Currency)", which the reader strips. | https://support.google.com/displayvideo/table/9046540 |
| DV360 access | No self-serve or test account is known; the API only shows partners the signed-in user already has. So the DSP tools read exports, and an API connector is left for later. | Not confirmed against a documentation page; to be checked with one read-only API call before a connector is built |
| ads.txt, sellers.json, schain | Parsed and checked by adstxt-manager v0.1.2 and schain-validator v0.1.2; the spec versions are in their research notes. | https://github.com/mzayeem17/openads/tree/main/packages/adstxt-manager , https://github.com/mzayeem17/openads/tree/main/packages/schain-validator |
| MCP | Official Python SDK `mcp==2.3.0`, through openads-core v0.1.2. | https://github.com/modelcontextprotocol/python-sdk |

Column names for The Trade Desk and Amazon DSP exports ("Supply Vendor", "Supply Vendor Publisher ID", "Private Contract", "Ad Group", "Order") are the commonly used ones and are matched as aliases. None was verified against a real seat or a current export.

## Report files, checked on 2026-12-25

| Item | Finding | Source |
| --- | --- | --- |
| DV360 deal IDs | `Inventory Source ID` is DV360's own number; `Inventory Source ID (External)` is the seller's. Only the external one matches a publisher's report. | https://support.google.com/displayvideo/table/9046540 |
| DV360 open auction | Rows without a known deal say "Unknown or Unpermissioned Inventory Source". | same |
| DV360 budgets | `Line Item Budget`, `Line Item Start Date`, `Budget Segment Budget`, `Budget Segment Start Date`, `Budget Segment End Date`. | same |
| DV360 bid metrics | `Targeted Impressions` = bid requests that contain the deal ID; `Bid Responses` = bids made; `Available Requests` = requests before targeting. | https://support.google.com/displayvideo/table/3187025 |
| DV360 file ending | A file ends with a block about the report; Google's own notebook drops the last 16 lines. The block's wording (Report Time, Date Range, Group By) and the row of sums above it come from general knowledge, not from a page. | https://github.com/google/dv360-automation |
| Google Ads downloads | "Total:" rows, `--` for no value, and UTF-16 with tabs for the Excel form. From general knowledge; not checked against a current export. | none |

No DV360, Google Ads, The Trade Desk or Amazon DSP account was available, so no real export has been read.
