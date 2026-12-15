# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

OpenAds Core v1 puts every OpenAds ad ops tool in one repo. It is a **uv workspace**: one Python package per folder under `packages/`, all sharing one lockfile and one `.venv`. `packages/ad-debugger-extension` is the exception: it is a TypeScript Chrome extension (Manifest V3, npm) and is excluded from the workspace.

Each package was imported with its full history from its own public repo (`github.com/mzayeem17/<package>`). Those repos still exist and still publish the PyPI releases, so a change made here does not reach users until it is carried over there. This repo is private.

## Commands

```bash
uv sync --all-packages                 # install everything; plain `uv sync` installs nothing (the root is virtual)
uv run playwright install chromium     # once; the creative-safety-scanner sandbox tests need it
scripts/check.sh                       # ruff, ruff format --check, mypy src and pytest (cov ≥ 80%) for every Python package; CI runs the same
```

Lint, type-check and test **from inside the package folder**. Each package has its own ruff, mypy and pytest settings in its `pyproject.toml`, and several packages have test files with the same name, so a single pytest run over the whole repo collides.

```bash
cd packages/openads-gam
uv run pytest tests/test_pacing.py::test_name -q
uv run mypy src
uv run ruff check . && uv run ruff format --check .
```

Live tests (real APIs or public URLs) are marked `@pytest.mark.live` and skipped by default; run them with `-m live` only when credentials are in `.env`.

Try any tool in demo mode, with no credentials:

```bash
uv run openads-gam call diagnose_revenue_drop '{}'
uv run openads-gam tools               # list tools; also openads-springserve, openads-buyside
uv run adstxt-manager demo             # also inapp-ad-debugger, creative-safety-scanner
uv run <package> serve                 # MCP server over stdio
```

`.mcp.json` registers all eight MCP servers for Claude Code.

Extension (`cd packages/ad-debugger-extension`): `npm ci`, `npm run typecheck`, `npm run lint`, `npm test` (vitest), `npm run coverage`, `npm run build` (writes `dist/extension` and `dist/cli.js`), `npm run e2e:toolbar` (Puppeteer clicks the real toolbar icon).

## Architecture

**Dependencies between packages** (declared as `{ workspace = true }` sources in each `pyproject.toml`):
- `openads-gam`, `openads-springserve`, `openads-buyside` → `openads-core`
- `openads-buyside` → `adstxt-manager`, `schain-validator`
- `schain-validator`, `inapp-ad-debugger` → `adstxt-manager`
- `vast-inspector`, `adstxt-manager`, `creative-safety-scanner`, `openads-core` stand alone

A change to `openads-core` or `adstxt-manager` can break their dependents: run `scripts/check.sh`, not only the package you changed.

**The product kit (`openads-core`).** GAM, SpringServe and Buy Side are not separate servers written by hand. Each declares a `Product` (`openads_core/product.py`): its name, `env_prefix`, connector factories keyed by mode (`demo` / `live`, chosen by `<ENV_PREFIX>_MODE`), its tool modules and an optional `extend_cli`. Core then builds the runtime, the MCP server (`server.py`) and the typer CLI (`cli.py`: `serve`, `tools`, `call`, `morning`, `alerts`), and adds the shared tools from `openads_core/tools/` unless `shared_tools=False`.
- A tool module is a function `Runtime -> list[ToolSpec]`. `ToolSpec.groups` (`admin`, `adops`, `yield`, `troubleshoot`) drives the persona profiles in `profiles.py` (`serve --profile adops` shows only those groups). `write=True` marks a tool that changes an ad server.
- `Runtime` (`runtime.py`) gives tools the connectors, `WriteGuard`, report cache and clock. Tools must take "today" from the runtime, never `date.today()`, so the demo data and the tests stay deterministic.
- Connectors implement `connectors/base.py` (`report`, `entities`, `changes`, `preview_write`, `apply_write`). The demo connector (`connectors/demo/`) builds a 90-day synthetic world with planted anomalies and discrepancies. Tests and demo output depend on those plants, so changing the world generator breaks tests in several packages.
- `guard.py` handles every write: writes are refused unless `OPENADS_ENABLE_WRITES=1`, a call without a token returns a dry-run diff plus a signed single-use confirm token (10-minute expiry, tied to the exact change), and every applied write is appended to the audit log under `OPENADS_HOME` (default `~/.openads`).
- Shared analysis lives in `analysis/` (baseline, revenue bridge, drill-down, causes, floors), `reconcile/` (DSP/SSP CSV matching) and `reports/` (morning summary, scorecards, alerts).

**Standalone tools** (vast-inspector, adstxt-manager, schain-validator, inapp-ad-debugger, creative-safety-scanner) do not use the product kit. Each follows the same layout: a library API exported from `__init__.py`, `cli.py` (typer), `server.py` (MCP server with `ToolAnnotations` on every tool), `demo.py` (synthetic inputs, reached as `demo:<name>` arguments), and `netguard.py` / `localfiles.py`, which block private-network fetches and restrict which local files a tool may read.

**Conventions every tool follows:** money is `{amount, currency}`, rates are fractions (0.25 = 25%), dates are ISO 8601 with the time zone stated, and every tool result starts with a `verdict`, then the evidence, then any `assumptions`.

## Rules

- **Synthetic data only.** The author is under NDA. Never put a real client, advertiser, publisher or partner name, ID, domain or report in code, tests, fixtures, docs or commit messages. Use fictional names (Acme Media, Northwind Video, Contoso Streaming, `.example` domains). Research built from real data names exchanges as Exchange A, B, C.
- Credentials come only from environment variables or a git-ignored `.env`. Each package has its own `.env.example`. GAM and SpringServe also have to respect API rate limits: SpringServe allows 240 requests/min and 10/min on reporting, and GAM quotas are shared with the UI. Go through the cache and the rate limiter in `openads_core/cache.py`.
- Version numbers live in two places, `pyproject.toml` and `src/<pkg>/__init__.py`. Keep them equal; CLI tests check `--version`.
- Visible credit is "OpenAds by Zayeem" (`openads_core.product.CREDIT`). The full name goes only in `LICENSE` files and `authors`. Do not mention third-party GAM MCP servers.
- Commits use the noreply identity (`342394569+mzayeem17@users.noreply.github.com`) and conventional prefixes (`feat:`, `fix:`, `test:`, `docs:`). GitHub rejects pushes that contain the machine's global email.
- CI's `secrets` job runs the gitleaks CLI over the full history. Do not switch it to `gitleaks/gitleaks-action`.
