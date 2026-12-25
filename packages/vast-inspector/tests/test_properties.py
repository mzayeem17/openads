"""Broken and shuffled input: the inspector must never crash and never call garbage fine."""

from __future__ import annotations

import random

from hypothesis import given
from hypothesis import strategies as st
from test_cases import FIRST, HELD_BACK

from vast_inspector.inspector import inspect_xml
from vast_inspector.models import Inspection

RESPONSES = [
    c[0] for c in (*FIRST.values(), *HELD_BACK.values()) if isinstance(c[0], str) and "https://hop" not in c[0]
]


def problems(got: Inspection) -> list[tuple[str, str]]:
    return sorted((f.severity, f.code) for f in got.findings)


@given(st.one_of(st.text(), st.binary()))
def test_garbage_is_never_fine(data: str | bytes) -> None:
    got = inspect_xml(data)
    assert got.verdict and not got.ok


@given(st.sampled_from(RESPONSES), st.data())
def test_damaged_xml_never_crashes(xml: str, data: st.DataObject) -> None:
    raw = bytearray(xml.encode())
    for _ in range(data.draw(st.integers(1, 6))):
        at = data.draw(st.integers(0, len(raw) - 1))
        raw[at : at + data.draw(st.integers(0, 12))] = data.draw(st.binary(max_size=6))
    got = inspect_xml(bytes(raw), allow_private=False, client=_no_network())
    assert got.verdict
    assert not (got.ok and any(f.severity == "error" for f in got.findings))


@given(st.sampled_from(RESPONSES), st.integers())
def test_layout_does_not_change_the_answer(xml: str, seed: int) -> None:
    """Comments and blank lines between elements mean nothing in XML."""
    rnd = random.Random(seed)
    parts = xml.split("><")
    spaced = parts[0] + "".join(rnd.choice(["><", ">\n  <", "><!-- note --><"]) + p for p in parts[1:])
    assert problems(inspect_xml(spaced)) == problems(inspect_xml(xml))


def _no_network():  # type: ignore[no-untyped-def]
    import httpx

    return httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(404)))
