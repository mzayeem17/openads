"""Known answers for ads.txt files, sellers.json cross-checks, web answers and cleanups.

Expected results were written from the IAB ads.txt 1.1 and sellers.json rules before running the tool. Errors and
warnings must match exactly, with their line, so a missed problem and a false alarm both fail. `HELD_BACK` was first
run after the bugs found by `FIRST` were fixed. scripts/scorecard.py turns the results into the confidence score.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from adstxt_manager.check import Context, check
from adstxt_manager.cleanup import read_usage, suggest_cleanup
from adstxt_manager.diff import diff
from adstxt_manager.parse import parse_ads_txt

T = "0123456789abcdef"  # a TAG-ID
SITE = "contoso-news.example"
SELLERS = {
    "ssp-a.example": [
        ("100", "PUBLISHER", SITE),
        ("200", "INTERMEDIARY", "reseller.example"),
        ("300", "BOTH", SITE),
        ("400", "PUBLISHER", "someone-else.example"),
        ("500", "PUBLISHER", None),
        ("Ab1", "PUBLISHER", SITE),
    ],
    "direct-ssp.example": [("1", "INTERMEDIARY", "reseller.example"), ("2", "PUBLISHER", SITE)],
}
OWNER = f"OWNERDOMAIN={SITE}\n"


@dataclass
class Case:
    """`text` is the file; `expect` lists "code" or "code:line". `routes` replaces the web server's answers."""

    text: str | bytes = ""
    expect: str = ""
    routes: dict[str, object] = field(default_factory=dict)
    app: bool = False
    target: str = SITE
    ctype: str = "text/plain; charset=utf-8"
    cross: bool = False


@dataclass
class Clean:
    before: str
    after: str
    usage: str | None = None


@dataclass
class Diff:
    old: str
    new: str
    expect: str  # what changed, as "added removed relationship cert variables" counts


def x(text: str, expect: str = "") -> Case:
    return Case(OWNER + text, expect, cross=True)


