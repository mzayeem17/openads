"""IAB VAST error codes (VAST 2.0–4.3) with the usual cause and fix, in ad-ops language.

Source: IAB Tech Lab VAST 4.3, section "VAST Error Codes", and SpringServe's public "VAST Error
Codes" page for its own 13xx-16xx codes (checked 2026-12-25). Other codes are reported as
platform-specific.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VastCode:
    code: str
    meaning: str
    usual_cause: str
    fix: str


_CODES = [
    VastCode(
        "100",
        "XML parsing error",
        "Malformed VAST from the demand source.",
        "Validate the tag's XML; ask the partner for a fixed endpoint.",
    ),
    VastCode(
        "101",
        "VAST schema validation error",
        "Required elements missing or misplaced.",
        "Run the tag through a VAST validator and send the partner the failing element.",
    ),
    VastCode(
        "102",
        "VAST version not supported",
        "Player cannot read that VAST version.",
        "Ask for VAST 3/4 or upgrade the player SDK.",
    ),
    VastCode(
        "200",
        "Trafficking error",
        "Ad type not what the player expected.",
        "Check linear vs non-linear and the requested ad type.",
    ),
    VastCode(
        "201",
        "Unexpected linearity",
        "Non-linear ad returned for a linear slot.",
        "Restrict the demand tag to linear video.",
    ),
    VastCode(
        "202",
        "Unexpected duration",
        "Creative longer than the slot or pod allows.",
        "Pass max duration in the request; enforce duration targeting on the tag.",
    ),
    VastCode(
        "203",
        "Unexpected size",
        "Creative dimensions the player cannot use.",
        "Pass player size; ask for multiple renditions.",
    ),
    VastCode(
        "204",
        "Ad category required",
        "Category missing where the publisher requires one.",
        "Ask the buyer to send IAB categories.",
    ),
    VastCode(
        "205",
        "Ad category blocked",
        "Category on the publisher's block list.",
        "Expected behaviour; review blocks if fill matters more.",
    ),
    VastCode(
        "206",
        "Ad break shortened",
        "Ad not served because the break was cut.",
        "Check pod duration and the player's break logic.",
    ),
    VastCode(
        "300",
        "General wrapper error",
        "A wrapper hop failed.",
        "Follow the wrapper chain hop by hop to find the failing partner.",
    ),
    VastCode(
        "301",
        "Timeout of VAST URI in a wrapper",
        "A wrapper hop was too slow.",
        "Shorten the chain or raise the timeout for that partner; check their latency.",
    ),
    VastCode(
        "302",
        "Wrapper limit reached",
        "Too many redirects.",
        "Cap wrapper depth with the partner; prefer direct inline sources.",
    ),
    VastCode(
        "303",
        "No ads VAST response after one or more wrappers",
        "The chain ended empty (no fill at the end, often a changed or broken endpoint).",
        "Check recent changes to the endpoint URL and macros; test the tag with real params.",
    ),
    VastCode(
        "304",
        "Inline response failed to load in time",
        "The final inline was too slow.",
        "Raise the timeout or ask the partner to cache responses.",
    ),
    VastCode(
        "400",
        "General linear error",
        "Player could not show the linear ad.",
        "Check media types and player logs.",
    ),
    VastCode(
        "401",
        "File not found",
        "Media file URL is dead.",
        "Ask the partner to fix the creative; block it if it repeats.",
    ),
    VastCode(
        "402",
        "Timeout of media file URI",
        "Media file too slow to load (often heavy files on CTV).",
        "Ask for lower bitrates / CDN-hosted files; check the device's network.",
    ),
    VastCode(
        "403",
        "No supported media file",
        "No MIME type or bitrate the player can play.",
        "Ask for MP4/HLS renditions the device supports; on CTV ask for mezzanine + MP4.",
    ),
    VastCode(
        "405",
        "Problem displaying media file",
        "File loaded but failed to play.",
        "Test the creative on the target device; check codecs.",
    ),
    VastCode(
        "406",
        "Mezzanine file required",
        "SSAI needs a mezzanine file that is missing.",
        "Ask the buyer to include a Mezzanine element.",
    ),
    VastCode(
        "407",
        "Mezzanine still downloading",
        "First impression of a new creative under SSAI.",
        "Usually clears once transcoding finishes.",
    ),
    VastCode(
        "408",
        "Conditional ad rejected",
        "VPAID/conditional ad not allowed.",
        "Block VPAID on CTV / SSAI tags.",
    ),
    VastCode(
        "409",
        "Interactive unit not executed",
        "SIMID/VPAID could not run.",
        "Turn off interactive units for this inventory.",
    ),
    VastCode(
        "410",
        "Verification unit not executed",
        "OMID verification script could not run.",
        "Check verification vendor support on the device.",
    ),
    VastCode(
        "411",
        "Mezzanine not as expected",
        "Mezzanine file has the wrong spec.",
        "Send the partner the transcoder's requirements.",
    ),
    VastCode("500", "General non-linear error", "Non-linear ad failed.", "Check player logs."),
    VastCode(
        "501",
        "Non-linear dimensions too big",
        "Overlay larger than the player.",
        "Pass player size; restrict sizes.",
    ),
    VastCode(
        "502",
        "Unable to fetch non-linear resource",
        "Overlay asset unreachable.",
        "Ask the partner to fix the asset URL.",
    ),
    VastCode(
        "503",
        "No supported non-linear resource",
        "Unsupported overlay type.",
        "Restrict to supported types.",
    ),
    VastCode("600", "General companion error", "Companion failed.", "Check companion sizes."),
    VastCode(
        "601",
        "Companion dimensions do not fit",
        "No slot for that size.",
        "Map companion sizes to page slots.",
    ),
    VastCode(
        "602",
        "Required companion not displayed",
        "Missing slot for a required companion.",
        "Add the slot or exclude the line.",
    ),
    VastCode(
        "603",
        "Unable to fetch companion",
        "Companion asset unreachable.",
        "Ask the partner to fix it.",
    ),
    VastCode(
        "604", "No supported companion type", "Unsupported companion resource.", "Restrict types."
    ),
    VastCode(
        "900",
        "Undefined error",
        "Player could not classify the failure.",
        "Reproduce with the tag inspector and player logs.",
    ),
    VastCode("901", "General VPAID error", "VPAID creative failed.", "Block VPAID where possible."),
    VastCode(
        "902",
        "General interactive creative error",
        "SIMID creative failed.",
        "Turn off interactive units for this inventory.",
    ),
]

VAST_CODES: dict[str, VastCode] = {c.code: c for c in _CODES}

# SpringServe codes that mean the same thing share one entry: (codes, meaning, usual cause, fix).
_SPRINGSERVE = [
    (
        "1301 1319 1531 1532 1604 1624 1632",
        "The partner returned no bid or an empty response",
        "Rarely a fault in the tag: targeting, the floor or missing macros leave nothing to buy.",
        "Check the partner's targeting, the floor and the macros the tag passes.",
    ),
    (
        "1302 1304 1308 1309 1312 1315 1316 1317 1321 1516 1517 1518 1519 1520 1605 1607 1611 1612 "
        "1638 1644 1645",
        "The request or wrapper chain timed out",
        "A slow endpoint, a long wrapper chain, or too short a timeout.",
        "Ask the partner about latency and wrapper depth; then compare the tag's timeout.",
    ),
    (
        "1303 1305 1306 1307 1313 1318 1606 1608 1609 1610",
        "The partner's endpoint returned an HTTP error",
        "The endpoint is down, blocked or wrongly addressed.",
        "Open the endpoint yourself and send the partner the status code.",
    ),
    (
        "1310 1615 1616",
        "The bid was below the floor",
        "The partner bids less than the supply tag's or pricing rule's floor.",
        "Compare the partner's bids with the floor; lower the floor or agree a higher price.",
    ),
    (
        "1311",
        "Ad on plain http for a secure page",
        "The response contains http:// URLs.",
        "Ask the partner for https:// media and trackers.",
    ),
    (
        "1501 1502 1503 1504 1505 1506 1507 1508 1509 1510 1320 1323 1521 1522 1523 1524 1525 1526 "
        "1527 1528 1529 1530",
        "The ad loaded but could not be started in the player",
        "A creative, VPAID unit or player SDK failed.",
        "Test the tag in the player; ask the partner for plain VAST with MP4 files.",
    ),
    (
        "1511 1601 1602 1622",
        "The response was not valid",
        "Broken XML or JSON, or a required element is missing.",
        "Run the tag through a VAST validator and send the partner the failing element.",
    ),
    (
        "1603",
        "VAST version not supported",
        "The partner answers in a version the supply tag does not accept.",
        "Compare the VAST version on the supply tag with the partner's response.",
    ),
    (
        "1314 1613 1620 1621 1631",
        "The endpoint, wrapper or request URL is wrong",
        "Spaces, bad characters or missing parameters in a URL.",
        "Check the endpoint URL and macros on the demand tag, then the partner's wrapper.",
    ),
    (
        "1614",
        "Too many wrappers",
        "The ad was resold more often than SpringServe follows (3 wrappers).",
        "Ask the partner for a shorter path to the ad.",
    ),
    (
        "1619",
        "The ad has no duration",
        "Pods need a Duration element in the VAST.",
        "Ask the partner to add the duration.",
    ),
    (
        "1623 1626 1627 1628 1637 1639 1640",
        "The ad was left out of the pod",
        "The pod was full, the ad did not fit, or it repeated another ad or a competitor.",
        "Compare the pod's length, slots and duplicate rules with the ads this partner returns.",
    ),
    (
        "1629 1630 1641",
        "The ad's duration is not allowed",
        "Longer or shorter than the slot or the duration targeting allows.",
        "Agree the allowed durations with the partner or widen the slot limits.",
    ),
    (
        "1625 1642 1643 1646",
        "The ad's format is not allowed here",
        "VPAID, bitrate, file type or volume is outside the tag's rules.",
        "Ask the partner for files that match, or relax the media-file targeting.",
    ),
    ("1633", "The bid lost on price", "Another bid was higher.", "Nothing to fix; this is normal."),
    (
        "1634 1635 1636 1648 1649 1650 1651",
        "The advertiser or its category is blocked",
        "An ad quality rule on the supply or demand tag excludes it.",
        "Check the block lists and brand-safety settings under Targeting, Ad Quality.",
    ),
    (
        "1647",
        "The bid was above the highest price allowed",
        "A maximum bid is set.",
        "Check the maximum bid setting.",
    ),
]
VAST_CODES.update(
    {c: VastCode(c, m, cause, fix) for codes, m, cause, fix in _SPRINGSERVE for c in codes.split()}
)


def explain(code: str | int) -> VastCode:
    key = str(code).strip()
    if key in VAST_CODES:
        return VAST_CODES[key]
    if key.isdigit() and len(key) == 3 and key[0] + "00" in VAST_CODES:
        base = VAST_CODES[key[0] + "00"]
        return VastCode(key, f"{base.meaning} (sub-code)", base.usual_cause, base.fix)
    return VastCode(
        key,
        "Platform-specific code (not an IAB VAST code)",
        "Defined by the ad server, not the VAST spec.",
        "Look the code up in the platform's error-code reference.",
    )
