# Security policy

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting ("Report a vulnerability" on the Security tab). You should get a reply within 7 days.

## What schain-validator does on the network

- It sends GET requests for the sellers.json of each system named in a chain, and for the publisher's ads.txt / app-ads.txt (or the store page you point it at), over http(s) only. Other schemes are refused.
- The domains come from the chain you give it. A bid request or ad tag from an untrusted source can therefore make it fetch any public host's `/sellers.json`.
- Redirects follow the ads.txt 1.1 rules: one hop outside the root domain at most, and 10 hops in total. Responses have size caps (5 MB for ads.txt, 300 MB for sellers.json) and a timeout.
- Nothing is sent anywhere else, and there is no telemetry. The bid request or URL you check never leaves your machine.
- sellers.json files are cached on disk (`SCHAIN_CACHE_DIR`, 7 days).

The fetcher refuses `localhost` and literal private, loopback, link-local and reserved IPs (such as cloud metadata at 169.254.169.254) unless you pass `--allow-private`. It does not catch a public hostname that resolves to an internal address. Run it somewhere that cannot reach sensitive internal services, or only give it chains you trust.

Over MCP the file path comes from a model, so `validate_sellers_json` reads a local file only if it is a `.json` file of sane size that is not hidden or inside a hidden folder. A node's `asi` is someone else's text: only a plain domain name is turned into a sellers.json URL. Fetches go through the ads.txt manager's network guard (public internet only, every redirect hop checked).
