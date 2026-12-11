"""Shared helpers: an in-memory web so no test touches the network."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from adstxt_manager.check import Context

TEXT = "text/plain; charset=utf-8"
FIXTURES = Path(__file__).parent / "fixtures"

# url -> None (cannot connect) | (status, location) | (status, content-type, body) | callable(request)
Route = None | tuple[int, str] | tuple[int, str, str | bytes] | Callable[[httpx.Request], httpx.Response]


def make_client(routes: dict[str, Route]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url).split("?", 1)[0]
        if url not in routes:
            if url.startswith("http://"):
                raise httpx.ConnectError("no http", request=request)
            return httpx.Response(404, text="not found", headers={"content-type": TEXT})
        r = routes[url]
        if r is None:
            raise httpx.ConnectError("does not resolve", request=request)
        if callable(r):
            return r(request)
        if len(r) == 2:
            return httpx.Response(r[0], headers={"location": r[1]})
        status, ctype, body = r
        content = body.encode() if isinstance(body, str) else body
        return httpx.Response(status, content=content, headers={"content-type": ctype})

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def web() -> Callable[..., Context]:
    """`web(routes)` returns a Context whose fetcher only sees `routes`."""
    made: list[Context] = []

    def factory(routes: dict[str, Route], **kw: object) -> Context:
        ctx = Context.create(client=make_client(routes), clock=lambda: 0.0, **kw)  # type: ignore[arg-type]
        made.append(ctx)
        return ctx

    yield factory  # type: ignore[misc]
    for c in made:
        c.close()
        c.fetcher.client.close()


def codes(findings: list) -> set[str]:  # type: ignore[type-arg]
    return {f.code for f in findings}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never touch the user's real sellers.json cache from tests."""
    monkeypatch.setenv("ADSTXT_CACHE_DIR", str(tmp_path_factory.mktemp("cache")))
