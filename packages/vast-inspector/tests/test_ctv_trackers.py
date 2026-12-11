"""CTV readiness, pod fit and tracker checks (including opt-in pixel firing)."""

import httpx
import pytest
from conftest import GOOD_MEDIA, _inline, _media, _vast, by_code, codes, inline_vast, world

from vast_inspector.chain import ChainFollower
from vast_inspector.ctv import CtvOptions, check_ctv
from vast_inspector.fetch import Fetcher
from vast_inspector.models import ResolvedAd
from vast_inspector.trackers import check_trackers, fire_trackers

VPAID = '<MediaFile delivery="progressive" type="application/javascript" apiFramework="VPAID" width="640" height="360"><![CDATA[https://cdn.acme.example/v.js]]></MediaFile>'


def resolved(xml: str) -> list[ResolvedAd]:
    client, clock = world({})
    return ChainFollower(Fetcher(client, clock=clock)).from_xml(xml).ads


def ctv(xml: str, **kw: object) -> set[str]:
    return codes(check_ctv(resolved(xml), CtvOptions(**kw)))  # type: ignore[arg-type]


def test_ctv_ready_ad_is_clean() -> None:
    fs = check_ctv(resolved(inline_vast("4.3")), CtvOptions())
    assert not [f for f in fs if f.severity != "info"], fs


@pytest.mark.parametrize(
    ("media", "code"),
    [
        (f"<MediaFiles>{VPAID}</MediaFiles>", "ctv-vpaid-only"),
        (
            '<MediaFiles><MediaFile delivery="progressive" type="video/webm" width="1920" height="1080">https://cdn.acme.example/a.webm</MediaFile></MediaFiles>',
            "ctv-no-playable",
        ),
        (_media(mp4=[(1920, 1080, 8000)], vpaid=True, mezz=True), "ctv-vpaid-ignored"),
        (_media(mp4=[(640, 360, 3000)], mezz=True), "ctv-low-resolution"),
        (_media(mp4=[(1440, 1080, 6000)], mezz=True), "ctv-aspect"),
        (_media(mp4=[(1920, 1080, 900)], mezz=True), "ctv-low-bitrate"),
        (
            '<MediaFiles><MediaFile delivery="progressive" type="video/mp4" width="1920" height="1080">https://cdn.acme.example/a.mp4</MediaFile></MediaFiles>',
            "ctv-no-bitrate",
        ),
        (_media(mp4=[(1920, 1080, 8000)]), "ctv-no-mezzanine"),
    ],
)
def test_ctv_media_rules(media: str, code: str) -> None:
    assert code in ctv(_vast("4.3", _inline("4.3", media=media)))


def test_vpaid_only_maps_to_901() -> None:
    fs = check_ctv(resolved(_vast("4.3", _inline("4.3", media=f"<MediaFiles>{VPAID}</MediaFiles>"))), CtvOptions())
    assert by_code(fs, "ctv-vpaid-only").vast_error == 901


def test_mezzanine_only_matters_for_ssai() -> None:
    xml = _vast("4.3", _inline("4.3", media=_media(mp4=[(1920, 1080, 8000)])))
    assert "ctv-no-mezzanine" not in ctv(xml, ssai=False)
    assert by_code(check_ctv(resolved(xml), CtvOptions()), "ctv-no-mezzanine").vast_error == 406


def test_universal_ad_id_rules() -> None:
    assert "ctv-no-universaladid" in ctv(_vast("4.3", _inline("4.3", uaid=None, media=GOOD_MEDIA)))
    assert "ctv-universaladid-unknown" in ctv(_vast("4.3", _inline("4.3", uaid="unknown", media=GOOD_MEDIA)))


