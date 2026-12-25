"""Version-aware VAST validation (2.0–4.4), written from the IAB spec text.

Severity convention:
- error: a player will most likely reject the ad (the finding carries the VAST error code)
- warning: breaks the spec or is a real risk, but many players tolerate it
- info: advice, or something worth knowing
"""

from __future__ import annotations

import re
from collections import Counter

from vast_inspector.models import Ad, Creative, Finding, MediaFile, VastDoc

SUPPORTED_VERSIONS = ("2.0", "3.0", "4.0", "4.1", "4.2", "4.3", "4.4")

VIDEO_MIME = {
    "video/mp4",
    "video/webm",
    "video/ogg",
    "video/3gpp",
    "video/quicktime",
    "video/mpeg",
    "video/mp2t",
    "application/x-mpegurl",
    "application/vnd.apple.mpegurl",
    "application/dash+xml",
}
AUDIO_MIME = {"audio/mpeg", "audio/mp4", "audio/aac", "audio/ogg", "audio/wav", "audio/x-wav"}
FLASH_MIME = {"application/x-shockwave-flash", "video/x-flv"}
JS_MIME = {"application/javascript", "text/javascript", "application/x-javascript"}

LINEAR_EVENTS = {
    "creativeView",
    "start",
    "firstQuartile",
    "midpoint",
    "thirdQuartile",
    "complete",
    "mute",
    "unmute",
    "pause",
    "resume",
    "rewind",
    "skip",
    "playerExpand",
    "playerCollapse",
    "progress",
    "closeLinear",
    "loaded",
    "fullscreen",
    "exitFullscreen",
    "expand",
    "collapse",
    "acceptInvitationLinear",
    "timeSpentViewing",
    "otherAdInteraction",
    "interactiveStart",
    "notUsed",
    "acceptInvitation",
    "adExpand",
    "adCollapse",
    "minimize",
    "close",
    "overlayViewDuration",
    "impression",
}

_SKIP = re.compile(r"^(\d{1,2}:[0-5]\d:[0-5]\d(\.\d{1,3})?|(100(\.0+)?|\d{1,2}(\.\d+)?)%)$")


def vnum(version: str | None) -> tuple[int, int]:
    if not version:
        return (0, 0)
    m = re.match(r"^\s*(\d+)(?:\.(\d+))?", version)
    if not m:
        return (0, 0)
    return (int(m.group(1)), int(m.group(2) or 0))


def is_http_url(url: str | None) -> bool:
    return bool(url) and re.match(r"^https?://\S+$", (url or "").strip(), re.I) is not None


def mime(mf: MediaFile) -> str:
    return (mf.type or "").split(";")[0].strip().lower()  # without parameters such as codecs="…"


def is_vpaid(mf: MediaFile) -> bool:
    return (mf.api_framework or "").upper().startswith("VPAID") or mime(mf) in JS_MIME


def validate_vast(doc: VastDoc, where: str = "") -> list[Finding]:
    out: list[Finding] = []
    v = vnum(doc.version)
    if doc.version is None:
        out.append(
            Finding(
                severity="warning",
                code="missing-version",
                where=where + "VAST",
                message="<VAST> has no version attribute; players may reject it.",
                fix='Add version="4.2" (or whatever the ad server really produces).',
                vast_error=102,
            )
        )
    elif doc.version.strip() not in SUPPORTED_VERSIONS:
        out.append(
            Finding(
                severity="error" if v < (2, 0) or v > (4, 4) else "warning",
                code="unsupported-version",
                where=where + "VAST",
                message=f'VAST version "{doc.version}" is not one of {", ".join(SUPPORTED_VERSIONS)}.',
                fix="Use a released VAST version.",
                vast_error=102,
            )
        )

    for i, ad in enumerate(doc.ads):
        out += validate_ad(ad, v, f"{where}Ad[{i + 1}]")
    out += _pod_rules(doc, where)
    return out


