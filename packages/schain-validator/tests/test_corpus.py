"""Chains from Prebid's own test suites, compared with Prebid's own serializer.

Run with `uv run pytest -m corpus`. Files go to ~/.cache/openads-corpus and are not committed: they name real ad
companies. Prebid.js and Prebid Server are Apache-2.0. Needs node.
"""

from __future__ import annotations

import io
import json
import subprocess
import tarfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from schain_validator.schain import parse_schain, serialize

pytestmark = pytest.mark.corpus

CACHE = Path.home() / ".cache" / "openads-corpus" / "schain"
SERVER = "4b3fd2ac66fba8cbc751efce33034c9bac19e560"
PREBID_JS = "dc9bfe1e615ac3753235f0b3e093dd2aa661bae2"
FIELDS = ["asi", "sid", "hp", "rid", "name", "domain"]


def chains(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        for key, v in value.items():
            if key == "schain" and isinstance(v, dict) and isinstance(v.get("nodes"), list):
                yield {**v, "nodes": [{k: x for k, x in n.items() if k != "ext"} for n in v["nodes"]]}
            yield from chains(v)
    elif isinstance(value, list):
        for v in value:
            yield from chains(v)


@pytest.fixture(scope="module")
def prebid_chains() -> list[dict[str, Any]]:
    root = CACHE / f"prebid-server-{SERVER}"
    if not root.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        url = f"https://codeload.github.com/prebid/prebid-server/tar.gz/{SERVER}"
        with tarfile.open(fileobj=io.BytesIO(httpx.get(url, timeout=120).raise_for_status().content)) as tar:
            tar.extractall(CACHE, members=[m for m in tar if m.name.endswith(".json")], filter="data")
    found: dict[str, dict[str, Any]] = {}
    for path in sorted(root.rglob("*.json")):
        text = path.read_text(errors="replace")
        if '"schain"' in text:
            try:
                data = json.loads(text)
            except ValueError:
                continue
            for c in chains(data):
                found[json.dumps(c, sort_keys=True)] = c
    assert len(found) >= 20, len(found)
    return list(found.values())


def test_we_write_a_chain_the_way_prebid_does(prebid_chains: list[dict[str, Any]]) -> None:
    lib = CACHE / f"serializer-{PREBID_JS}.mjs"
    if not lib.exists():
        url = f"https://raw.githubusercontent.com/prebid/Prebid.js/{PREBID_JS}/libraries/schainSerializer/schainSerializer.js"
        lib.write_text(httpx.get(url, timeout=60).raise_for_status().text)
    code = f"""import {{ serializeSupplyChain as s }} from {json.dumps(lib.as_uri())};
    let t = ""; for await (const c of process.stdin) t += c;
    console.log(JSON.stringify(JSON.parse(t).map((x) => s(x, {json.dumps(FIELDS)}))));"""
    # Prebid's serializer drops hp=0 and prints "undefined" for a missing ver, so compare complete chains only.
    whole = [
        c
        for c in prebid_chains
        if "ver" in c and "complete" in c and c["nodes"] and all(n.get("hp") for n in c["nodes"])
    ]
    run = subprocess.run(
        ["node", "--input-type=module", "-e", code], input=json.dumps(whole), capture_output=True, text=True
    )
    assert run.returncode == 0, run.stderr[-1500:]
    theirs = json.loads(run.stdout)
    assert len(theirs) >= 15, len(theirs)
    assert [serialize(parse_schain(c)) for c in whole] == theirs
    for original, text in zip(whole, theirs, strict=True):
        back = parse_schain(text)
        assert [[getattr(n, f) for f in FIELDS] for n in back.nodes] == [
            [n.get(f) or None for f in FIELDS] for n in original["nodes"]
        ]


def test_every_prebid_chain_is_found_in_a_bid_request(prebid_chains: list[dict[str, Any]]) -> None:
    for c in prebid_chains:
        for request in ({"source": {"schain": c}}, {"source": {"ext": {"schain": c}}}, {"ext": {"schain": c}}):
            got = parse_schain({"id": "1", **request})
            assert [n.asi for n in got.nodes] == [n.get("asi") for n in c["nodes"]]
