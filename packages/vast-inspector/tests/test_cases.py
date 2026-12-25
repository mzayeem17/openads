"""Known answers: each case is a small VAST response with the problems a reader of the IAB spec would list.

The expected codes were written from the spec before running the tool. A case passes only when the errors and
warnings match exactly, so a missed problem and a false alarm both fail. `HELD_BACK` was first run after the
bugs found by `FIRST` were fixed. scripts/scorecard.py turns the results into the confidence score.
"""

from __future__ import annotations

import pytest
from conftest import world

from vast_inspector.inspector import inspect_tag, inspect_xml
from vast_inspector.rules import vnum

H = "https://media.contoso.example"
QUARTILES = ("start", "firstQuartile", "midpoint", "thirdQuartile", "complete")


def mf(url: str = f"{H}/a.mp4", w: int | None = 1920, h: int | None = 1080, **kw: str | None) -> str:
    attrs = {"delivery": "progressive", "type": "video/mp4", "bitrate": "6000", **kw}
    if w is not None:
        attrs |= {"width": str(w), "height": str(h)}
    text = " ".join(f'{k}="{v}"' for k, v in attrs.items() if v is not None)
    return f"<MediaFile {text}><![CDATA[{url}]]></MediaFile>"


def linear(
    media: str | None = None,
    dur: str | None = "00:00:30",
    events: tuple[str, ...] = QUARTILES,
    attrs: str = "",
    more: str = "",
    track: str = "",
) -> str:
    d = f"<Duration>{dur}</Duration>" if dur is not None else ""
    t = "".join(f'<Tracking event="{e}">{H}/t/{e}</Tracking>' for e in events) + track
    files = f"<MediaFiles>{mf() if media is None else media}</MediaFiles>"
    return f"<Linear{attrs}><TrackingEvents>{t}</TrackingEvents>{d}{files}{more}</Linear>"


def ad(
    v: str = "4.2",
    body: str | None = None,
    *,
    drop: str = "",
    imp: str = f"<Impression>{H}/i</Impression>",
    err: str = f"<Error>{H}/e?c=[ERRORCODE]</Error>",
    attrs: str = ' id="1"',
    uaid: str = '<UniversalAdId idRegistry="ad-id.org">CNTS1234000H</UniversalAdId>',
    extra: str = "",
) -> str:
    parts = {
        "system": "<AdSystem>Contoso</AdSystem>",
        "title": "<AdTitle>Spot</AdTitle>",
        "serving": "<AdServingId>s-1</AdServingId>" if vnum(v) >= (4, 1) else "",
    }
    head = "".join(x for k, x in parts.items() if k != drop)
    uaid = uaid if vnum(v) >= (4, 0) else ""
    creative = f"<Creatives><Creative>{uaid}{linear() if body is None else body}</Creative></Creatives>"
    return f"<Ad{attrs}><InLine>{head}{imp}{err}{extra}{'' if drop == 'creatives' else creative}</InLine></Ad>"


def vast(*ads: str, v: str | None = "4.2") -> str:
    version = "" if v is None else f' version="{v}"'
    return f"<VAST{version}>{''.join(ads)}</VAST>"


def wrap(url: str | None, v: str = "4.2", *, attrs: str = "", imp: str = f"<Impression>{H}/wi</Impression>") -> str:
    uri = "" if url is None else f"<VASTAdTagURI><![CDATA[{url}]]></VASTAdTagURI>"
    return vast(f"<Ad><Wrapper{attrs}><AdSystem>Northwind</AdSystem>{uri}{imp}</Wrapper></Ad>", v=v)


def one(v: str = "4.2", **kw: object) -> str:
    return vast(ad(v, **kw), v=v)  # type: ignore[arg-type]


def brk(src: str, offset: str = "start", kind: str = "linear") -> str:
    return f'<vmap:AdBreak timeOffset="{offset}" breakType="{kind}">{src}</vmap:AdBreak>'


