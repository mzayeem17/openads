"""VAST error codes 100–902: what each means, the usual cause, and the fix.

Codes and their official meanings come from VAST 4.3 §2.3.6.3 (unchanged in 4.4). The "cause"
and "fix" text is practical ad-ops guidance written for this tool.
"""

from __future__ import annotations

from typing import TypedDict


class ErrorInfo(TypedDict):
    code: int
    meaning: str
    cause: str
    fix: str
    since: str


def _e(code: int, meaning: str, cause: str, fix: str, since: str = "3.0") -> ErrorInfo:
    return {"code": code, "meaning": meaning, "cause": cause, "fix": fix, "since": since}


ERRORS: dict[int, ErrorInfo] = {
    e["code"]: e
    for e in [
        _e(
            100,
            "XML parsing error.",
            "The response is not well-formed XML: HTML error page, truncated body, unescaped & in a URL, or JSON returned instead of VAST.",
            "Fetch the tag yourself and validate the XML. Wrap URLs in CDATA. Check the endpoint returns XML with a 200 even when it has no ad.",
        ),
        _e(
            101,
            "VAST schema validation error.",
            "Well-formed XML that breaks the VAST structure: missing required elements (AdSystem, Impression, Duration, MediaFiles) or elements in the wrong place.",
            "Run the inspector on the response; fix the elements it lists under 'errors'.",
        ),
        _e(
            102,
            "VAST version of response not supported.",
            "The player cannot handle the response's VAST version (often 4.x sent to an old 2.0/3.0 player), or the version attribute is missing or invalid.",
            "Match the version to the player. Ask the demand partner for the version the player supports (many CTV SSAI vendors still prefer 3.0 or 4.x only).",
        ),
        _e(
            200,
            "Trafficking error: the player received an ad type it did not expect or cannot play.",
            "Wrong format trafficked into the slot: nonlinear or display ad in a linear video slot, audio in video, or VPAID where only MP4 is allowed.",
            "Check the line item / demand tag format and creative type against the placement. Restrict demand to the media types the player supports.",
        ),
        _e(
            201,
            "Player expected a different linearity.",
            "A NonLinear (overlay) creative was returned for a linear break, or the reverse.",
            "Fix the creative type or the request's linearity parameter.",
        ),
        _e(
            202,
            "Player expected a different duration.",
            "Ad longer than the break or than the max duration in the request (e.g. a 30 s ad into a 15 s slot).",
            "Pass max duration in the request and make sure the demand honours it; check Duration in the VAST.",
        ),
        _e(
            203,
            "Player expected a different size.",
            "Media file or nonlinear creative size does not fit the player.",
            "Supply renditions that match the player (16:9 for CTV) or let the player scale (maintainAspectRatio).",
        ),
        _e(
            204,
            "Ad category was required but not provided.",
            "The publisher requires an ad <Category> (for competitive separation or brand safety) and the response has none.",
            "Ask the buyer / ad server to include <Category authority=…> in the InLine.",
            "4.1",
        ),
        _e(
            205,
            "InLine category violates the wrapper's BlockedAdCategories.",
            "A wrapper blocked a category and the final ad carries it.",
            "Align category blocks between the SSP and the buyer, or block the advertiser upstream.",
            "4.1",
        ),
        _e(
            206,
            "Ad break shortened; the ad was not served.",
            "The break got shorter at run time (live event, content resumed) and this ad no longer fit.",
            "Usually benign. If frequent, request shorter ads or fewer ads per break.",
            "4.1",
        ),
        _e(
            300,
            "General wrapper error.",
            "Something went wrong following a wrapper that has no more specific code.",
            "Inspect the chain hop by hop; look for the hop that failed.",
        ),
        _e(
            301,
            "Timeout of the VAST URI in a wrapper (or a later wrapper).",
            "A downstream ad server answered too slowly or not at all; long chains add up and blow the player's timeout.",
            "Find the slow hop in the chain timings. Ask that partner to speed up, cut wrapper depth, or raise the timeout if the player allows.",
        ),
        _e(
            302,
            "Wrapper limit reached: too many wrappers with no InLine.",
            "Daisy-chained resellers (more than ~5 wrappers) or a wrapper loop back to an earlier URL.",
            "Remove resellers from the path; buy closer to the source. Fix loops (a tag pointing at itself or back up the chain).",
        ),
        _e(
            303,
            "No VAST response after one or more wrappers.",
            "The final ad server returned an empty <VAST> (no fill) after the player followed wrappers. Very common: it is no-fill, not a broken tag.",
            "Treat as no-fill from the last hop. Check targeting, floors, device IDs and macros on that hop (missing IFA / IP / UA often causes no-bid on CTV). Use fallbackOnNoAd where supported.",
        ),
        _e(
            304,
            "InLine ad failed to display within the time limit.",
            "Media took too long to load (huge file, slow CDN) or an interactive unit never started.",
            "Supply smaller / closer renditions, use a fast CDN, avoid VPAID.",
        ),
        _e(
            400,
            "General linear error: the player cannot display the linear ad.",
            "Generic playback failure.",
            "Test the media files directly; check MIME types and codecs.",
        ),
        _e(
            401,
            "File not found: the MediaFile URI cannot be reached.",
            "Broken or expired creative URL, 404 on the CDN, geo-blocked or signed URL expired.",
            "Request the media file URL; replace dead creatives; avoid short-lived signed URLs.",
        ),
        _e(
            402,
            "Timeout of the MediaFile URI.",
            "Slow CDN or very large file.",
            "Host on a fast CDN; offer lower-bitrate renditions.",
        ),
        _e(
            403,
            "No supported MediaFile found.",
            "None of the MediaFiles match the player: VPAID/JS only on CTV, wrong MIME type, unsupported codec, or HLS-only for a player that wants MP4.",
            "Include a progressive video/mp4 (H.264/AAC) rendition. For CTV/SSAI, never rely on VPAID.",
        ),
        _e(
            405,
            "Problem displaying the MediaFile (supported type but it would not play).",
            "Codec or container does not match the MIME type, corrupt file, unsupported profile/level.",
            "Re-encode to H.264 High/Main + AAC in MP4; make sure the type attribute is correct.",
        ),
        _e(
            406,
            "Mezzanine was required but not provided.",
            "SSAI vendor needs a high-quality mezzanine file to transcode and the VAST has none.",
            "Add <Mezzanine> (VAST 4.x) or the Mezzanine extension (2.0/3.x, per the 2024 CTV addendum).",
            "4.0",
        ),
        _e(
            407,
            "Mezzanine is downloading for the first time; the ad is not served yet.",
            "SSAI has not transcoded this creative yet. Expected on the first few requests for a new creative.",
            "Benign at launch. If it persists, check the mezzanine URL is reachable and the UniversalAdId is stable.",
            "4.0",
        ),
        _e(
            408,
            "Conditional ad rejected (deprecated).",
            "Legacy conditionalAd handling.",
            "Remove conditionalAd; it is deprecated.",
            "4.0",
        ),
        _e(
            409,
            "Interactive unit (InteractiveCreativeFile) was not executed.",
            "The player does not support the interactive API (e.g. SIMID on a CTV app) and skipped it.",
            "Make sure a plain linear MediaFile is present so the ad can still play.",
            "4.1",
        ),
        _e(
            410,
            "Verification unit was not executed.",
            "The player could not run the OM / verification script (no OM SDK, CTV without JS).",
            "Expected on many CTV devices. Make sure the buyer does not require verification for CTV.",
            "4.1",
        ),
        _e(
            411,
            "Mezzanine provided but did not meet the required spec.",
            "Mezzanine resolution, bitrate or codec below the SSAI vendor's requirement.",
            "Supply a 1080p+ high-bitrate mezzanine (ProRes / high-bitrate H.264).",
            "4.1",
        ),
        _e(
            500,
            "General NonLinearAds error.",
            "Overlay / nonlinear creative failed.",
            "Check the NonLinear resources and sizes.",
        ),
        _e(
            501,
            "NonLinear creative dimensions do not fit the display area.",
            "Overlay larger than the player area.",
            "Supply smaller overlay sizes.",
        ),
        _e(
            502,
            "Unable to fetch the NonLinear resource.",
            "Broken resource URL.",
            "Fix or replace the resource URL.",
        ),
        _e(
            503,
            "No NonLinear resource with a supported type.",
            "Resource type unsupported by the player.",
            "Use StaticResource images the player supports.",
        ),
        _e(
            600,
            "General CompanionAds error.",
            "Companion failed.",
            "Check companion resources and sizes.",
        ),
        _e(
            601,
            "Companion does not fit the companion area.",
            "Wrong companion size.",
            "Supply companions in the sizes the page offers.",
        ),
        _e(
            602,
            "Unable to display a required companion.",
            "CompanionAds required='all'/'any' but the page cannot show them.",
            "Relax the required attribute or add companion slots.",
        ),
        _e(
            603,
            "Unable to fetch the companion resource.",
            "Broken companion URL.",
            "Fix or replace the companion URL.",
        ),
        _e(
            604,
            "No companion resource with a supported type.",
            "Unsupported companion resource type.",
            "Use a resource type the page supports.",
        ),
        _e(
            900,
            "Undefined error.",
            "The player hit an error with no specific code (the minimum a player must send).",
            "Look at the player logs; reproduce with the inspector and a device profile.",
        ),
        _e(
            901,
            "General VPAID error.",
            "VPAID failed: blocked JS, timeout, or the device/SSAI cannot run VPAID at all (all CTV and SSAI).",
            "Do not serve VPAID to CTV/SSAI. Ask for MP4 (and SIMID/OMID for interactivity/measurement).",
        ),
        _e(
            902,
            "General InteractiveCreativeFile error.",
            "The interactive (e.g. SIMID) unit failed.",
            "Test the interactive file; keep a plain MP4 so the ad still plays.",
            "4.1",
        ),
    ]
}

_FAMILY = {
    1: "XML / version problems (1xx)",
    2: "trafficking problems (2xx)",
    3: "wrapper / chain problems (3xx)",
    4: "linear media problems (4xx)",
    5: "nonlinear problems (5xx)",
    6: "companion problems (6xx)",
    9: "general / VPAID / interactive problems (9xx)",
}


def explain_error(code: int) -> dict[str, object]:
    """Verdict-first explanation of a VAST error code."""
    info = ERRORS.get(code)
    if info is not None:
        return {
            "verdict": f"VAST error {code}: {info['meaning']}",
            "code": code,
            "meaning": info["meaning"],
            "usual_cause": info["cause"],
            "fix": info["fix"],
            "since_vast": info["since"],
        }
    family = _FAMILY.get(code // 100)
    if family and 100 <= code <= 999:
        near = sorted(c for c in ERRORS if c // 100 == code // 100)
        return {
            "verdict": f"VAST error {code} is not a defined code; it falls in the {family} family.",
            "code": code,
            "defined_codes_in_family": near,
            "assumption": "Vendors sometimes use undefined codes; check the vendor's docs.",
        }
    return {
        "verdict": f"{code} is not a VAST error code (VAST uses 100–999; 100–902 are defined).",
        "code": code,
    }