A = "ssp-a.example, 100, DIRECT"
FIRST: dict[str, Case | Clean | Diff] = {
    # clean files
    "clean-direct": Case(A),
    "clean-cert": Case(f"{A}, {T}"),
    "clean-lower-case": Case("SSP-A.example, 100, direct"),
    "clean-spaces-and-tabs": Case("  ssp-a.example ,\t100 ,  DIRECT  "),
    "clean-comment-after": Case(f"{A} # main account"),
    "clean-comment-lines": Case(f"# sellers\n\n{A}\n#end"),
    "clean-crlf": Case(f"{A}\r\nssp-b.example, 7, RESELLER\r\n"),
    "clean-bom": Case(b"\xef\xbb\xbf" + A.encode()),
    "clean-extension": Case(f"{A};note=x"),
    "clean-blank-cert": Case(f"{A},"),
    "clean-variables": Case(f"{OWNER}CONTACT=ads@contoso.example\n{A}"),
    "clean-manager-country": Case(f"MANAGERDOMAIN=house.example, GB\n{A}"),
    "clean-managers-two-countries": Case(f"MANAGERDOMAIN=a.example, GB\nMANAGERDOMAIN=b.example, US\n{A}"),
    "clean-subdomain": Case(f"SUBDOMAIN=sport.{SITE}\n{A}"),
    "clean-partner-domain": Case(f"INVENTORYPARTNERDOMAIN=partner.example\n{A}"),
    "clean-placeholder": Case("placeholder.example.com, placeholder, DIRECT, placeholder"),
    "clean-case-variant-ids": Case("ssp-a.example, Ab, DIRECT\nssp-a.example, ab, DIRECT"),
    "clean-redirect-inside": Case(
        routes={f"https://{SITE}/ads.txt": (301, f"https://www.{SITE}/ads.txt"), f"https://www.{SITE}/ads.txt": A}
    ),
    "clean-redirect-outside-once": Case(
        routes={f"https://{SITE}/ads.txt": (302, "https://house.example/a.txt"), "https://house.example/a.txt": A}
    ),
    "clean-app-ads": Case(A, app=True),
    "clean-sellers-match": x("ssp-a.example, 100, DIRECT\nssp-a.example, 200, RESELLER"),
    "clean-sellers-both": x("ssp-a.example, 300, DIRECT\nssp-a.example, 300, RESELLER", "conflicting-relationship:3"),
    "clean-sellers-no-domain": x("ssp-a.example, 500, DIRECT"),
    "clean-owner-with-www": Case(
        "OWNERDOMAIN=www.someone-else.example\nssp-a.example, 400, DIRECT", "ownerdomain-not-root:1", cross=True
    ),
    "clean-nothing-to-clean": Clean(f"{A}\n", f"{A}\n"),
    # one planted problem
    "typo-relationship": Case("ssp-a.example, 100, DIRCT", "bad-relationship:1 no-valid-records"),
    "typo-second-line": Case(f"{A}\nssp-b.example, 7, RESELER", "bad-relationship:2"),
    "two-fields": Case(f"{A}\nssp-b.example, 7", "too-few-fields:2"),
    "five-fields": Case(f"{A}, {T}, extra", "too-many-fields:1"),
    "url-as-domain": Case(f"{A}\nhttps://ssp-b.example, 7, RESELLER", "domain-is-url:2"),
    "domain-one-word": Case(f"{A}\nsspb, 7, RESELLER", "bad-domain:2"),
    "domain-is-ip": Case(f"{A}\n192.0.2.7, 7, RESELLER", "bad-domain:2"),
    "domain-with-space": Case(f"{A}\nssp b.example, 7, RESELLER", "bad-domain:2"),
    "domain-blank": Case(f"{A}\n, 7, RESELLER", "missing-domain:2"),
    "account-blank": Case(f"{A}\nssp-b.example, , RESELLER", "missing-account-id:2"),
    "account-with-space": Case(f"{A}\nssp-b.example, 7 8, RESELLER", "account-id-whitespace:2"),
    "cert-wrong-length": Case(f"{A}, abc123", "bad-cert-id:1"),
    "semicolon-instead-of-commas": Case(f"{A}\nssp-b.example; 7; RESELLER", "too-few-fields:2"),
    "duplicate": Case(f"{A}\n{A}", "duplicate-line:2"),
    "duplicate-different-case": Case(f"{A}\nSSP-A.EXAMPLE,100,direct", "duplicate-line:2"),
    "both-relationships": Case(f"{A}\nssp-a.example, 100, RESELLER", "conflicting-relationship:2"),
    "placeholder-with-real": Case(
        f"{A}\nplaceholder.example.com, placeholder, DIRECT, placeholder", "placeholder-with-records:2"
    ),
    "owner-is-url": Case(f"OWNERDOMAIN=https://{SITE}/\n{A}", "bad-variable-domain:1"),
    "owner-blank": Case(f"OWNERDOMAIN=\n{A}", "empty-variable:1"),
    "owner-twice": Case(f"{OWNER}OWNERDOMAIN=other.example\n{A}", "multiple-ownerdomain:2"),
    "manager-bad-country": Case(f"MANAGERDOMAIN=house.example, UK\n{A}", "bad-managerdomain-country:1"),
    "manager-twice-global": Case(f"MANAGERDOMAIN=a.example\nMANAGERDOMAIN=b.example\n{A}", "duplicate-managerdomain:2"),
    "subdomain-elsewhere": Case(f"SUBDOMAIN=sport.other.example\n{A}", "subdomain-outside-root:1"),
    "empty-file": Case("", "empty-file"),
    "only-comments": Case("# nothing yet\n", "empty-file"),
    "only-variables": Case(OWNER, "no-records"),
    "latin1": Case(f"# caf\xe9\n{A}".encode("latin-1"), "not-utf8"),
    "html-page": Case("<!DOCTYPE html><html></html>", "html-not-adstxt", ctype="text/html"),
    "html-type": Case(A, "wrong-content-type", ctype="text/html"),
    "404": Case(expect="not-found", routes={}),
    "403": Case(expect="restricted", routes={f"https://{SITE}/ads.txt": (403, "text/plain", "")}),
    "500": Case(expect="http-error", routes={f"https://{SITE}/ads.txt": (500, "text/plain", "")}),
    "two-redirects-outside": Case(
        expect="redirect-not-allowed",
        routes={
            f"https://{SITE}/ads.txt": (301, "https://b.example/"),
            "https://b.example/": (301, "https://c.example/"),
        },
    ),
    "http-only": Case(expect="http-only", routes={f"https://{SITE}/ads.txt": None, f"http://{SITE}/ads.txt": A}),
    "sellers-direct-is-intermediary": x("ssp-a.example, 200, DIRECT", "direct-but-intermediary:2"),
    "sellers-reseller-is-publisher": x("ssp-a.example, 100, RESELLER", "reseller-but-publisher:2"),
    "sellers-unknown-id": x("ssp-a.example, 999, DIRECT", "seller-id-not-found:2"),
    "sellers-id-case": x("ssp-a.example, aB1, DIRECT", "seller-id-not-found:2"),
    "sellers-other-owner": x("ssp-a.example, 400, DIRECT", "direct-domain-mismatch:2"),
    "clean-up-duplicate": Clean(f"{A}\n{A}\n", f"{A}\n"),
    "clean-up-typo": Clean("ssp-a.example, 200, RESELER\n", "ssp-a.example, 200, RESELLER\n"),
    "clean-up-relationship": Clean("ssp-a.example, 200, DIRECT # x\n", "ssp-a.example, 200, RESELLER # x\n"),
    "clean-up-relationship-word-in-domain": Clean(
        "direct-ssp.example, 1, direct\n", "direct-ssp.example, 1, RESELLER\n"
    ),
    "clean-up-relationship-extension": Clean("ssp-a.example, 200, DIRECT;k=v\n", "ssp-a.example, 200, RESELLER;k=v\n"),
    "clean-up-unused": Clean(
        "ssp-a.example, 100, DIRECT\nssp-a.example, 200, RESELLER\n", f"{A}\n", "ssp-a.example,100,5000"
    ),
    "diff-order-only": Diff(f"{A}\nssp-b.example, 7, RESELLER", f"ssp-b.example,7,reseller\n{A}", "0 0 0 0 0"),
    "diff-added-and-removed": Diff(A, "ssp-b.example, 7, RESELLER", "1 1 0 0 0"),
    "diff-relationship": Diff(A, "ssp-a.example, 100, RESELLER", "0 0 1 0 0"),
}


