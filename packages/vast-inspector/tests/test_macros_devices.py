"""Macro / signal checks and the CTV request emulator."""

from urllib.parse import parse_qs, urlsplit

import pytest

from vast_inspector.devices import DEVICES, DOC_IP, emulate, list_devices
from vast_inspector.macros import IAB_MACROS, check_macros, fill_macros, find_macros, mask

UUID = "6f1c2b9e-4d3a-4f5b-9c8d-1a2b3c4d5e6f"
ROKU_UA = "Roku%2FDVP-14.0%20(14.0.0.4183-46)"
GOOD = f"https://ssp.northwind.example/v?ifa={UUID}&ifa_type=dpid&ip=8.8.8.8&ua={ROKU_UA}&app_bundle=123456&lmt=0"


def mcodes(url: str, platform: str | None = None) -> set[str]:
    findings = check_macros(url, platform)["findings"]
    assert isinstance(findings, list)
    return {f["code"] for f in findings}


def test_iab_macro_list_is_complete() -> None:
    assert len(IAB_MACROS) >= 59
    assert {"IFA", "DEVICEIP", "DEVICEUA", "APPBUNDLE", "CACHEBUSTING", "ERRORCODE"} <= set(IAB_MACROS)


def test_find_macros_all_styles() -> None:
    found = find_macros("a=[IFA]&b={{DEVICE_ID}}&c=%%APP_BUNDLE%%&d=${IP}&e=%5BCACHEBUSTING%5D")
    assert [s for s, _ in found] == ["iab", "curly", "percent", "dollar", "iab-encoded"]


def test_fill_macros_encodes_and_busts_cache() -> None:
    out = fill_macros(
        "https://x.example/v?ua=[DEVICEUA]&cb=[CACHEBUSTING]&id={{device_id}}", {"DEVICEUA": "Roku/DVP 14", "IFA": UUID}
    )
    q = parse_qs(urlsplit(out).query)
    assert (q["ua"] == ["Roku/DVP 14"] and "%20" in out) or "+" in out
    assert q["cb"][0].isdigit()
    assert q["id"] == [UUID], "common alias {{device_id}} maps to IFA"


def test_mask_hides_most_of_the_ifa() -> None:
    assert mask(UUID).startswith(UUID[:4]) and UUID[10:20] not in mask(UUID)


def test_good_request() -> None:
    r = check_macros(GOOD, "roku")
    assert r["findings"] == []
    assert "All key CTV signals look right" in str(r["verdict"])
    assert r["template"] is False


def test_template_reports_macros() -> None:
    r = check_macros(
        "https://ssp.northwind.example/v?ifa=[IFA]&ip=[DEVICEIP]&ua=[DEVICEUA]&bundle=[APPBUNDLE]&lmt=[LIMITADTRACKING]&ifa_type=[IFATYPE]"
    )
    assert r["template"] is True and r["findings"] == []
    assert len(r["macros_left"]) == 6  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ((f"ifa={UUID}", "ifa=1234"), "bad-ifa"),
        ((f"ifa={UUID}", "ifa=00000000-0000-0000-0000-000000000000"), "zero-ifa"),
        (("ifa_type=dpid", "ifa_type=rida"), "legacy-ifa-type"),
        (("ifa_type=dpid", "ifa_type=banana"), "unknown-ifa-type"),
        (("ip=8.8.8.8", "ip=10.0.0.4"), "private-ip"),
        (("ip=8.8.8.8", "ip=203.0.113.5"), "private-ip"),
        (("ip=8.8.8.8", "ip=nope"), "bad-ip"),
        ((ROKU_UA, "Roku/DVP 14"), "unencoded-ua"),
        ((ROKU_UA, "python-requests%2F2.31"), "server-ua"),
        (("app_bundle=123456", "app_bundle=com.contoso.tv"), "bad-bundle"),
        (("lmt=0", "lmt=maybe"), "bad-lmt"),
        (("ip=8.8.8.8", "ip="), "empty-deviceip"),
        (("app_bundle=123456", "app_bundle=null"), "placeholder-appbundle"),
        ((ROKU_UA, "Roku%252FDVP"), "double-encoded"),
        (("&lmt=0", "&lmt=0&x={{MYSTERY_THING}}"), "unknown-macro"),
        (("&lmt=0", ""), "missing-limitadtracking"),
        ((f"ifa={UUID}&", ""), "missing-ifa"),
    ],
)
def test_signal_problems(change: tuple[str, str], code: str) -> None:
    assert code in mcodes(GOOD.replace(*change), "roku")


