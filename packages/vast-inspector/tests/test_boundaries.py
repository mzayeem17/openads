"""Exact limits, VAST error codes and positions: the details a "was it found?" test cannot see."""

from __future__ import annotations

import pytest
from conftest import world
from test_cases import (
    COMPANION,
    CTV,
    FIRST,
    HELD_BACK,
    MEZZ,
    NONLINEAR,
    OMID,
    QUARTILES,
    VPAID,
    H,
    ad,
    brk,
    chain,
    hop,
    linear,
    mf,
    one,
    src_data,
    vast,
    vmap,
    wrap,
)

from vast_inspector.inspector import inspect_tag, inspect_xml
from vast_inspector.models import Finding, Inspection

# What a player reports for each problem, from the IAB error code table (VAST 4.x §2.3.6.3).
IAB_ERROR = {
    "missing-version": 102,
    "unsupported-version": 102,
    "missing-adsystem": 101,
    "missing-adtitle": 101,
    "missing-impression": 101,
    "empty-impression": 101,
    "no-creatives": 101,
    "missing-duration": 101,
    "bad-duration": 101,
    "zero-duration": 202,
    "missing-vastadtaguri": 300,
    "bad-vastadtaguri": 300,
    "follow-additional-wrappers": 302,
    "wrapper-limit": 302,
    "wrapper-loop": 302,
    "no-ad-after-wrapper": 303,
    "empty-mediafile": 401,
    "protocol-relative-media": 401,
    "bad-mediafile-url": 401,
    "no-media-files": 403,
    "missing-mime": 403,
    "flash-media": 403,
    "vpaid-only": 403,
    "ctv-no-playable": 403,
    "ctv-vpaid-only": 901,
    "ctv-no-linear": 200,
    "ctv-low-resolution": 203,
    "ctv-aspect": 203,
    "missing-size": 203,
    "ctv-no-mezzanine": 406,
    "nonlinear-no-resource": 502,
    "companion-no-resource": 603,
    "xml-parse": 100,
    "pod-too-long": 202,
}


def look(response: object, **options: object) -> Inspection:
    if isinstance(response, dict):
        client, clock = world({u: v if isinstance(v, tuple) else (200, v) for u, v in response.items()})
        return inspect_tag(hop(0), client=client, clock=clock, allow_private=True, **options)  # type: ignore[arg-type]
    return inspect_xml(response, **options)  # type: ignore[arg-type]


def find(got: Inspection, code: str) -> Finding | None:
    return next((f for f in got.findings if f.code == code), None)


def test_every_problem_carries_the_iab_error_code() -> None:
    seen = set()
    for response, _, options in (*FIRST.values(), *HELD_BACK.values()):
        for f in look(response, **options).findings:
            if f.code in IAB_ERROR:
                seen.add(f.code)
                assert f.vast_error == IAB_ERROR[f.code], f
    assert seen == set(IAB_ERROR)


def test_positions_point_at_the_element() -> None:
    bad = ad(attrs=' sequence="2"', body=linear(mf() + mf("")))
    f = find(look(vast(ad(attrs=' sequence="1"'), bad)), "empty-mediafile")
    assert f and f.where == "hop 0 Ad[2]/Creative[1]/MediaFile[2]"
    two = ad(drop="title").replace("<Creatives>", "<Creatives><Creative><CompanionAds/></Creative>")
    f = find(look(vast(two)), "missing-adtitle")
    assert f and f.where == "hop 0 Ad[1]"
    f = find(look(chain(2, one(drop="title"))), "missing-adtitle")
    assert f and f.where == "hop 2 Ad[1]"


@pytest.mark.parametrize(
    ("limit", "inside", "outside", "code"),
    [
        ("1280x720", mf(w=1280, h=720), mf(w=1278, h=719), "ctv-low-resolution"),
        ("16:9, wide", mf(w=1310, h=720), mf(w=1320, h=720), "ctv-aspect"),
        ("16:9, narrow", mf(w=1360, h=800), mf(w=1350, h=800), "ctv-aspect"),
        ("2000 kbps", mf(bitrate="2000"), mf(bitrate="1999"), "ctv-low-bitrate"),
        ("bitrate given", mf(), mf(bitrate=None), "ctv-no-bitrate"),
        ("no VPAID", mf(), mf() + VPAID, "ctv-vpaid-ignored"),
    ],
)
def test_ctv_picture_limits(limit: str, inside: str, outside: str, code: str) -> None:
    assert not find(look(one(body=linear(inside + MEZZ)), **CTV), code)
    assert find(look(one(body=linear(outside + MEZZ)), **CTV), code)