HELD_BACK: dict[str, Case | Clean | Diff] = {
    # clean files
    "clean-reseller-only": Case("ssp-a.example, 200, RESELLER"),
    "clean-cr-only": Case(f"{A}\rssp-b.example, 7, RESELLER\r"),
    "clean-blank-lines": Case(f"\n\n\n{A}\n\n\n"),
    "clean-hash-stuck-to-line": Case(f"{A}#note, with, commas"),
    "clean-cert-upper-case": Case(f"{A}, {T.upper()}"),
    "clean-id-with-dashes": Case("ssp-a.example, pub-123_45.x:y, DIRECT"),
    "clean-same-id-two-exchanges": Case("ssp-a.example, 7, DIRECT\nssp-b.example, 7, DIRECT"),
    "clean-variable-lower-case": Case(f"ownerdomain = {SITE}\ncontact = x@y.example\n{A}"),
    "clean-contact-url": Case(f"CONTACT=https://contoso.example/ads?x=1\n{A}"),
    "clean-many-contacts": Case(f"CONTACT=a@b.example\nCONTACT=+1 555 0100\n{A}"),
    "clean-manager-global-and-country": Case(f"MANAGERDOMAIN=a.example\nMANAGERDOMAIN=b.example, FR\n{A}"),
    "clean-unknown-variable": Case(f"COLOUR=blue\n{A}"),
    "clean-owner-co-uk": Case(f"OWNERDOMAIN=contoso.co.uk\n{A}"),
    "clean-punycode": Case("xn--bcher-kva.example, 7, DIRECT"),
    "clean-comment-with-html": Case(f"# <html>\n{A}"),
    "clean-type-upper-case": Case(A, ctype="TEXT/PLAIN"),
    "clean-url-target": Case(A, target=f"https://{SITE}/ads.txt"),
    "clean-www-target": Case(A, target=f"www.{SITE}"),
    "clean-app-subdomain-variable": Case(f"SUBDOMAIN=x.{SITE}\n{A}", app=True),
    "clean-sellers-manager": x("MANAGERDOMAIN=someone-else.example\nssp-a.example, 400, DIRECT"),
    "clean-sellers-numeric-id": x("direct-ssp.example, 2, DIRECT"),
    "clean-cleanup-comments-kept": Clean(f"# top\n\n{A} # keep\n", f"# top\n\n{A} # keep\n"),
    "clean-diff-comment": Diff(A, f"# new\n{A} # x", "0 0 0 0 0"),
    # problems
    "relationship-blank": Case(f"{A}\nssp-b.example, 7, ", "bad-relationship:2"),
    "relationship-both": Case(f"{A}\nssp-b.example, 7, BOTH", "bad-relationship:2"),
    "relationship-and-domain": Case(f"{A}\nhttp://ssp-b.example, 7, RESELL", "bad-relationship:2 domain-is-url:2"),
    "domain-with-path": Case(f"{A}\nssp-b.example/x, 7, RESELLER", "domain-is-url:2"),
    "domain-underscore": Case(f"{A}\nssp_b.example, 7, RESELLER", "bad-domain:2"),
    "domain-with-port": Case(f"{A}\nssp-b.example:443, 7, RESELLER", "bad-domain:2"),
    "domain-is-ipv4-last": Case("ssp-b.example, 7, RESELLER\n10.0.0.1, 7, RESELLER", "bad-domain:2"),
    "domain-trailing-dash": Case(f"{A}\nssp-.example, 7, RESELLER", "bad-domain:2"),
    "one-word-line": Case(f"{A}\nhello", "too-few-fields:2"),
    "spaces-not-commas": Case(f"{A}\nssp-b.example 7 RESELLER", "too-few-fields:2"),
    "colon-variable": Case(f"{A}\nCONTACT: x@y.example", "too-few-fields:2"),
    "cert-not-hex": Case(f"{A}, 0123456789abcdeg", "bad-cert-id:1"),
    "six-fields": Case(f"{A}, {T}, a, b", "too-many-fields:1"),
    "three-the-same": Case(f"{A}\n{A}\n{A}", "duplicate-line:2 duplicate-line:3"),
    "duplicate-with-cert": Case(f"{A}\n{A}, {T}", "duplicate-line:2"),
    "nul-bytes": Case(f"{A}\n\x00\x01", "binary-content:2"),
    "utf16": Case(A.encode("utf-16"), "binary-content:1 no-valid-records not-utf8"),
    "owner-is-subdomain": Case(f"OWNERDOMAIN=ads.{SITE}\n{A}", "ownerdomain-not-root:1"),
    "manager-is-email": Case(f"MANAGERDOMAIN=x@y.example\n{A}", "bad-managerdomain:1"),
    "manager-three-parts": Case(f"MANAGERDOMAIN=a.example, US, GB\n{A}", "bad-managerdomain:1"),
    "manager-twice-same-country": Case(
        f"MANAGERDOMAIN=a.example, us\nMANAGERDOMAIN=b.example, US\n{A}", "duplicate-managerdomain:2"
    ),
    "subdomain-is-the-root": Case(f"SUBDOMAIN={SITE}\n{A}", "subdomain-outside-root:1"),
    "partner-domain-blank": Case(f"INVENTORYPARTNERDOMAIN=\n{A}", "empty-variable:1"),
    "all-lines-bad": Case("a\nb\nc", "no-valid-records too-few-fields:1 too-few-fields:2 too-few-fields:3"),
    "json-body": Case('{"error": "x"}', "no-valid-records too-few-fields:1"),
    "401": Case(expect="restricted", routes={f"https://{SITE}/ads.txt": (401, "text/plain", "")}),
    "410": Case(expect="http-error", routes={f"https://{SITE}/ads.txt": (410, "text/plain", "")}),
    "no-answer": Case(expect="unreachable", routes={f"https://{SITE}/ads.txt": None}),
    "redirect-loop": Case(
        expect="redirect-not-allowed", routes={f"https://{SITE}/ads.txt": (301, f"https://{SITE}/ads.txt")}
    ),
    "app-404": Case(expect="not-found", routes={}, app=True),
    "soft-404-as-text": Case("<html><body>Not found</body></html>", "html-not-adstxt"),
    "not-a-domain": Case(target="hello world", expect="bad-input"),
    "sellers-two-problems": x(
        "ssp-a.example, 200, DIRECT\nssp-a.example, 999, RESELLER", "direct-but-intermediary:2 seller-id-not-found:3"
    ),
    "sellers-host-down": x("dead.example, 1, DIRECT", "exchange-unreachable:2"),
    "clean-up-url": Clean("https://ssp-a.example/, 200, RESELLER\n", "ssp-a.example, 200, RESELLER\n"),
    "clean-up-bad-line": Clean(f"hello\n{A}\n", f"{A}\n"),
    "clean-up-reseller-word-in-domain": Clean(
        "reseller.direct-ssp.example, 2, reseller\n", "reseller.direct-ssp.example, 2, reseller\n"
    ),
    "clean-up-keeps-unused-direct": Clean(f"{A}\n", f"{A}\n", "ssp-b.example,1,1"),
    "clean-up-zero-usage": Clean("ssp-a.example, 200, RESELLER\n", "\n", "ssp-a.example,200,0"),
    "clean-up-placeholder": Clean(f"placeholder.example.com, placeholder, DIRECT, placeholder\n{A}\n", f"{A}\n"),
    "diff-cert": Diff(A, f"{A}, {T}", "0 0 0 1 0"),
    "diff-variables": Diff(f"{OWNER}{A}", f"OWNERDOMAIN=new.example\n{A}", "0 0 0 0 2"),
    "diff-id-case": Diff("ssp-a.example, ab, DIRECT", "ssp-a.example, AB, DIRECT", "1 1 0 0 0"),
}


