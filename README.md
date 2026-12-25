# OpenAds Core v1

**Every OpenAds tool in one repo: one clone, one install, all the ad ops tools.**

Each tool keeps its own package, README, version and full git history under `packages/`. Everything runs in demo mode on synthetic data, with no account or credentials.

## Quick start

Needs [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/mzayeem17/openads-core-v1.git
cd openads-core-v1
uv sync --all-packages
uv run openads-gam call diagnose_revenue_drop '{}'
```

## Use it from Claude

Open this folder in Claude Code and approve the project's MCP servers. [`.mcp.json`](.mcp.json) registers all eight in demo mode; remove the ones you do not need. Then ask "Why did revenue drop yesterday?"

## What is inside

| Package | What it does | Try it |
| --- | --- | --- |
| [openads-gam](packages/openads-gam) | Google Ad Manager: reporting, launch QA, pacing, delivery diagnosis, discrepancies, floors and yield | `uv run openads-gam tools` |
| [openads-springserve](packages/openads-springserve) | SpringServe video and CTV: waterfalls, partner scorecards, pod health, VAST errors | `uv run openads-springserve tools` |
| [openads-buyside](packages/openads-buyside) | Supply path audit, DSP campaign health, deal debugging, Google Ads waste | `uv run openads-buyside tools` |
| [vast-inspector](packages/vast-inspector) | Why a VAST, VMAP or CTV tag will not play | `uv run vast-inspector --help` |
| [adstxt-manager](packages/adstxt-manager) | Check, monitor, clean up and build ads.txt and app-ads.txt | `uv run adstxt-manager demo` |
| [schain-validator](packages/schain-validator) | Validate sellers.json and walk an OpenRTB schain | `uv run schain-validator --help` |
| [inapp-ad-debugger](packages/inapp-ad-debugger) | Read a mobile app's proxy capture: SDKs, waterfall, bids, IDs, consent | `uv run inapp-ad-debugger demo` |
| [creative-safety-scanner](packages/creative-safety-scanner) | Run a creative in a sandboxed browser and build a block list | `uv run creative-safety-scanner demo` |
| [ad-debugger-extension](packages/ad-debugger-extension) | Chrome extension: GPT slots, Prebid auction, consent, page impact (npm project) | see its README |
| [openads-core](packages/openads-core) | The library behind the first three: data model, write guard, demo data, shared analysis | used by the others |

The website is in [site](site).

The creative scanner needs a browser for real scans: `uv run playwright install chromium`.

## Live accounts

Copy the `.env.example` of the package you need to `.env` in this folder and fill it in; `.env` is git-ignored. Each package's README explains its settings. Anything that can change an ad server is off unless you set `OPENADS_ENABLE_WRITES=1`, and even then shows a dry-run diff and needs a confirm token. SpringServe live writes are not available.

## Development

```bash
uv run playwright install chromium
scripts/check.sh
```

This lints, type-checks and tests every Python package. See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## License

MIT, see [LICENSE](LICENSE). OpenAds by Zayeem.
