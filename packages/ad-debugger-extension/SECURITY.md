# Security policy

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting ("Report a vulnerability" on the Security tab). You should get a reply within 7 days.

## What the extension can and cannot do

- **Permissions:** `activeTab`, `scripting` and `sidePanel`. There are no host permissions. The extension can read a tab only after you click its toolbar icon on that tab, and only that tab.
- **Network:** none. The extension makes no requests, loads no remote code and has no telemetry. The report stays in the side panel until you copy it.
- **What it reads:** `googletag`, Prebid.js, the consent APIs (`__tcfapi`, `__gpp`, `__uspapi`) and the browser's performance entries for the page. It adds one non-enumerable global (`__openadsAdDebugger`) and event listeners. It does not change slots, targeting, consent or storage.
- **What it leaves out:** the page URL's query string, the TC and GPP consent strings themselves, and the values of key-values whose names look like user identifiers (`ppid`, `email`, `user_id` and similar are shown as `[hidden]`).
- **What a copied report still contains:** the page address, ad unit paths, line item and creative IDs, bidder names and bid prices. Treat it as confidential business data and check it before you paste it somewhere public.

The collector runs in the page's own JavaScript world, because that is where `googletag` and `pbjs` live. A hostile page can therefore feed it false data, but page data is only ever shown as text in the panel, and the extension page has a strict content security policy (`script-src 'self'`).
