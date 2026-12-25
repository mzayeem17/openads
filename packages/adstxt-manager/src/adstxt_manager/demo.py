"""A synthetic ads.txt world: fictional publishers and exchanges on *.example hosts, with planted problems.

Served from an in-memory HTTP transport, so demo mode needs no network and no credentials.
"""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx

TAG_ONE = "a1b2c3d4e5f60718"

ACME_ADS_TXT = f"""# ads.txt for acme-news.example (Acme Media), synthetic demo file
ssp-one.example, 1001, DIRECT, {TAG_ONE}
ssp-one.example, 1002, RESELLER, {TAG_ONE}
ssp-one.example, 1002, DIRECT
ssp-two.example, pub-77, DIRECT
ssp-two.example, pub-77, DIRECT
ssp-two.example, pub-88, DIRECT
ssp-two.example, res-9, RESELLER
ssp-two.example, 9999, RESELLER
video-exchange.example, v-500, RESELLER
dead-exchange.example, 42, RESELLER
nosellers-ssp.example, 7, RESELLER
https://ssp-three.example, 5, RESELLER
ssp-one.example, 1004, RESELER
ssp-one.example, 1005, RESELLER, 12345

OWNERDOMAIN=acme-media.example
MANAGERDOMAIN=northwind-sales.example, XX
CONTACT=adops@acme-media.example
"""

# Yesterday's version, for the monitor demo: a partner line disappeared and one changed.
ACME_PREVIOUS = ACME_ADS_TXT.replace(
    "ssp-two.example, res-9, RESELLER\n", "ssp-two.example, res-9, DIRECT\nssp-four.example, 333, DIRECT\n"
)

NORTHWIND_ADS_TXT = f"""# ads.txt for northwind-sports.example, synthetic demo file
ssp-one.example, 2001, DIRECT, {TAG_ONE}
ssp-two.example, pub-90, DIRECT
ssp-one.example, 1002, RESELLER, {TAG_ONE}
video-exchange.example, v-501, RESELLER
OWNERDOMAIN=northwind-media.example
CONTACT=https://northwind-media.example/contact
"""

CONTOSO_APP_ADS = """# app-ads.txt for Contoso Streaming apps, synthetic demo file
video-exchange.example, v-500, DIRECT
ssp-one.example, 1003, DIRECT, a1b2c3d4e5f60718
ssp-one.example, 1002, RESELLER, a1b2c3d4e5f60718
SUBDOMAIN=tv.contoso-streaming.example
OWNERDOMAIN=contoso-streaming.example
"""

STORE_PAGE = """<!doctype html><html><head><title>Contoso Streaming TV</title>
<meta name="appstore:developer_url" content="https://www.contoso-streaming.example/support">
<meta name="appstore:bundle_id" content="com.contoso.streaming.tv">
<meta name="appstore:store_id" content="B0CONTOSO1">
</head><body>Contoso Streaming TV</body></html>"""


def _sellers(identifiers: list[dict[str, str]], sellers: list[dict[str, object]]) -> str:
    return json.dumps(
        {"version": "1.0", "contact_email": "sellers@example.com", "identifiers": identifiers, "sellers": sellers}
    )


SELLERS: dict[str, str] = {
    "ssp-one.example": _sellers(
        [{"name": "TAG-ID", "value": TAG_ONE}],
        [
            {"seller_id": "1001", "seller_type": "PUBLISHER", "name": "Acme Media", "domain": "acme-media.example"},
            {
                "seller_id": "1002",
                "seller_type": "INTERMEDIARY",
                "name": "Northwind Sales House",
                "domain": "northwind-sales.example",
            },
            {
                "seller_id": "1003",
                "seller_type": "PUBLISHER",
                "name": "Contoso Streaming",
                "domain": "contoso-streaming.example",
            },
            {"seller_id": "1004", "seller_type": "BOTH", "name": "Fabrikam Network", "domain": "fabrikam.example"},
            {"seller_id": "1005", "seller_type": "INTERMEDIARY", "is_confidential": 1},
            {
                "seller_id": "2001",
                "seller_type": "PUBLISHER",
                "name": "Northwind Media",
                "domain": "northwind-media.example",
            },
        ],
    ),
    "ssp-two.example": _sellers(
        [],
        [
            {"seller_id": "pub-77", "seller_type": "PUBLISHER", "name": "Acme Media", "domain": "acme-media.example"},
            {"seller_id": "pub-88", "seller_type": "PUBLISHER", "name": "Tailspin Toys", "domain": "tailspin.example"},
            {
                "seller_id": "pub-90",
                "seller_type": "PUBLISHER",
                "name": "Northwind Media",
                "domain": "northwind-media.example",
            },
            {
                "seller_id": "res-9",
                "seller_type": "INTERMEDIARY",
                "name": "Northwind Sales House",
                "domain": "northwind-sales.example",
            },
        ],
    ),
    "video-exchange.example": _sellers(
        [],
        [
            {
                "seller_id": "v-500",
                "seller_type": "PUBLISHER",
                "name": "Contoso Streaming",
                "domain": "contoso-streaming.example",
            },
            {
                "seller_id": "v-501",
                "seller_type": "INTERMEDIARY",
                "name": "Northwind Sales House",
                "domain": "northwind-sales.example",
            },
        ],
    ),
}

