"""Validate, cross-check, monitor, clean up and build ads.txt / app-ads.txt files."""

__version__ = "0.2.0"

from adstxt_manager.adagents import check_adagents
from adstxt_manager.build import Partner, build_ads_txt, read_partners
from adstxt_manager.bulk import check_many
from adstxt_manager.check import Context, check
from adstxt_manager.cleanup import suggest_cleanup
from adstxt_manager.diff import diff
from adstxt_manager.monitor import monitor
from adstxt_manager.parse import parse_ads_txt

__all__ = [
    "Context",
    "Partner",
    "__version__",
    "build_ads_txt",
    "check",
    "check_adagents",
    "check_many",
    "diff",
    "monitor",
    "parse_ads_txt",
    "read_partners",
    "suggest_cleanup",
]
