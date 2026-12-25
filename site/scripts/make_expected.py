"""Write tests/expected.json: what adstxt-manager itself says about each test case.

The in-browser checker must give the same findings, so its expected output comes from the
Python tool rather than being written by hand. Run with adstxt-manager installed:

    uv run --package adstxt-manager python scripts/make_expected.py
"""

from __future__ import annotations

import json
from pathlib import Path

from adstxt_manager.models import SEVERITY_ORDER
from adstxt_manager.parse import parse_ads_txt
from adstxt_manager.validate import validate

TESTS = Path(__file__).resolve().parent.parent / "tests"


def run(data: bytes, kind: str = "ads.txt", host: str | None = None) -> dict:
    doc = parse_ads_txt(data, kind)  # type: ignore[arg-type]
    findings = doc.findings + validate(doc, host)
    findings.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.line or 0))
    real = doc.real_records
    return {
        "lines": doc.lines,
        "records": len(real),
        "direct": sum(1 for r in real if r.relationship == "DIRECT"),
        "reseller": sum(1 for r in real if r.relationship == "RESELLER"),
        "exchanges": len({r.domain for r in real}),
        "findings": [
            {"severity": f.severity, "code": f.code, "line": f.line, "message": f.message, "fix": f.fix, "assumption": f.assumption}
            for f in findings
        ],
    }


def main() -> None:
    cases = json.loads((TESTS / "cases.json").read_text())
    out = []
    for c in cases:
        data = (TESTS / "fixtures" / c["file"]).read_bytes()
        out.append({**c, "expected": run(data, c.get("kind", "ads.txt"), c.get("host"))})
    (TESTS / "expected.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(out)} cases")


if __name__ == "__main__":
    main()
