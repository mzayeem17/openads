"""Exact limits, wording and slow input: the details a "was it found?" test cannot see."""

from __future__ import annotations

import time
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from creative_safety_scanner import ThreatChecker, scan_source
from creative_safety_scanner.blocklist import GAM_MAX, how_to_use
from creative_safety_scanner.landing import follow_all
from creative_safety_scanner.models import Finding, Report
from creative_safety_scanner.netguard import blocked_reason, is_public_ip

from .conftest import codes, cpu, event, nav, popup, req, run, trace, web

MB = 1024 * 1024
V = "https://media.northwind-video.example/v.mp4"
GOOD = popup("https://www.contoso-travel.example/offer", "click")


def find(r: Any, code: str) -> Finding:
    return next(f for f in r.findings if f.code == code)


def heavy(r: Report) -> set[str]:
    return {c for c in codes(r) if "heavy" in c}


@pytest.mark.parametrize(
    ("size", "code"),
    [(2 * MB, None), (2 * MB + 1, "network-heavy"), (4 * MB, "network-heavy"), (4 * MB + 1, "heavy-ad-network")],
)
def test_network_limits(size: int, code: str | None) -> None:
    r = run(trace(requests=[req(V, bytes=size - 1), req(V + "?2", bytes=1)], popups=[GOOD]))
    assert heavy(r) == ({code} if code else set())
    if code == "heavy-ad-network":
        assert find(r, code).subject == V


@pytest.mark.parametrize(
    ("points", "length", "code"),
    [
        ([(30_000, 15_000)], 40_000, None),
        ([(30_000, 15_001)], 40_000, "heavy-ad-cpu-peak"),
        ([(i * 10_000, i * 4_000) for i in range(1, 16)], 150_000, None),
        ([(i * 10_000, i * 4_000) for i in range(1, 16)] + [(151_000, 60_001)], 151_000, "heavy-ad-cpu-total"),
        ([(4_000, 2_000)], 4_000, "heavy-ad-cpu-pace"),
        ([(4_000, 2_000)], 4_001, None),
        ([(3_000, 1_999)], 3_000, None),
    ],
)
def test_cpu_limits(points: list[tuple[float, float]], length: int, code: str | None) -> None:
    r = run(trace(cpu=cpu(*points), duration_ms=length, popups=[GOOD]))
    assert heavy(r) == ({code} if code else set())


def test_the_numbers_in_the_messages() -> None:
    r = run(trace(cpu=cpu((200_000, 90_000)), duration_ms=200_000, popups=[GOOD]))
    assert "used 90 s of main-thread time" in find(r, "heavy-ad-cpu-total").message
    r = run(trace(cpu=cpu((8_000, 5_000)), requests=[req(V, bytes=5 * MB)], popups=[GOOD]))
    assert "busy for 5.0 s of the 8 s scan (62%)" in find(r, "heavy-ad-cpu-pace").message
    assert "loaded 5.0 MB in 8 s" in find(r, "heavy-ad-network").message
    for size, text in ((MB, "1.0 MB"), (MB - 1024, "1023 KB"), (2048, "2 KB")):
        assert f", {text}, no forced" in run(trace(requests=[req(V, bytes=size)], popups=[GOOD])).verdict


def test_count_limits() -> None:
    for n, many in ((100, False), (101, True)):
        r = run(trace(requests=[req(f"{V}?{i}") for i in range(n)], popups=[GOOD]))
        assert ("many-requests" in codes(r)) == many
    for n, trap in ((2, False), (3, True)):
        assert ("history-hijack" in codes(run(trace(events=[event("history", count=n)], popups=[GOOD])))) == trap
    for workers, cpu_ms, mining in ((1, 3_999, False), (1, 4_000, True), (2, 0, True), (0, 8_000, False)):
        events = [event("wasm")] + ([event("worker", "blob:x", count=workers)] if workers else [])
        assert ("mining-hint" in codes(run(trace(events=events, cpu=cpu((8_000, cpu_ms)), popups=[GOOD])))) == mining


