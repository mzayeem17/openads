"""VAST Inspector: follow, validate and explain VAST / VMAP tags, with CTV and SSAI checks.

Part of OpenAds by Zayeem.
"""

__version__ = "0.1.2"

from vast_inspector.errors import explain_error
from vast_inspector.inspector import inspect_tag, inspect_xml
from vast_inspector.macros import check_macros

__all__ = ["__version__", "check_macros", "explain_error", "inspect_tag", "inspect_xml"]
