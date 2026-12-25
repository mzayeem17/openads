"""Live SpringServe connector (REST API v0, changelog v1). Read-only.

* Auth: ``POST /api/v0/auth`` → token (2 h); refreshed 5 minutes before expiry or on a 401.
* Limits: 240 requests/min per account, 10/min to reporting, 3/min for domain/app-bundle reports.
  Every call goes through a ``RateLimiter``; report results are cached in SQLite.
* Reports: async with polling every 5 s, pages of 20,000 rows until an empty page.
* Time zone is always sent explicitly (SpringServe defaults to America/New_York).
* Rates are normalised to fractions; ids are mapped to names from the object endpoints.

Writes are deliberately not implemented yet: ``preview_write`` / ``apply_write`` raise.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from openads_core.cache import SPRINGSERVE_LIMITS, RateLimiter, ReportCache
from openads_core.connectors.base import Connector, ConnectorError, UnsupportedError
from openads_core.model import (
    DEMAND_DIMENSIONS,
    ChangeEvent,
    Dimension,
    Entity,
    EntityType,
    MetricRow,
    Money,
    Platform,
    Report,
    ReportQuery,
    sum_rows,
)

from openads_springserve.vocab import (
    DEVICE_IDS,
    DEVICE_NAME_TO_IDS,
    DIM_TO_SS,
    DOMAIN_DATE_RANGES,
    DOMAIN_DIMS,
    FILTER_TO_SS,
    UNIFIED_METRICS,
    as_fractions,
)

DEFAULT_BASE_URL = "https://console.springserve.com"
LIMITS = {**SPRINGSERVE_LIMITS, "springserve:report_domain": (3, 60.0)}
POLL_SECONDS = 5.0
MAX_POLLS = 120
PAGE_ROWS = 20_000
MAX_ROWS = 500_000  # SpringServe cuts a report off here
OBJECT_TTL = 600.0

OBJECTS: dict[EntityType, str] = {
    EntityType.SUPPLY_TAG: "supply_tags",
    EntityType.DEMAND_TAG: "demand_tags",
    EntityType.DEMAND_PARTNER: "demand_partners",
    EntityType.SUPPLY_PARTNER: "supply_partners",
    EntityType.SUPPLY_ROUTER: "supply_routers",
    EntityType.CAMPAIGN: "campaigns",
}
FILTER_TYPES: dict[Dimension, EntityType] = {
    Dimension.AD_UNIT: EntityType.SUPPLY_TAG,
    Dimension.DEMAND: EntityType.DEMAND_TAG,
    Dimension.DEMAND_PARTNER: EntityType.DEMAND_PARTNER,
    Dimension.SITE: EntityType.SUPPLY_PARTNER,
    Dimension.ORDER: EntityType.CAMPAIGN,
}
VERSIONED_TYPES: dict[str, EntityType] = {
    "SupplyTag": EntityType.SUPPLY_TAG,
    "Pod": EntityType.SUPPLY_TAG,
    "DemandTag": EntityType.DEMAND_TAG,
    "DemandPartner": EntityType.DEMAND_PARTNER,
    "SupplyPartner": EntityType.SUPPLY_PARTNER,
    "SupplyRouter": EntityType.SUPPLY_ROUTER,
    "Campaign": EntityType.CAMPAIGN,
    "Deal": EntityType.DEAL,
    "Key": EntityType.KEY_VALUE,
}


def _end(d: date) -> str:
    """Last hour of the last day. SpringServe ignores minutes; whether ``end_date`` is
    inclusive is not documented, so we send the final hour explicitly (verify with live tests).
    """
    return f"{d.isoformat()} 23:00:00"


def _int(v: Any, default: int) -> int:
    return default if v is None else int(v)


def _currency(raw: dict[str, Any]) -> str:
    return str(raw.get("rate_currency") or "USD")


def _countries(targeting: Any, codes: Any) -> dict[str, list[str]]:
    """Countries a tag buys, or the ones it avoids when the list is a block list."""
    listed = [str(c).upper() for c in codes or []]
    if not listed or str(targeting or "").lower() == "all":
        return {}
    blocked = "black" in str(targeting).lower() or "block" in str(targeting).lower()
    return {"countries_excluded" if blocked else "countries": listed}


def own_name(e: Entity) -> str:
    """The name in SpringServe. ``Entity.name`` carries the id as well when two objects share it."""
    return str(e.attributes.get("shared_name") or e.name)


def _tell_apart(ents: list[Entity]) -> None:
    """Names are not unique in SpringServe, and reports are read by name."""
    seen = Counter(e.name for e in ents)
    for e in ents:
        if seen[e.name] > 1:
            e.attributes["shared_name"] = e.name
            e.name = f"{e.name} ({e.id})"


def _inherit(tag: Entity, camp: Entity) -> None:
    """A demand tag serves only while its campaign does, and takes the campaign's rate."""
    a, c = tag.attributes, camp.attributes
    if camp.status != "active" and tag.status == "active":
        tag.status = "paused"
        a["paused_by"] = f"campaign {camp.name}"
    if c["rate"]:
        a["rate"] = c["rate"]
    # Both flights apply, so the later start and the earlier end count.
    for key, pick in (("start", max), ("end", min)):
        a[key] = pick((v for v in (a[key], c[key]) if v), default=None)
    if "countries" not in a and "countries" in c:
        a["countries"] = c["countries"]


