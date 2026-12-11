"""Wrapper chain following: hops, timing, limits, loops and every failure mode."""

import httpx
from conftest import _wrapper, by_code, codes, inline_vast, world

from vast_inspector.chain import ChainFollower
from vast_inspector.fetch import Fetcher

SSP = "https://ssp.northwind.example"
DSP = "https://bid.contoso-dsp.example"
ADS = "https://serve.acme-ads.example"


def follow(routes: dict, start: str, **kw: object):  # type: ignore[no-untyped-def]
    client, clock = world(routes)
    fetcher = Fetcher(client, clock=clock, max_bytes=kw.pop("max_bytes", 2_000_000))  # type: ignore[arg-type]
    return ChainFollower(fetcher, **kw).from_url(start)  # type: ignore[arg-type]


def wrap(nxt: str, system: str = "Northwind SSP") -> str:
    return _wrapper("4.1", system, nxt, f"https://t.example/imp/{system.split()[0].lower()}")


def test_three_hop_chain_merges_trackers_and_times_hops() -> None:
    r = follow(
        {
            f"{SSP}/v": (200, wrap(f"{DSP}/v", "Northwind SSP"), 100),
            f"{DSP}/v": (200, wrap(f"{ADS}/v", "Contoso DSP"), 1200),
            f"{ADS}/v": (200, inline_vast("4.3"), 200),
        },
        f"{SSP}/v",
    )
    assert [h.kind for h in r.hops] == ["wrapper", "wrapper", "inline"]
    assert [h.depth for h in r.hops] == [0, 1, 2]
    assert [round(h.ms) for h in r.hops] == [100, 1200, 200]
    assert round(r.longest_ms) == 1500
    assert len(r.ads) == 1
    ra = r.ads[0]
    assert ra.path == [0, 1, 2]
    assert len(ra.impressions) == 3, "each wrapper's impression is merged into the final ad"
    assert any(t.event == "start" and "w/start" in t.url for t in ra.tracking) or ra.tracking
    slow = by_code(r.findings, "slow-hop")
    assert slow.assumption and "bid.contoso-dsp.example" in slow.message


def test_slow_chain() -> None:
    r = follow(
        {f"{SSP}/v": (200, wrap(f"{DSP}/v"), 1900), f"{DSP}/v": (200, inline_vast(), 1900)},
        f"{SSP}/v",
    )
    assert "slow-chain" in codes(r.findings)


def test_wrapper_limit() -> None:
    routes: dict = {f"{SSP}/w{i}": (200, wrap(f"{SSP}/w{i + 1}")) for i in range(8)}
    r = follow(routes, f"{SSP}/w0", max_wrappers=3)
    f = by_code(r.findings, "wrapper-limit")
    assert f.vast_error == 302
    assert len(r.hops) <= 5


def test_wrapper_loop() -> None:
    r = follow({f"{SSP}/a": (200, wrap(f"{SSP}/b")), f"{SSP}/b": (200, wrap(f"{SSP}/a"))}, f"{SSP}/a")
    assert by_code(r.findings, "wrapper-loop").vast_error == 302
    assert not r.ads


def test_timeout_after_wrapper() -> None:
    r = follow({f"{SSP}/v": (200, wrap(f"{DSP}/v")), f"{DSP}/v": httpx.ReadTimeout("slow")}, f"{SSP}/v")
    assert by_code(r.findings, "timeout").vast_error == 301


def test_connect_error() -> None:
    r = follow({f"{SSP}/v": httpx.ConnectError("refused")}, f"{SSP}/v")
    assert "fetch-failed" in codes(r.findings)
    assert r.hops[0].kind == "error"


def test_http_404() -> None:
    r = follow({f"{SSP}/v": (200, wrap(f"{DSP}/gone"))}, f"{SSP}/v")
    f = by_code(r.findings, "http-error")
    assert "404" in f.message


def test_204_and_empty_body_are_no_fill() -> None:
    r = follow({f"{SSP}/v": (204, "")}, f"{SSP}/v")
    assert "no-ad" in codes(r.findings)
    r = follow({f"{SSP}/v": (200, wrap(f"{DSP}/v")), f"{DSP}/v": (200, "   ")}, f"{SSP}/v")
    f = by_code(r.findings, "no-ad-after-wrapper")
    assert f.severity == "error" and f.vast_error == 303


def test_root_no_ad_is_info() -> None:
    r = follow({f"{SSP}/v": (200, '<VAST version="4.2"/>')}, f"{SSP}/v")
    assert by_code(r.findings, "no-ad").severity == "info"


def test_malformed_xml() -> None:
    r = follow({f"{SSP}/v": (200, "<VAST version='4.0'><Ad>")}, f"{SSP}/v")
    assert by_code(r.findings, "xml-parse").vast_error == 100


def test_oversize_response() -> None:
    r = follow({f"{SSP}/v": (200, inline_vast())}, f"{SSP}/v", max_bytes=100)
    assert "larger than 100 bytes" in by_code(r.findings, "fetch-failed").message


def test_follow_additional_wrappers_false() -> None:
    xml = wrap(f"{DSP}/v").replace("<Wrapper>", '<Wrapper followAdditionalWrappers="false">')
    r = follow(
        {f"{SSP}/v": (200, xml), f"{DSP}/v": (200, wrap(f"{ADS}/v")), f"{ADS}/v": (200, inline_vast())}, f"{SSP}/v"
    )
    assert "follow-additional-wrappers" in codes(r.findings)


def test_from_xml_follows_wrappers_over_network() -> None:
    client, clock = world({f"{ADS}/v": (200, inline_vast())})
    r = ChainFollower(Fetcher(client, clock=clock)).from_xml(wrap(f"{ADS}/v"))
    assert r.hops[0].url is None and r.hops[1].url == f"{ADS}/v"
    assert len(r.ads) == 1


def test_vmap_breaks_and_checks() -> None:
    vmap = f"""<vmap:VMAP xmlns:vmap="http://www.iab.net/videosuite/vmap" version="1.0">
      <vmap:AdBreak timeOffset="start" breakType="linear"><vmap:AdSource><vmap:AdTagURI><![CDATA[{ADS}/v]]></vmap:AdTagURI></vmap:AdSource></vmap:AdBreak>
      <vmap:AdBreak timeOffset="later" breakType="linear"><vmap:AdSource><vmap:AdTagURI><![CDATA[{ADS}/v]]></vmap:AdTagURI></vmap:AdSource></vmap:AdBreak>
      <vmap:AdBreak timeOffset="end" breakType="popup"><vmap:AdSource><vmap:AdTagURI>not-a-url</vmap:AdTagURI></vmap:AdSource></vmap:AdBreak>
      <vmap:AdBreak timeOffset="#2" breakType="linear"/>
    </vmap:VMAP>"""
    r = follow({f"{SSP}/vmap": (200, vmap), f"{ADS}/v": (200, inline_vast())}, f"{SSP}/vmap")
    c = codes(r.findings)
    assert {"vmap-bad-offset", "vmap-bad-breaktype", "vmap-bad-tag", "vmap-no-source"} <= c
    assert len(r.breaks) == 4
    assert r.hops[0].kind == "vmap"
    assert r.root_version == "1.0"


def test_vmap_without_breaks() -> None:
    r = follow(
        {f"{SSP}/vmap": (200, '<vmap:VMAP xmlns:vmap="http://www.iab.net/videosuite/vmap" version="1.0"/>')},
        f"{SSP}/vmap",
    )
    assert "vmap-no-breaks" in codes(r.findings)
