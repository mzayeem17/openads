"""Sample files for the demo: an insertion order with planted mismatches against the demo account.

Generated from the same ``DemoWorld`` as the demo reports. Planted items are listed in
``IO_MISMATCHES`` for tests.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from openads_core.connectors.demo.world import DemoWorld

# What the IO says vs what is trafficked on the demo SpringServe account.
IO_MISMATCHES = {"dt-8004": ["end_date", "cpm", "goal_impressions"]}
IO_NOT_TRAFFICKED = ["Adatum Video – Holiday CTV – Midroll"]


def io_csv(world: DemoWorld) -> str:
    """The insertion order for 'Adatum Video – Holiday CTV' as a buyer would send it."""
    d = world.day
    rows = [
        {
            "name": "Adatum Video – Direct",
            "start_date": d(-20).isoformat(),
            "end_date": d(14).isoformat(),  # trafficked: d(10)
            "goal_impressions": "750000",  # trafficked: 600,000
            "cpm_usd": "30.00",  # trafficked: 28.00
            "geo": "ALL",
            "supply_tags": "Northwind – Web Preroll;Contoso – CTV Preroll",
        },
        {
            "name": "Adatum Video – Holiday CTV – Midroll",  # in the IO, never trafficked
            "start_date": d(-20).isoformat(),
            "end_date": d(14).isoformat(),
            "goal_impressions": "250000",
            "cpm_usd": "32.00",
            "geo": "ALL",
            "supply_tags": "Contoso – CTV Midroll",
        },
    ]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def export(world: DemoWorld, directory: Path) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    p = directory / "sample_io.csv"
    p.write_text(io_csv(world), encoding="utf-8")
    return [p]
