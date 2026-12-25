# Changelog

## v0.1.5 (2026-12-26)

- Now caught: redirects by page reload, windows opened over the page, store links opened by script, autoplay sound, and miners with several workers.
- No longer flagged: code that appears only in comments, JSON-LD or visible text.
- Hostile input that took over a minute to scan no longer does.

## v0.1.4 (2026-12-25)

- The project now lives in one repo, github.com/mzayeem17/openads. README links and images work on PyPI. No change to scans.

## v0.1.3 (2026-12-09)

- When the browser driver or Chromium is missing, the message now says how to install it from PyPI (`pip install 'creative-safety-scanner[render]'`, then `playwright install chromium`), as well as from a clone.
- README: install from PyPI.

## v0.1.0 (2026-12-07)

First release.

- **Sandbox**: renders a creative (HTML, a tag, a file or a URL) in headless Chromium inside an iframe on a blank https page, and records every request with its size, each navigation, new window, dialog, permission request and main-thread time. Top navigations and new windows are cancelled, landing pages are never opened, private addresses are refused.
- **Checks**: forced redirects of the page and the frame, app-store and custom-scheme redirects, pop-ups on load, pop-unders, dialogs, Chrome's heavy-ad limits (4 MB network, 15 s CPU in 30 s, 60 s CPU in total), plain-http calls and landing pages, insecure WebSockets, TLS errors, local-network calls, downloads, permission, clipboard and vibration requests, auto-playing audio, exit traps, history hijacking and mining hints.
- **Source reading** (`--static`): the same questions answered from the code alone, with no browser.
- **Click chains**: follows the click URL through its trackers to the landing page, so the tracker is not blamed for the advertiser.
- **Threat lists**: your own files and https feeds, plus Google Safe Browsing v5 and URLhaus when a key is set.
- **Block list** for Google Ad Manager (blocks of 2,000 lines) and SpringServe, also CSV, JSON and text, with a reason for every domain.
- CLI (`scan`, `blocklist`, `domains`, `demo`, `serve`), Python API and a read-only MCP server with three tools.
- Demo mode with three synthetic creatives and recorded sandbox runs; no credentials, no browser and no network needed.