def test_odd_duration_and_no_linear() -> None:
    assert "ctv-odd-duration" in ctv(_vast("4.3", _inline("4.3", duration="00:00:17", media=GOOD_MEDIA)))
    nl = (
        '<VAST version="4.3"><Ad><InLine><AdSystem>A</AdSystem><AdTitle>T</AdTitle>'
        "<Impression>https://t.example/i</Impression><Creatives><Creative><NonLinearAds><NonLinear>"
        "<StaticResource creativeType='image/png'>https://c.example/o.png</StaticResource>"
        "</NonLinear></NonLinearAds></Creative></Creatives></InLine></Ad></VAST>"
    )
    assert "ctv-no-linear" in ctv(nl)


def test_interactive_and_verification_info() -> None:
    simid = '<InteractiveCreativeFile type="text/html" apiFramework="SIMID"><![CDATA[https://cdn.acme.example/s.html]]></InteractiveCreativeFile>'
    media = GOOD_MEDIA.replace("</MediaFiles>", simid + "</MediaFiles>")
    c = ctv(_vast("4.3", _inline("4.3", media=media, verification=True)))
    assert {"ctv-interactive", "ctv-verification"} <= c


def test_pod_fit() -> None:
    pod = _vast("4.2", *[_inline("4.2", ad_id=f"a{i}", seq=i + 1, media=GOOD_MEDIA) for i in range(3)])
    fs = check_ctv(resolved(pod), CtvOptions(break_seconds=60, max_ads=2))
    assert by_code(fs, "pod-too-long").vast_error == 202
    assert "pod-too-many-ads" in codes(fs)
    assert "pod-duplicate-creative" in codes(fs), "same UniversalAdId three times"
    ok = check_ctv(resolved(pod), CtvOptions(break_seconds=90, max_ads=3))
    assert not {"pod-too-long", "pod-too-many-ads"} & codes(ok)


# --- trackers ---------------------------------------------------------------------------------


def tracker_codes(xml: str) -> set[str]:
    return codes(check_trackers(resolved(xml)))


def test_trackers_clean() -> None:
    assert not tracker_codes(inline_vast())


def test_tracker_rules() -> None:
    base = inline_vast()
    assert "no-impression-tracker" in tracker_codes(
        base.replace("<Impression>", "<!--").replace("</Impression>", "-->")
    )
    assert "no-error-tracker" in tracker_codes(base.replace("<Error>", "<!--").replace("</Error>", "-->"))
    assert "error-without-code" in tracker_codes(base.replace("[ERRORCODE]", "none"))
    assert "missing-quartiles" in tracker_codes(
        _vast("4.3", _inline("4.3", media=GOOD_MEDIA, events=("start", "complete")))
    )
    assert "insecure-tracker" in tracker_codes(_vast("4.3", _inline("4.3", media=GOOD_MEDIA, http_imp=True)))
    bad = base.replace('<Tracking event="start"><![CDATA[', '<Tracking event="start"><![CDATA[ftp://x.example/')
    assert "bad-tracker-url" in tracker_codes(bad)


def test_duplicate_impression() -> None:
    xml = inline_vast()
    imp = xml[xml.index("<Impression>") : xml.index("</Impression>") + len("</Impression>")]
    assert "duplicate-impression" in tracker_codes(xml.replace(imp, imp + imp))


def test_fire_trackers_never_fires_error_pixels() -> None:
    ads = resolved(inline_vast())
    client, clock = world({})
    calls, findings = fire_trackers(ads, Fetcher(client, clock=clock))
    fired = client.seen  # type: ignore[attr-defined]
    assert calls and len(fired) == len(calls)
    assert not any("err" in u for u in fired)
    assert {c.event for c in calls} >= {"impression", "start", "complete"}
    assert "tracker-failed" in codes(findings), "unrouted pixels 404 in the test world"
    assert all("[CACHEBUSTING]" not in c.url for c in calls)


def test_fire_trackers_ok_and_network_error() -> None:
    ads = resolved(inline_vast())
    ok = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    calls, findings = fire_trackers(ads, Fetcher(ok))
    assert calls and not findings

    def boom(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    calls, findings = fire_trackers(ads, Fetcher(httpx.Client(transport=httpx.MockTransport(boom))))
    assert all(c.error for c in calls) and findings
