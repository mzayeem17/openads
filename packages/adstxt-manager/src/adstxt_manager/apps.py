"""App targets: store listing → developer URL → app-ads.txt location (IAB app-ads.txt §Authorized seller verifiers)."""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser

from adstxt_manager.fetch import Fetcher

STORE_HOST_HINTS = (
    "play.google.com",
    "apps.apple.com",
    "itunes.apple.com",
    "amazon.",
    "channelstore.roku.com",
    "apps.samsung.com",
    "lgappstv.com",
    "microsoft.com/store",
    "apps.microsoft.com",
)


@dataclass
class StoreListing:
    url: str
    developer_url: str | None = None
    bundle_id: str | None = None
    store_id: str | None = None
    error: str | None = None


class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "meta":
            return
        a = {k.lower(): (v or "") for k, v in attrs}
        name = (a.get("name") or a.get("property") or "").lower()
        if name.startswith("appstore:") and "content" in a:
            self.meta.setdefault(name, a["content"].strip())


def is_store_url(url: str) -> bool:
    low = url.lower()
    return low.startswith(("http://", "https://")) and any(h in low for h in STORE_HOST_HINTS)


def read_store_listing(url: str, fetcher: Fetcher) -> StoreListing:
    """Read the `appstore:developer_url` / `bundle_id` / `store_id` meta tags from a store page."""
    res = fetcher.get(url, max_bytes=3_000_000, accept="text/html, */*")
    if not res.ok:
        why = res.fetch.error or f"HTTP {res.fetch.status}"
        if res.fetch.status == 404:
            why = f"the store has no listing at {url} (HTTP 404); check the bundle or app ID"
        return StoreListing(url, error=why)
    p = _MetaParser()
    try:
        p.feed(res.body.decode("utf-8", "replace"))
    except Exception as exc:  # html.parser is lenient; be safe on hostile pages
        return StoreListing(url, error=f"Could not parse the store page: {exc}")
    listing = StoreListing(
        url,
        developer_url=p.meta.get("appstore:developer_url") or None,
        bundle_id=p.meta.get("appstore:bundle_id") or None,
        store_id=p.meta.get("appstore:store_id") or None,
    )
    if not listing.developer_url:
        listing.error = (
            "The store page has no <meta name='appstore:developer_url'> tag (many stores do not publish it yet). "
            "Pass the developer website instead: app:https://developer.example"
        )
    return listing
