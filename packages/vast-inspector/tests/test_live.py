"""Opt-in live tests (`uv run pytest -m live`). Never run in CI.

Public IMA sample tags from Google's "IMA sample tags" page: they need no credentials.
SpringServe runs only with SPRINGSERVE_EMAIL / SPRINGSERVE_PASSWORD / SPRINGSERVE_TEST_TAG_ID set.
"""

import os

import pytest

from vast_inspector import inspect_tag

pytestmark = pytest.mark.live

IMA = "https://pubads.g.doubleclick.net/gampad/ads?iu=/21775744923/external/"
SAMPLES = {
    "single-linear": IMA + "single_ad_samples&sz=640x480&cust_params=sample_ct%3Dlinear&ciu_szs=300x250%2C728x90"
    "&gdfp_req=1&output=vast&unviewed_position_start=1&env=vp&impl=s&correlator=[CACHEBUSTING]",
    "redirect-wrapper": IMA + "single_ad_samples&sz=640x480&cust_params=sample_ct%3Dredirectlinear&ciu_szs=300x250"
    "&gdfp_req=1&output=vast&unviewed_position_start=1&env=vp&impl=s&correlator=[CACHEBUSTING]",
    "vmap-pre-mid-post": IMA + "vmap_ad_samples&sz=640x480&cust_params=sample_ar%3Dpremidpost&ciu_szs=300x250"
    "&gdfp_req=1&ad_rule=1&output=vmap&unviewed_position_start=1&env=vp&impl=s&cmsid=496&vid=short_onecue"
    "&correlator=[CACHEBUSTING]",
}


@pytest.mark.parametrize("name", list(SAMPLES))
def test_google_ima_samples(name: str) -> None:
    r = inspect_tag(SAMPLES[name], timeout=10)
    assert r.hops and r.hops[0].status == 200, r.verdict
    assert r.ads, r.verdict
    assert not [f for f in r.findings if f.code in ("xml-parse", "wrapper-loop", "timeout")], r.verdict


@pytest.mark.skipif(
    not (os.environ.get("SPRINGSERVE_EMAIL") and os.environ.get("SPRINGSERVE_TEST_TAG_ID")),
    reason="needs SpringServe credentials and SPRINGSERVE_TEST_TAG_ID",
)
def test_springserve_demand_tag() -> None:
    r = inspect_tag(f"springserve:{os.environ['SPRINGSERVE_TEST_TAG_ID']}", device="roku")
    assert any("SpringServe demand tag" in n for n in r.notes), r.verdict
