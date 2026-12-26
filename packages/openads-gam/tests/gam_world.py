"""A small Ad Manager network behind a fake server, for the known-answer tests.

Tests add ad units, orders, line items, creatives and delivery in plain terms. The server answers in Google's own
shapes (UTC times, resource names, geo and device ids) and every call and answer is checked against Google's API
definition (``gam_contract``), so the tools run on exactly what the live connector would give them.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from gam_contract import check, check_soap
from openads_core.cache import RateLimiter, ReportCache
from openads_core.guard import WriteGuard
from openads_core.runtime import Runtime
from openads_core.server import all_tools

from openads_gam import forecast as fc
from openads_gam.live import GamLiveConnector
from openads_gam.product import PRODUCT
from openads_gam.vocab import HOURLY_REVENUE

END = date(2026, 11, 18)  # a Wednesday; "yesterday" for the tools
N = "networks/1234"
GEO = {"US": 2840, "GB": 2826, "DE": 2276, "AU": 2036, "FR": 2250, "CA": 2124}
DEVICES = {
    "Desktop": 30000,
    "Smartphone": 30001,
    "Tablet": 30002,
    "Feature Phone": 30003,
    "Connected TV": 30004,
}
COUNTS = {"IMPRESSIONS": "imps", "CLICKS": "clicks", "ACTIVE_VIEW_MEASURABLE_IMPRESSIONS": "measurable",
          "ACTIVE_VIEW_VIEWABLE_IMPRESSIONS": "viewable", "YIELD_GROUP_CALLOUTS": "callouts",
          "YIELD_GROUP_BIDS": "bids"}  # fmt: skip
DEMAND = {"CREATIVE_ID", "CREATIVE_NAME", "LINE_ITEM_NAME", "LINE_ITEM_ID", "ORDER_NAME", "ORDER_ID", "ADVERTISER_NAME", "ADVERTISER_ID",
          "DEMAND_CHANNEL_NAME", "YIELD_GROUP_BUYER_NAME"}  # fmt: skip


def day(offset: int) -> date:
    return END + timedelta(days=offset)


class Net:
    def __init__(self, tz: str = "America/New_York", currency: str = "USD") -> None:
        self.tz, self.currency = tz, currency
        self.items: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.attached: dict[str, list[str]] = defaultdict(list)
        self.facts: list[dict[str, Any]] = []
        self.supply: list[dict[str, Any]] = []
        self.reports: list[dict[str, Any]] = []
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.earnings: dict[str, list[dict[str, Any]]] = {}  # by YYYY-MM
        self.sources: list[dict[str, Any]] = []
        self.navigator: list[dict[str, Any]] = []
        self.refuse: dict[
            str, int
        ] = {}  # mcm, children, sources, navigator or YYYY-MM -> HTTP status
        self.soap: dict[str, int] = {}
        self.soap_sent = ""
        self.root = self._add("adUnits", {"displayName": "Network root", "hasChildren": True})

    # ------------------------------------------------------------------ building the network
    def _add(self, what: str, raw: dict[str, Any]) -> str:
        rid = str(1000 * (list(PREFIX).index(what) + 1) + len(self.items[what]))
        self.items[what].append({"name": f"{N}/{what}/{rid}", **raw})
        return f"{PREFIX[what]}-{rid}"

    def raw(self, oid: str) -> dict[str, Any]:
        what = next(k for k, v in PREFIX.items() if v == oid.split("-")[0])
        return next(x for x in self.items[what] if x["name"].endswith("/" + oid.split("-")[1]))

    def unit(self, name: str, parent: str = "", sizes: tuple[str, ...] = ("300x250",)) -> str:
        self.raw(parent or self.root)["hasChildren"] = True
        return self._add("adUnits", {
            "displayName": name, "adUnitCode": name.replace("/", "_"), "status": "ACTIVE",
            "parentAdUnit": self.raw(parent or self.root)["name"],
            "adUnitSizes": [{"size": size(s), "environmentType": "VIDEO_PLAYER" if s.endswith("v") else "BROWSER"}
                            for s in sizes]})  # fmt: skip

    def order(self, name: str, advertiser: str) -> str:
        known = {c["displayName"]: c["name"] for c in self.items["companies"]}
        if advertiser not in known:
            self._add("companies", {"displayName": advertiser, "type": "ADVERTISER"})
            known[advertiser] = self.items["companies"][-1]["name"]
        return self._add(
            "orders", {"displayName": name, "advertiser": known[advertiser], "status": "APPROVED"}
        )

    def creative(self, wh: str = "300x250", url: str | None = "https://contoso.example/spring",
                 kind: str = "imageCreative", trackers: tuple[str, ...] = (), name: str = "Banner") -> str:  # fmt: skip
        block: dict[str, Any] = {}
        if url is not None:
            block["destinationUrl"] = url
        if kind == "thirdPartyCreative":
            block = {
                "snippet": "<script></script>",
                "destinationUrlType": "CLICK_TO_WEB",
                "destinationUrl": "",
            }
        if kind.startswith("video"):
            block = {"vastInfo": block}
        if trackers:
            block["thirdPartyImpressionTrackingUrls"] = list(trackers)
        return self._add(
            "creatives", {"displayName": f"{name} {wh}", "size": size(wh), kind: block}
        )

    def line(self, name: str, order: str, units: list[str], start: int = -9, end: int = 10, goal: int | None = 200_000,
             type: str = "STANDARD", priority: int | None = None, cpm: float = 10.0, sizes: tuple[str, ...] = ("300x250",),
             countries: tuple[str, ...] = (), devices: tuple[str, ...] = (), cap: tuple[int, int, str] | None = None,
             status: str = "DELIVERING", creatives: list[str] | None = None, rate_type: str = "EVENLY",
             **raw: Any) -> str:  # fmt: skip
        share = type in ("SPONSORSHIP", "NETWORK", "HOUSE")
        default = {"SPONSORSHIP": 4, "STANDARD": 8, "HOUSE": 16}.get(type, 12)
        targeting: dict[str, Any] = {"inventoryTargeting": {"targetedAdUnits": [
            {"adUnit": self.raw(u)["name"], "includeDescendants": True} for u in units]}}  # fmt: skip
        if countries:
            targeting["geoTargeting"] = {
                "targetedGeos": [f"{N}/geoTargets/{GEO[c]}" for c in countries]
            }
        if devices:
            targeting["technologyTargeting"] = {"deviceCategoryTargeting": {"targetedCategories": [
                f"{N}/deviceCategories/{DEVICES[d]}" for d in devices]}}  # fmt: skip
        body: dict[str, Any] = {
            "displayName": name, "order": self.raw(order)["name"], "orderDisplayName": self.raw(order)["displayName"],
            "lineItemType": type, "priority": priority or default, "status": status, "costType": "CPM",
            "startTime": self.utc(day(start), 0, 0), "endTime": self.utc(day(end), 23, 59),
            "targetEndTime": self.utc(day(end), 23, 59), "deliveryRateType": rate_type,
            "rate": {"currencyCode": self.currency, "units": str(int(cpm)), "nanos": round((cpm % 1) * 1e9)},
            "goal": {"goalType": "DAILY" if share else "LIFETIME" if goal else "NONE", "unitType": "IMPRESSIONS",
                     "units": str(100 if share else goal or -1)},
            "creativePlaceholders": [{"size": size(s)} for s in sizes],
            "environmentType": "VIDEO_PLAYER" if any(s.endswith("v") for s in sizes) else "BROWSER",
            "targeting": targeting, "missingCreatives": creatives == []}  # fmt: skip
        if cap:
            body["frequencyCaps"] = [
                {"maxImpressions": str(cap[0]), "timeAmount": str(cap[1]), "timeUnit": cap[2]}
            ]
        lid = self._add("lineItems", {**body, **raw})
        self.attached[lid.split("-")[1]] = (
            creatives if creatives is not None else [self.creative(s) for s in sizes]
        )
        return lid

    def rule(self, name: str, floor: float | None, units: list[str], **raw: Any) -> str:
        sub = {"cpmThresholdType": "FLOOR" if floor is not None else "OPTIMIZED"}
        price = {"cpmThreshold": {"currencyCode": self.currency, "units": str(int(floor)),
                                  "nanos": round((floor % 1) * 1e9)}} if floor is not None else {}  # fmt: skip
        return self._add("pricingRules", {
            "displayName": name, "status": "ACTIVE", "pricingSubrules": [{**sub, **price}],
            "targeting": {"inventoryTargeting": {"targetedAdUnits": [{"adUnit": self.raw(u)["name"]} for u in units]}},
            **raw})  # fmt: skip

    def prices(self, name: str, units: list[str], *subs: tuple[Any, ...], **raw: Any) -> str:
        """A rule with several prices: ``(id, who, cpm)`` or ``(id, who, cpm, type, more selectors)``.

        ``who``: "" for everything, "open"/"header"/"sdk"/"buyers" for a channel, "open:Kestrel" for a bidder,
        "google", "dv360" or "remnant"; join several with +."""
        sets = {"open": ("openBidders", "OPEN_BIDDER"), "header": ("headerBiddingBidders", "HEADER_BIDDER"),
                "sdk": ("sdkBidders", "SDK_BIDDER"), "buyers": ("authorizedBuyers", "AUTHORIZED_BUYER")}  # fmt: skip
        out = []
        for sid, who, cpm, *rest in subs:
            demand: dict[str, Any] = {}
            for w in filter(None, who.split("+")):
                kind, _, bidder = w.partition(":")
                if kind in sets:
                    chosen = demand.setdefault(sets[kind][0], {})
                    if bidder:
                        chosen.setdefault("bidders", []).append(self.bidder(bidder, sets[kind][1]))
                    else:
                        chosen["allSelected"] = True
                elif kind == "remnant":
                    demand["remnantLineItemsSelected"] = True
                else:
                    demand.setdefault("googleDemandTypes", []).append(
                        {"google": "GOOGLE_ADS", "dv360": "DISPLAY_VIDEO_360"}[kind]
                    )
            selector = ({"demandSelector": demand} if demand else {}) | (
                rest[1] if len(rest) > 1 else {}
            )
            sub = {
                "id": sid,
                "cpmThresholdType": rest[0] if rest else "FLOOR",
                "updateTime": "2026-11-01T00:00:00Z",
            }
            if cpm is not None:
                sub["cpmThreshold"] = {
                    "currencyCode": self.currency,
                    "units": str(int(cpm)),
                    "nanos": round((cpm % 1) * 1e9),
                }
            # Google sends the blank selectors too (seen on a real network).
            blank = {
                "categorySelector": {},
                "creativeFormatSelector": {},
                "durationSelector": {},
                "sizeSelector": {"targeted": True},
                "skippabilitySelector": {},
            }
            selector["demandSelector"] = {"remnantLineItemsSelected": False} | demand
            out.append(sub | {"candidateSelector": blank | selector})
        return self.rule(name, None, units, pricingSubrules=out, **raw)

    def bidder(self, name: str, kind: str = "OPEN_BIDDER") -> str:
        hit = next((b for b in self.items["bidders"] if b["displayName"] == name), None)
        if hit is None:
            hit = {
                "name": f"{N}/bidders/{700 + len(self.items['bidders'])}",
                "displayName": name,
                "buyerTypes": [kind],
            }
            self.items["bidders"].append(hit)
        return str(hit["name"])

    def utc(self, d: date, hh: int, mm: int) -> str:
        at = datetime.combine(d, time(hh, mm), ZoneInfo(self.tz)).astimezone(UTC)
        return at.strftime("%Y-%m-%dT%H:%M:%SZ")

    def changed(self, oid: str, offset: int, hh: int = 12) -> None:
        what = {"li": "LINE_ITEM", "cr": "CREATIVE", "ord": "ORDER", "au": "AD_UNIT"}[
            oid.split("-")[0]
        ]
        self.items["changeEvents"].append({
            "changeTime": self.utc(day(offset), hh, 0), "resourceType": what, "entityId": oid.split("-")[1],
            "user": f"{N}/users/42", "operationType": "UPDATE"})  # fmt: skip

    # ------------------------------------------------------------------ delivery
    def traffic(self, unit: str, per_day: float, days: tuple[int, int] = (-34, 0), country: str = "US",
                device: str = "Desktop") -> None:  # fmt: skip
        """Ad requests; impressions come from ``serve``."""
        for i in range(days[0], days[1] + 1):
            self.supply.append(self._where(unit, i, country, device) | {"requests": per_day})

    def serve(self, line: str, unit: str, per_day: float, days: tuple[int, int] = (-9, 0), cpm: float | None = None,
              country: str = "US", device: str = "Desktop", channel: str = "Ad server", buyer: str = "",
              viewable: float = 0.7, creative: str = "", **more: Any) -> None:  # fmt: skip
        raw = self.raw(line)
        order = next(o for o in self.items["orders"] if o["name"] == raw["order"])
        made = (
            self.raw(creative or self.attached[last(raw["name"])][0])
            if creative or self.attached[last(raw["name"])]
            else {"name": "x/0", "displayName": "-"}
        )
        rate = float(raw["rate"]["units"]) + raw["rate"]["nanos"] / 1e9 if cpm is None else cpm
        for i in range(days[0], days[1] + 1):
            self.facts.append(self._where(unit, i, country, device) | {
                "LINE_ITEM_NAME": raw["displayName"], "LINE_ITEM_ID": last(raw["name"]),
                "CREATIVE_ID": last(made["name"]), "CREATIVE_NAME": made["displayName"],
                "ORDER_NAME": order["displayName"], "ORDER_ID": last(order["name"]),
                "ADVERTISER_ID": last(order["advertiser"]), "DEMAND_CHANNEL_NAME": channel,
                "ADVERTISER_NAME": next(c["displayName"] for c in self.items["companies"]
                                        if c["name"] == order["advertiser"]),
                "YIELD_GROUP_BUYER_NAME": buyer, "imps": per_day, "revenue": per_day * rate / 1000,
                "clicks": per_day * 0.002, "measurable": per_day * 0.9, "viewable": per_day * 0.9 * viewable,
                **more})  # fmt: skip

    def _where(self, unit: str, offset: int, country: str, device: str) -> dict[str, Any]:
        name = self.raw(unit)["displayName"]
        return {"day": day(offset), "DATE": day(offset).strftime("%Y%m%d"), "AD_UNIT_ID": unit.split("-")[1],
                "AD_UNIT_NAME": name, "SITE": name.split("/")[0], "COUNTRY_CODE": country,
                "DEVICE_CATEGORY_NAME": device, "HOUR": "12", "RENDERED_CREATIVE_SIZE": "300 x 250"}  # fmt: skip

    # ------------------------------------------------------------------ invalid traffic
    def earned(self, month: str, name: str, total: float, cut: float | None = 0.0, currency: str = "",
               kind: str = "MANAGE_INVENTORY") -> None:  # fmt: skip
        """A child publisher's month in MCM; ``cut=None`` leaves the deduction out, as Google does before August 2020."""

        def m(x: float) -> dict[str, Any]:
            units, nanos = int(x), round((x - int(x)) * 1e9)
            return {"currencyCode": currency or self.currency, "units": str(units)} | (
                {"nanos": nanos} if nanos else {}
            )

        year, mon = map(int, month.split("-"))
        self.earnings.setdefault(month, []).append({
            "childDisplayName": name, "childPublisher": f"{N}/childPublishers/{sum(map(ord, name))}",
            "month": {"year": year, "month": mon, "day": 1}, "delegationType": kind, "totalEarnings": m(total),
            **({} if cut is None else {"deductions": m(cut)})})  # fmt: skip

    def child(self, name: str, status: str = "APPROVED") -> None:
        self.items["childPublishers"].append({"name": f"{N}/childPublishers/{sum(map(ord, name))}",
                                              "displayName": name, "approvalStatus": status})  # fmt: skip

    def source(
        self, site: str, label: str, imps: float, adx: float, on: date = date(2026, 10, 15)
    ) -> None:
        self.sources.append({"day": on, "SITE": site, "TRAFFIC_SOURCE_NAME": label, "IMPRESSIONS": imps,
                             "AD_EXCHANGE_IMPRESSIONS": imps / 2, "AD_EXCHANGE_REVENUE": adx})  # fmt: skip

    def requests(self, unit: str, total: float, bad: float, hbt: float = 0, med: float = 0,
                 on: date = date(2026, 10, 15)) -> None:  # fmt: skip
        self.navigator.append({"day": on, "AD_UNIT_NAME": unit, "ATN_TOTAL_AD_REQUESTS": total, "ATN_INVALID_AD_REQUESTS": bad,
                               "ATN_HBT_INVALID_AD_REQUESTS": hbt, "ATN_MEDIATION_INVALID_AD_REQUESTS": med})  # fmt: skip

    def flat(self, facts: list[dict[str, Any]], q: dict[str, Any]) -> list[dict[str, Any]]:
        lo, hi = (date(**q["dateRange"]["fixed"][k]) for k in ("startDate", "endDate"))
        sums: dict[tuple[str, ...], list[float]] = {}
        for f in facts:
            if lo <= f["day"] <= hi:
                row = sums.setdefault(
                    tuple(f[d] for d in q["dimensions"]), [0.0] * len(q["metrics"])
                )
                for i, m in enumerate(q["metrics"]):
                    row[i] += f[m]
        return [{"dimensionValues": [{"stringValue": k} for k in key], "metricValueGroups": [{"primaryValues": [
            {"doubleValue": v} if "REVENUE" in m else {"intValue": str(round(v))}
            for m, v in zip(q["metrics"], vals, strict=True)]}]} for key, vals in sums.items()]  # fmt: skip

    # ------------------------------------------------------------------ the server
    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "ads.google.com":
            self.soap_sent = request.content.decode()
            check_soap(self.soap_sent)
            tags = "".join(f"<{k}>{v}</{k}>" for k, v in self.soap.items())
            return httpx.Response(200, text=(
                '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
                f'<r xmlns="{fc.NS}"><rval>{tags}</rval></r></s:Body></s:Envelope>'))  # fmt: skip
        path = request.url.path.removeprefix("/v1/")
        rest = path.removeprefix(N).strip("/")
        body = json.loads(request.content) if request.content else {}
        if request.method == "POST" and not rest.startswith("reports"):
            self.sent.append((rest, body))
        if not rest:
            return ok(
                {
                    "name": N,
                    "displayName": "Test network",
                    "timeZone": self.tz,
                    "currencyCode": self.currency,
                }
            )
        if rest == "mcmEarnings:fetch":
            month = f"{int(request.url.params['month.year']):04d}-{int(request.url.params['month.month']):02d}"
            if code := self.refuse.get("mcm") or self.refuse.get(month):
                return no(code)
            return ok({"mcmEarnings": self.earnings[month]} if month in self.earnings else {})
        if rest == "childPublishers":
            if code := self.refuse.get("children"):
                return no(code)
            return ok(
                {"childPublishers": self.items["childPublishers"]}
                if self.items["childPublishers"]
                else {}
            )
        if rest == "reports":
            q = body["reportDefinition"]
            what = (
                "navigator"
                if q["reportType"] == "ADS_TRAFFIC_NAVIGATOR"
                else "sources"
                if "TRAFFIC_SOURCE_NAME" in q["dimensions"]
                else ""
            )
            if code := self.refuse.get(what):
                return no(code)
            self.reports.append(body["reportDefinition"])
            return ok({"name": f"{N}/reports/{len(self.reports)}"})
        if m := re.fullmatch(r"reports/(\d+):run", rest):
            result = {"reportResult": f"{N}/reports/{m[1]}/results/1"}
            return ok({"name": f"{N}/operations/reports/runs/1", "done": True, "response": result})
        if m := re.fullmatch(r"reports/(\d+)/results/1:fetchRows", rest):
            return ok({"rows": self.rows(self.reports[int(m[1]) - 1])})
        if rest == "geoTargets":
            return ok({"geoTargets": [{"name": f"{N}/geoTargets/{i}", "regionCode": c, "type": "COUNTRY"}
                                      for c, i in GEO.items()]})  # fmt: skip
        if m := re.fullmatch(r"lineItems/(\d+)/creatives", rest):
            return ok({"lineItemCreativeAssociations": [
                {"creative": self.raw(c)["name"], "status": "ACTIVE"} for c in self.attached[m[1]]]})  # fmt: skip
        if request.method == "PATCH":
            hit = next(x for x in self.items[rest.split("/")[0]] if x["name"] == path)
            hit |= {k: body[k] for k in request.url.params["updateMask"].split(",")}
            self.sent.append((rest, body))
            return ok(hit)
        if rest in PREFIX or rest in ("changeEvents", "bidders"):
            return ok({rest: self.items[rest]})
        if m := re.fullmatch(r"lineItems:batchUpdate", rest):
            return ok({"lineItems": []})
        hit = [x for v in self.items.values() for x in v if x.get("name") == path]
        return ok(hit[0]) if hit else httpx.Response(404, json={"error": {"status": "NOT_FOUND"}})

    def rows(self, q: dict[str, Any]) -> list[dict[str, Any]]:
        if q["reportType"] == "ADS_TRAFFIC_NAVIGATOR":
            return self.flat(self.navigator, q)
        if "TRAFFIC_SOURCE_NAME" in q["dimensions"]:
            return self.flat(self.sources, q)
        dims, metrics = q["dimensions"], q["metrics"]
        lo, hi = (date(**q["dateRange"]["fixed"][k]) for k in ("startDate", "endDate"))
        flt = {}
        for f in q["filters"]:
            f = f["fieldFilter"]
            if f["field"]["dimension"].endswith("_ID"):  # GAM refuses an id sent as text
                assert all("intValue" in v for v in f["values"]), "Value is invalid."
            flt[f["field"]["dimension"]] = {
                str(v.get("intValue", v.get("stringValue"))) for v in f["values"]
            }
        demand = bool(DEMAND & (set(dims) | set(flt)))
        assert not (demand and "AD_REQUESTS" in metrics), "GAM cannot split ad requests by demand"
        sums: dict[tuple[str, ...], dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for src in (self.facts,) if demand else (self.facts, self.supply):
            for f in src:
                if lo <= f["day"] <= hi and all(f[k] in v for k, v in flt.items()):
                    for k in (*COUNTS.values(), "revenue", "requests"):
                        sums[tuple(f[d] for d in dims)][k] += f.get(k, 0.0)
        return [{"dimensionValues": [{"intValue": v} if d in ("DATE", "HOUR") else {"stringValue": v}
                                     for d, v in zip(dims, key, strict=True)],
                 "metricValueGroups": [{"primaryValues": [
                     {"doubleValue": t["revenue"]} if m in ("REVENUE", "AD_SERVER_REVENUE_WITHOUT_CPD")
                     else {"doubleValue": 0.0} if m in HOURLY_REVENUE
                     else {"intValue": str(round(t[COUNTS.get(m, "requests")]))} for m in metrics]}]}
                for key, t in sums.items()]  # fmt: skip

    # ------------------------------------------------------------------ asking a tool
    def runtime(self, writes: bool = False) -> Runtime:
        gam = GamLiveConnector(
            "1234", lambda scopes: "tok", cache=ReportCache(), limiter=RateLimiter({"gam:api": (10**6, 1.0), "gam:report": (10**6, 1.0)}), sleep=lambda s: None,
            client=httpx.Client(transport=httpx.MockTransport(lambda r: check(r, self.handler(r)))),
            allow_writes=writes)  # fmt: skip
        return Runtime(connectors=[gam], guard=WriteGuard(enabled=writes, secret=b"k" * 32), cache=ReportCache(),
                       today_override=END + timedelta(days=1))  # fmt: skip

    def call(self, tool: str, **args: Any) -> dict[str, Any]:
        out = {t.name: t.fn for t in all_tools(PRODUCT, self.runtime())}[tool](**args)
        assert out["verdict"]
        json.dumps(out)
        return dict(out)


PREFIX = {"adUnits": "au", "orders": "ord", "lineItems": "li", "companies": "adv", "creatives": "cr",
          "pricingRules": "pr", "yieldGroups": "yg"}  # fmt: skip


def size(s: str) -> dict[str, int]:
    w, h = s.rstrip("v").split("x")
    return {"width": int(w), "height": int(h)}


def last(name: str) -> str:
    return name.rsplit("/", 1)[-1]


def ok(body: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json=body)


def no(status: int) -> httpx.Response:
    return httpx.Response(
        status, json={"error": {"status": "INVALID_ARGUMENT", "message": "An error occurred."}}
    )
