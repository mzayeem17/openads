# Security policy

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting ("Report a vulnerability" on the Security tab). You should get a reply within 7 days.

## What adstxt-manager does on the network

- It sends GET requests for the ads.txt / app-ads.txt files, store pages and sellers.json files that your targets point to, over http(s) only. Other schemes are refused.
- Redirects follow the ads.txt 1.1 rules: one hop outside the root domain at most, and 10 hops in total. Responses have size caps (5 MB for ads.txt, 300 MB for sellers.json) and a timeout.
- `monitor --webhook` POSTs alert text to the URL you give it. Nothing else is sent anywhere, and there is no telemetry.
- sellers.json files are cached on disk (`ADSTXT_CACHE_DIR`, 7 days). Snapshots go in the `--store` folder.

Redirects and store pages can point anywhere, so the fetcher only reaches the public internet unless you pass `--allow-private`. It refuses `localhost`, local-network names and private, loopback, link-local and reserved addresses (such as cloud metadata at 169.254.169.254), looks host names up and refuses any that resolve to such an address, checks every redirect hop the same way, and checks the address it actually connected to before reading the answer (DNS rebinding). Behind an HTTP proxy that last check is skipped. One file is cut off after 120 seconds.

An exchange name in an ads.txt line is someone else's text. Only a plain domain name is turned into a sellers.json URL or a cache file name, so a line cannot steer a fetch to a path of its choosing or write outside the cache folder.

Over MCP the file path comes from a model, so the tools read a local file only if it is a `.txt` file of sane size outside hidden files and folders. The command line reads whatever path you type.
