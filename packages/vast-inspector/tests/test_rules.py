"""One test per validation rule, each on a minimal synthetic VAST document."""

import pytest
from conftest import GOOD_MEDIA, _inline, _vast, by_code, codes, inline_vast

from vast_inspector.models import VastDoc
from vast_inspector.parse import parse_document
from vast_inspector.rules import is_http_url, validate_vast, vnum

MP4 = '<MediaFile delivery="progressive" type="video/mp4" width="1920" height="1080" bitrate="6000"><![CDATA[https://cdn.acme.example/a.mp4]]></MediaFile>'


def doc_of(xml: str) -> VastDoc:
    d = parse_document(xml)
    assert isinstance(d, VastDoc)
    return d


def ad(
    version: str = "4.2",
    *,
    system: str = "<AdSystem>Acme</AdSystem>",
    title: str = "<AdTitle>Spot</AdTitle>",
    serving: str = "<AdServingId>s-1</AdServingId>",
    imp: str = "<Impression><![CDATA[https://t.acme.example/i]]></Impression>",
    creative: str | None = None,
    linear_inner: str | None = None,
    duration: str = "<Duration>00:00:30</Duration>",
    media: str = MP4,
    uaid: str = '<UniversalAdId idRegistry="ad-id.org">ACME1</UniversalAdId>',
    linear_attrs: str = "",
    extra_linear: str = "",
) -> str:
    if creative is None:
        inner = (
            linear_inner if linear_inner is not None else (f"{duration}<MediaFiles>{media}</MediaFiles>{extra_linear}")
        )
        creative = f"<Creatives><Creative>{uaid}<Linear{linear_attrs}>{inner}</Linear></Creative></Creatives>"
    return f'<VAST version="{version}"><Ad id="a1"><InLine>{system}{title}{serving}{imp}{creative}</InLine></Ad></VAST>'


def found(xml: str) -> set[str]:
    return codes(validate_vast(doc_of(xml), "hop 0"))


def test_good_ads_pass_clean() -> None:
    for v in ("4.1", "4.2", "4.3", "4.4"):
        fs = validate_vast(doc_of(inline_vast(v)), "hop 0")
        assert not [f for f in fs if f.severity != "info"], (v, fs)


@pytest.mark.parametrize(
    ("xml", "code"),
    [
        (ad().replace('version="4.2"', ""), "missing-version"),
        (ad("5.0"), "unsupported-version"),
        (ad(system=""), "missing-adsystem"),
        (ad(title=""), "missing-adtitle"),
        (ad(imp=""), "missing-impression"),
        (ad(imp="<Impression></Impression>"), "empty-impression"),
        (ad(serving=""), "missing-adservingid"),
        (ad("3.0", serving="<AdServingId>x</AdServingId>", uaid=""), "newer-element"),
        (ad(creative=""), "no-creatives"),
        (ad(uaid=""), "missing-universaladid"),
        (ad(duration=""), "missing-duration"),
        (ad(duration="<Duration>30s</Duration>"), "bad-duration"),
        (ad(duration="<Duration>00:00:00</Duration>"), "zero-duration"),
        (ad(linear_attrs=' skipoffset="5s"'), "bad-skipoffset"),
        (ad(media=""), "no-media-files"),
        (
            ad(
                media='<MediaFile delivery="progressive" type="application/javascript" apiFramework="VPAID" width="640" height="360"><![CDATA[https://cdn.acme.example/v.js]]></MediaFile>'
            ),
            "vpaid-only",
        ),
        (
            ad(
                "4.2",
                media=MP4
                + '<MediaFile delivery="progressive" type="application/javascript" apiFramework="VPAID" width="640" height="360"><![CDATA[https://cdn.acme.example/v.js]]></MediaFile>',
            ),
            "vpaid-deprecated",
        ),
        (
            ad(
                "3.0",
                uaid="",
                media=MP4
                + '<Mezzanine delivery="progressive" type="video/mp4" width="1920" height="1080"><![CDATA[https://cdn.acme.example/m.mp4]]></Mezzanine>',
            ),
            "newer-element",
        ),
        (
            ad(
                extra_linear='<TrackingEvents><Tracking event="sparkle"><![CDATA[https://t.acme.example/x]]></Tracking></TrackingEvents>'
            ),
            "unknown-event",
        ),
        (
            ad(
                extra_linear='<TrackingEvents><Tracking event="progress"><![CDATA[https://t.acme.example/p]]></Tracking></TrackingEvents>'
            ),
            "progress-no-offset",
        ),
        (ad(extra_linear='<TrackingEvents><Tracking event="start"></Tracking></TrackingEvents>'), "empty-tracker"),
        (
            ad(extra_linear="<VideoClicks><ClickThrough>javascript:alert(1)</ClickThrough></VideoClicks>"),
            "bad-clickthrough",
        ),
        (
            ad(media='<MediaFile delivery="progressive" type="video/mp4" width="1" height="1"></MediaFile>'),
            "empty-mediafile",
        ),
        (
            ad(
                media='<MediaFile delivery="progressive" type="video/mp4" width="1920" height="1080">//cdn.acme.example/a.mp4</MediaFile>'
            ),
            "protocol-relative-media",
        ),
        (
            ad(
                media='<MediaFile delivery="progressive" type="video/mp4" width="1920" height="1080">ftp://cdn.acme.example/a.mp4</MediaFile>'
            ),
            "bad-mediafile-url",
        ),
        (
            ad(
                media='<MediaFile delivery="progressive" width="1920" height="1080">https://cdn.acme.example/a.mp4</MediaFile>'
            ),
            "missing-mime",
        ),
        (
            ad(
                media='<MediaFile delivery="progressive" type="application/x-shockwave-flash" width="1920" height="1080">https://cdn.acme.example/a.swf</MediaFile>'
            ),
            "flash-media",
        ),
        (
            ad(
                media='<MediaFile delivery="progressive" type="application/octet-stream" width="1920" height="1080">https://cdn.acme.example/a.bin</MediaFile>'
            ),
            "unusual-mime",
        ),
        (
            ad(
                media='<MediaFile type="video/mp4" width="1920" height="1080">https://cdn.acme.example/a.mp4</MediaFile>'
            ),
            "missing-delivery",
        ),
        (
            ad(
                media='<MediaFile delivery="download" type="video/mp4" width="1920" height="1080">https://cdn.acme.example/a.mp4</MediaFile>'
            ),
            "bad-delivery",
        ),
        (
            ad(media='<MediaFile delivery="progressive" type="video/mp4">https://cdn.acme.example/a.mp4</MediaFile>'),
            "missing-size",
        ),
    ],
)
def test_rule(xml: str, code: str) -> None:
    assert code in found(xml)


