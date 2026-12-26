"""Checks creatives against a trafficking sheet before anyone uploads them to GAM.

The sheet names each creative, its file, size, line item, click URL and trackers. Files are only
read, never run: images from their headers, HTML5 zips from their file list and markup.

https://support.google.com/admanager/answer/7046799 (HTML5 rules)
https://support.google.com/admanager/answer/7046902 (1 MB limit, click tag required)
https://iabtechlab.com/standards/iab-display-advertising-guidelines/ (file weight)
"""

from __future__ import annotations

import io
import posixpath
import re
import struct
import zipfile
import zlib
from collections import Counter
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from openads_core.connectors.base import Connector, ConnectorError
from openads_core.files import refusal
from openads_core.model import Entity, EntityType
from openads_core.reconcile.importer import read_order

from openads_gam.pacing import with_creatives
from openads_gam.qa import CACHEBUSTER, SEVERITY, _issue, _match, io_sizes

IMAGES = {".png": "PNG", ".gif": "GIF", ".jpg": "JPEG", ".jpeg": "JPEG"}
PAGES = (".html", ".htm")
READ = (*IMAGES, ".zip", *PAGES)
GAM_HTML5_BYTES = 1_000_000  # zip, or everything in it once extracted
MAX_READ = 20_000_000
ALIASES = {
    "creative_name": ("creative_name", "creative", "name", "ad_name", "asset_name"),
    "file": ("file", "file_name", "filename", "asset", "creative_file"),
    "size": ("size", "creative_size", "dimensions", "ad_size"),
    "line_name": ("line_name", "line_item", "line_item_name", "line", "placement"),
    "line_item_id": ("line_item_id", "line_id", "gam_line_item_id"),
    "click_url": ("click_url", "landing_page", "click_through_url", "clickthrough", "url"),
    "trackers": (
        "trackers",
        "tracker",
        "impression_tracker",
        "impression_trackers",
        "impression_pixel",
        "third_party_impression_tracking_url",
    ),
    "tag": ("tag", "ad_tag", "third_party_tag", "snippet"),
}
Loader = Callable[[str], bytes]  # raises ValueError with the reason when it cannot


def folder_loader(folder: str) -> tuple[Loader, list[str]]:
    """Reads files named in the sheet from one folder, and lists the creative files in it."""
    root = Path(folder.strip()).expanduser()
    if not root.is_dir():
        raise ConnectorError(f"{folder!r} is not a folder")
    root = root.resolve()

    def load(name: str) -> bytes:
        path = root / name.replace("\\", "/")
        if not path.resolve().is_relative_to(root):
            raise ValueError(f"{name}: outside the creative folder")
        if why := refusal(path, READ, max_bytes=MAX_READ):
            raise ValueError(why)
        return path.read_bytes()

    names = [p for p in root.rglob("*") if p.suffix.lower() in READ and not refusal(p, READ)]
    return load, sorted(p.relative_to(root).as_posix() for p in names)


# ------------------------------------------------------------------------------- the files


def image_size(data: bytes, kind: str) -> tuple[int, int] | None:
    """Width and height from the file's own header, or None if it is not that kind of image."""
    if kind == "PNG" and data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return int(w), int(h)
    if kind == "GIF" and data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        w, h = struct.unpack("<HH", data[6:10])
        return int(w), int(h)
    if kind == "JPEG" and data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 <= len(data) and data[i] == 0xFF:
            marker = data[i + 1]
            if marker == 0xFF:  # padding
                i += 1
            elif marker in (0x01, *range(0xD0, 0xD8)):  # markers without a length
                i += 2
            elif 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):  # a frame header
                h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                return int(w), int(h)
            else:
                i += 2 + struct.unpack(">H", data[i + 2 : i + 4])[0]
    return None


def weight_limit(size: tuple[int, int]) -> int:
    """IAB's initial-load limit in kB, by area counted at twice the resolution."""
    area = 4 * size[0] * size[1] / 1000
    return next(
        (kb for top, kb in ((180, 50), (500, 150), (700, 200), (1000, 250)) if area <= top), 300
    )


