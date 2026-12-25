# vast-inspector

[![CI](https://github.com/mzayeem17/openads/actions/workflows/ci.yml/badge.svg)](https://github.com/mzayeem17/openads/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/mzayeem17/openads/blob/main/packages/vast-inspector/LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![MCP server](https://img.shields.io/badge/MCP-server-teal.svg)

**Paste a VAST, VMAP or SpringServe tag and find out why the video ad will not play, before the TV does. An open-source VAST validator and CTV tag debugger for the command line, Python and Claude (MCP).**

![vast-inspector on the ctv-chain demo](https://raw.githubusercontent.com/mzayeem17/openads/main/packages/vast-inspector/docs/demo.svg)

Part of **OpenAds by Zayeem**, open-source tools for ad ops, yield and ad troubleshooting: [OpenAds GAM](https://github.com/mzayeem17/openads/tree/main/packages/openads-gam) · [OpenAds SpringServe](https://github.com/mzayeem17/openads/tree/main/packages/openads-springserve) · [OpenAds Buy Side](https://github.com/mzayeem17/openads/tree/main/packages/openads-buyside) · [vast-inspector](https://github.com/mzayeem17/openads/tree/main/packages/vast-inspector) · [adstxt-manager](https://github.com/mzayeem17/openads/tree/main/packages/adstxt-manager) · [schain-validator](https://github.com/mzayeem17/openads/tree/main/packages/schain-validator) · [ad-debugger-extension](https://github.com/mzayeem17/openads/tree/main/packages/ad-debugger-extension) · [inapp-ad-debugger](https://github.com/mzayeem17/openads/tree/main/packages/inapp-ad-debugger) · [creative-safety-scanner](https://github.com/mzayeem17/openads/tree/main/packages/creative-safety-scanner)

> v0.1.3 · Demo mode needs no credentials and no network

## Why this exists

When a video ad fails, the player reports a number and nothing else. The real cause is somewhere along a chain of wrappers: a slow hop, a tag that returns nothing, a file the TV cannot play, a macro that was never filled. Finding it means opening each hop by hand and reading XML against the spec, and on connected TV you cannot even open developer tools on the device.

`vast-inspector` does the reading for you. It follows the wrapper chain hop by hop with timings, validates every response against VAST 2.0 to 4.4, checks CTV and SSAI readiness and the device macros, and explains every VAST error code. Each result leads with a verdict and then shows the evidence.

## What it answers

- **"Why did this tag not fill or play?"** The hop that timed out, looped, returned empty or broke the spec, with the VAST error code a player would report.
- **"Will it play on a TV?"** Whether there is a playable file at the right resolution and bitrate, or only VPAID; whether a pod fits its break.
- **"Are my macros right?"** Device ID, IP, user agent and app bundle checked per platform (Roku, Fire TV, Android TV).
- **"What does error 303 mean?"** Every VAST error code with its meaning, usual cause and fix.

## Who it is for

- **Video and CTV ad ops** troubleshooting demand tags and partner complaints.
- **Publisher and SSP support teams** who need to show a partner exactly where a tag fails.
- **Developers** integrating a video player or server-side ad insertion.

It runs three ways: as a command-line tool, as a Python library, and as an MCP server so you can ask Claude.

## 60-second quick start (demo mode, no credentials, no network)

It is on [PyPI](https://pypi.org/project/vast-inspector/), so there is nothing to clone. `uvx` comes with [uv](https://docs.astral.sh/uv/) and runs the tool in its own environment. If you prefer pip: `pip install vast-inspector`, then run the same commands without `uvx`.

```bash
uvx vast-inspector inspect demo:ctv-chain --device roku
uvx vast-inspector demo          # list all demo scenarios
```

The demo serves synthetic responses from fictional `*.example` hosts, with simulated latency. Then point it at a real tag:

```bash
uvx vast-inspector inspect "https://your-ssp.example/vast?ifa=[IFA]&ip=[DEVICEIP]&ua=[DEVICEUA]" --device firetv
```

## Features

| | What it does |
| --- | --- |
| **Any input** | A tag URL, a pasted VAST/VMAP XML file (or `-` for stdin), `demo:<scenario>`, or `springserve:<demand tag id>` |
| **Wrapper chain** | Follows every hop and shows the status, ms, size and VAST version of each, plus the slowest path end to end. It catches timeouts (301), wrapper loops and depth over the limit (302), no fill after wrappers (303), malformed XML (100), HTTP errors, 204 responses and oversize responses. It merges the trackers from every wrapper into the final ad. VMAP breaks are expanded and each break's tag is followed. |
| **Spec validation** | Covers VAST 2.0, 3.0, 4.0, 4.1, 4.2, 4.3 and 4.4: required elements (AdSystem, AdTitle, Impression, AdServingId, UniversalAdId, Duration, MediaFiles), MediaFile type, delivery and size, skipoffset, tracking events, elements newer than the declared version, pod sequence gaps and duplicates, and NonLinear MediaFiles (4.4) |
| **CTV / SSAI checks** | Mezzanine present (406); playable rendition vs VPAID-only (901 / 403); resolution, aspect ratio and bitrate; UniversalAdId for transcode caching; standard ad lengths; SIMID and OMID support; whether a pod fits the break length and ad count (202) |
| **Macro check** | Checks IFA format, zero IFA without LMT, IFA type (including the legacy `rida`/`afai`/`aaid`), private or documentation IPs, unencoded or server-library user agents, bundle format per platform (Roku channel ID, Fire TV package or ASIN, Android TV package), double encoding, placeholders and unknown macros. Knows all 59 IAB macros and common SSP aliases. |
| **CTV request emulator** | Sends the request as Roku, Fire TV or Android TV: fills the macros and sets the device User-Agent, or sends `X-Device-IP` / `X-Device-User-Agent` headers in `--ssai` mode, as VAST 4.x specifies |
| **Error code explainer** | Every defined VAST error code from 100 to 902, with its meaning, the usual cause and the fix |
| **Tracker checks** | Impression, error (with `[ERRORCODE]`) and quartile pixels present; flags insecure, malformed or duplicate pixels. Use `--fire-trackers` to actually call the impression and quartile pixels and time each one. Error pixels are never fired. |

Findings are **errors** (the player will likely reject the ad, with the VAST code it would report), **warnings** (spec violations or risks) or **info**. Judgement-call thresholds, such as "a hop over 1 s is slow" or "HD on TV needs at least 2 Mbps", are marked as assumptions.

## CLI

```bash
vast-inspector inspect TAG [--device roku|firetv|androidtv] [--ssai] [--ctv/--no-ctv]
                           [--break 60 --max-ads 2] [--fire-trackers] [--json] [-q]
                           [--ifa ...] [--ip ...] [--bundle ...] [--lmt] [--legacy-ifa-type]
                           [--max-wrappers 5] [--timeout 5] [--allow-private]
vast-inspector explain 303                     # what a VAST error code means
vast-inspector macros "https://...?ifa=[IFA]"  # check signals and macros without fetching
vast-inspector devices                         # devices the emulator knows
vast-inspector demo                            # demo scenarios
vast-inspector serve                           # MCP server over stdio
```

`inspect` exits with code 1 when the ad will fail, so you can use it in CI or a QA script.

## Python

```python
from vast_inspector import inspect_tag, explain_error, check_macros

result = inspect_tag("demo:pod", break_seconds=60, max_ads=2)
print(result.verdict)
for f in result.findings:
    print(f.severity, f.code, f.vast_error, f.message)
```

## MCP (Claude Desktop / Claude Code)

There are four read-only tools: `inspect_vast_tag`, `explain_vast_error`, `check_vast_macros` and `list_ctv_devices`.

Claude Code:

```bash
claude mcp add vast-inspector -- uvx vast-inspector serve
```

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "vast-inspector": { "command": "uvx", "args": ["vast-inspector", "serve"] }
  }
}
```

Then ask: *"Inspect demo:ctv-chain as a Roku and tell me why it might not play"* or *"What does VAST error 402 mean?"*

## SpringServe demand tags (optional)

To inspect a demand tag by its ID, create a `.env` file (template: [`.env.example`](https://github.com/mzayeem17/openads/blob/main/packages/vast-inspector/.env.example)) and fill in a **read-only** SpringServe API user:

```bash
uvx --env-file .env vast-inspector inspect springserve:123456 --device roku
```

The inspector only reads the tag's `vast_endpoint_url`. It never changes anything in SpringServe. Everything else works without credentials.

## Development

```bash
git clone https://github.com/mzayeem17/openads.git
cd openads/packages/vast-inspector
uv sync
uv run pytest                 # unit tests, no network
uv run pytest -m live         # opt-in: Google's public IMA sample tags (+ SpringServe if .env is set)
uv run ruff check . && uv run ruff format --check . && uv run mypy src
```

## Limitations

- Validation is rule-based, not XSD-based. The IAB XSDs are not bundled because their licence is unclear and the 4.4 schema is partial. It catches what breaks players, not every schema nit.
- It does not play media or measure real transcode results; bitrate and size come from the XML attributes.
- Client-mode emulation sends the request from your machine's IP, so geo-targeted demand may not fill. Use `--ip` with a public IP or `--ssai`.
- VPAID, SIMID and OMID scripts are detected, not executed.
- Some SSPs block datacenter IPs and unknown user agents, so a live no-fill is not always a tag problem.

## Feedback

If a tag is judged wrongly or a check you need is missing, please [open an issue](https://github.com/mzayeem17/openads/issues). A star helps other ad ops teams find the project.

## License

MIT. OpenAds by Zayeem.
