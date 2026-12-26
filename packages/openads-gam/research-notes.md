# Research notes — OpenAds GAM

What the GAM connector is built against, checked on 2026-12-06 (REST reference pages last updated 2026-12-01).

## Google Ad Manager

| Item | Finding | Source |
| --- | --- | --- |
| REST API | "Ad Manager API (Beta)", major version `v1`; in-place backward-compatible releases; clients must ignore unknown fields. Money fields use `{currencyCode, units, nanos}` alongside deprecated `*Micros`. | https://developers.google.com/ad-manager/api/beta/versioning |
| REST coverage | Still missing some SOAP services (e.g. forecasting, some line-item writes); see the community discussion. Use SOAP only for those gaps. | https://github.com/googleapis/googleapis/discussions/912 |
| REST writes (checked 2026-12-08, discovery revision 20261207) | The REST API now creates and updates orders (`orders:batchCreate`), line items (`lineItems:batchCreate`, `:batchUpdate`, `:batchPause`, `:batchResume`), creatives, companies, key-values and line item creative associations (`lineItems/{id}/creatives`). Money is `units` + `nanos`; times are RFC 3339 and accept offsets; video line items need `targeting.requestPlatformTargeting` and `maxVideoCreativeDuration`; pause and resume are refused on draft line items. Live writes use REST only. | https://developers.google.com/ad-manager/api/beta/reference/rest |
| SOAP API | Latest `v202608` (sunset Aug 2027). `v202605` sunsets May 2027; `v202602` deprecated Nov 2026. Build against `v202608`. | https://developers.google.com/ad-manager/api/soap/deprecation |

| Pricing rules | When more than one pricing rule applies to a request, the higher price takes precedence. `gam_pricing_rules_review` reports the losing rule as having no effect on that unit. | https://support.google.com/admanager/answer/9298008 |
| Demand channel | Reporting dimension values used in the demo: Ad server, Ad Exchange, Preferred Deals, Header bidding, Open Bidding, AdSense; house line items are shown as "House" (an OpenAds label; GAM reports them under Ad server). | https://support.google.com/admanager/table/16419917 |
| Line items per order | 450 (GAM system limit); Prebid line items are split across orders. | https://support.google.com/admanager/answer/1628457 |
| Prebid price granularity | low 0.50→5 (11 lines), medium 0.10→20 (201), high 0.01→20 (2001), auto 0.05→5 / 0.10→10 / 0.50→20 (171), dense 0.01→3 / 0.05→8 / 0.50→20 (425); bids round down; 0.00 bucket included. | https://docs.prebid.org/adops/price-granularity.html |
| Prebid in GAM | One PRICE_PRIORITY line per bucket targeting `hb_pb` (top bid) or `hb_pb_<bidder>` (send all bids, key cut to 20 chars); Prebid Universal Creative per size. Re-check the creative snippet before live use. | https://docs.prebid.org/adops/step-by-step.html |

## Live connector (G7)

