"""Shared helpers: synthetic XML builders and an in-memory HTTP world (no network)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path

import httpx
import pytest

from vast_inspector.demo import GOOD_MEDIA, DemoClock, _inline, _media, _vast, _wrapper
from vast_inspector.models import Finding

FIXTURES = Path(__file__).parent / "fixtures"

__all__ = ["GOOD_MEDIA", "_inline", "_media", "_vast", "_wrapper"]

# url → (status, body) | (status, body, latency_ms) | Exception
Route = tuple[int, str] | tuple[int, str, float] | Exception


def world(routes: dict[str, Route]) -> tuple[httpx.Client, Callable[[], float]]:
    """An httpx client answering from `routes` (matched on the URL without query) and a fake clock."""
    clock = DemoClock()
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen.append(url)
        key = url if url in routes else url.split("?", 1)[0]
        route = routes.get(key)
        if route is None:
            return httpx.Response(404, text="not found")
        if isinstance(route, Exception):
            raise route
        status, body, *rest = route
        clock.now += (rest[0] if rest else 50.0) / 1000.0
        return httpx.Response(status, text=body, headers={"content-type": "application/xml"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    client.seen = seen  # type: ignore[attr-defined]
    return client, clock


def codes(findings: Iterable[Finding]) -> set[str]:
    return {f.code for f in findings}


def by_code(findings: Iterable[Finding], code: str) -> Finding:
    return next(f for f in findings if f.code == code)


def inline_vast(version: str = "4.3", **kw: object) -> str:
    kw.setdefault("media", GOOD_MEDIA)
    return _vast(version, _inline(version, **kw))  # type: ignore[arg-type]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
