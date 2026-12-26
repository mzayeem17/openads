"""Known answers for gam_check_creatives, on real files in a folder.

Each case gives the sheet row(s), the files and the checks expected to fail, in any order. The line "Contoso – Spring –
Display" takes 300x250 and 728x90 and has no creatives yet. ``FIRST`` may be fixed against; ``HELD_BACK`` was written
before the tool ran on it.
"""

from __future__ import annotations

import random
import struct
from pathlib import Path
from typing import Any

import pytest
from gam_world import Net

from openads_gam.creative_check import html5, png, zipped

LINE = "Contoso – Spring – Display"
PIXEL = "https://pixel.example/i?cb=%%CACHEBUSTER%%"
SHOP = "https://contoso.example/spring"
BG = {"bg.png": png(30, 30)}


def jpg(w: int, h: int) -> bytes:
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0" + b"\0" * 9
    return (
        b"\xff\xd8"
        + app0
        + b"\xff\xc0"
        + struct.pack(">HBHHB", 11, 8, h, w, 1)
        + b"\0" * 20
        + b"\xff\xd9"
    )


def gif(w: int, h: int) -> bytes:
    return b"GIF89a" + struct.pack("<HH", w, h) + b"\0" * 20


def row(**over: str) -> dict[str, str]:
    base = {
        "Creative name": "Spring 300x250",
        "File": "a.png",
        "Size": "300x250",
        "Line item": LINE,
        "Click URL": SHOP,
        "Tracker": PIXEL,
    }
    names = {
        "name": "Creative name",
        "file": "File",
        "size": "Size",
        "line": "Line item",
        "click": "Click URL",
        "tracker": "Tracker",
        "tag": "Tag",
    }
    return base | {names[k]: v for k, v in over.items()}


def one(
    want: list[str],
    data: bytes | None = None,
    *,
    limit: float | None = None,
    folder: bool = True,
    more: dict[str, bytes] | None = None,
    **over: str,
) -> Any:
    name = over.get("file", "a.png")
    files = {} if data is None else {name: data}
    return [row(**over)], files | (more or {}), {"max_kb": limit}, folder, want


def zip_(
    want: list[str], files: dict[str, str | bytes] | None = None, body: str = "", **over: Any
) -> Any:
    size = over.pop("size", "300x250")
    files = (
        files
        if files is not None
        else {"index.html": html5(size, body=body or '<img src="bg.png">'), **BG}
    )
    return one(want, zipped(files), file="a.zip", size=size, **over)


def page(head: str = "", body: str = "", tag: bool = True, size: bool = True) -> str:
    return ("<html><head>" + ('<meta name="ad.size" content="width=300,height=250">' if size else "")
            + ('<script>var clickTag = "https://contoso.example/";</script>' if tag else "") + head
            + '</head><body><a href="javascript:void(window.open(clickTag))">x</a>' + body + "</body></html>")  # fmt: skip


def many(want: list[str], *rows: dict[str, str], files: dict[str, bytes]) -> Any:
    return list(rows), files, {}, True, want


OK = png(300, 250)
NOISE = random.Random(1).randbytes(700_000)

