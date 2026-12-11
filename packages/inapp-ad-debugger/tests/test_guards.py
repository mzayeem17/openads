"""Hostile captures and paths."""

from __future__ import annotations

import base64
import gzip
import json
import zlib
from pathlib import Path

from inapp_ad_debugger.capture import MAX_BODY, MAX_INFLATED, _decode
from inapp_ad_debugger.server import inspect_capture_tool


def test_gzip_bomb_is_capped() -> None:
    bomb = gzip.compress(b"a" * (MAX_INFLATED * 4))
    assert len(bomb) < 200_000
    out = _decode(base64.b64encode(bomb).decode(), "base64", "gzip")
    assert out is not None and len(out) <= MAX_BODY


def test_deflate_bomb_is_capped() -> None:
    bomb = zlib.compress(b"a" * (MAX_INFLATED * 4))
    out = _decode(base64.b64encode(bomb).decode(), "base64", "deflate")
    assert out is not None and len(out) <= MAX_BODY


def test_small_compressed_bodies_still_read() -> None:
    body = json.dumps({"app": {"bundle": "com.acme.news"}})
    assert _decode(base64.b64encode(gzip.compress(body.encode())).decode(), "base64", "gzip") == body
    assert _decode(base64.b64encode(zlib.compress(body.encode())).decode(), "base64", "deflate") == body
    assert _decode(base64.b64encode(b"\x1f\x8bnot-gzip").decode(), "base64", None) is None


def test_mcp_tool_refuses_files_that_are_not_captures(tmp_path: Path) -> None:
    key = tmp_path / "id_rsa"
    key.write_text("not a real key, only a file the tool must not read\n")
    out = inspect_capture_tool(str(key))
    assert out["ok"] is False and "only .chlsj, .har, .json files are read" in out["verdict"]
    hidden = tmp_path / ".aws" / "capture.har"
    hidden.parent.mkdir()
    hidden.write_text("{}")
    assert "hidden" in inspect_capture_tool(str(hidden))["verdict"]
    assert "no such file" in inspect_capture_tool(str(tmp_path / "missing.har"))["verdict"]


def test_mcp_tool_reads_a_capture_file(tmp_path: Path) -> None:
    har = tmp_path / "capture.har"
    har.write_text(json.dumps({"log": {"entries": []}}))
    out = inspect_capture_tool(str(har), app_ads=None)
    assert "Refused" not in out["verdict"] and "only" not in out["verdict"]
