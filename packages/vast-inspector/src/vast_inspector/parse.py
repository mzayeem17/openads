"""Safe parsing of VAST 2.0–4.4 and VMAP 1.0.x documents into the data model.

Responses are untrusted: defusedxml refuses entities and DTDs, and callers cap the size.
Namespaces are ignored (VAST 4 uses a default namespace, VMAP a `vmap:` prefix).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET  # only for the Element type; parsing goes through defusedxml

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

from vast_inspector.models import (
    Ad,
    AdBreak,
    Creative,
    InteractiveFile,
    MediaFile,
    Mezzanine,
    Tracking,
    UniversalAdId,
    VastDoc,
    Verification,
    VmapDoc,
)

_DECLARATION = re.compile(r"^\s*\ufeff?\s*<\?xml\b[^>]*\?>")
_DURATION = re.compile(r"^(\d{1,2}):([0-5]\d):([0-5]\d)(?:\.(\d{1,3}))?$")


class ParseError(ValueError):
    """The document is not well-formed XML, or not VAST / VMAP."""


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag.split(":")[-1]


def kids(el: ET.Element | None, name: str) -> list[ET.Element]:
    if el is None:
        return []
    return [c for c in el if isinstance(c.tag, str) and local(c.tag) == name]


def kid(el: ET.Element | None, name: str) -> ET.Element | None:
    found = kids(el, name)
    return found[0] if found else None


def text(el: ET.Element | None) -> str | None:
    if el is None:
        return None
    value = "".join(el.itertext()).strip()
    return value


def attr(el: ET.Element | None, name: str) -> str | None:
    if el is None:
        return None
    for key, value in el.attrib.items():
        if local(key) == name:
            return value.strip()
    return None


def int_attr(el: ET.Element | None, name: str) -> int | None:
    raw = attr(el, name)
    if raw is None or raw == "":
        return None
    try:
        return int(float(raw))
    except ValueError:
        return None


def bool_attr(el: ET.Element | None, name: str) -> bool | None:
    raw = attr(el, name)
    if raw is None:
        return None
    return raw.lower() in ("true", "1")


def parse_duration(raw: str | None) -> float | None:
    """HH:MM:SS or HH:MM:SS.mmm → seconds; None when the format is wrong."""
    if raw is None:
        return None
    m = _DURATION.match(raw.strip())
    if not m:
        return None
    h, mi, s, ms = m.groups()
    return int(h) * 3600 + int(mi) * 60 + int(s) + (int(ms.ljust(3, "0")) / 1000 if ms else 0.0)


def parse_xml(data: str | bytes) -> ET.Element:
    if isinstance(data, str):  # text is already decoded, so an encoding declared for the original file is wrong now
        data = _DECLARATION.sub("", data).encode("utf-8")
    data = data.strip()
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    if not data:
        raise ParseError("Empty response: no XML at all.")
    head = data[:200].lstrip().lower()
    if head.startswith((b"<!doctype html", b"<html")):
        raise ParseError("Got an HTML page, not VAST XML (a login, consent, block or error page).")
    if head.startswith((b"{", b"[")):
        raise ParseError("Got JSON, not VAST XML (an API error, or an OpenRTB / JSON ad endpoint).")
    try:
        root: ET.Element = SafeET.fromstring(data, forbid_dtd=True)
    except DefusedXmlException as exc:
        raise ParseError(f"Refused unsafe XML ({type(exc).__name__}).") from exc
    except ET.ParseError as exc:
        raise ParseError(f"Not well-formed XML: {exc}.") from exc
    return root


def parse_document(data: str | bytes) -> VastDoc | VmapDoc:
    root = parse_xml(data)
    name = local(root.tag)
    if name == "VAST":
        return parse_vast_element(root)
    if name == "VMAP":
        return parse_vmap_element(root)
    raise ParseError(f"Root element is <{name}>, not <VAST> or <VMAP>.")


# --------------------------------------------------------------------- VAST


def parse_vast_element(root: ET.Element) -> VastDoc:
    doc = VastDoc(version=attr(root, "version"))
    doc.errors = [text(e) or "" for e in kids(root, "Error")]
    for ad_el in kids(root, "Ad"):
        ad = _parse_ad(ad_el)
        if ad is not None:
            doc.ads.append(ad)
    return doc


def _parse_ad(ad_el: ET.Element) -> Ad | None:
    inline, wrapper = kid(ad_el, "InLine"), kid(ad_el, "Wrapper")
    body = inline if inline is not None else wrapper
    if body is None:
        return None
    ad = Ad(
        kind="inline" if inline is not None else "wrapper",
        id=attr(ad_el, "id"),
        sequence=int_attr(ad_el, "sequence"),
        ad_type=attr(ad_el, "adType"),
        ad_system=text(kid(body, "AdSystem")),
        impressions=[text(i) or "" for i in kids(body, "Impression")],
        errors=[text(e) or "" for e in kids(body, "Error")],
    )
    if inline is not None:
        ad.ad_title = text(kid(body, "AdTitle"))
        ad.ad_serving_id = text(kid(body, "AdServingId"))
        ad.advertiser = text(kid(body, "Advertiser"))
        ad.categories = [text(c) or "" for c in kids(body, "Category")]
    else:
        ad.wrapper_url = text(kid(body, "VASTAdTagURI"))
        ad.follow_additional_wrappers = bool_attr(body, "followAdditionalWrappers")
        ad.allow_multiple_ads = bool_attr(body, "allowMultipleAds")
        ad.fallback_on_no_ad = bool_attr(body, "fallbackOnNoAd")
        ad.blocked_categories = [text(c) or "" for c in kids(body, "BlockedAdCategories")]

    ad.verifications = [_verification(v) for v in kids(kid(body, "AdVerifications"), "Verification")]

    extensions = kids(kid(body, "Extensions"), "Extension")
    ad.extension_types = [attr(x, "type") or "" for x in extensions]
    for x in extensions:
        xtype = (attr(x, "type") or "").lower()
        if xtype == "adverifications":
            ad.verifications += [_verification(v) for v in kids(kid(x, "AdVerifications"), "Verification")]

    for c_el in kids(kid(body, "Creatives"), "Creative"):
        ad.creatives += _parse_creative(c_el)

    # 2.0 / 3.x addendum extensions apply to the first linear creative.
    first_linear = ad.linear
    for x in extensions:
        xtype = (attr(x, "type") or "").lower()
        if first_linear is None:
            break
        if xtype == "universaladid":
            first_linear.universal_ad_ids += _uaids(x)
        elif xtype == "mezzanine":
            first_linear.mezzanines += [_mezzanine(m, via_extension=True) for m in kids(x, "Mezzanine")]
    return ad


def _verification(v: ET.Element) -> Verification:
    js = kid(v, "JavaScriptResource")
    exe = kid(v, "ExecutableResource")
    res = js if js is not None else exe
    return Verification(
        vendor=attr(v, "vendor"),
        url=text(res),
        api_framework=attr(res, "apiFramework"),
    )


def _uaids(parent: ET.Element) -> list[UniversalAdId]:
    out: list[UniversalAdId] = []
    for u in kids(parent, "UniversalAdId"):
        value = attr(u, "idValue") or text(u) or ""
        out.append(UniversalAdId(registry=attr(u, "idRegistry"), value=value))
    return out


def _mezzanine(m: ET.Element, via_extension: bool = False) -> Mezzanine:
    return Mezzanine(
        url=text(m) or "",
        delivery=attr(m, "delivery"),
        type=attr(m, "type"),
        width=int_attr(m, "width"),
        height=int_attr(m, "height"),
        codec=attr(m, "codec"),
        via_extension=via_extension,
    )


def _tracking(parent: ET.Element | None) -> list[Tracking]:
    return [
        Tracking(event=attr(t, "event") or "", url=text(t) or "", offset=attr(t, "offset"))
        for t in kids(kid(parent, "TrackingEvents"), "Tracking")
    ]


def _media_files(parent: ET.Element | None) -> list[MediaFile]:
    return [
        MediaFile(
            url=text(m) or "",
            delivery=attr(m, "delivery"),
            type=attr(m, "type"),
            width=int_attr(m, "width"),
            height=int_attr(m, "height"),
            bitrate=int_attr(m, "bitrate"),
            min_bitrate=int_attr(m, "minBitrate"),
            max_bitrate=int_attr(m, "maxBitrate"),
            codec=attr(m, "codec"),
            api_framework=attr(m, "apiFramework"),
            file_size=int_attr(m, "fileSize"),
            media_type=attr(m, "mediaType"),
        )
        for m in kids(parent, "MediaFile")
    ]


def _resources(el: ET.Element) -> list[str]:
    out: list[str] = []
    for name in ("StaticResource", "IFrameResource", "HTMLResource"):
        out += [f"{name}:{text(r) or ''}" for r in kids(el, name)]
    return out


def _parse_creative(c_el: ET.Element) -> list[Creative]:
    base = {
        "id": attr(c_el, "id"),
        "ad_id": attr(c_el, "adId") or attr(c_el, "AdID"),
        "sequence": int_attr(c_el, "sequence"),
    }
    uaids = _uaids(c_el)
    for x in kids(kid(c_el, "CreativeExtensions"), "CreativeExtension"):
        if (attr(x, "type") or "").lower() == "universaladid":
            uaids += _uaids(x)
    ext_mezz = [
        _mezzanine(m, via_extension=True)
        for x in kids(kid(c_el, "CreativeExtensions"), "CreativeExtension")
        if (attr(x, "type") or "").lower() == "mezzanine"
        for m in kids(x, "Mezzanine")
    ]

    out: list[Creative] = []
    linear = kid(c_el, "Linear")
    if linear is not None:
        files = kid(linear, "MediaFiles")
        duration = text(kid(linear, "Duration"))
        clicks = kid(linear, "VideoClicks")
        out.append(
            Creative(
                kind="linear",
                universal_ad_ids=list(uaids),
                duration_raw=duration,
                duration_s=parse_duration(duration),
                skipoffset=attr(linear, "skipoffset"),
                media_files=_media_files(files),
                mezzanines=[_mezzanine(m) for m in kids(files, "Mezzanine")] + ext_mezz,
                interactive_files=[
                    InteractiveFile(
                        url=text(i) or "",
                        type=attr(i, "type"),
                        api_framework=attr(i, "apiFramework"),
                    )
                    for i in kids(files, "InteractiveCreativeFile")
                ],
                tracking=_tracking(linear),
                click_through=text(kid(clicks, "ClickThrough")),
                click_tracking=[text(t) or "" for t in kids(clicks, "ClickTracking")],
                icons=len(kids(kid(linear, "Icons"), "Icon")),
                **base,
            )
        )
    nonlinear_ads = kid(c_el, "NonLinearAds")
    if nonlinear_ads is not None:
        shared_tracking = _tracking(nonlinear_ads)
        for nl in kids(nonlinear_ads, "NonLinear"):
            duration = attr(nl, "minSuggestedDuration") or text(kid(nl, "Duration"))
            out.append(
                Creative(
                    kind="nonlinear",
                    universal_ad_ids=list(uaids),
                    duration_raw=duration,
                    duration_s=parse_duration(duration),
                    media_files=_media_files(kid(nl, "MediaFiles")),
                    tracking=shared_tracking + _tracking(nl),
                    click_through=text(kid(nl, "NonLinearClickThrough")),
                    click_tracking=[text(t) or "" for t in kids(nl, "NonLinearClickTracking")],
                    width=int_attr(nl, "width"),
                    height=int_attr(nl, "height"),
                    resources=_resources(nl),
                    **base,
                )
            )
    for comp in kids(kid(c_el, "CompanionAds"), "Companion"):
        out.append(
            Creative(
                kind="companion",
                universal_ad_ids=list(uaids),
                tracking=_tracking(comp),
                click_through=text(kid(comp, "CompanionClickThrough")),
                width=int_attr(comp, "width"),
                height=int_attr(comp, "height"),
                resources=_resources(comp),
                **base,
            )
        )
    return out


# --------------------------------------------------------------------- VMAP


def parse_vmap_element(root: ET.Element) -> VmapDoc:
    doc = VmapDoc(version=attr(root, "version"))
    for b in kids(root, "AdBreak"):
        brk = AdBreak(
            id=attr(b, "breakId"),
            time_offset=attr(b, "timeOffset"),
            break_type=attr(b, "breakType"),
        )
        src = kid(b, "AdSource")
        if src is not None:
            brk.allow_multiple_ads = bool_attr(src, "allowMultipleAds")
            brk.follow_redirects = bool_attr(src, "followRedirects")
            data, tag, custom = (
                kid(src, "VASTAdData"),
                kid(src, "AdTagURI"),
                kid(src, "CustomAdData"),
            )
            if data is not None:
                inner = kid(data, "VAST")
                brk.source = "vast"
                brk.vast = parse_vast_element(inner) if inner is not None else VastDoc(version=None)
            elif tag is not None:
                brk.source = "tag"
                brk.tag_url = text(tag)
            elif custom is not None:
                brk.source = "custom"
        doc.breaks.append(brk)
    return doc
