"""Random ad accounts for the known-answer tests, built without the demo world.

An account is a list of facts (day × ad unit × device × country × line item). Each test plants its own drops, partner
report errors and changes in it, so the right answer is known before any tool runs.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from openads_core.connectors.base import Connector
from openads_core.guard import WriteGuard
from openads_core.model import (
    ChangeEvent,
    Entity,
    EntityType,
    MetricRow,
    Money,
    Platform,
    Report,
    ReportQuery,
)
from openads_core.runtime import Runtime

END = date(2026, 11, 18)  # a Wednesday
DAYS = 80
SITES = ["alpine-daily", "tailspin-sports", "wingtip-recipes", "proseware-tech", "margies-travel"]
PARTNERS = ["Kestrel Exchange", "Google Ad Exchange", "Osprey Ads", "Lamna Bidder", "Coho SSP"]
COUNTRIES = {"US": 1.0, "GB": 0.8, "DE": 0.75, "AU": 0.7}
DIRECT = ["Trey Research", "Woodgrove Bank", "Adatum Video"]
HOURS = [2, 1, 1, 1, 1, 2, 3, 5, 6, 6, 6, 6, 7, 7, 6, 6, 6, 6, 6, 6, 5, 5, 4, 3]
ADDITIVE = ("requests", "impressions", "revenue", "bids", "wins", "errors", "timeouts", "clicks",
            "measurable_impressions", "viewable_impressions")  # fmt: skip


@dataclass
class Drop:
    """From `day` (offset from END) at `hour`, multiply delivery of the matching facts."""

    where: dict[str, str]
    day: int = 0
    hour: int = 0
    fill: float = 1.0
    ecpm: float = 1.0
    requests: float = 1.0
    timeouts: float = 1.0
    until: int = 0

    def factor(self, what: str, off: int, hour: int) -> float:
        started = off > self.day or (off == self.day and hour >= self.hour)
        return float(getattr(self, what)) if started and off <= self.until else 1.0


@dataclass
class Fact:
    dims: dict[str, str]
    day: date
    ids: dict[str, str]
    totals: dict[str, float]
    drops: list[Drop] = field(default_factory=list)


class Account(Connector):
    """Zero rows are left out of reports, as ad servers do."""

    is_demo = False

    def __init__(self, seed: int, drops: list[Drop] | None = None, *, platform: Platform = Platform.GAM,
                 currency: str = "USD", timezone: str = "America/New_York", noise: float = 0.03,
                 end: date = END, entities: list[Entity] | None = None) -> None:  # fmt: skip
        rnd = random.Random(seed)
        self.platform, self.currency, self.timezone, self.end = platform, currency, timezone, end
        self.account_id, self.account_name = f"acct-{seed}", f"Random account {seed}"
        self.drops = drops or []
        self.events: list[ChangeEvent] = []
        self.sites = rnd.sample(SITES, 4)
        self.partners = rnd.sample(PARTNERS, 4)
        self.units: list[dict[str, Any]] = []
        for i, s in enumerate(self.sites):
            for j, name in enumerate(("top", "side", "end")[: rnd.choice((2, 3))]):
                self.units.append({"id": f"u-{i}{j}", "name": f"{s}/{name}", "site": s,
                                   "requests": rnd.uniform(150_000, 300_000), "fill": rnd.uniform(0.6, 0.85),
                                   "format": "video" if rnd.random() < 0.3 else "display"})  # fmt: skip
        # line items: one per partner (programmatic) and one per direct advertiser
        self.lines: list[dict[str, Any]] = []
        for i, p in enumerate(self.partners):
            self.lines.append({"id": f"li-7{i}01", "name": f"{p} backfill", "partner": p, "adv": p, "order": "Backfill", "order_id": "ord-0",
                               "channel": "Ad Exchange", "ecpm": rnd.uniform(1.5, 4.0),
                               "weight": rnd.uniform(0.8, 1.2)})  # fmt: skip
        for i, a in enumerate(DIRECT):
            self.lines.append({"id": f"li-8{i}01", "name": f"{a} autumn campaign", "partner": "Direct", "adv": a,
                               "order": f"{a} 2026", "order_id": f"ord-{i + 1}", "channel": "Ad server", "ecpm": rnd.uniform(5, 9),
                               "weight": 0.12})  # fmt: skip
        self.ents = entities if entities is not None else self._entities()
        self.facts, self.supply = [], []
        self._build(rnd, noise)

    def _entities(self) -> list[Entity]:
        out = [Entity(id=ln["id"], platform=self.platform, name=ln["name"],
                      type=EntityType.LINE_ITEM if self.platform == Platform.GAM else EntityType.DEMAND_TAG,
                      attributes={"advertiser": ln["adv"], "demand_partner": ln["partner"]})
               for ln in self.lines]  # fmt: skip
        kind = EntityType.AD_UNIT if self.platform == Platform.GAM else EntityType.SUPPLY_TAG
        return out + [
            Entity(id=u["id"], platform=self.platform, type=kind, name=u["name"])
            for u in self.units
        ]

    def _build(self, rnd: random.Random, noise: float) -> None:
        self.facts: list[Fact] = []
        self.supply: list[Fact] = []

        def wobble() -> float:
            return 1 + rnd.uniform(-noise, noise)

        weight = sum(ln["weight"] for ln in self.lines)
        for i in range(DAYS):
            d = self.end - timedelta(days=DAYS - 1 - i)
            week = 0.8 if d.weekday() >= 5 else 1.0
            for u in self.units:
                for dev, ds in (("desktop", 0.45), ("mobile", 0.55)):
                    for c, mult in COUNTRIES.items():
                        dims = {"site": u["site"], "ad_unit": u["name"], "device": dev, "country": c,
                                "format": u["format"], "platform": self.platform.value}  # fmt: skip
                        base = u["requests"] * week * ds * 0.25 * wobble()
                        sup = Fact(dims, d, {"ad_unit": u["id"]}, dict.fromkeys(ADDITIVE, 0.0))
                        sup.drops = [
                            x
                            for x in self.drops
                            if all(dims.get(k) == v for k, v in x.where.items())
                        ]
                        sup.totals["requests"] = base * self._day(sup.drops, "requests", d)
                        for ln in self.lines:
                            ld = {**dims, "demand": ln["name"], "demand_partner": ln["partner"],
                                  "advertiser": ln["adv"], "order": ln["order"], "demand_channel": ln["channel"]}  # fmt: skip
                            hit = [
                                x
                                for x in self.drops
                                if all(ld.get(k) == v for k, v in x.where.items())
                            ]
                            shown = base * u["fill"] * ln["weight"] / weight * wobble()
                            imps = shown * self._day(hit, "requests fill", d)
                            rev = (
                                shown
                                * ln["ecpm"]
                                * mult
                                * wobble()
                                * self._day(hit, "requests fill ecpm", d)
                                / 1000
                            )
                            t = {"requests": base * self._day(hit, "requests", d), "impressions": imps, "revenue": rev,
                                 "bids": 0.0 if ln["partner"] == "Direct" else base * 0.5,
                                 "wins": 0.0 if ln["partner"] == "Direct" else imps, "errors": 0.0,
                                 "timeouts": base * 0.02 * self._day(hit, "timeouts", d), "clicks": imps * 0.001,
                                 "measurable_impressions": imps * 0.9, "viewable_impressions": imps * 0.9 * 0.72}  # fmt: skip
                            self.facts.append(
                                Fact(
                                    ld,
                                    d,
                                    {
                                        "ad_unit": u["id"],
                                        "demand": ln["id"],
                                        "order": ln["order_id"],
                                    },
                                    t,
                                    hit,
                                )
                            )
                            for k in ADDITIVE[1:]:
                                sup.totals[k] += t[k]
                        self.supply.append(sup)

    def _day(self, hit: list[Drop], what: str, d: date) -> float:
        off = (d - self.end).days
        return (
            sum(w * self._hour(hit, what, off, h) for h, w in enumerate(HOURS)) / sum(HOURS)
            if hit
            else 1.0
        )

    @staticmethod
    def _hour(hit: list[Drop], what: str, off: int, h: int) -> float:
        f = 1.0
        for x in hit:
            for w in what.split():
                f *= x.factor(w, off, h)
        return f

    # --------------------------------------------------------------- the connector
    def report(self, query: ReportQuery) -> Report:
        dims = [d.value for d in query.dimensions]
        demand = {"demand", "demand_partner", "advertiser", "order", "demand_channel"}
        used = set(dims) | {k.value for k in query.filters}
        src = self.facts if used & demand or "hour" in dims else self.supply
        flt = {k.value: {x.lower() for x in v} for k, v in query.filters.items()}
        sums: dict[tuple[str, ...], dict[str, float]] = defaultdict(
            lambda: dict.fromkeys(ADDITIVE, 0.0)
        )
        for f in src:
            if not query.start_date <= f.day <= query.end_date:
                continue
            if any(
                f.dims[k].lower() not in v and f.ids.get(k, "") not in v for k, v in flt.items()
            ):
                continue
            for h in range(24) if "hour" in dims else (None,):
                row = {**f.dims, "date": f.day.isoformat(), "hour": f"{h or 0:02d}"}
                share = 1.0
                if h is not None:
                    off = (f.day - self.end).days
                    whole = self._day(f.drops, "requests fill ecpm", f.day) * sum(HOURS)
                    share = (
                        HOURS[h] * self._hour(f.drops, "requests fill ecpm", off, h) / whole
                        if whole
                        else 0.0
                    )
                bucket = sums[tuple(row[d] for d in dims)]
                for k in ADDITIVE:
                    bucket[k] += f.totals[k] * share
        rows = [
            MetricRow(dimensions=dict(zip(dims, key, strict=True)),
                      revenue=Money(amount=t["revenue"], currency=self.currency),
                      **{k: v for k, v in t.items() if k != "revenue"})
            for key, t in sorted(sums.items())
            if t["requests"] or t["impressions"]
        ]  # fmt: skip
        return Report(platform=self.platform, account_id=self.account_id, query=query, rows=rows,
                      currency=self.currency, timezone=self.timezone)  # fmt: skip

    def entities(
        self, entity_type: EntityType | None = None, search: str | None = None
    ) -> list[Entity]:
        s = (search or "").lower()
        return [
            e
            for e in self.ents
            if entity_type in (None, e.type) and (s in e.name.lower() or s == e.id)
        ]

    def changes(self, start: datetime, end: datetime) -> list[ChangeEvent]:
        return [e for e in self.events if start <= e.at <= end]

    # --------------------------------------------------------------- helpers for the tests
    def change(self, entity_id: str, day: int, hh: int, mm: int = 0, fld: str = "targeting",
               old: str = "a", new: str = "b") -> Account:  # fmt: skip
        ent = next(e for e in self.ents if e.id == entity_id)
        self.events.append(ChangeEvent(
            at=datetime.combine(self.end + timedelta(days=day), time(hh, mm), ZoneInfo(self.timezone)),
            platform=self.platform, account_id=self.account_id, entity_type=ent.type, entity_id=ent.id,
            entity_name=ent.name, user="ops@acme-publishing.example", action="update", field=fld, old_value=old,
            new_value=new))  # fmt: skip
        return self

    def total(self, what: str, start: int = 0, end: int = 0, **where: str) -> float:
        """Sum of a measure over day offsets, straight from the facts (demand facts when the filter needs them)."""
        src = self.facts if set(where) & {"demand_partner", "demand", "advertiser"} else self.supply
        return sum(f.totals[what] for f in src
                   if start <= (f.day - self.end).days <= end and all(f.dims[k] == v for k, v in where.items()))  # fmt: skip


def runtime(*accounts: Account, home: Path | None = None) -> Runtime:
    guard = WriteGuard(enabled=False, secret=b"k" * 32)
    return Runtime(
        connectors=list(accounts),
        guard=guard,
        today_override=accounts[0].end + timedelta(days=1),
        home=home,
    )
