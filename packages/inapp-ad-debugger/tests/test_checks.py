"""One test per finding code, each from a small synthetic capture."""

from typing import Any
from urllib.parse import urlencode

from inapp_ad_debugger.demo import GAID, IDFA, IOS_UA, TC, ZERO, _entry

from .conftest import APP, MED, OPEN, bid, codes, run


def test_healthy_single_request_has_no_findings() -> None:
    r = run(bid())
    assert r.findings == [] and r.ok and r.verdict.startswith("Looks healthy")
    assert r.app.bundle == APP and r.app.platform == "android" and r.ad_requests == 1


def test_capture_checks() -> None:
    empty = run()
    assert codes(empty) == {"empty-capture"} and not empty.ok
    none = run(_entry(0, "GET", "https://acme-puzzle.example/api/levels", response={"levels": 3}))
    assert codes(none) == {"no-ad-requests"} and not none.ok and none.requests == 1


def test_ifa_missing_zeroed_and_invalid() -> None:
    def drop(doc: dict[str, Any]) -> None:
        del doc["device"]["ifa"]
        del doc["device"]["lmt"]

    assert "ifa-missing" in codes(run(bid(patch=drop)))
    assert "ifa-zeroed" in codes(run(bid(ifa=ZERO)))
    assert "ifa-invalid" in codes(run(bid(ifa="not-an-id")))
    # a zeroed ID that says why is the right behaviour, not a finding
    limited = run(bid(ifa=ZERO, lmt=1))
    assert "ifa-zeroed" not in codes(limited) and "tracking-limited" in codes(limited)
    assert limited.app.tracking.startswith("limited")


def test_real_id_sent_against_the_users_choice() -> None:
    assert "ifa-with-lmt" in codes(run(bid(lmt=1)))
    denied = run(bid(ifa=IDFA, os="iOS", bundle="1234567890", atts=2))
    assert "ifa-with-att-denied" in codes(denied)

    def coppa(doc: dict[str, Any]) -> None:
        doc["regs"]["coppa"] = 1

    assert "coppa-with-ifa" in codes(run(bid(patch=coppa)))


def test_ifa_over_http_and_cleartext_request() -> None:
    r = run(bid(url="http://tidewater-x.example/openrtb2/auction"))
    assert {"ifa-cleartext", "cleartext-request"} <= codes(r)
    assert r.calls[0].secure is False


def test_att_status_missing_on_ios_is_info() -> None:
    r = run(bid(ifa=IDFA, os="iOS", bundle="1234567890"))
    assert "att-status-missing" in codes(r) and r.ok
    assert "att-status-missing" not in codes(run(bid(ifa=IDFA, os="iOS", bundle="1234567890", atts=3)))


def test_ids_and_lmt_that_disagree_between_sdks() -> None:
    other = "9a1b2c3d-4e5f-4a6b-8c7d-0e1f2a3b4c5d"
    assert "ifa-inconsistent" in codes(run(bid(), bid(200, OPEN, ifa=other, pub="ol-1")))
    r = run(bid(), bid(200, OPEN, lmt=1, ifa=ZERO, pub="ol-1"))
    assert "lmt-conflict" in codes(r) and r.app.tracking.startswith("mixed")


def test_consent_string_missing_and_not_passed() -> None:
    assert "consent-string-missing" in codes(run(bid(consent=None)))
    r = run(bid(), bid(200, OPEN, gdpr=None, consent=None, pub="ol-1"))
    assert "consent-not-passed" in codes(r)
    assert next(f for f in r.findings if f.code == "consent-not-passed").network == "Openlane Exchange"


def test_malformed_privacy_strings() -> None:
    assert "consent-string-malformed" in codes(run(bid(consent="yes please")))

    def usp(doc: dict[str, Any]) -> None:
        doc["regs"]["us_privacy"] = "maybe"

    def gpp(doc: dict[str, Any]) -> None:
        doc["regs"]["gpp"] = "DBABMA~CPdemo"

    def gpp_ok(doc: dict[str, Any]) -> None:
        doc["regs"].update(gpp="DBABMA~CPdemo", gpp_sid=[2], us_privacy="1YNN")

    assert "us-privacy-malformed" in codes(run(bid(patch=usp)))
    assert "gpp-without-sid" in codes(run(bid(patch=gpp)))
    assert not codes(run(bid(patch=gpp_ok))) & {"gpp-without-sid", "us-privacy-malformed"}


