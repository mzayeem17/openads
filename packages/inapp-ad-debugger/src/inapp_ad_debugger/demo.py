"""Synthetic captures. Nothing here is real: the apps, bundles, networks, IDs, prices and hosts are invented,
and every host ends in .example (the two store listings are served by an in-memory web, never fetched)."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode

import httpx
from adstxt_manager.check import Context as AdsContext

GAID = "3f2b8c1e-5d47-4a9b-8e21-7c6f0a1b2d3e"
IDFA = "6D92078A-8246-4BA4-AE5B-76104861E7DC"
ZERO = "00000000-0000-0000-0000-000000000000"
#: Shaped like a TCF v2 string, but made up: it decodes to nothing meaningful.
TC = "CPdemoAAAAAAAAAAENCgCsAP_AAH_AAAAAHfoBpDxkBSFCAGJoYtkgAAAAxxAAICACABAAoAAAABoAIAQAAAAQAAAgBAAAABI"

ANDROID_UA = "Dalvik/2.1.0 (Linux; U; Android 16; Pixel 9 Build/DEMO)"
IOS_UA = "NorthwindSolitaire/4.2 CFNetwork/3826 Darwin/25.0.0"
T0 = 1_796_119_200.0  # 2026-12-01T10:00:00Z


def _iso(offset_ms: float) -> str:
    from datetime import UTC, datetime

    return datetime.fromtimestamp(T0 + offset_ms / 1000, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _entry(
    at_ms: float,
    method: str,
    url: str,
    *,
    body: Any = None,
    form: dict[str, Any] | None = None,
    status: int = 200,
    response: Any = None,
    ms: float = 120,
    ua: str = ANDROID_UA,
) -> dict[str, Any]:
    headers = [{"name": "User-Agent", "value": ua}]
    req: dict[str, Any] = {"method": method, "url": url, "httpVersion": "HTTP/2", "headers": headers, "queryString": []}
    if body is not None:
        req["postData"] = {"mimeType": "application/json", "text": json.dumps(body)}
    elif form is not None:
        req["postData"] = {"mimeType": "application/x-www-form-urlencoded", "text": urlencode(form)}
    text = "" if response is None else response if isinstance(response, str) else json.dumps(response)
    return {
        "startedDateTime": _iso(at_ms),
        "time": ms,
        "request": req,
        "response": {
            "status": status,
            "headers": [],
            "content": {"size": len(text), "mimeType": "application/json" if text else "", "text": text},
        },
    }


def _bid_request(
    bundle: str,
    *,
    ifa: str,
    lmt: int,
    os: str,
    pub: str,
    floor: float = 0.5,
    gdpr: int | None = 1,
    consent: str | None = TC,
    atts: int | None = None,
    store: str | None = None,
    schain: tuple[str, str] | None = None,
    video: bool = False,
) -> dict[str, Any]:
    imp: dict[str, Any] = {"id": "1", "bidfloor": floor, "bidfloorcur": "USD", "secure": 1}
    imp.update({"video": {"w": 320, "h": 480}, "instl": 1} if video else {"banner": {"w": 320, "h": 50}})
    device: dict[str, Any] = {"ifa": ifa, "lmt": lmt, "os": os, "ua": IOS_UA if os == "iOS" else ANDROID_UA}
    if atts is not None:
        device["ext"] = {"atts": atts}
    doc: dict[str, Any] = {
        "id": "demo-request",
        "imp": [imp],
        "app": {"bundle": bundle, "ver": "4.2.0", "publisher": {"id": pub}, **({"storeurl": store} if store else {})},
        "device": device,
        "at": 1,
    }
    if gdpr is not None:
        doc["regs"] = {"gdpr": gdpr}
    if consent:
        doc["user"] = {"consent": consent}
    if schain:
        doc["source"] = {
            "schain": {"ver": "1.0", "complete": 1, "nodes": [{"asi": schain[0], "sid": schain[1], "hp": 1}]}
        }
    return doc


def _bid_response(price: float, adomain: str = "fabrikam-shoes.example", seat: str = "seat-7") -> dict[str, Any]:
    bid = {"id": "b1", "impid": "1", "price": price, "adomain": [adomain], "crid": "cr-1001", "adm": "<demo creative>"}
    return {"id": "demo-request", "cur": "USD", "seatbid": [{"seat": seat, "bid": [bid]}]}


def _har(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "log": {"version": "1.2", "creator": {"name": "inapp-ad-debugger demo", "version": "1"}, "entries": entries}
    }


def broken() -> dict[str, Any]:
    """Acme Puzzle on Android, with one planted problem per check area."""
    app = "com.acme.puzzle"
    med = "https://northwind-mediation.example/v1/mediate"
    mediate = {
        "ad_unit": "banner_home",
        "sdk_version": "12.4.0",
        "app": {"bundle": app, "app_version": "4.2.0"},
        "device": {"gaid": GAID, "limit_ad_tracking": False, "os": "android"},
        "privacy": {"gdpr": 1, "gdpr_consent": TC},
    }
    plan = {"waterfall": ["brightpath", "tidewater", "harborview", "openlane"]}
    form = {"gaid": GAID, "is_lat": 0, "gdpr": 1, "gdpr_consent": TC, "placement": "banner_home"}
    harbor = "http://harborview-ads.example/request?" + urlencode({"pkg": app, "gaid": GAID, "gdpr": 1, "slot": "home"})
    tide = "https://tidewater-x.example/openrtb2/auction"
    return _har(
        [
            _entry(-900, "GET", "https://api.acme-puzzle.example/v2/levels?page=1", response={"levels": 40}),
            _entry(
                -400, "POST", "https://contoso-attribution.example/v1/event", body={"event": "app_open", "gaid": GAID}
            ),
            # Ad opportunity 1: a waterfall.
            _entry(0, "POST", med, body=mediate, response=plan),
            # Planted: this network is configured with the debug build's bundle.
            _entry(
                150,
                "POST",
                "https://brightpath-ads.example/ad",
                form={**form, "bundle": app + ".debug"},
                status=204,
                ms=310,
            ),
            # Planted: a zeroed ID with lmt=0, and a bid under the floor.
            _entry(
                480,
                "POST",
                tide,
                body=_bid_request(app, ifa=ZERO, lmt=0, os="Android", pub="tw-5501"),
                response=_bid_response(0.30),
                ms=260,
            ),
            # Planted: plain http, an advertising ID in the clear, and gdpr=1 with no TC string.
            _entry(760, "GET", harbor, response="<ad>demo</ad>", ms=180),
            # Planted: lmt=1 with a real ID, no GDPR signal, a seller that app-ads.txt does not list, and a 500.
            _entry(
                960,
                "POST",
                "https://openlane-x.example/rtb/bid",
                body=_bid_request(
                    app,
                    ifa=GAID,
                    lmt=1,
                    os="Android",
                    pub="ol-9911",
                    gdpr=None,
                    consent=None,
                    schain=("openlane-x.example", "ol-9911"),
                ),
                status=500,
                response="upstream error",
                ms=90,
            ),
            _entry(1400, "POST", "https://contoso-attribution.example/v1/event", body={"event": "ad_impression"}),
            # Ad opportunity 2, half a minute later: nobody fills, and one network is slow.
            _entry(30_000, "POST", med, body={**mediate, "ad_unit": "interstitial_level_end"}, response=plan),
            _entry(
                30_150,
                "POST",
                "https://brightpath-ads.example/ad",
                form={**form, "bundle": app + ".debug"},
                status=204,
                ms=4200,
            ),
            _entry(
                34_400,
                "POST",
                tide,
                body=_bid_request(app, ifa=GAID, lmt=0, os="Android", pub="tw-5501", video=True),
                response={"id": "demo-request", "nbr": 2},
                ms=240,
            ),
        ]
    )


def healthy() -> dict[str, Any]:
    """Northwind Solitaire on iOS: in-app bidding, consistent signals, everything in app-ads.txt."""
    app = "1234567890"
    store = f"https://apps.apple.com/app/id{app}"
    med = "https://northwind-mediation.example/v1/mediate"
    mediate = {
        "ad_unit": "rewarded_extra_life",
        "sdk_version": "12.6.1",
        "app": {"bundle": app, "app_version": "4.2.0"},
        "device": {"idfa": IDFA, "limit_ad_tracking": False, "att_status": 3, "os": "ios"},
        "privacy": {"gdpr": 1, "gdpr_consent": TC},
    }
    common = {"ifa": IDFA, "lmt": 0, "os": "iOS", "atts": 3, "store": store, "video": True}
    return _har(
        [
            _entry(0, "POST", med, body=mediate, response={"bidders": ["tidewater", "openlane"]}, ua=IOS_UA),
            # Both exchanges are asked at the same time: in-app bidding.
            _entry(
                140,
                "POST",
                "https://tidewater-x.example/openrtb2/auction",
                body=_bid_request(app, pub="tw-7002", schain=("tidewater-x.example", "tw-7002"), **common),  # type: ignore[arg-type]
                response=_bid_response(2.10),
                ms=320,
                ua=IOS_UA,
            ),
            _entry(
                150,
                "POST",
                "https://openlane-x.example/rtb/bid",
                body=_bid_request(app, pub="ol-3003", schain=("openlane-x.example", "ol-3003"), **common),  # type: ignore[arg-type]
                response=_bid_response(1.45, "contoso-travel.example", "seat-2"),
                ms=280,
                ua=IOS_UA,
            ),
            _entry(
                160,
                "POST",
                "https://brightpath-ads.example/ad",
                form={"idfa": IDFA, "is_lat": 0, "att_status": 3, "gdpr": 1, "gdpr_consent": TC, "bundle": app},
                status=204,
                ms=210,
                ua=IOS_UA,
            ),
        ]
    )


CAPTURES = {"broken": broken, "healthy": healthy}

_STORE_PAGE = """<html><head>
<meta name="appstore:developer_url" content="{dev}">
<meta name="appstore:bundle_id" content="{bundle}">
<meta name="appstore:store_id" content="{bundle}">
</head><body>{name} (fictional store listing)</body></html>"""

_ACME_APP_ADS = """# app-ads.txt for Acme Puzzle (fictional)
northwind-mediation.example, nm-1001, DIRECT
brightpath-ads.example, bp-2002, DIRECT
tidewater-x.example, tw-5501, DIRECT
openlane-x.example, ol-1000, RESELLER
"""

_NORTHWIND_APP_ADS = """# app-ads.txt for Northwind Solitaire (fictional)
northwind-mediation.example, nm-4004, DIRECT
brightpath-ads.example, bp-6006, DIRECT
tidewater-x.example, tw-7002, DIRECT
openlane-x.example, ol-3003, DIRECT
"""

WEB: dict[str, tuple[str, str]] = {
    "https://play.google.com/store/apps/details": (
        "text/html",
        _STORE_PAGE.format(dev="https://acme-puzzle.example", bundle="com.acme.puzzle", name="Acme Puzzle"),
    ),
    "https://apps.apple.com/app/id1234567890": (
        "text/html",
        _STORE_PAGE.format(dev="https://northwind-solitaire.example", bundle="1234567890", name="Northwind Solitaire"),
    ),
    "https://acme-puzzle.example/app-ads.txt": ("text/plain; charset=utf-8", _ACME_APP_ADS),
    "https://northwind-solitaire.example/app-ads.txt": ("text/plain; charset=utf-8", _NORTHWIND_APP_ADS),
}


def demo_capture(name: str = "broken") -> bytes:
    if name not in CAPTURES:
        raise ValueError(f"Unknown demo '{name}'. Choose one of: {', '.join(CAPTURES)}.")
    return json.dumps(CAPTURES[name](), indent=1).encode()


def demo_ads_context() -> AdsContext:
    """An in-memory web with the two store listings and app-ads.txt files, so the demo never touches the network."""

    def handler(request: httpx.Request) -> httpx.Response:
        hit = WEB.get(str(request.url).split("?", 1)[0])
        if hit is None:
            return httpx.Response(404, text="not found", headers={"content-type": "text/plain"})
        return httpx.Response(200, text=hit[1], headers={"content-type": hit[0]})

    return AdsContext.create(
        client=httpx.Client(transport=httpx.MockTransport(handler)), clock=lambda: 0.0, cache_dir=None
    )
