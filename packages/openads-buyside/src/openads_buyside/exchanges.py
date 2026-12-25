"""Exchange names as DSP reports write them → the domain that exchange uses in ads.txt.

A DSP report gives an exchange's display name; an ads.txt file gives its domain. No vendor list is
built in: pass ``exchange_map`` (name → domain) to a tool, or use a report whose exchange column
already holds domains.
"""

from __future__ import annotations

import re

_DOMAIN = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,23}$")


def is_domain(value: str) -> bool:
    return bool(_DOMAIN.match(value.strip().lower()))


def site_domain(value: str) -> str | None:
    """The host of a site value ("https://www.acme-news.example/page" → "acme-news.example"), or None
    when it is an app (a bundle ID or a numeric store ID), which has no ads.txt on a site."""
    v = value.strip().lower()
    v = re.sub(r"^[a-z]+://", "", v).split("/", 1)[0].split(":", 1)[0]
    v = v.removeprefix("www.")
    app = re.match(r"(com|net|org|io|tv|air|de|uk|jp)\.", v) and v.count(".") >= 2
    country_site = re.match(r"(de|uk|jp|tv)\.", v) and v.endswith(
        (".com", ".net", ".org", ".example")
    )
    if not is_domain(v) or (app and not country_site):
        return None
    return v


def exchange_domain(name: str, extra: dict[str, str] | None = None) -> str | None:
    """The ads.txt domain for an exchange name from the caller's map, or the name itself when it is
    already a domain. None when neither."""
    raw = name.strip().lower()
    if not raw:
        return None
    key = re.sub(r"[^a-z0-9]+", " ", raw).strip()
    for k, v in (extra or {}).items():
        if re.sub(r"[^a-z0-9]+", " ", k.lower()).strip() == key:
            return v.strip().lower()
    if is_domain(raw):
        return raw.removeprefix("www.")
    return None
