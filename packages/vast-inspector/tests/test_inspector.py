"""End to end: every demo scenario, input routing, verdicts and options."""

from pathlib import Path

import pytest
from conftest import FIXTURES, _wrapper, by_code, codes, inline_vast, world

from vast_inspector import inspect_tag, inspect_xml
from vast_inspector.demo import SCENARIOS
from vast_inspector.models import Inspection


def ins(tag: str, **kw: object) -> Inspection:
    return inspect_tag(tag, **kw)  # type: ignore[arg-type]


# scenario → (verdict prefix, ok, codes that must be found)
EXPECTED: dict[str, tuple[str, bool, set[str]]] = {
    "ctv-chain": (
        "Plays, with",
        True,
        {
            "slow-hop",
            "ctv-no-mezzanine",
            "ctv-low-bitrate",
            "ctv-vpaid-ignored",
            "missing-quartiles",
            "insecure-tracker",
            "missing-appbundle",
        },
    ),
    "clean": ("Looks good", True, set()),
    "pod": ("Will likely fail", False, {"pod-too-long", "pod-sequence-gap", "pod-duplicate-creative"}),
    "empty": ("No ad", False, {"no-ad-after-wrapper"}),
    "loop": ("Broken", False, {"wrapper-loop"}),
    "timeout": ("Broken", False, {"timeout"}),
    "broken": ("Broken", False, {"xml-parse"}),
    "dead": ("Broken", False, {"http-error"}),
    "vmap": ("Plays, with", True, {"no-ad-after-wrapper"}),
}


def test_every_scenario_has_an_expectation() -> None:
    assert set(EXPECTED) == set(SCENARIOS)


@pytest.mark.parametrize("name", list(EXPECTED))
def test_demo_scenarios(name: str) -> None:
    prefix, ok, must = EXPECTED[name]
    kw = {"device": "roku"} if name == "ctv-chain" else {}
    if name == "pod":
        kw = {"break_seconds": 60, "max_ads": 2}
    r = ins(f"demo:{name}", **kw)
    assert r.verdict.startswith(prefix), r.verdict
    assert r.ok is ok
    assert must <= codes(r.findings), codes(r.findings) - must
    assert any("Demo mode" in n for n in r.notes)


def test_clean_has_no_warnings() -> None:
    r = ins("demo:clean")
    assert r.count("error") == 0 and r.count("warning") == 0


def test_ctv_chain_shape() -> None:
    r = ins("demo:ctv-chain", device="roku")
    assert len(r.hops) == 3 and [h.depth for h in r.hops] == [0, 1, 2]
    assert r.total_ms == pytest.approx(1950)
    assert "Chain: 3 request(s), 1,950 ms" in r.verdict
    assert r.device == "roku"
    assert r.hops[0].url and "[IFA]" not in r.hops[0].url
    # Findings are sorted: errors, then warnings, then info.
    order = [f.severity for f in r.findings]
    assert order == sorted(order, key=["error", "warning", "info"].index)


def test_vmap_partial_fill_is_a_warning() -> None:
    r = ins("demo:vmap")
    f = by_code(r.findings, "no-ad-after-wrapper")
    assert f.severity == "warning" and "Other ads" in f.message
    assert "VMAP with 3 break(s): " in r.verdict
    assert len(r.ads) == 2


def test_ssai_mode_sends_device_headers() -> None:
    client, clock = world({"https://ssp.northwind.example/v": (200, inline_vast())})
    r = ins(
        "https://ssp.northwind.example/v?ip=[DEVICEIP]&ua=[DEVICEUA]",
        device="firetv",
        ssai=True,
        client=client,
        clock=clock,
    )
    assert any("ssai mode" in n for n in r.notes)
    assert "ctv-no-mezzanine" not in codes(r.findings)