def test_failed_calls() -> None:
    for status, failed, reported in (
        (399, None, False),
        (400, None, True),
        (None, "net::ERR_FAILED", True),
        (None, "blocked: offline scan", False),
        (None, None, False),
    ):
        r = run(trace(requests=[req(V, status=status, failed=failed)], popups=[GOOD]))
        assert ("failed-requests" in codes(r)) == reported, (status, failed)


def test_only_real_downloads_count() -> None:
    for url, kw, bad in (
        ("https://a.example/x", {"mime": "application/x-msi"}, True),
        ("https://a.example/x.PKG#top", {}, True),
        ("https://a.example/x?f=a.exe", {}, False),
        ("https://a.example/x", {"mime": "application/octet-stream", "resource_type": "fetch"}, False),
    ):
        assert ("download-attempt" in codes(run(trace(requests=[req(url, **kw)], popups=[GOOD])))) == bad, url


def test_insecure_calls_are_listed_once() -> None:
    urls = [f"http://h{i}.fabrikam-ads.example/i" for i in range(5)]
    dup = event("mixed-content", urls[0])
    r = run(trace(requests=[req(u) for u in urls], events=[dup, event("mixed-content", "")], popups=[GOOD]))
    assert "5 calls went" in find(r, "insecure-request").message and "and others" in find(r, "insecure-request").message
    r = run(trace(requests=[req(u) for u in urls[:4]], popups=[GOOD]))
    assert (
        "4 calls went" in find(r, "insecure-request").message
        and "and others" not in find(r, "insecure-request").message
    )


def test_long_urls_are_cut_to_the_limit() -> None:
    for extra, cut in ((0, False), (1, True)):
        url = "https://tds.fabrikam-ads.example/" + "a" * (110 - 33 + extra)
        message = find(run(trace(navigations=[nav(url)], clicked=False)), "auto-redirect").message
        assert (url in message) != cut
        assert not cut or url[:109] + "… " in message


def test_what_the_click_settles_and_what_it_does_not() -> None:
    top = "<script>top.location = 'https://www.contoso-travel.example/'</script>"
    app = "<a href='market://details?id=x'>Get</a>"

    def left(source: str, **click: Any) -> set[str]:
        navs = [nav(click.pop("url"), phase="click", **click)] if click else []
        return codes(run(trace(navigations=navs, popups=[GOOD]), static=scan_source(source))) - {"popunder-pattern"}

    web_url, store = "https://www.contoso-travel.example/", "market://details?id=x"
    assert left(top) == left(top, url=web_url, target="frame") == left(top, url=store) == {"top-navigation-in-source"}
    assert left(top, url=web_url) == set() == left(app, url=store)
    assert left(app) == left(app, url=web_url) == {"app-link-in-source"}


def test_the_block_list_names_every_hop_of_a_forced_popup() -> None:
    first, last = "https://go.fabrikam-ads.example/1", "https://prize.tailspin.example/2"
    r = run(trace(popups=[popup(first)], chains={first: [first, last]}, clicked=False))
    assert set(r.block) == {"fabrikam-ads.example", "tailspin.example"}
    assert all("forced redirect or pop-up" in why for why in r.block.values())
    app = run(trace(popups=[popup("market://details?id=x")], clicked=False))
    assert app.block == {} and app.domains == []
    r = run(trace(popups=[popup(first), popup(last, "click")]))
    assert r.block["tailspin.example"].startswith("click URL of an unsafe creative (popup on load)")


def test_ok_and_rating_go_together() -> None:
    review = run(trace(events=[event("vibrate")], popups=[GOOD]))
    assert (review.ok, review.rating) == (True, "review") and review.verdict.startswith(
        "Needs review: 1 warning. First"
    )
    fails = run(trace(requests=[req("http://a.example/")], popups=[GOOD]))
    assert (fails.ok, fails.rating) == (False, "fails")


# --- reading the source --------------------------------------------------------------------------------------------