class _Page(HTMLParser):
    """What an ad's HTML loads, links to and declares."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.loads: list[str] = []
        self.links: list[str] = []
        self.sizes: list[str] = []
        self.code = ""
        self._in = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        self._in = tag if tag in ("script", "style") else ""
        if tag == "meta" and a.get("name", "").lower() == "ad.size":
            self.sizes.append(a.get("content", ""))
        if tag in ("a", "area"):
            self.links.append(a.get("href", ""))
        elif tag == "link" and "stylesheet" in a.get("rel", "").lower():
            self.loads.append(a.get("href", ""))
        self.loads += [a[k] for k in ("src", "poster") if a.get(k)]
        self.loads += [p.split()[0] for p in a.get("srcset", "").split(",") if p.split()]
        self.loads += css_urls(a.get("style", ""))
        self.code += "\n" + a.get("onclick", "")

    def handle_endtag(self, tag: str) -> None:
        self._in = ""

    def handle_data(self, data: str) -> None:
        if self._in == "style":
            self.loads += css_urls(data)
        elif self._in == "script":
            self.code += "\n" + data


def css_urls(css: str) -> list[str]:
    return [m[1].strip() for m in re.finditer(r"url\(\s*['\"]?([^'\")]+)", css)]


CLICK_TAG = re.compile(r"\bclickTag\d*\s*=(?!=)", re.I)
CLICK_TAG_URL = re.compile(r"\bclickTag\d*\s*=\s*['\"]([^'\"]*)", re.I)
STUDIO_EXIT = re.compile(r"\bexit(?:Override)?\s*\(", re.I)  # Google Web Designer and Studio
OPENS_URL = re.compile(r"(?:window\.open\s*\(|location(?:\.href)?\s*=)\s*['\"]https?://", re.I)
GOOGLE_HOSTS = ("2mdn.net", "gstatic.com", "googleapis.com", "doubleclick.net")


def _bundle(data: bytes) -> dict[str, bytes | None]:
    """The files in a zip. Markup is read; everything else is only listed (None)."""
    out: dict[str, bytes | None] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        small = sum(i.file_size for i in infos) <= MAX_READ
        for i in infos:
            name = i.filename.replace("\\", "/")
            if name.startswith("__MACOSX/") or posixpath.basename(name).startswith("."):
                continue
            text = name.lower().endswith((*PAGES, ".css", ".js"))
            out[name] = z.read(i) if text and small else None
    return out


def _html5(data: bytes, name: str, size: str, unpacked: int) -> tuple[list[dict[str, Any]], str]:
    """Problems in an HTML5 bundle (or a lone HTML file), and the size it declares."""
    out: list[dict[str, Any]] = []
    if len(data) > GAM_HTML5_BYTES or unpacked > GAM_HTML5_BYTES:
        out.append(
            _issue(
                "over_gam_limit",
                "blocking",
                f"{name} is {len(data) / 1e6:.2f} MB, {unpacked / 1e6:.2f} MB unpacked. GAM takes "
                "HTML5 bundles up to 1 MB, zipped and unpacked.",
                "Ask for a lighter build: compress images, drop unused files.",
            )
        )
    files = {name: data} if name.lower().endswith(PAGES) else _bundle(data)
    pages = sorted((f for f in files if f.lower().endswith(PAGES)), key=lambda f: (f.count("/"), f))
    if not pages:
        out.append(
            _issue(
                "no_html",
                "blocking",
                f"{name} has no HTML file.",
                "Ask for the HTML5 export, not the source files.",
            )
        )
        return out, ""
    top = [p for p in pages if p.count("/") == pages[0].count("/")]
    main = next((p for p in top if posixpath.basename(p).lower().startswith("index.")), top[0])
    depth = main.count("/")
    if depth:
        out.append(
            _issue(
                "html_not_at_root",
                "high" if depth > 1 else "medium",
                f"The main HTML file is inside a folder ({main}); GAM looks for it at the top.",
                "Zip the files themselves, not the folder that holds them.",
            )
        )
    if len(top) > 1 and not posixpath.basename(main).lower().startswith("index."):
        out.append(
            _issue(
                "several_html",
                "medium",
                f"{len(top)} HTML files sit side by side, so it is unclear which is the ad.",
                "Keep one, or name it index.html.",
            )
        )
    raw = files[main]
    if raw is None:
        return out, ""  # too big to unpack: already blocking
    page = _Page()
    page.feed(raw.decode("utf-8", errors="replace"))
    page.close()
    styles = {f: b.decode("utf-8", errors="replace") for f, b in files.items() if b}
    code = page.code + "".join(t for f, t in styles.items() if f.lower().endswith(".js"))
    out += _click_tag(page, code)

    declared = ""
    if page.sizes:
        w = re.search(r"width\s*=\s*(\d+)", page.sizes[0], re.I)
        h = re.search(r"height\s*=\s*(\d+)", page.sizes[0], re.I)
        declared = f"{w[1]}x{h[1]}" if w and h else ""
    if not declared:
        out.append(
            _issue(
                "ad_size_tag",
                "medium",
                "The HTML does not declare its size, so GAM may not detect it.",
                f'Add <meta name="ad.size" content="width={(size or "300x250").split("x")[0]},'
                f'height={(size or "300x250").split("x")[1]}">.',
            )
        )

    wanted = [(main, u) for u in page.loads]
    for f, text in styles.items():
        if f.lower().endswith(".css"):
            wanted += [(f, u) for u in css_urls(text)]
    have = {posixpath.normpath(f).lower(): f for f in files}
    missing, insecure, external = [], [], []
    for source, url in wanted:
        url = url.strip()
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if not url or parts.scheme in ("data", "blob", "about", "javascript") or url[0] in "#{$":
            continue
        if parts.scheme == "http":
            insecure.append(url)
        elif host:
            if not any(host == g or host.endswith("." + g) for g in GOOGLE_HOSTS):
                external.append(url)
        elif parts.path:
            path = unquote(parts.path)
            base = "" if path.startswith("/") else posixpath.dirname(source)
            if posixpath.normpath(posixpath.join(base, path.lstrip("/"))).lower() not in have:
                missing.append(path)
    for check, severity, urls, text, fix in (
        ("insecure_asset", "high", insecure, "loads over http://", "Change them to https://."),
        (
            "missing_asset",
            "high",
            missing,
            "points at files that are not in the bundle",
            "Add the files to the zip, or fix the paths.",
        ),
        (
            "external_asset",
            "medium",
            external,
            "loads files from another server",
            "Put them in the zip; GAM advises against hosting them elsewhere.",
        ),
    ):
        if urls:
            shown = ", ".join(dict.fromkeys(u[:120] for u in urls[:5]))
            out.append(_issue(check, severity, f"The ad {text}: {shown}.", fix))
    return out, declared


def _click_tag(page: _Page, code: str) -> list[dict[str, Any]]:
    out = []
    if not CLICK_TAG.search(code) and not STUDIO_EXIT.search(code):
        out.append(
            _issue(
                "click_tag",
                "blocking",
                "There is no click tag. GAM requires at least one, or clicks go nowhere and are "
                "not counted.",
                'Add var clickTag = "https://…" in the <head> and open it on click.',
            )
        )
    fixed = [u for u in page.links if u.lower().startswith(("http://", "https://"))]
    if fixed or OPENS_URL.search(code):
        out.append(
            _issue(
                "fixed_click_url",
                "medium",
                "The ad opens a fixed web address"
                + (f" ({fixed[0][:120]})" if fixed else "")
                + ", so GAM cannot count those clicks or change the page.",
                "Open the clickTag variable instead.",
            )
        )
    return out


# --------------------------------------------------------------------------------- the row


def _bad_url(url: str) -> str | None:
    try:
        p = urlsplit(url)
        host = p.hostname or ""
    except ValueError:
        return "is not a valid web address"
    if re.search(r"\s", url) or p.scheme.lower() not in ("http", "https") or "." not in host:
        return "is not a valid web address"
    return "is not HTTPS" if p.scheme.lower() == "http" else None


def _links(row: dict[str, str], needs_click: bool) -> list[dict[str, Any]]:
    out = []
    click = row.get("click_url", "")
    if click and (why := _bad_url(click)):
        out.append(
            _issue(
                "click_url", "high", f"Click URL {why}: {click}", "Use the https:// landing page."
            )
        )
    elif not click and needs_click:
        out.append(_issue("click_url", "high", "No click URL.", "Add the landing page."))
    text = row.get("trackers", "")
    if "<" in text:
        out.append(
            _issue(
                "tracker",
                "high",
                "The tracker is a piece of HTML. GAM's impression tracker field takes only a URL.",
                'Paste the address inside src="…".',
            )
        )
    else:
        for t in filter(None, re.split(r"[\s|]+|[,;](?=\s*https?://)", text)):
            if why := _bad_url(t):
                out.append(
                    _issue(
                        "tracker",
                        "high",
                        f"Tracker {why}: {t}",
                        "Ask the vendor for the https:// URL.",
                    )
                )
            elif not CACHEBUSTER.search(t):
                out.append(
                    _issue(
                        "tracker",
                        "medium",
                        f"Tracker has no cache-buster, so repeat views may not be counted: {t}",
                        "Add %%CACHEBUSTER%% where the vendor expects a random number.",
                    )
                )
    tag = row.get("tag", "")
    if re.search(r"""(?:src|href)\s*=\s*["']?http://""", tag, re.I):
        out.append(
            _issue(
                "tag", "high", "The third-party tag loads over http://.", "Ask for the secure tag."
            )
        )
    return out


