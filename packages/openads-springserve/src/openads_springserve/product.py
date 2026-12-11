"""The OpenAds SpringServe product: its connectors, tools and server instructions."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

import typer
from openads_core.cache import ReportCache
from openads_core.config import Settings
from openads_core.connectors.base import Connector
from openads_core.connectors.demo.connector import default_end_date, get_world
from openads_core.model import Platform
from openads_core.product import Product

from openads_springserve import __version__, ops, tools
from openads_springserve.demo import demo_factory

INSTRUCTIONS = """\
OpenAds SpringServe answers ad-ops questions about a SpringServe account (web video and CTV):
reports in SpringServe's own names, supply → demand waterfalls, demand partner and demand tag
scorecards, CTV pod health, VAST errors, revenue drops, why a demand tag is not delivering,
launch QA of demand tags against an insertion order, floor audits and floor simulations, and
guarded pause / waterfall changes.
SpringServe allows 10 report calls a minute (3 for domain or app-bundle reports): OpenAds queues
and caches, so prefer one broad report over many narrow ones.
"""


def live_factory(settings: Settings, cache: ReportCache) -> list[Connector]:
    from openads_springserve.connector import DEFAULT_BASE_URL, SpringServeConnector

    return [
        SpringServeConnector(
            email=os.environ.get("SPRINGSERVE_EMAIL", ""),
            password=os.environ.get("SPRINGSERVE_PASSWORD", ""),
            base_url=os.environ.get("SPRINGSERVE_BASE_URL") or DEFAULT_BASE_URL,
            account_name=os.environ.get("SPRINGSERVE_ACCOUNT_NAME") or "SpringServe",
            timezone=os.environ.get("SPRINGSERVE_TIMEZONE") or "America/New_York",
            cache=cache,
        )
    ]


def extend_cli(app: typer.Typer) -> None:
    demo_app = typer.Typer(help="Demo-mode helpers.")
    app.add_typer(demo_app, name="demo")

    @demo_app.command("export")
    def demo_export(
        directory: Annotated[Path, typer.Argument(help="Where to write the sample files")] = Path(
            "openads-springserve-demo"
        ),
    ) -> None:
        """Write the sample IO that matches the demo data."""
        from openads_springserve.fixtures import export

        settings = Settings.from_env(PRODUCT.mode_env)
        world = get_world(settings.demo_end_date or default_end_date())
        for p in export(world, directory):
            typer.echo(str(p))


PRODUCT = Product(
    name="openads-springserve",
    title="OpenAds SpringServe",
    version=__version__,
    platforms=(Platform.SPRINGSERVE,),
    env_prefix="OPENADS_SPRINGSERVE",
    instructions=INSTRUCTIONS,
    connectors={"demo": demo_factory, "live": live_factory},
    tools=(tools.build, ops.build),
    extend_cli=extend_cli,
)
