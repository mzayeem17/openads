import pytest

from adstxt_manager.domains import app_ads_hosts, app_ads_urls, hostname, is_domain, is_root, is_under, root_domain


@pytest.mark.parametrize(
    ("target", "host"),
    [
        ("Example.COM", "example.com"),
        ("https://www.example.com/ads.txt", "www.example.com"),
        ("http://example.com:8080/x", "example.com"),
        ("example.com/path", "example.com"),
        ("example.com.", "example.com"),
    ],
)
def test_hostname(target: str, host: str) -> None:
    assert hostname(target) == host


@pytest.mark.parametrize("name", ["example.com", "a-b.example.co.uk", "xn--bcher-kva.example"])
def test_is_domain_ok(name: str) -> None:
    assert is_domain(name)


@pytest.mark.parametrize("name", ["", "localhost", "-bad.example", "bad-.example", "a..b", "has space.com", "a_b.com"])
def test_is_domain_bad(name: str) -> None:
    assert not is_domain(name)


def test_root_domain_and_helpers() -> None:
    assert root_domain("www.news.example.co.uk") == "example.co.uk"
    assert root_domain("a.b.example.com") == "example.com"
    assert is_root("example.com")
    assert not is_root("www.example.com")
    assert is_under("a.example.com", "example.com")
    assert is_under("example.com", "example.com")
    assert not is_under("badexample.com", "example.com")


# IAB app-ads.txt 1.0 Appendix: developer URL canonicalisation.
@pytest.mark.parametrize(
    ("url", "hosts"),
    [
        ("https://example.com/path", ["example.com"]),
        ("https://www.example.com", ["example.com"]),
        ("https://m.example.com", ["example.com"]),
        ("https://subdomain.example.com", ["subdomain.example.com", "example.com"]),
        ("https://another.subdomain.example.com", ["subdomain.example.com", "example.com"]),
        ("https://www.subdomain.example.com", ["subdomain.example.com", "example.com"]),
        ("https://another.sub.example.co.uk/x", ["sub.example.co.uk", "example.co.uk"]),
    ],
)
def test_app_ads_hosts(url: str, hosts: list[str]) -> None:
    assert app_ads_hosts(url) == hosts


def test_app_ads_urls() -> None:
    assert app_ads_urls("https://sub.example.com") == [
        "https://sub.example.com/app-ads.txt",
        "https://example.com/app-ads.txt",
    ]
