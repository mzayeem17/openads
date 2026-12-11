# Research notes — VAST Inspector

Checked on 2026-12-06. Where the brainstorm doc (Dec 2026) and the current specs differ, the specs win.

## Specs built against

| Item | Finding | Source |
| --- | --- | --- |
| VAST versions | **VAST 4.4 is released (22 July 2026)** per the IAB Tech Lab GitHub, although iabtechlab.com still lists 4.3 (Dec 2022) as current. The inspector accepts 2.0, 3.0, 4.0, 4.1, 4.2, 4.3 and 4.4 (the brainstorm said 2.0–4.3). | https://github.com/InteractiveAdvertisingBureau/VAST4.x (4.4.md, merge commit 2026-09-08) |
| VAST 4.4 changes | NonLinearAds extended for the CTV Ad Portfolio (Pause, Screensaver, Overlay, Squeezeback, In-Scene); `<MediaFiles>` and `<InteractiveCreativeFile>` allowed under `<NonLinear>`; Duration rules for NonLinear; Icons under NonLinearAds; AdCOM placement signals (`plcmt`, `pos`, `playbackmethod`, `attr`) in `<Extensions>`; a QR Code `<CreativeExtension>`. | same, 4.4.md "VAST 4.4 Updates" |
| VAST 4.3 | Wrapper limit: "should be limited to five" before an InLine; error codes 100–902 (§2.3.6.3); no-ad response = root `<Error>` only, player substitutes 303 after wrappers; wrapper precedence: creative closest to the InLine wins. Macros moved out of the spec into a GitHub list. | https://github.com/InteractiveAdvertisingBureau/VAST4.x/blob/main/4.3.md |
| Server-to-server headers | SSAI / server requests must send `X-Device-IP` and `X-Device-User-Agent`; should send `X-Device-Referer`, `X-Device-Accept-Language`, `X-Device-Requested-With`; `X-Forwarded-For` is deprecated. Used by the emulator's `--ssai` mode. | VAST 4.3 §1.1.3 |
| VAST CTV Addendum 2024 | Registered ad IDs in every version (`<UniversalAdId>` in 4.x, `Extension type="UniversalAdId"` in 2.0/3.x, value "unknown" allowed); Mezzanine via `Extension`/`CreativeExtension type="Mezzanine"` in 2.0/3.x; SIMID via `InteractiveCreativeFile`; VPAID deprecated (4.1/4.2). | https://github.com/InteractiveAdvertisingBureau/VAST/blob/master/VAST%20CTV%20Addendum%202024.md |
| Macros | 59 macros in the live list (TIMESTAMP … DSAPUBRENDER, incl. IFA, IFATYPE, DEVICEUA, CLIENTUA, SERVERUA, DEVICEIP, APPBUNDLE, LIMITADTRACKING, REGULATIONS, GDPRCONSENT, GPPSTRING, GPPSECTIONID, STOREID, STOREURL, DSA*). The inspector keeps names, version introduced and contexts; descriptions are our own words. | https://interactiveadvertisingbureau.github.io/vast/vast4macros/vast4-macros-latest.html (data: `vast4macros/data/macros-data.json`) |
| VMAP | VMAP 1.0.1: `vmap:VMAP` (ns `http://www.iab.net/videosuite/vmap`) → `AdBreak@timeOffset` (start / end / HH:MM:SS(.mmm) / n% / #n) + `@breakType` (linear, nonlinear, display, comma list) → `AdSource` with `VASTAdData`, `AdTagURI` or `CustomAdData`. | https://iabtechlab.com/wp-content/uploads/2016/04/VMAP.pdf |
| IFA type | OpenRTB community extension: `ifa_type` values `dpid`, `ppid`, `sspid`, `sessionid`; the old per-platform values (`rida`, `aaid`, `idfa`, `afai`, `msai`) are **deprecated**, but many SSPs still expect them. The emulator sends `dpid` by default and the legacy value with `--legacy-ifa-type`. | https://github.com/InteractiveAdvertisingBureau/openrtb/blob/main/extensions/community_extensions/ifa_type.md |
| SpringServe demand tags | `POST {base}/api/v0/auth` → token used as `Authorization: <token>`; `GET /api/v0/demand_tags/{id}` (also `/api/v1/demand_tags/{id}`) returns `vast_endpoint_url`. Base `https://console.springserve.com`. One call per inspection (240 req/min limit). | https://api.springserve.com/api-docs/index.html (v0 and v1 swagger) |

## Decisions

- **No bundled XSDs.** The IAB VAST repo ships XSDs but no clear licence (only a disclaimer), and the 4.4 XSD is partial. Validation is rule-based, written from the spec text, which also gives clearer messages than schema errors.
- **Safe XML.** Responses are untrusted: parsed with `defusedxml` (no entities, no DTDs) and capped at 2 MB per hop.
- **Thresholds that are judgement calls** (slow hop > 1 s, slow chain > 3 s, CTV top rendition ≥ 1280×720 and ≥ 2,000 kbps, standard ad lengths) are flagged as assumptions in the output and can be overridden.
- **Firing trackers is opt-in.** Calling impression or quartile pixels on a real ad server can count an impression, so `--fire-trackers` is off by default and error pixels are never fired.
- Similar public tool noticed: vastlint.org (a validator). The inspector's focus is different: chain timing, CTV/SSAI readiness, macro and device emulation, error-code fixes, MCP.
