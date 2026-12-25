"""Public files, checked against other people's work: IAB's own schemas and the open-source vast-client parser.

Run with `uv run pytest -m corpus`. Files go to ~/.cache/openads-corpus and are never committed: the IAB samples
carry no licence to redistribute. Needs xmllint and node.
"""

from __future__ import annotations

import io
import json
import re
import subprocess
import tarfile
from pathlib import Path

import httpx
import pytest

from vast_inspector.inspector import inspect_tag
from vast_inspector.models import VastDoc
from vast_inspector.parse import ParseError, parse_document
from vast_inspector.rules import validate_vast

pytestmark = pytest.mark.corpus

CACHE = Path.home() / ".cache" / "openads-corpus" / "vast"
SAMPLES = "VAST_Samples-6a60797f3b17f6d371ebe8ee3f511e9944078073"
SCHEMAS = "VAST-3e53c3a1cf77791140497d66b5b545773a36acc1"
SCHEMA = {
    "1-2.0": "_legacy_versions/VAST-2.x/VAST_2.0.1_schema.xsd",
    "3.0": "_legacy_versions/VAST-3.x/VAST_3.0_schema.xsd",
    "4.0": "VAST_4.0_schema.xsd",
    "4.1": "VAST_4.1_schema.xsd",
    "4.2": "VAST_4.2_schema.xsd",
}
# Problems our rules report on files the schema accepts: true, but not something a schema can see.
BEYOND_SCHEMA = {"flash-media", "vpaid-only"}

COMPARE = """
import { VASTParser } from "@dailymotion/vast-client";
import { DOMParser } from "@xmldom/xmldom";
import { readFileSync } from "node:fs";
const out = {};
for (const f of JSON.parse(readFileSync(0, "utf8"))) {
  const doc = new DOMParser().parseFromString(readFileSync(f, "utf8"), "text/xml");
  const r = await new VASTParser().parseVAST(doc, { resolveAll: true, wrapperLimit: 0 }).catch((e) => ({ ads: [], error: String(e) }));
  out[f] = r.ads.map((a) => ({
    system: a.system?.value ?? null, impressions: a.impressionURLTemplates.length,
    linear: a.creatives.filter((c) => c.type === "linear").map((c) => ({
      seconds: c.duration, media: c.mediaFiles.map((m) => m.fileURL),
      events: Object.entries(c.trackingEvents).flatMap(([k, v]) => v.map(() => k.replace(/-.*/, ""))).sort() })) }));
}
console.log(JSON.stringify(out));
"""


def download(name: str) -> Path:
    path = CACHE / name
    if not path.exists():
        repo, sha = name.rsplit("-", 1)
        url = f"https://codeload.github.com/InteractiveAdvertisingBureau/{repo}/tar.gz/{sha}"
        data = httpx.get(url, timeout=120).raise_for_status().content
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(CACHE, filter="data")
    return path


def samples() -> list[Path]:
    files = sorted(download(SAMPLES).rglob("*.xml"))
    assert len(files) == 75
    return files


def test_iab_samples_agree_with_the_iab_schemas() -> None:
    wrong = []
    for path in samples():
        folder = re.match(r"VAST (\S+)", path.relative_to(CACHE / SAMPLES).parts[0])
        assert folder
        schema = download(SCHEMAS) / SCHEMA[folder[1]]
        run = subprocess.run(["xmllint", "--noout", "--schema", str(schema), str(path)], capture_output=True)
        try:
            doc = parse_document(path.read_bytes())
            assert isinstance(doc, VastDoc)
            found = {f.code for f in validate_vast(doc) if f.severity != "info"} - BEYOND_SCHEMA
        except ParseError:
            found = {"xml-parse"}
        if (run.returncode == 0) != (not found):
            wrong.append((path.name, run.stderr.decode()[-300:], found))
    assert not wrong


def test_iab_samples_are_read_like_vast_client_reads_them() -> None:
    if not (CACHE / "node_modules" / "@dailymotion").exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        packages = ["@dailymotion/vast-client@6.5.0", "@xmldom/xmldom@0.9.8"]
        subprocess.run(
            ["npm", "install", "--silent", "--ignore-scripts", "--prefix", str(CACHE), *packages], check=True
        )
    script = CACHE / "compare.mjs"
    script.write_text(COMPARE)
    files = [p for p in samples() if b"<VideoAdServingTemplate" not in p.read_bytes()]  # VAST 1: neither reads it
    run = subprocess.run(
        ["node", str(script)], input=json.dumps([str(p) for p in files]), capture_output=True, text=True
    )
    assert run.returncode == 0, run.stderr[-2000:]
    theirs = json.loads(run.stdout)
    wrong = []
    for path in files:
        doc = parse_document(path.read_bytes())
        assert isinstance(doc, VastDoc)
        ours = [
            {
                "system": ad.ad_system,
                "impressions": len([u for u in ad.impressions if u]),
                "linear": [
                    {
                        "seconds": c.duration_s if c.duration_s is not None else -1,
                        "media": [m.url for m in c.media_files],
                        "events": sorted(t.event for t in c.tracking if t.url),
                    }
                    for c in ad.creatives
                    if c.kind == "linear"
                ],
            }
            for ad in doc.ads
        ]
        if ours != theirs[str(path)]:
            wrong.append((path.name, ours, theirs[str(path)]))
    assert not wrong


# Google's public IMA sample tags: https://developers.google.com/interactive-media-ads/docs/sdks/html5/client-side/tags
IMA = "https://pubads.g.doubleclick.net/gampad/ads?iu=/21775744923/external/{}&ciu_szs=300x250&gdfp_req=1&output={}&unviewed_position_start=1&env=vp&correlator=1&{}"
IMA_TAGS = {
    "single_ad_samples": ("vast", "sz=640x480&cust_params=sample_ct%3Dlinear"),
    "single_preroll_skippable": ("vast", "sz=640x480"),
    "nonlinear_ad_samples": ("vast", "sz=480x70&cust_params=sample_ct%3Dnonlinear"),
    "vmap_ad_samples": ("vmap", "sz=640x480&ad_rule=1&cmsid=496&vid=short_onecue&cust_params=sample_ar%3Dpremidpost"),
    "simid": ("vast", "sz=640x480"),
    "omid_ad_samples": ("vast", "sz=640x480&cust_params=sample_ar%3Dpreonly"),
}


@pytest.mark.parametrize("unit", IMA_TAGS)
def test_google_sample_tags_work(unit: str) -> None:
    output, extra = IMA_TAGS[unit]
    got = inspect_tag(IMA.format(unit, output, extra))
    assert got.ads or got.breaks, got.verdict
    assert not [f for f in got.findings if f.severity == "error"], got.findings