def test_gdpr_conflict_and_no_privacy_signals() -> None:
    assert "gdpr-conflict" in codes(run(bid(), bid(200, OPEN, gdpr=0, pub="ol-1")))
    quiet = run(bid(gdpr=None, consent=None))
    assert "no-privacy-signals" in codes(quiet) and quiet.ok


def test_consent_in_ext_fields_is_read() -> None:
    def move(doc: dict[str, Any]) -> None:
        doc["regs"] = {"ext": {"gdpr": 1, "us_privacy": "1YNN"}}
        doc["user"] = {"ext": {"consent": TC}}

    r = run(bid(patch=move))
    s = r.calls[0].signals
    assert s.gdpr == 1 and s.consent_string == "present" and s.us_privacy == "1YNN" and r.findings == []


def test_bundle_missing_and_ios_bundle_shape() -> None:
    def drop(doc: dict[str, Any]) -> None:
        del doc["app"]["bundle"]

    assert "bundle-missing" in codes(run(bid(patch=drop)))
    named = run(bid(ifa=IDFA, os="iOS", bundle="com.northwind.solitaire", atts=3))
    assert "ios-bundle-not-numeric" in codes(named)


def test_store_url_mismatch() -> None:
    wrong = "https://play.google.com/store/apps/details?id=com.other.game"
    right = f"https://play.google.com/store/apps/details?id={APP}"
    assert "store-url-mismatch" in codes(run(bid(store=wrong)))
    assert "store-url-mismatch" not in codes(run(bid(store=right)))
    ios = run(bid(ifa=IDFA, os="iOS", bundle="1234567890", atts=3, store="https://apps.apple.com/app/id999"))
    assert "store-url-mismatch" in codes(ios)


def test_bundle_mismatch_against_the_expected_bundle() -> None:
    r = run(bid(), bid(200, OPEN, bundle="com.acme.puzzle.debug", pub="ol-1"), bundle=APP)
    assert "bundle-mismatch" in codes(r) and "bundle-inconsistent" not in codes(r)
    f = next(f for f in r.findings if f.code == "bundle-mismatch")
    assert f.network == "Openlane Exchange" and f.request == 2
    assert "bundle-mismatch" not in codes(run(bid(), bundle=APP))


def test_bundle_inconsistent_without_an_expected_bundle() -> None:
    r = run(bid(), bid(200), bid(400, OPEN, bundle="com.acme.puzzle.debug", pub="ol-1"))
    assert "bundle-inconsistent" in codes(r)
    assert r.verdict.startswith("1 error") and "Start here" in r.verdict


def test_delivery_findings() -> None:
    assert "request-failed" in codes(run(bid(status=503, response="oops")))
    assert "slow-response" in codes(run(bid(ms=4500)))
    low = run(bid(response={"id": "x", "seatbid": [{"bid": [{"impid": "1", "price": 0.1}]}]}))
    assert "bid-below-floor" in codes(low) and low.sessions[0].filled is not True
    assert low.sessions[0].steps[0].under_floor and "No fill" in low.sessions[0].result


def test_session_no_fill_and_no_bid_reason() -> None:
    med = _entry(
        0,
        "POST",
        MED,
        body={"ad_unit": "home", "app": {"bundle": APP}, "device": {"gaid": GAID}},
        response={"waterfall": []},
    )
    r = run(med, bid(150, response={"id": "x", "nbr": 2}), bid(400, OPEN, status=204, response=None, pub="ol-1"))
    assert "session-no-fill" in codes(r)
    s = r.sessions[0]
    assert s.mode == "waterfall" and s.mediation == "Northwind Mediation" and s.filled is False
    assert [st.outcome for st in s.steps][1:] == ["no-fill", "no-fill"]
    assert r.calls[1].no_bid_reason == 2


def test_sessions_split_on_a_gap_and_detect_bidding() -> None:
    r = run(
        bid(0, ms=300),
        bid(50, OPEN, ms=300, pub="ol-1", response={"id": "x", "seatbid": [{"bid": [{"price": 3.0}]}], "cur": "EUR"}),
        bid(20_000),
    )
    assert len(r.sessions) == 2
    first, second = r.sessions
    assert first.mode == "bidding" and first.filled and "Openlane Exchange" in first.result and "EUR" in first.result
    assert second.mode == "single" and second.at_ms == 20_000


