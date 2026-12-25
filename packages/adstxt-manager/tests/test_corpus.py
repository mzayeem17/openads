"""Real ads.txt files, read by three programs: this package, the website's JavaScript checker, and a short reader
written straight from the IAB text below. All three must agree on every file.

Run with `uv run pytest -m corpus`. Sites are sampled from a pinned Tranco list; files stay in ~/.cache/openads-corpus
and are never committed, and failures name a file by number, not by site. Needs node.
"""

from __future__ import annotations

import json
import random
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest

from adstxt_manager.fetch import Fetcher
from adstxt_manager.parse import parse_ads_txt
from adstxt_manager.validate import validate

pytestmark = pytest.mark.corpus

CACHE = Path.home() / ".cache" / "openads-corpus" / "adstxt"
LIST = "P5W4J"
WANTED = 300
ASSETS = Path(__file__).parents[3] / "site" / "assets"
CHECK = """
const fs = require("node:fs"), vm = require("node:vm");
const ctx = vm.createContext({ TextDecoder, Uint8Array, Map });
const [assets, ...files] = process.argv.slice(1);
for (const f of ["psl.js", "adstxt-check.js"]) vm.runInContext(fs.readFileSync(assets + "/" + f, "utf8"), ctx);
console.log(JSON.stringify(files.map((f) => {
  const r = ctx.AdsTxtCheck.check(fs.readFileSync(f), {});
  return { records: r.records, direct: r.direct, findings: r.findings.map((x) => [x.severity, x.code, x.line ?? null, x.message]) };
})));
"""


def corpus() -> list[Path]:
    CACHE.mkdir(parents=True, exist_ok=True)
    files = sorted(CACHE.glob("*.txt"))
    if len(files) < WANTED:
        rows = httpx.get(f"https://tranco-list.eu/download/{LIST}/20000", timeout=60).raise_for_status().text.split()
        names = [r.split(",")[1] for r in rows]
        sites = random.Random(1).sample(names[:3000], 500) + random.Random(2).sample(names[3000:], 1500)
        fetcher = Fetcher(timeout=10, user_agent="ads-txt-research/1.0", max_seconds=20)

        def save(job: tuple[int, str]) -> None:
            n, site = job
            got = fetcher.get(f"https://{site}/ads.txt")
            if got.ok and (got.fetch.content_type or "").lower().startswith("text/plain") and got.body.strip():
                (CACHE / f"{n:04}.txt").write_bytes(got.body)

        with ThreadPoolExecutor(24) as pool:
            list(pool.map(save, enumerate(sites)))
        fetcher.close()
        files = sorted(CACHE.glob("*.txt"))
    assert len(files) >= WANTED, f"only {len(files)} sites answered with a text file"
    return files


def read_by_the_spec(data: bytes) -> list[tuple[str, str, str]]:
    """ads.txt 1.1 §3.4: comma-separated, '#' starts a comment, ';' starts extension data, 3 fields required."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    host = re.compile(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]*[a-z][a-z0-9-]*\.?", re.I)
    out = []
    for line in re.split(r"\r\n|\n|\r", text):
        line = re.sub(r"#.*", "", line, flags=re.S)
        if "\0" in line or re.match(r"\s*[a-z][\w-]*\s*=", line, re.I):
            continue
        cells = [c.strip() for c in re.sub(r";.*", "", line, flags=re.S).split(",")]
        if len(cells) < 3 or not host.fullmatch(cells[0]) or cells[0].endswith("-"):
            continue
        if cells[1] and not re.search(r"\s", cells[1]) and cells[2].upper() in ("DIRECT", "RESELLER"):
            out.append((cells[0].lower(), cells[1], cells[2].upper()))
    return out


def test_real_files_match_a_reader_written_from_the_spec() -> None:
    wrong = {}
    for path in corpus():
        data = path.read_bytes()
        ours = [(r.domain, r.account_id, r.relationship) for r in parse_ads_txt(data).records]
        if ours != read_by_the_spec(data):
            wrong[path.name] = len(set(ours) ^ set(read_by_the_spec(data)))
    assert not wrong


def test_real_files_match_the_website_checker() -> None:
    files = corpus()
    run = subprocess.run(["node", "-e", CHECK, str(ASSETS), *map(str, files)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr[-1500:]
    wrong = {}
    for path, theirs in zip(files, json.loads(run.stdout), strict=True):
        doc = parse_ads_txt(path.read_bytes())
        found = sorted([f.severity, f.code, f.line or 0, f.message] for f in doc.findings + validate(doc))
        real = doc.real_records
        same = (
            theirs["records"] == len(real)
            and theirs["direct"] == sum(r.relationship == "DIRECT" for r in real)
            and sorted([s, c, line or 0, m] for s, c, line, m in theirs["findings"]) == found
        )
        if not same:
            wrong[path.name] = (len(found), len(theirs["findings"]))
    assert not wrong
