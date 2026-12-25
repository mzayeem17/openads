"""A pretend SpringServe account behind a server that follows SpringServe's public API documentation.

Object shapes, field names, metric definitions and limits come from the public pages listed in research-notes.md
(checked 2026-12-25), not from the connector. The server refuses what the documentation does not allow.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from openads_core.cache import RateLimiter, ReportCache
from openads_core.guard import WriteGuard
from openads_core.runtime import Runtime
from openads_core.tools import all_tools

from openads_springserve.connector import LIMITS, SpringServeConnector
from openads_springserve.product import PRODUCT

# Reporting API page: allowed dimensions, metrics and filters (the ones these tests can reach).
DEMAND_DIMS = {
    "demand_tag_id",
    "demand_partner_id",
    "campaign_id",
    "campaign_name",
    "vast_error_code",
    "demand_code",
}
SUPPLY_DIMS = {"supply_tag_id", "supply_partner_id", "supply_router_id", "country", "device_id"}
DOMAIN_DIMS = {"declared_domain", "detected_domain", "app_bundle", "app_name"}
FILTERS = {
    "supply_tag_ids": "supply_tag_id", "demand_tag_ids": "demand_tag_id", "supply_partner_ids": "supply_partner_id",
    "demand_partner_ids": "demand_partner_id", "campaign_ids": "campaign_id", "country_codes": "country",
    "device_ids": "device_id", "vast_error_codes": "vast_error_code", "supply_router_ids": "supply_router_id",
    "app_bundles": "app_bundle",
}  # fmt: skip
PARAMS = {"start_date", "end_date", "interval", "timezone", "date_range", "sort", "dimensions", "metrics", "async",
          "report_id", "page", "limit", "account_id", *FILTERS}  # fmt: skip
SUPPLY_COUNTS = {"total_requests", "usable_requests", "blocked_requests", "opportunities", "impressions", "revenue", "cost",
                 "errors", "timeouts", "clicks", "pod_time_requested", "pod_time_filled", "pod_slot_requests",
                 "pod_slots_returned"}  # fmt: skip
DEMAND_COUNTS = {
    "demand_requests",
    "bids",
    "wins",
    "impressions",
    "revenue",
    "cost",
    "errors",
    "timeouts",
    "clicks",
}
# Reporting Glossary: how each rate is worked out in a supply report and in a demand report.
SUPPLY_RATES = {
    "fill_rate": ("impressions", "usable_requests"), "opportunity_fill_rate": ("impressions", "opportunities"),
    "usable_request_rate": ("usable_requests", "total_requests"), "opportunity_rate": ("opportunities", "usable_requests"),
    "error_rate": ("errors", "usable_requests"), "timeout_rate": ("timeouts", "usable_requests"),
    "pod_slot_request_fill_rate": ("impressions", "pod_slot_requests"),
    "pod_slot_return_rate": ("pod_slots_returned", "pod_slot_requests"),
    "pod_time_request_fill_rate": ("pod_time_filled", "pod_time_requested"),
}  # fmt: skip
DEMAND_RATES = {
    "fill_rate": ("impressions", "demand_requests"), "bid_rate": ("bids", "demand_requests"),
    "win_rate": ("wins", "demand_requests"), "use_rate": ("wins", "bids"), "error_rate": ("errors", "demand_requests"),
    "timeout_rate": ("timeouts", "demand_requests"), "efficiency_rate": ("impressions", "bids"),
}  # fmt: skip
MONEY = {
    "rpm": ("revenue", "impressions"),
    "cpm": ("cost", "impressions"),
    "rpmr": ("revenue", "requests"),
}
METRICS = {
    *SUPPLY_COUNTS,
    *DEMAND_COUNTS,
    *SUPPLY_RATES,
    *DEMAND_RATES,
    *MONEY,
    "profit",
    "margin",
    "click_through_rate",
}
OBJECT_PATHS = (
    "supply_tags",
    "demand_tags",
    "demand_partners",
    "supply_partners",
    "supply_routers",
    "campaigns",
)
NO_TARGETING = {
    "country_targeting": "All",
    "country_codes": [],
    "dma_targeting": "All",
    "dma_codes": [],
}
URL = "https://ads.partner.example/vast?cb={{CACHEBUSTER}}&w={{WIDTH}}&h={{HEIGHT}}&b={{APP_BUNDLE}}&d={{DEVICE_ID}}"


def today(tz: str = "America/New_York") -> date:
    return datetime.now(ZoneInfo(tz)).date()


class SS:
    """Days are counted from yesterday: day(0) is the last full day, day(1) is today."""

    def __init__(
        self, tz: str = "America/New_York", *, percents: bool = False, page_rows: int = 20_000
    ) -> None:
        self.tz, self.zone, self.today = tz, ZoneInfo(tz), today(tz)
        self.percents, self.page_rows = percents, page_rows
        self.objects: dict[str, list[dict[str, Any]]] = {p: [] for p in OBJECT_PATHS}
        self.next = 7000
        self.supply_facts: list[dict[str, Any]] = []
        self.demand_facts: list[dict[str, Any]] = []
        self.log: list[dict[str, Any]] = []
        self.t = datetime.combine(self.today, time(12), self.zone).timestamp()
        self.requests: list[tuple[float, str, str, Any]] = []
        self.tokens: dict[str, float] = {}
        self.building: dict[str, int] = {}
        self.polls_needed = 1
        self.fail: list[httpx.Response | Exception] = []  # served before anything else
        self.password = "pw"
        self._rt: Runtime | None = None

    # ------------------------------------------------------------------ objects
    def day(self, n: int) -> date:
        return self.today + timedelta(days=n - 1)

    def _add(self, path: str, raw: dict[str, Any]) -> int:
        self.next += 1
        self.objects[path].append({"id": self.next, "account_id": 391, **raw})
        return self.next

    def raw(self, path: str, oid: int) -> dict[str, Any]:
        return next(o for o in self.objects[path] if o["id"] == oid)

    def publisher(self, name: str) -> int:
        return self._add("supply_partners", {"name": name, "active": True})

    def partner(self, name: str) -> int:
        hit = next((o["id"] for o in self.objects["demand_partners"] if o["name"] == name), None)
        return hit or self._add("demand_partners", {"name": name, "active": True})

    def supply(
        self, name: str, publisher: int | None = None, floor: float | None = None, **raw: Any
    ) -> int:
        return self._add("supply_tags", {
            "name": name, "active": True, "rate": "2.0", "supply_partner_id": publisher, "environment": "desktop",
            "format": "video", "payment_terms": "CPM", "timeout": None, "js_vpaid_enabled": False, **NO_TARGETING,
            "rpm_floor": None if floor is None else str(floor), "openrtb_floor": None, "demand_tag_priorities": [],
            "pod": None, "budgets": [], "frequency_caps": [], "updated_at": "2026-09-27T21:02:53.466Z", **raw,
        })  # fmt: skip

    def demand(self, name: str, on: list[tuple[int, int, int]] | None = None, partner: str = "Fabrikam", rate: float | None = 12.0,
               goal: int | None = None, start: int | None = None, end: int | None = None, **raw: Any) -> int:  # fmt: skip
        did = self._add("demand_tags", {
            "name": name, "active": True, "rate": None if rate is None else str(rate), "demand_partner_id": self.partner(partner),
            "demand_class": 1, "format": "video", "timeout": 1500, "vast_endpoint_url": URL, "campaign_id": None, **NO_TARGETING,
            "start_date": self.stamp(start), "end_date": self.stamp(end, last=True), "frequency_caps": [],
            "budgets": [] if goal is None else [self.budget(goal)], "updated_at": "2026-09-28T15:06:47.191Z", **raw,
        })  # fmt: skip
        for sid, tier, priority in on or []:
            self.raw("supply_tags", sid)["demand_tag_priorities"].append(
                {
                    "demand_tag_id": did,
                    "priority": priority,
                    "tier": tier,
                    "locked": False,
                    "ratio": None,
                }
            )
        return did

    def budget(
        self, value: float, period: str = "lifetime", metric: str = "impressions"
    ) -> dict[str, Any]:
        self.next += 1
        return {"id": self.next, "budget_metric": metric, "budget_period": period, "budget_pacing": "even",
                "budget_value": value, "budget_value_currency": "USD"}  # fmt: skip

    def stamp(self, n: int | None, last: bool = False) -> str | None:
        """The start of a day, or its last minute, as SpringServe writes times: in UTC."""
        if n is None:
            return None
        at = datetime.combine(self.day(n), time(23, 59) if last else time(0), self.zone).astimezone(
            UTC
        )
        return at.strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def campaign(self, name: str, partner: str = "Fabrikam", active: bool = True, start: int | None = None,
                 end: int | None = None, rate: float | None = None, countries: list[str] | None = None) -> int:  # fmt: skip
        return self._add("campaigns", {
            "name": name, "is_active": active, "has_rate": rate is not None, "rate": rate, "code": None, "note": None,
            "demand_partner_id": self.partner(partner), "demand_tag_ids": [],
            "targeting_spend_profile": {"budget_metric": None, "budget_period": None, "budget_pacing": None, "budget_value": None},
            "targeting_time_profile": {"start_date": self.stamp(start), "end_date": self.stamp(end, last=True), "day_parting": []},
            "targeting_geo_profile": {"country_white_list": "White List" if countries else "", "country_codes": countries or []},
        })  # fmt: skip

    def router(self, name: str, tags: list[int]) -> int:
        ratios = [{"supply_tag_id": t, "ratio": 1, "fallback_supply_tag_id": None} for t in tags]
        return self._add("supply_routers", {"name": name, "active": True, "supply_partner_id": None, "supply_router_ratios": ratios})  # fmt: skip

    # ------------------------------------------------------------------ delivery
    def traffic(self, sid: int, per_day: float, span: tuple[int, int] = (-30, 0), blocked: float = 0.0, country: str = "US",
                device: int = 7, hours: range = range(24), **pod: float) -> None:  # fmt: skip
        """Requests that pass targeting, plus the share of all calls that targeting blocks."""
        for n in range(span[0], span[1] + 1):
            total = per_day / (1 - blocked)
            self.supply_facts.append({"day": self.day(n), "hours": hours, "supply_tag_id": sid, "country": country, "device_id": device,
                                      "total_requests": total, "usable_requests": per_day, "blocked_requests": total - per_day,
                                      "opportunities": per_day * 0.9, **pod})  # fmt: skip

    def serve(self, did: int, sid: int, requests: float, fill: float = 0.4, ecpm: float = 12.0, span: tuple[int, int] = (-30, 0),
              bid: float = 0.6, timeouts: float = 0.01, errors: dict[int, float] | None = None, country: str = "US",
              device: int = 7, hours: range = range(24), **extra: Any) -> None:  # fmt: skip
        """`requests` a day reach the tag; the shares are of those requests."""
        imps = requests * fill
        errors = errors or {}
        tag = self.raw("demand_tags", did)
        for n in range(span[0], span[1] + 1):
            self.demand_facts.append({
                "day": self.day(n), "hours": hours, "supply_tag_id": sid, "demand_tag_id": did, "country": country, "device_id": device,
                "demand_partner_id": tag["demand_partner_id"], "campaign_id": tag["campaign_id"],
                "demand_requests": requests, "bids": requests * bid, "wins": imps * 1.05, "impressions": imps,
                "revenue": imps * ecpm / 1000, "cost": imps * 2 / 1000, "timeouts": requests * timeouts, "clicks": imps * 0.001,
                "errors": requests * sum(errors.values()), "codes": {c: requests * s for c, s in errors.items()}, **extra,
            })  # fmt: skip

    def change(self, kind: str, oid: int, text: str, n: int = 0, hour: int = 0, action: str = "updated", user: str = "ops@example.com") -> None:  # fmt: skip
        at = datetime.combine(self.day(n), time(hour), self.zone).astimezone(UTC)
        self.log.append({"id": 633104052 + len(self.log), "versioned_type": kind, "versioned_id": oid, "description": text,
                         "change_type": action, "updated_at": at.strftime("%Y-%m-%dT%H:%M:%S.806Z"),
                         "user": {"id": 12345, "name": "Ops User", "email": user}})  # fmt: skip

    # ------------------------------------------------------------------ server
    def handler(self, req: httpx.Request) -> httpx.Response:
        path, params = req.url.path, dict(req.url.params)
        body = json.loads(req.content) if req.content else {}
        self.requests.append((self.t, req.method, path, body or params))
        if self.fail:
            f = self.fail.pop(0)
            if isinstance(f, Exception):
                raise f
            return f
        if self._recent("") > 240:
            return httpx.Response(429, json={"error": "too many requests"})
        if path == "/api/v0/auth":
            if req.method != "POST" or body.get("password") != self.password:
                return httpx.Response(401, json={"error": "bad login"})
            token = f"tok{len(self.tokens)}"
            self.tokens[token] = self.t + 7200
            exp = datetime.fromtimestamp(self.t + 7200, UTC).strftime("%Y-%m-%dT%H:%M:%S.0Z")
            return httpx.Response(200, json={"token": token, "expiration": exp})
        if self.tokens.get(req.headers.get("Authorization", ""), 0) <= self.t:
            return httpx.Response(401, json={"error": "expired"})
        if path == "/api/v1/changelogs":
            return self._changelog(params)
        if path == "/api/v0/report" and req.method == "POST":
            return self._report(body)
        name = path.removeprefix("/api/v0/")
        if req.method == "GET" and name in self.objects:
            per, page = int(params.get("per", 50)), int(params.get("page", 1))
            return httpx.Response(200, json=self.objects[name][(page - 1) * per : page * per])
        return httpx.Response(404, json={"error": "not found"})

    def _recent(self, path: str) -> int:
        return sum(1 for t, _, p, _ in self.requests if t > self.t - 60 and p.startswith(path))

    def _changelog(self, params: dict[str, str]) -> httpx.Response:
        first = {"today": self.today, "yesterday": self.day(0), "last_7_days": self.today - timedelta(days=7),
                 "last_30_days": self.today - timedelta(days=30), "last_year": self.today - timedelta(days=365)}  # fmt: skip
        window = params.get("time", "last_year")
        if window not in first:
            return httpx.Response(422, json={"error": f"time {window}"})
        out = []
        for e in self.log:
            d = datetime.fromisoformat(e["updated_at"]).astimezone(self.zone).date()
            if d >= first[window] and not (window == "yesterday" and d > self.day(0)):
                out.append(e)
        per, page = int(params.get("per", 50)), int(params.get("page", 1))
        got = out[(page - 1) * per : page * per]
        return httpx.Response(200, json={"count": len(got), "total_count": len(out), "current_page": page,
                                         "total_pages": -(-len(out) // per), "results": got})  # fmt: skip

    def _report(self, b: dict[str, Any]) -> httpx.Response:
        dims, mets = b.get("dimensions", []), b.get("metrics", [])
        domain = bool(DOMAIN_DIMS & set(dims))
        if self._recent("/api/v0/report") > (3 if domain else 10):
            return httpx.Response(429, json={"error": "report limit"})
        known = DEMAND_DIMS | SUPPLY_DIMS | DOMAIN_DIMS
        bad = (set(b) - PARAMS) | (set(dims) - known) | (set(mets) - METRICS)
        bad |= {
            k
            for k in FILTERS
            if k.endswith("_ids") and any(not str(v).isdigit() for v in b.get(k, []))
        }
        if b.get("interval", "day") not in ("hour", "day", "cumulative") or (
            domain and "date_range" not in b
        ):
            bad.add("interval or date_range")
        if bad:
            return httpx.Response(422, json={"error": f"not allowed: {sorted(bad)}"})
        if b.get("async") == "true":
            rid = b.get("report_id") or f"r{len(self.building)}"
            self.building.setdefault(rid, self.polls_needed)
            if self.building[rid]:
                self.building[rid] -= 1
                return httpx.Response(200, json={"status": "BUILDING", "report_id": rid, "page": 1, "total_pages": 0, "data": []})  # fmt: skip
        rows = self._rows(b, dims, mets)
        page = int(b.get("page", 1))
        data = rows[(page - 1) * self.page_rows : page * self.page_rows]
        return httpx.Response(200, json={"status": "COMPLETE", "report_id": b.get("report_id"), "page": page, "total_pages": 0, "data": data})  # fmt: skip

    def _rows(self, b: dict[str, Any], dims: list[str], mets: list[str]) -> list[dict[str, Any]]:
        span = {"Today": (1, 1), "Yesterday": (0, 0), "Last 7 Days": (-6, 0)}.get(
            b.get("date_range", "")
        )
        zone = ZoneInfo(b.get("timezone", "America/New_York"))
        assert zone.key == self.tz, "the account and the report use one time zone in these tests"
        lo, hi = (self.day(span[0]), self.day(span[1])) if span else (date.fromisoformat(b[k][:10]) for k in ("start_date", "end_date"))  # fmt: skip
        flt = {FILTERS[k]: {str(v) for v in b[k]} for k in FILTERS if b.get(k)}
        demand = bool(DEMAND_DIMS & (set(dims) | set(flt)))
        interval = b.get("interval", "day")
        by_code = "vast_error_code" in dims or "vast_error_code" in flt
        sums: dict[tuple[Any, ...], dict[str, float]] = defaultdict(lambda: defaultdict(float))
        facts = self.demand_facts if demand else [*self.supply_facts, *self.demand_facts]
        for f in facts:
            if not lo <= f["day"] <= hi:
                continue
            f = {
                **f,
                "supply_partner_id": self.raw("supply_tags", f["supply_tag_id"])[
                    "supply_partner_id"
                ],
            }
            f.setdefault("app_bundle", "com.contoso.tv")
            for code, n in f["codes"].items() if by_code else [(None, 0.0)]:
                g = {**f, "vast_error_code": code}
                if any(str(g.get(k)) not in v for k, v in flt.items()):
                    continue
                parts = (
                    [(h, 1 / len(f["hours"])) for h in f["hours"]]
                    if interval == "hour"
                    else [(0, 1.0)]
                )
                for h, share in parts:
                    when = None if interval == "cumulative" else f"{f['day']} {h:02d}:00:00.0"
                    s = sums[(when, *(g.get(d) for d in dims))]
                    for m in DEMAND_COUNTS if demand else SUPPLY_COUNTS:
                        value = (n if m == "errors" else 0.0) if by_code else g.get(m, 0.0)
                        s[m] += value * share
        out = []
        for key, s in sorted(sums.items(), key=lambda kv: str(kv[0])):
            row: dict[str, Any] = {} if key[0] is None else {"date": key[0]}
            row |= dict(zip(dims, key[1:], strict=True))
            for m in mets:
                row[m] = self._metric(m, s, demand)
            out.append(row)
        return out

    def _metric(self, m: str, s: dict[str, float], demand: bool) -> float | None:
        rates = DEMAND_RATES if demand else SUPPLY_RATES
        if m in (DEMAND_COUNTS if demand else SUPPLY_COUNTS):
            return round(s[m], 5)
        base = "demand_requests" if demand else "usable_requests"
        if m in MONEY:
            top, den = MONEY[m]
            den = base if den == "requests" else den
            return round(s[top] / s[den] * 1000, 5) if s[den] else 0.0
        if m in rates:
            top, den = rates[m]
            return round(s[top] / s[den] * (100 if self.percents else 1), 5) if s[den] else 0.0
        return None  # the metric belongs to the other kind of report

    # ------------------------------------------------------------------ tools
    def connector(
        self, cache: ReportCache | None = None, email: str = "api@example.com"
    ) -> SpringServeConnector:
        def sleep(s: float) -> None:
            self.t += s

        return SpringServeConnector(
            email, "pw", base_url="https://ss.example", timezone=self.tz, cache=cache or ReportCache(clock=lambda: self.t),
            limiter=RateLimiter(LIMITS, clock=lambda: self.t, sleep=sleep), clock=lambda: self.t, sleep=sleep,
            client=httpx.Client(transport=httpx.MockTransport(self.handler)),
        )  # fmt: skip

    def runtime(self) -> Runtime:
        if self._rt is None:
            self._rt = Runtime(connectors=[self.connector()], guard=WriteGuard(enabled=False, secret=b"k" * 32),
                               cache=ReportCache(), today_override=self.today)  # fmt: skip
        return self._rt

    def call(self, name: str, **kw: Any) -> dict[str, Any]:
        out: dict[str, Any] = next(
            t.fn for t in all_tools(PRODUCT, self.runtime()) if t.name == name
        )(**kw)
        return out