def test_error_codes_are_attached() -> None:
    fs = validate_vast(doc_of(ad(media="")), "hop 0")
    assert by_code(fs, "no-media-files").vast_error is not None
    fs = validate_vast(doc_of(ad(duration="<Duration>00:00:00</Duration>")), "hop 0")
    assert by_code(fs, "zero-duration").vast_error == 202


def test_wrapper_rules() -> None:
    base = '<VAST version="4.1"><Ad><Wrapper><AdSystem>N</AdSystem>{uri}{imp}</Wrapper></Ad></VAST>'
    imp = "<Impression><![CDATA[https://t.example/i]]></Impression>"
    assert "missing-vastadtaguri" in found(base.format(uri="", imp=imp))
    assert "bad-vastadtaguri" in found(base.format(uri="<VASTAdTagURI>not a url</VASTAdTagURI>", imp=imp))
    assert "wrapper-no-impression" in found(base.format(uri="<VASTAdTagURI>https://n.example/v</VASTAdTagURI>", imp=""))


def test_nonlinear_and_companion_rules() -> None:
    nl = ad(
        creative="<Creatives><Creative><NonLinearAds><NonLinear width='300' height='50'/></NonLinearAds></Creative></Creatives>"
    )
    assert "nonlinear-no-resource" in found(nl)
    nl_media = ad(
        "4.3",
        creative="<Creatives><Creative><NonLinearAds><NonLinear><MediaFiles>"
        + MP4
        + "</MediaFiles></NonLinear></NonLinearAds></Creative></Creatives>",
    )
    assert "newer-element" in found(nl_media)
    comp = ad(
        creative="<Creatives><Creative><CompanionAds><Companion width='300' height='250'/></CompanionAds></Creative></Creatives>"
    )
    assert "companion-no-resource" in found(comp)


def test_interactive_file_before_v4() -> None:
    xml = ad(
        "3.0",
        uaid="",
        media=MP4
        + '<InteractiveCreativeFile type="text/html" apiFramework="SIMID"><![CDATA[https://cdn.acme.example/s.html]]></InteractiveCreativeFile>',
    )
    assert "newer-element" in found(xml)


def test_pod_rules() -> None:
    def pod(*seqs: int | None) -> str:
        return _vast("4.2", *[_inline("4.2", ad_id=f"a{i}", seq=s, media=GOOD_MEDIA) for i, s in enumerate(seqs)])

    assert "pod-duplicate-sequence" in found(pod(1, 1))
    assert "pod-sequence-gap" in found(pod(1, 3))
    assert "pod-sequence-gap" in found(pod(2, 3))
    assert "pod-with-buffet" in found(pod(1, 2, None))
    assert not {"pod-duplicate-sequence", "pod-sequence-gap", "pod-with-buffet"} & found(pod(1, 2, 3))


def test_helpers() -> None:
    assert vnum("4.3") == (4, 3)
    assert vnum("2") == (2, 0)
    assert vnum(None) == (4, 0) or vnum(None) == (0, 0)
    assert is_http_url("https://a.example/x")
    assert not is_http_url("ftp://a.example")
    assert not is_http_url(None)
