"""The parts of the creative check that the labelled cases do not pin down: limits, headers, coverage and the demo."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest
from gam_world import Net
from openads_core.connectors.base import ConnectorError
from openads_core.runtime import Runtime
from openads_core.server import all_tools

from openads_gam.creative_check import html5, image_size, png, weight_limit, zipped
from openads_gam.product import PRODUCT


def test_iab_weight_by_size() -> None:
    for size, kb in {(320, 50): 50, (300, 150): 50, (320, 100): 50, (300, 151): 150, (728, 90): 150, (970, 90): 150,
                     (160, 600): 150, (500, 250): 150, (500, 251): 200, (700, 250): 200, (700, 251): 250,
                     (970, 250): 250, (300, 600): 250, (1000, 250): 250, (1000, 251): 300}.items():  # fmt: skip
        assert weight_limit(size) == kb, size


def test_weight_limit_is_inclusive(tmp_path: Path) -> None:
    n = Net()
    for size, issues in ((150_000, []), (150_001, ["heavy_file"])):
        (tmp_path / "a.png").write_bytes(png(300, 250, size))
        assert (tmp_path / "a.png").stat().st_size == size
        out = n.call(
            "gam_check_creatives",
            sheet="Name,File,Click URL\nA,a.png,https://a.example/\n",
            folder=str(tmp_path),
        )
        assert [i["check"] for i in out["creatives"][0]["issues"]] == issues
    assert "150 kB; the limit for 300x250 is 150 kB" in out["creatives"][0]["issues"][0]["finding"]


def test_jpeg_headers() -> None:
    def seg(marker: int, body: bytes) -> bytes:
        return bytes((0xFF, marker)) + struct.pack(">H", len(body) + 2) + body

    frame = b"\x08" + struct.pack(">HH", 250, 300) + b"\x03"
    decoy = b"\x08" + struct.pack(">HH", 1, 1) + b"\x03"
    start = b"\xff\xd8"
    assert image_size(start + seg(0xC0, frame), "JPEG") == (300, 250)
    assert image_size(
        start + seg(0xE0, b"x" * 40) + seg(0xC4, decoy) + seg(0xC2, frame), "JPEG"
    ) == (300, 250)
    assert image_size(start + b"\xff\xff" + seg(0xC0, frame)[1:], "JPEG") == (300, 250)  # padding
    assert image_size(start + b"\xff\xd0\xff\x01" + seg(0xCF, frame), "JPEG") == (300, 250)
    assert image_size(start + seg(0xC8, decoy) + seg(0xCC, decoy) + seg(0xC1, frame), "JPEG") == (
        300,
        250,
    )
    assert image_size(start + seg(0xE0, b"x" * 40), "JPEG") is None
    assert image_size(start + b"\0" * 40, "JPEG") is None
    assert image_size(png(3, 4)[:24], "PNG") == (3, 4) and image_size(png(3, 4)[:23], "PNG") is None
    assert (
        image_size(b"GIF87a\x03\0\x04\0", "GIF") == (3, 4)
        and image_size(b"GIF87a\x03\0\x04", "GIF") is None
    )


def test_what_a_line_still_lacks(tmp_path: Path) -> None:
    n = Net()
    o = n.order("Contoso Spring", "Contoso")
    u = n.unit("contoso-news/home/top")
    has = n.creative("728x90")
    n.line("Contoso – A – Display", o, [u], sizes=("300x250", "728x90", "320x50"), creatives=[has])
    sheet = "Name,Size,Line item,Click URL\nA,300x250,Contoso – A – Display,https://a.example/\n"
    out = n.call("gam_check_creatives", sheet=sheet)
    assert out["line_items_missing_sizes"][0]["sizes_without_creative"] == ["320x50"]
    assert (
        "1 line item(s) still lack" in out["verdict"]
        and "nothing wrong in the sheet" in out["verdict"]
    )
    assert (
        out["creatives"][0]["line_item"] == "Contoso – A – Display"
        and out["creatives"][0]["row"] == 1
    )
    assert "No folder was given" in out["assumptions"][0]


def test_folder_rules(tmp_path: Path) -> None:
    n = Net()
    sheet = "Name,File,Size\nA,a.mp4,640x480\nB,b.png,\n"
    (tmp_path / "b.png").write_bytes(png(300, 250))
    (tmp_path / "old.gif").write_bytes(b"GIF89a")
    (tmp_path / "notes.txt").write_text("x")
    out = n.call("gam_check_creatives", sheet=sheet, folder=str(tmp_path))
    assert out["files_not_in_sheet"] == ["old.gif"]
    assert len(out["not_checked"]) == 1 and out["not_checked"][0].startswith("a.mp4")
    assert out["creatives"][1]["size"] == "300x250"
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / ".key.png").write_bytes(png(1, 1))
    link = n.call(
        "gam_check_creatives", sheet="Name,File\nA,secret/.key.png\n", folder=str(tmp_path)
    )
    assert "hidden" in link["creatives"][0]["issues"][0]["finding"]
    with pytest.raises(ConnectorError, match="is not a folder"):
        n.call("gam_check_creatives", sheet=sheet, folder=str(tmp_path / "b.png"))
    with pytest.raises(ConnectorError, match="above 0"):
        n.call("gam_check_creatives", sheet=sheet, max_kb=0)
    with pytest.raises(ConnectorError, match="demo mode"):
        n.call("gam_check_creatives", sheet="demo:creatives")


def test_a_link_out_of_the_folder_is_refused(tmp_path: Path) -> None:
    (tmp_path / "in").mkdir()
    (tmp_path / "out.png").write_bytes(png(300, 250))
    (tmp_path / "in" / "a.png").symlink_to(tmp_path / "out.png")
    out = Net().call(
        "gam_check_creatives", sheet="Name,File\nA,a.png\n", folder=str(tmp_path / "in")
    )
    assert "outside the creative folder" in out["creatives"][0]["issues"][0]["finding"]


def test_a_zip_that_would_fill_memory_is_not_unpacked(tmp_path: Path) -> None:
    bomb = zipped({"index.html": html5("300x250") + " " * 20_100_000})
    assert len(bomb) < 100_000
    (tmp_path / "a.zip").write_bytes(bomb)
    out = Net().call("gam_check_creatives", sheet="Name,File\nA,a.zip\n", folder=str(tmp_path))
    assert [i["check"] for i in out["creatives"][0]["issues"]] == ["over_gam_limit"]


def test_several_sizes_in_one_cell(tmp_path: Path) -> None:
    (tmp_path / "a.png").write_bytes(png(728, 90))
    sheet = 'Name,File,Size,Click URL\nA,a.png,"300x250, {}",https://a.example/\n'
    ok = Net().call("gam_check_creatives", sheet=sheet.format("728x90"), folder=str(tmp_path))
    bad = Net().call("gam_check_creatives", sheet=sheet.format("320x50"), folder=str(tmp_path))
    assert ok["creatives"][0]["size"] == "728x90" and not ok["creatives"][0]["issues"]
    assert [i["check"] for i in bad["creatives"][0]["issues"]] == ["size_mismatch"]


def test_demo_sheet(rt: Runtime) -> None:
    tools = {t.name: t.fn for t in all_tools(PRODUCT, rt)}
    out = tools["gam_check_creatives"]("demo:creatives")
    got = [[i["check"] for i in r["issues"]] for r in out["creatives"]]
    assert got == [[], [], ["click_tag"], ["size_mismatch"], ["tracker", "heavy_file"]]
    assert out["verdict"].startswith("5 creative(s) checked: 3 not ready to upload")
    assert not out["line_items_missing_sizes"]
    rep = tools["gam_campaign_report"]("Tailspin Toys – Q4 Holiday")
    assert sum(c["impressions"] for c in rep["creatives"]) == pytest.approx(
        rep["totals"]["impressions"], abs=5
    )
    assert "640x480 video" in {s["name"] for s in rep["sizes"]}