def test_vpaid_next_to_an_unplayable_file_is_not_called_vpaid_only() -> None:
    got = look(one(body=linear(VPAID + mf(type="video/webm") + MEZZ)), **CTV)
    assert find(got, "ctv-no-playable") and not find(got, "ctv-vpaid-only")


@pytest.mark.parametrize("seconds", [6, 10, 15, 20, 30, 45, 60, 90, 120])
def test_standard_spot_lengths(seconds: int) -> None:
    def odd(ms: int) -> bool:
        length = f"00:{ms // 60000:02}:{ms % 60000 // 1000:02}.{ms % 1000:03}"
        return bool(find(look(one(body=linear(dur=length)), **CTV), "ctv-odd-duration"))

    assert not odd(seconds * 1000) and not odd(seconds * 1000 + 500) and not odd(seconds * 1000 - 500)
    assert odd(seconds * 1000 + 600) and odd(seconds * 1000 - 600)


def test_break_limits() -> None:
    pod = vast(*(ad(attrs=f' sequence="{s}"') for s in (1, 2)))
    assert not find(look(pod, ctv=True, break_seconds=59.5), "pod-too-long")
    assert find(look(pod, ctv=True, break_seconds=59.4), "pod-too-long")
    assert not find(look(pod, ctv=True, max_ads=2), "pod-too-many-ads")
    assert find(look(pod, ctv=True, max_ads=1), "pod-too-many-ads")
    assert find(look(one(), break_seconds=10), "pod-too-long")  # one ad can be too long on its own


@pytest.mark.parametrize(
    ("xml", "code", "since"),
    [
        ("mezz", "newer-element", "4.0"),
        ("simid", "newer-element", "4.0"),
        ("serving", "newer-element", "4.1"),
        ("nonlinear-media", "newer-element", "4.4"),
    ],
)
def test_elements_from_a_later_version_are_pointed_out(xml: str, code: str, since: str) -> None:
    versions = ["2.0", "3.0", "4.0", "4.1", "4.2", "4.3", "4.4"]
    for v in versions:
        body = {
            "mezz": linear(mf() + MEZZ),
            "simid": linear(mf() + f'<InteractiveCreativeFile apiFramework="SIMID">{H}/s</InteractiveCreativeFile>'),
            "serving": linear(),
            "nonlinear-media": NONLINEAR.replace("</NonLinear>", f"<MediaFiles>{mf()}</MediaFiles></NonLinear>"),
        }[xml]
        doc = one(v, body=body, extra="<AdServingId>x</AdServingId>" if xml == "serving" else "")
        assert bool(find(look(doc), code)) == (versions.index(v) < versions.index(since)), v
    assert not find(look(one("2.0")), code)


def test_version_severity() -> None:
    for version, severity in {"1.0": "error", "4.5": "error", "9": "error", "2": "warning", "3.1": "warning"}.items():
        f = find(look(vast(ad("2.0"), v=version)), "unsupported-version")
        assert f and f.severity == severity, version


def test_shortest_duration_is_not_zero() -> None:
    assert not find(look(one(body=linear(dur="00:00:01"))), "zero-duration")
    assert not find(look(one(body=linear(dur="00:00:00.500"))), "zero-duration")


def test_small_notes() -> None:
    assert find(look(one(body=linear(track=f'<Tracking event="sneeze">{H}/s</Tracking>'))), "unknown-event")
    assert not find(look(one()), "unknown-event")
    assert find(look(one(body=linear(mf(type="application/x-thing")))), "unusual-mime")
    for fine in ("video/x-matroska", "audio/mpeg", "application/dash+xml"):
        assert not find(look(one(body=linear(mf(type=fine)))), "unusual-mime")
    clicks = "<VideoClicks><ClickThrough>{}</ClickThrough></VideoClicks>"
    assert find(look(one(body=linear(more=clicks.format("contoso.example")))), "bad-clickthrough")
    assert not find(look(one(body=linear(more=clicks.format(f"{H}/")))), "bad-clickthrough")
    for v, noted in {"4.0": False, "4.1": True}.items():
        assert bool(find(look(one(v, body=linear(mf() + VPAID))), "vpaid-deprecated")) == noted