def _file(
    row: dict[str, str], load: Loader, max_kb: float | None
) -> tuple[list[dict[str, Any]], str]:
    """Problems in the creative's file, and the size found in it."""
    name = row["file"]
    ext = posixpath.splitext(name.lower())[1]
    try:
        data = load(name)
    except (ValueError, OSError) as exc:
        why = str(exc) if isinstance(exc, ValueError) else f"{name}: cannot be read"
        return [
            _issue(
                "file",
                "blocking",
                why[0].upper() + why[1:] + ".",
                "Add the file, or fix its name in the sheet.",
            )
        ], ""
    wants = io_sizes(row.get("size", ""))
    want = next(iter(wants)) if len(wants) == 1 else ""
    out: list[dict[str, Any]] = []
    found = ""
    unpacked = len(data)
    if ext in IMAGES:
        wh = image_size(data, IMAGES[ext])
        if wh is None:
            real = next((k for k in ("PNG", "GIF", "JPEG") if image_size(data, k)), None)
            text = (
                f"is a {real} image with the wrong ending"
                if real
                else f"is not a readable {IMAGES[ext]} image"
            )
            return [_issue("file", "blocking", f"{name} {text}.", "Ask for a new export.")], ""
        found = f"{wh[0]}x{wh[1]}"
        if (
            want
            and found != want
            and found == "x".join(str(2 * int(n)) for n in want.split("x") if n.isdigit())
        ):
            out.append(
                _issue(
                    "double_resolution",
                    "low",
                    f"{name} is {found}, twice {want}. It will look sharp, but GAM asks you to "
                    "allow a size that differs from the ad unit.",
                    "Tick that box at upload.",
                )
            )
            found = want
    else:
        try:
            if ext == ".zip":
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    unpacked = sum(i.file_size for i in z.infolist())
            problems, found = _html5(data, name, want, unpacked)
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError):
            return [
                _issue(
                    "file",
                    "blocking",
                    f"{name} is damaged and cannot be unzipped.",
                    "Ask for a new export.",
                )
            ], ""
        except RuntimeError:
            return [
                _issue(
                    "file",
                    "blocking",
                    f"{name} is password-protected.",
                    "Ask for a zip without a password.",
                )
            ], ""
        out += problems
    if wants and found and found not in wants:
        out.append(
            _issue(
                "size_mismatch",
                "high",
                f"The sheet says {', '.join(sorted(wants))} but {name} is {found}.",
                "Correct the sheet, or ask for the right file.",
            )
        )
    side = re.fullmatch(r"(\d+)x(\d+)", found or want)
    if side and not any(i["check"] == "over_gam_limit" for i in out):
        first = weight_limit((int(side[1]), int(side[2])))
        # A bundle holds the first view and what loads after it (IAB allows twice as much for that).
        limit = max_kb or (first if ext in IMAGES else first * 3)
        if len(data) > limit * 1000:
            out.append(
                _issue(
                    "heavy_file",
                    "medium",
                    f"{name} is {len(data) / 1000:.0f} kB; the limit for {side[0]} is {limit:g} kB "
                    + ("(set by you)." if max_kb else "(IAB guideline)."),
                    "Compress it, or check that the publisher accepts it.",
                )
            )
    return out, found