def test_obfuscation_counts() -> None:
    for n, severity in ((2, None), (3, "info"), (7, "info"), (8, "warning")):
        found = scan_source("<script>" + "eval(x);" * n + "</script>").findings
        assert [f.severity for f in found] == ([severity] if severity else [])


def test_insecure_urls_in_source() -> None:
    def urls(source: str) -> list[str]:
        return [
            f.message.split("insecure ")[1].split(" (")[0]
            for f in scan_source(source).findings
            if "insecure-url" in f.code
        ]

    assert urls("<img src='http://a.example/1'>") == ["URL"]
    assert urls("<img src='http://a.example/1'><img src='http://a.example/2'>") == ["URLs"]
    assert urls("<script><!--\nnew Image().src='http://a.example/1'\n//--></script>") == ["URL"]
    assert urls("<input accept='image/*'><img src='http://a.example/1'>") == ["URL"]
    assert urls("<img src='//a.example/x'><img src='http://a.example/1'>") == ["URL"]
    assert urls("<!-- http://a.example --><script>/* http://a.example */ // http://a.example\n</script>") == []


def test_a_plain_http_link_is_a_landing_problem_even_without_a_browser() -> None:
    r = run(None, static=scan_source("<a href='http://www.contoso-travel.example/'>Go</a>"))
    assert codes(r) == {"insecure-landing"} and r.rating == "review"


def test_dialogs_are_looked_for_in_code_only() -> None:
    for source, bad in (
        ("<b>Price alert (new)</b>", False),
        ("<b onclick=alert(1)>x</b>", True),
        ("<a href=\"javascript:confirm('x')\">x</a>", True),
        ("<script>prompt('x')", True),
        ("alert('a bare script file')", True),
    ):
        assert ("dialog-in-source" in {f.code for f in scan_source(source).findings}) == bad, source


@pytest.mark.parametrize(
    "unit", ["<!--", "/*", "//", "<a ", "<script ", "<script>", "<meta ", "<a href='", " onx='", "https://"]
)
def test_hostile_source_is_read_quickly(unit: str) -> None:
    start = time.perf_counter()
    scan_source(unit * (300_000 // len(unit)))
    assert time.perf_counter() - start < 3  # "<a " once took over a minute


@given(st.text())
def test_any_text_is_read(text: str) -> None:
    for source in (text, f"<script>{text}</script>", f"<a href='{text}'>"):
        scan_source(source)


# --- lists, links and private addresses ----------------------------------------------------------------------------


def test_private_addresses_in_every_spelling() -> None:
    for ip in ("::ffff:10.0.0.1", "2002:7f00:1::", "fe80::1%en0", "100.64.0.1", "0.0.0.0", "224.0.0.1", "[::1]", "x"):
        assert not is_public_ip(ip), ip
    for ip in ("8.8.8.8", "::ffff:8.8.8.8", "2606:4700::1111"):
        assert is_public_ip(ip), ip
    assert blocked_reason("http://[fe80::1%25en0]/", resolve=None) and blocked_reason("http://[bad", resolve=None)


def test_only_eight_links_are_followed() -> None:
    urls = [f"https://a.example/{i}" for i in range(10)]
    assert list(follow_all(urls + urls, web({}))) == urls[:8]


def test_large_lookups_are_split_and_the_cut_is_said() -> None:
    asked: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            asked.append(len(request.url.params.get_list("urls")))
            return httpx.Response(200, json={})
        return httpx.Response(200, json={"query_status": "no_results"})

    def check(n: int, **keys: str) -> list[str]:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            return ThreatChecker(client=client, **keys).check([f"h{i}.example" for i in range(n)])[1].errors

    check(101, safe_browsing_key="k")
    assert asked == [50, 50, 1]
    assert check(40, urlhaus_key="k") == [] and "first 40 of 41" in check(41, urlhaus_key="k")[0]


def test_the_ad_manager_limit_is_mentioned_only_when_passed() -> None:
    assert "Only the first" not in how_to_use("gam", GAM_MAX) and "Only the first" in how_to_use("gam", GAM_MAX + 1)
