# Security policy

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting ("Report a vulnerability" on the Security tab). You should get a reply within 7 days.

## What the inspector does on the network

- It fetches the URLs you give it and every wrapper URL in the chain, using GET over http(s) only. Other schemes are refused. The chain is capped at 40 requests, the wrapper depth limit is enforced, and each response is capped at 2 MB with a timeout.
- XML is parsed with `defusedxml`. DTDs and entities are refused, so entity-expansion and XXE payloads in an ad response cannot do harm.
- Tracking pixels are **only** fired with `--fire-trackers` / `fire_trackers=true`, and error pixels never are. Firing pixels may count a real impression with the ad server.
- Emulated device IDs are random UUIDs unless you pass one, and IFAs are masked in output.
- SpringServe credentials come only from environment variables or a git-ignored `.env`, and are sent only to the SpringServe API. Use a read-only API user.
- There is no telemetry.

Because the inspector follows URLs found inside ad responses, it only fetches from the public internet unless you pass `--allow-private`. It refuses `localhost`, local-network names and private, loopback, link-local and reserved addresses (such as cloud metadata at 169.254.169.254); it looks host names up and refuses any that resolve to such an address; it checks every redirect hop the same way; and after connecting it checks the address it actually reached, so a name that changes its answer between the lookup and the connection (DNS rebinding) gets its request sent but its answer is never read. Behind an HTTP proxy that last check is skipped, because the peer is the proxy. A response is cut off at 2 MB or 30 seconds.