FIRST: dict[str, Any] = {
    "clean_png": one([], OK),
    "clean_jpg": one([], jpg(300, 250), file="a.jpg"),
    "clean_gif": one([], gif(300, 250), file="a.gif"),
    "clean_leaderboard": one([], png(728, 90), size="728x90"),
    "clean_zip": zip_([]),
    "clean_html_file": one([], page().encode(), file="a.html"),
    "clean_zip_without_click_url": zip_([], click=""),
    "clean_size_written_with_spaces": one([], OK, size="300 x 250"),
    "clean_size_from_the_file": one([], OK, size=""),
    "clean_subfolder_assets": zip_([], {"index.html": page(body='<img src="img/a.png">'), "img/a.png": OK}),
    "clean_no_tracker": one([], OK, tracker=""),
    "clean_two_trackers": one([], OK, tracker=f"{PIXEL} https://verify.example/x?r=[timestamp]"),
    "clean_mac_zip": zip_([], {"index.html": page(), "__MACOSX/._index.html": b"\0", ".DS_Store": b"\0"}),
    "clean_studio_exit": zip_([], {"index.html": page(tag=False, head="<script>function go(){Enabler.exit('main')}</script>")}),
    "clean_google_library": zip_([], {"index.html": page(head='<script src="https://s0.2mdn.net/ads/studio/Enabler.js"></script>')}),
    "clean_data_image": zip_([], {"index.html": page(body='<img src="data:image/gif;base64,R0lGOD">')}),
    "clean_numbered_click_tag": zip_([], {"index.html": page(tag=False, head='<script>var clickTag1 = "https://contoso.example/";</script>')}),
    "clean_tag_only": one([], None, file="", tag='<script src="https://ads.example/t.js"></script>', click="", tracker=""),
    "clean_no_line_given": one([], OK, line=""),
    "clean_heavy_but_allowed": one([], png(300, 250, 149_000)),
    "clean_sheet_only": one([], None, folder=False),
    "missing_file": one(["file"]),
    "file_not_named": one(["file"], None, file=""),
    "text_called_png": one(["file"], b"hello there, this is not an image"),
    "gif_called_png": one(["file"], gif(300, 250)),
    "broken_zip": one(["file"], b"PK\x03\x04 nothing", file="a.zip"),
    "wrong_file_for_the_size": one(["size_mismatch"], png(300, 600)),
    "double_size": one(["double_resolution"], png(600, 500)),
    "size_the_line_does_not_take": one(["size_not_on_line"], png(160, 600), size="160x600"),
    "no_such_line": one(["line_item"], OK, line="Fabrikam – Autumn – Video"),
    "no_name": one(["name"], OK, name=""),
    "heavy_image": one(["heavy_file"], png(300, 250, 200_000)),
    "own_limit": one(["heavy_file"], png(300, 250, 60_000), limit=50),
    "no_click_url": one(["click_url"], OK, click=""),
    "http_click_url": one(["click_url"], OK, click="http://contoso.example/spring"),
    "broken_click_url": one(["click_url"], OK, click="contoso spring page"),
    "http_tracker": one(["tracker"], OK, tracker="http://pixel.example/i?cb=%%CACHEBUSTER%%"),
    "tracker_without_cachebuster": one(["tracker"], OK, tracker="https://pixel.example/i"),
    "tracker_as_html": one(["tracker"], OK, tracker="<img src='https://pixel.example/i?cb=%%CACHEBUSTER%%'>"),
    "http_tag": one(["tag"], None, file="", click="", tag='<script src="http://ads.example/t.js"></script>'),
    "no_click_tag": zip_(["click_tag"], {"index.html": page(tag=False)}),
    "no_html_in_zip": zip_(["no_html"], {"banner.psd": b"x", "bg.png": OK}),
    "zipped_folder": zip_(["html_not_at_root"], {"banner/index.html": page()}),
    "zipped_deep_folder": zip_(["html_not_at_root"], {"export/final/index.html": page()}),
    "two_pages": zip_(["several_html"], {"a.html": page(), "b.html": page()}),
    "no_size_tag": zip_(["ad_size_tag"], {"index.html": page(size=False)}),
    "zip_of_another_size": zip_(["size_mismatch"], {"index.html": html5("300x600", body="x")}),
    "missing_image": zip_(["missing_asset"], {"index.html": page(body='<img src="hero.jpg">')}),
    "http_image": zip_(["insecure_asset"], {"index.html": page(body='<img src="http://cdn.example/hero.jpg">')}),
    "image_on_another_server": zip_(["external_asset"], {"index.html": page(body='<img src="https://cdn.example/hero.jpg">')}),
    "fixed_link": zip_(["fixed_click_url"], {"index.html": page(body='<a href="https://contoso.example/x">x</a>')}),
    "fixed_window_open": zip_(["fixed_click_url"], {"index.html": page(head="<script>function g(){window.open('https://contoso.example/')}</script>")}),
    "over_one_megabyte": zip_(["over_gam_limit"], {"index.html": page(), "v.bin": NOISE * 2}),
    "small_zip_big_inside": zip_(["over_gam_limit"], {"index.html": page(), "v.txt": b"0" * 2_000_000}),
    "heavy_zip": zip_(["heavy_file"], {"index.html": page(), "v.bin": NOISE}),
    "same_name_twice": many(["name", "name"], row(), row(file="b.png"), files={"a.png": OK, "b.png": OK}),
    "path_outside_the_folder": one(["file"], None, file="../secret.png"),
    "css_image_missing": zip_(["missing_asset"], {"index.html": page(head='<link rel="stylesheet" href="s.css">'), "s.css": "body{background:url(bg.png)}"}),
    "three_problems": one(["click_url", "size_mismatch", "tracker"], png(300, 600), click="", tracker="http://pixel.example/i"),
    "html_without_click_tag": one(["click_tag"], page(tag=False).encode(), file="a.html"),
}  # fmt: skip

