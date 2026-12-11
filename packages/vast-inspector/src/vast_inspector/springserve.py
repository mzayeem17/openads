"""Resolve a SpringServe demand tag ID to its VAST endpoint URL.

Needs SPRINGSERVE_EMAIL and SPRINGSERVE_PASSWORD (a read-only API user) in the environment or
.env. Two API calls per lookup (login + demand tag), well inside the 240 requests/minute limit.
"""

from __future__ import annotations

import os

import httpx

DEFAULT_BASE_URL = "https://console.springserve.com"


class SpringServeError(RuntimeError):
    pass


def demand_tag_url(
    tag_id: str | int,
    *,
    email: str | None = None,
    password: str | None = None,
    base_url: str | None = None,
    client: httpx.Client | None = None,
) -> dict[str, object]:
    """Return {'id', 'name', 'vast_url', 'format'} for a demand tag."""
    email = email or os.environ.get("SPRINGSERVE_EMAIL", "").strip()
    password = password or os.environ.get("SPRINGSERVE_PASSWORD", "").strip()
    base = (base_url or os.environ.get("SPRINGSERVE_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    if not base.lower().startswith("https://"):
        raise SpringServeError(
            "SPRINGSERVE_BASE_URL must start with https://, so the password is not sent in the clear."
        )
    if not email or not password:
        raise SpringServeError(
            "springserve:<id> needs SPRINGSERVE_EMAIL and SPRINGSERVE_PASSWORD (a read-only API user) "
            "in the environment or .env. Or paste the demand tag's VAST URL instead."
        )
    if not str(tag_id).strip().isdigit():
        raise SpringServeError(f"SpringServe demand tag IDs are numbers, got {tag_id!r}.")
    own = client is None
    http = client or httpx.Client(timeout=15.0)
    try:
        login = http.post(f"{base}/api/v0/auth", json={"email": email, "password": password})
        if login.status_code != 200:
            raise SpringServeError(f"SpringServe login failed (HTTP {login.status_code}).")
        token = str(login.json().get("token", ""))
        resp = http.get(f"{base}/api/v0/demand_tags/{tag_id}", headers={"Authorization": token})
        if resp.status_code == 404:
            raise SpringServeError(f"Demand tag {tag_id} not found in this SpringServe account.")
        if resp.status_code >= 400:
            raise SpringServeError(f"SpringServe returned HTTP {resp.status_code} for demand tag {tag_id}.")
        body = resp.json()
    except httpx.HTTPError as exc:
        raise SpringServeError(f"Could not reach SpringServe: {exc}") from exc
    finally:
        if own:
            http.close()
    url = str(body.get("vast_endpoint_url") or "").strip()
    if not url:
        raise SpringServeError(
            f"Demand tag {tag_id} has no vast_endpoint_url (it may be a direct-connect or RTB tag, "
            "which has no VAST URL to inspect)."
        )
    return {
        "id": body.get("id", tag_id),
        "name": body.get("name"),
        "vast_url": url,
        "format": body.get("format"),
    }