def test_zero_ifa_is_fine_with_lmt() -> None:
    url = GOOD.replace(f"ifa={UUID}", "ifa=00000000-0000-0000-0000-000000000000").replace("lmt=0", "lmt=1")
    assert "zero-ifa" not in mcodes(url, "roku")


@pytest.mark.parametrize(
    ("platform", "bundle", "ok"),
    [
        ("firetv", "com.contoso.firetv", True),
        ("firetv", "B00CONTOSO", True),
        ("firetv", "contoso", False),
        ("androidtv", "com.contoso.atv", True),
        ("androidtv", "12345", False),
        (None, "weird bundle!", False),
    ],
)
def test_bundle_by_platform(platform: str | None, bundle: str, ok: bool) -> None:
    c = mcodes(GOOD.replace("app_bundle=123456", f"app_bundle={bundle}"), platform)
    assert bool({"bad-bundle", "odd-bundle"} & c) is not ok


def test_not_a_url() -> None:
    r = check_macros("ifa=[IFA]")
    assert "Not a URL" in str(r["verdict"])


# --- device emulator --------------------------------------------------------------------------

TEMPLATE = "https://ssp.northwind.example/v?ifa=[IFA]&ifa_type=[IFATYPE]&ip=[DEVICEIP]&ua=[DEVICEUA]&bundle=[APPBUNDLE]&lmt=[LIMITADTRACKING]&cb=[CACHEBUSTING]"


@pytest.mark.parametrize("device", list(DEVICES))
def test_emulate_fills_every_signal(device: str) -> None:
    req = emulate(TEMPLATE, device)
    assert not find_macros(req.url)
    assert req.headers["User-Agent"] == DEVICES[device].user_agent
    assert mcodes(req.url, DEVICES[device].platform) == {"private-ip"}, "only the documentation IP is flagged"
    q = parse_qs(urlsplit(req.url).query)
    assert q["ip"] == [DOC_IP] and q["ifa_type"] == ["dpid"]
    assert any("documentation address" in a for a in req.assumptions)
    assert any("placeholder" in a for a in req.assumptions)


def test_emulate_ssai_headers_and_options() -> None:
    req = emulate(
        TEMPLATE, "firetv", ssai=True, ifa=UUID, ip="198.51.100.9", bundle="com.contoso.ftv", legacy_ifa_type=True
    )
    assert req.headers["X-Device-IP"] == "198.51.100.9"
    assert req.headers["X-Device-User-Agent"] == DEVICES["firetv"].user_agent
    assert "X-Forwarded-For" not in req.headers
    q = parse_qs(urlsplit(req.url).query)
    assert q["ifa"] == [UUID] and q["bundle"] == ["com.contoso.ftv"]
    assert q["ifa_type"] == [DEVICES["firetv"].legacy_ifa_type]
    assert req.assumptions == []
    s = req.summary()
    assert s["mode"] == "ssai" and UUID not in str(s["values"])


def test_emulate_lmt_sends_zero_ifa() -> None:
    q = parse_qs(urlsplit(emulate(TEMPLATE, "androidtv", lmt=True).url).query)
    assert q["ifa"] == ["00000000-0000-0000-0000-000000000000"] and q["lmt"] == ["1"]


def test_emulate_unknown_device() -> None:
    with pytest.raises(ValueError):
        emulate(TEMPLATE, "toaster")


def test_list_devices() -> None:
    assert {d["key"] for d in list_devices()} == {"roku", "firetv", "androidtv"}