def validate_ad(ad: Ad, v: tuple[int, int], where: str) -> list[Finding]:
    out: list[Finding] = []

    def f(
        sev: str,
        code: str,
        msg: str,
        fix: str | None = None,
        err: int | None = None,
        at: str | None = None,
    ) -> None:
        out.append(
            Finding(
                severity=sev,
                code=code,
                message=msg,
                fix=fix,
                vast_error=err,
                where=at or where,
            )
        )

    if not ad.ad_system:
        f(
            "warning" if ad.kind == "wrapper" else "error",
            "missing-adsystem",
            "<AdSystem> is missing (required).",
            "Add <AdSystem> with the ad server name.",
            101,
        )

    if ad.kind == "wrapper":
        if not ad.wrapper_url:
            f(
                "error",
                "missing-vastadtaguri",
                "Wrapper has no <VASTAdTagURI>; the chain dead-ends.",
                "Put the next tag URL in <VASTAdTagURI> (CDATA).",
                300,
            )
        elif not is_http_url(ad.wrapper_url):
            f(
                "error",
                "bad-vastadtaguri",
                f"<VASTAdTagURI> is not an absolute http(s) URL: {ad.wrapper_url[:120]!r}",
                "Use an absolute https:// URL.",
                300,
            )
        if not [i for i in ad.impressions if i]:
            f(
                "warning",
                "wrapper-no-impression",
                "Wrapper has no <Impression>; this hop cannot count the impression.",
                "Add the wrapper's impression pixel (required by the spec).",
            )
        return out

    if not ad.ad_title:
        f(
            "warning",
            "missing-adtitle",
            "<AdTitle> is missing (required in InLine).",
            "Add <AdTitle>.",
            101,
        )
    if not ad.impressions:
        f(
            "error",
            "missing-impression",
            "InLine has no <Impression>: nothing can count or bill this ad.",
            "Add at least one <Impression> URL.",
            101,
        )
    elif not [i for i in ad.impressions if i]:
        f(
            "error",
            "empty-impression",
            "Every <Impression> is empty.",
            "Put the pixel URL inside <Impression>.",
            101,
        )
    if v >= (4, 1) and not ad.ad_serving_id:
        f(
            "warning",
            "missing-adservingid",
            "<AdServingId> is missing (required in InLine since VAST 4.1).",
            "Add a unique AdServingId so ads can be traced across systems.",
        )
    if ad.ad_serving_id and v < (4, 1):
        f(
            "info",
            "newer-element",
            f"<AdServingId> is a VAST 4.1 element in a VAST {v[0]}.{v[1]} response.",
        )
    if not ad.creatives:
        f(
            "error",
            "no-creatives",
            "InLine has no <Creative>: there is nothing to play.",
            "Add a <Creatives> block with a Linear creative.",
            101,
        )

    for j, c in enumerate(ad.creatives):
        out += _creative_rules(c, v, f"{where}/Creative[{j + 1}]")
    return out


def _creative_rules(c: Creative, v: tuple[int, int], where: str) -> list[Finding]:
    out: list[Finding] = []

    def f(sev: str, code: str, msg: str, fix: str | None = None, err: int | None = None) -> None:
        out.append(Finding(severity=sev, code=code, message=msg, fix=fix, vast_error=err, where=where))

    if v >= (4, 0) and not c.universal_ad_ids and c.kind == "linear":
        f(
            "warning",
            "missing-universaladid",
            "No <UniversalAdId> (required in VAST 4.x). SSAI vendors key their transcode cache on it.",
            'Add <UniversalAdId idRegistry="ad-id.org">…</UniversalAdId>, or "unknown" if unregistered.',
        )

    if c.kind == "nonlinear":
        if not c.resources and not c.media_files:
            f(
                "warning",
                "nonlinear-no-resource",
                "NonLinear has no resource or media file.",
                None,
                502,
            )
        if c.media_files and v < (4, 4):
            f("info", "newer-element", "<MediaFiles> under <NonLinear> is a VAST 4.4 feature.")
        return out
    if c.kind == "companion":
        if not c.resources:
            f(
                "warning",
                "companion-no-resource",
                "Companion has no Static/IFrame/HTML resource.",
                None,
                603,
            )
        return out

    # Linear
    if c.duration_raw is None:
        f(
            "error",
            "missing-duration",
            "Linear creative has no <Duration>.",
            "Add <Duration>HH:MM:SS</Duration>.",
            101,
        )
    elif c.duration_s is None:
        f(
            "error",
            "bad-duration",
            f"<Duration> {c.duration_raw!r} is not HH:MM:SS or HH:MM:SS.mmm.",
            "Use the HH:MM:SS(.mmm) format, e.g. 00:00:30.",
            101,
        )
    elif c.duration_s <= 0:
        f("error", "zero-duration", "<Duration> is zero.", "Set the real ad length.", 202)

    if c.skipoffset and not _SKIP.match(c.skipoffset):
        f("warning", "bad-skipoffset", f"skipoffset {c.skipoffset!r} is not HH:MM:SS(.mmm) or n%.")

    if not c.media_files:
        f(
            "error",
            "no-media-files",
            "Linear creative has no <MediaFile>: nothing the player can play.",
            "Add at least one progressive video/mp4 MediaFile.",
            403,
        )
    for k, mf in enumerate(c.media_files):
        out += _media_rules(mf, v, f"{where}/MediaFile[{k + 1}]")
    if c.media_files and all(is_vpaid(m) for m in c.media_files):
        f(
            "warning",
            "vpaid-only",
            "Every MediaFile is VPAID / JavaScript; players without VPAID (all CTV, SSAI, most apps) cannot play it.",
            "Add a plain video/mp4 rendition.",
            403,
        )

    if c.mezzanines and v < (4, 0) and not all(m.via_extension for m in c.mezzanines):
        f(
            "info",
            "newer-element",
            "<Mezzanine> is a VAST 4.0 element; in 2.0/3.x use the Mezzanine extension.",
        )
    if c.interactive_files and v < (4, 0):
        f("info", "newer-element", "<InteractiveCreativeFile> is a VAST 4.0 element.")

    for t in c.tracking:
        if t.event and t.event not in LINEAR_EVENTS:
            f("info", "unknown-event", f'Unknown tracking event "{t.event}".')
        if t.event == "progress" and not t.offset:
            f(
                "warning",
                "progress-no-offset",
                "progress tracking event without an offset attribute.",
            )
        if not t.url:
            f("warning", "empty-tracker", f'Tracking event "{t.event}" has an empty URL.')
    if c.click_through and not is_http_url(c.click_through):
        f(
            "info",
            "bad-clickthrough",
            f"ClickThrough is not an absolute http(s) URL: {c.click_through[:80]!r}",
        )
    return out