def test_slow_hops_and_chains() -> None:
    def timed(*ms: float) -> dict[str, object]:
        return {hop(i): (200, wrap(hop(i + 1)) if i < len(ms) - 1 else one(), t) for i, t in enumerate(ms)}

    assert not find(look(timed(1000)), "slow-hop")
    assert find(look(timed(1001)), "slow-hop")
    assert not find(look(timed(1000, 1000, 1000)), "slow-chain")
    assert find(look(timed(1000, 1000, 1002)), "slow-chain")
    assert look(timed(10, 20, 30)).total_ms == 60


def test_requests_stop_after_forty() -> None:
    def fan_out(n: int) -> dict[str, object]:
        pod = [wrap(hop(i), "3.0").split(">", 1)[1].rsplit("<", 1)[0] for i in range(1, n + 1)]
        return {hop(0): vast(*pod, v="3.0"), **{hop(i): one("3.0") for i in range(1, n + 1)}}

    full, over = look(fan_out(39)), look(fan_out(40))
    assert len(full.hops) == 40 and not find(full, "hop-cap")
    assert len(over.hops) == 40 and find(over, "hop-cap")


def test_hop_kinds_and_http_answers() -> None:
    mixed = vast(ad(), wrap(hop(1)).split(">", 1)[1].rsplit("<", 1)[0])
    got = look({hop(0): mixed, hop(1): one()})
    assert [h.kind for h in got.hops] == ["mixed", "inline"]
    assert [h.kind for h in look(chain(1)).hops] == ["wrapper", "inline"]
    f = find(look({hop(0): (204, "")}), "no-ad")
    assert f and "204" in f.message and f.severity == "info"
    f = find(look({hop(0): (404, "")}), "http-error")
    assert f and f.vast_error is None and "after a wrapper" not in f.message
    f = find(look({hop(0): wrap(hop(1)), hop(1): (404, "")}), "http-error")
    assert f and f.vast_error == 301 and "after a wrapper" in f.message


def test_a_bad_wrapper_does_not_hide_the_next_ad() -> None:
    inner = [wrap(u).split(">", 1)[1].rsplit("<", 1)[0] for u in ("/bad", hop(1))]
    got = look({hop(0): vast(*inner), hop(1): one()})
    assert len(got.ads) == 1 and find(got, "bad-vastadtaguri")


def test_extensions_from_older_versions_are_read() -> None:
    uaid = '<UniversalAdId idRegistry="ad-id.org">CNTS9</UniversalAdId>'
    for kind, tag, where in (
        ("CreativeExtensions", "CreativeExtension", "creative"),
        ("Extensions", "Extension", "ad"),
    ):
        block = "".join(f'<{tag} type="{t}">{x}</{tag}>' for t, x in (("UniversalAdId", uaid), ("Mezzanine", MEZZ)))
        block = f"<{kind}>{block}</{kind}>"
        doc = one("3.0", body=linear() + block) if where == "creative" else one("3.0", extra=block)
        got = look(doc, **CTV)
        assert not find(got, "ctv-no-universaladid") and not find(got, "ctv-no-mezzanine"), where
        wrong = doc.replace('type="UniversalAdId"', 'type="other"').replace('type="Mezzanine"', 'type="other"')
        got = look(wrong, **CTV)
        assert find(got, "ctv-no-universaladid") and find(got, "ctv-no-mezzanine"), where
    block = f'<Extensions><Extension type="AdVerifications">{OMID}</Extension></Extensions>'
    assert [v.vendor for v in look(one("3.0", extra=block)).ads[0].verifications] == ["fabrikam.example-omid"]
    assert not look(one("3.0", extra=block.replace('type="AdVerifications"', 'type="x"'))).ads[0].verifications


def test_parsed_details() -> None:
    simid = f'<InteractiveCreativeFile type="text/html" apiFramework="SIMID">{H}/s.html</InteractiveCreativeFile>'
    got = look(one(body=linear(mf() + simid)))
    creative = got.ads[0].ad.creatives[0]
    assert creative.interactive_files[0].url == f"{H}/s.html"
    size = creative.media_files[0]
    assert (size.width, size.height, size.bitrate, creative.duration_s) == (1920, 1080, 6000, 30)
    timed = NONLINEAR.replace("<NonLinear ", '<NonLinear minSuggestedDuration="00:00:05" ')
    assert look(one("3.0", body=timed)).ads[0].ad.creatives[0].duration_s == 5
    f = find(look(vmap(brk(src_data(one(drop="title"))))), "missing-adtitle")
    assert f and "AdBreak[1]" in (f.where or "")
    html = " " * 150 + "<!DOCTYPE html><html></html>"
    assert "HTML page" in look(html).verdict


