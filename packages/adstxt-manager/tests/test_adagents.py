"""The parts of the adagents.json check the labelled cases do not cover: local files, pasted text, limits, demo, CLI."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from adstxt_manager.adagents import check_adagents
from adstxt_manager.check import Context
from adstxt_manager.cli import app

from .test_adagents_cases import NOW, SITE, URL, agent, file, others


def found(out: dict[str, Any]) -> list[str]:
    return [f["code"] for f in out["findings"]]


def test_local_file_and_pasted_text(tmp_path: Path) -> None:
    path = tmp_path / "adagents.json"
    path.write_text(json.dumps(file(agent(property_ids=["weather"]))))
    out = check_adagents(str(path), now=NOW)
    assert found(out) == ["unknown-property"] and out["source"] == "adagents.json"
    assert check_adagents(path.read_text(), now=NOW)["source"] == "pasted text"
    pointer = check_adagents(json.dumps({"authoritative_location": "https://files.example/a.json"}), now=NOW)
    assert found(pointer) == ["pointer"] and pointer["status"] == "valid"


def test_files_it_will_not_read(tmp_path: Path) -> None:
    (tmp_path / "keys.txt").write_text("secret")
    (tmp_path / ".hidden.json").write_text("{}")
    for name in ("keys.txt", ".hidden.json", "none.json"):
        out = check_adagents(str(tmp_path / name))
        assert out["status"] == "unreachable" and "Refused to read" in out["verdict"], name
    assert found(check_adagents("not a domain")) == ["bad-input"]


def test_a_private_address_is_refused() -> None:
    assert "Refused" in check_adagents("https://127.0.0.1.nip.io.localhost/adagents.json")["verdict"]


def test_a_demo_target_never_uses_a_live_context(web: Callable[..., Context]) -> None:
    out = check_adagents("demo:northwind-sports.example", ctx=web({}), now=NOW)
    assert out["status"] == "valid" and "no network" in out["assumptions"][0]


def test_size_limits(web: Callable[..., Context]) -> None:
    big = json.dumps(file()) + " " * 5_000_000
    json_type = "application/json"
    assert found(check_adagents(SITE, ctx=web({URL: (200, json_type, big)}), now=NOW)) == ["fetch-failed"]
    place = "https://files.example/a.json"
    routes = {URL: (200, json_type, json.dumps({"authoritative_location": place})), place: (200, json_type, big)}
    assert found(check_adagents(SITE, ctx=web(routes), now=NOW)) == []


def test_odd_values_never_crash() -> None:
    odd = [None, 1, "x", [], {}, [None], [[]], [{}], {"a": 1}]
    for key in ("contact", "properties", "placements", "signals", "revoked_publisher_domains", "last_updated"):
        for v in odd:
            check_adagents(json.dumps(file(**{key: v})), now=NOW)
    for key in agent() | {
        "properties": 1,
        "publisher_properties": 1,
        "countries": 1,
        "placement_ids": 1,
        "exclusive": 1,
    }:
        for v in odd:
            check_adagents(json.dumps(file(agent(**{key: v}), agent(2))), now=NOW)
            for kind in ("inline_properties", "publisher_properties", "property_tags", "signal_ids"):
                check_adagents(json.dumps(file(agent(**{key: v, "authorization_type": kind}))), now=NOW)


def test_the_moment_an_authorisation_ends() -> None:
    at = {"effective_until": "2026-12-26T12:00:00Z"}
    assert found(check_adagents(json.dumps(file(agent(**at))), now=NOW)) == ["expired"]
    assert found(check_adagents(json.dumps(file(agent(**at))), now=datetime(2026, 12, 26, 11, 59, tzinfo=UTC))) == []
    start = json.dumps(file(agent(effective_from="2026-12-26T12:00:00Z")))
    assert found(check_adagents(start, now=NOW)) == []


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [("https://a.example", "https://a.example:443/mcp", True), ("https://a.example", "https://a.example:8443", False)],
)
def test_same_agent_at_another_address(a: str, b: str, same: bool) -> None:
    out = check_adagents(json.dumps(file(agent(url=a, exclusive=True), agent(url=b))), now=NOW)
    assert found(out) == ([] if same else ["exclusive-conflict"])


def test_scope_is_described_and_long_lists_are_cut() -> None:
    out = check_adagents(
        json.dumps(file(*(agent(n, effective_from="2026-01-01T00:00:00Z") for n in range(101)))), now=NOW
    )
    assert len(out["agents"]) == 100 and "101 agents" in out["assumptions"][-1] and "101 active" in out["verdict"]
    assert out["agents"][0]["scope"] == "1 of 2 properties"
    many = others(selection_type="all", publisher_domains=["a.example", "b.example"])
    assert check_adagents(json.dumps(many), now=NOW)["agents"][0]["scope"] == "properties of 2 other publishers"


def test_cli() -> None:
    run = CliRunner().invoke
    bad, good = (
        run(app, ["adagents", "demo:acme-news.example"]),
        run(app, ["adagents", "demo:northwind-sports.example"]),
    )
    assert bad.exit_code == 1 and "ERROR bad-identifier" in bad.output and "expired" in bad.output
    assert good.exit_code == 0 and good.output.startswith("Valid adagents.json: 1 active agent(s).")
    data = json.loads(run(app, ["adagents", "demo:tailspin-travel.example", "--json"]).output)
    assert data["status"] == "missing"
