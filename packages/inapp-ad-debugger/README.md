# inapp-ad-debugger

[![CI](https://github.com/mzayeem17/openads/actions/workflows/ci.yml/badge.svg)](https://github.com/mzayeem17/openads/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/mzayeem17/openads/blob/main/packages/inapp-ad-debugger/LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![MCP server](https://img.shields.io/badge/MCP-server-teal.svg)

**Read a proxy capture of a mobile app and find out why its ads are not earning: which SDKs were called, how the mediation waterfall ran, what was bid, and which requests went out with a missing ID, no consent string or the wrong bundle. An open-source in-app ad debugger for the command line, Python and Claude (MCP).**

![Report for the "broken" demo capture](https://raw.githubusercontent.com/mzayeem17/openads/main/packages/inapp-ad-debugger/docs/demo.svg)

Part of **OpenAds by Zayeem**, open-source tools for ad ops, yield and ad troubleshooting: [OpenAds GAM](https://github.com/mzayeem17/openads/tree/main/packages/openads-gam) · [OpenAds SpringServe](https://github.com/mzayeem17/openads/tree/main/packages/openads-springserve) · [OpenAds Buy Side](https://github.com/mzayeem17/openads/tree/main/packages/openads-buyside) · [vast-inspector](https://github.com/mzayeem17/openads/tree/main/packages/vast-inspector) · [adstxt-manager](https://github.com/mzayeem17/openads/tree/main/packages/adstxt-manager) · [schain-validator](https://github.com/mzayeem17/openads/tree/main/packages/schain-validator) · [ad-debugger-extension](https://github.com/mzayeem17/openads/tree/main/packages/ad-debugger-extension) · [inapp-ad-debugger](https://github.com/mzayeem17/openads/tree/main/packages/inapp-ad-debugger) · [creative-safety-scanner](https://github.com/mzayeem17/openads/tree/main/packages/creative-safety-scanner)

> v0.1.3 · Demo mode needs no credentials, no network and no device

## Why this exists

On a website you can open developer tools and watch the ad calls. In an app you cannot. The mediation SDK decides which network to call and in what order, and all you see is a low fill rate in a dashboard a day later. The capture from a proxy holds the answer, but it is thousands of requests to dozens of hosts.

`inapp-ad-debugger` reads that capture for you. Run your app through Charles, mitmproxy or Proxyman, export the session as a HAR file, and hand it over. It names every ad SDK, rebuilds each ad opportunity step by step, checks the advertising ID, the privacy signals and the app bundle on every request, and compares the networks it saw with the app's app-ads.txt. Every result starts with a verdict, followed by the evidence with request numbers.

## What it answers

- **"Why is fill low in my app?"** Each ad opportunity with the networks called, in what order, how long each took, and where it ended with no ad.
- **"Is my mediation set up the way I think?"** Waterfall or in-app bidding, and which networks were really called.
- **"Are my requests losing value?"** Missing or zeroed advertising IDs, missing consent strings, a wrong or inconsistent bundle.
- **"Does my app-ads.txt cover the networks I use?"** Networks and seller IDs that are called but not listed.
- **"What was bid?"** Floors, prices, advertiser domains and no-bid reasons from the bid traffic in the capture.

## Who it is for

- **App publishers and monetisation managers** chasing low fill or low eCPM.
- **Ad ops and mediation specialists** checking an SDK setup or an update before release.
- **App developers and QA** who need to confirm privacy signals are passed correctly.

It runs three ways: as a command-line tool, as a Python library, and as an MCP server so you can ask Claude.

## 60-second quick start (demo mode: no credentials, no network, no device)

It is on [PyPI](https://pypi.org/project/inapp-ad-debugger/), so there is nothing to clone. `uvx` comes with [uv](https://docs.astral.sh/uv/) and runs the tool in its own environment. If you prefer pip: `pip install inapp-ad-debugger`, then run the same commands without `uvx`.

```bash
uvx inapp-ad-debugger inspect demo:broken
uvx inapp-ad-debugger inspect demo:healthy
uvx inapp-ad-debugger appads demo:com.acme.puzzle
```

Demo mode reads synthetic captures of two fictional apps whose SDKs all live on `*.example` hosts. The first command starts with:

```text
5 errors, 8 warnings in 8 ad requests to 5 SDKs. Start here: Brightpath Ads was sent bundle
com.acme.puzzle.debug, while most requests in this capture say com.acme.puzzle. One of them is misconfigured.

Findings (5 errors, 8 warnings)
  ✗ ERROR [IDs] 1 ad request to Openlane Exchange sent a real advertising ID together with lmt=1. The user
    limited ad tracking, so the ID must not be used. (request 7)
      Fix: Zero the ID when limit ad tracking is on.
  ✗ ERROR [Consent] 1 ad request to Harborview Network said GDPR applies (gdpr=1) but carried no TC string.
    Buyers must treat that as no consent, so most will not bid. (request 6)
  ...

Ad opportunities (2)
#1 at 0.9 s · Northwind Mediation · waterfall (one after another)
  1. +0 ms  Northwind Mediation  [ad request]  responded  (120 ms, request 3)
  2. +150 ms  Brightpath Ads  [ad request]  no-fill  (310 ms, request 4)
  3. +480 ms  Tidewater Exchange  [bid request]  bid under floor · 0.30 USD  (260 ms, request 5)
  ...
```

To check your own app:

```bash
uvx inapp-ad-debugger inspect capture.har                              # everything in the capture
uvx inapp-ad-debugger inspect capture.har --bundle com.yourapp.id      # say which bundle is right
uvx inapp-ad-debugger inspect capture.har --app-ads auto               # also check app-ads.txt
uvx inapp-ad-debugger appads com.yourapp.id                            # app-ads.txt alone
```

The exit code is 0 when there are no errors, 1 when there are, and 2 for a bad argument.

## Getting a capture

1. Set your phone to use the proxy on your computer, and install and trust the proxy's root certificate on the phone.
2. Turn on HTTPS decryption for the ad hosts (Charles: Proxy > SSL Proxying Settings).
3. Open the app and go to the screens that show ads.
4. Export:
   - **Charles:** File > Export Session > *HTTP Archive (.har)* or *JSON Session File (.chlsj)*.
   - **mitmproxy:** `mitmdump -nr flows.mitm --set hardump=capture.har`, or start with `--set hardump=capture.har`.
   - **Proxyman:** File > Export > HAR.

Only capture a device you own or have permission to test. A capture holds the device's advertising ID, consent strings and often login tokens: keep it off chat, tickets and git. See [SECURITY.md](https://github.com/mzayeem17/openads/blob/main/packages/inapp-ad-debugger/SECURITY.md).

## Features

| | What it does |
| --- | --- |
| **SDK and network detection** | Names each ad SDK by the hosts it calls and sorts it by role: mediation, ad network, exchange, measurement, verification. The built-in list covers the common mediation platforms, networks and exchanges. Hosts it does not know that receive an OpenRTB bid request are still picked up as an exchange. Add your own with `--catalog extra.json`. |
| **Mediation waterfall and bidding** | Groups requests into ad opportunities and lists each step: which network, in what order, how long it took, and whether it filled. It tells a waterfall (one network after another) from in-app bidding (in parallel), and names the opportunities that ended with no fill. |
| **Bid data** | Reads OpenRTB bid requests and responses: formats, floor, price, currency, advertiser domain, deal ID and no-bid reason. Flags bids under the request's own floor. |
| **Advertising ID checks** | Missing, all-zero or malformed IDFA / GAID; a real ID sent with `lmt=1`, with ATT denied, with `coppa=1` or over plain http; SDKs that disagree on the ID or on limit ad tracking; iOS requests without an ATT status. |
| **Consent checks** | `gdpr=1` with no TC string; an SDK that got no GDPR signal while the others did; a malformed TC string or US Privacy string; a GPP string without `gpp_sid`; SDKs that disagree on whether GDPR applies. |
| **Bundle checks** | Missing bundle; a bundle that differs between SDKs or from the one you pass with `--bundle`; a bundle ID where iOS needs the numeric App Store ID; a store URL that points at a different app. |
| **app-ads.txt** | Finds the file through the store listing's developer URL, validates it, and compares it with the capture: networks that are called but not listed, publisher IDs and supply-chain seller IDs that have no line. |
| **Delivery checks** | Cleartext http requests, failed requests and ad requests slower than 3 s. |
| **Privacy by default** | Advertising IDs are masked (`3f2b…2d3e`) unless you pass `--show-ids`. Consent strings are never printed. Nothing from the capture leaves your machine. |

Findings that rest on a heuristic instead of a spec are marked `[judgement call]` in text and `"assumption": true` in JSON.

## Finding codes

Every finding has a stable `code`, so you can filter the JSON output or track a problem across builds.

| Area | Codes |
| --- | --- |
| Capture | `empty-capture`, `no-ad-requests` |
| IDs | `ifa-missing`, `ifa-zeroed`, `ifa-invalid`, `ifa-with-lmt`, `ifa-with-att-denied`, `ifa-cleartext`, `coppa-with-ifa`, `ifa-inconsistent`, `lmt-conflict`, `att-status-missing` (info), `tracking-limited` (info) |
| Consent | `consent-string-missing`, `consent-not-passed`, `consent-string-malformed`, `us-privacy-malformed`, `gpp-without-sid`, `gdpr-conflict`, `no-privacy-signals` (info) |
| Bundle | `bundle-missing`, `bundle-mismatch`, `bundle-inconsistent`, `ios-bundle-not-numeric`, `store-url-mismatch` |
| app-ads.txt | `app-ads-not-found`, `app-ads-not-located`, `app-ads-file-errors`, `network-not-in-app-ads`, `seller-not-in-app-ads`, `publisher-id-not-in-app-ads` |
| Delivery | `cleartext-request`, `request-failed`, `slow-response`, `session-no-fill`, `bid-below-floor` (info) |

## CLI

```text
inapp-ad-debugger inspect <capture.har | capture.chlsj | - | demo:broken | demo:healthy>
                          [--bundle ID] [--platform ios|android] [--app-ads auto|URL|store:URL|FILE]
                          [--catalog extra.json] [--show-ids] [--no-requests] [--json]
inapp-ad-debugger appads  <bundle | App Store ID | store listing URL | developer URL> [--platform] [--json]
inapp-ad-debugger demo    [--save capture.har --name broken|healthy]
inapp-ad-debugger serve   # MCP server on stdio
```

`--app-ads auto` builds the store listing URL from the bundle in the capture. Google Play listings publish the developer website; if a listing does not, pass the developer website yourself (`--app-ads https://yoursite.com`) or a local file.

A catalogue file is a JSON list:

```json
[
  {
    "name": "Fabrikam Bidder",
    "role": "exchange",
    "hosts": ["fabrikam-rtb.example"],
    "ad_paths": ["^/auction"],
    "ads_txt_domain": "fabrikam.example"
  }
]
```

`role` is one of `mediation`, `network`, `exchange`, `measurement`, `verification`. `ad_paths` are regular expressions for the paths that are ad requests (other calls to the host count as SDK housekeeping). `ads_txt_domain` is the domain the company uses in app-ads.txt lines.

## Python

```python
from pathlib import Path
from inapp_ad_debugger import inspect_capture

report = inspect_capture(Path("capture.har"), bundle="com.acme.puzzle", app_ads="auto")
print(report.verdict)
for f in report.findings:
    print(f.severity, f.code, f.request, f.message)
for s in report.sessions:
    print(s.n, s.mode, s.result, [(st.network, st.outcome, st.price) for st in s.steps])
```

`Report` is a pydantic model: `report.model_dump()` gives the same structure as `--json`.

## MCP server (Claude Desktop, Claude Code)

Two read-only tools: `inspect_capture` and `check_app_ads`.

Claude Code:

```bash
claude mcp add inapp-ad-debugger -- uvx inapp-ad-debugger serve
```

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "inapp-ad-debugger": { "command": "uvx", "args": ["inapp-ad-debugger", "serve"] }
  }
}
```

Then ask: *"Inspect demo:broken and tell me what to fix first"* or *"Inspect ~/captures/home-screen.har: why does the second banner not fill?"*

Give the tool the **path** of the capture. The tool reads the file and returns findings; the raw capture does not go through the model.

## Configuration

No credentials and no settings are needed. `.env.example` lists two variables that only the opt-in live tests read.

## Development

```bash
git clone https://github.com/mzayeem17/openads.git
cd openads/packages/inapp-ad-debugger
uv sync
uv run pytest                 # unit tests, no network
uv run pytest -m live         # opt-in: a real store lookup (INAPP_LIVE_BUNDLE) and your own capture (INAPP_LIVE_CAPTURE)
uv run ruff check . && uv run ruff format --check . && uv run mypy src
```

## Limitations

- **It reads what the proxy decrypted.** Apps and SDKs that pin certificates show up as undecrypted tunnels or not at all, and their requests cannot be checked. Charles CONNECT tunnels are counted and reported.
- **Binary bodies are not read.** Several large SDKs send protobuf or encrypted payloads. The tool still names the SDK and times the call, but cannot read the ID, consent or bundle inside, and says "responded" instead of fill or no-fill.
- **HAR and Charles JSON only.** Native Charles sessions (`.chls`) and mitmproxy flow files are refused with the export step to use.
- **The SDK list is best effort.** It is built from public documentation and will age. An unknown ad network that does not speak OpenRTB is treated as the app's own traffic until you add it with `--catalog`.
- **Ad opportunities are inferred from timing.** A mediation call or a 5-second gap starts a new one. Two placements loading at the same moment can be merged.
- **Fill is not render.** "Filled by" names the highest bid seen, or the first network that returned an ad. A capture cannot show which ad the SDK put on screen.
- **Consent strings are checked for shape only.** The TC string is not decoded, so the tool cannot tell you which purposes or vendors have consent.
- **The app-ads.txt comparison works by domain.** A network is matched through the domain it uses in app-ads.txt lines, where the catalogue knows it. Networks without one are not compared.
- **Store lookups depend on the store.** The developer website is read from the listing's `appstore:developer_url` tag. Where a listing does not publish it, pass the website yourself.
- **Not yet run on a capture from a physical device.** The tests use synthetic captures built to the HAR 1.2 and Charles JSON layouts. If a real export is read wrongly, please open an issue with a synthetic snippet.

## Feedback

If an SDK is not recognised or a capture is read wrongly, please [open an issue](https://github.com/mzayeem17/openads/issues). A star helps other ad ops teams find the project.

## License

MIT. OpenAds by Zayeem.
