# Research notes — OpenAds SpringServe

What the SpringServe connector was built against, checked on 2026-12-06. Re-check before changing the live connector.

## SpringServe

| Item | Finding | Source |
| --- | --- | --- |
| Auth | `POST /api/v0/auth` (email + password) → token in `Authorization` header; 2-hour expiry. | https://springserve.atlassian.net/wiki/spaces/SSD/pages/1573617663/API+-+Getting+Started |
| Reporting | `POST /api/v0/report`, sync or `async: "true"` + poll with `report_id` every 5 s. 20,000 rows/page (`page` param, stop on empty page); 500k rows max. Page updated Nov 5, 2025. | https://springserve.atlassian.net/wiki/spaces/SSD/pages/1588035603/Reporting+API |
| Time zone | Reports default to **America/New_York**; pass `timezone` explicitly. | same |
| Rates | Older responses give rates as percents (`fill_rate: 13.66`), newer as fractions (`0.18574`). The connector must normalise to fractions. | same |
| Dimensions | supply_tag_id, demand_tag_id, supply/demand_partner_id, supply_router_id, country, device_id (7 = CTV), app_bundle, vast_error_code, pod_settings, key:my_key, content_* … Domain dimensions only with `date_range` Today / Yesterday / Last 7 Days. Some dimensions are mutually exclusive (key-values vs adomain/content). | same |
| Metrics | revenue, cost, impressions, total_requests, opportunities, fill_rate, opportunity_fill_rate, bids, wins, win_rate, timeouts, timeout_rate, errors, error_rate, pod_time_requested/filled, pod_slot_requests, pod_slots_returned, IVT rates … | same |
| Rate limits | 240 requests/min per account; 10/min on the reporting endpoint; **3/min on reports by domain or app bundle** (new vs the design doc). | API - Getting Started (updated Jun 11) |
| Auth response | `{"token": "...", "expiration": "2026-01-01T12:00:00.0Z"}`; header is `Authorization: <token>` (no "Bearer"). | API - Getting Started |
| Objects | `GET /api/v0/{supply_tags,demand_tags,demand_partners,supply_partners,supply_routers,campaigns}`; 50 per page by default, `per` and `page` params. Supply tag edits use `PATCH /api/v0/supply_tags/<id>`; demand tags `PUT /api/v0/demand_tags/<id>`. | https://springserve.atlassian.net/wiki/spaces/SSD/pages/1623818239/Pagination+API |
| Supply tag fields | `demand_tag_priorities: [{demand_tag_id, tier, priority}]` (tier defaults to 1), `pod: {max_duration, ad_slots: [...]}`, `rate`, `supply_partner_id`, `active`. | https://springserve.atlassian.net/wiki/spaces/SSD/pages/1588035579/Supply+Tag+API |
| Demand tag fields | `rate` (string), `demand_partner_id`, `demand_class`, `format`, `timeout` (ms), `vast_endpoint_url`, `campaign_id`, budget and frequency-cap fields, `demand_tag_priorities: [{supply_tag_id, tier, priority}]`. | https://springserve.atlassian.net/wiki/spaces/SSD/pages/1588035581/Demand+Tag+API |
| Changelog | **`GET /api/v1/changelogs`** (v1). Params: `time` (today, yesterday, last_7_days, last_30_days, last_year), `user=exclude_system_updates`, `versioned_type` (SupplyTag, DemandTag, Pod, …), `change_type`. Paginated `{results, total_pages}`; each result has `versioned_type`, `versioned_id`, `description`, `change_type`, `updated_at`, `user{email}`. | https://springserve.atlassian.net/wiki/spaces/SSD/pages/4047339521/Changelog+API |
| Macros | Capital letters in double curly brackets. Used by the tag QA: `{{CACHEBUSTER}}` (also `{{TIMESTAMP}}`), `{{APP_BUNDLE}}`, `{{APP_NAME}}`, `{{APP_STORE_URL}}`, `{{DEVICE_ID}}` (`_UUID`, `_HASHED` variants), `{{WIDTH}}`, `{{HEIGHT}}`. Checked 2026-12-07. | https://springserve.atlassian.net/wiki/spaces/SSD/pages/1573158912/Macros |
| Bid-range report | No bid-landscape report found in the Reporting API; the Floor Lab estimates the price curve from eCPM per demand tag, or reads a bid-range CSV. | Reporting API page |

## Checked again on 2026-12-25 (public Confluence pages: Reporting API, Reporting Glossary, object pages, changelog, error codes)

| Item | Finding |
| --- | --- |
| Rate bases | Supply reports divide by **usable requests** (fill, error and timeout rate); demand reports divide by demand requests. `win_rate` is wins ÷ demand requests and `use_rate` is wins ÷ bids. |
| Money rates | `rpm` = revenue ÷ impressions × 1,000; `cpm` = cost ÷ impressions × 1,000; `rpmr` = revenue ÷ requests × 1,000. |
| Floor | A supply tag's floor is `rpm_floor` (`openrtb_floor` for OpenRTB demand). `rate` is what the publisher is paid, not the floor. |
| Tier | Tier 0 is valid. Tier and priority belong to the supply tag's `demand_tag_priorities`, not to the demand tag. |
| Budgets | A list: `budgets: [{budget_metric, budget_period, budget_pacing, budget_value}]`. Flat budget fields are still read for older replies. |
| Campaigns | Status, rate, flight and countries can be set on the campaign; its demand tags inherit them. |
| Timeout | 3,000 ms when nobody sets one. |
| Changelog | `versioned_id` of a `Pod` is the pod's own ID, not the supply tag's. The page does not say in which time zone the windows are counted, so the connector asks for a day more. |
| Error codes | SpringServe's own codes are 13xx to 16xx; they are listed in `openads_core/vast_codes.py`. |

Not checked against a real account: none was available.
