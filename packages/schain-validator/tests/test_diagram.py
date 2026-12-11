"""The supply-path diagram in its three forms."""

import xml.etree.ElementTree as ET

from schain_validator import mermaid, svg, text_diagram, validate_chain
from schain_validator.diagram import boxes, edge_label, render_diagram
from schain_validator.models import ChainReport, Hop


def test_text_diagram_for_a_clean_chain() -> None:
    r = validate_chain("demo:clean")
    assert r.diagram == text_diagram(r)
    assert r.diagram.splitlines() == [
        "[ Acme Media ]  Publisher · acme-news.example",
        "   │  ✓ node 1: sid pub-1001 · PUBLISHER · ads.txt DIRECT",
        "   ▼",
        "[ brightpath-ssp.example ]  SSP / exchange · Brightpath SSP",
        "   │  ✓ node 2: sid bp-778 · INTERMEDIARY · ads.txt RESELLER",
        "   ▼",
        "[ openlane-exchange.example ]  Reseller",
        "   │  bid request",
        "   ▼",
        "[ Buyer ]  DSP",
    ]


def test_boxes_for_incomplete_and_unknown_publisher() -> None:
    r = validate_chain("demo:incomplete")
    first = boxes(r)[0]
    assert (first.title, first.dashed, first.status) == ("Unknown upstream", True, "warning")
    r = validate_chain("demo:missing-hop")
    assert boxes(r)[0].title == "acme-news.example"  # node 1 is an intermediary, so its name is not the publisher
    r = validate_chain("1.0,1!nobody.example,1,1", demo=True)
    assert boxes(r)[0].title == "Publisher" and [b.title for b in boxes(r)][-1] == "Buyer"


def test_edge_labels() -> None:
    def hop(**kw: object) -> Hop:
        return Hop(node=1, asi="a.example", sid="1", hp=1, role="x", **kw)  # type: ignore[arg-type]

    assert edge_label(hop()) == ["sid 1", "sellers.json not checked"]
    assert edge_label(hop(sellers_json="ok", seller="found", seller_type="BOTH", ads_txt="both")) == [
        "sid 1",
        "BOTH",
        "ads.txt both",
    ]
    assert edge_label(hop(sellers_json="ok", seller="found")) == ["sid 1", "seller type missing"]
    assert (
        edge_label(hop(sellers_json="ok", seller="confidential", seller_type="INTERMEDIARY"))[1]
        == "INTERMEDIARY confidential"
    )
    assert edge_label(hop(sellers_json="ok", seller="not-found", ads_txt="not-listed")) == [
        "sid 1",
        "not in sellers.json",
        "not in ads.txt",
    ]
    assert edge_label(hop(sellers_json="unreachable"))[1] == "sellers.json unreachable"
    assert edge_label(hop(sellers_json="ok"))[1] == "not looked up"
    assert edge_label(Hop(node=1, asi="a.example", sid="", hp=0, role="x")) == [
        "sid ?",
        "sellers.json not checked",
        "hp=0",
    ]


def test_mermaid() -> None:
    r = validate_chain("demo:unauthorized", diagram="mermaid")
    assert r.diagram == mermaid(r)
    lines = r.diagram.splitlines()
    assert lines[0] == "flowchart LR"
    assert '    n0["Northwind Sports<br/><small>Publisher · northwind-sports.example</small>"]' in lines
    assert '    n2 -->|"✗ sid hv-42<br/>INTERMEDIARY<br/>not in ads.txt"| n3' in lines
    assert "    linkStyle 2 stroke:#cf222e,stroke-width:2px" in lines
    assert "stroke-dasharray" in mermaid(validate_chain("demo:incomplete"))


def test_svg_is_well_formed_and_shows_every_hop() -> None:
    for name in ("clean", "unauthorized", "incomplete", "ctv", "malformed"):
        r = validate_chain(f"demo:{name}", diagram="svg")
        root = ET.fromstring(r.diagram or "")
        assert root.tag.endswith("svg")
        texts = [t.text or "" for t in root.iter("{http://www.w3.org/2000/svg}text")]
        for hop in r.hops:
            assert f"node {hop.node}" in texts
        assert "Buyer" in texts and "bid request" in texts
    assert "stroke-dasharray='6 4'" in svg(validate_chain("demo:incomplete"))


def test_empty_report_has_no_diagram() -> None:
    empty = ChainReport(verdict="x", ok=False, source="x")
    assert text_diagram(empty) == "" and mermaid(empty) == "" and svg(empty) == ""
    assert render_diagram(empty, "text") is None and render_diagram(empty, "none") is None
    assert render_diagram(validate_chain("demo:clean"), "something-else").startswith("[ Acme Media ]")  # type: ignore[union-attr]
