"""End-to-end checks against the demo world and small hand-built webs."""

from pathlib import Path

import pytest

from adstxt_manager.check import Context, check, default_cache_dir
from adstxt_manager.demo import TARGETS
from tests.conftest import TEXT, codes

SJ = '{"sellers":[{"seller_id":"1","seller_type":"PUBLISHER","domain":"pub.example"}]}'


@pytest.fixture(scope="module")
def demo_ctx():  # type: ignore[no-untyped-def]
    ctx = Context.create(demo=True)
    yield ctx
    ctx.close()


def test_acme_finds_every_planted_problem(demo_ctx: Context) -> None:
    r = check("demo:acme-news.example", ctx=demo_ctx)
    assert not r.ok
    assert r.verdict.startswith("Invalid: 3 error(s), 8 warning(s)")
    assert {
        "domain-is-url",
        "bad-relationship",
        "bad-managerdomain-country",
        "conflicting-relationship",
        "direct-but-intermediary",
        "duplicate-line",
        "direct-domain-mismatch",
        "seller-id-not-found",
        "reseller-but-publisher",
        "exchange-unreachable",
        "bad-cert-id",
        "no-sellers-json",
        "confidential-sellers",
    } <= codes(r.findings)
    assert (r.records, r.direct, r.reseller, r.exchanges) == (12, 5, 7, 5)
    statuses = {c.line: c.status for c in r.line_checks}
    assert statuses[2] == "ok" and statuses[4] == "mismatch" and statuses[9] == "not-found"
    assert statuses[11] == "no-sellers-json" and statuses[15] == "confidential"
    assert r.notes[0].startswith("Demo mode")


def test_northwind_clean(demo_ctx: Context) -> None:
    r = check("demo:northwind-sports.example", ctx=demo_ctx)
    assert r.ok and r.verdict.startswith("Looks good")
    assert all(c.status == "ok" for c in r.line_checks)


@pytest.mark.parametrize(
    ("target", "code"),
    [
        ("demo:fabrikam-blog.example", "html-not-adstxt"),
        ("demo:tailspin-travel.example", "not-found"),
        ("demo:litware.example", "redirect-not-allowed"),
        ("demo:adventure-works.example", "empty-file"),
    ],
)
def test_broken_demo_targets(demo_ctx: Context, target: str, code: str) -> None:
    r = check(target, ctx=demo_ctx)
    assert not r.ok
    assert code in codes(r.findings)


def test_wingtip_placeholder_via_www(demo_ctx: Context) -> None:
    r = check("demo:wingtip-toys.example", ctx=demo_ctx)
    assert r.ok and "placeholder" in r.verdict
    assert any("redirect" in n for n in r.notes)


@pytest.mark.parametrize("target", [t for t in TARGETS if ":" in t])
def test_app_targets(demo_ctx: Context, target: str) -> None:
    r = check(f"demo:{target}", ctx=demo_ctx)
    assert r.ok, r.verdict
    assert r.kind == "app-ads.txt"
    assert "subdomain-in-app-ads" in codes(r.findings)


def test_bundle_form(demo_ctx: Context) -> None:
    r = check("demo:com.contoso.tv=https://www.contoso-streaming.example", ctx=demo_ctx)
    assert r.ok and r.kind == "app-ads.txt"
    assert any("Bundle com.contoso.tv" in n for n in r.notes)


def test_demo_flag_and_own_context() -> None:
    r = check("northwind-sports.example", demo=True)
    assert r.ok


def test_no_sellers(demo_ctx: Context) -> None:
    r = check("demo:acme-news.example", ctx=demo_ctx, sellers=False)
    assert r.line_checks == [] and r.sellers == []
    assert "sellers.json cross-check skipped." in r.notes


def test_bad_input(demo_ctx: Context) -> None:
    assert check("not a domain", ctx=demo_ctx).findings[0].code == "bad-input"
    assert check("app:https://not a host/", ctx=demo_ctx).findings[0].code == "bad-input"