| Item | Finding | Source |
| --- | --- | --- |
| Base URL, auth | `https://admanager.googleapis.com/v1/networks/{code}/…`; OAuth 2.0. Scopes `https://www.googleapis.com/auth/admanager` (reports) and `…/admanager.readonly` (reads only). OpenAds uses a service account (JWT bearer grant, key signed with `google-auth` 2.63.3). | https://developers.google.com/ad-manager/api/beta/reference/rest/v1/networks.lineItems/list |
| Reports | Create a report (`visibility` HIDDEN is the default and keeps it out of the UI) → `POST {report}:run` → poll `networks/{code}/operations/reports/runs/{id}` until `done` → `GET {result}:fetchRows` with `pageSize` / `pageToken`. Rows: `dimensionValues[]` and `metricValueGroups[].primaryValues[]` of `ReportValue` (`intValue` / `doubleValue` / `stringValue` / …). | https://developers.google.com/ad-manager/api/reports , https://developers.google.com/ad-manager/api/beta/reference/rest/v1/networks.reports |
| Report filters | `{"fieldFilter": {"field": {"dimension": X}, "operation": "IN", "values": [ReportValue]}}`; operations IN, NOT_IN, CONTAINS, MATCHES, … | same |
| Report time zone | `timeZoneSource` defaults to PUBLISHER (the network's time zone); OpenAds sends it explicitly and reads the zone and currency from `GET networks/{code}`. | same |
| Names used | Dimensions DATE, HOUR, SITE, AD_UNIT_NAME/ID, LINE_ITEM_NAME/ID, ORDER_NAME/ID, ADVERTISER_NAME/ID, COUNTRY_CODE, DEVICE_CATEGORY_NAME, DEMAND_CHANNEL_NAME, RENDERED_CREATIVE_SIZE, YIELD_GROUP_BUYER_NAME. Metrics AD_REQUESTS, IMPRESSIONS, REVENUE, CLICKS, ACTIVE_VIEW_MEASURABLE_IMPRESSIONS, ACTIVE_VIEW_VIEWABLE_IMPRESSIONS, YIELD_GROUP_CALLOUTS, YIELD_GROUP_BIDS. Tried on a live test network on 2026-12-25: GAM refuses AD_REQUESTS by line item, order, advertiser, buyer, rendered size or hour; YIELD_GROUP_* by site, line item, order, advertiser or rendered size; and REVENUE and Active View by hour (AD_SERVER_REVENUE_WITHOUT_CPD, AD_EXCHANGE_PLUS_YIELD_GROUP_REVENUE and ADSENSE_REVENUE work). Release notes: UNIFIED_PRICING_RULE_* became PRICING_RULE_*. | same |
| MONEY values | The reference does not say how MONEY metrics are encoded in rows. OpenAds reads `doubleValue` as currency units and an `intValue` for a money metric as micros. **Verify with the opt-in live test.** | — |
| Entities | `adUnits`, `orders`, `lineItems` (+ `lineItems/{id}/creatives` = LineItemCreativeAssociation), `companies` (filter `type = ADVERTISER`), `creatives`, `pricingRules`, `yieldGroups`; list with `pageSize` ≤ 1000 and `nextPageToken`. Line items carry `goal`, `stats.impressionsDelivered`, `missingCreatives`, `targeting.inventoryTargeting.targetedAdUnits[].adUnit`, `targeting.geoTargeting.targetedGeos[]`. Filters use double-quoted strings and full resource names. | https://developers.google.com/ad-manager/api/beta/reference/rest/v1/networks.lineItems |
| Change history | `networks.changeEvents`: `changeTime`, `resourceType`, `entityId`, `user`, `operationType` (CREATE / UPDATE / DELETE). | https://developers.google.com/ad-manager/api/beta/reference/rest/v1/networks.changeEvents |
| Forecasting | SOAP `v202608` `ForecastService` at `https://ads.google.com/apis/ads/publisher/v202608/ForecastService`: `getAvailabilityForecast(ProspectiveLineItem, AvailabilityForecastOptions)` and `getAvailabilityForecastById`. Result: available, possible, matched, reserved and delivered units plus `contendingLineItems`. SOAP elements must follow the WSDL order (startDateTime, endDateTime, lineItemType, costType, creativePlaceholders, environmentType, primaryGoal, targeting). SOAP scope `https://www.googleapis.com/auth/dfp`. Only STANDARD and SPONSORSHIP line items get availability forecasts. | https://developers.google.com/ad-manager/api/reference/v202608/ForecastService , https://developers.google.com/ad-manager/api/reference/v202608/ForecastService.LineItem |
| Geo ids | Live forecasts target Google geo criteria ids (e.g. US 2840); OpenAds maps a few common ISO codes and accepts ids for the rest. | https://developers.google.com/google-ads/api/data/geotargets |
| Test networks | Test networks do not serve ads, so their delivery reports are empty. | https://developers.google.com/ad-manager/api/reports |
| Key-values in reports | `ReportDefinition.customDimensionKeyIds[]` (int64 strings) names the keys behind the `CUSTOM_DIMENSION_<n>_VALUE` / `CUSTOM_DIMENSION_<n>_VALUE_ID` dimensions; index 0 of the list is `CUSTOM_DIMENSION_0_*`. Ad Manager API **v1** (Beta), reference last updated 2026-12-01, checked 2026-12-06. | https://developers.google.com/ad-manager/api/beta/reference/rest/v1/networks.reports |
| Custom targeting keys | `GET networks/{code}/customTargetingKeys`: `name` (`…/customTargetingKeys/{id}`), `adTagName` (the key as the page sends it, ≤ 10 characters), `displayName`, `type` (PREDEFINED / FREEFORM), `status`, `reportableType` (OFF / ON / CUSTOM_DIMENSION). OpenAds lists the keys and matches by ad-tag name, display name or id, and requires `CUSTOM_DIMENSION`. The list call was run against the test network on 2026-12-06 (it has no `refresh` key, so the report itself is not verified live). | https://developers.google.com/ad-manager/api/beta/reference/rest/v1/networks.customTargetingKeys |
| Key-values and ad requests | The reference does not say whether `AD_REQUESTS` is compatible with a custom dimension. OpenAds asks for it and, on an HTTP 400, runs the report again without it and says so. Nor does it say what value rows without the key carry; any value that is not a number is listed apart and left out of the analysis. **Verify with `uv run pytest -m live` on a network that has the key (`GAM_REFRESH_KEY`).** | — |
| Not verified live | No GAM credentials were used while building (hard rule: no live calls in development). Response shapes are taken from the reference and covered by a fake API in `tests/test_live.py`; run `uv run pytest -m live` with `.env` set to verify. | — |

## Invalid traffic (checked 2026-12-26, discovery revision 20261216)

| Item | Finding | Source |
| --- | --- | --- |
| Deductions | `GET networks/{code}/mcmEarnings:fetch` with `month.year`, `month.month`, `month.day`. One row per child publisher: `totalEarnings`, `deductions` ("for the month due to spam", null before August 2020), `delegationType`. The definition does not say whether `totalEarnings` is before or after deductions, so the share is deductions ÷ `totalEarnings`. A network without MCM gets HTTP 400 with no reason (seen on the test network). | https://admanager.googleapis.com/$discovery/rest?version=v1 |
| Why money is deducted | Invalid clicks or impressions, policy problems, or advertisers who did not pay. | https://support.google.com/admanager/answer/6389769 |
| Child publisher status | `childPublishers`: `approvalStatus` has CLOSED_INVALID_ACTIVITY and CLOSED_POLICY_VIOLATION. | same discovery document |
| Traffic source | Purchased or organic, set by the page with `setPrivacySettings({trafficSource})`; "undefined" when not set. It does not name the site or supplier the visitor came from. | https://developers.google.com/publisher-tag/reference |
| Traffic source in reports | Tried on the test network: GAM refuses REVENUE and AD_REQUESTS by TRAFFIC_SOURCE_NAME, and accepts IMPRESSIONS, AD_EXCHANGE_IMPRESSIONS and AD_EXCHANGE_REVENUE, also by SITE. | live test network |
| "Invalid ad requests" | `ATN_INVALID_AD_REQUESTS` (report type ADS_TRAFFIC_NAVIGATOR) counts requests rejected for site or app approval, policy or MCM setup. It is **not** a count of fraudulent traffic, so the tool calls them rejected requests. | https://support.google.com/admanager/table/16386174 |
| Ads traffic navigator | Needs Premium reporting. Data starts on 2025-06-15. The test network refuses it, so the report is tested only against the API definition. | https://support.google.com/admanager/answer/15983907 |
| Not verified live | Real deductions, labelled traffic and navigator rows: the test network has none of them. | — |

## Per-bidder floors (2026-12-26)

| Topic | What we built against | Source |
| --- | --- | --- |
| Prices in a rule | `pricingSubrules[]`: `cpmThreshold`, `cpmThresholdType` (FLOOR, TARGET, OPTIMIZED) and `candidateSelector`, whose `demandSelector` names Open Bidding, SDK Bidding, header bidding and Authorized Buyers bidders, Google demand and remnant line items. Bidder names come from `networks.bidders.list` | https://admanager.googleapis.com/$discovery/rest?version=v1 (revision 20261216) |
| Which price wins | The higher one, within a rule as well as between rules, so a bidder price below the price for everything has no effect. 200 rules per network. Floors are compared after Google's revenue share | https://support.google.com/admanager/answer/9298008 |
| Changing a price | `PATCH pricingRules/{id}` with `updateMask=pricingSubrules` replaces the whole list. The tool reads the rule again, refuses if it changed since the dry run, and sends every price back with its ID | same definition |
| What a real network returns | A price for everything comes back with every selector present but blank (`sizeSelector: {targeted: true}`, `demandSelector: {remnantLineItemsSelected: false}`), so blank selectors are ignored. A demand channel can be priced only if the network has it: Open Bidding was refused on a network without it | Test network, 2026-12-26 |

Not proven: a bidder's floor against its real bids. The API gives what a bidder paid, not what it bid, so "tight" means the
floor is within 10% of its average paid eCPM.

## Google's own MCP server (2026-12-26)

`https://admanager.googleapis.com/mcp` answers `tools/list` without sign-in: 366 tools, 167 marked read-only. They include create, update, approve, archive and delete, availability and delivery forecasts, and reports. We therefore add no more create or edit tools, and explain in the README when to use which. The documentation page we had noted (developers.google.com/ad-manager/api/beta/mcp) returned 404 on this date. We have not made a change through Google's server.

## Creative check and campaign report (2026-12-26)

| Topic | What we built against | Source |
| --- | --- | --- |
| HTML5 rules | HTML at the top of the zip, every asset inside it, `ad.size` meta tag, a readable `clickTag`, no fixed click URLs, HTTPS only | https://support.google.com/admanager/answer/7046799 |
| HTML5 limit | 1 MB for the zip and for the extracted files; at least one standard click tag is required | https://support.google.com/admanager/answer/7046902 |
| File weight | IAB initial load by pixel area at twice the resolution: 50, 150, 200, 250 or 300 kB; later loading may be twice as much again | https://www.iab.com/wp-content/uploads/2019/04/IABNewAdPortfolio_LW_FlexSizeSpec.pdf |
| Delivery by creative | Report dimensions `CREATIVE_ID` and `CREATIVE_NAME`, filtered by `LINE_ITEM_ID`. GAM refuses an ID filter sent as text, so IDs go as `intValue` | Test network, 2026-12-26 |

Not proven: creative rows with real delivery (the test network serves nothing), and whether a publisher accepts a file.