def vmap(*breaks: str) -> str:
    return f'<vmap:VMAP xmlns:vmap="http://www.iab.net/videosuite/vmap" version="1.0">{"".join(breaks)}</vmap:VMAP>'


def src_tag(url: str) -> str:
    return f'<vmap:AdSource><vmap:AdTagURI templateType="vast3"><![CDATA[{url}]]></vmap:AdTagURI></vmap:AdSource>'


def src_data(xml: str) -> str:
    return f"<vmap:AdSource><vmap:VASTAdData>{xml}</vmap:VASTAdData></vmap:AdSource>"


def hop(n: int) -> str:
    return f"https://hop{n}.northwind.example/tag"


def chain(wrappers: int, end: str | None = None) -> dict[str, str]:
    """hop0 .. hop<n-1> are wrappers; hop<n> answers `end`."""
    return {hop(i): wrap(hop(i + 1)) for i in range(wrappers)} | {hop(wrappers): one() if end is None else end}


VPAID = mf(f"{H}/v.js", type="application/javascript", apiFramework="VPAID")
NONLINEAR = (
    '<NonLinearAds><NonLinear width="300" height="50"><StaticResource creativeType="image/png">'
    f"{H}/o.png</StaticResource></NonLinear></NonLinearAds>"
)
COMPANION = '<CompanionAds><Companion width="300" height="250">{}</Companion></CompanionAds>'
MEZZ = f'<Mezzanine delivery="progressive" type="video/mp4" width="1920" height="1080">{H}/m.mov</Mezzanine>'
OMID = (
    '<AdVerifications><Verification vendor="fabrikam.example-omid"><JavaScriptResource apiFramework="omid">'
    f"{H}/o.js</JavaScriptResource></Verification></AdVerifications>"
)
CTV = {"ctv": True}

