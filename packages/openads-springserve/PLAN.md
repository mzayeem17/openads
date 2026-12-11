# Plan — OpenAds SpringServe

Split out of the original `openads` repo on 2026-12-06. Shared pieces (model, guard, demo world, revenue analysis, server kit) live in `openads-core`.

## P0.5 SpringServe Copilot (done)

| Sub-point | Built as |
| --- | --- |
| Native reporting with rate limits and cache | `connector.py` (`SpringServeConnector`), `ss_report` |
| Supply → demand map | `ss_supply_demand_map` |
| Demand partner / tag scorecard | `ss_demand_scorecard` |
| Pod and router health | `ss_pod_performance` |
| VAST error triage | `ss_vast_errors` (IAB codes from `openads_core.analysis.vast_codes`) |
| Guarded waterfall edits | `ss_update_demand_priorities`, `pause_or_resume` |

## SpringServe sides of P0.3, P0.4 and P0.6 (done, `ops.py`)

| Sub-point | Built as |
| --- | --- |
| P0.4 Delivery Doctor for demand and supply tags | `ss_delivery_doctor`: pacing against the goal, ranked causes with impressions at stake per day |
| P0.3 Launch QA for SpringServe tags | `ss_qa_tags`: tag checks (HTTPS, macros, timeout, dates, rate vs floor, naming) and a diff against an IO CSV |
| P0.6 floor rules audit | `ss_floor_audit`; the simulator and test review are the shared `floor_*` tools from `openads-core` |

Tests: `tests/test_ops.py` (planted problems in the demo world: dt-8003 http tag, dt-8004 behind goal, dt-8005 rate under the floor and missing macros, st-602 low pod fill).

## Next

- Live writes (pause, reorder) through the write guard, once a test account is available.
- Confirm whether report `end_date` is inclusive with a live account.
