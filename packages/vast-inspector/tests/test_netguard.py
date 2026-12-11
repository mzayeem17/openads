"""The network guard: only the public internet, on every hop."""

from __future__ import annotations

import httpx
import pytest

from vast_inspector.fetch import Fetcher
from vast_inspector.netguard import blocked_reason, is_public_ip, peer_blocked, system_resolver


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.8",
        "172.16.4.1",
        "192.168.1.1",
        "169.254.169.254",  # cloud metadata
        "100.64.0.1",  # carrier-grade NAT
        "0.0.0.0",
        "::1",
        "fe80::1",
        "fd00::1",
        "::ffff:127.0.0.1",  # IPv4-mapped loopback
        "2002:7f00:1::",  # 6to4 around 127.0.0.1
        "224.0.0.1",
        "not-an-ip",
    ],
)
def test_non_public_addresses(address: str) -> None:
    assert not is_public_ip(address)


@pytest.mark.parametrize("address", ["93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946", "[2606:4700::1111]"])
def test_public_addresses(address: str) -> None:
    assert is_public_ip(address)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/x",
        "http://LOCALHOST./x",
        "http://printer.local/x",
        "http://db.internal/x",
        "http://127.0.0.1/x",
        "http://[::ffff:10.0.0.1]/x",
        "http://169.254.169.254/latest/meta-data/",
        "http:///x",
    ],
)
def test_blocked_without_lookup(url: str) -> None:
    assert blocked_reason(url, resolve=None)


def test_name_that_resolves_to_a_private_address_is_blocked() -> None:
    why = blocked_reason("https://ads.partner.example/vast", resolve=lambda host: ["93.184.216.34", "10.0.0.5"])
    assert why and "10.0.0.5" in why


def test_numeric_host_forms_go_through_the_lookup() -> None:
    # "2130706433" is 127.0.0.1 to the operating system's resolver.
    assert blocked_reason("http://2130706433/x", resolve=lambda host: ["127.0.0.1"])


def test_public_name_and_unresolvable_name_pass() -> None:
    assert blocked_reason("https://ads.partner.example/vast", resolve=lambda host: ["93.184.216.34"]) is None

    def fails(host: str) -> list[str]:
        raise OSError("no such host")

    assert blocked_reason("https://nowhere.example/", resolve=fails) is None
    assert blocked_reason("https://made-up.example/", resolve=None) is None


def test_system_resolver_reads_loopback() -> None:
    assert not any(is_public_ip(a) for a in system_resolver("localhost"))


class _Stream:
    def __init__(self, addr: object) -> None:
        self.addr = addr

    def get_extra_info(self, name: str) -> object:
        return self.addr


def test_peer_check(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(var, raising=False)
    inside = httpx.Response(200, extensions={"network_stream": _Stream(("192.168.0.9", 80))})
    outside = httpx.Response(200, extensions={"network_stream": _Stream(("93.184.216.34", 443))})
    assert "192.168.0.9" in (peer_blocked(inside) or "")
    assert peer_blocked(outside) is None
    assert peer_blocked(httpx.Response(200)) is None
    monkeypatch.setenv("HTTPS_PROXY", "http://10.0.0.1:3128")
    assert peer_blocked(inside) is None  # behind a proxy the peer is the proxy


def _client(handler: object) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def test_redirect_to_a_private_address_is_refused() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})

    r = Fetcher(_client(handler)).get("https://ads.partner.example/vast")
    assert r.error and "Refused" in r.error and r.body == b""
    assert seen == ["https://ads.partner.example/vast"]


def test_redirects_are_followed_and_capped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/a":
            return httpx.Response(301, headers={"location": "/b"})
        if request.url.path == "/b":
            return httpx.Response(200, text="<VAST/>")
        return httpx.Response(302, headers={"location": "/loop"})

    f = Fetcher(_client(handler))
    assert f.get("https://ads.partner.example/a").body == b"<VAST/>"
    assert "redirects" in (f.get("https://ads.partner.example/loop").error or "")
    assert "http(s)" in (
        Fetcher(_client(lambda r: httpx.Response(302, headers={"location": "file:///etc/passwd"})))
        .get("https://x.example/")
        .error
        or ""
    )


def test_lookup_is_used_when_given() -> None:
    f = Fetcher(_client(lambda r: httpx.Response(200, text="secret")), resolve=lambda host: ["127.0.0.1"])
    r = f.get("https://rebind.partner.example/")
    assert r.error and "127.0.0.1" in r.error and r.body == b""


def test_peer_address_is_checked_after_connecting(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(var, raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="secret", extensions={"network_stream": _Stream(("10.0.0.5", 80))})

    r = Fetcher(_client(handler)).get("https://rebind.partner.example/")
    assert r.error and "10.0.0.5" in r.error and r.body == b""
    assert Fetcher(_client(handler), allow_private=True).get("https://rebind.partner.example/").body == b"secret"


def test_slow_response_is_cut_off() -> None:
    r = Fetcher(_client(lambda r: httpx.Response(200, text="x" * 10)), max_seconds=-1).get("https://slow.example/")
    assert r.timed_out and "stopped reading" in (r.error or "")
