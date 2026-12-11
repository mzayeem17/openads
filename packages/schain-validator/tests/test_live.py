"""Opt-in checks against the real web. Run with: uv run pytest -m live

Set SCHAIN_LIVE_DOMAIN=<an exchange whose sellers.json you want to check> to validate a full real file.
"""

import os

import pytest

from schain_validator import check_sellers_json, validate_chain
from schain_validator.walk import Context

pytestmark = pytest.mark.live


@pytest.fixture
def ctx():  # type: ignore[no-untyped-def]
    c = Context.create(cache_dir=None, timeout=60)
    yield c
    c.close()


def test_real_sellers_json_returns_a_verdict(ctx: Context) -> None:
    domain = os.environ.get("SCHAIN_LIVE_DOMAIN", "").strip()
    if not domain:
        pytest.skip("set SCHAIN_LIVE_DOMAIN")
    r = check_sellers_json(domain, ctx=ctx)
    assert r.fetch is not None and r.fetch.status is not None, r.verdict
    assert r.verdict


def test_chain_against_a_system_with_no_sellers_json(ctx: Context) -> None:
    r = validate_chain("1.0,1!iabtechlab.com,1234,1", ctx=ctx, check_ads=False)
    assert r.hops[0].sellers_json in ("ok", "missing", "invalid", "unreachable")
    assert r.verdict