def answers(case: Case) -> dict[str, object]:
    name = "app-ads.txt" if case.app else "ads.txt"
    routes: dict[str, object] = {f"https://{SITE}/{name}": (200, case.ctype, case.text)} if case.text != "" else {}
    if case.text == "" and not case.routes and case.expect == "empty-file":
        routes[f"https://{SITE}/{name}"] = (200, case.ctype, "")
    for url, r in case.routes.items():
        routes[url] = (200, case.ctype, r) if isinstance(r, str) else r
    for host, rows in SELLERS.items():
        sellers = [{"seller_id": i, "seller_type": t, "name": "N", **({"domain": d} if d else {})} for i, t, d in rows]
        routes[f"https://{host}/sellers.json"] = (200, "application/json", json.dumps({"sellers": sellers}))
    routes["https://dead.example/sellers.json"] = None
    return routes


def run(case: Case | Clean | Diff, web: Callable[..., Context], tmp_path: Path) -> None:
    if isinstance(case, Diff):
        d = diff(parse_ads_txt(case.old), parse_ads_txt(case.new))
        parts = (d.added, d.removed, d.relationship_changed, d.cert_changed, d.variables_added + d.variables_removed)
        assert " ".join(str(len(p)) for p in parts) == case.expect
        assert d.changed == (case.expect != "0 0 0 0 0")
        return
    ctx = web(answers(case if isinstance(case, Case) else Case()))
    if isinstance(case, Clean):
        path = tmp_path / "ads.txt"
        path.write_text(case.before)
        report = check(str(path), ctx=ctx, site=SITE)
        assert report.file is not None
        usage = read_usage(case.usage) if case.usage else None
        got = suggest_cleanup(
            report.file, case.before, line_checks=report.line_checks, sellers=report.sellers, usage=usage
        )
        assert got.cleaned == case.after
        return
    report = check(case.target, ctx=ctx, app=case.app or None, sellers=case.cross)
    found = [f for f in report.findings if f.severity != "info"]
    assert sorted(f"{f.code}:{f.line}" if f.line else f.code for f in found) == sorted(case.expect.split()), found
    assert report.ok == (not any(f.severity == "error" for f in found)), report.verdict


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str, web: Callable[..., Context], tmp_path: Path) -> None:
    run(FIRST[name], web, tmp_path)


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str, web: Callable[..., Context], tmp_path: Path) -> None:
    run(HELD_BACK[name], web, tmp_path)