HELD_BACK: dict[str, Any] = {
    "clean_jpeg_ending": one([], jpg(300, 250), file="a.jpeg"),
    "clean_upper_case_ending": one([], OK, file="A.PNG"),
    "clean_times_sign": one([], OK, size="300×250"),
    "clean_728_zip": zip_([], size="728x90"),
    "clean_css_image": zip_([], {"index.html": page(head='<link rel="stylesheet" href="css/s.css">'), "css/s.css": "a{background:url('../bg.png')}", **BG}),
    "clean_inline_style": zip_([], {"index.html": page(body='<div style="background-image:url(bg.png)"></div>'), **BG}),
    "clean_style_block": zip_([], {"index.html": page(head="<style>.x{background:url(bg.png)}</style>"), **BG}),
    "clean_query_string": zip_([], {"index.html": page(body='<img src="bg.png?v=3">'), **BG}),
    "clean_encoded_space": zip_([], {"index.html": page(body='<img src="my%20bg.png">'), "my bg.png": OK}),
    "clean_click_tag_in_js_file": zip_([], {"index.html": page(tag=False, head='<script src="m.js"></script>'), "m.js": 'var clickTag="https://contoso.example/";'}),
    "clean_upper_click_tag": zip_([], {"index.html": page(tag=False, head='<script>var clickTAG = "https://contoso.example/";</script>')}),
    "clean_svg_namespace": zip_([], {"index.html": page(body='<svg xmlns="http://www.w3.org/2000/svg"></svg>')}),
    "clean_google_font": zip_([], {"index.html": page(head='<link rel="stylesheet" href="https://fonts.googleapis.com/css?family=A">')}),
    "clean_index_beside_another": zip_([], {"index.html": page(), "about.html": page()}),
    "clean_helper_page_in_folder": zip_([], {"index.html": page(), "parts/x.html": "<p>x</p>"}),
    "clean_dot_slash": zip_([], {"index.html": page(body='<img src="./bg.png">'), **BG}),
    "clean_two_trackers_by_comma": one([], OK, tracker=f"{PIXEL}, {PIXEL}&b=1"),
    "clean_tracker_with_semicolons": one([], OK, tracker="https://ad.example/ddm/N1.2;sz=300x250;ord=[timestamp];dc_lat="),
    "clean_tracker_with_commas": one([], OK, tracker="https://pixel.example/i?a=1,2,3&cb=%%CACHEBUSTER%%"),
    "clean_mobile_banner_weight": one([], png(320, 50, 49_000), size="320x50", line=""),
    "clean_billboard_weight": one([], png(970, 250, 240_000), size="970x250", line=""),
    "clean_half_page_weight": one([], png(300, 600, 240_000), size="300x600", line=""),
    "clean_zip_of_400_kb": zip_([], {"index.html": page(), "v.bin": NOISE[:400_000]}),
    "clean_own_limit_met": one([], png(300, 250, 40_000), limit=50),
    "clean_other_line_case": one([], OK, line=LINE.upper()),
    "clean_hyphens_for_dashes": one([], OK, line="Contoso - Spring - Display"),
    "clean_file_in_subfolder": one([], OK, file="spring/a.png"),
    "clean_two_rows": many([], row(), row(name="Spring 728x90", file="b.png", size="728x90"), files={"a.png": OK, "b.png": png(728, 90)}),
    "clean_nothing_but_name_and_file": one([], OK, size="", line="", tracker=""),
    "clean_click_url_with_query": one([], OK, click="https://contoso.example/spring?utm_source=a&utm_medium=b"),
    "empty_file": one(["file"], b""),
    "png_called_jpg": one(["file"], OK, file="a.jpg"),
    "png_called_zip": one(["file"], OK, file="a.zip"),
    "one_pixel_out": one(["size_mismatch"], png(300, 251)),
    "swapped_sides": one(["size_mismatch"], png(250, 300)),
    "double_of_another_size": one(["size_mismatch"], png(1456, 180)),
    "size_from_file_not_on_line": one(["size_not_on_line"], png(320, 50), size=""),
    "mobile_banner_too_heavy": one(["heavy_file"], png(320, 50, 60_000), size="320x50", line=""),
    "leaderboard_too_heavy": one(["heavy_file"], png(728, 90, 160_000), size="728x90"),
    "file_scheme_click": one(["click_url"], OK, click="file:///c/landing.html"),
    "click_without_scheme": one(["click_url"], OK, click="www.contoso.example"),
    "click_with_a_space": one(["click_url"], OK, click="https://contoso.example/spring sale"),
    "one_bad_tracker_of_two": one(["tracker"], OK, tracker=f"{PIXEL} http://verify.example/x?r=[timestamp]"),
    "both_trackers_bad": one(["tracker", "tracker"], OK, tracker="https://a.example/x https://b.example/y"),
    "script_as_tracker": one(["tracker"], OK, tracker='<script src="https://verify.example/v.js"></script>'),
    "http_click_in_zip_row": zip_(["click_url"], click="http://contoso.example/"),
    "missing_script": zip_(["missing_asset"], {"index.html": page(head='<script src="gsap.min.js"></script>')}),
    "missing_video": zip_(["missing_asset"], {"index.html": page(body='<video poster="p.jpg"><source src="v.mp4"></video>'), "v.mp4": b"0"}),
    "two_missing_is_one_problem": zip_(["missing_asset"], {"index.html": page(body='<img src="a.jpg"><img src="b.jpg">')}),
    "http_script": zip_(["insecure_asset"], {"index.html": page(head='<script src="http://cdn.example/gsap.js"></script>')}),
    "http_in_css": zip_(["insecure_asset"], {"index.html": page(head='<link rel="stylesheet" href="s.css">'), "s.css": "a{background:url(http://cdn.example/a.png)}"}),
    "external_and_missing": zip_(["external_asset", "missing_asset"], {"index.html": page(body='<img src="https://cdn.example/a.jpg"><img src="b.jpg">')}),
    "protocol_relative": zip_(["external_asset"], {"index.html": page(body='<img src="//cdn.example/a.jpg">')}),
    "click_tag_only_compared": zip_(["click_tag"], {"index.html": page(tag=False, head="<script>if (window.clickTag == 1) {}</script>")}),
    "click_tag_used_but_never_set": zip_(["click_tag"], {"index.html": page(tag=False, body='<div onclick="window.open(window.clickTag)"></div>')}),
    "location_href": zip_(["fixed_click_url"], {"index.html": page(head="<script>function g(){window.location.href='https://contoso.example/'}</script>")}),
    "wrong_size_and_no_click_tag": zip_(["click_tag", "size_mismatch"], {"index.html": html5("160x600", click_tag=False, body="x")}),
    "lone_html_with_an_image": one(["missing_asset"], page(body='<img src="bg.png">').encode(), file="a.html"),
    "folder_and_no_size_tag": zip_(["ad_size_tag", "html_not_at_root"], {"b/index.html": page(size=False)}),
    "no_name_and_no_line": one(["line_item", "name"], OK, name="", line="Nope – Nope – Nope"),
    "same_name_other_case": many(["name", "name"], row(), row(name="SPRING 300X250", file="b.png"), files={"a.png": OK, "b.png": OK}),
    "one_bad_row_of_two": many(["size_mismatch"], row(), row(name="Two", file="b.png"), files={"a.png": OK, "b.png": png(1, 1)}),
    "http_click_sheet_only": one(["click_url"], None, folder=False, click="http://contoso.example/"),
    "size_not_on_line_sheet_only": one(["size_not_on_line"], None, folder=False, size="970x250"),
}  # fmt: skip


def run(case: Any, tmp_path: Path) -> list[str]:
    rows, files, args, folder, _ = case
    for name, data in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(data)
    n = Net()
    n.line(
        LINE,
        n.order("Contoso Spring", "Contoso"),
        [n.unit("contoso-news/home/top")],
        sizes=("300x250", "728x90"),
        creatives=[],
    )
    heads = list(dict.fromkeys(k for r in rows for k in r))

    def cell(v: str) -> str:
        return '"' + v.replace('"', '""') + '"'

    sheet = (
        "\n".join([",".join(heads), *(",".join(cell(r.get(h, "")) for h in heads) for r in rows)])
        + "\n"
    )
    out = n.call(
        "gam_check_creatives", sheet=sheet, folder=str(tmp_path) if folder else None, **args
    )
    return sorted(i["check"] for r in out["creatives"] for i in r["issues"])


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str, tmp_path: Path) -> None:
    assert run(FIRST[name], tmp_path) == sorted(FIRST[name][-1])


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str, tmp_path: Path) -> None:
    assert run(HELD_BACK[name], tmp_path) == sorted(HELD_BACK[name][-1])
