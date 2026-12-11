"""sellers.json: fetch once per exchange, cache (default 7 days, per the spec's expiry rule), index by seller_id."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from adstxt_manager.domains import is_domain
from adstxt_manager.fetch import BLOCKED_STATUSES, SELLERS_MAX, Fetcher
from adstxt_manager.models import Seller, SellersInfo

DEFAULT_TTL = 7 * 24 * 3600
SELLER_TYPES = ("PUBLISHER", "INTERMEDIARY", "BOTH")

# Exchanges that publicly document a sellers.json outside https://{domain}/sellers.json.
# Extend with Sellers(overrides={...}) or the CLI's --sellers-url domain=url.
KNOWN_LOCATIONS: dict[str, str] = {
    "google.com": "https://realtimebidding.google.com/sellers.json",
}


class Sellers:
    """Thread-safe sellers.json lookups shared by every file checked in one run."""

    def __init__(
        self,
        fetcher: Fetcher,
        *,
        cache_dir: Path | None = None,
        ttl: float = DEFAULT_TTL,
        overrides: dict[str, str] | None = None,
    ) -> None:
        self.fetcher = fetcher
        self.cache_dir = cache_dir
        self.ttl = ttl
        self.locations = {**KNOWN_LOCATIONS, **{k.lower(): v for k, v in (overrides or {}).items()}}
        self._data: dict[str, tuple[SellersInfo, dict[str, Seller]]] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def url_for(self, exchange: str) -> str:
        return self.locations.get(exchange.lower(), f"https://{exchange.lower()}/sellers.json")

    def get(self, exchange: str) -> tuple[SellersInfo, dict[str, Seller]]:
        ex = exchange.strip().lower()
        if ex not in self.locations and not is_domain(ex):
            # The name comes from a file someone else wrote. Anything that is not a plain host name
            # (a path, a port, "user@host") must not turn into a URL or a cache file name.
            return SellersInfo(
                exchange=exchange, url="", status="invalid", error="Not a domain name; sellers.json not fetched."
            ), {}
        with self._guard:
            lock = self._locks.setdefault(ex, threading.Lock())
        with lock:
            if ex not in self._data:
                self._data[ex] = self._load(ex)
            return self._data[ex]

    def seller(self, exchange: str, seller_id: str) -> Seller | None:
        return self.get(exchange)[1].get(seller_id)

    def infos(self) -> list[SellersInfo]:
        return [v[0] for _, v in sorted(self._data.items())]

    # --- loading -------------------------------------------------------------------------------

    def _cache_file(self, exchange: str) -> Path | None:
        if self.cache_dir is None:
            return None
        digest = hashlib.sha256(self.url_for(exchange).encode()).hexdigest()[:16]
        name = re.sub(r"[^a-z0-9-]+", "_", exchange.lower()).strip("_")[:80] or "exchange"
        return self.cache_dir / "sellers" / f"{name}-{digest}.json"

    def _load(self, exchange: str) -> tuple[SellersInfo, dict[str, Seller]]:
        path = self._cache_file(exchange)
        if path and path.exists() and time.time() - path.stat().st_mtime < self.ttl:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                info = SellersInfo.model_validate(raw["info"])
                return info, {s["seller_id"]: Seller.model_validate(s) for s in raw["sellers"]}
            except (ValueError, KeyError, OSError):
                pass
        info, index = self._fetch(exchange)
        if path and info.status == "ok":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps({"info": info.model_dump(), "sellers": [s.model_dump() for s in index.values()]}),
                encoding="utf-8",
            )
        return info, index

    def _fetch(self, exchange: str) -> tuple[SellersInfo, dict[str, Seller]]:
        url = self.url_for(exchange)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        # Lenient on a second redirect inside the same third-party domain: a buyer still needs the
        # lines checked, and the spec breach is reported in `note`.
        res = self.fetcher.get(url, max_bytes=SELLERS_MAX, accept="application/json, */*", strict_redirects=False)
        if res.fetch.status == 404:
            return SellersInfo(
                exchange=exchange, url=url, status="missing", error="404: no sellers.json", fetched_at=now
            ), {}
        if not res.ok:
            status = "unreachable" if (res.unreachable or res.timed_out or res.fetch.status is None) else "missing"
            err = res.fetch.error or f"HTTP {res.fetch.status}"
            if res.fetch.error is None and res.fetch.status in BLOCKED_STATUSES:
                err += ": the server refused this tool, so the file may exist"
            return SellersInfo(exchange=exchange, url=url, status=status, error=err, fetched_at=now), {}
        info, index = parse_sellers_json(exchange, url, res.body, fetched_at=now)
        info.note = res.redirect_note
        return info, index


def parse_sellers_json(
    exchange: str, url: str, body: bytes | str, fetched_at: str | None = None
) -> tuple[SellersInfo, dict[str, Seller]]:
    try:
        data: Any = json.loads(body)
    except ValueError as exc:
        return SellersInfo(
            exchange=exchange, url=url, status="invalid", error=f"Not JSON: {exc}", fetched_at=fetched_at
        ), {}
    if not isinstance(data, dict) or not isinstance(data.get("sellers"), list):
        return SellersInfo(
            exchange=exchange, url=url, status="invalid", error="No 'sellers' array.", fetched_at=fetched_at
        ), {}
    index: dict[str, Seller] = {}
    for s in data["sellers"]:
        if not isinstance(s, dict) or s.get("seller_id") in (None, ""):
            continue
        sid = str(s["seller_id"]).strip()
        st = str(s.get("seller_type") or "").strip().upper() or None
        index.setdefault(
            sid,
            Seller(
                seller_id=sid,
                seller_type=st,
                name=str(s["name"]) if s.get("name") is not None else None,
                domain=str(s["domain"]).strip().lower() if s.get("domain") else None,
                is_confidential=_flag(s.get("is_confidential")),
                is_passthrough=_flag(s.get("is_passthrough")),
            ),
        )
    idents = [
        {"name": str(i.get("name", "")), "value": str(i.get("value", ""))}
        for i in data.get("identifiers") or []
        if isinstance(i, dict)
    ]
    info = SellersInfo(
        exchange=exchange,
        url=url,
        status="ok",
        version=str(data.get("version")) if data.get("version") else None,
        sellers=len(index),
        identifiers=idents,
        contact_email=str(data["contact_email"]) if data.get("contact_email") else None,
        fetched_at=fetched_at,
    )
    return info, index


def _flag(v: object) -> bool:
    return v in (1, "1", True, "true")


def tag_id(info: SellersInfo) -> str | None:
    """The exchange's TAG-ID from sellers.json `identifiers`, if published."""
    for i in info.identifiers:
        if i["name"].strip().upper().replace("_", "-") in ("TAG-ID", "TAGID") and i["value"]:
            return i["value"].strip()
    return None
