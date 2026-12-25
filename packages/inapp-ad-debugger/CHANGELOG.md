# Changelog

## v0.1.4 (2026-12-26)

- A capture that starts with a byte order mark opens.
- Google's settings call is no longer counted as an ad request.
- A malformed URL in a capture no longer stops the report.
- Form values with special characters are read correctly.

## v0.1.0 (2026-12-07)

First release.

- **Capture reading**: HAR 1.2 (Charles, mitmproxy `hardump`, Proxyman) and Charles JSON sessions (`.chlsj`), with base64, gzip and deflate bodies. Formats it cannot read are refused with the export step to use.
- **SDK and network detection** from a catalogue of public ad-SDK hosts (mediation, network, exchange, measurement, verification), extendable with a JSON file. Unlisted hosts that receive an OpenRTB request are picked up as exchanges.
- **Waterfall and bidding**: ad opportunities rebuilt from timing, with each network's order, latency, outcome and bid (price, advertiser domain, deal, no-bid reason).
- **Checks**: missing, zeroed, malformed or wrongly sent IDFA / GAID; LMT and ATT conflicts; TC string, GDPR flag, US Privacy and GPP problems; missing, inconsistent or wrong bundle and store URL; cleartext, failed and slow requests; bids under the floor; opportunities with no fill.
- **app-ads.txt**: finds the file through the store listing's developer URL and compares it with the networks, publisher IDs and schain seller IDs in the capture.
- CLI (`inspect`, `appads`, `demo`, `serve`), Python API and a read-only MCP server with two tools.
- Demo mode with two synthetic captures and an in-memory web; no credentials and no network needed.