def test_non_openrtb_requests_are_read_by_alias() -> None:
    form = _entry(
        0,
        "POST",
        "https://brightpath-ads.example/ad",
        form={"idfa": IDFA, "is_lat": 0, "att_status": 3, "gdpr": 1, "gdpr_consent": TC, "bundle": "1234567890"},
        status=204,
        ua=IOS_UA,
    )
    query = _entry(
        300,
        "GET",
        "https://harborview-ads.example/request?"
        + urlencode({"pkg": "1234567890", "idfa": IDFA, "gdpr": 1, "gdpr_consent": TC}),
        response="<ad/>",
        ua=IOS_UA,
    )
    r = run(form, query)
    a, b = r.calls
    assert a.signals.bundle == b.signals.bundle == "1234567890"
    assert a.signals.atts == 3 and a.signals.lmt == 0 and a.outcome == "no-fill"
    assert b.signals.gdpr == 1 and b.signals.consent_string == "present"
    assert r.app.platform == "ios" and r.findings == []


def test_ids_are_masked_unless_asked_and_consent_is_never_output() -> None:
    masked = run(bid())
    text = masked.model_dump_json()
    assert GAID not in text and TC not in text and masked.calls[0].signals.ifa == "3f2b…2d3e"
    shown = run(bid(), show_ids=True)
    assert shown.calls[0].signals.ifa == GAID and TC not in shown.model_dump_json()


def test_unknown_host_with_an_openrtb_body_is_an_exchange() -> None:
    r = run(bid(url="https://bid.fabrikam-rtb.example/auction"))
    assert r.sdks[0].role == "exchange" and "fabrikam-rtb.example" in r.sdks[0].name
    assert any("not in the SDK list" in n or "catalog" in n.lower() for n in r.notes) or r.sdks[0].hosts


def test_measurement_calls_are_listed_but_not_checked() -> None:
    track = _entry(0, "POST", "https://contoso-attribution.example/v1/event", body={"event": "open"})
    r = run(track, bid(100))
    assert {s.role for s in r.sdks} == {"measurement", "exchange"} and r.ad_requests == 1 and r.findings == []


def test_vendor_json_is_flattened_and_odd_values_are_tolerated() -> None:
    body = {
        "request": {"placement": "home", "sdkVersion": "9.1.0"},
        "context": {
            "application": {"packageName": APP, "appVersion": "4.2.0"},
            "device": {"advertisingId": GAID, "limitAdTracking": "false", "platform": "Android"},
        },
        "privacy": {
            "gdprApplies": True,
            "tcString": TC,
            "usPrivacy": "1YNN",
            "coppa": "no",
            "gppSid": "2,6",
            "gpp": "DBABMA~x",
        },
        "list": [1, 2, {"deep": None}],
    }
    r = run(_entry(0, "POST", "https://brightpath-ads.example/ad", body=body, response="<ad/>"))
    s = r.calls[0].signals
    assert s.bundle == APP and s.app_version == "4.2.0" and s.sdk_version == "9.1.0" and s.platform == "android"
    assert s.lmt == 0 and s.gdpr == 1 and s.us_privacy == "1YNN" and s.coppa == 0 and s.gpp and s.gpp_sid == [2, 6]
    assert r.sdks[0].version == "9.1.0" and r.findings == []


def test_openrtb_details_are_read() -> None:
    def shape(doc: dict[str, Any]) -> None:
        doc["imp"] = [
            {"id": "1", "video": {}, "bidfloor": 2},
            {"id": "2", "native": {}, "bidfloor": "x"},
            {"id": "3", "audio": {}, "rwdd": 1, "instl": 1},
        ]
        doc["source"] = {
            "ext": {"schain": {"nodes": [{"asi": "Tidewater-X.example", "sid": "tw-5501"}, {"asi": "x"}, "junk"]}}
        }
        doc["device"]["ext"] = {"atts": 9}
        doc["regs"]["gpp_sid"] = [2, "x"]

    response = {
        "seatbid": [
            {
                "seat": "s1",
                "bid": [{"price": "1.2"}, "junk", {"price": 2.5, "dealid": "D1", "adomain": ["a.example", 3]}],
            },
            "junk",
        ]
    }
    r = run(bid(patch=shape, response=response))
    c = r.calls[0]
    assert c.imps == 3 and set(c.formats) == {"video", "native", "audio", "interstitial", "rewarded"} and c.floor == 2
    assert len(c.signals.schain) == 1 and "tw-5501" in str(c.signals.schain[0])
    assert [b.price for b in c.bids] == [None, 2.5] and c.bids[1].deal == "D1" and c.bids[1].adomain == ["a.example"]
    assert c.signals.atts is None


def test_a_junk_imp_list_is_not_treated_as_openrtb() -> None:
    def junk(doc: dict[str, Any]) -> None:
        doc["imp"].append("junk")

    r = run(bid(patch=junk))
    assert r.calls[0].kind != "bid request"
