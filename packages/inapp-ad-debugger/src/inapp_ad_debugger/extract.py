"""Pull the identity, privacy, app and bid fields out of one request, whatever shape the SDK used.

OpenRTB bid requests are read by the spec (OpenRTB 2.6). Everything else (query strings, form posts,
vendor JSON) is read by field name, using the names SDKs commonly use.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl

from inapp_ad_debugger.models import Bid, Exchange, Platform

UUID = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
ZERO_IFA = "00000000-0000-0000-0000-000000000000"
TC_STRING = re.compile(r"^C[A-Za-z0-9_-]{19,}(\.[A-Za-z0-9_-]+)*$")  # TCF v2: the first 6 bits are version 2
US_PRIVACY = re.compile(r"^1[YN-]{3}$", re.I)
MAX_DEPTH = 6

_ALIASES: dict[str, frozenset[str]] = {
    "ifa": frozenset(
        ["ifa", "idfa", "gaid", "rdid", "aaid", "advertisingid", "googleadvertisingid", "deviceifa", "googleaid"]
    ),
    "lmt": frozenset(["lmt", "islat", "limitadtracking", "lat", "limittracking", "limitedadtracking"]),
    "atts": frozenset(["atts", "attstatus", "trackingauthorizationstatus"]),
    "bundle": frozenset(
        ["bundle", "bundleid", "msid", "appbundle", "appbundleid", "packagename", "package", "pkg", "pkgname"]
    ),
    "store_url": frozenset(["storeurl", "appstoreurl"]),
    "gdpr": frozenset(["gdpr", "gdprapplies", "gdprapplicable"]),
    "consent": frozenset(
        ["gdprconsent", "consent", "tcstring", "consentstring", "iabconsent", "euconsent", "tcfstring"]
    ),
    "us_privacy": frozenset(["usprivacy", "usp", "ccpa", "iabusprivacy"]),
    "gpp": frozenset(["gpp", "gppstring"]),
    "gpp_sid": frozenset(["gppsid"]),
    "coppa": frozenset(["coppa", "tfcd", "tagforchilddirectedtreatment", "ischilddirected"]),
    "sdk_version": frozenset(["sdkversion", "sdkver", "sdkv", "sdkversionname"]),
    "app_version": frozenset(["appversion", "appver", "bundleversion"]),
    "os": frozenset(["os", "platform", "deviceos", "osname"]),
}
_KEY_TO_FIELD = {alias: name for name, aliases in _ALIASES.items() for alias in aliases}


@dataclass
class Raw:
    """Unmasked values from one request. Never serialised; reports carry `Signals` instead."""

    bundle: str | None = None
    store_url: str | None = None
    app_version: str | None = None
    platform: Platform | None = None
    ifa: str | None = None
    lmt: int | None = None
    atts: int | None = None
    gdpr: int | None = None
    consent: str | None = None
    us_privacy: str | None = None
    gpp: str | None = None
    gpp_sid: list[int] = field(default_factory=list)
    coppa: int | None = None
    sdk_version: str | None = None
    publisher_ids: list[str] = field(default_factory=list)
    schain: list[tuple[str, str]] = field(default_factory=list)
    openrtb: bool = False
    imps: int = 0
    formats: list[str] = field(default_factory=list)
    floor: float | None = None

    @property
    def ifa_state(self) -> str:
        if not self.ifa:
            return "missing"
        if self.ifa.strip("0-") == "":
            return "zeroed"
        return "present" if UUID.match(self.ifa) else "invalid"

    @property
    def has_real_ifa(self) -> bool:
        return self.ifa_state in ("present", "invalid")

    @property
    def consent_state(self) -> str:
        if not self.consent:
            return "missing"
        return "present" if TC_STRING.match(self.consent) else "malformed"

    @property
    def tracking_limited(self) -> bool:
        """The user or the OS said no to tracking, so an empty or zeroed ID is the right thing to send."""
        return self.lmt == 1 or self.atts in (0, 1, 2) or self.coppa == 1


def mask(ifa: str | None) -> str | None:
    if not ifa:
        return None
    return ifa if ifa.strip("0-") == "" or len(ifa) < 12 else f"{ifa[:4]}…{ifa[-4:]}"


def _norm(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())


def _flag(value: Any) -> int | None:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int | float):
        return int(value)
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("1", "true", "yes", "y"):
            return 1
        if v in ("0", "false", "no", "n"):
            return 0
        if v.isdigit():
            return int(v)
    return None


def _str(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, int | float) and not isinstance(value, bool):
        return str(value)
    return None


def _ints(value: Any) -> list[int]:
    if isinstance(value, str):
        value = [p for p in re.split(r"[,\s]+", value) if p]
    out: list[int] = []
    for v in value if isinstance(value, list) else []:
        try:
            out.append(int(v))
        except (TypeError, ValueError):
            continue
    return out


def _platform(value: Any) -> Platform | None:
    v = str(value or "").lower()
    if any(x in v for x in ("ios", "iphone", "ipad", "ipados", "cfnetwork", "darwin")):
        return "ios"
    if any(x in v for x in ("android", "okhttp", "dalvik")):
        return "android"
    return None


def parse_json(text: str | None) -> Any:
    if not text or text.lstrip()[:1] not in ("{", "["):
        return None
    try:
        return json.loads(text)
    except (json.JSONDecodeError, RecursionError):
        return None


def is_bid_request(doc: Any) -> bool:
    return (
        isinstance(doc, dict)
        and isinstance(doc.get("imp"), list)
        and bool(doc["imp"])
        and all(isinstance(i, dict) for i in doc["imp"])
        and any(isinstance(doc.get(k), dict) for k in ("app", "device", "site"))
    )


def _flatten(doc: Any, out: dict[str, Any], depth: int = 0) -> None:
    """First scalar (or list of scalars) seen for each normalised key, breadth first within each object."""
    if depth > MAX_DEPTH:
        return
    if isinstance(doc, dict):
        nested: list[Any] = []
        for k, v in doc.items():
            if isinstance(v, dict):
                nested.append(v)
            elif isinstance(v, list) and v and isinstance(v[0], dict):
                nested.extend(v[:5])
            else:
                out.setdefault(_norm(str(k)), v)
        for n in nested:
            _flatten(n, out, depth + 1)
    elif isinstance(doc, list):
        for item in doc[:5]:
            _flatten(item, out, depth + 1)


def _apply(raw: Raw, values: dict[str, Any]) -> None:
    """Fill the fields that are still empty from a {normalised key: value} map."""
    for key, value in values.items():
        name = _KEY_TO_FIELD.get(key)
        if name is None:
            if key == "js" and isinstance(value, str) and "sdk" in value.lower() and not raw.sdk_version:
                raw.sdk_version = value  # Google Mobile Ads puts its SDK build in `js`
            continue
        if name in ("lmt", "gdpr", "coppa"):
            if getattr(raw, name) is None:
                setattr(raw, name, _flag(value))
        elif name == "atts":
            if raw.atts is None and (n := _flag(value)) is not None and 0 <= n <= 3:
                raw.atts = n
        elif name == "gpp_sid":
            raw.gpp_sid = raw.gpp_sid or _ints(value)
        elif name == "os":
            raw.platform = raw.platform or _platform(value)
        elif name == "consent":
            # "consent" is also used for booleans and objects; only a long string can be a TC string.
            if raw.consent is None and isinstance(value, str) and len(value.strip()) >= 10:
                raw.consent = value.strip()
        elif getattr(raw, name) is None:
            setattr(raw, name, _str(value))


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _openrtb(raw: Raw, doc: dict[str, Any]) -> None:
    app, device, user, regs, source = (_dict(doc.get(k)) for k in ("app", "device", "user", "regs", "source"))
    raw.openrtb = True
    raw.bundle = _str(app.get("bundle"))
    raw.store_url = _str(app.get("storeurl"))
    raw.app_version = _str(app.get("ver"))
    if pub := _str(_dict(app.get("publisher")).get("id")):
        raw.publisher_ids.append(pub)
    raw.ifa = _str(device.get("ifa"))
    raw.lmt = _flag(device.get("lmt"))
    atts = _flag(_dict(device.get("ext")).get("atts"))
    raw.atts = atts if atts is not None and 0 <= atts <= 3 else None
    raw.platform = _platform(device.get("os")) or _platform(device.get("ua"))
    # OpenRTB 2.6 promoted these out of ext; both places are still in use.
    raw.gdpr = _flag(regs.get("gdpr")) if regs.get("gdpr") is not None else _flag(_dict(regs.get("ext")).get("gdpr"))
    raw.consent = _str(user.get("consent")) or _str(_dict(user.get("ext")).get("consent"))
    raw.us_privacy = _str(regs.get("us_privacy")) or _str(_dict(regs.get("ext")).get("us_privacy"))
    raw.gpp = _str(regs.get("gpp")) or _str(_dict(regs.get("ext")).get("gpp"))
    raw.gpp_sid = _ints(regs.get("gpp_sid")) or _ints(_dict(regs.get("ext")).get("gpp_sid"))
    raw.coppa = _flag(regs.get("coppa"))
    chain = _dict(source.get("schain")) or _dict(_dict(source.get("ext")).get("schain"))
    for node in _list(chain.get("nodes")):
        if isinstance(node, dict) and _str(node.get("asi")) and _str(node.get("sid")):
            raw.schain.append((str(node["asi"]).lower(), str(node["sid"])))
    raw.imps = len(doc["imp"])
    floors: list[float] = []
    for imp in doc["imp"]:
        for fmt in ("banner", "video", "native", "audio"):
            if isinstance(imp.get(fmt), dict) and fmt not in raw.formats:
                raw.formats.append(fmt)
        if imp.get("instl") == 1 and "interstitial" not in raw.formats:
            raw.formats.append("interstitial")
        if imp.get("rwdd") == 1 and "rewarded" not in raw.formats:
            raw.formats.append("rewarded")
        if isinstance(imp.get("bidfloor"), int | float) and imp["bidfloor"] > 0:
            floors.append(float(imp["bidfloor"]))
    raw.floor = min(floors) if floors else None


def extract(ex: Exchange) -> Raw:
    raw = Raw()
    doc = parse_json(ex.request_body)
    if is_bid_request(doc):
        _openrtb(raw, doc)
    values: dict[str, Any] = {}
    if doc is not None and not raw.openrtb:
        _flatten(doc, values)
    elif ex.request_body and doc is None and "=" in ex.request_body[:2000] and "\n" not in ex.request_body[:200]:
        for k, v in parse_qsl(ex.request_body, keep_blank_values=False):
            values.setdefault(_norm(k), v)
    for k, v in ex.query.items():
        values.setdefault(_norm(k), v)
    _apply(raw, values)
    raw.platform = raw.platform or _platform(ex.request_headers.get("user-agent"))
    if raw.platform is None and raw.bundle and raw.bundle.isdigit():
        raw.platform = "ios"  # only the App Store uses numeric IDs
    return raw


def read_bids(ex: Exchange) -> tuple[list[Bid], int | None, bool]:
    """Bids in an OpenRTB response: (bids, no-bid reason, was it an OpenRTB response at all)."""
    doc = parse_json(ex.response_body)
    if not isinstance(doc, dict) or not ("seatbid" in doc or "nbr" in doc):
        return [], None, False
    bids: list[Bid] = []
    currency = _str(doc.get("cur"))
    for seat in _list(doc.get("seatbid")):
        if not isinstance(seat, dict):
            continue
        for b in _list(seat.get("bid")):
            if not isinstance(b, dict):
                continue
            price = b.get("price")
            bids.append(
                Bid(
                    price=float(price) if isinstance(price, int | float) and not isinstance(price, bool) else None,
                    currency=currency,
                    seat=_str(seat.get("seat")),
                    imp=_str(b.get("impid")),
                    adomain=[d for d in _list(b.get("adomain")) if isinstance(d, str)],
                    crid=_str(b.get("crid")),
                    deal=_str(b.get("dealid")),
                )
            )
    nbr = doc.get("nbr")
    return bids, nbr if isinstance(nbr, int) and not isinstance(nbr, bool) else None, True
