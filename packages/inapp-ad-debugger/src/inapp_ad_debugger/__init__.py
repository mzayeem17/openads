"""Read a proxy capture of a mobile app and explain its ad requests: SDKs, waterfall, bids, IDs, consent."""

__version__ = "0.1.2"

from inapp_ad_debugger.appads import store_url
from inapp_ad_debugger.capture import CaptureError, load_capture
from inapp_ad_debugger.demo import demo_ads_context, demo_capture
from inapp_ad_debugger.inspect import inspect_capture
from inapp_ad_debugger.models import Finding, Report
from inapp_ad_debugger.sdks import Catalogue, Sdk

__all__ = [
    "CaptureError",
    "Catalogue",
    "Finding",
    "Report",
    "Sdk",
    "__version__",
    "demo_ads_context",
    "demo_capture",
    "inspect_capture",
    "load_capture",
    "store_url",
]
