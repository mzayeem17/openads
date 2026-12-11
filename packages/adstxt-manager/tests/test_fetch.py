from pathlib import Path

import httpx
import pytest

from adstxt_manager.fetch import Fetcher
from adstxt_manager.netguard import blocked_reason
from tests.conftest import TEXT, make_client

BODY = (200, TEXT, "ssp.example, 1, DIRECT\n")


def fetcher(routes: dict, **kw: object) -> Fetcher:  # type: ignore[type-arg]
    return Fetcher(make_client(routes), clock=lambda: 0.0, **kw)  # type: ignore[arg-type]


def test_plain_ok() -> None:
    res = fetcher({"https://a.example/ads.txt": BODY}).get("https://a.example/ads.txt")
    assert res.ok
    assert res.body.startswith(b"ssp.example")
    assert res.fetch.final_url == "https://a.example/ads.txt"
    assert res.fetch.content_type == TEXT


# Redirect rules, ads.txt 1.1 §3.1: any number inside the root domain, one hop outside it.
def test_redirect_within_root_any_number() -> None:
    routes = {
        "https://a.example/ads.txt": (301, "https://www.a.example/ads.txt"),
        "https://www.a.example/ads.txt": (302, "https://cdn.a.example/ads.txt"),
        "https://cdn.a.example/ads.txt": BODY,
    }
    res = fetcher(routes).get("https://a.example/ads.txt")
    assert res.ok
    assert res.fetch.redirects == ["https://www.a.example/ads.txt", "https://cdn.a.example/ads.txt"]


def test_one_hop_outside_allowed() -> None:
    routes = {"https://a.example/ads.txt": (301, "https://host.other/a.txt"), "https://host.other/a.txt": BODY}
    assert fetcher(routes).get("https://a.example/ads.txt").ok


def test_second_hop_outside_refused() -> None:
    routes = {
        "https://a.example/ads.txt": (301, "https://host.other/a.txt"),
        "https://host.other/a.txt": (301, "https://host.other/b.txt"),
        "https://host.other/b.txt": BODY,
    }
    res = fetcher(routes).get("https://a.example/ads.txt")
    assert not res.ok
    assert "leaving the root domain" in (res.fetch.error or "")


# sellers.json is fetched leniently: a second redirect is followed only inside the same third-party domain.
def test_lenient_follows_second_hop_on_same_third_party() -> None:
    routes = {
        "https://a.example/sellers.json": (301, "https://www.host.other/sellers.json"),
        "https://www.host.other/sellers.json": (301, "https://host.other/sellers.json"),
        "https://host.other/sellers.json": BODY,
    }
    res = fetcher(routes).get("https://a.example/sellers.json", strict_redirects=False)
    assert res.ok
    assert res.fetch.final_url == "https://host.other/sellers.json"
    assert "Followed anyway" in (res.redirect_note or "")
    assert not fetcher(routes).get("https://a.example/sellers.json").ok


def test_lenient_still_refuses_a_third_domain() -> None:
    routes = {
        "https://a.example/sellers.json": (301, "https://host.other/sellers.json"),
        "https://host.other/sellers.json": (301, "https://third.example/sellers.json"),
        "https://third.example/sellers.json": BODY,
    }
    res = fetcher(routes).get("https://a.example/sellers.json", strict_redirects=False)
    assert not res.ok
    assert "leaving the root domain" in (res.fetch.error or "")


def test_no_note_when_redirects_follow_the_spec() -> None:
    routes = {"https://a.example/ads.txt": (301, "https://host.other/a.txt"), "https://host.other/a.txt": BODY}
    assert fetcher(routes).get("https://a.example/ads.txt", strict_redirects=False).redirect_note is None


def test_relative_redirect() -> None:
    routes = {"https://a.example/ads.txt": (301, "/files/ads.txt"), "https://a.example/files/ads.txt": BODY}
    assert fetcher(routes).get("https://a.example/ads.txt").ok


def test_redirect_loop() -> None:
    routes = {"https://a.example/x": (301, "https://a.example/y"), "https://a.example/y": (301, "https://a.example/x")}
    res = fetcher(routes).get("https://a.example/x")
    assert "redirects" in (res.fetch.error or "")


def test_size_cap() -> None:
    res = fetcher({"https://a.example/ads.txt": (200, TEXT, "x" * 2000)}).get(
        "https://a.example/ads.txt", max_bytes=100
    )
    assert not res.ok
    assert "larger than" in (res.fetch.error or "")


def test_timeout_and_unreachable() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    res = fetcher({"https://a.example/ads.txt": slow}).get("https://a.example/ads.txt")
    assert res.timed_out
    res = fetcher({"https://a.example/ads.txt": None}).get("https://a.example/ads.txt")
    assert res.unreachable


def test_other_http_error() -> None:
    def bad(request: httpx.Request) -> httpx.Response:
        raise httpx.DecodingError("broken")

    res = fetcher({"https://a.example/ads.txt": bad}).get("https://a.example/ads.txt")
    assert "DecodingError" in (res.fetch.error or "")


