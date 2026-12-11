import base64
import gzip
import json

import pytest

from inapp_ad_debugger import CaptureError, inspect_capture, load_capture

from .conftest import TIDE, bid, har


def test_har_is_read() -> None:
    cap = load_capture(har(bid(), bid(200)), "x.har")
    assert cap.source.startswith("HAR") and len(cap.exchanges) == 2
    ex = cap.exchanges[0]
    assert ex.index == 1 and ex.method == "POST" and ex.host == "tidewater-x.example" and ex.status == 200
    assert ex.request_body and '"bundle"' in ex.request_body and ex.duration_ms == 100


def test_har_accepts_text_and_skips_entries_without_a_url() -> None:
    doc = json.loads(har(bid()))
    doc["log"]["entries"] += [{"request": {}}, "junk"]
    cap = load_capture(json.dumps(doc))
    assert len(cap.exchanges) == 1 and any("2 HAR entries" in n for n in cap.notes)


def test_har_base64_gzip_body_and_form_params() -> None:
    body = json.dumps({"app": {"bundle": "com.acme.puzzle"}, "imp": [{"id": "1"}], "device": {}}).encode()
    entry = {
        "startedDateTime": "2026-12-01T10:00:00.000Z",
        "time": 50,
        "request": {
            "method": "POST",
            "url": TIDE,
            "headers": [{"name": "Content-Encoding", "value": "gzip"}],
            "postData": {
                "mimeType": "application/json",
                "text": base64.b64encode(gzip.compress(body)).decode(),
                "encoding": "base64",
            },
        },
        "response": {
            "status": 204,
            "content": {"text": base64.b64encode(b"\xff\xfe\x00").decode(), "encoding": "base64"},
        },
    }
    form = {
        "startedDateTime": "2026-12-01T10:00:01.000Z",
        "request": {
            "method": "post",
            "url": "https://brightpath-ads.example/ad",
            "postData": {"params": [{"name": "gaid", "value": "x"}, {"name": "gdpr", "value": "1"}]},
        },
        "response": {"status": 0, "content": {"text": "!!notbase64", "encoding": "base64"}},
    }
    cap = load_capture(json.dumps({"log": {"entries": [entry, form]}}))
    a, b = cap.exchanges
    assert a.request_body is not None and "com.acme.puzzle" in a.request_body and a.response_body is None
    assert b.request_body == "gaid=x&gdpr=1" and b.status is None and b.method == "POST"


def charles(**over: object) -> dict[str, object]:
    item: dict[str, object] = {
        "status": "COMPLETE",
        "method": "POST",
        "scheme": "https",
        "host": "tidewater-x.example",
        "port": 443,
        "path": "/openrtb2/auction",
        "query": "v=1",
        "times": {"start": "2026-12-01T10:00:00.000+00:00"},
        "durations": {"total": 140},
        "request": {
            "mimeType": "application/json",
            "header": {"headers": [{"name": "User-Agent", "value": "Dalvik"}]},
            "body": {
                "text": json.dumps(
                    {
                        "app": {"bundle": "com.acme.puzzle"},
                        "imp": [{"id": "1"}],
                        "device": {"ifa": "3f2b8c1e-5d47-4a9b-8e21-7c6f0a1b2d3e"},
                    }
                )
            },
        },
        "response": {
            "status": 200,
            "mimeType": "application/json",
            "sizes": {"body": 20},
            "body": {"encoded": base64.b64encode(b'{"seatbid":[{"bid":[{"price":1.5}]}]}').decode()},
        },
    }
    item.update(over)
    return item


def test_charles_json_session() -> None:
    tunnel = {"method": "CONNECT", "host": "pinned.example", "port": 443}
    other = charles(scheme="http", port=8080, actualPort=8080, query=None, request={}, response={})
    cap = load_capture(json.dumps([charles(), tunnel, other, {"nohost": 1}, 5]), "s.chlsj")
    assert cap.source == "Charles JSON session" and len(cap.exchanges) == 2
    a, b = cap.exchanges
    assert a.url == "https://tidewater-x.example/openrtb2/auction?v=1" and a.duration_ms == 140
    assert a.response_body is not None and "seatbid" in a.response_body
    assert b.url == "http://tidewater-x.example:8080/openrtb2/auction"
    assert any("CONNECT" in n for n in cap.notes)
    report = inspect_capture(json.dumps([charles()]))
    assert report.ad_requests == 1 and report.app.bundle == "com.acme.puzzle"


def test_charles_summary_without_bodies_is_noted() -> None:
    cap = load_capture(json.dumps([charles(request={}, response={"status": 200})]))
    assert any("bod" in n.lower() for n in cap.notes)
    assert load_capture("[]").exchanges == []


@pytest.mark.parametrize(
    ("data", "name", "hint"),
    [
        (b"\xac\xed\x00\x05sr", "", ".chls"),
        (b"{}", "session.chls", ".chls"),
        (b"<?xml version='1.0'?><charles-session/>", "", "XML"),
        (b"12:conn;\x00\x01binary flow", "flows.mitm", "hardump"),
        (b"{not json", "", "not valid JSON"),
        (b'{"hello": 1}', "", "neither"),
        (b'[{"nothost": 1}]', "", "neither"),
        (b"", "", ""),
    ],
)
def test_unreadable_formats_say_how_to_export(data: bytes, name: str, hint: str) -> None:
    with pytest.raises(CaptureError) as err:
        load_capture(data, name)
    assert hint in str(err.value)
    report = inspect_capture(data, name=name)
    assert report.ok is False and report.verdict.startswith("Not read")
