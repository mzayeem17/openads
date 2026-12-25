"""Read a proxy capture: HAR 1.2 (Charles, mitmproxy, Proxyman, browsers) or a Charles JSON session (.chlsj)."""

from __future__ import annotations

import base64
import binascii
import json
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

from inapp_ad_debugger.models import Exchange

MAX_BODY = 2_000_000  # characters kept per body; ad requests are far smaller
MAX_INFLATED = 8_000_000  # bytes a compressed body may expand to


class CaptureError(ValueError):
    """The file is not a capture this tool can read. The message says what to export instead."""


@dataclass
class Capture:
    source: str
    exchanges: list[Exchange] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def load_capture(data: bytes | str, name: str = "") -> Capture:
    """Parse a capture. Raises CaptureError with a how-to-export hint for formats it cannot read."""
    raw = data.encode("utf-8", "replace") if isinstance(data, str) else data
    raw = raw.removeprefix(b"\xef\xbb\xbf")  # some Windows exports start with a byte order mark
    head = raw[:64].lstrip()
    if raw[:2] == b"\xac\xed" or name.lower().endswith(".chls"):
        raise CaptureError(
            "This is a native Charles session (.chls), which is a binary format. In Charles choose "
            "File > Export Session and pick 'HTTP Archive (.har)' or 'JSON Session File (.chlsj)'."
        )
    if head.startswith(b"<"):
        raise CaptureError(
            "This looks like XML (a Charles XML session, or a web page). Export the session as "
            "'HTTP Archive (.har)' or 'JSON Session File (.chlsj)' instead."
        )
    if not head.startswith((b"{", b"[")):
        raise CaptureError(
            "This is not JSON. If it is a mitmproxy flow file, convert it with: "
            "mitmdump -nr flows.mitm --set hardump=capture.har"
        )
    try:
        doc = json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError as exc:
        raise CaptureError(f"The file is not valid JSON ({exc.msg} at line {exc.lineno}).") from exc

    if isinstance(doc, dict) and isinstance(doc.get("log"), dict) and isinstance(doc["log"].get("entries"), list):
        return _from_har(doc["log"])
    if isinstance(doc, list) and (not doc or (isinstance(doc[0], dict) and "host" in doc[0])):
        return _from_charles(doc)
    raise CaptureError(
        "The JSON is neither a HAR file (no log.entries) nor a Charles JSON session. "
        "Export the proxy session as 'HTTP Archive (.har)'."
    )


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _decode(text: str | None, encoding: str | None, content_encoding: str | None = None) -> str | None:
    """Body text from a HAR / Charles body: undo base64, then gzip or deflate if the proxy left it compressed."""
    if not text:
        return None
    blob: bytes | None = None
    if (encoding or "").lower() == "base64":
        try:
            blob = base64.b64decode(text, validate=False)
        except (binascii.Error, ValueError):
            return None
    if blob is None:
        return text[:MAX_BODY]
    enc = (content_encoding or "").lower()
    # Inflate at most MAX_INFLATED bytes: a few kilobytes of gzip can expand to gigabytes.
    try:
        if blob[:2] == b"\x1f\x8b" or "gzip" in enc:
            blob = zlib.decompressobj(wbits=zlib.MAX_WBITS | 16).decompress(blob, MAX_INFLATED)
        elif "deflate" in enc:
            blob = zlib.decompressobj().decompress(blob, MAX_INFLATED)
    except zlib.error:
        pass
    try:
        return blob.decode("utf-8")[:MAX_BODY]
    except UnicodeDecodeError:
        return None  # binary (protobuf, an image); nothing to read


def _headers(items: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for h in items if isinstance(items, list) else []:
        if isinstance(h, dict) and isinstance(h.get("name"), str):
            out[h["name"].lower()] = str(h.get("value", ""))
    return out


def _epoch(value: Any) -> float | None:
    if isinstance(value, int | float):
        return float(value) / 1000 if value > 1e11 else float(value)
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) and value >= 0 else None


def _exchange(index: int, url: str, **kw: Any) -> Exchange:
    try:
        parts = urlsplit(url)
    except ValueError:  # one malformed URL must not stop the rest of the capture being read
        parts = urlsplit("")
    return Exchange(
        index=index,
        url=url,
        scheme=(parts.scheme or "https").lower(),
        host=(parts.hostname or "").lower(),
        path=parts.path or "/",
        query=dict(parse_qsl(parts.query, keep_blank_values=True)),
        **kw,
    )


