# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

The OpenAds website (repo `mzayeem17/openads`), served by GitHub Pages at https://mzayeem17.github.io/openads/. A static site built by a standard-library Python script; no framework and no npm dependencies. It also hosts the nightly check that the OpenAds MCP servers on PyPI still work with Claude.

## Commands

```bash
python3 build.py                 # writes the site to _site/
python3 check_links.py           # every internal link and anchor in _site/ resolves
node tests/checker.test.mjs      # the in-browser ads.txt checker must match adstxt-manager exactly
node serve.mjs                   # preview at http://localhost:4180
```

`.github/workflows/pages.yml` runs those three checks on pull requests and deploys `_site/` from `main`.

## How the site is made

- `content.py` holds the words and the tool catalogue (`TOOLS`, `GROUPS`, `HERO`, `FINDER`, `USE_CASES`, author links). Change copy here, not in `build.py`.
- `build.py` renders every page from that content into `_site/`: home, one page per tool, install, use cases, the State of ads.txt research page and the ads.txt checker. A new tool is a new entry in `content.py`.
- `assets/` holds the CSS and JavaScript. `assets/adstxt-check.js` is a port of adstxt-manager's `parse.py` and `validate.py`; the checker page's CSP blocks all network connections, so pasted files never leave the browser. When adstxt-manager's rules change, port the change, then refresh the expected results with `uv run --with adstxt-manager python scripts/make_expected.py`. `assets/psl.js` (public suffix list) is regenerated with `scripts/make_psl.py`.
- `research/` holds the data behind research pages. Pages built from real-world data label exchanges A, B, C and never name companies.

## Claude client check

`.github/workflows/client-check.yml` runs nightly. It starts every OpenAds MCP server from PyPI with the config in `scripts/claude-mcp.json` (the same config the docs give Claude) and checks it two ways: `scripts/mcp_client_check.py` over stdio with the MCP SDK, and the real Claude Code CLI, whose `stream-json` output `scripts/check_claude_run.py` reads. With an `ANTHROPIC_API_KEY` repository secret it also asks a real question and checks the expected tool was called. When a server or tool is added or renamed, update `claude-mcp.json` and `mcp_client_check.py`.

## Writing for this site

Pages say what each tool does and how to use it, not how it was built. Credit reads "OpenAds by Zayeem".
