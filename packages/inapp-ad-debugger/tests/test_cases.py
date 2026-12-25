"""Known answers for app traffic captures.

Expected results were written from the HAR 1.2, OpenRTB 2.6, TCF and US Privacy specs before running the tool. Errors
and warnings must match exactly, so a missed problem and a false alarm both fail. `facts` are values the report must
state. `HELD_BACK` was first run after the bugs found by `FIRST` were fixed. scripts/scorecard.py makes the score.
"""

from __future__ import annotations

import base64
import gzip
import json
import zlib
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import pytest

from inapp_ad_debugger import inspect_capture
from inapp_ad_debugger.models import Report

GAID = "3f2b8c1e-7a4d-4e9b-9c6f-1d2e3a4b5c6d"
IDFA = "6D92078A-8246-4BA4-AE5B-76104861E7DC"
OTHER = "0b1c2d3e-4f50-4617-8293-a4b5c6d7e8f9"
ZERO = "00000000-0000-0000-0000-000000000000"
TC = "CPokAsAPokAsABEACBENC7CgAP_AAH_AAAqIHttf_X_fb3_j-_59_9t0eY1f9_7_v20zjgeds-8Nyd_X_L8X42M7vF36pq4KuR4Eu3LBIQ"
APP = "com.acme.puzzle"
X = "https://bid.contoso-exchange.example/openrtb2/auction"
Y = "https://rtb.fabrikam-exchange.example/bid"
GMA = "https://googleads.g.doubleclick.net/mads/gma"
MAX = "https://ms.applovin.com/1.0/mediate"
UNITY = "https://auction.unityads.unity3d.com/v6/games/1/requests"
ANDROID_UA = "Dalvik/2.1.0 (Linux; U; Android 14; Pixel 8 Build/UQ1A)"
IOS_UA = "Puzzle/3 CFNetwork/1494.0.7 Darwin/23.4.0"


@dataclass
class Case:
    capture: Any  # bytes, or entries for a HAR
    expect: str = ""  # every error and warning code, once each
    facts: dict[str, Any] = field(default_factory=dict)
    options: dict[str, Any] = field(default_factory=dict)


def request(ios: bool = False, **changes: Any) -> dict[str, Any]:
    """A healthy bid request. `changes` uses paths: device__ifa=None removes device.ifa."""
    doc: dict[str, Any] = {
        "id": "r1",
        "imp": [{"id": "1", "banner": {"w": 320, "h": 50}, "bidfloor": 0.5}],
        "app": {"bundle": "1234567890" if ios else APP, "ver": "3.1", "publisher": {"id": "p-1"}},
        "device": {"os": "iOS" if ios else "Android", "ifa": IDFA if ios else GAID, "lmt": 0},
        "regs": {"gdpr": 1},
        "user": {"consent": TC},
    }
    if ios:
        doc["device"]["ext"] = {"atts": 3}
    for path, value in changes.items():
        *parents, last = path.split("__")
        at = doc
        for p in parents:
            at = at.setdefault(p, {})
        if value is None:
            at.pop(last, None)
        else:
            at[last] = value
    return doc


def bids(*prices: float, cur: str = "USD") -> dict[str, Any]:
    return {"id": "r1", "cur": cur, "seatbid": [{"bid": [{"id": "b", "impid": "1", "price": p} for p in prices]}]}


def entry(
    url: str = X,
    body: Any = None,
    response: Any = "bid",
    *,
    at: float = 0,
    ms: float = 100,
    status: int = 200,
    **kw: Any,
) -> dict[str, Any]:
    """One HAR entry. `at` is in seconds."""
    if response == "bid":
        response = bids(1.2)
    text = "" if response is None else response if isinstance(response, str) else json.dumps(response)
    headers = [{"name": k, "value": v} for k, v in kw.pop("headers", {}).items()]
    req: dict[str, Any] = {"method": "GET", "url": url, "httpVersion": "HTTP/2", "headers": headers}
    if body is not None:
        text_body = body if isinstance(body, str) else json.dumps(body)
        req |= {"method": "POST", "postData": {"mimeType": "application/json", "text": text_body}}
    if "post" in kw:
        req |= {"method": "POST", "postData": kw.pop("post")}
    content = {"size": len(text), "mimeType": "application/json", "text": text} | kw.pop("content", {})
    return {
        "startedDateTime": f"2026-03-02T10:{int(at) // 60:02d}:{at % 60:06.3f}Z",
        "time": ms,
        "request": req,
        "response": {"status": status, "headers": kw.pop("response_headers", []), "content": content},
    } | kw


