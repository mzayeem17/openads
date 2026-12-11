import json
import re
from pathlib import Path

import pytest
from conftest import FIXTURES
from typer.testing import CliRunner

from vast_inspector import __version__
from vast_inspector.cli import app
from vast_inspector.parse import ParseError, parse_xml

runner = CliRunner()


def run(*args: str, stdin: str | None = None):  # type: ignore[no-untyped-def]
    return runner.invoke(app, list(args), input=stdin)


def test_version() -> None:
    r = run("--version")
    assert r.exit_code == 0 and __version__ in r.output


def test_inspect_demo_text() -> None:
    r = run("inspect", "demo:ctv-chain", "--device", "roku")
    assert r.exit_code == 0, r.output
    assert r.output.startswith("Plays, with")
    assert "Wrapper chain (3 request(s)" in r.output
    assert "ctv-no-mezzanine [VAST 406]" in r.output
    assert "(assumed threshold)" in r.output


def test_inspect_failure_exit_code_and_quiet() -> None:
    r = run("inspect", "demo:loop", "-q")
    assert r.exit_code == 1 and r.output.startswith("Broken")
    assert "INFO" not in r.output


def test_inspect_json() -> None:
    r = run("inspect", "demo:pod", "--break", "60", "--max-ads", "2", "--json")
    assert r.exit_code == 1
    data = json.loads(r.output)
    assert data["verdict"].startswith("Will likely fail")
    assert {f["code"] for f in data["findings"]} >= {"pod-too-long", "pod-too-many-ads"}


def test_inspect_vmap_text_lists_breaks() -> None:
    r = run("inspect", "demo:vmap")
    assert "Ad breaks (VMAP):" in r.output and "midroll-1 @ 00:10:00.000" in r.output


def test_inspect_file_and_stdin() -> None:
    r = run("inspect", str(FIXTURES / "vast44_nonlinear.xml"))
    assert r.exit_code == 0 and "VAST/VMAP version: 4.4" in r.output
    r = run("inspect", "-", stdin=(FIXTURES / "vast3_ctv_extensions.xml").read_text())
    assert r.exit_code == 0 and "(pasted XML)" in r.output


def test_inspect_bad_device() -> None:
    r = run("inspect", "demo:clean", "--device", "toaster")
    assert r.exit_code != 0
    assert "roku" in r.output


def test_explain() -> None:
    r = run("explain", "402")
    assert r.exit_code == 0 and "VAST error 402" in r.output and "Fix" in r.output
    r = run("explain", "399")
    assert "Defined" in r.output and "301" in r.output


def test_macros() -> None:
    r = run("macros", "https://ssp.northwind.example/v?ifa=1234&ua=Roku/DVP 14", "--device", "roku")
    assert "bad-ifa" in r.output and "unencoded-ua" in r.output and "Signals:" in r.output
    r = run("macros", "https://ssp.northwind.example/v?ifa=[IFA]", "--json")
    assert json.loads(r.output)["template"] is True


def test_devices_and_demo_lists() -> None:
    assert "roku" in run("devices").output and "Fire TV" in run("devices").output
    out = run("demo").output
    assert "demo:ctv-chain" in out and "demo:vmap" in out


def test_serve_builds_server(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from mcp.server.mcpserver import MCPServer

    started: list[str] = []
    monkeypatch.setattr(MCPServer, "run", lambda self, transport="stdio", **kw: started.append(transport))
    assert run("serve").exit_code == 0
    assert started == ["stdio"]


def _flat(output: str) -> str:
    """Usage errors come in a box that wraps and colours by terminal width; keep letters only."""
    return re.sub(r"\x1b\[[0-9;]*m|[^A-Za-z]", "", output)


def test_unreadable_inputs_get_a_plain_message(tmp_path: Path) -> None:
    binary = tmp_path / "blob.xml"
    binary.write_bytes(bytes(range(128, 256)) * 4)
    res = runner.invoke(app, ["inspect", str(binary)])
    assert res.exit_code == 2 and "notatextfile" in _flat(res.output)
    empty = tmp_path / "empty.xml"
    empty.write_text("  \n")
    assert "isempty" in _flat(runner.invoke(app, ["inspect", str(empty)]).output)
    missing = runner.invoke(app, ["inspect", str(tmp_path / "missing.xml")])
    assert "Nosuchfile" in _flat(missing.output)
    utf16 = tmp_path / "tag.xml"
    utf16.write_text('<VAST version="3.0"></VAST>', encoding="utf-16")
    assert "empty <VAST>" in runner.invoke(app, ["inspect", str(utf16)]).output


def test_html_and_json_answers_are_named(tmp_path: Path) -> None:
    page = tmp_path / "page.xml"
    page.write_text("<!DOCTYPE html><html><body>Sign in</body></html>")
    assert "HTML page, not VAST" in runner.invoke(app, ["inspect", str(page)]).output
    with pytest.raises(ParseError, match="JSON, not VAST"):
        parse_xml(b'{"error": "unauthorized"}')
