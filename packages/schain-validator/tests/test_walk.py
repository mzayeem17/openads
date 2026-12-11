"""The node walk: sellers.json lookups, chain logic and ads.txt agreement."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from schain_validator import check_sellers_json, validate_chain
from schain_validator.demo import SAMPLES, SELLERS_TARGETS
from schain_validator.walk import Context, default_cache_dir

from .conftest import TEXT, chain, codes, seller, sellers_file

Web = Callable[..., Context]

SSP, RES = "ssp.example", "reseller.example"
ROUTES: dict[str, Any] = {
    f"https://{SSP}/sellers.json": sellers_file(
        seller("p1", "PUBLISHER", "Acme Media", "acme.example"),
        seller("p2", "PUBLISHER", "Other Media", "other.example"),
        seller("both1", "BOTH", "Acme Media", "acme.example"),
        seller("i1", "INTERMEDIARY", "Middle Co", "middle.example"),
        seller("mgr", "PUBLISHER", "Sales House", "saleshouse.example"),
    ),
    f"https://{RES}/sellers.json": sellers_file(
        seller("s1", "INTERMEDIARY", "SSP Inc", SSP),
        seller("s2", "BOTH", "SSP Inc", f"www.{SSP}"),
        seller("conf", "INTERMEDIARY", None, None, is_confidential=1),
        seller("pass", "INTERMEDIARY", "SSP Inc", SSP, is_passthrough=1),
        seller("pub", "PUBLISHER", "Other Media", "other.example"),
        seller("else", "INTERMEDIARY", "Someone Else", "else.example"),
        seller("notype", "", "SSP Inc", SSP),
    ),
    "https://acme.example/ads.txt": (
        200,
        TEXT,
        f"OWNERDOMAIN=acme.example\nMANAGERDOMAIN=saleshouse.example\n{SSP}, p1, DIRECT\n{SSP}, both1, RESELLER\n"
        f"{SSP}, mgr, DIRECT\n{RES}, s1, RESELLER\n{RES}, s2, DIRECT\n{RES}, S-Case, RESELLER\n{RES}, conf, DIRECT\n"
        f"{RES}, conf, RESELLER\n{RES}, pass, RESELLER\n",
    ),
    "https://html.example/sellers.json": (200, "text/html", "<html></html>"),
    "https://dead.example/sellers.json": None,
    "https://dev.example/app-ads.txt": (200, TEXT, f"{SSP}, p1, DIRECT\n"),
}


def walk(web: Web, *nodes: tuple[str, str], site: str | None = "acme.example", **kw: Any) -> Any:
    complete = kw.pop("complete", 1)
    return validate_chain(chain(*nodes, complete=complete), site=site, ctx=web(ROUTES), **kw)


# --- the demo world ---------------------------------------------------------------------------------

EXPECTED: dict[str, tuple[bool, set[str]]] = {
    "clean": (True, set()),
    "direct": (True, set()),
    "unknown-seller": (False, {"sid-not-in-sellers-json", "seller-not-authorized"}),
    "missing-hop": (False, {"first-node-not-publisher", "relationship-mismatch"}),
    "unauthorized": (False, {"seller-not-authorized", "node-not-in-ads-txt"}),
    "spliced": (False, {"reseller-node-is-publisher", "seller-not-authorized"}),
    "skipped-hop": (True, {"link-mismatch"}),
    "incomplete": (True, {"incomplete-chain"}),
    "malformed": (False, {"bad-ver", "asi-not-domain", "missing-sid", "hp-not-1"}),
    "ctv": (True, {"confidential-seller", "no-sellers-json", "legacy-location"}),
}


def test_every_demo_sample_is_covered() -> None:
    assert set(EXPECTED) == set(SAMPLES)


@pytest.mark.parametrize("name", list(EXPECTED))
def test_demo_chains_find_the_planted_problems(name: str) -> None:
    ok, expected = EXPECTED[name]
    r = validate_chain(f"demo:{name}")
    assert codes(r.findings) == expected, r.verdict
    assert r.ok is ok
    assert r.notes[0].startswith("Demo mode") and r.diagram and r.serialized


def test_demo_verdicts() -> None:
    clean = validate_chain("demo:clean")
    assert clean.verdict == (
        "Verified: 2 hops, every seller is in its system's sellers.json and the final seller is authorised in the "
        "publisher's ads.txt. Path: Acme Media → brightpath-ssp.example → openlane-exchange.example → buyer."
    )
    assert [(h.seller_type, h.ads_txt, h.status) for h in clean.hops] == [
        ("PUBLISHER", "DIRECT", "ok"),
        ("INTERMEDIARY", "RESELLER", "ok"),
    ]
    assert validate_chain("demo:unauthorized").verdict.startswith(
        "Broken at node 3 (openlane-exchange.example, sid hv-42): Node 3 is the final seller"
    )
    assert validate_chain("demo:unknown-seller").verdict.startswith(
        "Broken at node 2 (openlane-exchange.example, sid bp-999): sid bp-999 is not in"
    )
    assert validate_chain("demo:malformed").verdict.startswith("Invalid chain: `ver` is '1'")
    assert validate_chain("demo:incomplete").verdict.startswith("Incomplete chain (complete=0) with 1 warning(s)")
    ctv = validate_chain("demo:ctv")
    assert ctv.ads_txt_url == "https://contoso-streaming.example/app-ads.txt"
    assert [h.seller for h in ctv.hops] == ["found", "confidential", "unknown"]
    assert "not every seller could be looked up" in ctv.verdict


def test_unknown_demo_and_demo_never_uses_a_live_context(web: Web) -> None:
    with pytest.raises(ValueError, match="Unknown demo chain"):
        validate_chain("demo:nope")
    live = web({})
    assert validate_chain("demo:clean", ctx=live).ok
    assert check_sellers_json("demo:brightpath-ssp.example", ctx=live).ok


# --- sellers.json lookups --------------------------------------------------------------------------


def test_clean_two_hops(web: Web) -> None:
    r = walk(web, (SSP, "p1"), (RES, "s1"))
    assert r.ok and r.findings == [] and r.publisher == "acme.example"
    assert [s.exchange for s in r.sellers] == [RES, SSP]
    assert r.hops[0].role == f"Publisher → {SSP}" and r.hops[1].role == f"{SSP} → {RES}"
    assert r.hops[1].seller_name == "SSP Inc"


def test_sellers_json_problems(web: Web) -> None:
    for asi, status in (("missing.example", "missing"), ("dead.example", "unreachable"), ("html.example", "invalid")):
        r = walk(web, (SSP, "p1"), (asi, "x"), check_ads=False)
        assert codes(r.findings) == {"no-sellers-json"} and r.hops[1].sellers_json == status and r.ok
        assert r.hops[1].status == "warning"


def test_sid_case_hint(web: Web) -> None:
    r = walk(web, (SSP, "P1"), check_ads=False)
    f = next(x for x in r.findings if x.code == "sid-not-in-sellers-json")
    assert f.fix == "The file has 'p1'; seller IDs are case-sensitive." and r.hops[0].seller == "not-found"


def test_confidential_and_passthrough(web: Web) -> None:
    r = walk(web, (SSP, "p1"), (RES, "conf"))
    assert codes(r.findings) == {"confidential-seller"} and r.hops[1].ads_txt == "both"
    r = walk(web, (SSP, "p1"), (RES, "pass"))
    assert codes(r.findings) == {"passthrough-seller"} and r.hops[1].is_passthrough


def test_seller_types_and_links(web: Web) -> None:
    assert codes(walk(web, (SSP, "i1"), check_ads=False).findings) == {"first-node-not-publisher"}
    assert codes(walk(web, (SSP, "both1"), check_ads=False).findings) == set()
    assert codes(walk(web, (SSP, "p1"), (RES, "pub"), check_ads=False).findings) == {"reseller-node-is-publisher"}
    assert codes(walk(web, (SSP, "p1"), (RES, "else"), check_ads=False).findings) == {"link-mismatch"}
    # www.ssp.example and ssp.example are the same company
    assert codes(walk(web, (SSP, "p1"), (RES, "s2"), check_ads=False).findings) == set()
    assert codes(walk(web, (SSP, "p1"), (RES, "notype"), check_ads=False).findings) == set()


def test_incomplete_chain(web: Web) -> None:
    r = walk(web, (RES, "s1"), complete=0, check_ads=False)
    assert codes(r.findings) == {"incomplete-chain"} and r.hops[0].role == f"Unknown upstream → {RES}"
    r = walk(web, (SSP, "p1"), complete=0, check_ads=False)
    assert codes(r.findings) == {"incomplete-chain", "could-be-complete"}
    assert "unknown upstream →" in r.verdict


def test_owner_mismatch_and_manager(web: Web) -> None:
    r = walk(web, (SSP, "p2"), check_ads=False)
    assert codes(r.findings) == {"owner-mismatch"} and r.findings[0].assumption
    assert codes(walk(web, (SSP, "p2"), site=None, check_ads=False).findings) == set()
    # a MANAGERDOMAIN's account is allowed to be node 1
    assert codes(walk(web, (SSP, "mgr")).findings) == set()


def test_inline_name_and_domain(web: Web) -> None:
    def one(**extra: Any) -> set[str]:
        c = chain((SSP, "p1"))
        c["nodes"][0].update(extra)
        return codes(validate_chain(c, ctx=web(ROUTES), check_ads=False).findings)

    assert one(name="acme media", domain="ACME.example") == {"redundant-name-domain"}
    assert one(name="Acme Media") == {"redundant-name-domain"}
    assert one(name="Somebody Else") == {"name-domain-conflict"}
    assert one(domain="other.example") == {"name-domain-conflict"}


# --- ads.txt ---------------------------------------------------------------------------------------


def test_ads_txt_relationships(web: Web) -> None:
    assert codes(walk(web, (SSP, "both1")).findings) == {"relationship-mismatch"}
    r = walk(web, (SSP, "p1"), (RES, "s2"))
    assert codes(r.findings) == {"relationship-mismatch"} and r.hops[1].ads_txt == "DIRECT"
    assert "RESELLER" in (r.findings[0].fix or "")


def test_ads_txt_missing_lines(web: Web) -> None:
    r = walk(web, (SSP, "i1"), (RES, "else"), complete=0)
    by_code = {f.code: f for f in r.findings}
    assert by_code["node-not-in-ads-txt"].node == 1 and by_code["seller-not-authorized"].node == 2
    assert by_code["seller-not-authorized"].fix.endswith(f"{RES}, else, RESELLER")
    assert not r.ok and [h.ads_txt for h in r.hops] == ["not-listed", "not-listed"]
    single = walk(web, (SSP, "p2"), site="acme.example")
    assert next(f for f in single.findings if f.code == "seller-not-authorized").fix.endswith("p2, DIRECT")


def test_ads_txt_case_mismatch(web: Web) -> None:
    r = walk(web, (SSP, "p1"), (RES, "s-case"), sellers=False)
    assert codes(r.findings) == {"sid-case-mismatch"} and r.hops[1].ads_txt == "RESELLER"
    assert "sellers.json lookups were skipped." in r.notes


def test_ads_txt_sources(web: Web, tmp_path: Path) -> None:
    # no ads.txt on the site
    r = walk(web, (SSP, "p1"), site="nofile.example")
    assert codes(r.findings) == {"no-ads-txt", "owner-mismatch"} and r.ads_txt_target == "nofile.example"
    # a local file instead
    f = tmp_path / "ads.txt"
    f.write_text(f"{SSP}, p1, DIRECT\n")
    r = walk(web, (SSP, "p1"), site=None, ads_txt=str(f))
    assert r.ok and r.findings == [] and r.hops[0].ads_txt == "DIRECT"
    # app-ads.txt from the developer URL
    r = walk(web, (SSP, "p1"), site=None, app="https://www.dev.example/support")
    assert r.ads_txt_url == "https://dev.example/app-ads.txt" and r.hops[0].ads_txt == "DIRECT"
    assert (r.ads_txt_status or "").startswith("app-ads.txt")
    r = walk(web, (SSP, "p1"), site=None, app="app:https://dev.example")
    assert r.ads_txt_target == "app:https://dev.example"


def test_ads_txt_target_from_the_bid_request(web: Web) -> None:
    req: dict[str, Any] = {"site": {"domain": "acme.example"}, "source": {"schain": chain((SSP, "p1"))}}
    r = validate_chain(json.dumps(req), ctx=web(ROUTES))
    assert r.ads_txt_target == "acme.example" and r.ok and r.found_at == "source.schain"
    req = {"app": {"bundle": "com.acme.tv"}, "source": {"schain": chain((SSP, "p1"))}}
    r = validate_chain(req, ctx=web(ROUTES))
    assert r.ads_txt_target is None and "com.acme.tv" in r.notes[0] and r.source == "bid request / schain object"
    req = {"app": {"storeurl": "https://store.example/app/1"}, "source": {"schain": chain((SSP, "p1"))}}
    r = validate_chain(req, ctx=web(ROUTES))
    assert r.ads_txt_target == "store:https://store.example/app/1" and "no-ads-txt" in codes(r.findings)
    r = validate_chain(chain((SSP, "p1")), ctx=web(ROUTES))
    assert r.notes == ["ads.txt was not checked: pass the publisher's domain (site=…) to check it."]
    r = validate_chain(chain((SSP, "p1")), ctx=web(ROUTES), check_ads=False, diagram="none")
    assert r.notes == ["ads.txt was not checked."] and r.diagram is None


def test_broken_input_and_long_source(web: Web) -> None:
    r = validate_chain("https://ads.example/tag?w=1", ctx=web(ROUTES))
    assert not r.ok and r.verdict.startswith("Broken: The URL has no schain= parameter") and r.hops == []
    assert r.diagram is None and r.serialized is None
    r = validate_chain(
        "1.0,1!" + "!".join(f"{SSP},p1,1,{'r' * 60}" for _ in range(4)), ctx=web(ROUTES), check_ads=False
    )
    assert len(r.source) == 198 and r.source.endswith("…")


def test_structure_error_with_node_free_verdict(web: Web) -> None:
    c = chain((SSP, "p1"))
    c["ver"] = "9"
    c["complete"] = 5
    r = validate_chain(c, ctx=web(ROUTES), check_ads=False)
    assert r.verdict.startswith("Invalid chain: `ver` is '9'") and "(+1 more error)" in r.verdict


# --- check_sellers_json ----------------------------------------------------------------------------


def test_check_sellers_json_targets(web: Web, tmp_path: Path) -> None:
    ctx = web(ROUTES)
    assert check_sellers_json(SSP, ctx=ctx).verdict == "Valid: 5 sellers, sellers.json 1.0."
    by_url = check_sellers_json(f"https://{RES}/sellers.json", ctx=ctx)
    assert by_url.url == f"https://{RES}/sellers.json" and "missing-seller-type" in by_url.counts
    assert check_sellers_json("missing.example", ctx=ctx).counts == {"no-file": 1}
    dead = check_sellers_json("dead.example", ctx=ctx)
    assert dead.counts == {"fetch-failed": 1} and dead.verdict.startswith("Broken: Could not connect")
    assert check_sellers_json("html.example", ctx=ctx).verdict.startswith("Broken: The file is an HTML page")
    pasted = check_sellers_json('{"version": "1.0", "sellers": []}')
    assert pasted.target == "pasted JSON" and "no-sellers" in pasted.counts
    f = tmp_path / "sellers.json"
    f.write_text(ROUTES[f"https://{SSP}/sellers.json"][2])
    assert check_sellers_json(str(f)).ok
    override = web(ROUTES, sellers_overrides={"alias.example": f"https://{SSP}/sellers.json"})
    assert check_sellers_json("alias.example", ctx=override).sellers == 5


@pytest.mark.parametrize("target", list(SELLERS_TARGETS))
def test_demo_sellers_targets(target: str) -> None:
    r = check_sellers_json(f"demo:{target}")
    assert r.notes[0].startswith("Demo mode")
    assert r.ok is (target == "brightpath-ssp.example")


def test_demo_sloppy_file_finds_every_planted_problem() -> None:
    r = check_sellers_json("demo:sloppy-exchange.example")
    assert set(r.counts) == {
        "bad-contact-email", "bad-content-type", "bad-seller-type", "bad-tag-id", "domain-not-domain",
        "domain-not-root", "flag-not-integer", "missing-domain", "missing-name", "missing-seller-id",
        "missing-seller-type", "seller-id-conflict", "seller-id-not-string", "unknown-field", "version-not-string",
    }  # fmt: skip
    assert r.verdict.startswith("Invalid: 6 error(s) and 8 warning(s) in 10 sellers")


def test_cache_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SCHAIN_CACHE_DIR", str(tmp_path / "c"))
    assert default_cache_dir() == tmp_path / "c"
    monkeypatch.delenv("SCHAIN_CACHE_DIR")
    assert default_cache_dir().name == "schain-validator"
