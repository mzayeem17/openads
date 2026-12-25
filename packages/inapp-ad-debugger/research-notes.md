# Research notes

Checked on 2026-12-07. Versions this tool is built against.

| Topic | Source | Version / note |
| --- | --- | --- |
| Capture format | [HAR 1.2](http://www.softwareishard.com/blog/har-12-spec/) | `log.entries[]`, `request.postData.text`, `response.content.text` with `encoding: base64` |
| Charles | [Charles documentation](https://www.charlesproxy.com/documentation/) | File > Export Session: HAR and "JSON Session File" (`.chlsj`) are read. The native `.chls` is binary (Java serialisation, magic `0xACED`) and is refused. SSL Proxying must be on for the ad hosts. |
| mitmproxy | [mitmproxy options](https://docs.mitmproxy.org/stable/concepts/options/) | `hardump` writes HAR: `mitmdump -nr flows.mitm --set hardump=capture.har`. Flow files are not read. |
| Bid requests | [OpenRTB 2.6](https://github.com/InteractiveAdvertisingBureau/openrtb2.x/blob/main/2.6.md) | `app.bundle`, `app.storeurl`, `app.publisher.id`, `device.ifa`, `device.lmt`, `regs.gdpr`, `user.consent`, `regs.us_privacy`, `regs.gpp`, `regs.gpp_sid`, `regs.coppa`, `source.schain`; the older `ext` locations are read too. Responses: `seatbid[].bid[]`, `cur`, `nbr`. |
| App bundle | OpenRTB 2.6, `app.bundle` | "A platform-specific application identifier": a package name on Android, the numeric App Store ID on iOS. |
| ATT status | [OpenRTB SKAdNetwork extension](https://github.com/InteractiveAdvertisingBureau/openrtb/blob/main/extensions/community_extensions/skadnetwork.md) | `device.ext.atts`: 0 not determined, 1 restricted, 2 denied, 3 authorised |
| Consent | [IAB TCF v2](https://github.com/InteractiveAdvertisingBureau/GDPR-Transparency-and-Consent-Framework) | Only the shape of the TC string is checked (base64url core, starts with `C`). The string is not decoded and never output. |
| US Privacy | [US Privacy String 1.0](https://github.com/InteractiveAdvertisingBureau/USPrivacy) | Four characters, `1` + three of `Y`/`N`/`-`. Deprecated in favour of GPP, still widely sent. |
| GPP | [Global Privacy Platform](https://github.com/InteractiveAdvertisingBureau/Global-Privacy-Platform) | A GPP string needs `gpp_sid` to say which section applies. |
| app-ads.txt | [ads.txt 1.1 and app-ads.txt 1.0](https://iabtechlab.com/ads-txt/) | The file lives on the developer website named in the store listing (`appstore:developer_url`). Lookup, fetch and parsing are done by [adstxt-manager](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/adstxt-manager) v0.1.0. |
| MCP | [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | `mcp==2.3.0`, `MCPServer`, tools annotated read-only |

## Rules this tool derives (not in a spec)

These are marked `assumption: true` or described as judgement calls in the output.

- **Ad opportunity**: a call to a mediation SDK, or a gap of more than 5 s between ad requests, starts a new one.
- **Bidding vs waterfall**: demand calls that overlap in time are bidding; calls one after another are a waterfall.
- **"Filled by"**: the highest readable bid at or above the floor, else the first network that returned an ad. A capture cannot show what was rendered.
- **Slow**: an ad request over 3 s.
- **Network not in app-ads.txt**: a warning, because some SDK calls (config, bidding tokens) do not need a line.
- **SDK catalogue**: host names come from public SDK documentation and public network traffic. It is best effort and will age; unknown hosts that receive an OpenRTB request are still picked up.

## Not tested against

A capture from a physical device. Every capture in the tests is synthetic, built to the HAR 1.2 and Charles JSON layouts and to the public field names above. The app-ads.txt lookup was run once against public store listings.
