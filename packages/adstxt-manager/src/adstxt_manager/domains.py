"""Domain helpers: public-suffix root domains, RFC 1123 names, app-ads.txt paths."""

from __future__ import annotations

import re
from functools import lru_cache
from urllib.parse import urlsplit

from publicsuffixlist import PublicSuffixList

_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


@lru_cache(maxsize=1)
def _psl() -> PublicSuffixList:
    return PublicSuffixList()


def hostname(target: str) -> str:
    """'https://www.Example.com/x' or 'www.example.com' → 'www.example.com'."""
    t = target.strip()
    if "://" not in t:
        t = "//" + t
    host = urlsplit(t).hostname or ""
    return host.rstrip(".").lower()


def is_domain(name: str) -> bool:
    """RFC 1123 host name with at least two labels. An IP address is not one: no top-level domain is a number."""
    n = name.strip().rstrip(".").lower()
    if not n or len(n) > 253 or "." not in n:
        return False
    labels = n.split(".")
    return not labels[-1].isdigit() and all(_LABEL.match(label) for label in labels)


def root_domain(host: str) -> str:
    """Public suffix + 1 ('news.acme.co.uk' → 'acme.co.uk'). Unknown suffixes are kept whole."""
    h = hostname(host)
    root = _psl().privatesuffix(h)
    return str(root) if root else h


def is_root(host: str) -> bool:
    return root_domain(host) == hostname(host)


def is_under(host: str, root: str) -> bool:
    h, r = hostname(host), hostname(root)
    return h == r or h.endswith("." + r)


def app_ads_hosts(developer_url: str) -> list[str]:
    """IAB app-ads.txt rules: keep at most one subdomain, drop www./m., then fall back to the root.

    Returns the hosts to try in order, e.g. 'https://another.sub.example.co.uk/x' →
    ['sub.example.co.uk', 'example.co.uk'].
    """
    h = hostname(developer_url)
    root = root_domain(h)
    labels = h[: -len(root)].rstrip(".").split(".") if h != root else []
    labels = [x for x in labels if x]
    first = labels[-1] if labels else None
    if first in ("www", "m"):
        first = None
    host = f"{first}.{root}" if first else root
    return [host, root] if host != root else [root]


def app_ads_urls(developer_url: str) -> list[str]:
    return [f"https://{h}/app-ads.txt" for h in app_ads_hosts(developer_url)]
