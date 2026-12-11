"""``openads-springserve`` command line: serve, tools, call."""

from openads_core.cli import make_cli

from openads_springserve.product import PRODUCT

app = make_cli(PRODUCT)
