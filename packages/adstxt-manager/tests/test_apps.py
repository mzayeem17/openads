from adstxt_manager.apps import is_store_url, read_store_listing
from adstxt_manager.fetch import Fetcher
from tests.conftest import make_client

PAGE = """<html><head>
<META NAME="appstore:developer_url" CONTENT=" https://dev.example/ ">
<meta property="appstore:bundle_id" content="com.dev.app">
<meta name="appstore:store_id" content="12345">
<meta name="appstore:bundle_id" content="ignored-second">
<meta name="description" content="x">
</head></html>"""


def f(routes: dict) -> Fetcher:  # type: ignore[type-arg]
    return Fetcher(make_client(routes), clock=lambda: 0.0)


def test_is_store_url() -> None:
    assert is_store_url("https://play.google.com/store/apps/details?id=x")
    assert is_store_url("https://apps.apple.com/us/app/x/id1")
    assert not is_store_url("https://example.com/app")
    assert not is_store_url("play.google.com/store")


def test_read_listing() -> None:
    lst = read_store_listing("https://s.example/a", f({"https://s.example/a": (200, "text/html", PAGE)}))
    assert lst.error is None
    assert (lst.developer_url, lst.bundle_id, lst.store_id) == ("https://dev.example/", "com.dev.app", "12345")


def test_listing_errors() -> None:
    fx = f({"https://s.example/a": (200, "text/html", "<html></html>"), "https://s.example/b": (500, "text/html", "")})
    assert "developer_url" in (read_store_listing("https://s.example/a", fx).error or "")
    assert read_store_listing("https://s.example/b", fx).error == "HTTP 500"


def test_missing_store_listing_says_what_to_check() -> None:
    fx = f({"https://s.example/gone": (404, "text/html", "nope")})
    error = read_store_listing("https://s.example/gone", fx).error or ""
    assert "no listing" in error and "bundle or app ID" in error