def test_web_tag_without_device_skips_ctv_signal_warnings() -> None:
    client, clock = world({"https://ads.acme.example/v": (200, inline_vast())})
    r = ins("https://ads.acme.example/v?cb=[CACHEBUSTING]&ref=[PAGEURL]", client=client, clock=clock)
    assert not {c for c in codes(r.findings) if c.startswith("missing-")}
    assert "macros-left" in codes(r.findings)


def test_app_signals_turn_ctv_on() -> None:
    client, clock = world({"https://ssp.northwind.example/v": (200, inline_vast())})
    r = ins("https://ssp.northwind.example/v?ifa=[IFA]", client=client, clock=clock)
    assert any("CTV / SSAI checks on" in n for n in r.notes)
    r = ins("https://ssp.northwind.example/v?ifa=[IFA]", client=client, clock=clock, ctv=False)
    assert not any(c.startswith("ctv-") for c in codes(r.findings))


def test_fire_trackers_adds_calls_and_note() -> None:
    client, clock = world({"https://ads.acme.example/v": (200, inline_vast())})
    r = ins("https://ads.acme.example/v", fire=True, client=client, clock=clock)
    assert r.tracker_calls
    assert any("fired for real" in n for n in r.notes)


def test_pasted_xml_and_file() -> None:
    r = ins(inline_vast("4.4"))
    assert r.input == "pasted XML" and r.verdict.startswith("Looks good")
    r = inspect_xml(Path(FIXTURES / "vast44_nonlinear.xml").read_bytes())
    assert r.version == "4.4" and r.ok


def test_pasted_wrapper_is_followed() -> None:
    client, clock = world({"https://ads.acme.example/v": (200, inline_vast())})
    r = ins(
        _wrapper("4.1", "Northwind SSP", "https://ads.acme.example/v", "https://t.example/i"),
        client=client,
        clock=clock,
    )
    assert len(r.hops) == 2 and r.ok


def test_protocol_relative_url() -> None:
    client, clock = world({"https://ads.acme.example/v": (200, inline_vast())})
    assert ins("//ads.acme.example/v", client=client, clock=clock).ok


@pytest.mark.parametrize(
    ("tag", "kw", "msg"),
    [
        ("not a tag", {}, "Paste a VAST/VMAP URL"),
        ("demo:nope", {}, "Unknown demo scenario"),
        ("demo:clean", {"device": "toaster"}, "Unknown device"),
    ],
)
def test_bad_input(tag: str, kw: dict, msg: str) -> None:  # type: ignore[type-arg]
    r = ins(tag, **kw)
    assert not r.ok and msg in r.verdict
    assert r.findings[0].code == "bad-input"


def test_springserve_routing(monkeypatch: pytest.MonkeyPatch) -> None:
    from vast_inspector import springserve

    def fake(tag_id: str) -> dict[str, object]:
        assert tag_id == "1001"
        return {"id": 1001, "name": "Northwind CTV", "vast_url": "https://ssp.northwind.example/v"}

    monkeypatch.setattr(springserve, "demand_tag_url", fake)
    client, clock = world({"https://ssp.northwind.example/v": (200, inline_vast())})
    r = ins("springserve:1001", client=client, clock=clock)
    assert r.ok and any("SpringServe demand tag 1001" in n for n in r.notes)


def test_springserve_without_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SPRINGSERVE_EMAIL", raising=False)
    monkeypatch.delenv("SPRINGSERVE_PASSWORD", raising=False)
    r = ins("ss:1001")
    assert not r.ok and "SPRINGSERVE_EMAIL" in r.verdict


def test_json_round_trip() -> None:
    r = ins("demo:ctv-chain", device="roku")
    again = Inspection.model_validate_json(r.model_dump_json())
    assert again.verdict == r.verdict


def test_internal_hosts_refused_unless_allowed() -> None:
    client, clock = world({"http://127.0.0.1/v": (200, inline_vast())})
    r = ins("http://127.0.0.1/v", client=client, clock=clock)
    assert not r.ok and "Refused" in r.verdict
    assert ins("http://127.0.0.1/v", client=client, clock=clock, allow_private=True).ok
