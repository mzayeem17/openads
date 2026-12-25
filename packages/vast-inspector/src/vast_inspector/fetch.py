"""HTTP fetching with per-request timing, a size cap and scheme checks."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin

import httpx

from vast_inspector import __version__
from vast_inspector.netguard import REFUSED, Resolver, blocked_reason, peer_blocked, system_resolver

MAX_BYTES = 2_000_000
MAX_REDIRECTS = 5
MAX_SECONDS = 30.0  # for one response, however slowly it arrives
DEFAULT_TIMEOUT = 5.0
DEFAULT_UA = f"vast-inspector/{__version__} (+https://github.com/mzayeem17/openads-core-v1/tree/main/packages/vast-inspector)"


@dataclass
class FetchResult:
    url: str
    status: int | None
    ms: float
    body: bytes
    error: str | None = None
    timed_out: bool = False
    content_type: str | None = None


class Fetcher:
    """GETs URLs the way a player would. Inject `client` (e.g. a MockTransport) to test."""

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        max_bytes: int = MAX_BYTES,
        headers: dict[str, str] | None = None,
        clock: Callable[[], float] = time.perf_counter,
        allow_private: bool = False,
        max_seconds: float = MAX_SECONDS,
        resolve: Resolver | None = None,
    ) -> None:
        self._own = client is None
        # Redirects are followed here, one hop at a time, so that each hop passes the network guard.
        self.client = client or httpx.Client(follow_redirects=False)
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.headers = {"User-Agent": DEFAULT_UA, "Accept": "application/xml, text/xml, */*"}
        self.headers.update(headers or {})
        self.clock = clock
        self.allow_private = allow_private
        self.max_seconds = max_seconds
        # Host names are looked up only on the real network: an injected client serves made-up names.
        self._resolve = resolve or (system_resolver if self._own else None)

    def close(self) -> None:
        if self._own:
            self.client.close()

    def get(self, url: str) -> FetchResult:
        url = url.strip()
        if url.startswith("//"):
            url = "https:" + url
        start = self.clock()
        began = time.monotonic()
        current = url
        try:
            for _ in range(MAX_REDIRECTS + 1):
                if not current.lower().startswith(("http://", "https://")):
                    return FetchResult(url, None, self._ms(start), b"", error="Only http(s) URLs can be fetched.")
                if not self.allow_private:
                    why = blocked_reason(current, resolve=self._resolve)
                    if why:
                        return FetchResult(url, None, self._ms(start), b"", error=REFUSED.format(why=why))
                with self.client.stream("GET", current, headers=self.headers, timeout=self.timeout) as resp:
                    if not self.allow_private:
                        why = peer_blocked(resp)
                        if why:
                            return FetchResult(url, None, self._ms(start), b"", error=REFUSED.format(why=why))
                    if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                        current = urljoin(current, resp.headers["location"])
                        continue
                    chunks: list[bytes] = []
                    size = 0
                    for chunk in resp.iter_bytes():
                        size += len(chunk)
                        if size > self.max_bytes:
                            return FetchResult(
                                url,
                                resp.status_code,
                                self._ms(start),
                                b"",
                                error=f"Response larger than {self.max_bytes:,} bytes; stopped reading.",
                            )
                        if time.monotonic() - began > self.max_seconds:
                            return FetchResult(
                                url,
                                resp.status_code,
                                self._ms(start),
                                b"",
                                error=f"Still sending after {self.max_seconds:g} s; stopped reading.",
                                timed_out=True,
                            )
                        chunks.append(chunk)
                    return FetchResult(
                        url,
                        resp.status_code,
                        self._ms(start),
                        b"".join(chunks),
                        content_type=resp.headers.get("content-type"),
                    )
            return FetchResult(url, None, self._ms(start), b"", error=f"More than {MAX_REDIRECTS} redirects.")
        except httpx.TimeoutException:
            return FetchResult(url, None, self._ms(start), b"", error="Timed out.", timed_out=True)
        except httpx.HTTPError as exc:
            return FetchResult(url, None, self._ms(start), b"", error=f"{type(exc).__name__}: {exc}")

    def _ms(self, start: float) -> float:
        return round((self.clock() - start) * 1000, 1)
