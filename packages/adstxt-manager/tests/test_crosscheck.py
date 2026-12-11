import json

from adstxt_manager.check import check
from tests.conftest import TEXT, codes

SJ = json.dumps(
    {
        "identifiers": [{"name": "TAG_ID", "value": "aaaabbbbccccdddd"}],
        "sellers": [
            {"seller_id": "1", "seller_type": "PUBLISHER", "name": "Other", "domain": "other.example"},
            {"seller_id": "2", "seller_type": "PUBLISHER", "name": "Mgr", "domain": "manager.example"},
            {"seller_id": "3", "seller_type": "BOTH", "name": "Both", "domain": "both.example"},
            {"seller_id": "4", "seller_type": "PUBLISHER", "name": "Pub", "domain": "www.pub.example"},
        ],
    }
)


def run(web, text: str):  # type: ignore[no-untyped-def]
    ctx = web(
        {
            "https://pub.example/ads.txt": (200, TEXT, text),
            "https://ssp.example/sellers.json": (200, "application/json", SJ),
            "https://bad.example/sellers.json": (200, "application/json", "not json"),
        }
    )
    return check("pub.example", ctx=ctx)


def test_direct_domain_mismatch_and_manager(web) -> None:  # type: ignore[no-untyped-def]
    r = run(web, "ssp.example, 1, DIRECT\nssp.example, 2, DIRECT\nOWNERDOMAIN=pub.example\n")
    lines = [f.line for f in r.findings if f.code == "direct-domain-mismatch"]
    assert lines == [1, 2]
    r = run(web, "ssp.example, 2, DIRECT\nOWNERDOMAIN=pub.example\nMANAGERDOMAIN=manager.example\n")
    assert "direct-domain-mismatch" not in codes(r.findings)


def test_both_matches_either_and_owner_root(web) -> None:  # type: ignore[no-untyped-def]
    r = run(web, "ssp.example, 3, DIRECT\nssp.example, 3, RESELLER\nssp.example, 4, DIRECT\nOWNERDOMAIN=pub.example\n")
    assert all(c.status == "ok" for c in r.line_checks)
    assert not ({"direct-but-intermediary", "reseller-but-publisher", "direct-domain-mismatch"} & codes(r.findings))


def test_cert_id_mismatch_once_per_exchange(web) -> None:  # type: ignore[no-untyped-def]
    r = run(
        web,
        "ssp.example, 4, DIRECT, 1111222233334444\nssp.example, 3, RESELLER, 1111222233334444\nOWNERDOMAIN=pub.example\n",
    )
    assert [f.line for f in r.findings if f.code == "cert-id-mismatch"] == [1]


def test_invalid_sellers_json_is_info(web) -> None:  # type: ignore[no-untyped-def]
    r = run(web, "bad.example, 1, DIRECT\nOWNERDOMAIN=pub.example\n")
    f = next(f for f in r.findings if f.code == "no-sellers-json")
    assert f.severity == "info"
    assert r.line_checks[0].status == "no-sellers-json"