def test_pixels_fired_stop_at_thirty() -> None:
    from vast_inspector.fetch import Fetcher
    from vast_inspector.trackers import fire_trackers

    imps = "".join(f"<Impression>{H}/{i}</Impression>" for i in range(40))
    client, clock = world({f"{H}/{i}": (200, "") for i in range(40)})
    calls, _ = fire_trackers(look(one(imp=imps)).ads, Fetcher(client, clock=clock, allow_private=True))
    assert len(calls) == 30


def test_a_wrapper_without_an_adsystem_is_only_a_warning() -> None:
    bare = wrap(hop(1)).replace("<AdSystem>Northwind</AdSystem>", "")
    f = find(look({hop(0): bare, hop(1): one()}), "missing-adsystem")
    assert f and f.severity == "warning"
    f = find(look(one(drop="system")), "missing-adsystem")
    assert f and f.severity == "error"


def test_http_400_is_an_error_and_399_is_not() -> None:
    assert find(look({hop(0): (400, one())}), "http-error")
    assert not find(look({hop(0): (399, one())}), "http-error")


def test_the_slowest_path_counts_even_when_it_has_no_ad() -> None:
    pod = [wrap(hop(i)).split(">", 1)[1].rsplit("<", 1)[0] for i in (1, 2)]
    got = look({hop(0): (200, vast(*pod), 10.0), hop(1): (200, one(), 20.0), hop(2): (200, vast(), 500.5)})
    assert got.total_ms == 510.5


def test_best_rendition_is_the_largest_and_unsized_files_are_not_judged() -> None:
    assert not find(look(one(body=linear(mf(w=640, h=360) + mf() + MEZZ)), **CTV), "ctv-low-resolution")
    only_width = one(body=linear(mf(w=None, width="640") + MEZZ))
    assert not find(look(only_width, **CTV), "ctv-low-resolution")
    typeless = mf(f"{H}/a.m3u8?x=1", type="video/hls", delivery="streaming")
    assert not find(look(one(body=linear(typeless + MEZZ)), **CTV), "ctv-no-playable")


def test_device_ids_are_masked() -> None:
    from vast_inspector.macros import ZERO_IFA, mask

    ifa = "6f1e2d3c-1234-4abc-9def-0123456789ab"
    assert mask(ifa) == "6f1e2d3c-****-****-****-************"
    assert mask(ZERO_IFA) != "00000000-****-****-****-************"
    assert mask("abcdef") == "abcdef" and mask("abcdefg") == "abcd…"
    assert ifa not in inspect_tag(f"{hop(0)}?ifa={ifa}", client=world({hop(0): (200, one())})[0]).model_dump_json(
        exclude={"input", "hops"}
    )


def test_a_wrapper_only_passes_on_what_belongs_to_the_video() -> None:
    companion = COMPANION.format(f'<TrackingEvents><Tracking event="creativeView">{H}/wc</Tracking></TrackingEvents>')
    video = (
        f'<Linear><TrackingEvents><Tracking event="start">{H}/ws</Tracking></TrackingEvents>'
        f"<VideoClicks><ClickTracking>{H}/wk</ClickTracking></VideoClicks></Linear>"
    )
    creatives = f"<Creatives><Creative>{video}</Creative><Creative>{companion}</Creative></Creatives></Wrapper>"
    clicks = f"<VideoClicks><ClickTracking>{H}/k</ClickTracking></VideoClicks>"
    got = look({hop(0): wrap(hop(1)).replace("</Wrapper>", creatives), hop(1): one(body=linear(more=clicks))}).ads[0]
    assert got.click_tracking == [f"{H}/wk", f"{H}/k"]
    assert [t.url for t in got.tracking] == [f"{H}/ws", *(f"{H}/t/{q}" for q in QUARTILES)]
    assert got.impressions == [f"{H}/wi", f"{H}/i"]
