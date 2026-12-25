"""Broken and shuffled files: never a crash, never "looks good" on garbage, and layout must not change the answer."""

from __future__ import annotations

import random

from hypothesis import assume, given
from hypothesis import strategies as st

from adstxt_manager.cleanup import suggest_cleanup
from adstxt_manager.diff import diff
from adstxt_manager.parse import parse_ads_txt
from adstxt_manager.validate import validate

LINE = st.builds(
    "{}, {}, {}{}".format,
    st.sampled_from(["ssp-a.example", "SSP-B.example", "direct.example", "bad", "https://ssp-a.example"]),
    st.sampled_from(["1", "2", "Ab", "ab", "", "x y"]),
    st.sampled_from(["DIRECT", "reseller", "RESELER", ""]),
    st.sampled_from(["", ", 0123456789abcdef", ", zz", ";a=b", " # note"]),
)
VARIABLE = st.sampled_from(
    ["OWNERDOMAIN=contoso.example", "MANAGERDOMAIN=house.example, US", "CONTACT=x", "hello", "#"]
)
FILE = st.lists(st.one_of(LINE, VARIABLE), max_size=12)


def problems(text: str) -> list[tuple[str, str]]:
    doc = parse_ads_txt(text)
    return sorted((f.severity, f.code) for f in doc.findings + validate(doc))


@given(st.one_of(st.text(), st.binary()))
def test_garbage_is_never_an_authorised_seller(data: str | bytes) -> None:
    doc = parse_ads_txt(data)
    assume(not doc.records)
    found = doc.findings + validate(doc)
    assert any(f.severity in ("error", "warning") for f in found)


@given(FILE, st.integers())
def test_blank_lines_comments_and_line_ends_do_not_matter(lines: list[str], seed: int) -> None:
    rnd = random.Random(seed)
    noisy = "".join(rnd.choice(["", "\n", "# x\r\n"]) + f"  {line}\t" + rnd.choice(["\n", "\r\n"]) for line in lines)
    assert problems(noisy) == problems("\n".join(lines))


@given(FILE, st.randoms())
def test_order_does_not_matter_to_a_diff(lines: list[str], rnd: random.Random) -> None:
    shuffled = rnd.sample(lines, len(lines))
    assert not diff(parse_ads_txt("\n".join(lines)), parse_ads_txt("\n".join(shuffled))).changed


@given(FILE)
def test_a_cleanup_loses_no_valid_seller_and_leaves_nothing_to_do(lines: list[str]) -> None:
    text = "\n".join(lines)
    before = parse_ads_txt(text)
    cleaned = suggest_cleanup(before, text).cleaned
    after = parse_ads_txt(cleaned)
    assert {(r.key, r.relationship) for r in before.records} <= {(r.key, r.relationship) for r in after.records}
    again = suggest_cleanup(after, cleaned)
    assert again.removed == again.fixed == 0, again.suggestions
