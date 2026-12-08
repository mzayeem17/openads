"""Fail if any internal link or asset in _site points at a file that is not there."""

from __future__ import annotations

import re
import sys
from pathlib import Path

SITE = Path(__file__).parent / "_site"
bad: list[str] = []
for page in SITE.rglob("*.html"):
    html = page.read_text(encoding="utf-8")
    ids_here = set(re.findall(r'id="([^"]+)"', html))
    for ref in re.findall(r'(?:href|src)="([^"]+)"', html):
        if ref.startswith(("http://", "https://", "mailto:")):
            continue
        path, _, frag = ref.partition("#")
        target = (page.parent / path).resolve() if path else page
        if not target.is_file():
            bad.append(f"{page.relative_to(SITE)}: {ref} (missing file)")
        elif frag and frag not in set(re.findall(r'id="([^"]+)"', target.read_text(encoding="utf-8"))) | (ids_here if not path else set()):
            bad.append(f"{page.relative_to(SITE)}: {ref} (missing anchor)")
if bad:
    print("\n".join(bad))
    sys.exit(1)
print("All internal links resolve.")
