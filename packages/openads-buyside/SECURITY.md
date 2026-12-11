# Security policy

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting ("Report a vulnerability" on the Security tab). You should get a reply within 7 days.

## How OpenAds Buy Side protects you

- **Read-only.** There are no write tools: nothing here changes a DSP, an ad server or a Google Ads account.
- **No credentials.** Tools read report exports. Nothing is sent anywhere except requests for public ads.txt and sellers.json files.
- **Guarded network.** Those requests refuse private, loopback, link-local and reserved addresses. Host names are resolved and checked, redirects are followed one hop at a time, and the connected address is checked again.
- **Guarded file reads.** Over MCP a file path comes from a model, so only `.csv`, `.tsv`, `.txt` and `.json` files are read, never hidden files or folders, with a size cap. Set `OPENADS_FILES_DIR` to confine reads to one folder; over HTTP nothing is read from disk without it.
- **HTTP transport.** Binding beyond localhost is refused without `OPENADS_HTTP_TOKEN` (24+ characters), checked on every request.
- **No telemetry.**

Report exports can hold client names and spend. Keep them out of git and out of issues.
