# Security policy

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting ("Report a vulnerability" on the Security tab). You should get a reply within 7 days.

## What a capture contains

A proxy capture of an app holds the device's advertising ID, consent strings, IP-derived location and often the app's login tokens and cookies. Treat it like a password file:

- Capture your own device, or one you have permission to test.
- Do not attach captures to issues, chats or tickets. `*.har`, `*.chlsj` and `*.chls` are git-ignored in this repo.
- inapp-ad-debugger masks advertising IDs unless you pass `--show-ids`, and never prints consent strings. The JSON output and the MCP tools follow the same rule.

## What inapp-ad-debugger does on the network

- Reading a capture is local. Nothing in the capture is sent anywhere, and no request from it is replayed.
- Only when you ask for the app-ads.txt check (`--app-ads`, `appads`, or the MCP `app_ads` argument) does it send GET requests: the store listing of the bundle, then `/app-ads.txt` on the developer website named there, over http(s) only. With `--app-ads auto` the listing URL is built from the bundle in the capture, so a capture from an untrusted source can make it fetch a public store page of its choosing.
- Redirects, size caps and timeouts are those of [adstxt-manager](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/adstxt-manager), which does the fetching. It refuses `localhost` and literal private, loopback, link-local and reserved IPs unless you pass `--allow-private`. It does not catch a public hostname that resolves to an internal address.
- There is no telemetry.

## The MCP server

Both tools are read-only. `inspect_capture` reads the file path it is given with the permissions of the user running the server, and returns findings, not the file. Do not expose the server to people who should not read files on that machine.

A capture is someone else's data. Compressed bodies are inflated to at most 8 MB, so a small file cannot exhaust memory. Over MCP the file path comes from a model, so `inspect_capture` reads a local file only if it is a `.har`, `.chlsj` or `.json` file that is not hidden or inside a hidden folder. app-ads.txt fetches go through the ads.txt manager's network guard (public internet only, every redirect hop checked).
