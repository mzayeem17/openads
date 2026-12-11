"""Files a model may ask the MCP tools to read."""

from __future__ import annotations

from pathlib import Path

import pytest

from adstxt_manager.localfiles import looks_like_path, refusal, require
from adstxt_manager.server import check_ads_txt, suggest_ads_txt_cleanup


def test_only_the_right_kind_of_file_is_read(tmp_path: Path) -> None:
    good = tmp_path / "ads.txt"
    good.write_text("exchange.example, 1, DIRECT\n")
    assert refusal(good, (".txt",)) is None and require(good, (".TXT",)) == good.resolve()

    key = tmp_path / "id_rsa"
    key.write_text("not a real key, only a file the tools must not read\n")
    assert "only .txt" in (refusal(key, (".txt",)) or "")

    hidden = tmp_path / ".aws"
    hidden.mkdir()
    (hidden / "credentials.txt").write_text("secret")
    assert "hidden" in (refusal(hidden / "credentials.txt", (".txt",)) or "")
    (tmp_path / ".env.txt").write_text("TOKEN=1")
    assert "hidden" in (refusal(tmp_path / ".env.txt", (".txt",)) or "")

    assert "larger" in (refusal(good, (".txt",), max_bytes=3) or "")
    assert "no such file" in (refusal(tmp_path / "nope.txt", (".txt",)) or "")
    assert "not a regular file" in (refusal(tmp_path, (".txt",)) or "")


def test_symlink_to_a_secret_is_refused(tmp_path: Path) -> None:
    secret = tmp_path / "secret.pem"
    secret.write_text("key")
    link = tmp_path / "ads.txt"
    link.symlink_to(secret)
    assert "only .txt" in (refusal(link, (".txt",)) or "")


def test_looks_like_path(tmp_path: Path) -> None:
    f = tmp_path / "ads.txt"
    f.write_text("x")
    assert looks_like_path(str(f))
    assert not looks_like_path("acme-news.example")
    assert not looks_like_path("https://acme-news.example/ads.txt")
    assert not looks_like_path("a\nb") and not looks_like_path("") and not looks_like_path("x" * 2000)


def test_mcp_tools_refuse_a_secret_file(tmp_path: Path) -> None:
    key = tmp_path / "id_rsa"
    key.write_text("not a real key, only a file the tools must not read\n")
    out = check_ads_txt([str(key)], show_lines=True)
    assert out == {"verdict": "Refused to read id_rsa: only .txt files are read."}
    assert "Refused to read" in suggest_ads_txt_cleanup(str(key))["verdict"]
    with pytest.raises(ValueError, match="Refused to read"):
        require(key, (".txt",))


def test_mcp_tool_still_reads_an_ads_txt_file(tmp_path: Path) -> None:
    f = tmp_path / "ads.txt"
    f.write_text("exchange.example, 1, DIRECT\n")
    out = check_ads_txt([str(f)], sellers=False)
    assert "verdict" in out
