import httpx
import pytest
from conftest import world

from vast_inspector.errors import ERRORS, explain_error
from vast_inspector.fetch import Fetcher
from vast_inspector.springserve import SpringServeError, demand_tag_url

# --- error codes ------------------------------------------------------------------------------


def test_every_spec_family_is_covered() -> None:
    expected = {
        100,
        101,
        102,
        200,
        201,
        202,
        203,
        300,
        301,
        302,
        303,
        400,
        401,
        402,
        403,
        405,
        500,
        501,
        502,
        503,
        600,
        601,
        602,
        603,
        604,
        900,
        901,
    }
    assert expected <= set(ERRORS)
    for code, info in ERRORS.items():
        assert 100 <= code <= 999
        assert info["meaning"] and info["cause"] and info["fix"]


def test_explain_known() -> None:
    r = explain_error(303)
    assert str(r["verdict"]).startswith("VAST error 303")
    assert "wrapper" in str(r["meaning"]).lower()


def test_explain_undefined_in_family() -> None:
    r = explain_error(399)
    assert "not a defined code" in str(r["verdict"])
    assert 301 in r["defined_codes_in_family"]  # type: ignore[operator]


def test_explain_not_vast() -> None:
    assert "not a VAST error code" in str(explain_error(42)["verdict"])
    assert "not a VAST error code" in str(explain_error(1200)["verdict"])


# --- fetcher ----------------------------------------------------------------------------------


def test_fetch_rejects_non_http() -> None:
    r = Fetcher(httpx.Client()).get("file:///etc/passwd")
    assert r.error and r.status is None


def test_fetch_protocol_relative_and_headers() -> None:
    client, clock = world({"https://a.example/v": (200, "<VAST/>")})
    f = Fetcher(client, clock=clock, headers={"X-Device-IP": "198.51.100.1"})
    r = f.get("//a.example/v")
    assert r.status == 200 and r.body == b"<VAST/>"
    assert f.headers["X-Device-IP"] == "198.51.100.1" and "vast-inspector" in f.headers["User-Agent"]


def test_fetch_timeout_flag() -> None:
    client, clock = world({"https://a.example/v": httpx.ConnectTimeout("t")})
    r = Fetcher(client, clock=clock).get("https://a.example/v")
    assert r.timed_out


def test_fetcher_closes_own_client() -> None:
    f = Fetcher()
    f.close()
    assert f.client.is_closed


# --- SpringServe ------------------------------------------------------------------------------

BASE = "https://console.springserve.example"


def ss_client(tag: dict | int, login: int = 200) -> httpx.Client:  # type: ignore[type-arg]
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v0/auth":
            assert req.method == "POST"
            return httpx.Response(login, json={"token": "tok-123"} if login == 200 else {})
        assert req.headers["Authorization"] == "tok-123"
        assert req.method == "GET", "read-only: the client must never write"
        if isinstance(tag, int):
            return httpx.Response(tag, json={})
        return httpx.Response(200, json=tag)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_demand_tag_url() -> None:
    tag = {
        "id": 1001,
        "name": "Northwind CTV",
        "vast_endpoint_url": "https://ssp.northwind.example/vast?id=1001",
        "format": "video",
    }
    r = demand_tag_url(1001, email="qa@acme.example", password="x", base_url=BASE, client=ss_client(tag))
    assert r["vast_url"] == "https://ssp.northwind.example/vast?id=1001"
    assert r["name"] == "Northwind CTV"


@pytest.mark.parametrize(
    ("kw", "msg"),
    [
        ({"tag": 404}, "not found"),
        ({"tag": 500}, "HTTP 500"),
        ({"tag": {"id": 1}, "login": 401}, "login failed"),
        ({"tag": {"id": 1, "vast_endpoint_url": ""}}, "no vast_endpoint_url"),
    ],
)
def test_demand_tag_errors(kw: dict, msg: str) -> None:  # type: ignore[type-arg]
    with pytest.raises(SpringServeError, match=msg):
        demand_tag_url(1, email="qa@acme.example", password="x", base_url=BASE, client=ss_client(**kw))


def test_demand_tag_needs_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SPRINGSERVE_EMAIL", raising=False)
    monkeypatch.delenv("SPRINGSERVE_PASSWORD", raising=False)
    with pytest.raises(SpringServeError, match="SPRINGSERVE_EMAIL"):
        demand_tag_url(1)


def test_demand_tag_id_must_be_numeric() -> None:
    with pytest.raises(SpringServeError, match="numbers"):
        demand_tag_url("abc", email="a@acme.example", password="x")


def test_demand_tag_network_error() -> None:
    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with pytest.raises(SpringServeError, match="Could not reach"):
        demand_tag_url(
            1,
            email="a@acme.example",
            password="x",
            base_url=BASE,
            client=httpx.Client(transport=httpx.MockTransport(boom)),
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8080/v",
        "http://127.0.0.1/v",
        "http://169.254.169.254/latest/meta-data",
        "http://10.1.2.3/v",
        "http://[::1]/v",
        "http://app.localhost/v",
    ],
)
def test_fetch_refuses_internal_hosts(url: str) -> None:
    client, clock = world({})
    r = Fetcher(client, clock=clock).get(url)
    assert r.error and "Refused" in r.error
    assert client.seen == []  # type: ignore[attr-defined]


def test_fetch_allow_private() -> None:
    client, clock = world({"http://127.0.0.1/v": (200, "<VAST/>")})
    assert Fetcher(client, clock=clock, allow_private=True).get("http://127.0.0.1/v").status == 200


def test_springserve_refuses_plain_http_base_url() -> None:
    with pytest.raises(SpringServeError, match="https://"):
        demand_tag_url(1, email="qa@acme.example", password="x", base_url="http://console.springserve.example")