def har(entries: list[Any], creator: str = "WebInspector", version: str = "1.2") -> bytes:
    log = {"version": version, "creator": {"name": creator, "version": "1"}, "entries": entries}
    return json.dumps({"log": log}).encode()


def charles(body: Any = None, response: Any = None, **changes: Any) -> dict[str, Any]:
    """One request of a Charles JSON session (.chlsj)."""
    ok = json.dumps(bids(1.2) if response is None else response)
    return {
        "status": "COMPLETE",
        "method": "POST",
        "scheme": "https",
        "host": "bid.contoso-exchange.example",
        "actualPort": 443,
        "path": "/openrtb2/auction",
        "query": None,
        "times": {"start": "2026-03-02T10:00:00.000+01:00"},
        "durations": {"total": 120},
        "request": {
            "mimeType": "application/json",
            "header": {"headers": [{"name": "User-Agent", "value": ANDROID_UA}]},
            "body": {"text": json.dumps(request() if body is None else body), "charset": "UTF-8"},
        },
        "response": {"status": 200, "mimeType": "application/json", "body": {"text": ok}, "sizes": {"body": len(ok)}},
    } | changes


def ask(ios: bool = False, url: str = X, **changes: Any) -> dict[str, Any]:
    return entry(url, request(ios, **changes))


def gma(**changes: Any) -> dict[str, Any]:
    """A Google Mobile Ads request: everything is in the query string, and the answer is HTML."""
    q = {"msid": APP, "rdid": GAID, "is_lat": "0", "gdpr": "1", "gdpr_consent": TC, "js": "afma-sdk-a-v240"}
    q = {k: v for k, v in (q | changes).items() if v is not None}
    return entry(f"{GMA}?{urlencode(q)}", None, "<html>ad</html>", headers={"User-Agent": ANDROID_UA})


def unity(at: float = 0.2, response: Any = None, **changes: Any) -> dict[str, Any]:
    body = {
        "bundleId": APP,
        "gaid": GAID,
        "limitAdTracking": False,
        "gdpr": 1,
        "gdprConsent": TC,
        "platform": "android",
    }
    body = {k: v for k, v in (body | changes).items() if v is not None}
    return entry(UNITY, body, response or {"ad": "x"}, at=at)


b64 = lambda data: base64.b64encode(data).decode()  # noqa: E731
GOOD = json.dumps(request())
NO_FILL = "session-no-fill"

