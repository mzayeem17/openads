"""app-ads.txt lookup and comparison, on an in-memory web."""

from pathlib import Path

import httpx
import pytest
from adstxt_manager.check import Context

from inapp_ad_debugger import demo_ads_context, demo_capture, inspect_capture, store_url
from inapp_ad_debugger.appads import check_app_ads, pick_target
from inapp_ad_debugger.models import AppInfo

from .conftest import APP, OPEN, bid, codes, har

LISTING = "https://play.google.com/store/apps/details"
PAGE = '<html><head><meta name="appstore:developer_url" content="https://acme-puzzle.example"><meta name="appstore:bundle_id" content="com.acme.puzzle"><meta name="appstore:store_id" content="com.acme.puzzle"></head></html>'


def web(routes: dict[str, tuple[str, str]]) -> Context:
    def handler(request: httpx.Request) -> httpx.Response:
        hit = routes.get(str(request.url).split("?", 1)[0])
        if hit is None:
            return httpx.Response(404, text="not found", headers={"content-type": "text/plain"})
        return httpx.Response(200, text=hit[1], headers={"content-type": hit[0]})

    return Context.create(
        client=httpx.Client(transport=httpx.MockTransport(handler)), clock=lambda: 0.0, cache_dir=None
    )


def test_store_url_from_bundle() -> None:
    assert store_url("com.acme.puzzle", None) == "https://play.google.com/store/apps/details?id=com.acme.puzzle"
    assert store_url("1234567890", None) == "https://apps.apple.com/app/id1234567890"
    assert store_url("id1234567890", "ios") == "https://apps.apple.com/app/id1234567890"
    assert store_url("com.northwind.solitaire", "ios") is None
    assert store_url("", None) is None


def test_pick_target() -> None:
    app = AppInfo(bundle=APP, platform="android")
    assert pick_target("auto", app) == f"store:{LISTING}?id={APP}"
    assert pick_target("https://acme-puzzle.example", app) == "https://acme-puzzle.example"
    assert pick_target(None, app) is None
    assert pick_target("auto", AppInfo()) is None


def test_demo_captures_end_to_end() -> None:
    ctx = demo_ads_context()
    broken = inspect_capture(demo_capture("broken"), app_ads="auto", ads_ctx=ctx)
    healthy = inspect_capture(demo_capture("healthy"), app_ads="auto", ads_ctx=ctx)
    ctx.close()
    assert not broken.ok and broken.count("error") == 5
    assert {
        "bundle-inconsistent",
        "ifa-cleartext",
        "consent-string-missing",
        "ifa-with-lmt",
        "seller-not-in-app-ads",
        "network-not-in-app-ads",
        "ifa-zeroed",
        "cleartext-request",
        "lmt-conflict",
        "consent-not-passed",
        "request-failed",
        "session-no-fill",
        "slow-response",
        "bid-below-floor",
    } == codes(broken)
    assert broken.app_ads is not None and broken.app_ads.developer_url == "https://acme-puzzle.example"
    assert broken.app_ads.not_listed == ["Harborview Network"] and broken.app_ads.records == 4
    assert [s.mode for s in broken.sessions] == ["waterfall", "waterfall"]
    assert healthy.ok and healthy.findings == [] and healthy.sessions[0].mode == "bidding"
    assert healthy.app_ads is not None and healthy.app_ads.not_listed == []
    with pytest.raises(ValueError, match="Unknown demo"):
        demo_capture("nope")


def test_publisher_id_not_in_app_ads() -> None:
    ctx = web(
        {
            LISTING: ("text/html", PAGE),
            "https://acme-puzzle.example/app-ads.txt": ("text/plain", "tidewater-x.example, tw-0000, DIRECT\n"),
        }
    )
    r = inspect_capture(har(bid()), app_ads="auto", ads_ctx=ctx)
    ctx.close()
    assert "publisher-id-not-in-app-ads" in codes(r)
    f = next(f for f in r.findings if f.code == "publisher-id-not-in-app-ads")
    assert "tw-5501" in f.message and f.network == "Tidewater Exchange"


def test_app_ads_not_found() -> None:
    ctx = web({LISTING: ("text/html", PAGE)})
    r = inspect_capture(har(bid()), app_ads="auto", ads_ctx=ctx)
    assert "app-ads-not-found" in codes(r) and not r.ok
    result, findings = check_app_ads("https://nothing.example", [], ctx=ctx)
    ctx.close()
    assert result.records == 0 and [f.code for f in findings] == ["app-ads-not-found"]


def test_local_file_with_errors(tmp_path: Path) -> None:
    f = tmp_path / "app-ads.txt"
    f.write_text("tidewater-x.example, tw-5501, DIRECT\nthis line is broken\nopenlane-x.example, ol-1, WHOLESALE\n")
    r = inspect_capture(har(bid(), bid(200, OPEN, pub="ol-1")), app_ads=str(f))
    assert "app-ads-file-errors" in codes(r)
    assert r.app_ads is not None and "Tidewater Exchange" in r.app_ads.listed


def test_auto_without_a_bundle_is_noted() -> None:
    def drop(doc: dict[str, object]) -> None:
        del doc["app"]["bundle"]  # type: ignore[attr-defined]

    r = inspect_capture(har(bid(patch=drop)), app_ads="auto")
    assert r.app_ads is None and any("app-ads.txt" in n for n in r.notes)


def test_store_listing_without_a_developer_url_is_not_blamed_on_the_file() -> None:
    ctx = web({LISTING: ("text/html", "<html><head></head><body>listing</body></html>")})
    r = inspect_capture(har(bid()), app_ads="auto", ads_ctx=ctx)
    ctx.close()
    assert "app-ads-not-located" in codes(r) and "app-ads-not-found" not in codes(r) and r.ok