def read_sheet(text_or_path: str) -> list[dict[str, str]]:
    return read_order(text_or_path, ALIASES, ("creative_name", "file"), what="creative sheet")


def check_creatives(
    c: Connector,
    rows: list[dict[str, str]],
    load: Loader | None,
    listed: list[str],
    max_kb: float | None = None,
) -> dict[str, Any]:
    """Every row of the sheet with its problems, then what each line item still lacks."""
    if max_kb is not None and max_kb <= 0:
        raise ConnectorError("max_kb must be above 0")
    lines = c.entities(EntityType.LINE_ITEM)
    names = Counter(r.get("creative_name", "").lower() for r in rows)
    results: list[dict[str, Any]] = []
    skipped: list[str] = []
    given: dict[str, set[str]] = {}
    matched: dict[str, Entity] = {}
    for n, row in enumerate(rows, 1):
        name, file = row.get("creative_name", ""), row.get("file", "")
        ext = posixpath.splitext(file.lower())[1]
        issues: list[dict[str, Any]] = []
        if not name:
            issues.append(
                _issue("name", "high", "The creative has no name.", "Name it in the sheet.")
            )
        elif names[name.lower()] > 1:
            issues.append(
                _issue(
                    "name",
                    "medium",
                    f"{names[name.lower()]} creatives are called {name!r}, so reports cannot tell "
                    "them apart.",
                    "Add the size or version to each name.",
                )
            )
        found = ""
        if not file:
            if not row.get("tag") and (load or any(r.get("file") for r in rows)):
                issues.append(
                    _issue("file", "blocking", "The sheet names no file or tag.", "Add one.")
                )
        elif ext not in READ:
            skipped.append(f"{file}: only {', '.join(READ)} files are checked")
        elif load:
            problems, found = _file(row, load, max_kb)
            issues += problems
        issues += _links(row, needs_click=ext in IMAGES)
        sizes = io_sizes(row.get("size", ""))
        size = next(iter(sizes)) if len(sizes) == 1 else found
        if (
            not size
            and (not file or (load and ext in READ))
            and not any(i["severity"] == "blocking" for i in issues)
        ):
            issues.append(
                _issue("size", "medium", "No size in the sheet or the file.", "Add the size.")
            )
        line = None
        if row.get("line_name") or row.get("line_item_id"):
            line, _ = _match(row, lines, set())
            label = row.get("line_name") or row["line_item_id"]
            if line is None:
                issues.append(
                    _issue(
                        "line_item",
                        "high",
                        f"No line item matches {label!r}.",
                        "Fix the name, or create the line item first.",
                    )
                )
            else:
                matched[line.id] = line
                want = {str(s).lower() for s in line.attributes.get("sizes") or []}
                if size:
                    given.setdefault(line.id, set()).add(size)
                if size and want and size not in {s.removesuffix("v") for s in want} | want:
                    issues.append(
                        _issue(
                            "size_not_on_line",
                            "high",
                            f"{line.name} takes {', '.join(sorted(want))}, not {size}, so this "
                            "creative would never serve there.",
                            "Add the size to the line item, or ask for the right creative.",
                        )
                    )
        issues.sort(key=lambda i: SEVERITY.index(i["severity"]))
        worst = issues[0]["severity"] if issues else None
        results.append(
            {
                "row": n,
                "creative": name or file,
                "file": file or None,
                "size": size or None,
                "line_item_id": line.id if line else None,
                "line_item": line.name if line else None,  # may be matched by a similar name
                "ready_to_upload": worst not in ("blocking", "high"),
                "issues": issues,
            }
        )
    gaps = []
    for lid, line in matched.items():
        have = given.get(lid, set()) | {
            str(cr.attributes.get("size"))
            for cid in with_creatives(c, line).attributes.get("creatives") or []
            if (cr := c.entity(cid)) and cr.status in ("approved", "active")
        }
        lack = [
            s for s in line.attributes.get("sizes") or [] if not {s, s.removesuffix("v")} & have
        ]
        if lack:
            gaps.append({"line_item_id": lid, "name": line.name, "sizes_without_creative": lack})
    named = {r["file"].replace("\\", "/").lower() for r in rows if r.get("file")}
    extra = [f for f in listed if f.lower() not in named]
    bad = [r for r in results if not r["ready_to_upload"]]
    minor = sum(1 for r in results if r["ready_to_upload"] and r["issues"])
    verdict = f"{len(results)} creative(s) checked: " + (
        f"{len(bad)} not ready to upload ("
        + ", ".join(f"{r['creative']}: {r['issues'][0]['check']}" for r in bad[:5])
        + (", …" if len(bad) > 5 else "")
        + ")"
        if bad
        else "all ready to upload"
        if load
        else "nothing wrong in the sheet"
    )
    if minor:
        verdict += f"; {minor} more with minor issues"
    if gaps:
        verdict += f"; {len(gaps)} line item(s) still lack a creative for a booked size"
    notes = ["Files were read, not run: play each HTML5 ad once in GAM's preview before launch."]
    if load is None:
        notes.insert(0, "No folder was given, so only the sheet was checked, not the files.")
    if max_kb is None and load:
        notes.append(
            "File weight is compared with the IAB guideline for the size: the first-view limit for "
            "images, and first view plus later loading for HTML5 zips. Publishers may allow less."
        )
    return {
        "verdict": verdict + ".",
        "counts": dict(Counter(i["severity"] for r in results for i in r["issues"])),
        "creatives": results,
        "line_items_missing_sizes": gaps,
        "files_not_in_sheet": extra,
        "not_checked": skipped,
        "assumptions": notes,
    }


