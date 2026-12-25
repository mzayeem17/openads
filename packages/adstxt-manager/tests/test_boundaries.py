"""Exact limits, advice and positions: the details a "was it found?" test cannot see."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest

from adstxt_manager.check import Context, check
from adstxt_manager.cleanup import read_usage, suggest_cleanup
from adstxt_manager.diff import diff
from adstxt_manager.domains import is_domain
from adstxt_manager.models import Finding, Report
from adstxt_manager.parse import parse_ads_txt
from adstxt_manager.validate import validate

from .test_cases import SITE, A, Case, T, answers

Web = Callable[..., Context]


def find(found: list[Finding], code: str) -> Finding:
    return next(f for f in found if f.code == code)


def look(text: str, web: Web, **options: object) -> Report:
    return check(SITE, ctx=web(answers(Case(text))), **options)  # type: ignore[arg-type]


def test_judgement_calls_are_marked_and_spec_rules_are_not(web: Web) -> None:
    judged = {
        "bad-cert-id",
        "case-variant-id",
        "no-direct",
        "direct-domain-mismatch",
        "exchange-unreachable",
    }
    text = f"""{A}, zz
{A}
hello
SUBDOMAIN=x.other.example
ssp-a.example, 400, DIRECT
ssp-a.example, 200, DIRECT
ssp-a.example, 999, RESELLER
dead.example, Ab, RESELLER
dead.example, ab, RESELLER
missing.example, 1, RESELLER
"""
    found = look(text, web).findings + look("ssp-b.example, 1, RESELLER", web).findings
    assert judged <= {f.code for f in found}
    assert {f.code for f in found if f.assumption} == judged


def test_advice_says_the_right_thing(web: Web) -> None:
    found = look("ssp-a.example, 200, DIRECT\nssp-a.example, 100, RESELLER\nssp-b.example, 1, RESELER", web).findings
    assert (find(found, "direct-but-intermediary").fix or "").startswith("Change it to RESELLER")
    assert (find(found, "reseller-but-publisher").fix or "").startswith("Change it to DIRECT")
    assert find(found, "bad-relationship").fix == "Did you mean RESELLER?"
    f = find(parse_ads_txt("ssp-a.example, 1, BOTH").findings, "bad-relationship")
    assert f.fix == "Use DIRECT or RESELLER."


def test_bad_lines_are_left_out_of_the_sellers() -> None:
    bad = ["bad, 1, DIRECT", "https://a.example, 1, DIRECT", ", 1, DIRECT", "a.example, , DIRECT"]
    bad += ["a.example, 1 2, DIRECT", "a.example, 1, NEITHER", "a.example, 1"]
    for line in bad:
        assert not parse_ads_txt(line).records, line


def test_domain_length_limits() -> None:
    assert is_domain("a" * 63 + ".example") and not is_domain("a" * 64 + ".example")
    longest = ".".join(["a" * 61] * 3 + ["b" * 59, "example"])
    assert len(longest) == 253 and is_domain(longest) and not is_domain("b" + longest)
    assert is_domain("a.1example") and is_domain("1.2.3.example") and not is_domain("example.1")


@pytest.mark.parametrize(
    ("target", "file", "kind"),
    [
        (SITE, f"https://{SITE}/ads.txt", "ads.txt"),
        (f"https://{SITE}/ads.txt", f"https://{SITE}/ads.txt", "ads.txt"),
        (f"https://{SITE}/app-ads.txt", f"https://{SITE}/app-ads.txt", "app-ads.txt"),
        (f"app:https://www.{SITE}/games", f"https://{SITE}/app-ads.txt", "app-ads.txt"),
        (f"com.contoso.game=https://{SITE}", f"https://{SITE}/app-ads.txt", "app-ads.txt"),
        (f"app:https://games.{SITE}/", f"https://{SITE}/app-ads.txt", "app-ads.txt"),
    ],
)
def test_ways_to_name_a_target(target: str, file: str, kind: str, web: Web) -> None:
    report = check(target, ctx=web({file: (200, "text/plain", A)}), sellers=False)
    assert (report.url, report.kind, report.records, report.ok) == (file, kind, 1, True)


def test_a_declared_subdomain_uses_its_own_file(web: Web) -> None:
    sub = f"sport.{SITE}"
    routes = answers(Case(f"SUBDOMAIN={sub}\n{A}")) | {f"https://{sub}/ads.txt": (200, "text/plain", f"{A}\n" * 2)}
    report = check(sub, ctx=web(routes))
    assert report.url == f"https://{sub}/ads.txt"
    assert [c.status for c in report.line_checks] == ["ok", "ok"]  # the owner is still the root domain


@pytest.mark.parametrize(("status", "ok"), [(200, True), (299, True), (300, False), (199, False)])
def test_which_answers_count_as_a_file(status: int, ok: bool, web: Web) -> None:
    routes = {f"https://{SITE}/ads.txt": (status, "text/plain", A)}
    assert check(SITE, ctx=web(routes), sellers=False).ok == ok


def test_confidential_sellers_are_counted_not_blamed(web: Web) -> None:
    rows = [{"seller_id": str(i), "seller_type": "PUBLISHER", "is_confidential": 1} for i in range(3)]
    routes = answers(Case("ssp-h.example, 0, DIRECT\nssp-h.example, 1, DIRECT"))
    routes["https://ssp-h.example/sellers.json"] = (200, "application/json", json.dumps({"sellers": rows}))
    report = check(SITE, ctx=web(routes))
    assert find(report.findings, "confidential-sellers").message.startswith("ssp-h.example: 2 seller(s)")
    assert "2/2 verified" in report.verdict


def tagged(text: str, web: Web, usage: str | None = None):  # type: ignore[no-untyped-def]
    routes = answers(Case(text))
    rows = [{"seller_id": "100", "seller_type": "PUBLISHER", "domain": SITE, "name": "N"}]
    body = {"identifiers": [{"name": "TAG-ID", "value": T}], "sellers": rows}
    routes["https://ssp-a.example/sellers.json"] = (200, "application/json", json.dumps(body))
    report = check(SITE, ctx=web(routes))
    assert report.file
    return report, suggest_cleanup(
        report.file,
        text,
        line_checks=report.line_checks,
        sellers=report.sellers,
        usage=read_usage(usage) if usage else None,
    )


def test_tag_ids_are_corrected_only_when_they_differ(web: Web) -> None:
    other = "f" * 16
    for cert, code in ((T, None), (T.upper(), None), (other, "cert-id-mismatch"), ("zz", "bad-cert-id")):
        report, got = tagged(f"{A}, {cert}\n", web)
        assert [s.code for s in got.suggestions] == ([code] if code else [])
        assert got.fixed == (1 if code else 0) and got.removed == got.review == 0
        assert got.cleaned.lower() == f"{A}, {T}\n".lower()
        assert bool([f for f in report.findings if f.code == "cert-id-mismatch"]) == (code is not None)


def test_a_bad_variable_is_only_reviewed_and_quoted(web: Web) -> None:
    text = f"# x\nOWNERDOMAIN=https://{SITE}\n{A}\n"
    _, got = tagged(text, web)
    assert [(s.action, s.line, s.before) for s in got.suggestions] == [("review", 2, f"OWNERDOMAIN=https://{SITE}")]
    assert got.cleaned == text and (got.review, got.fixed, got.removed) == (1, 0, 0)


def test_repairs_keep_the_certificate_and_the_comment(web: Web) -> None:
    _, got = tagged(f"https://ssp-b.example/x/y, 5, reseler, {T} # main\n", web)
    assert got.cleaned == f"ssp-b.example, 5, RESELLER, {T} # main\n"
    _, got = tagged("ssp-b.example, 5, reseler;k=v,w\n", web)
    assert got.cleaned == "ssp-b.example, 5, RESELLER\n"


def test_usage_files() -> None:
    text = 'Domain,Account,Impressions\nSSP-A.example,1,"1,500"\nssp-a.example,1,2\nssp-b.example,2\n#x,1,1\n,3,4\nc.example,9,n/a\n'
    want = {("ssp-a.example", "1"): 1502.0, ("ssp-b.example", "2"): 1.0, ("c.example", "9"): 1.0}
    assert read_usage(text) == want


def test_a_diff_names_what_changed() -> None:
    d = diff(parse_ads_txt(f"{A}\nb.example, 1, DIRECT"), parse_ads_txt(f"{A}, {T}\n\nc.example, 2, RESELLER"))
    assert [(c.domain, c.account_id, c.before, c.after, c.line) for c in d.cert_changed] == [
        ("ssp-a.example", "100", None, T, 1)
    ]
    assert [(c.domain, c.account_id, c.after, c.line) for c in d.added] == [("c.example", "2", "RESELLER", 3)]
    assert [(c.domain, c.account_id, c.before) for c in d.removed] == [("b.example", "1", "DIRECT")]
    assert d.verdict == "Changed: 1 added, 1 removed, 1 cert ID changed."
    d = diff(parse_ads_txt(A), parse_ads_txt("ssp-a.example, 100, RESELLER"))
    changed = d.relationship_changed[0]
    assert (changed.domain, changed.account_id, changed.before, changed.after) == (
        "ssp-a.example",
        "100",
        "DIRECT",
        "RESELLER",
    )


def test_sellers_files_are_kept_for_seven_days(web: Web, tmp_path: Path) -> None:
    def verified(sid: str) -> bool:
        routes = answers(Case(f"ssp-k.example, {sid}, DIRECT"))
        rows = [{"seller_id": sid, "seller_type": "PUBLISHER"}]
        routes["https://ssp-k.example/sellers.json"] = (200, "application/json", json.dumps({"sellers": rows}))
        return check(SITE, ctx=web(routes, cache_dir=tmp_path)).line_checks[0].status == "ok"

    assert verified("1") and not verified("2")  # the second run reads the saved copy
    (saved,) = (tmp_path / "sellers").iterdir()
    day = 24 * 3600
    now = saved.stat().st_mtime
    os.utime(saved, (now - 7 * day + 60, now - 7 * day + 60))
    assert not verified("2")
    os.utime(saved, (now - 7 * day - 60, now - 7 * day - 60))
    assert verified("2")


def test_line_numbers_in_file_rules() -> None:
    text = f"\n{A}\n{A}\nssp-a.example, 100, RESELLER\nplaceholder.example.com, placeholder, DIRECT"
    found = {f.code: f.line for f in validate(parse_ads_txt(text))}
    assert found["duplicate-line"] == 3 and found["conflicting-relationship"] == 4
    assert found["placeholder-with-records"] == 5
