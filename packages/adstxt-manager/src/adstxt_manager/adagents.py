"""Check `adagents.json`: the file in which a publisher lists the AI agents that may sell its ads.

The format belongs to AdCP, a young standard that still changes, so every result names the version checked.
Rules: https://adcontextprotocol.org/schemas/3.3.7/adagents.json and the "adagents.json Tech Spec" page.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from adstxt_manager.check import Context
from adstxt_manager.domains import hostname, is_domain, is_under, root_domain
from adstxt_manager.fetch import BLOCKED_STATUSES, Result
from adstxt_manager.localfiles import looks_like_path, refusal
from adstxt_manager.models import SEVERITY_ORDER, Finding, Severity

SPEC = "AdCP 3.3.7"
WELL_KNOWN = "/.well-known/adagents.json"
FILE_MAX, POINTED_MAX = 5_000_000, 20_000_000
MAX_HOPS = 3
SHOWN = 100  # agents listed in the answer

PROPERTY_TYPES = {
    "website", "mobile_app", "ctv_app", "desktop_app", "dooh", "podcast", "radio", "linear_tv", "streaming_audio",
    "ai_assistant",
}  # fmt: skip
IDENTIFIER_TYPES = {
    "domain", "subdomain", "network_id", "ios_bundle", "android_package", "apple_app_store_id", "google_play_id",
    "roku_store_id", "fire_tv_asin", "samsung_app_id", "apple_tv_bundle", "bundle_id", "venue_id", "screen_id",
    "openooh_venue_type", "rss_url", "apple_podcast_id", "spotify_collection_id", "podcast_guid", "station_id",
    "facility_id",
}  # fmt: skip
# authorization_type → the field that must carry its scope
SCOPES = {
    "property_ids": "property_ids",
    "property_tags": "property_tags",
    "inline_properties": "properties",
    "publisher_properties": "publisher_properties",
    "signal_ids": "signal_ids",
    "signal_tags": "signal_tags",
}
CATALOGS = ("formats", "properties", "placements", "collections", "signals")
DELEGATIONS = ("direct", "delegated", "ad_network")
_ID = re.compile(r"[a-z0-9_]+")
_COUNTRY = re.compile(r"[A-Z]{2}")
_DOMAIN = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*")


def _items(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _dicts(value: Any) -> Iterator[tuple[int, dict[str, Any]]]:
    return ((i, x) for i, x in enumerate(_items(value)) if isinstance(x, dict))


def _texts(value: Any) -> list[str]:
    return [x for x in _items(value) if isinstance(x, str)]


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _when(value: Any) -> datetime | None:
    """An RFC 3339 date-time; None when it is anything else, such as a date without a time or zone."""
    try:
        d = datetime.fromisoformat(value) if isinstance(value, str) and "T" in value.upper() else None
    except ValueError:
        return None
    return d if d and d.tzinfo else None


def _origin(url: str) -> str:
    """'https://Agent.example:443/mcp' → 'https://agent.example'; '' when it is not a web address."""
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        return ""
    if u.scheme.lower() not in ("http", "https") or not u.hostname:
        return ""
    standard = {"http": 80, "https": 443}[u.scheme.lower()]
    return f"{u.scheme.lower()}://{u.hostname}" + (f":{port}" if port and port != standard else "")


class _Check:
    def __init__(self, data: dict[str, Any], now: datetime) -> None:
        self.data, self.now = data, now
        self.findings: list[Finding] = []
        self.agents: list[dict[str, Any]] = []
        self.sold: list[tuple[int, dict[str, Any], set[int]]] = []  # agent, its entry, its properties by position

    def add(self, severity: Severity, code: str, where: str | None, message: str, fix: str | None = None,
            assumption: bool = False) -> None:  # fmt: skip
        self.findings.append(
            Finding(severity=severity, code=code, message=message, where=where, fix=fix, assumption=assumption)
        )

    def run(self) -> None:
        d = self.data
        if "authorized_agents" not in d:
            return self.add(
                "error",
                "no-agents-list",
                None,
                "The required list authorized_agents is missing, so buyers cannot use this file.",
                "Add it, or [] when no agent may sell yet.",
            )
        if not isinstance(d["authorized_agents"], list):
            return self.add("error", "no-agents-list", "authorized_agents", "authorized_agents must be a list.")
        if not d["authorized_agents"]:
            if any(_items(d.get(k)) for k in CATALOGS):
                self.add("info", "no-agents", "authorized_agents", "No agent is authorised. The file only describes "
                         "what exists.")  # fmt: skip
            else:
                self.add("error", "nothing-declared", "authorized_agents", "The file lists no agents, properties, "
                         "placements, collections, formats or signals.")  # fmt: skip
        self.top_level()
        self.properties(d.get("properties"), "properties")
        ids = [p.get("property_id") for _, p in _dicts(d.get("properties")) if _text(p.get("property_id"))]
        for name, n in Counter(ids).items():
            if n > 1:
                self.add("error", "duplicate-property", "properties", f'{n} properties share the ID "{name}", so an '
                         "agent's scope is unclear.")  # fmt: skip
        for i, a in enumerate(d["authorized_agents"]):
            if isinstance(a, dict):
                self.agent(f"authorized_agents[{i}]", i, a)
            else:
                self.add("error", "bad-agent", f"authorized_agents[{i}]", "This entry is not an object.")
        self.duplicates()
        self.exclusives()

    # ---------------------------------------------------------------- the file itself
    def date(self, where: str, holder: dict[str, Any], key: str) -> datetime | None:
        if key not in holder:
            return None
        at = _when(holder[key])
        if at is None:
            self.add("error", "bad-date", f"{where}{key}", f"{holder[key]!r} is not a full date and time.",
                     "Write it like 2026-12-01T00:00:00Z.")  # fmt: skip
        return at

    def top_level(self) -> None:
        d = self.data
        changed = self.date("", d, "last_updated")
        if changed and changed > self.now:
            self.add("warning", "future-date", "last_updated", "last_updated is in the future.")
        if "contact" in d and not (isinstance(d["contact"], dict) and _text(d["contact"].get("name"))):
            self.add("error", "bad-contact", "contact", "contact needs a name.")
        if "superseded_by" in d:
            self.add("warning", "superseded", "superseded_by", f"This file says it was replaced by "
                     f"{d['superseded_by']}. Buyers will read that one instead.")  # fmt: skip
        for i, r in _dicts(d.get("revoked_publisher_domains")):
            where = f"revoked_publisher_domains[{i}]"
            domain = r.get("publisher_domain")
            if not isinstance(domain, str) or not _DOMAIN.fullmatch(domain):
                self.add("error", "bad-revocation", where, "publisher_domain is missing or not a plain domain.")
            elif domain in self.named_publishers():
                self.add("warning", "revoked-still-listed", where, f"{domain} is revoked but still listed. Buyers must "
                         "treat it as not authorised.")  # fmt: skip
            if "revoked_at" not in r:
                self.add("error", "bad-revocation", where, "revoked_at is missing.")
            self.date(f"{where}.", r, "revoked_at")

    def named_publishers(self) -> set[str]:
        out = {p.get("publisher_domain") for _, p in _dicts(self.data.get("properties"))}
        for _, a in _dicts(self.data.get("authorized_agents")):
            out |= {p.get("publisher_domain") for _, p in _dicts(a.get("properties"))}
            for _, s in _dicts(a.get("publisher_properties")):
                out |= {s.get("publisher_domain"), *_texts(s.get("publisher_domains"))}
        return {x for x in out if isinstance(x, str)}

    # ---------------------------------------------------------------- properties
    def properties(self, value: Any, where: str) -> int:
        """Checks each property; returns how many a buyer can use."""
        if value is None:
            return 0
        if not isinstance(value, list) or not value:
            self.add("error", "bad-property", where, f"{where.split('.')[-1]} must be a list with at least one entry.")
            return 0
        return sum(self.property(p, f"{where}[{i}]") for i, p in enumerate(value))

    def property(self, p: Any, where: str) -> bool:
        if not isinstance(p, dict):
            self.add("error", "bad-property", where, "This property is not an object, so buyers skip it.")
            return False
        missing = [k for k in ("property_type", "name") if not _text(p.get(k))]
        if not _items(p.get("identifiers")):
            missing.append("identifiers")
        if missing:
            self.add("error", "bad-property", where, f"Missing {', '.join(missing)}. Buyers skip this property.")
            return False
        if p["property_type"] not in PROPERTY_TYPES:
            self.add(
                "error",
                "unknown-type",
                f"{where}.property_type",
                f'"{p["property_type"]}" is not a property type in this version.',
                f"Use one of: {', '.join(sorted(PROPERTY_TYPES))}.",
            )
        for key, values in (("property_id", [p["property_id"]] if "property_id" in p else []), ("tags", p.get("tags"))):
            for v in _items(values):
                if not isinstance(v, str) or not _ID.fullmatch(v):
                    self.add("error", "bad-id", f"{where}.{key}", f"{v!r} may only use a-z, 0-9 and _.")
        for i, x in enumerate(p["identifiers"]):
            self.identifier(x, f"{where}.identifiers[{i}]")
        return True

    def identifier(self, x: Any, where: str) -> None:
        if not isinstance(x, dict) or not _text(x.get("type")) or not _text(x.get("value")):
            return self.add("error", "bad-identifier", where, "An identifier needs a type and a value.")
        kind, value = x["type"], x["value"]
        if kind not in IDENTIFIER_TYPES:
            return self.add("error", "unknown-type", where, f'"{kind}" is not an identifier type in this version.')
        plain = value[2:] if kind == "domain" and value.startswith("*.") else value
        if kind in ("domain", "subdomain") and (plain != plain.lower() or not is_domain(plain) or plain.endswith(".")):
            self.add("error", "bad-identifier", where, f"{value!r} is not a plain domain, so it matches nothing.",
                     "Write the domain in lower case, without https:// or a path.")  # fmt: skip
        return None

    # ---------------------------------------------------------------- agents
    def agent(self, where: str, i: int, a: dict[str, Any]) -> None:
        url = _text(a.get("url"))
        if not _origin(url):
            self.add(
                "error", "bad-agent-url", f"{where}.url", f"{url!r} is not a web address." if url else "url is missing."
            )
        elif not url.lower().startswith("https://"):
            self.add(
                "warning",
                "agent-not-https",
                f"{where}.url",
                f"{url} does not use HTTPS, and it does not match the same agent's https:// address.",
            )
        elif "#" in url:
            self.add(
                "warning", "agent-url-fragment", f"{where}.url", "The address has a # part, which agents do not use."
            )
        about = a.get("authorized_for")
        if not isinstance(about, str) or not 1 <= len(about) <= 500:
            self.add("error", "bad-description", f"{where}.authorized_for", "authorized_for must be a text of 1 to 500 "
                     "characters.")  # fmt: skip
        covers = self.scope(where, i, a)
        if "delegation_type" in a and a["delegation_type"] not in DELEGATIONS:
            self.add("error", "bad-delegation", f"{where}.delegation_type", f"{a['delegation_type']!r} must be direct, "
                     "delegated or ad_network.")  # fmt: skip
        if "countries" in a and (
            not _items(a["countries"]) or not all(isinstance(c, str) and _COUNTRY.fullmatch(c) for c in a["countries"])
        ):
            self.add("error", "bad-country", f"{where}.countries", "countries must be two-letter codes in capitals, "
                     "such as US and GB. Leave it out for worldwide.")  # fmt: skip
        self.narrowed(where, a)
        status = self.window(where, a)
        shown = {"url": url, "authorized_for": about, "scope": covers, "status": status}
        shown |= {k: a[k] for k in ("delegation_type", "exclusive", "countries", "effective_until") if k in a}
        self.agents.append(shown)

    def window(self, where: str, a: dict[str, Any]) -> str:
        start, end = (self.date(f"{where}.", a, k) for k in ("effective_from", "effective_until"))
        if start and end and start >= end:
            self.add(
                "error",
                "window-backwards",
                where,
                "effective_until is not after effective_from, so this entry is never active.",
            )
            return "never active"
        if end and end <= self.now:
            self.add("warning", "expired", where, f"This authorisation ended on {end.date()}.",
                     "Remove it, or renew effective_until.")  # fmt: skip
            return "expired"
        if start and start > self.now:
            self.add("info", "not-started", where, f"This authorisation starts on {start.date()}.")
            return "not started"
        return "active"

    def scope(self, where: str, i: int, a: dict[str, Any]) -> str:
        kind = a.get("authorization_type")
        if not isinstance(kind, str) or kind not in SCOPES:
            self.add("error", "bad-authorization-type", f"{where}.authorization_type",
                     f"{kind!r} is not a known type." if kind else "authorization_type is missing.",
                     f"Use one of: {', '.join(SCOPES)}.")  # fmt: skip
            return "unknown"
        field = SCOPES[kind]
        at, values = f"{where}.{field}", a.get(field)
        if not isinstance(values, list) or not values:
            self.add("error", "empty-scope", at, f"{kind} needs a non-empty list in {field}, so this agent is "
                     "authorised for nothing.")  # fmt: skip
            return "nothing"
        props = list(_dicts(self.data.get("properties")))
        if kind == "inline_properties":
            return f"{self.properties(values, at)} own properties"
        if kind == "publisher_properties":
            for j, s in enumerate(values):
                self.selector(s, f"{at}[{j}]")
            return f"properties of {len(self.publishers(values))} other publishers"
        if kind == "property_ids":
            self.resolve(
                at, values, {p.get("property_id") for _, p in props if _text(p.get("property_id"))}, "property"
            )
            hit = {n for n, p in props if p.get("property_id") in _texts(values)}
        elif kind == "property_tags":
            self.resolve(at, values, {t for _, p in props for t in _texts(p.get("tags"))}, "tag")
            hit = {n for n, p in props if set(_texts(p.get("tags"))) & set(_texts(values))}
        else:
            signals = [s for _, s in _dicts(self.data.get("signals"))]
            if kind == "signal_ids":
                self.resolve(at, values, {s.get("id") for s in signals if _text(s.get("id"))}, "signal")
            else:
                self.resolve(at, values, {t for s in signals for t in _texts(s.get("tags"))}, "signal tag")
            return f"{len(values)} {kind.replace('_', ' ')}"
        self.sold.append((i, a, hit))
        return f"{len(hit)} of {len(props)} properties"

    def resolve(self, where: str, values: list[Any], known: set[Any], what: str) -> None:
        lost = [v for v in values if not isinstance(v, str) or v not in known]
        if not lost:
            return
        every = len(lost) == len(values)
        names = ", ".join(map(str, lost[:5])) + (", …" if len(lost) > 5 else "")
        self.add("error" if every else "warning", f"unknown-{what.replace(' ', '-')}", where,
                 f"Nothing in this file has the {what} {names}."
                 + (" The agent is authorised for nothing." if every else " That part is ignored."))  # fmt: skip

    def publishers(self, selectors: list[Any]) -> set[str]:
        out: set[str] = set()
        for _, s in _dicts(selectors):
            out |= {x for x in (s.get("publisher_domain"), *_texts(s.get("publisher_domains"))) if isinstance(x, str)}
        return out

    def selector(self, s: Any, where: str) -> None:
        def bad(message: str) -> None:
            self.add("error", "bad-selector", where, message)

        if not isinstance(s, dict):
            return bad("This entry is not an object.")
        kind = s.get("selection_type")
        if kind not in ("all", "by_id", "by_tag"):
            return bad("selection_type must be all, by_id or by_tag.")
        one, many = "publisher_domain" in s, "publisher_domains" in s
        if one and many:
            return bad("Give publisher_domain or publisher_domains, not both. Buyers must reject this entry.")
        if kind == "by_id" and not one:
            return bad("by_id needs a single publisher_domain, because property IDs differ between publishers.")
        if not one and not many:
            return bad("publisher_domain is missing. Buyers must reject this entry.")
        domains = [s["publisher_domain"]] if one else _items(s["publisher_domains"])
        if not domains or not all(isinstance(x, str) and _DOMAIN.fullmatch(x) for x in domains):
            return bad("Publisher domains must be plain domains in lower case.")
        needs = {"by_id": "property_ids", "by_tag": "property_tags"}.get(kind)
        if needs and not _items(s.get(needs)):
            return bad(f"{kind} needs a non-empty {needs}.")
        return None

    def narrowed(self, where: str, a: dict[str, Any]) -> None:
        placements = [p for _, p in _dicts(self.data.get("placements"))]
        for key, known, what in (
            ("placement_ids", {p.get("placement_id") for p in placements}, "placement"),
            ("placement_tags", {t for p in placements for t in _texts(p.get("tags"))}, "placement tag"),
        ):
            if key not in a:
                continue
            if not _items(a[key]):
                self.add("error", "empty-scope", f"{where}.{key}", f"{key} must not be empty. Leave it out instead.")
            else:
                self.resolve(f"{where}.{key}", a[key], known, what)

    # ---------------------------------------------------------------- agents against each other
    def duplicates(self) -> None:
        seen: dict[str, int] = {}
        for i, a in _dicts(self.data.get("authorized_agents")):
            key = json.dumps(
                {k: v for k, v in a.items() if k not in ("authorized_for", "last_updated")}, sort_keys=True
            )
            if key in seen:
                self.add("warning", "duplicate-agent", f"authorized_agents[{i}]", "This repeats "
                         f"authorized_agents[{seen[key]}].")  # fmt: skip
            seen.setdefault(key, i)

    def exclusives(self) -> None:
        """An "exclusive" agent next to another agent for the same property, country and time."""

        def span(a: dict[str, Any]) -> tuple[datetime, datetime]:
            far = (datetime.min.replace(tzinfo=UTC), datetime.max.replace(tzinfo=UTC))
            return _when(a.get("effective_from")) or far[0], _when(a.get("effective_until")) or far[1]

        # shortcut: entries narrowed to placements or collections are skipped, extend when files use them with exclusive
        whole = [x for x in self.sold if not {"placement_ids", "placement_tags", "collections"} & set(x[1])]
        for i, a, mine in whole:
            if a.get("exclusive") is not True:
                continue
            for j, b, theirs in whole:
                if i == j or (b.get("exclusive") is True and j < i) or not mine & theirs:
                    continue
                if _origin(_text(a.get("url"))) == _origin(_text(b.get("url"))):
                    continue
                ca, cb = set(_texts(a.get("countries"))), set(_texts(b.get("countries")))
                (a0, a1), (b0, b1) = span(a), span(b)
                if (ca and cb and not ca & cb) or a0 >= b1 or b0 >= a1 or min(a1, b1) <= self.now:
                    continue
                self.add("warning", "exclusive-conflict", f"authorized_agents[{i}]", "This agent is marked exclusive, "
                         f"but authorized_agents[{j}] may sell the same property.")  # fmt: skip


def _load(raw: str | bytes) -> tuple[dict[str, Any] | None, str]:
    try:
        text = raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw.lstrip("\ufeff")
        data = json.loads(text)
    except UnicodeDecodeError:
        return None, "The file is not UTF-8 text."
    except (ValueError, RecursionError) as e:
        if (raw[:200].decode("latin-1") if isinstance(raw, bytes) else raw[:200]).lstrip().startswith("<"):
            return None, "This is a web page or XML, not JSON."
        return None, f"The file is not valid JSON: {str(e)[:120]}."
    return (data, "") if isinstance(data, dict) else (None, "The file must hold one JSON object.")


def _transport(res: Result, *, pointed: bool) -> list[Finding]:
    """What is wrong with how the file was served; the content is still checked."""
    out: list[Finding] = []
    f, hops = res.fetch, res.fetch.redirects
    home = root_domain(hostname(f.url))
    if hops and pointed:
        out.append(Finding(severity="error", code="pointer-redirects", where=f.url, message="authoritative_location "
                           f"redirects to {hops[-1]}. Buyers refuse any redirect here.",
                           fix="Point it at the final address."))  # fmt: skip
    elif (
        any(not h.lower().startswith("https://") or not is_under(hostname(h), home) for h in hops)
        or len(hops) > MAX_HOPS
    ):
        out.append(
            Finding(
                severity="error",
                code="bad-redirect",
                where=f.url,
                message=f"Redirects to {hops[-1]}. Buyers "
                f"follow at most {MAX_HOPS} redirects, over HTTPS and within {home}.",
                fix="Serve the file on your own domain, or use authoritative_location.",
            )
        )
    kind = (f.content_type or "").split(";")[0].strip().lower()
    if kind != "application/json":
        out.append(Finding(severity="error", code="wrong-content-type", where=f.final_url or f.url, message="Served as "
                           f"{kind or 'no content type'}; buyers expect application/json."))  # fmt: skip
    return out


def _answer(target: str, source: str, findings: list[Finding], agents: list[dict[str, Any]], status: str = "",
            demo: bool = False) -> dict[str, Any]:  # fmt: skip
    findings.sort(key=lambda f: SEVERITY_ORDER[f.severity])
    errors, warnings = (sum(f.severity == s for f in findings) for s in ("error", "warning"))
    status = status or ("invalid" if errors else "valid")
    active = sum(a["status"] == "active" for a in agents)
    if status == "valid":
        verdict = f"Valid adagents.json: {active} active agent(s)"
        verdict += f", {warnings} warning(s). Start here: {findings[0].message}" if warnings else "."
    elif status == "invalid":
        verdict = f"adagents.json has {errors} error(s), {warnings} warning(s). Start here: {findings[0].message}"
    else:
        verdict = findings[0].message
    notes = [f"Checked against {SPEC}. The standard is young and still changes; not every buyer uses it."]
    if demo:
        notes.insert(0, "Demo mode: synthetic files from fictional *.example hosts; no network was used.")
    if len(agents) > SHOWN:
        notes.append(f"Only the first {SHOWN} of {len(agents)} agents are listed; all were checked.")
    return {
        "verdict": verdict,
        "status": status,
        "spec": SPEC,
        "target": target,
        "source": source,
        "agents": agents[:SHOWN],
        "findings": [f.model_dump(exclude_none=True) for f in findings],
        "assumptions": notes,
    }


def check_adagents(target: str, *, ctx: Context | None = None, now: datetime | None = None) -> dict[str, Any]:
    """Check a domain, an https:// address, a local .json file, the JSON text itself, or `demo:<domain>`."""
    t, now = target.strip(), now or datetime.now(UTC)
    if t.startswith("{"):
        return _content("pasted text", "pasted text", t, [], None, now)
    demo = t.lower().startswith("demo:")
    t = t[5:].strip() if demo else t
    web = t.lower().startswith(("https://", "http://"))
    if not demo and not web and (t.lower().endswith(".json") or looks_like_path(t)):
        path = Path(t).expanduser()
        if why := refusal(path, (".json",), max_bytes=FILE_MAX):
            return _stop(target, t, "unreachable", "error", "bad-input", f"Refused to read {why}.")
        return _content(target, path.name, path.read_bytes(), [], None, now)
    if not is_domain(hostname(t)):
        return _stop(
            target,
            t,
            "unreachable",
            "error",
            "bad-input",
            "Give a domain, an https:// address, a .json file or the JSON text.",
        )
    if demo and ctx is not None and not ctx.demo:
        ctx = None  # a demo: target must never reach the network
    own, context = ctx is None, ctx or Context.create(demo=demo)
    try:
        return _remote(target, t if web else f"https://{hostname(t)}{WELL_KNOWN}", context, now)
    finally:
        if own:
            context.close()


