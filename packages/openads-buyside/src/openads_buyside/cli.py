"""``openads-buyside`` command line: serve, tools, call, demo."""

from openads_core.cli import make_cli

from openads_buyside.product import PRODUCT

app = make_cli(PRODUCT)
