"""Opt-in checks against the real web. Run with: uv run pytest -m live

Set ADSTXT_LIVE_DOMAIN=<a site you know publishes ads.txt> to also check a full real file.
"""

import os

import pytest

from adstxt_manager.check import Context, check

pytestmark = pytest.mark.live


@pytest.fixture
def ctx():  # type: ignore[no-untyped-def]
    c = Context.create(cache_dir=None, timeout=20)
    yield c
    c.close()


def test_real_fetch_returns_a_verdict(ctx: Context) -> None:
    r = check("iabtechlab.com", ctx=ctx, sellers=False)
    assert r.fetch is not None and r.fetch.status is not None, r.verdict
    assert r.verdict


def test_real_ads_txt(ctx: Context) -> None:
    domain = os.environ.get("ADSTXT_LIVE_DOMAIN", "").strip()
    if not domain:
        pytest.skip("set ADSTXT_LIVE_DOMAIN to check a real ads.txt")
    r = check(domain, ctx=ctx, sellers=False)
    assert r.file is not None, r.verdict
    assert r.records > 0


def test_public_sellers_json(ctx: Context) -> None:
    info, index = ctx.sellers.get("google.com")
    assert info.status == "ok", info.error
    assert info.sellers > 1000 and index