# ------------------------------------------------------------------------------- demo files


def png(w: int, h: int, weight: int = 0) -> bytes:
    """A blank image that states its size; ``weight`` pads it to that many bytes."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    head = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    body = chunk(b"IDAT", zlib.compress(b"\0" * (h * (3 * w + 1)))) + chunk(b"IEND", b"")
    return head + chunk(b"tEXt", b"\0" * max(0, weight - len(head) - len(body) - 12)) + body


def html5(size: str, click_tag: bool = True, body: str = '<img src="bg.png">') -> str:
    w, h = size.split("x")
    tag = '<script>var clickTag = "https://advertiser.example/";</script>' if click_tag else ""
    return (
        f'<html><head><meta name="ad.size" content="width={w},height={h}">{tag}</head><body>'
        f'<a href="javascript:void(window.open(clickTag))">{body}</a></body></html>'
    )


def zipped(files: dict[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def demo_creatives() -> tuple[str, Loader, list[str]]:
    """A sheet for 'Tailspin Toys – Q4 Holiday' with three planted problems and one clean pair."""
    line = "Tailspin Toys – Q4 Holiday – Display"
    click = "https://advertiser.example/landing"
    pixel = "https://tracker.example/imp?cb=%%CACHEBUSTER%%"
    files: dict[str, bytes] = {
        "tailspin_300x250.png": png(300, 250),
        "tailspin_728x90.zip": zipped({"index.html": html5("728x90"), "bg.png": png(728, 90)}),
        "tailspin_320x50.zip": zipped(
            {"index.html": html5("320x50", click_tag=False), "bg.png": png(320, 50)}
        ),
        "tailspin_v2.png": png(300, 600),
        "tailspin_heavy.png": png(300, 250, weight=420_000),
    }
    rows = [
        ("Tailspin – Holiday – 300x250", "tailspin_300x250.png", "300x250", pixel),
        ("Tailspin – Holiday – 728x90", "tailspin_728x90.zip", "728x90", pixel),
        ("Tailspin – Holiday – 320x50", "tailspin_320x50.zip", "320x50", pixel),
        ("Tailspin – Holiday v2 – 300x250", "tailspin_v2.png", "300x250", pixel),
        (
            "Tailspin – Holiday v3 – 300x250",
            "tailspin_heavy.png",
            "300x250",
            "http://tracker.example/imp",
        ),
    ]
    sheet = "Creative name,File,Size,Line item,Click URL,Tracker\n" + "".join(
        f"{n},{f},{s},{line},{click},{t}\n" for n, f, s, t in rows
    )

    def load(name: str) -> bytes:
        if name not in files:
            raise ValueError(f"{name}: no such file")
        return files[name]

    return sheet, load, sorted(files)