# name: (response, expected error and warning codes, options). A dict response is a set of URLs, starting at hop0.
Case = tuple[object, str, dict[str, object]]
FIRST: dict[str, Case] = {
    # clean responses: nothing to report
    **{f"clean-{v}": (one(v), "", {}) for v in ("2.0", "3.0", "4.0", "4.1", "4.2", "4.3", "4.4")},
    "clean-hls": (one(body=linear(mf(f"{H}/a.m3u8", type="application/x-mpegURL", delivery="streaming"))), "", {}),
    "clean-skippable": (one("3.0", body=linear(attrs=' skipoffset="00:00:05"')), "", {}),
    "clean-skip-percent": (one("3.0", body=linear(attrs=' skipoffset="25%"')), "", {}),
    "clean-milliseconds": (one(body=linear(dur="00:00:15.500")), "", {}),
    "clean-pod": (vast(*(ad(attrs=f' id="{i}" sequence="{i}"') for i in (1, 2, 3))), "", {}),
    "clean-wrapper": (chain(1), "", {}),
    "clean-five-wrappers": (chain(5), "", {}),
    "clean-vmap-inline": (vmap(brk(src_data(one())), brk(src_data(one()), "end")), "", {}),
    "clean-vmap-tag": ({hop(0): vmap(brk(src_tag(hop(1)), "00:10:00.000")), hop(1): one()}, "", {}),
    "clean-nonlinear": (one("3.0", body=NONLINEAR), "", {}),
    "clean-companion": (
        one(body=linear() + COMPANION.format(f"<IFrameResource>{H}/c.html</IFrameResource>")),
        "",
        {},
    ),
    "clean-verification": (one(extra=OMID), "", {}),
    "clean-latin1": (
        ('<?xml version="1.0" encoding="ISO-8859-1"?>' + one().replace("Spot", "Café")).encode("latin-1"),
        "",
        {},
    ),
    "clean-utf16-bytes": (('<?xml version="1.0" encoding="UTF-16"?>' + one()).encode("utf-16"), "", {}),
    "clean-utf16-declared-in-pasted-text": ('<?xml version="1.0" encoding="utf-16"?>' + one(), "", {}),
    "clean-ctv": (one(body=linear(mf() + MEZZ)), "", CTV),
    "clean-ctv-codecs-in-type": (
        one(body=linear(mf(type="video/mp4; codecs=&quot;avc1.640028&quot;") + MEZZ)),
        "",
        CTV,
    ),
    # one planted problem each
    "no-version": (vast(ad(), v=None), "missing-version", {}),
    "version-9": (vast(ad("4.2"), v="9.0"), "unsupported-version", {}),
    "no-adsystem": (one(drop="system"), "missing-adsystem", {}),
    "no-adtitle": (one(drop="title"), "missing-adtitle", {}),
    "no-adservingid": (one("4.1", drop="serving"), "missing-adservingid", {}),
    "no-impression": (one(imp=""), "missing-impression no-impression-tracker", {}),
    "blank-impression": (one(imp="<Impression/>"), "empty-impression no-impression-tracker", {}),
    "no-creatives": (one(drop="creatives"), "no-creatives", {}),
    "no-universaladid": (one("4.0", uaid=""), "missing-universaladid", {}),
    "no-duration": (one(body=linear(dur=None)), "missing-duration", {}),
    "duration-in-seconds": (one(body=linear(dur="30")), "bad-duration", {}),
    "duration-zero": (one(body=linear(dur="00:00:00")), "zero-duration", {}),
    "skipoffset-in-seconds": (one(body=linear(attrs=' skipoffset="5"')), "bad-skipoffset", {}),
    "skipoffset-over-100-percent": (one(body=linear(attrs=' skipoffset="150%"')), "bad-skipoffset", {}),
    "no-media": (one(body=linear("")), "no-media-files", {}),
    "vpaid-only": (one(body=linear(VPAID)), "vpaid-only", {}),
    "blank-media-url": (one(body=linear(mf(""))), "empty-mediafile", {}),
    "media-protocol-relative": (one(body=linear(mf("//media.contoso.example/a.mp4"))), "protocol-relative-media", {}),
    "media-ftp": (one(body=linear(mf("ftp://contoso.example/a.mp4"))), "bad-mediafile-url", {}),
    "media-no-type": (one(body=linear(mf(type=None))), "missing-mime", {}),
    "media-flash": (one(body=linear(mf(f"{H}/a.flv", type="video/x-flv"))), "flash-media", {}),
    "media-no-delivery": (one(body=linear(mf(delivery=None))), "missing-delivery", {}),
    "media-wrong-delivery": (one(body=linear(mf(delivery="download"))), "bad-delivery", {}),
    "media-no-size": (one(body=linear(mf(w=None))), "missing-size", {}),
    "progress-no-offset": (
        one(body=linear(track=f'<Tracking event="progress">{H}/p</Tracking>')),
        "progress-no-offset",
        {},
    ),
    "blank-tracker": (one(body=linear(track='<Tracking event="mute"/>')), "empty-tracker", {}),
    "no-quartiles": (one(body=linear(events=("start", "complete"))), "missing-quartiles", {}),
    "no-error-url": (one(err=""), "no-error-tracker", {}),
    "http-tracker": (one(imp="<Impression>http://t.contoso.example/i</Impression>"), "insecure-tracker", {}),
    "relative-tracker": (one(imp="<Impression>/i.gif</Impression>"), "bad-tracker-url", {}),
    "companion-empty": (one(body=linear() + COMPANION.format("")), "companion-no-resource", {}),
    "nonlinear-empty": (
        one("3.0", body='<NonLinearAds><NonLinear width="1" height="1"/></NonLinearAds>'),
        "nonlinear-no-resource",
        {},
    ),
    "pod-duplicate": (
        vast(*(ad(attrs=f' id="{i}" sequence="{s}"') for i, s in enumerate((1, 2, 2)))),
        "pod-duplicate-sequence",
        {},
    ),
    "pod-gap": (vast(*(ad(attrs=f' sequence="{s}"') for s in (1, 3))), "pod-sequence-gap", {}),
    "wrapper-no-url": (wrap(None), "missing-vastadtaguri", {}),
    "wrapper-relative-url": (wrap("/next"), "bad-vastadtaguri", {}),
    "wrapper-no-impression": ({hop(0): wrap(hop(1), imp=""), hop(1): one()}, "wrapper-no-impression", {}),
    "wrapper-to-nothing": (chain(1, vast()), "no-ad-after-wrapper", {}),
    "wrapper-to-404": ({hop(0): wrap(hop(1))}, "http-error", {}),
    "wrapper-to-html": (chain(1, "<!DOCTYPE html><html><body>Sign in</body></html>"), "xml-parse", {}),
    "wrapper-loop": ({hop(0): wrap(hop(1)), hop(1): wrap(hop(0))}, "wrapper-loop", {}),
    "six-wrappers": (chain(6), "wrapper-limit", {}),
    "wrapper-forbidden": (
        {hop(0): wrap(hop(1), attrs=' followAdditionalWrappers="false"'), hop(1): wrap(hop(2)), hop(2): one()},
        "follow-additional-wrappers",
        {},
    ),
    "cut-off-xml": (one()[:-20], "xml-parse", {}),
    "not-vast": ("<rss><channel/></rss>", "xml-parse", {}),
    "json-not-vast": ({hop(0): '{"error": "bad key"}'}, "xml-parse", {}),
    "vmap-bad-offset": (vmap(brk(src_data(one()), "10 min")), "vmap-bad-offset", {}),
    "vmap-bad-type": (vmap(brk(src_data(one()), kind="video")), "vmap-bad-breaktype", {}),
    "vmap-no-source": (vmap(brk(src_data(one())), brk("", "end")), "vmap-no-source", {}),
    "vmap-empty": (vmap(), "vmap-no-breaks", {}),
    "ctv-vpaid": (one(body=linear(VPAID + MEZZ)), "vpaid-only ctv-vpaid-only", CTV),
    "ctv-webm-only": (one(body=linear(mf(type="video/webm") + MEZZ)), "ctv-no-playable", CTV),
    "ctv-small": (one(body=linear(mf(w=640, h=360) + MEZZ)), "ctv-low-resolution", CTV),
    "ctv-square": (one(body=linear(mf(w=1080, h=1080) + MEZZ)), "ctv-low-resolution ctv-aspect", CTV),
    "ctv-low-bitrate": (one(body=linear(mf(bitrate="800") + MEZZ)), "ctv-low-bitrate", CTV),
    "ctv-no-mezzanine": (one(), "ctv-no-mezzanine", CTV),
    "ctv-too-long": (one(body=linear(mf() + MEZZ, dur="00:01:00")), "pod-too-long", {**CTV, "break_seconds": 30}),
}