FIRST: dict[str, Case] = {
    # clean, in every layout
    "clean-chrome": Case([ask()], "", {"app.bundle": APP, "app.platform": "android", "ad_requests": 1}),
    "clean-ios": Case([ask(True)], "", {"app.platform": "ios", "app.bundle": "1234567890"}),
    "clean-proxyman": Case(har([ask()], "Proxyman"), "", {"source": "HAR 1.2 (Proxyman)"}),
    "clean-mitmproxy": Case(
        har([entry(X, post={"mimeType": "application/json", "text": GOOD, "params": []})], "mitmproxy")
    ),
    "clean-charles-har": Case(
        har(
            [entry(X, request(), None, content={"text": b64(json.dumps(bids(1.2)).encode()), "encoding": "base64"})],
            "Charles Proxy",
        ),
        "",
        {"sessions.0.filled": True},
    ),
    "clean-charles-json": Case(json.dumps([charles()]).encode(), "", {"source": "Charles JSON session"}),
    "clean-byte-order-mark": Case(b"\xef\xbb\xbf" + har([ask()]), "", {"ad_requests": 1}),
    "clean-charles-gzip": Case(
        json.dumps(
            [charles(request={"contentEncoding": "gzip", "body": {"encoded": b64(gzip.compress(GOOD.encode()))}})]
        ).encode(),
        "",
        {"app.bundle": APP},
    ),
    "clean-gzip-request": Case(
        [
            entry(
                X,
                post={"text": b64(gzip.compress(GOOD.encode())), "encoding": "base64"},
                headers={"Content-Encoding": "gzip"},
            )
        ],
        "",
        {"app.bundle": APP},
    ),
    "clean-google": Case(
        [gma()],
        "",
        {
            "app.bundle": APP,
            "app.platform": "android",
            "sessions.0.mediation": "Google Mobile Ads (AdMob / Ad Manager)",
        },
    ),
    "clean-google-settings-call": Case(
        [entry("https://googleads.g.doubleclick.net/getconfig/pubsetting?iu=ca-app-pub-1", None, {"status": 1}), gma()],
        "",
        {"ad_requests": 1},
    ),
    "clean-unity-json": Case([unity()], "", {"app.bundle": APP}),
    "clean-form-post": Case(
        [
            entry(
                MAX,
                post={
                    "mimeType": "application/x-www-form-urlencoded",
                    "params": [
                        {"name": k, "value": v}
                        for k, v in {
                            "package_name": APP,
                            "idfa": GAID,
                            "dnt": "0",
                            "gdpr": "1",
                            "consent_string": TC,
                            "platform": "android",
                        }.items()
                    ],
                },
            )
        ],
        "",
        {"app.bundle": APP},
    ),
    "clean-app-traffic-ignored": Case(
        [entry("https://api.acme.example/levels", None, {"a": 1}), ask()], "", {"ad_requests": 1}
    ),
    "clean-measurement": Case(
        [entry("https://t.appsflyer.com/api/v6/event", {"x": 1}, "ok"), ask()], "", {"ad_requests": 1}
    ),
    "clean-limited-android": Case([ask(device__ifa=ZERO, device__lmt=1)], "", {"app.advertising_id": "zeroed"}),
    "clean-ios-att-denied": Case([ask(True, device__ifa=ZERO, device__ext={"atts": 2})]),
    "clean-gdpr-off": Case([ask(regs={"gdpr": 0}, user=None)], "", {"app.gdpr": "does not apply"}),
    "clean-ext-privacy": Case([ask(regs={"ext": {"gdpr": 1}}, user={"ext": {"consent": TC}})]),
    "clean-us-privacy": Case([ask(regs={"us_privacy": "1YNN"}, user=None)]),
    "clean-gpp": Case([ask(regs={"gpp": "DBABMA~CPX", "gpp_sid": [2]}, user=None)]),
    "clean-two-sdks": Case([ask(), ask(url=Y)], "", {"ad_requests": 2}),
    "clean-store-url": Case([ask(app__storeurl=f"https://play.google.com/store/apps/details?hl=en&id={APP}")]),
    "clean-ios-store-url": Case(
        [ask(True, app__storeurl="https://apps.apple.com/us/app/acme-puzzle/id1234567890?mt=8")]
    ),
    "clean-lookalike-host": Case(
        [entry("https://notapplovin.com/1.0/mediate", {"a": 1}, "x"), ask()], "", {"ad_requests": 1}
    ),
    # the capture itself
    "empty": Case([], "empty-capture"),
    "no-ads": Case([entry("https://api.acme.example/x", None, {})], "no-ad-requests"),
    "not-json": Case(b"hello", facts={"ok": False, "source": "unknown"}),
    "charles-binary": Case(b"\xac\xed\x00\x05sr", facts={"ok": False}),
    "other-json": Case(b'{"a": 1}', facts={"ok": False}),
    "cut-off": Case(har([ask()])[:-40], facts={"ok": False}),
    # advertising ID
    "ifa-gone": Case([ask(device__ifa=None)], "ifa-missing"),
    "ifa-blank": Case([ask(device__ifa="")], "ifa-missing"),
    "ifa-zero-lmt-0": Case([ask(device__ifa=ZERO)], "ifa-zeroed"),
    "ifa-hash": Case([ask(device__ifa="5f4dcc3b5aa765d61d8327deb882cf99")], "ifa-invalid"),
    "ifa-with-lmt": Case([ask(device__lmt=1)], "ifa-with-lmt"),
    "ifa-att-denied": Case([ask(True, device__ext={"atts": 2})], "ifa-with-att-denied"),
    "ifa-child": Case([ask(regs__coppa=1)], "coppa-with-ifa"),
    "ifa-http": Case([ask(url=X.replace("https", "http"))], "ifa-cleartext cleartext-request"),
    "two-ids": Case([ask(), ask(url=Y, device__ifa=OTHER)], "ifa-inconsistent"),
    "lmt-disagree": Case([ask(), ask(url=Y, device__lmt=1, device__ifa=ZERO)], "lmt-conflict"),
    "google-lat-with-id": Case([gma(is_lat="1")], "ifa-with-lmt"),
    "unity-no-id": Case([unity(gaid=None, limitAdTracking=None)], "ifa-missing"),
    # consent
    "no-tc-string": Case([ask(user=None)], "consent-string-missing"),
    "old-tc-string": Case([ask(user__consent="BOEFEAyOEFEAyAHABDENAI4AAAB9vABAASA")], "consent-string-malformed"),
    "gdpr-disagree": Case([ask(), ask(url=Y, regs={"gdpr": 0}, user=None)], "gdpr-conflict"),
    "one-sdk-not-told": Case([ask(), ask(url=Y, regs=None, user=None)], "consent-not-passed"),
    "us-privacy-wrong": Case([ask(regs={"us_privacy": "2YNN"}, user=None)], "us-privacy-malformed"),
    "gpp-no-section": Case([ask(regs={"gpp": "DBABMA~CPX"}, user=None)], "gpp-without-sid"),
    # bundle
    "no-bundle": Case([ask(app__bundle=None)], "bundle-missing"),
    "ios-name-bundle": Case([ask(True, app__bundle="com.acme.puzzle")], "ios-bundle-not-numeric"),
    "store-other-app": Case(
        [ask(app__storeurl="https://play.google.com/store/apps/details?id=com.acme.other")], "store-url-mismatch"
    ),
    "debug-bundle": Case([ask(), ask(), ask(url=Y, app__bundle="com.acme.puzzle.dev")], "bundle-inconsistent"),
    "not-my-bundle": Case([ask()], "bundle-mismatch", options={"bundle": "com.acme.other"}),
    # delivery
    "server-error": Case([entry(X, request(), "x", status=500)], f"request-failed {NO_FILL}"),
    "blocked": Case([entry(X, request(), None, status=0)], f"request-failed {NO_FILL}"),
    "no-bid-204": Case([entry(X, request(), None, status=204)], NO_FILL),
    "no-bid-empty-seats": Case([entry(X, request(), {"id": "r1", "seatbid": []})], NO_FILL),
    "no-bid-reason": Case([entry(X, request(), {"id": "r1", "nbr": 2})], NO_FILL, {"calls.0.no_bid_reason": 2}),
    "slow": Case([entry(X, request(), ms=4200)], "slow-response"),
    "under-floor": Case([entry(X, request(), bids(0.3))], NO_FILL, {"sessions.0.filled": False}),
    "best-bid": Case(
        [entry(X, request(), bids(0.7, 2.5, 1.1, cur="EUR"))],
        "",
        {"sessions.0.result": "Filled by contoso-exchange.example at 2.50 EUR"},
    ),
    "waterfall": Case(
        [gma(), entry(X, request(), None, status=204, at=1), entry(Y, request(), at=2)],
        "",
        {"sessions.0.mode": "waterfall", "sessions.0.result": "Filled by fabrikam-exchange.example at 1.20 USD"},
    ),
    "two-screens": Case([ask(), entry(Y, request(), at=30)], "", {"sessions.1.filled": True}),
}

