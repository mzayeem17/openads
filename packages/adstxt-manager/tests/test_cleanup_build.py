import json

from adstxt_manager.build import Partner, build_ads_txt, read_partners
from adstxt_manager.check import Context, check
from adstxt_manager.cleanup import _try_fix, read_usage, suggest_cleanup
from adstxt_manager.demo import ACME_ADS_TXT
from adstxt_manager.parse import parse_ads_txt
from adstxt_manager.validate import validate


def acme_cleanup(usage=None):  # type: ignore[no-untyped-def]
    ctx = Context.create(demo=True)
    r = check("demo:acme-news.example", ctx=ctx)
    ctx.close()
    assert r.file is not None
    return suggest_cleanup(r.file, ACME_ADS_TXT, line_checks=r.line_checks, sellers=r.sellers, usage=usage)


def test_cleanup_demo() -> None:
    c = acme_cleanup()
    by_line = {s.line: (s.action, s.code) for s in c.suggestions}
    assert by_line[4] == ("remove", "conflicting-relationship")
    assert by_line[6] == ("remove", "duplicate-line")
    assert by_line[7] == ("review", "direct-domain-mismatch")
    assert by_line[9] == ("review", "seller-id-not-found")
    assert by_line[10] == ("fix", "relationship-mismatch")
    assert by_line[11] == ("review", "dead-exchange")
    assert by_line[13] == ("fix", "domain-is-url")
    assert by_line[14] == ("fix", "bad-relationship")
    assert by_line[15] == ("fix", "bad-cert-id")
    assert by_line[18] == ("review", "bad-managerdomain-country")
    assert (c.removed, c.fixed, c.review) == (2, 4, 4)
    # The cleaned file parses with no line errors left except the reviewed variable.
    doc = parse_ads_txt(c.cleaned)
    assert {f.code for f in doc.findings if f.severity == "error"} == {"bad-managerdomain-country"}
    assert "duplicate-line" not in {f.code for f in validate(doc, "acme-news.example")}
    assert "usage data" in c.verdict


def test_cleanup_with_usage() -> None:
    usage = read_usage(
        'domain,account_id,impressions\nssp-one.example,1001,"1,200"\nssp-two.example,res-9,0\nx,y,abc\n'
    )
    assert usage[("ssp-one.example", "1001")] == 1200.0
    assert usage[("x", "y")] == 1.0
    c = acme_cleanup(usage)
    codes = {s.code for s in c.suggestions}
    assert {"unused-reseller", "unused-direct"} <= codes
    assert not any(s.line == 2 for s in c.suggestions)  # 1001 has usage


def test_cleanup_nothing() -> None:
    text = "ssp.example, 1, DIRECT\n"
    c = suggest_cleanup(parse_ads_txt(text), text, usage={("ssp.example", "1"): 5})
    assert c.verdict == "Nothing to clean up." and c.cleaned == text


def test_cleanup_placeholder_and_unfixable() -> None:
    text = "placeholder.example.com, placeholder, DIRECT, placeholder\nssp.example, 1, DIRECT\nbroken line\n"
    c = suggest_cleanup(parse_ads_txt(text), text)
    by_line = {s.line: s for s in c.suggestions}
    assert by_line[1].code == "placeholder-with-records" and by_line[1].action == "remove"
    assert by_line[3].action == "remove"
    assert c.cleaned == "ssp.example, 1, DIRECT\n"


def test_try_fix() -> None:
    assert _try_fix("HTTPS://SSP.example/path, 1, resseller # c") == "ssp.example, 1, RESELLER # c"
    assert _try_fix("ssp.example, 1, DIRECT") is None
    assert _try_fix("ssp.example, 1") is None
    assert _try_fix("ssp.example, 1 2, DIRECT") is None
    assert _try_fix("CONTACT=x") is None
    assert _try_fix("ssp.example, 1, MAYBE") is None


def test_read_partners_formats() -> None:
    assert read_partners("") == []
    plain = read_partners("ssp.example, 1, direct, , SSP One\n# c\nssp.example,2\n")
    assert (plain[0].partner, plain[0].cert_id, plain[1].relationship) == ("SSP One", None, "")
    hdr = read_partners("domain,account,type,tag_id,name\nssp.example,1,DIRECT,abc,Partner A\n")
    assert hdr[0] == Partner(
        domain="ssp.example", account_id="1", relationship="DIRECT", cert_id="abc", partner="Partner A"
    )
    js = read_partners(json.dumps([{"domain": "ssp.example", "account_id": "1", "relationship": "RESELLER"}]))
    assert js[0].relationship == "RESELLER"


def test_build_round_trip() -> None:
    partners = read_partners(
        "https://SSP-one.example/, 1001, direct, , SSP One\n"
        "ssp-one.example, 1001, DIRECT\n"
        "ssp-one.example, 1002, RESELLER\n"
        "ssp-one.example, 1002, DIRECT\n"
        "ssp-two.example, pub-77, DIRECT, , SSP Two\n"
        "bad domain, 1, DIRECT\n"
        "ssp-two.example, 9, SOMETIMES\n"
    )
    ctx = Context.create(demo=True)
    b = build_ads_txt(
        partners,
        owner_domain="acme-media.example",
        manager_domains=["northwind-sales.example, gb", "bad.example, XX"],
        contacts=["adops@acme-media.example"],
        subdomains=["news.acme-media.example"],
        inventory_partners=["contoso-streaming.example"],
        sellers=ctx.sellers,
        header="acme-news.example",
    )
    ctx.close()
    codes = [f.code for f in b.findings]
    assert codes.count("bad-partner-row") == 2
    assert "conflicting-relationship" in codes and "bad-managerdomain-country" in codes
    doc = parse_ads_txt(b.text)
    assert not [f for f in doc.findings if f.severity == "error"]
    keys = [(r.domain, r.account_id, r.relationship) for r in doc.records]
    assert keys.count(("ssp-one.example", "1001", "DIRECT")) == 1
    assert ("ssp-one.example", "1002", "RESELLER") not in keys
    assert doc.records[0].cert_id == "a1b2c3d4e5f60718"  # filled from sellers.json TAG-ID
    assert "MANAGERDOMAIN=northwind-sales.example, GB" in b.text
    assert "SUBDOMAIN=news.acme-media.example" in b.text
    assert b.text.startswith("# ads.txt for acme-news.example")
    assert b.lines == 3


def test_build_empty_gives_placeholder_and_app_ads_drops_subdomain() -> None:
    b = build_ads_txt([], kind="app-ads.txt", subdomains=["x.example.com"], owner_domain="www.example.com")
    assert "placeholder.example.com, placeholder, DIRECT, placeholder" in b.text
    assert "SUBDOMAIN" not in b.text
    assert "ownerdomain-not-root" in {f.code for f in b.findings}
    assert b.lines == 0