SECOND_AD = ad(attrs=' id="2" sequence="2"')
FIRST_AD = ad(attrs=' id="1" sequence="1"')
HELD_BACK: dict[str, Case] = {
    # clean
    "clean-webm-and-mp4": (one("4.3", body=linear(mf() + mf(f"{H}/a.webm", type="video/webm"))), "", {}),
    "clean-dash": (
        one("4.4", body=linear(mf(f"{H}/a.mpd", type="application/dash+xml", delivery="streaming"))),
        "",
        {},
    ),
    "clean-vpaid-with-mp4-2.0": (one("2.0", body=linear(VPAID + mf())), "", {}),
    "clean-buffet-pod": (vast(FIRST_AD, SECOND_AD, ad(attrs=' id="3"')), "", {}),
    "clean-pod-out-of-order": (vast(SECOND_AD, FIRST_AD), "", {}),
    "clean-two-impressions": (one("3.0", imp=f"<Impression>{H}/1</Impression><Impression>{H}/2</Impression>"), "", {}),
    "clean-uaid-idvalue": (one("4.0", uaid='<UniversalAdId idRegistry="ad-id.org" idValue="CNTS1"/>'), "", {}),
    "clean-default-namespace": (one("4.1").replace("<VAST ", '<VAST xmlns="http://www.iab.com/VAST" '), "", {}),
    "clean-comments": (one().replace("<InLine>", "<!-- built by hand --><InLine>"), "", {}),
    "clean-whitespace-in-urls": (one(body=linear(mf(f"\n   {H}/a.mp4\n  "))), "", {}),
    "clean-bom": (b"\xef\xbb\xbf" + one().encode(), "", {}),
    "clean-leading-newlines": ('\n\n<?xml version="1.0"?>' + one(), "", {}),
    "clean-escaped-url": (
        one(body=linear(mf(f"{H}/a.mp4?x=1&amp;y=2").replace("<![CDATA[", "").replace("]]>", ""))),
        "",
        {},
    ),
    "clean-progress-offset": (
        one(body=linear(track=f'<Tracking event="progress" offset="00:00:07">{H}/p</Tracking>')),
        "",
        {},
    ),
    "clean-vmap-nonlinear": (vmap(brk(src_data(one("3.0", body=NONLINEAR)), "50%", "nonlinear")), "", {}),
    "clean-vmap-position-offset": (vmap(brk(src_data(one()), "#2")), "", {}),
    "clean-vmap-two-types": (vmap(brk(src_data(one()), kind="linear,nonlinear")), "", {}),
    "clean-wrapper-old-to-new": ({hop(0): wrap(hop(1), "2.0"), hop(1): one("4.3")}, "", {}),
    "clean-wrapper-to-pod": (chain(1, vast(FIRST_AD, SECOND_AD)), "", {}),
    "clean-simid": (
        one(
            body=linear(
                mf()
                + f'<InteractiveCreativeFile type="text/html" apiFramework="SIMID">{H}/s.html</InteractiveCreativeFile>'
            )
        ),
        "",
        {},
    ),
    "clean-ctv-hls": (
        one(body=linear(mf(f"{H}/a.m3u8", type="application/vnd.apple.mpegurl", delivery="streaming") + MEZZ)),
        "",
        CTV,
    ),
    "clean-ctv-ladder": (one(body=linear(mf(w=640, h=360, bitrate="800") + mf() + MEZZ)), "", CTV),
    "clean-ctv-fits-break": (one(body=linear(mf() + MEZZ)), "", {**CTV, "break_seconds": 30, "max_ads": 1}),
    # problems, placed somewhere else than in FIRST
    "vast-1": ("<VideoAdServingTemplate><Ad/></VideoAdServingTemplate>", "xml-parse", {}),
    "version-1": (vast(ad("2.0"), v="1.0"), "unsupported-version", {}),
    "version-words": (vast(ad("2.0"), v="latest"), "unsupported-version", {}),
    "second-ad-no-title": (vast(FIRST_AD, ad(attrs=' sequence="2"', drop="title")), "missing-adtitle", {}),
    "second-ad-no-media": (vast(FIRST_AD, ad(attrs=' sequence="2"', body=linear(""))), "no-media-files", {}),
    "wrapped-no-duration": (chain(2, one(body=linear(dur=None))), "missing-duration", {}),
    "wrapped-flash": (chain(1, one("2.0", body=linear(mf(type="application/x-shockwave-flash")))), "flash-media", {}),
    "vmap-ad-no-system": (vmap(brk(src_data(one("3.0", drop="system")))), "missing-adsystem", {}),
    "duration-minutes-seconds": (one("3.0", body=linear(dur="00:30")), "bad-duration", {}),
    "duration-99-seconds": (one("3.0", body=linear(dur="00:00:99")), "bad-duration", {}),
    "duration-blank": (one("3.0", body=linear(dur="")), "bad-duration", {}),
    "skipoffset-words": (one("3.0", body=linear(attrs=' skipoffset="never"')), "bad-skipoffset", {}),
    "media-local-file": (one(body=linear(mf("file:///a.mp4"))), "bad-mediafile-url", {}),
    "one-bad-rendition": (one(body=linear(mf() + mf(""))), "empty-mediafile", {}),
    "media-size-only-width": (one(body=linear(mf(w=None, width="1920"))), "missing-size", {}),
    "media-delivery-blank": (one(body=linear(mf(delivery=""))), "missing-delivery", {}),
    "two-vpaid": (one("3.0", body=linear(VPAID * 2)), "vpaid-only", {}),
    "http-media-tracker": (
        one(body=linear(track='<Tracking event="mute">http://t.contoso.example/m</Tracking>')),
        "insecure-tracker",
        {},
    ),
    "no-quartiles-at-all": (one("2.0", body=linear(events=())), "missing-quartiles", {}),
    "pod-starts-at-2": (vast(SECOND_AD), "pod-sequence-gap", {}),
    "pod-two-faults": (
        vast(*(ad(attrs=f' sequence="{s}"') for s in (2, 2))),
        "pod-duplicate-sequence pod-sequence-gap",
        {},
    ),
    "wrapper-blank-url": (wrap(""), "missing-vastadtaguri", {}),
    "wrapper-javascript-url": (wrap("javascript:void(0)"), "bad-vastadtaguri", {}),
    "wrapper-self-loop": ({hop(0): wrap(hop(0))}, "wrapper-loop", {}),
    "wrapper-to-blank": (chain(2, ""), "no-ad-after-wrapper", {}),
    "wrapper-to-json": (chain(1, '{"nbr": 2}'), "xml-parse", {}),
    "wrapper-to-cut-off": (chain(1, one()[:200]), "xml-parse", {}),
    "tag-404": ({"https://other.example/": ""}, "http-error", {}),
    "tag-html": ({hop(0): "<html><head/></html>"}, "xml-parse", {}),
    "vmap-tag-404": ({hop(0): vmap(brk(src_tag(hop(1))))}, "http-error", {}),
    "vmap-tag-relative": (vmap(brk(src_tag("/vast"))), "vmap-bad-tag", {}),
    "vmap-negative-offset": (vmap(brk(src_data(one()), "-1")), "vmap-bad-offset", {}),
    "vmap-offset-over-100-percent": (vmap(brk(src_data(one()), "140%")), "vmap-bad-offset", {}),
    "vmap-blank-break": (vmap(brk(src_data(one())), brk(src_data(vast()), "end")), "", {}),
    "entity-attack": ('<!DOCTYPE v [<!ENTITY a "aa">]><VAST version="4.2"/>', "xml-parse", {}),
    "ctv-nonlinear-only": (one("3.0", body=NONLINEAR), "ctv-no-linear", CTV),
    "ctv-4-by-3": (one(body=linear(mf(w=1440, h=1080) + MEZZ)), "ctv-aspect", CTV),
    "ctv-no-uaid": (
        one("3.0", body=linear()),
        "ctv-no-mezzanine ctv-no-universaladid",
        CTV,
    ),
    "ctv-same-creative-twice": (
        vast(*(ad(attrs=f' sequence="{s}"', body=linear(mf() + MEZZ)) for s in (1, 2))),
        "pod-duplicate-creative",
        CTV,
    ),
    "ctv-too-many-ads": (
        vast(
            *(
                ad(
                    attrs=f' sequence="{s}"',
                    body=linear(mf() + MEZZ),
                    uaid=f'<UniversalAdId idRegistry="ad-id.org">CNTS{s}</UniversalAdId>',
                )
                for s in (1, 2)
            )
        ),
        "pod-too-many-ads",
        {**CTV, "max_ads": 1},
    ),
}


def check(case: Case) -> None:
    response, expected, options = case
    if isinstance(response, dict):
        client, clock = world({u: (200, body) for u, body in response.items()})
        got = inspect_tag(hop(0), client=client, clock=clock, allow_private=True, **options)  # type: ignore[arg-type]
    else:
        got = inspect_xml(response, **options)  # type: ignore[arg-type]
    problems = {f.code: f"{f.severity}: {f.message}" for f in got.findings if f.severity != "info"}
    assert set(problems) == set(expected.split()), problems
    if any(f.severity == "error" for f in got.findings):
        assert not got.ok, got.verdict
    elif got.ads:
        assert got.ok, got.verdict


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str) -> None:
    check(FIRST[name])


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str) -> None:
    check(HELD_BACK[name])