def test_local_file(tmp_path: Path, demo_ctx: Context) -> None:
    f = tmp_path / "app-ads.txt"
    f.write_text("ssp-one.example, 1001, DIRECT\nOWNERDOMAIN=acme-media.example\n", encoding="utf-8")
    r = check(str(f), ctx=demo_ctx)
    assert r.kind == "app-ads.txt" and r.ok
    assert r.line_checks[0].status == "ok"


def test_status_handling(web) -> None:  # type: ignore[no-untyped-def]
    ctx = web(
        {
            "https://r.example/ads.txt": (403, TEXT, "no"),
            "https://e.example/ads.txt": (500, TEXT, "boom"),
            "https://ct.example/ads.txt": (200, "application/octet-stream", "ssp.example, 1, DIRECT\n"),
            "https://dead.example/ads.txt": None,
            "https://h.example/ads.txt": None,
            "http://h.example/ads.txt": (200, TEXT, "ssp.example, 1, DIRECT\nOWNERDOMAIN=h.example\n"),
            "https://d.example/ads.txt": (301, "https://cdn.host.example/d.txt"),
            "https://cdn.host.example/d.txt": (200, TEXT, "ssp.example, 1, DIRECT\nOWNERDOMAIN=d.example\n"),
        },
        cache_dir=None,
    )
    blocked = check("r.example", ctx=ctx, sellers=False)
    assert "restricted" in codes(blocked.findings)
    assert "cannot tell which" in blocked.verdict
    assert "http-error" in codes(check("e.example", ctx=ctx, sellers=False).findings)
    assert "wrong-content-type" in codes(check("ct.example", ctx=ctx, sellers=False).findings)
    assert "unreachable" in codes(check("dead.example", ctx=ctx, sellers=False).findings)
    h = check("h.example", ctx=ctx, sellers=False)
    assert "http-only" in codes(h.findings) and h.ok
    d = check("d.example", ctx=ctx, sellers=False)
    assert "delegated" in codes(d.findings) and d.ok
    assert check("https://d.example/ads.txt", ctx=ctx, sellers=False).ok


def test_subdomain_declared_and_not(web) -> None:  # type: ignore[no-untyped-def]
    root = "ssp.example, 1, DIRECT\nOWNERDOMAIN=pub.example\nSUBDOMAIN=news.pub.example\n"
    ctx = web(
        {
            "https://pub.example/ads.txt": (200, TEXT, root),
            "https://news.pub.example/ads.txt": (200, TEXT, "ssp.example, 1, DIRECT\nOWNERDOMAIN=pub.example\n"),
            "https://ssp.example/sellers.json": (200, "application/json", SJ),
        }
    )
    r = check("news.pub.example", ctx=ctx)
    assert r.url == "https://news.pub.example/ads.txt" and r.ok
    r = check("shop.pub.example", ctx=ctx)
    assert r.url == "https://pub.example/ads.txt"
    assert any("root file applies" in n for n in r.notes)


def test_app_parent_fallback(web) -> None:  # type: ignore[no-untyped-def]
    ctx = web({"https://dev.example/app-ads.txt": (200, TEXT, "ssp.example, 1, DIRECT\n")})
    r = check("app:https://games.dev.example/about", ctx=ctx, sellers=False)
    assert r.url == "https://dev.example/app-ads.txt"
    assert any("parent domain" in n for n in r.notes)
    r = check("dev.example", app=True, ctx=ctx, sellers=False)
    assert r.kind == "app-ads.txt" and r.ok


def test_store_page_errors(web) -> None:  # type: ignore[no-untyped-def]
    ctx = web({"https://store.example/app/1": (200, "text/html", "<html><head></head></html>")})
    r = check("store:https://store.example/app/1", ctx=ctx)
    assert r.findings[0].code == "store-page"
    r = check("store:https://store.example/app/missing", ctx=ctx)
    assert r.findings[0].code == "store-page"


def test_default_cache_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ADSTXT_CACHE_DIR", str(tmp_path))
    assert default_cache_dir() == tmp_path
    monkeypatch.delenv("ADSTXT_CACHE_DIR")
    assert default_cache_dir().name == "adstxt-manager"


def test_demo_target_never_uses_live_context(web) -> None:  # type: ignore[no-untyped-def]
    live = web({})  # would 404 everything
    r = check("demo:northwind-sports.example", ctx=live)
    assert r.ok