def _stop(target: str, source: str, status: str, severity: Severity, code: str, message: str,
          demo: bool = False) -> dict[str, Any]:  # fmt: skip
    return _answer(target, source, [Finding(severity=severity, code=code, message=message)], [], status, demo)


def _remote(target: str, url: str, ctx: Context, now: datetime) -> dict[str, Any]:
    res = ctx.fetcher.get(url, max_bytes=FILE_MAX, accept="application/json")
    code = res.fetch.status
    if code in (404, 410):
        return _stop(
            target,
            url,
            "missing",
            "info",
            "not-found",
            f"No adagents.json at {url}. The file is optional, and its absence does not make an agent unauthorised.",
            ctx.demo,
        )
    if code in BLOCKED_STATUSES:
        return _stop(target, url, "unreachable", "warning", "blocked", f"The server answered {code}, so the file could "
                     "not be checked. Buyers may be blocked too.", ctx.demo)  # fmt: skip
    if not res.ok:
        return _stop(target, url, "unreachable", "error", "fetch-failed", f"Could not read {url}: "
                     f"{res.fetch.error or f'the server answered {code}'}", ctx.demo)  # fmt: skip
    found = _transport(res, pointed=False)
    data, _ = _load(res.body)
    place = (data or {}).get("authoritative_location")
    if not isinstance(place, str) or not place.startswith("https://"):
        return _content(target, res.fetch.final_url or url, res.body, found, hostname(url), now, ctx.demo)

    if data and "authorized_agents" in data:
        found.append(
            Finding(
                severity="warning",
                code="pointer-wins",
                where="authoritative_location",
                message="The file points elsewhere and also lists agents. Buyers ignore this list.",
            )
        )
    res = ctx.fetcher.get(place, max_bytes=POINTED_MAX, accept="application/json")
    if not res.ok:
        found.append(
            Finding(
                severity="error",
                code="pointer-failed",
                where=place,
                message="authoritative_location could "
                f"not be read: {res.fetch.error or f'the server answered {res.fetch.status}'}",
            )
        )
        return _answer(target, place, found, [], demo=ctx.demo)
    found += _transport(res, pointed=True)
    data, _ = _load(res.body)
    if data and "authoritative_location" in data:
        found.append(
            Finding(
                severity="error",
                code="pointer-chain",
                where=place,
                message="The file it points to is also a pointer. Buyers refuse that.",
            )
        )
        return _answer(target, place, found, [], demo=ctx.demo)
    return _content(target, place, res.body, found, hostname(url), now, ctx.demo)


