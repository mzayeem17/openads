"""Exact limits, layouts and advice: the details a "was it found?" test cannot see."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest

from inapp_ad_debugger import inspect_capture
from inapp_ad_debugger.capture import Capture, load_capture
from inapp_ad_debugger.models import Report

from .test_cases import APP, GAID, IDFA, MAX, TC, UNITY, ZERO, X, Y, ask, bids, charles, entry, gma, har, request, unity


def look(*entries: Any, **kw: Any) -> Report:
    return inspect_capture(har(list(entries)), **kw)


def cj(*items: Any) -> Capture:
    return load_capture(json.dumps(list(items)).encode())


def find(report: Report, code: str) -> Any:
    return next(f for f in report.findings if f.code == code)


def test_judgement_calls_are_marked() -> None:
    r = look(
        ask(True, device__ext=None),
        entry(Y, request(), ms=5000),
        unity(gdpr=None, gdprConsent=None),
        ask(user=None),
        ask(app__bundle=None),
    )
    judged = {"att-status-missing", "slow-response", "consent-not-passed"}
    assert {f.code for f in r.findings if f.assumption} == judged


def test_a_broken_address_does_not_stop_the_scan() -> None:
    r = look(entry("https://[bad/x"), ask())
    assert (r.requests, r.ad_requests) == (2, 1)


def test_which_status_is_a_failure() -> None:
    for status, outcome in ((399, "fill"), (400, "error"), (204, "fill")):
        assert look(entry(X, request(), status=status)).calls[0].outcome == outcome
    assert cj(charles() | {"response": {"status": 0}}).exchanges[0].status is None
    assert cj(charles() | {"response": {"status": 1}}).exchanges[0].status == 1


def test_times_in_seconds_milliseconds_and_text() -> None:
    for start in (1772445600, 1772445600000, "2026-03-02T10:00:00Z", "2026-03-02T11:00:00+01:00"):
        assert cj(charles(times={"start": start})).exchanges[0].started == 1772445600


def test_charles_details() -> None:
    cap = cj(charles(method=None, query="a=1&b=", scheme="http", actualPort=80), charles(actualPort=8443), {"host": 5})
    first, second = cap.exchanges
    assert (first.method, first.url, first.query) == (
        "GET",
        "http://bid.contoso-exchange.example/openrtb2/auction?a=1&b=",
        {"a": "1", "b": ""},
    )
    assert second.url.startswith("https://bid.contoso-exchange.example:8443/")
    assert cap.notes == []
    assert "no request or response bodies" in cj(charles() | {"request": {}, "response": {}}).notes[0]
    assert cj(charles(request={})).notes == [] == cj(charles() | {"response": {}}).notes
    tunnels = cj(charles(method="CONNECT"), charles(method="connect")).notes
    assert len(tunnels) == 1 and tunnels[0].startswith("2 HTTPS connections")


def test_bodies_that_cannot_be_read_are_left_out() -> None:
    def body(data: bytes, **headers: str) -> str | None:
        post = {"text": base64.b64encode(data).decode(), "encoding": "base64", "mimeType": "x/y"}
        ex = load_capture(har([entry(X, post=post, headers=headers)])).exchanges[0]
        assert ex.request_mime == "x/y"
        return ex.request_body

    assert body(b"\xff\xfe\x00\x01") is None
    assert body(b"plain", **{"Content-Encoding": "gzip"}) == "plain"
    headers = {"Content-Type": "text/json"}
    assert load_capture(har([entry(X, post={"text": "a"}, headers=headers)])).exchanges[0].request_mime == "text/json"


def test_form_values_survive_special_characters() -> None:
    params = [{"name": "title", "value": "Tom & Co=1+1"}, {"name": "package_name", "value": APP}]
    r = look(entry(MAX, post={"params": params}))
    assert r.calls[0].signals.bundle == APP
    assert (
        load_capture(har([entry(MAX, post={"params": params})])).exchanges[0].request_body.startswith("title=Tom+%26")
    )  # type: ignore[union-attr]


def test_field_reading_limits() -> None:
    def signals(**body: Any) -> Any:
        return look(entry(UNITY, body)).calls[0].signals

    assert signals(atts=3).atts == 3 and signals(atts=4).atts is None and signals(atts=0).atts == 0
    assert (
        signals(consent="C" * 10).consent_string == "malformed" and signals(consent="C" * 9).consent_string == "missing"
    )
    assert signals(consent=True).consent_string == "missing"
    deep: dict[str, Any] = {"bundle": APP}
    for _ in range(6):
        deep = {"a": deep}
    assert signals(**deep).bundle == APP and signals(a=deep).bundle is None
    assert signals(platform="android", os="ios").platform == "android"
    assert signals(bundle="123").platform == "ios"
    assert signals(js="afma-sdk-a-v1").sdk_version == "afma-sdk-a-v1" and signals(js="on").sdk_version is None
    assert signals(js="my-sdk", sdkVersion="4.1").sdk_version in ("my-sdk", "4.1")


def test_sdk_list_order_counts_and_versions() -> None:
    r = look(
        entry("https://t.appsflyer.com/x", {"a": 1}, "ok"),
        ask(),
        unity(),
        unity(at=0.3),
        entry("https://ads.vungle.com/api/v5/ads", {"x": 1}, "ok"),
        gma(),
        entry("https://config.unityads.unity3d.com/c", None, {"a": 1}),
    )
    assert [(s.name.split(" (")[0], s.role, s.requests, s.ad_requests, s.fills, s.known) for s in r.sdks] == [
        ("Google Mobile Ads", "mediation", 1, 1, 0, True),
        ("Unity Ads", "network", 3, 2, 0, True),
        ("Liftoff Monetize", "network", 1, 1, 0, True),
        ("contoso-exchange.example", "exchange", 1, 1, 1, False),
        ("AppsFlyer", "measurement", 1, 0, 0, True),
    ]
    assert r.sdks[0].version == "afma-sdk-a-v240"


@pytest.mark.parametrize(
    ("changes", "text"),
    [
        ({"device__ext": {"atts": 3}}, "allowed (ATT authorised)"),
        ({"device__ext": {"atts": 3}, "device__lmt": None}, "allowed (ATT authorised)"),
        ({"device__ext": None}, "allowed (LMT off)"),
        ({"device__ext": {"atts": 2}, "device__lmt": None}, "limited (LMT on or ATT denied)"),
        ({"device__ext": None, "device__lmt": None}, None),
    ],
)
def test_tracking_in_words(changes: dict[str, Any], text: str | None) -> None:
    got = look(ask(True, **changes)).app.tracking
    assert got == text if text else "allowed" not in got and "limited (" not in got


def test_a_pause_over_five_seconds_starts_a_new_ad_opportunity() -> None:
    # the first request takes 100 ms, so the pause runs from 0.1 s
    for at, sessions in ((5.1, 1), (5.2, 2)):
        r = look(ask(), entry(Y, request(), at=at))
        assert [s.n for s in r.sessions] == list(range(1, sessions + 1))
    r = look(entry(X, request(), at=20), entry(Y, request(), at=21))
    assert [s.offset_ms for s in r.sessions[0].steps] == [0, 1000] and r.sessions[0].at_ms == 0
    assert look(gma(), gma()).sessions[1].n == 2  # each mediation call is its own


def test_overlap_decides_bidding_or_waterfall() -> None:
    for at, mode in ((0.099, "bidding"), (0.1, "waterfall")):
        assert look(entry(X, request()), entry(Y, request(), at=at)).sessions[0].mode == mode


def test_session_results_in_words() -> None:
    failed = look(entry(X, request(), "x", status=500), entry(Y, request(), None, status=0, at=1))
    assert failed.sessions[0].result == "No fill: 2 networks asked, 2 failed"
    assert find(failed, "session-no-fill").message.startswith("1 of 1 ad opportunity ended with no fill (first: #1")
    assert look(entry(X, request(), None, status=204)).sessions[0].result == "No fill: 1 network asked"
    assert "network request" in look(gma()).sessions[0].result
    assert "fill unknown" in look(unity()).sessions[0].result
    unpriced = {"seatbid": [{"bid": [{"id": "1"}]}]}
    r = look(entry(X, request(), unpriced), entry(Y, request(), bids(0.7), at=1))
    assert r.sessions[0].result.startswith("Filled by fabrikam-exchange.example at 0.70")


def test_messages_carry_the_numbers() -> None:
    r = look(ask(), entry(Y, request(device__lmt=1, device__ifa=ZERO), ms=6543))
    assert "took more than 3 s (slowest 6.5 s)" in find(r, "slow-response").message
    lmt = find(r, "lmt-conflict")
    assert "fabrikam-exchange.example sent lmt=1" in lmt.message and lmt.request == 2
    low = find(look(entry(X, request(), bids(0.49))), "bid-below-floor")
    assert "bid 0.49 under the request's floor of 0.50 in 1 bid." in low.message
    assert look(ask(), ask(url=Y)).verdict == "Looks healthy: 2 ad requests to 2 SDKs, 1 of 1 ad opportunity filled."


def test_only_the_odd_bundle_is_blamed() -> None:
    ios = [ask(True), ask(True, Y), ask(True, UNITY, app__bundle="999"), ask(True, MAX, app__bundle="com.acme.puzzle")]
    found = [f for f in look(*ios).findings if f.code == "bundle-inconsistent"]
    assert [(f.network, f.request) for f in found] == [("Unity Ads", 3)]


def test_notes_only_when_they_apply() -> None:
    assert len(look(ask()).notes) == 2
    assert len(look(ask(), show_ids=True).notes) == 1
    assert look(ask(device__ifa=ZERO, device__lmt=1, id="x"), show_ids=True).notes[0].startswith("A capture shows")
    assert look(entry(X, request(device__ifa=ZERO, device__lmt=1), None, status=204)).notes == []


ADS = """contoso-exchange.example, 1, DIRECT
vungle.com, 77, DIRECT
google.com, pub-1, DIRECT
"""


def app_ads(tmp_path: Path, *entries: Any, text: str = ADS) -> Report:
    file = tmp_path / "app-ads.txt"
    file.write_text(text)
    return look(*entries, app_ads=str(file))


def test_app_ads_checks(tmp_path: Path) -> None:
    vungle = "https://rtb.ads.vungle.com/bid"
    chain = {"nodes": [{"asi": "www.contoso-exchange.example", "sid": "1"}, {"asi": "openx.com", "sid": "5"}]}
    body = request(source={"schain": chain})
    r = app_ads(tmp_path, entry(vungle, body), entry(vungle, body), unity(), gma())
    assert r.app_ads is not None and r.app_ads.records == 3
    assert r.app_ads.not_listed == ["Unity Ads"]
    assert sorted(r.app_ads.listed) == ["Google Mobile Ads (AdMob / Ad Manager)", "Liftoff Monetize (Vungle)"]
    found = [(f.severity, f.code, f.network, f.request, f.assumption) for f in r.findings if f.area == "app-ads"]
    assert found == [
        ("error", "seller-not-in-app-ads", "Liftoff Monetize (Vungle)", 1, False),
        ("warning", "network-not-in-app-ads", "Unity Ads", None, True),
        ("warning", "publisher-id-not-in-app-ads", "Liftoff Monetize (Vungle)", 1, True),
    ]
    assert "names seller 5 on openx.com" in find(r, "seller-not-in-app-ads").message
    ok = app_ads(tmp_path, entry(vungle, request(app__publisher={"id": "77"})))
    assert [f for f in ok.findings if f.area == "app-ads"] == []
    empty = app_ads(tmp_path, ask(), text="# nothing\n")
    assert find(empty, "app-ads-not-found").severity == "error"


def test_a_file_name_is_used_for_binary_sessions(tmp_path: Path) -> None:
    file = tmp_path / "session.chls"
    file.write_bytes(b"anything")
    assert "native Charles session" in inspect_capture(file).verdict


def test_masked_ids_keep_only_the_ends() -> None:
    assert look(ask()).calls[0].signals.ifa == f"{GAID[:4]}…{GAID[-4:]}"
    assert look(ask(True), show_ids=True).calls[0].signals.ifa == IDFA
    assert TC not in look(ask(), show_ids=True).model_dump_json()
