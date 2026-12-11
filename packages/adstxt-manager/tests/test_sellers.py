import json
import os
from pathlib import Path

from adstxt_manager.fetch import Fetcher
from adstxt_manager.sellers import KNOWN_LOCATIONS, Sellers, parse_sellers_json, tag_id
from tests.conftest import make_client

SJ = json.dumps(
    {
        "version": "1.0",
        "contact_email": "ops@ssp.example",
        "identifiers": [{"name": "TAG-ID", "value": "a1b2c3d4e5f60718"}],
        "sellers": [
            {"seller_id": "1", "seller_type": "PUBLISHER", "name": "Acme", "domain": "Acme.example"},
            {"seller_id": 2, "seller_type": "intermediary", "name": "Northwind", "domain": "northwind.example"},
            {"seller_id": "3", "seller_type": "BOTH", "is_confidential": 1},
            {"seller_id": "", "seller_type": "PUBLISHER"},
            "junk",
            {"seller_id": "1", "seller_type": "INTERMEDIARY", "name": "dup"},
        ],
    }
)


def test_parse_sellers_json() -> None:
    info, index = parse_sellers_json("ssp.example", "https://ssp.example/sellers.json", SJ)
    assert info.status == "ok"
    assert info.sellers == 3
    assert index["1"].seller_type == "PUBLISHER"
    assert index["1"].name == "Acme"  # first entry wins over the duplicate
    assert index["1"].domain == "acme.example"
    assert index["2"].seller_type == "INTERMEDIARY"
    assert index["3"].is_confidential
    assert tag_id(info) == "a1b2c3d4e5f60718"
    assert info.contact_email == "ops@ssp.example"


def test_parse_invalid() -> None:
    assert parse_sellers_json("x", "u", "not json")[0].status == "invalid"
    assert parse_sellers_json("x", "u", "[]")[0].status == "invalid"
    assert parse_sellers_json("x", "u", '{"sellers": {}}')[0].status == "invalid"
    info, _ = parse_sellers_json("x", "u", '{"sellers": []}')
    assert tag_id(info) is None


def sellers(routes: dict, **kw: object) -> Sellers:  # type: ignore[type-arg]
    return Sellers(Fetcher(make_client(routes), clock=lambda: 0.0), **kw)  # type: ignore[arg-type]


def test_get_statuses() -> None:
    s = sellers(
        {
            "https://ssp.example/sellers.json": (200, "application/json", SJ),
            "https://gone.example/sellers.json": None,
            "https://err.example/sellers.json": (500, "text/plain", "boom"),
        }
    )
    assert s.get("SSP.example")[0].status == "ok"
    assert s.seller("ssp.example", "2") is not None
    assert s.seller("ssp.example", "999") is None
    assert s.get("nothere.example")[0].status == "missing"
    assert s.get("gone.example")[0].status == "unreachable"
    err = s.get("err.example")[0]
    assert err.status == "missing" and "500" in (err.error or "")
    assert [i.exchange for i in s.infos()] == ["err.example", "gone.example", "nothere.example", "ssp.example"]


def test_known_location_and_override() -> None:
    assert KNOWN_LOCATIONS["google.com"].startswith("https://realtimebidding.google.com")
    s = sellers(
        {"https://x.example/s.json": (200, "application/json", SJ)},
        overrides={"SSP.example": "https://x.example/s.json"},
    )
    assert s.url_for("ssp.example") == "https://x.example/s.json"
    assert s.get("ssp.example")[0].status == "ok"


def test_disk_cache(tmp_path: Path) -> None:
    calls = {"n": 0}

    def count(request):  # type: ignore[no-untyped-def]
        import httpx

        calls["n"] += 1
        return httpx.Response(200, text=SJ, headers={"content-type": "application/json"})

    routes = {"https://ssp.example/sellers.json": count}
    sellers(routes, cache_dir=tmp_path).get("ssp.example")
    info, index = sellers(routes, cache_dir=tmp_path).get("ssp.example")
    assert calls["n"] == 1
    assert info.status == "ok" and "2" in index
    # Expired cache refetches.
    for f in (tmp_path / "sellers").iterdir():
        os.utime(f, (0, 0))
    sellers(routes, cache_dir=tmp_path).get("ssp.example")
    assert calls["n"] == 2
    # Corrupt cache refetches instead of crashing.
    for f in (tmp_path / "sellers").iterdir():
        f.write_text("{bad", encoding="utf-8")
    assert sellers(routes, cache_dir=tmp_path).get("ssp.example")[0].status == "ok"
    assert calls["n"] == 3


def test_second_redirect_on_the_same_third_party_is_read_and_noted() -> None:
    s = sellers(
        {
            "https://old.example/sellers.json": (301, "https://www.new.example/sellers.json"),
            "https://www.new.example/sellers.json": (301, "https://new.example/sellers.json"),
            "https://new.example/sellers.json": (200, "application/json", SJ),
        }
    )
    info, index = s.get("old.example")
    assert info.status == "ok" and "1" in index
    assert "Followed anyway" in (info.note or "")


def test_refused_client_is_not_reported_as_plainly_missing() -> None:
    s = sellers({"https://blocked.example/sellers.json": (403, "text/html", "no")})
    info, _ = s.get("blocked.example")
    assert info.status == "missing"
    assert "refused this tool" in (info.error or "")
