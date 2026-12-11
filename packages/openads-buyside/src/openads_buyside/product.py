"""The OpenAds Buy Side product: tools for programmatic buyers, built with a publisher's eye."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from openads_core.cache import ReportCache
from openads_core.config import Settings
from openads_core.connectors.base import Connector
from openads_core.product import Product

from openads_buyside import __version__, deals, gads, health, spo

INSTRUCTIONS = """\
OpenAds Buy Side helps programmatic buyers with what a publisher-side specialist would check:
supply path audits (which exchanges and sellers are authorised for each site, and which to keep),
DSP campaign health from report exports (pacing, win rate, deals that do not spend), a cross-side
deal report that puts the publisher's and the buyer's numbers next to each other, and Google Ads
waste (search terms, Performance Max, placements).
Every tool reads a report the user exports (CSV / TSV text or a file path) and changes nothing in
any DSP, ad server or Google Ads account. Pass "demo" as the report to try a tool on synthetic data.
For Google Ads, google_ads_queries gives the GAQL to run with the official Google Ads MCP server.
"""


def no_connectors(settings: Settings, cache: ReportCache) -> list[Connector]:
    """Buy-side tools work from report exports, so there is no account to connect to."""
    return []


def extend_cli(app: typer.Typer) -> None:
    demo_app = typer.Typer(help="Demo-mode helpers.")
    app.add_typer(demo_app, name="demo")

    @demo_app.command("export")
    def demo_export(
        directory: Annotated[Path, typer.Argument(help="Where to write the sample reports")] = Path(
            "openads-buyside-demo"
        ),
    ) -> None:
        """Write the synthetic sample reports, to see the expected columns or try other tools."""
        from openads_buyside.demo import export

        for p in export(directory):
            typer.echo(str(p))


PRODUCT = Product(
    name="openads-buyside",
    title="OpenAds Buy Side",
    version=__version__,
    platforms=(),
    env_prefix="OPENADS_BUYSIDE",
    instructions=INSTRUCTIONS,
    connectors={"demo": no_connectors, "live": no_connectors},
    tools=(spo.build, health.build, deals.build, gads.build),
    shared_tools=False,
    extend_cli=extend_cli,
    profiles={
        "all": ("trader", "search", "troubleshoot"),
        "trader": ("trader",),
        "search": ("search",),
    },
)
