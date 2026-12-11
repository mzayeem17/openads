"""Shared helpers. Every capture is built in memory from invented apps on .example hosts."""

from __future__ import annotations

import json
from typing import Any

from inapp_ad_debugger import inspect_capture
from inapp_ad_debugger.demo import GAID, _bid_request, _bid_response, _entry, _har
from inapp_ad_debugger.models import Report

TIDE = "https://tidewater-x.example/openrtb2/auction"
OPEN = "https://openlane-x.example/rtb/bid"
MED = "https://northwind-mediation.example/v1/mediate"
APP = "com.acme.puzzle"


def har(*entries: dict[str, Any]) -> bytes:
    return json.dumps(_har(list(entries))).encode()


def bid(
    at: float = 0, url: str = TIDE, *, response: Any = "default", status: int = 200, ms: float = 100, **kw: Any
) -> dict[str, Any]:
    """One OpenRTB bid request; keyword arguments override the healthy defaults."""
    args: dict[str, Any] = {"ifa": GAID, "lmt": 0, "os": "Android", "pub": "tw-5501"}
    bundle = kw.pop("bundle", APP)
    patch = kw.pop("patch", None)
    args.update(kw)
    body = _bid_request(bundle, **args)
    if patch:
        patch(body)
    return _entry(
        at,
        "POST",
        url,
        body=body,
        response=_bid_response(1.0) if response == "default" else response,
        status=status,
        ms=ms,
    )


def run(*entries: dict[str, Any], **kw: Any) -> Report:
    return inspect_capture(har(*entries), **kw)


def codes(report: Report) -> set[str]:
    return {f.code for f in report.findings}