def _changed_field(kind: str, text: str) -> str | None:
    """'Changed Rpm floor' → 'floor'. A supply tag's rate is what the publisher is paid."""
    m = re.match(r"changed\s+(.+)", text, re.I)
    if m is None:
        return None
    what = m[1].strip().lower()
    if "floor" in what:
        return "floor"
    return "cost rate" if kind == "SupplyTag" and what == "rate" else what


def _rows_of(got: Any, what: str) -> list[dict[str, Any]]:
    """An answer of another shape is an error, not an empty account."""
    if not isinstance(got, list) or not all(isinstance(r, dict) for r in got):
        raise ConnectorError(f"SpringServe {what} came back in a form this tool does not know")
    return got


def _cut_off(rows: list[dict[str, Any]]) -> list[str]:
    if len(rows) < MAX_ROWS:
        return []
    return [f"SpringServe cuts reports off at {MAX_ROWS:,} rows, so this one is incomplete"]


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


class SpringServeConnector(Connector):
    platform = Platform.SPRINGSERVE

    def __init__(
        self,
        email: str,
        password: str,
        base_url: str = DEFAULT_BASE_URL,
        account_name: str = "SpringServe",
        timezone: str = "America/New_York",
        cache: ReportCache | None = None,
        limiter: RateLimiter | None = None,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not email or not password:
            raise ConnectorError("SpringServe needs SPRINGSERVE_EMAIL and SPRINGSERVE_PASSWORD")
        self._email, self._password = email, password
        self.base_url = base_url.rstrip("/")
        if not self.base_url.lower().startswith("https://"):
            raise ConnectorError(
                "SPRINGSERVE_BASE_URL must be https://, so the password is not sent in the clear"
            )
        self.account_id = email.split("@")[-1]  # replaced by the real id after login if known
        self.account_name = account_name
        self.timezone = timezone
        self.cache = cache or ReportCache()
        self.limiter = limiter or RateLimiter(LIMITS)
        self._http = client or httpx.Client(timeout=60.0)
        self._clock, self._sleep = clock, sleep
        self._token: str | None = None
        self._token_expires = 0.0
        self._objects: dict[EntityType, list[Entity]] = {}
        self._objects_at = 0.0

    # ------------------------------------------------------------------ http
    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return self._http.request(method, f"{self.base_url}{path}", **kwargs)
        except httpx.HTTPError as exc:
            raise ConnectorError(
                f"SpringServe {method} {path} failed: {type(exc).__name__}"
            ) from exc

    @staticmethod
    def _json(resp: httpx.Response, what: str) -> Any:
        try:
            return resp.json()
        except ValueError as exc:
            raise ConnectorError(f"SpringServe {what} did not return JSON") from exc

    def _auth(self) -> str:
        if self._token and self._clock() < self._token_expires - 300:
            return self._token
        self.limiter.acquire("springserve:api")
        resp = self._send(
            "POST", "/api/v0/auth", json={"email": self._email, "password": self._password}
        )
        if resp.status_code != 200:
            raise ConnectorError(f"SpringServe login failed (HTTP {resp.status_code})")
        body = self._json(resp, "login")
        if not isinstance(body, dict) or not body.get("token"):
            raise ConnectorError("SpringServe login returned no token")
        self._token = str(body["token"])
        expires = 7200.0
        if body.get("expiration"):
            try:
                exp = datetime.fromisoformat(str(body["expiration"]).replace("Z", "+00:00"))
                expires = max(exp.timestamp() - self._clock(), 600.0)
            except ValueError:
                pass
        self._token_expires = self._clock() + expires
        return self._token

    def _request(
        self, method: str, path: str, *, buckets: tuple[str, ...] = (), **kwargs: Any
    ) -> Any:
        for attempt in (1, 2):
            self.limiter.acquire("springserve:api", *buckets)
            resp = self._send(
                method,
                path,
                headers={"Authorization": self._auth(), "Content-Type": "application/json"},
                **kwargs,
            )
            if resp.status_code == 401 and attempt == 1:
                self._token = None  # expired early: log in again once
                continue
            if resp.status_code == 429 and attempt == 1:
                wait = resp.headers.get("Retry-After", "")
                self._sleep(min(float(wait), 120.0) if wait.isdigit() else 60.0)
                continue
            if resp.status_code >= 400:
                raise ConnectorError(
                    f"SpringServe {method} {path} failed: HTTP {resp.status_code} {resp.text[:200]}"
                )
            return self._json(resp, f"{method} {path}")
        raise ConnectorError(f"SpringServe {method} {path} failed after a retry")

    def _get_all(self, path: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page, per = 1, 100
        while True:
            body = self._request("GET", path, params={**(params or {}), "per": per, "page": page})
            items = _rows_of(body.get("results") if isinstance(body, dict) else body, path)
            out.extend(items)
            if isinstance(body, dict) and "total_pages" in body:
                if page >= int(body["total_pages"] or 1):
                    break
            elif len(items) < per:
                break
            page += 1
        return out

    # ------------------------------------------------------------------ objects
    def _load_objects(self) -> dict[EntityType, list[Entity]]:
        if self._objects and self._clock() - self._objects_at < OBJECT_TTL:
            return self._objects
        objs: dict[EntityType, list[Entity]] = {}
        for et, path in OBJECTS.items():
            objs[et] = [self._to_entity(et, raw) for raw in self._get_all(f"/api/v0/{path}")]
            _tell_apart(objs[et])
        campaigns = {e.id: e for e in objs[EntityType.CAMPAIGN]}
        for tag in objs[EntityType.DEMAND_TAG]:
            if camp := campaigns.get(tag.attributes["campaign_id"] or ""):
                _inherit(tag, camp)
        self._objects, self._objects_at = objs, self._clock()
        return objs

    def _to_entity(self, et: EntityType, raw: dict[str, Any]) -> Entity:
        attrs: dict[str, Any] = {}
        if et == EntityType.SUPPLY_TAG:
            attrs = {
                "demand_tag_priorities": [
                    {
                        "demand_tag_id": str(p.get("demand_tag_id")),
                        "tier": _int(p.get("tier"), 1),  # tier 0 is the first tier
                        "priority": _int(p.get("priority"), 1),
                    }
                    for p in raw.get("demand_tag_priorities") or []
                ],
                "pod": raw.get("pod"),
                # What the publisher is paid. The RPM floor is what demand has to pay.
                "rate": {"amount": _f(raw.get("rate")), "currency": _currency(raw)},
                "floor": {"amount": _f(raw["rpm_floor"]), "currency": _currency(raw)}
                if _f(raw.get("rpm_floor"))
                else None,
                "supply_partner_id": str(raw.get("supply_partner_id") or ""),
                "format": "ctv" if raw.get("environment") == "ctv" else raw.get("format"),
                "calls_one_by_one": bool(raw.get("js_vpaid_enabled")),
            }
        elif et == EntityType.DEMAND_TAG:
            goal = next(
                (
                    b
                    for b in raw.get("budgets") or [raw]  # older replies put it on the tag itself
                    if b.get("budget_metric") == "impressions"
                    and b.get("budget_period") == "lifetime"
                ),
                None,
            )
            attrs = {
                "demand_partner_id": str(raw.get("demand_partner_id") or ""),
                "rate": None
                if raw.get("rate") is None
                else {"amount": _f(raw["rate"]), "currency": _currency(raw), "type": "CPM"},
                "timeout_ms": raw.get("timeout"),
                "format": raw.get("format"),
                "vast_endpoint_url": raw.get("vast_endpoint_url"),
                "campaign_id": str(raw.get("campaign_id") or "") or None,
                "start": raw.get("start_date"),
                "end": raw.get("end_date"),
                "goal_impressions": _f(goal["budget_value"]) if goal else None,
                "budgets": raw.get("budgets") or [],
                **_countries(raw.get("country_targeting"), raw.get("country_codes")),
            }
        elif et == EntityType.CAMPAIGN:
            when = raw.get("targeting_time_profile") or {}
            geo = raw.get("targeting_geo_profile") or {}
            attrs = {
                "demand_partner_id": str(raw.get("demand_partner_id") or ""),
                "rate": {"amount": _f(raw.get("rate")), "currency": _currency(raw), "type": "CPM"}
                if raw.get("has_rate")
                else None,
                "start": when.get("start_date"),
                "end": when.get("end_date"),
                **_countries(geo.get("country_white_list"), geo.get("country_codes")),
            }
        elif et == EntityType.SUPPLY_ROUTER:
            attrs = {
                "supply_tags": [
                    str(x["supply_tag_id"]) for x in raw.get("supply_router_ratios") or []
                ]
            }
        parent = None
        if et == EntityType.SUPPLY_TAG and raw.get("supply_partner_id"):
            parent = str(raw["supply_partner_id"])
        if et == EntityType.DEMAND_TAG and raw.get("demand_partner_id"):
            parent = str(raw["demand_partner_id"])
        return Entity(
            id=str(raw["id"]),
            platform=self.platform,
            type=et,
            name=str(raw.get("name") or raw["id"]),
            status="active" if raw.get("active", raw.get("is_active", True)) else "paused",
            parent_id=parent,
            attributes=attrs,
        )

    def entities(
        self, entity_type: EntityType | None = None, search: str | None = None
    ) -> list[Entity]:
        objs = self._load_objects()
        out = [e for et, es in objs.items() if entity_type in (None, et) for e in es]
        if search:
            s = search.lower()
            out = [e for e in out if s in e.name.lower() or s == e.id]
        return out

    def _today(self) -> date:
        return datetime.fromtimestamp(self._clock(), ZoneInfo(self.timezone)).date()

    def _names(self) -> dict[str, dict[str, str]]:
        objs = self._load_objects()
        return {
            "supply_tag_id": {e.id: e.name for e in objs.get(EntityType.SUPPLY_TAG, [])},
            "demand_tag_id": {e.id: e.name for e in objs.get(EntityType.DEMAND_TAG, [])},
            "demand_partner_id": {e.id: e.name for e in objs.get(EntityType.DEMAND_PARTNER, [])},
            "supply_partner_id": {e.id: e.name for e in objs.get(EntityType.SUPPLY_PARTNER, [])},
            "campaign_id": {e.id: e.name for e in objs.get(EntityType.CAMPAIGN, [])},
        }

    # ------------------------------------------------------------------ changelog
    def changes(self, start: datetime, end: datetime) -> list[ChangeEvent]:
        # A day of slack: the docs do not say in which time zone SpringServe counts the days.
        age = (self._today() - start.astimezone(ZoneInfo(self.timezone)).date()).days + 1
        window = "last_7_days" if age <= 7 else "last_30_days" if age <= 30 else "last_year"
        raw = self._get_all(
            "/api/v1/changelogs", {"time": window, "user": "exclude_system_updates"}
        )
        ents = self.entities()
        names = {(e.type, e.id): e.name for e in ents}
        pods = {
            str(e.attributes["pod"]["id"]): e.id
            for e in ents
            if isinstance(e.attributes.get("pod"), dict) and e.attributes["pod"].get("id")
        }
        out = []
        for r in raw:
            at = datetime.fromisoformat(str(r["updated_at"]).replace("Z", "+00:00"))
            if not start <= at <= end:
                continue
            user = r.get("user") or {}
            kind, eid = str(r.get("versioned_type")), str(r.get("versioned_id"))
            if kind == "Pod":  # a pod has its own id; people know the supply tag it belongs to
                eid = pods.get(eid, eid)
            et = VERSIONED_TYPES.get(kind, EntityType.KEY_VALUE)
            text = str(r.get("description") or "")
            out.append(
                ChangeEvent(
                    at=at,
                    platform=self.platform,
                    account_id=self.account_id,
                    entity_type=et,
                    entity_id=eid,
                    entity_name=names.get((et, eid), f"{kind} {eid}")
                    if kind in VERSIONED_TYPES
                    else f"{kind} {eid}",
                    user=str(user.get("email") or user.get("name") or "unknown"),
                    action="create"
                    if r.get("change_type") == "created"
                    else str(r.get("change_type") or "updated"),
                    field=_changed_field(kind, text),
                    new_value=text or None,
                )
            )
        return sorted(out, key=lambda e: e.at)

    # ------------------------------------------------------------------ reports
    def _run_report(self, body: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
        """POST a report, poll if async, read every page; cached by request body."""
        who = [self.base_url, self._email]  # the cache file is shared by every account
        key = (
            "ss:report:"
            + hashlib.sha256(json.dumps([who, body], sort_keys=True).encode()).hexdigest()
        )
        hit = self.cache.get(key)
        if hit is not None:
            return list(hit), True
        domain = bool(DOMAIN_DIMS & set(body.get("dimensions", [])))
        buckets = (
            ("springserve:report", "springserve:report_domain")
            if domain
            else ("springserve:report",)
        )
        rows: list[dict[str, Any]] = []
        page = 1
        while True:
            req = {**body, "async": "true", "page": page}
            resp = self._request("POST", "/api/v0/report", buckets=buckets, json=req)
            polls = 0
            while isinstance(resp, dict) and resp.get("status") not in (None, "COMPLETE"):
                if resp.get("status") in ("FAILED", "ERROR"):
                    raise ConnectorError(f"SpringServe report failed: {resp}")
                if not resp.get("report_id"):
                    raise ConnectorError("SpringServe did not say which report to wait for")
                polls += 1
                if polls > MAX_POLLS:
                    raise ConnectorError("SpringServe report did not finish in 10 minutes")
                self._sleep(POLL_SECONDS)
                req["report_id"] = resp["report_id"]
                resp = self._request("POST", "/api/v0/report", buckets=buckets, json=req)
            data = _rows_of(resp.get("data") if isinstance(resp, dict) else resp, "report")
            rows.extend(data)
            if len(data) < PAGE_ROWS:
                break
            page += 1
        recent = str(body.get("end_date", ""))[:10] >= self._today().isoformat() or bool(
            body.get("date_range")
        )
        self.cache.set(key, rows, ttl_seconds=900 if recent else 6 * 3600)
        return rows, False

    def _resolve_filter(self, dim: Dimension, values: list[str]) -> list[Any]:
        if dim == Dimension.DEVICE:
            return [i for v in values for i in DEVICE_NAME_TO_IDS.get(v.lower(), [v])]
        if dim == Dimension.COUNTRY:
            return [v.upper() for v in values]
        if dim == Dimension.VAST_ERROR_CODE:
            return values
        et = FILTER_TYPES[dim]
        out: list[Any] = []
        for v in values:
            hits = [
                e.id
                for e in self._load_objects()[et]
                if v == e.id or v.lower() in (e.name.lower(), own_name(e).lower())
            ]
            if not hits and not v.isdigit():
                raise ConnectorError(f"no {et.value.replace('_', ' ')} {v!r} on SpringServe")
            out += hits or [v]
        return out

    def report(self, query: ReportQuery) -> Report:
        asked = set(query.dimensions)
        interval = (
            "hour"
            if Dimension.HOUR in asked
            else "day"
            if Dimension.DATE in asked
            else "cumulative"
        )
        dims: list[str] = []
        for d in query.dimensions:
            if d in (Dimension.DATE, Dimension.HOUR):
                continue
            if d in DIM_TO_SS:
                dims.append(DIM_TO_SS[d])
            else:
                raise UnsupportedError(f"dimension {d.value!r} is not available from SpringServe")
        body: dict[str, Any] = {
            "start_date": query.start_date.isoformat(),
            "end_date": _end(query.end_date),
            "interval": interval,
            "timezone": self.timezone,
            "dimensions": dims,
            "metrics": UNIFIED_METRICS,
        }
        for d, vals in query.filters.items():
            if d not in FILTER_TO_SS:
                raise UnsupportedError(f"cannot filter SpringServe by {d.value!r}")
            body[FILTER_TO_SS[d]] = self._resolve_filter(d, vals)
        raw, cached = self._run_report(body)
        names = self._names()
        # A demand dimension or filter turns the whole report into a demand report.
        demand_level = bool(
            (DEMAND_DIMENSIONS | {Dimension.VAST_ERROR_CODE}) & (asked | set(query.filters))
        )
        merged: dict[tuple[str, ...], list[MetricRow]] = defaultdict(list)
        for r in raw:
            dvals: dict[str, str] = {}
            for d in query.dimensions:
                if d == Dimension.DATE:
                    dvals["date"] = str(r.get("date", ""))[:10]
                elif d == Dimension.HOUR:
                    dvals["hour"] = str(r.get("date", ""))[11:13]
                else:
                    native = DIM_TO_SS[d]
                    v = str(r.get(native, ""))
                    if d == Dimension.DEVICE and v.isdigit():
                        v = DEVICE_IDS.get(int(v), "other")
                    dvals[d.value] = names.get(native, {}).get(v, v)
            slots = _f(r.get("pod_slot_requests"))
            # "Requests" on SpringServe's screens leaves out the calls that targeting blocked.
            usable = r.get("usable_requests")
            supply = r.get("total_requests") if usable is None else usable
            merged[tuple(dvals.values())].append(
                MetricRow(
                    dimensions=dvals,
                    requests=_f(r.get("demand_requests") if demand_level else supply),
                    impressions=_f(r.get("impressions")),
                    revenue=Money(amount=_f(r.get("revenue"))),
                    bids=_f(r.get("bids")),
                    wins=_f(r.get("wins")),
                    errors=_f(r.get("errors")),
                    timeouts=_f(r.get("timeouts")),
                    clicks=_f(r.get("clicks")),
                    pod_time_requested=_f(r.get("pod_time_requested")),
                    pod_time_filled=_f(r.get("pod_time_filled")),
                    pod_slots_requested=slots,
                    # An impression is a filled slot; on tags without pods there are none.
                    pod_slots_filled=_f(r.get("impressions")) if slots else 0.0,
                )
            )
        # Several devices are "ctv", so rows can share their dimensions.
        rows = [g[0] if len(g) == 1 else sum_rows(g, g[0].dimensions) for g in merged.values()]
        notes = _cut_off(raw)
        if Dimension.SITE in (asked | set(query.filters)):
            notes.append("SpringServe supply partner is shown as 'site'.")
        return Report(
            platform=self.platform,
            account_id=self.account_id,
            query=query,
            rows=rows,
            timezone=self.timezone,
            cached=cached,
            notes=notes,
        )

    def native_report(
        self,
        start: date,
        end: date,
        dimensions: list[str],
        metrics: list[str],
        filters: dict[str, list[str]] | None = None,
        interval: str = "day",
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "interval": interval,
            "timezone": self.timezone,
            "dimensions": dimensions,
            "metrics": metrics,
            **(filters or {}),
        }
        notes: list[str] = []
        domain, today = bool(DOMAIN_DIMS & set(dimensions)), self._today()
        if domain:
            if (today - start).days > 7:
                raise ConnectorError(
                    f"SpringServe only reports {sorted(DOMAIN_DIMS & set(dimensions))} for "
                    f"{', '.join(DOMAIN_DATE_RANGES)}"
                )
            yesterday = today - timedelta(days=1)
            dr = {(today, today): "Today", (yesterday, yesterday): "Yesterday"}.get(
                (start, end), "Last 7 Days"
            )
            body["date_range"] = dr
            notes.append(f"domain/app reports use date_range={dr!r} and are limited to 3/min")
            if dr == "Last 7 Days" and interval == "cumulative":
                notes.append(
                    f"these totals cover SpringServe's last 7 days, not {start} to {end}; "
                    "use interval=day for exact days"
                )
        else:
            body["start_date"] = start.isoformat()
            body["end_date"] = _end(end)
        raw, cached = self._run_report(body)
        notes += _cut_off(raw)
        if domain and interval != "cumulative":
            raw = [
                r for r in raw if start.isoformat() <= str(r.get("date"))[:10] <= end.isoformat()
            ]
        names = self._names()
        rows = []
        for r in as_fractions(raw):
            out = dict(r)
            for d in dimensions:
                if d in names and str(r.get(d)) in names[d]:
                    out[d.removesuffix("_id") + "_name"] = names[d][str(r.get(d))]
            rows.append(out)
        return {"rows": rows, "timezone": self.timezone, "notes": notes, "cached": cached}
