"""Opt-in checks against the real web. Run with: uv run pytest -m live

Set INAPP_LIVE_BUNDLE=<a public Android package name or numeric App Store ID> to look up a real app-ads.txt
through its store listing, and INAPP_LIVE_CAPTURE=<path to your own .har> to inspect a capture of your own.
Neither value is stored anywhere.
"""

import os
from pathlib import Path

import pytest
from adstxt_manager.check import Context

from inapp_ad_debugger import inspect_capture, store_url
from inapp_ad_debugger.appads import check_app_ads

pytestmark = pytest.mark.live


def test_real_app_ads_lookup_returns_a_verdict() -> None:
    bundle = os.environ.get("INAPP_LIVE_BUNDLE", "").strip()
    if not bundle:
        pytest.skip("set INAPP_LIVE_BUNDLE")
    listing = store_url(bundle)
    assert listing
    ctx = Context.create(cache_dir=None)
    try:
        result, _ = check_app_ads(f"store:{listing}", [], ctx=ctx)
    finally:
        ctx.close()
    assert result.verdict


def test_own_capture_is_readable() -> None:
    path = os.environ.get("INAPP_LIVE_CAPTURE", "").strip()
    if not path:
        pytest.skip("set INAPP_LIVE_CAPTURE")
    report = inspect_capture(Path(path).expanduser())
    assert not report.verdict.startswith("Not read"), report.verdict
