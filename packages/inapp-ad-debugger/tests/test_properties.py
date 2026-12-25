"""Broken and re-arranged captures: never a crash, never "healthy" on garbage, and no ID in the report."""

from __future__ import annotations

import json
from typing import Any

from hypothesis import given
from hypothesis import strategies as st

from inapp_ad_debugger import inspect_capture

from .test_cases import GAID, TC, Y, ask, charles, entry, gma, har, request, unity

JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=8),
    lambda x: st.lists(x, max_size=4) | st.dictionaries(st.text(max_size=8), x, max_size=4),
    max_leaves=12,
)


def codes(data: bytes) -> list[tuple[str, str | None]]:
    return sorted((f.code, f.network or "") for f in inspect_capture(data).findings)


@given(st.one_of(st.binary(), st.text().map(str.encode), JSON.map(lambda j: json.dumps(j).encode())))
def test_garbage_is_never_healthy(data: bytes) -> None:
    report = inspect_capture(data)
    assert report.verdict and not report.ok


@given(st.dictionaries(st.sampled_from(["request", "response", "time", "startedDateTime"]), JSON), JSON)
def test_a_damaged_entry_never_hides_the_others(broken: dict[str, Any], body: Any) -> None:
    damaged = entry(Y) | broken
    odd = entry(Y, {**request(), "device": body, "regs": body, "user": body, "source": body}, {"seatbid": body})
    for bad in (damaged, odd):
        calls = inspect_capture(har([bad, ask(), bad])).calls
        assert [c.signals.bundle for c in calls if c.host == "bid.contoso-exchange.example"] == ["com.acme.puzzle"]


@given(st.dictionaries(st.sampled_from([*charles(), "request", "response"]), JSON))
def test_a_damaged_charles_item_never_hides_the_others(broken: dict[str, Any]) -> None:
    report = inspect_capture(json.dumps([charles(), charles() | broken]).encode())
    assert report.ad_requests >= 1


@given(st.permutations([ask(), ask(url=Y, device__ifa=None), gma(is_lat="1"), unity(gdprConsent=None)]))
def test_file_order_does_not_matter(entries: list[Any]) -> None:
    assert codes(har(entries)) == [
        ("consent-string-missing", "Unity Ads"),
        ("ifa-missing", "fabrikam-exchange.example"),
        ("ifa-with-lmt", "Google Mobile Ads (AdMob / Ad Manager)"),
        ("lmt-conflict", ""),
    ]


def test_har_and_charles_give_the_same_answer() -> None:
    for change in ({}, {"device__ifa": None}, {"user": None}, {"app__bundle": None}, {"device__lmt": 1}):
        assert codes(har([ask(**change)])) == codes(json.dumps([charles(request(**change))]).encode())


def test_ids_and_consent_stay_out_of_the_report() -> None:
    data = har([ask(), gma(), unity(), ask(url=Y, device__ifa=GAID[:-1])])
    text = inspect_capture(data).model_dump_json()
    assert GAID not in text and GAID[:-1] not in text and TC not in text
    assert GAID in inspect_capture(data, show_ids=True).model_dump_json()
