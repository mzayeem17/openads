import json
from pathlib import Path

import pytest

from inapp_ad_debugger import Catalogue, inspect_capture
from inapp_ad_debugger.sdks import BUILT_IN, DEMO, ROLES

from .conftest import bid, har


def test_catalogue_matches_by_host_suffix() -> None:
    cat = Catalogue()
    assert cat.match("tidewater-x.example", "/openrtb2/auction").name == "Tidewater Exchange"  # type: ignore[union-attr]
    assert cat.match("eu.tidewater-x.example", "/x").name == "Tidewater Exchange"  # type: ignore[union-attr]
    assert cat.match("nottidewater-x.example", "/x") is None
    assert cat.match("acme-puzzle.example", "/api") is None
    assert cat.by_name("Northwind Mediation") is not None and cat.by_name("Nobody") is None


def test_built_in_entries_are_well_formed() -> None:
    keys = [(s.name, s.hosts) for s in (*DEMO, *BUILT_IN)]
    assert len(keys) == len(set(keys))
    for sdk in (*DEMO, *BUILT_IN):
        assert sdk.role in ROLES and sdk.hosts and all(h == h.lower().strip(".") for h in sdk.hosts)
    assert all(h.endswith(".example") for s in DEMO for h in s.hosts)


def test_extend_with_a_file(tmp_path: Path) -> None:
    f = tmp_path / "extra.json"
    f.write_text(
        json.dumps(
            [
                {
                    "name": "Fabrikam Bidder",
                    "role": "exchange",
                    "hosts": ["Fabrikam-RTB.example."],
                    "ad_paths": ["^/auction"],
                    "ads_txt_domain": "Fabrikam.example",
                }
            ]
        )
    )
    cat = Catalogue().extend(f)
    sdk = cat.match("bid.fabrikam-rtb.example", "/auction")
    assert sdk is not None and sdk.name == "Fabrikam Bidder" and sdk.ads_txt_domain == "fabrikam.example"
    assert sdk.is_ad_request("/auction") and not sdk.is_ad_request("/config")
    r = inspect_capture(har(bid(url="https://bid.fabrikam-rtb.example/auction")), catalogue=cat)
    assert r.sdks[0].name == "Fabrikam Bidder"


@pytest.mark.parametrize(
    ("content", "hint"),
    [
        ("{not json", "Could not read"),
        ('{"name": "x"}', "JSON list"),
        ('[{"name": "x"}]', "needs a name"),
        ('[{"name": "x", "hosts": ["x.example"], "role": "spy"}]', "role must be"),
        ('[{"name": "x", "hosts": ["x.example"], "ad_paths": ["("]}]', "bad ad_paths"),
    ],
)
def test_bad_catalogue_files(tmp_path: Path, content: str, hint: str) -> None:
    f = tmp_path / "c.json"
    f.write_text(content)
    with pytest.raises(ValueError, match=hint):
        Catalogue().extend(f)
    with pytest.raises(ValueError, match="Could not read"):
        Catalogue().extend(tmp_path / "missing.json")