HELD_BACK: dict[str, Case] = {
    # clean
    "clean-ios-chrome-har-1.1": Case(har([ask(True)], version="1.1"), "", {"source": "HAR 1.1 (WebInspector)"}),
    "clean-ios-from-user-agent": Case([ask(True, device__os=None, device__ua=IOS_UA)], "", {"app.platform": "ios"}),
    "clean-android-header-only": Case([ask(device__os=None) | {}], "", {"app.bundle": APP}),
    "clean-lower-case-idfa": Case([ask(True), ask(True, Y, device__ifa=IDFA.lower())]),
    "clean-lmt-true": Case([ask(device__ifa=ZERO, device__lmt=True)]),
    "clean-lmt-no-id": Case([ask(device__ifa=None, device__lmt=1)], "", {"app.advertising_id": "not seen"}),
    "clean-att-not-asked": Case([ask(True, device__ifa=ZERO, device__ext={"atts": 0})], "", {"app.tracking": "ATT not asked yet"}),
    "clean-att-restricted": Case([ask(True, device__ifa=None, device__ext={"atts": 1})]),
    "clean-child-no-id": Case([ask(regs__coppa=1, device__ifa=None)]),
    "clean-us-privacy-dashes": Case([ask(regs={"us_privacy": "1---"}, user=None)]),
    "clean-us-privacy-ext": Case([ask(regs={"ext": {"us_privacy": "1YYN"}}, user=None)]),
    "clean-gpp-ext": Case([ask(regs={"ext": {"gpp": "DBABMA~CPX", "gpp_sid": [6, 7]}}, user=None)]),
    "clean-tc-with-segments": Case([ask(user__consent=TC + ".YAAAAAAAAAAA")]),
    "clean-gdpr-text": Case([ask(regs__gdpr="1")], "", {"app.gdpr": "applies"}),
    "clean-numeric-bundle-number": Case([ask(True, app__bundle=1234567890)], "", {"app.bundle": "1234567890"}),
    "clean-charles-encoded": Case(json.dumps([charles(request={"body": {"encoded": b64(GOOD.encode())}})]).encode(), "", {"app.bundle": APP}),
    "clean-charles-deflate": Case(
        json.dumps([charles(request={"contentEncoding": "deflate", "body": {"encoded": b64(zlib.compress(GOOD.encode()))}})]).encode(),
        "", {"app.bundle": APP},
    ),
    "clean-charles-http-port": Case(json.dumps([charles(actualPort=8443)]).encode(), "", {"calls.0.host": "bid.contoso-exchange.example"}),
    "clean-charles-tunnel-too": Case(json.dumps([charles(method="CONNECT", path=None), charles()]).encode(), "", {"requests": 1}),
    "clean-applovin-json": Case(
        [entry(MAX, {"app_info": {"package_name": APP}, "device_info": {"idfa": GAID, "dnt": False, "platform": "android"}, "gdpr": 1, "tc_string": TC}, {"ads": [1]})],
        "", {"app.bundle": APP, "sessions.0.mediation": "AppLovin MAX"},
    ),
    "clean-google-ios": Case(
        [gma(msid="1234567890", rdid=IDFA) | {}], "", {"app.bundle": "1234567890"},
    ),
    "clean-google-limited": Case([gma(rdid=None, is_lat="1")]),
    "clean-facebook-login": Case([entry("https://graph.facebook.com/v18.0/me", None, {"id": 1}), ask()], "", {"ad_requests": 1}),
    "clean-form-text": Case([entry(MAX, urlencode({"package_name": APP, "gaid": GAID, "gdpr": 1, "gdpr_consent": TC}))], "", {"app.bundle": APP}),
    "clean-entry-without-time": Case([{k: v for k, v in ask().items() if k != "startedDateTime"}], "", {"ad_requests": 1}),
    "clean-bad-entry-skipped": Case([None, {"request": {}}, ask()], "", {"requests": 1}),
    "clean-price-equals-floor": Case([entry(X, request(), bids(0.5))], "", {"sessions.0.filled": True}),
    "clean-three-seconds": Case([entry(X, request(), ms=3000)]),
    "clean-expected-bundle": Case([ask(), gma()], options={"bundle": APP}),
    # captures
    "xml": Case(b"<?xml version='1.0'?><charles-session/>", facts={"ok": False}),
    "charles-summary": Case(json.dumps([charles(request={}, response={"status": 200})]).encode(), "no-ad-requests"),
    "sdk-config-only": Case([entry("https://config.unityads.unity3d.com/webview/config.json", None, {"a": 1})], "no-ad-requests"),
    "empty-file": Case(b"", facts={"ok": False}),
    "har-without-entries": Case(b'{"log": {"version": "1.2"}}', facts={"ok": False}),
    # advertising ID
    "ifa-null-text": Case([ask(device__ifa="null")], "ifa-invalid"),
    "ifa-no-dashes": Case([ask(device__ifa=GAID.replace("-", ""))], "ifa-invalid"),
    "ifa-att-restricted": Case([ask(True, device__ext={"atts": 1})], "ifa-with-att-denied"),
    "ifa-att-not-asked": Case([ask(True, device__ext={"atts": 0})], "ifa-with-att-denied"),
    "ifa-lmt-text": Case([ask(device__lmt="1")], "ifa-with-lmt"),
    "ios-zero-no-reason": Case([ask(True, device__ifa=ZERO, device__ext=None)], "ifa-zeroed"),
    "google-id-gone": Case([gma(rdid=None)], "ifa-missing"),
    "google-http": Case([entry(GMA.replace("https", "http") + "?" + urlencode({"msid": APP, "rdid": GAID, "gdpr": 0}), None, "x")], "ifa-cleartext cleartext-request"),
    "unity-limited-with-id": Case([unity(limitAdTracking=True)], "ifa-with-lmt"),
    "unity-child": Case([unity(coppa=True)], "coppa-with-ifa"),
    "http-without-id": Case([ask(url=X.replace("https", "http"), device__ifa=ZERO, device__lmt=1)], "cleartext-request"),
    # consent
    "consent-word": Case([ask(user__consent="accepted-all")], "consent-string-malformed"),
    "google-no-tc": Case([gma(gdpr_consent=None)], "consent-string-missing"),
    "unity-not-told": Case([ask(), unity(gdpr=None, gdprConsent=None)], "consent-not-passed"),
    "us-privacy-short": Case([ask(regs={"us_privacy": "1YN"}, user=None)], "us-privacy-malformed"),
    "gpp-empty-section": Case([ask(regs={"gpp": "DBABMA~CPX", "gpp_sid": []}, user=None)], "gpp-without-sid"),
    # bundle
    "bundle-blank": Case([ask(app__bundle=" ")], "bundle-missing"),
    "ios-store-other": Case([ask(True, app__storeurl="https://apps.apple.com/app/id999")], "store-url-mismatch"),
    "expected-ios-bundle": Case([ask(True), ask(True, Y, app__bundle="111")], "bundle-mismatch", options={"bundle": "1234567890"}),
    "google-other-bundle": Case([ask(), ask(url=Y), gma(msid="com.acme.lite")], "bundle-inconsistent"),
    # delivery
    "not-found": Case([entry(X, request(), "x", status=404)], f"request-failed {NO_FILL}"),
    "one-fails-one-fills": Case([entry(X, request(), "x", status=503), entry(Y, request(), at=1)], "request-failed", {"sessions.0.filled": True}),
    "just-slow": Case([entry(X, request(), ms=3001)], "slow-response"),
    "empty-200": Case([entry(X, request(), None)], NO_FILL),
    "seat-without-bids": Case([entry(X, request(), {"seatbid": [{"bid": []}]})], NO_FILL),
    "parallel-bidding": Case([entry(X, request(), bids(1.0), at=0, ms=300), entry(Y, request(), bids(1.5), at=0.1, ms=300)], "",
                             {"sessions.0.mode": "bidding", "sessions.0.result": "Filled by fabrikam-exchange.example at 1.50 USD"}),
    "floor-beats-price": Case([entry(X, request(imp=[{"id": "1", "bidfloor": 3}]), bids(2.9), at=0), entry(Y, request(), bids(0.6), at=1)], "",
                              {"sessions.0.result": "Filled by fabrikam-exchange.example at 0.60 USD"}),
    "one-of-two-screens-empty": Case([ask(), entry(Y, request(), None, status=204, at=40)], NO_FILL, {"sessions.0.filled": True, "sessions.1.filled": False}),
    "unreadable-answer": Case([unity()], "", {"sessions.0.filled": False}),
    "video-rewarded": Case([entry(X, request(imp=[{"id": "1", "video": {"w": 1}, "rwdd": 1, "instl": 1}]))], "", {"calls.0.formats": ["video", "interstitial", "rewarded"]}),
}  # fmt: skip


def fact(report: Report, path: str) -> Any:
    at: Any = report
    for part in path.split("."):
        at = at[int(part)] if part.isdigit() else getattr(at, part)
    return at


def check(case: Case) -> None:
    data = case.capture if isinstance(case.capture, bytes) else har(case.capture)
    report = inspect_capture(data, **case.options)
    found = [f for f in report.findings if f.severity != "info"]
    assert {f.code for f in found} == set(case.expect.split()), found
    assert {k: fact(report, k) for k in case.facts} == case.facts
    if "ok" not in case.facts:
        assert report.ok == (not any(f.severity == "error" for f in found)), report.verdict


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str) -> None:
    check(FIRST[name])


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str) -> None:
    check(HELD_BACK[name])
