"""A synthetic supply chain world (fictional *.example publishers and exchanges) with planted problems.

Nothing here is real: names, seller IDs and domains are invented. The demo runs through an
httpx.MockTransport, so no request leaves the machine.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

TEXT = "text/plain; charset=utf-8"
JSON = "application/json; charset=utf-8"

BRIGHTPATH = "brightpath-ssp.example"
OPENLANE = "openlane-exchange.example"
HARBORVIEW = "harborview-ads.example"
TIDEWATER = "tidewater-video.example"
QUIETBOX = "quietbox-ssp.example"
SLOPPY = "sloppy-exchange.example"
PARKED = "parked-exchange.example"

ACME_ADS_TXT = f"""# ads.txt for acme-news.example (Acme Media), synthetic demo file
OWNERDOMAIN=acme-news.example
{BRIGHTPATH}, pub-1001, DIRECT
{OPENLANE}, acme-direct, DIRECT
{OPENLANE}, bp-778, RESELLER
{OPENLANE}, hv-42, RESELLER
{HARBORVIEW}, bp-10, RESELLER
"""

NORTHWIND_ADS_TXT = f"""# ads.txt for northwind-sports.example, synthetic demo file
OWNERDOMAIN=northwind-sports.example
{BRIGHTPATH}, pub-1002, DIRECT
{OPENLANE}, nw-55, DIRECT
"""

CONTOSO_APP_ADS = f"""# app-ads.txt for Contoso Streaming apps, synthetic demo file
OWNERDOMAIN=contoso-streaming.example
{TIDEWATER}, ctv-500, DIRECT
{HARBORVIEW}, c-88, RESELLER
{QUIETBOX}, hv-1, RESELLER
"""


def _sellers(sellers: list[dict[str, Any]], tag_id: str) -> str:
    return json.dumps(
        {
            "contact_email": "adops@demo.example",
            "version": "1.0",
            "identifiers": [{"name": "TAG-ID", "value": tag_id}],
            "sellers": sellers,
        },
        indent=1,
    )


def _s(
    seller_id: str, seller_type: str, name: str | None = None, domain: str | None = None, **kw: Any
) -> dict[str, Any]:
    out: dict[str, Any] = {"seller_id": seller_id, "seller_type": seller_type}
    if name:
        out["name"] = name
    if domain:
        out["domain"] = domain
    return {**out, **kw}


SELLERS: dict[str, str] = {
    BRIGHTPATH: _sellers(
        [
            _s("pub-1001", "PUBLISHER", "Acme Media", "acme-news.example"),
            _s("pub-1002", "PUBLISHER", "Northwind Sports", "northwind-sports.example"),
            _s("pub-2001", "PUBLISHER", "Contoso Streaming", "contoso-streaming.example"),
            _s("int-300", "INTERMEDIARY", "Harborview Ads", HARBORVIEW),
        ],
        "a1b2c3d4e5f60718",
    ),
    OPENLANE: _sellers(
        [
            _s("acme-direct", "PUBLISHER", "Acme Media", "acme-news.example"),
            _s("nw-55", "PUBLISHER", "Northwind Sports", "northwind-sports.example"),
            _s("bp-778", "INTERMEDIARY", "Brightpath SSP", BRIGHTPATH),
            _s("hv-42", "INTERMEDIARY", "Harborview Ads", HARBORVIEW),
        ],
        "0f1e2d3c4b5a6978",
    ),
    HARBORVIEW: _sellers(
        [
            _s("bp-10", "INTERMEDIARY", "Brightpath SSP", BRIGHTPATH),
            _s("7001", "PUBLISHER", "Fabrikam Blogs", "fabrikam-blog.example"),
            _s("c-88", "INTERMEDIARY", is_confidential=1),
        ],
        "1122334455667788",
    ),
    TIDEWATER: _sellers(
        [
            _s("ctv-500", "PUBLISHER", "Contoso Streaming", "contoso-streaming.example"),
            _s("hv-9", "INTERMEDIARY", "Harborview Ads", HARBORVIEW, is_passthrough=1),
        ],
        "8899aabbccddeeff",
    ),
}

# Planted: numeric version and seller_id, a URL and a subdomain as `domain`, an invalid seller_type, missing
# name / seller_type / seller_id, a string flag, one seller_id for two companies, an unknown field.
SLOPPY_SELLERS = json.dumps(
    {
        "version": 1.0,
        "contact_email": "adops at sloppy-exchange.example",
        "identifiers": [{"name": "TAG-ID", "value": "12345"}],
        "seller_count": 10,
        "sellers": [
            {"seller_id": 1001, "name": "Acme Media", "domain": "acme-news.example", "seller_type": "PUBLISHER"},
            _s("1002", "publisher", "Northwind Sports", "https://www.northwind-sports.example/"),
            _s("1003", "DIRECT", "Fabrikam Blogs", "blog.fabrikam-blog.example"),
            _s("1004", "PUBLISHER", None, "tailspin-travel.example"),
            _s("1005", "INTERMEDIARY", "Wingtip Toys", is_confidential="0"),
            {"seller_id": "1006", "name": "Litware", "domain": "litware.example"},
            _s("1007", "PUBLISHER", "Adventure Works", "adventure-works.example"),
            _s("1007", "PUBLISHER", "Contoso Streaming", "contoso-streaming.example"),
            _s("1008", "INTERMEDIARY", is_confidential=1),
            {"name": "No ID Media", "domain": "noid.example", "seller_type": "PUBLISHER"},
        ],
    },
    indent=1,
)

Route = tuple[int, str, str] | None
ROUTES: dict[str, Route] = {
    "https://acme-news.example/ads.txt": (200, TEXT, ACME_ADS_TXT),
    "https://northwind-sports.example/ads.txt": (200, TEXT, NORTHWIND_ADS_TXT),
    "https://contoso-streaming.example/app-ads.txt": (200, TEXT, CONTOSO_APP_ADS),
    f"https://{QUIETBOX}/sellers.json": (404, JSON, "{}"),
    f"https://{SLOPPY}/sellers.json": (200, TEXT, SLOPPY_SELLERS),
    f"https://{PARKED}/sellers.json": (200, "text/html", "<!doctype html><html><body>Domain parked</body></html>"),
    "https://dead-exchange.example/sellers.json": None,
    **{f"https://{ex}/sellers.json": (200, JSON, body) for ex, body in SELLERS.items()},
}


@dataclass(frozen=True)
class Sample:
    about: str
    source: str
    site: str | None = None
    app: str | None = None


def _node(asi: str, sid: str, **kw: Any) -> dict[str, Any]:
    return {"asi": asi, "sid": sid, "hp": 1, **kw}


def _request(nodes: list[dict[str, Any]], *, site: str, publisher_id: str, complete: int = 1) -> str:
    return json.dumps(
        {
            "id": "demo-request-1",
            "imp": [{"id": "1", "banner": {"w": 300, "h": 250}}],
            "site": {"domain": site, "page": f"https://{site}/world/story", "publisher": {"id": publisher_id}},
            "source": {"schain": {"ver": "1.0", "complete": complete, "nodes": nodes}},
        },
        indent=1,
    )


CTV_REQUEST = json.dumps(
    {
        "id": "demo-request-ctv",
        "imp": [{"id": "1", "video": {"w": 1920, "h": 1080, "mimes": ["video/mp4"]}}],
        "app": {"bundle": "com.contoso.streamingtv", "name": "Contoso Streaming TV", "publisher": {"id": "hv-1"}},
        "source": {
            "ext": {
                "schain": {
                    "ver": "1.0",
                    "complete": 1,
                    "nodes": [_node(TIDEWATER, "ctv-500"), _node(HARBORVIEW, "c-88"), _node(QUIETBOX, "hv-1")],
                }
            }
        },
    },
    indent=1,
)

SAMPLES: dict[str, Sample] = {
    "clean": Sample(
        "Bid request, two hops, everything checks out",
        _request(
            [_node(BRIGHTPATH, "pub-1001"), _node(OPENLANE, "bp-778")], site="acme-news.example", publisher_id="bp-778"
        ),
    ),
    "direct": Sample(
        "Ad tag URL with schain=, one direct hop",
        f"https://ads.{OPENLANE}/vast?w=640&h=360&schain=1.0,1!{OPENLANE},nw-55,1&cb=12345",
        site="northwind-sports.example",
    ),
    "unknown-seller": Sample(
        "Planted: the last node's sid is not in the exchange's sellers.json",
        _request(
            [_node(BRIGHTPATH, "pub-1001"), _node(OPENLANE, "bp-999")], site="acme-news.example", publisher_id="bp-999"
        ),
    ),
    "missing-hop": Sample(
        "Planted: complete=1 but the chain starts at an intermediary",
        _request([_node(OPENLANE, "bp-778")], site="acme-news.example", publisher_id="bp-778"),
    ),
    "unauthorized": Sample(
        "Planted: three hops; the publisher's ads.txt does not authorise the resellers",
        _request(
            [_node(BRIGHTPATH, "pub-1002"), _node(HARBORVIEW, "bp-10"), _node(OPENLANE, "hv-42")],
            site="northwind-sports.example",
            publisher_id="hv-42",
        ),
    ),
    "spliced": Sample(
        "Planted: node 2 is another publisher's account (a chain copied onto the wrong inventory)",
        _request(
            [_node(BRIGHTPATH, "pub-1001"), _node(OPENLANE, "nw-55")], site="acme-news.example", publisher_id="nw-55"
        ),
    ),
    "skipped-hop": Sample(
        "Planted: node 2's seller is not the system in node 1",
        _request(
            [_node(BRIGHTPATH, "pub-1001"), _node(OPENLANE, "hv-42")], site="acme-news.example", publisher_id="hv-42"
        ),
    ),
    "incomplete": Sample(
        "complete=0: a reseller started the chain",
        _request(
            [_node(HARBORVIEW, "bp-10"), _node(OPENLANE, "hv-42")],
            site="acme-news.example",
            publisher_id="hv-42",
            complete=0,
        ),
    ),
    "malformed": Sample(
        "Planted: a serialized chain with a wrong version, a URL as asi, hp=0 and a missing sid",
        f"https://ads.{OPENLANE}/vast?schain=1,1!https://{BRIGHTPATH}/,pub-1001,0,,Acme%20Media,acme-news.example"
        f"!{OPENLANE},,1",
        site="acme-news.example",
    ),
    "ctv": Sample(
        "CTV app request, chain in the OpenRTB 2.5 location, a confidential seller and a system with no sellers.json",
        CTV_REQUEST,
        app="https://www.contoso-streaming.example/support",
    ),
}

SELLERS_TARGETS: dict[str, str] = {
    BRIGHTPATH: "A clean sellers.json",
    SLOPPY: "Planted: wrong types, bad seller_type, URL as domain, missing fields, one seller_id for two companies",
    PARKED: "Serves an HTML page with status 200",
    QUIETBOX: "No sellers.json (404)",
}


def sample(name: str) -> Sample:
    key = name.strip().lower()
    if key not in SAMPLES:
        raise ValueError(f"Unknown demo chain {name!r}. Try one of: {', '.join(SAMPLES)}")
    return SAMPLES[key]


class DemoClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def transport(clock: DemoClock) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        clock.now += 0.04
        url = str(request.url).split("?", 1)[0]
        if url not in ROUTES:
            if url.startswith("http://"):
                raise httpx.ConnectError("demo: no plain-HTTP server", request=request)
            return httpx.Response(404, text="not found", headers={"content-type": TEXT})
        route = ROUTES[url]
        if route is None:
            raise httpx.ConnectError("demo: name does not resolve", request=request)
        status, ctype, body = route
        return httpx.Response(status, text=body, headers={"content-type": ctype})

    return httpx.MockTransport(handler)


def demo_client() -> tuple[httpx.Client, Callable[[], float]]:
    clock = DemoClock()
    return httpx.Client(transport=transport(clock)), clock
