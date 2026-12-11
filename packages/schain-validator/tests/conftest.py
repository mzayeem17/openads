"""Shared helpers: an in-memory web so no test touches the network."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest

from schain_validator.walk import Context

TEXT = "text/plain; charset=utf-8"
JSON = "application/json"

# url -> None (cannot connect) | (status, content-type, body)
Route = None | tuple[int, str, str]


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
        status, ctype, body = r
        return httpx.Response(status, text=body, headers={"content-type": ctype})

    return httpx.Client(transport=httpx.MockTransport(handler))


def sellers_file(*sellers: dict[str, Any], **top: Any) -> tuple[int, str, str]:
    return (200, JSON, json.dumps({"version": "1.0", "contact_email": "a@b.example", "sellers": list(sellers), **top}))


def seller(
    seller_id: str, seller_type: str, name: str | None = "Acme Media", domain: str | None = "acme.example", **kw: Any
) -> dict[str, Any]:
    out: dict[str, Any] = {"seller_id": seller_id, "seller_type": seller_type, **kw}
    if name:
        out["name"] = name
    if domain:
        out["domain"] = domain
    return out


def chain(*nodes: tuple[str, str], complete: int = 1, **kw: Any) -> dict[str, Any]:
    return {"ver": "1.0", "complete": complete, "nodes": [{"asi": a, "sid": s, "hp": 1} for a, s in nodes], **kw}


@pytest.fixture
def web() -> Iterator[Callable[..., Context]]:
    """`web(routes)` returns a Context whose fetcher only sees `routes`."""
    made: list[Context] = []

    def factory(routes: dict[str, Route], **kw: Any) -> Context:
        ctx = Context.create(client=make_client(routes), clock=lambda: 0.0, **kw)
        made.append(ctx)
        return ctx

    yield factory
    for c in made:
        c.close()
        c.fetcher.client.close()


def codes(findings: list[Any]) -> set[str]:
    return {f.code for f in findings}
