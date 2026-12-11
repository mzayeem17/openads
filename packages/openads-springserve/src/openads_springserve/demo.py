"""Demo SpringServe account: the shared demo world, plus answers in SpringServe's own names."""

from __future__ import annotations

from datetime import date
from typing import Any

from openads_core.cache import ReportCache
from openads_core.config import Settings
from openads_core.connectors.base import Connector, ConnectorError
from openads_core.connectors.demo.connector import DemoConnector
from openads_core.model import Dimension, EntityType, Platform, ReportQuery

from openads_springserve.vocab import DEVICE_IDS, FILTER_TO_SS, METRIC_FROM_ROW, SS_TO_DIM


class SpringServeDemoConnector(DemoConnector):
    """The demo SpringServe account."""

    def __init__(self, end_date: date | None = None) -> None:
        super().__init__(Platform.SPRINGSERVE, end_date)

    def native_report(
        self,
        start: date,
        end: date,
        dimensions: list[str],
        metrics: list[str],
        filters: dict[str, list[str]] | None = None,
        interval: str = "day",
    ) -> dict[str, Any]:
        """Answer a SpringServe-style report from the demo data, in SpringServe's names."""
        dims: list[Dimension] = []
        for d in dimensions:
            if d not in SS_TO_DIM:
                raise ConnectorError(
                    f"dimension {d!r} is not in the demo data; demo supports "
                    f"{sorted(SS_TO_DIM)} (live SpringServe supports all of its dimensions)"
                )
            dims.append(SS_TO_DIM[d])
        if interval == "day":
            dims.insert(0, Dimension.DATE)
        elif interval == "hour":
            dims.insert(0, Dimension.HOUR)
        elif interval != "cumulative":
            raise ConnectorError("interval must be day, hour or cumulative")
        ss_filter_to_dim = {v: k for k, v in FILTER_TO_SS.items()}
        flt: dict[Dimension, list[str]] = {}
        for k, vals in (filters or {}).items():
            if k not in ss_filter_to_dim:
                raise ConnectorError(
                    f"filter {k!r} is not supported; use {sorted(ss_filter_to_dim)}"
                )
            dim = ss_filter_to_dim[k]
            if dim == Dimension.DEVICE:
                vals = [DEVICE_IDS.get(int(v), str(v)) if str(v).isdigit() else v for v in vals]
            if dim == Dimension.SITE:
                vals = [str(v).removeprefix("site-") for v in vals]
            flt[dim] = [str(v) for v in vals]
        rep = self.report(
            ReportQuery(
                start_date=start, end_date=end, dimensions=dims, filters=flt, timezone=self.timezone
            )
        )
        notes = list(rep.notes)
        unknown = [m for m in metrics if m not in METRIC_FROM_ROW]
        if unknown:
            notes.append(f"not available in demo data: {unknown}")
        ids = {(e.type, e.name): e.id for e in self._entities}
        rows = []
        for r in rep.rows:
            out: dict[str, Any] = {}
            if interval == "day":
                out["date"] = r.dimensions["date"]
            elif interval == "hour":
                out["hour"] = r.dimensions["hour"]
            for native, dim in zip(
                dimensions, dims[1:] if interval != "cumulative" else dims, strict=True
            ):
                val = r.dimensions[dim.value]
                out[native] = self._native_id(native, val, ids)
                if native.endswith("_id") and out[native] != val:
                    out[native.removesuffix("_id") + "_name"] = val
            for m in metrics:
                if m in METRIC_FROM_ROW:
                    v = METRIC_FROM_ROW[m](r)
                    out[m] = None if v is None else round(v, 6)
            rows.append(out)
        return {"rows": rows, "timezone": self.timezone, "notes": notes, "cached": False}

    @staticmethod
    def _native_id(native: str, val: str, ids: dict[tuple[EntityType, str], str]) -> str:
        if native == "supply_tag_id":
            return ids.get((EntityType.SUPPLY_TAG, val), val)
        if native == "demand_tag_id":
            return ids.get((EntityType.DEMAND_TAG, val), val)
        if native == "demand_partner_id":
            return ids.get((EntityType.DEMAND_PARTNER, val), val)
        if native == "supply_partner_id":
            return f"site-{val}"
        if native == "device_id":
            return {"desktop": "1", "mobile": "2", "tablet": "3", "ctv": "7"}.get(val, "0")
        return val


def demo_factory(settings: Settings, cache: ReportCache) -> list[Connector]:
    return [SpringServeDemoConnector(settings.demo_end_date)]