def test_non_http_scheme_refused() -> None:
    assert "http(s)" in (fetcher({}).get("ftp://a.example/ads.txt").fetch.error or "")


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/x",
        "http://127.0.0.1/x",
        "http://10.0.0.1/x",
        "http://169.254.169.254/x",
        "http://[::1]/x",
        "http://api.localhost/x",
        "http://0.0.0.0/x",
    ],
)
def test_ssrf_guard(url: str) -> None:
    assert blocked_reason(url, resolve=None)
    assert "Refused" in (fetcher({}).get(url).fetch.error or "")


def test_ssrf_guard_allows_public_and_override() -> None:
    assert blocked_reason("https://example.com/x", resolve=None) is None
    assert blocked_reason("https://93.184.216.34/x", resolve=None) is None
    f = fetcher({"http://127.0.0.1/ads.txt": BODY}, allow_private=True)
    assert f.get("http://127.0.0.1/ads.txt").ok


def test_redirect_to_internal_refused() -> None:
    routes = {"https://a.example/ads.txt": (302, "http://169.254.169.254/latest")}
    assert "Refused" in (fetcher(routes).get("https://a.example/ads.txt").fetch.error or "")


def test_https_first_fallback() -> None:
    f = fetcher({"https://a.example/ads.txt": None, "http://a.example/ads.txt": BODY})
    res = f.get_https_first("a.example", "/ads.txt")
    assert res.ok
    assert res.fetch.url.startswith("http://")


def test_https_first_no_fallback_on_404() -> None:
    f = fetcher({"https://a.example/ads.txt": (404, TEXT, "nope"), "http://a.example/ads.txt": BODY})
    res = f.get_https_first("a.example", "/ads.txt")
    assert res.fetch.status == 404


def test_close_only_owned_client() -> None:
    client = make_client({})
    Fetcher(client).close()
    assert not client.is_closed
    own = Fetcher()
    own.close()
    assert own.client.is_closed


def test_name_resolving_to_private_address_is_refused() -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="secret")))
    res = Fetcher(client, resolve=lambda host: ["10.0.0.7"]).get("https://rebind.example/ads.txt")
    assert "10.0.0.7" in (res.fetch.error or "") and res.body == b""


def test_redirect_to_private_address_is_refused() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})

    res = Fetcher(httpx.Client(transport=httpx.MockTransport(handler))).get("https://pub.example/ads.txt")
    assert "Refused" in (res.fetch.error or "") and seen == ["https://pub.example/ads.txt"]


class _Stream:
    def get_extra_info(self, name: str) -> tuple[str, int]:
        return ("192.168.1.20", 80)


def test_connected_address_is_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(var, raising=False)
    handler = lambda r: httpx.Response(200, text="secret", extensions={"network_stream": _Stream()})  # noqa: E731
    res = Fetcher(httpx.Client(transport=httpx.MockTransport(handler))).get("https://rebind.example/ads.txt")
    assert "192.168.1.20" in (res.fetch.error or "") and res.body == b""


def test_slow_file_is_cut_off() -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="x")))
    res = Fetcher(client, max_seconds=-1).get("https://slow.example/ads.txt")
    assert res.timed_out and "stopped reading" in (res.fetch.error or "")


@pytest.mark.parametrize(
    "exchange",
    ["evil.example/../../../escaped", "user@evil.example", "evil.example:8080", "../../etc", "localhost", ""],
)
def test_exchange_that_is_not_a_domain_is_never_fetched_or_cached(exchange: str, tmp_path: Path) -> None:
    from adstxt_manager.sellers import Sellers

    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"sellers": []})

    cache = tmp_path / "cache"
    sellers = Sellers(Fetcher(httpx.Client(transport=httpx.MockTransport(handler))), cache_dir=cache)
    info, index = sellers.get(exchange)
    assert info.status == "invalid" and index == {} and seen == []
    assert not list(tmp_path.rglob("*.json"))


def test_cache_file_stays_in_the_cache_folder(tmp_path: Path) -> None:
    from adstxt_manager.sellers import Sellers

    handler = lambda r: httpx.Response(200, json={"sellers": [{"seller_id": "1", "seller_type": "PUBLISHER"}]})  # noqa: E731
    cache = tmp_path / "cache"
    sellers = Sellers(Fetcher(httpx.Client(transport=httpx.MockTransport(handler))), cache_dir=cache)
    assert sellers.get("exchange.example")[0].status == "ok"
    files = list(tmp_path.rglob("*.json"))
    assert len(files) == 1 and files[0].parent == cache / "sellers"


@pytest.mark.parametrize("target", ["..", "../../x", "./.", "a/../../b", "..%2f..", "ok.example"])
def test_snapshot_folder_name_cannot_climb(target: str) -> None:
    from adstxt_manager.monitor import _slug

    slug = _slug(target)
    assert slug and ".." not in slug and "/" not in slug and not slug.startswith(".")