def _content(target: str, source: str, raw: str | bytes, found: list[Finding], site: str | None, now: datetime,
             demo: bool = False) -> dict[str, Any]:  # fmt: skip
    data, why = _load(raw)
    if data is None:
        found.append(Finding(severity="error", code="not-json", message=why))
        return _answer(target, source, found, [], demo=demo)
    if "authoritative_location" in data:
        place = data["authoritative_location"]
        if not isinstance(place, str) or not place.startswith("https://"):
            found.append(Finding(severity="error", code="bad-pointer", where="authoritative_location",
                                 message=f"{place!r} is not an https:// address."))  # fmt: skip
        elif site is None:
            found.append(
                Finding(
                    severity="info",
                    code="pointer",
                    where="authoritative_location",
                    message=f"The agents are listed in {place}. Check that address to see them.",
                )
            )
            return _answer(target, source, found, [], demo=demo)
        if "authorized_agents" not in data:
            return _answer(target, source, found, [], demo=demo)
    c = _Check(data, now)
    c.run()
    named = c.named_publishers() | _own_domains(data)
    if site and named and not any(root_domain(x) == root_domain(site) for x in named):
        c.add("info", "domain-not-listed", "properties", f"No property names {root_domain(site)}, the site that "
              "serves this file.", assumption=True)  # fmt: skip
    return _answer(target, source, found + c.findings, c.agents, demo=demo)


def _own_domains(data: dict[str, Any]) -> set[str]:
    lists = [data.get("properties"), *(a.get("properties") for _, a in _dicts(data.get("authorized_agents")))]
    return {
        x["value"].removeprefix("*.")
        for props in lists
        for _, p in _dicts(props)
        for _, x in _dicts(p.get("identifiers"))
        if x.get("type") in ("domain", "subdomain") and isinstance(x.get("value"), str)
    }
