import pytest
from conftest import FIXTURES, GOOD_MEDIA, _inline, _vast, inline_vast

from vast_inspector.models import VastDoc, VmapDoc
from vast_inspector.parse import ParseError, parse_document, parse_duration, parse_xml


@pytest.mark.parametrize(
    ("raw", "seconds"),
    [("00:00:30", 30.0), ("00:01:00.500", 60.5), ("1:02:03", 3723.0), ("00:00:15.5", 15.5)],
)
def test_parse_duration(raw: str, seconds: float) -> None:
    assert parse_duration(raw) == seconds


@pytest.mark.parametrize("raw", [None, "", "30", "00:60:00", "abc", "00:00:30.12345"])
def test_parse_duration_rejects(raw: str | None) -> None:
    assert parse_duration(raw) is None


def test_parse_xml_refuses_empty_and_garbage() -> None:
    with pytest.raises(ParseError):
        parse_xml(b"   ")
    with pytest.raises(ParseError):
        parse_xml("<VAST><Ad>")


def test_parse_xml_strips_bom() -> None:
    root = parse_xml("﻿<VAST version='4.2'/>".encode())
    assert root.tag == "VAST"


def test_parse_xml_refuses_dtd_entities() -> None:
    bomb = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><VAST version="4.0">&a;</VAST>'
    with pytest.raises(ParseError):
        parse_xml(bomb)


def test_parse_inline_fields() -> None:
    doc = parse_document(inline_vast("4.3", ad_id="acme-9", verification=True))
    assert isinstance(doc, VastDoc)
    assert doc.version == "4.3"
    ad = doc.ads[0]
    assert ad.kind == "inline" and ad.id == "acme-9"
    assert ad.ad_system == "Acme Ads"
    lin = ad.linear
    assert lin is not None and lin.duration_s == 30.0
    assert len(lin.media_files) == 3
    assert lin.mezzanines
    assert lin.universal_ad_ids[0].value == "ACME0001000H"
    assert {t.event for t in lin.tracking} >= {"start", "complete"}
    assert ad.verifications and ad.verifications[0].vendor == "verify.example-omid"


def test_parse_wrapper() -> None:
    doc = parse_document(_wrapper_xml())
    assert isinstance(doc, VastDoc)
    ad = doc.ads[0]
    assert ad.kind == "wrapper"
    assert ad.wrapper_url == "https://next.example/vast"
    assert ad.impressions


def _wrapper_xml() -> str:
    from conftest import _wrapper

    return _wrapper("4.1", "Northwind SSP", "https://next.example/vast", "https://t.example/imp")


def test_parse_no_ad_root_error() -> None:
    doc = parse_document('<VAST version="4.2"><Error><![CDATA[https://t.example/e]]></Error></VAST>')
    assert isinstance(doc, VastDoc)
    assert doc.ads == [] and doc.errors == ["https://t.example/e"]


def test_parse_not_vast() -> None:
    with pytest.raises(ParseError):
        parse_document("<html><body>hi</body></html>")


def test_parse_vast3_extensions_for_ctv() -> None:
    """VAST 2.0/3.x carry UniversalAdId and Mezzanine as Extensions (CTV addendum 2024)."""
    doc = parse_document((FIXTURES / "vast3_ctv_extensions.xml").read_text())
    assert isinstance(doc, VastDoc)
    lin = doc.ads[0].linear
    assert lin is not None
    assert lin.universal_ad_ids and lin.universal_ad_ids[0].value == "CONT0002000H"
    assert lin.mezzanines and lin.mezzanines[0].via_extension


def test_parse_nonlinear_and_companion() -> None:
    doc = parse_document((FIXTURES / "vast44_nonlinear.xml").read_text())
    assert isinstance(doc, VastDoc)
    kinds = [c.kind for c in doc.ads[0].creatives]
    assert kinds == ["linear", "nonlinear", "companion"]
    nl = doc.ads[0].creatives[1]
    assert nl.media_files, "VAST 4.4 allows MediaFiles under NonLinear"


def test_parse_vmap() -> None:
    doc = parse_document((FIXTURES / "vmap.xml").read_text())
    assert isinstance(doc, VmapDoc)
    assert [b.time_offset for b in doc.breaks] == ["start", "50%", "end"]
    assert [b.source for b in doc.breaks] == ["vast", "tag", "none"]
    assert doc.breaks[0].vast is not None and doc.breaks[0].vast.ads


def test_parse_pod_sequences() -> None:
    xml = _vast(
        "4.2", _inline("4.2", ad_id="a", seq=1, media=GOOD_MEDIA), _inline("4.2", ad_id="b", seq=2, media=GOOD_MEDIA)
    )
    doc = parse_document(xml)
    assert isinstance(doc, VastDoc)
    assert [a.sequence for a in doc.ads] == [1, 2]
