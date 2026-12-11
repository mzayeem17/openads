"""Paths a model may hand the MCP tools."""

from __future__ import annotations

import json
from pathlib import Path

from schain_validator.server import validate_sellers_json


def test_secret_files_are_refused(tmp_path: Path) -> None:
    key = tmp_path / "id_rsa"
    key.write_text("not a real key, only a file the tool must not read\n")
    out = validate_sellers_json(str(key))
    assert out == {"verdict": "Not checked: id_rsa: only .json files are read.", "ok": False}
    hidden = tmp_path / ".config" / "sellers.json"
    hidden.parent.mkdir()
    hidden.write_text("{}")
    assert "hidden" in validate_sellers_json(str(hidden))["verdict"]


def test_a_sellers_json_file_is_read(tmp_path: Path) -> None:
    f = tmp_path / "sellers.json"
    f.write_text(
        json.dumps(
            {
                "version": "1.0",
                "sellers": [
                    {"seller_id": "1", "seller_type": "PUBLISHER", "name": "Acme Media", "domain": "acme-media.example"}
                ],
            }
        )
    )
    out = validate_sellers_json(str(f))
    assert "Not checked" not in out["verdict"]