def _media_rules(mf: MediaFile, v: tuple[int, int], where: str) -> list[Finding]:
    out: list[Finding] = []

    def f(sev: str, code: str, msg: str, fix: str | None = None, err: int | None = None) -> None:
        out.append(Finding(severity=sev, code=code, message=msg, fix=fix, vast_error=err, where=where))

    if not mf.url:
        f(
            "error",
            "empty-mediafile",
            "MediaFile URL is empty.",
            "Put the media URL inside <MediaFile>.",
            401,
        )
    elif mf.url.startswith("//"):
        f(
            "warning",
            "protocol-relative-media",
            "MediaFile URL is protocol-relative (//…); CTV players need a scheme.",
            "Use https://.",
            401,
        )
    elif not is_http_url(mf.url):
        f("error", "bad-mediafile-url", f"MediaFile URL is not http(s): {mf.url[:80]!r}", None, 401)
    m = mime(mf)
    if not m:
        f(
            "warning",
            "missing-mime",
            "MediaFile has no type (MIME) attribute.",
            'Add type="video/mp4".',
            403,
        )
    elif m in FLASH_MIME:
        f(
            "error",
            "flash-media",
            f"Flash media ({m}): no current player plays it (removed in VAST 4.1).",
            "Replace with video/mp4.",
            403,
        )
    elif m not in VIDEO_MIME | AUDIO_MIME | JS_MIME and not m.startswith(("video/", "audio/", "image/")):
        f("info", "unusual-mime", f"Unusual MediaFile type {m!r}.")
    if not mf.delivery:
        f(
            "warning",
            "missing-delivery",
            "MediaFile has no delivery attribute (required).",
            'Add delivery="progressive" (or "streaming" for HLS/DASH).',
        )
    elif mf.delivery not in ("progressive", "streaming"):
        f(
            "warning",
            "bad-delivery",
            f'delivery="{mf.delivery}" must be "progressive" or "streaming".',
        )
    if not is_vpaid(mf) and (mf.width is None or mf.height is None):
        f("warning", "missing-size", "MediaFile has no width/height (required).", None, 203)
    if is_vpaid(mf) and v >= (4, 1):
        f("info", "vpaid-deprecated", "VPAID is deprecated since VAST 4.1 (use SIMID + OMID).")
    return out


def _pod_rules(doc: VastDoc, where: str) -> list[Finding]:
    out: list[Finding] = []
    seqs = [a.sequence for a in doc.ads if a.sequence is not None]
    if not seqs:
        return out
    dupes = [s for s, n in Counter(seqs).items() if n > 1]
    if dupes:
        out.append(
            Finding(
                severity="warning",
                code="pod-duplicate-sequence",
                where=where + "VAST",
                message=f"Ad pod has duplicate sequence numbers: {sorted(dupes)}.",
                fix="Give each ad in the pod a unique sequence 1..n.",
            )
        )
    ordered = sorted(set(seqs))
    if ordered[0] != 1 or ordered != list(range(1, len(ordered) + 1)):
        out.append(
            Finding(
                severity="warning",
                code="pod-sequence-gap",
                where=where + "VAST",
                message=f"Ad pod sequence is {ordered}; expected 1..{len(ordered)} without gaps.",
                fix="Number pod ads 1, 2, 3 … in play order.",
            )
        )
    if len(seqs) < len(doc.ads):
        out.append(
            Finding(
                severity="info",
                code="pod-with-buffet",
                where=where + "VAST",
                message=f"{len(doc.ads) - len(seqs)} ad(s) have no sequence: they are stand-alone "
                "fallback ('buffet') ads, played only if pod ads fail.",
            )
        )
    return out