def _obj(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _from_har(log: dict[str, Any]) -> Capture:
    creator = _obj(log.get("creator"))
    name = str(creator.get("name") or "").strip()
    cap = Capture(source=f"HAR {log.get('version') or '1.2'}" + (f" ({name})" if name else ""))
    skipped = 0
    for entry in log["entries"]:
        req = entry.get("request") if isinstance(entry, dict) else None
        if not isinstance(req, dict) or not _text(req.get("url")):
            skipped += 1
            continue
        res = _obj(entry.get("response"))
        post = _obj(req.get("postData"))
        content = _obj(res.get("content"))
        req_headers = _headers(req.get("headers"))
        body = _decode(_text(post.get("text")), _text(post.get("encoding")), req_headers.get("content-encoding"))
        if body is None and isinstance(post.get("params"), list):
            pairs = [(str(p.get("name", "")), str(p.get("value", ""))) for p in post["params"] if isinstance(p, dict)]
            body = urlencode(pairs) or None
        status = res.get("status")
        cap.exchanges.append(
            _exchange(
                len(cap.exchanges) + 1,
                req["url"],
                started=_epoch(entry.get("startedDateTime")),
                method=str(req.get("method") or "GET").upper(),
                request_headers=req_headers,
                request_mime=_text(post.get("mimeType")) or req_headers.get("content-type"),
                request_body=body,
                status=status if isinstance(status, int) and status > 0 else None,
                duration_ms=_number(entry.get("time")),
                response_mime=_text(content.get("mimeType")),
                response_body=_decode(
                    _text(content.get("text")),
                    _text(content.get("encoding")),
                    _headers(res.get("headers")).get("content-encoding"),
                ),
                response_size=int(s) if (s := _number(content.get("size"))) is not None else None,
            )
        )
    if skipped:
        cap.notes.append(f"{skipped} HAR entries had no request URL and were skipped.")
    return cap


def _charles_body(part: dict[str, Any]) -> str | None:
    body = _obj(part.get("body"))
    if _text(body.get("text")):
        return str(body["text"])[:MAX_BODY]
    return _decode(_text(body.get("encoded")), "base64", _text(part.get("contentEncoding")))


def _from_charles(items: list[Any]) -> Capture:
    cap = Capture(source="Charles JSON session")
    bodies = False
    for item in items:
        if not isinstance(item, dict) or not _text(item.get("host")):
            continue
        if str(item.get("method") or "").upper() == "CONNECT":
            continue  # an HTTPS tunnel Charles did not decrypt; counted below
        scheme = str(item.get("scheme") or "https").lower()
        port = item.get("actualPort") or item.get("port")
        default = {"http": 80, "https": 443}.get(scheme)
        host = item["host"] + (f":{port}" if isinstance(port, int) and port != default else "")
        url = f"{scheme}://{host}{item.get('path') or '/'}"
        if _text(item.get("query")):
            url += f"?{item['query']}"
        req = _obj(item.get("request"))
        res = _obj(item.get("response"))
        times = _obj(item.get("times"))
        durations = _obj(item.get("durations"))
        req_header = _obj(req.get("header"))
        status = res.get("status")
        req_body, res_body = _charles_body(req), _charles_body(res)
        bodies = bodies or req_body is not None or res_body is not None
        sizes = _obj(res.get("sizes"))
        cap.exchanges.append(
            _exchange(
                len(cap.exchanges) + 1,
                url,
                started=_epoch(times.get("start")),
                method=str(item.get("method") or "GET").upper(),
                request_headers=_headers(req_header.get("headers")),
                request_mime=_text(req.get("mimeType")),
                request_body=req_body,
                status=status if isinstance(status, int) and status > 0 else None,
                duration_ms=_number(durations.get("total")),
                response_mime=_text(res.get("mimeType")),
                response_body=res_body,
                response_size=int(s) if (s := _number(sizes.get("body"))) is not None else None,
            )
        )
    tunnels = sum(1 for i in items if isinstance(i, dict) and str(i.get("method") or "").upper() == "CONNECT")
    if tunnels:
        cap.notes.append(
            f"{tunnels} HTTPS connections were not decrypted (CONNECT tunnels). Turn on SSL proxying for the "
            "ad hosts and install the proxy's certificate on the device to see inside them."
        )
    if cap.exchanges and not bodies:
        cap.notes.append(
            "This session has no request or response bodies (a 'JSON Summary' export). Bid data and POSTed "
            "IDs cannot be read; export as 'JSON Session File (.chlsj)' or HAR."
        )
    return cap