TEXT = "text/plain; charset=utf-8"
# url → (status, content-type, body) or (status, location) for redirects, or None for "cannot connect".
Route = tuple[int, str, str] | tuple[int, str] | None
ROUTES: dict[str, Route] = {
    "https://acme-news.example/ads.txt": (200, TEXT, ACME_ADS_TXT),
    "https://northwind-sports.example/ads.txt": (200, TEXT, NORTHWIND_ADS_TXT),
    "https://fabrikam-blog.example/ads.txt": (
        200,
        "text/html",
        "<!doctype html><html><body>Page not found</body></html>",
    ),
    "https://tailspin-travel.example/ads.txt": (404, TEXT, "not found"),
    "https://wingtip-toys.example/ads.txt": (301, "https://www.wingtip-toys.example/ads.txt"),
    "https://www.wingtip-toys.example/ads.txt": (
        200,
        TEXT,
        "placeholder.example.com, placeholder, DIRECT, placeholder\n",
    ),
    "https://litware.example/ads.txt": (302, "https://files.adstxt-host.example/litware/ads.txt"),
    "https://files.adstxt-host.example/litware/ads.txt": (302, "https://cdn.adstxt-host.example/litware.txt"),
    "https://adventure-works.example/ads.txt": (200, TEXT, ""),
    "https://contoso-streaming.example/app-ads.txt": (200, TEXT, CONTOSO_APP_ADS),
    "https://contoso-streaming.example/ads.txt": (200, TEXT, CONTOSO_APP_ADS.replace("app-ads.txt", "ads.txt")),
    "https://apps.store.example/app/contoso-streaming-tv": (200, "text/html", STORE_PAGE),
    "https://nosellers-ssp.example/sellers.json": (404, "application/json", "{}"),
    "https://dead-exchange.example/sellers.json": None,
    **{f"https://{ex}/sellers.json": (200, "application/json", body) for ex, body in SELLERS.items()},
}

ADAGENTS_CLEAN = {
    "$schema": "https://adcontextprotocol.org/schemas/3.3.7/adagents.json",
    "contact": {"name": "Northwind Media", "domain": "northwind-media.example"},
    "properties": [
        {
            "property_id": "northwind_sports",
            "property_type": "website",
            "name": "Northwind Sports",
            "identifiers": [{"type": "domain", "value": "northwind-sports.example"}],
            "tags": ["sports"],
        }
    ],
    "authorized_agents": [
        {
            "url": "https://sales-agent.northwind-media.example",
            "authorized_for": "All Northwind Sports inventory",
            "authorization_type": "property_ids",
            "property_ids": ["northwind_sports"],
            "delegation_type": "direct",
        }
    ],
    "last_updated": "2026-12-01T09:00:00Z",
}
ADAGENTS_BROKEN = {
    "properties": [
        {
            "property_id": "acme_news",
            "property_type": "website",
            "name": "Acme News",
            "identifiers": [{"type": "domain", "value": "https://acme-news.example/"}],
        }
    ],
    "authorized_agents": [
        {
            "url": "https://agent.northwind-sales.example",
            "authorized_for": "Display on Acme News",
            "authorization_type": "property_ids",
            "property_ids": ["acme_news"],
            "exclusive": True,
        },
        {
            "url": "https://agent.contoso-ads.example",
            "authorized_for": "Video on Acme News",
            "authorization_type": "property_ids",
            "property_ids": ["acme_news"],
        },
        {
            "url": "http://old-agent.example",
            "authorized_for": "A pilot that ended",
            "authorization_type": "property_tags",
            "property_tags": ["premium"],
            "effective_until": "2026-06-30T00:00:00Z",
        },
    ],
}
for _host, _file in (("northwind-sports.example", ADAGENTS_CLEAN), ("acme-news.example", ADAGENTS_BROKEN)):
    ROUTES[f"https://{_host}/.well-known/adagents.json"] = (200, "application/json", json.dumps(_file))

TARGETS: dict[str, str] = {
    "acme-news.example": "Planted problems: seller-type mismatches, unknown and foreign seller IDs, duplicates, "
    "a dead exchange, a URL in field 1, a typo, a bad MANAGERDOMAIN country",
    "northwind-sports.example": "A clean file that matches sellers.json",
    "fabrikam-blog.example": "Serves an HTML page with status 200 (soft 404)",
    "tailspin-travel.example": "No ads.txt (404)",
    "wingtip-toys.example": "Redirects to www (allowed) and authorises nobody (placeholder)",
    "litware.example": "Redirects off-domain twice (not allowed)",
    "adventure-works.example": "Empty file (deprecated)",
    "app:https://www.contoso-streaming.example/support": "app-ads.txt for an app developer site",
    "store:https://apps.store.example/app/contoso-streaming-tv": "Store listing with appstore:developer_url meta tags",
}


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
        if len(route) == 2:
            return httpx.Response(route[0], headers={"location": route[1]})
        status, ctype, body = route
        return httpx.Response(
            status, text=body, headers={"content-type": ctype, "last-modified": "Sat, 05 Dec 2026 06:00:00 GMT"}
        )

    return httpx.MockTransport(handler)


def demo_client() -> tuple[httpx.Client, Callable[[], float]]:
    clock = DemoClock()
    return httpx.Client(transport=transport(clock)), clock
