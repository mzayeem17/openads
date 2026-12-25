"""Known answers for the shared tools, on random accounts the code was not built around.

Each case plants a fault (or none) in an account from `worlds.py`, or writes a small partner report by hand, and returns
(what the tool said, what is true). The true side comes from the planted fault or from arithmetic on the raw facts, and
was written before the tool ran. `HELD_BACK` was first run after the bugs found by `FIRST` were fixed.
scripts/scorecard.py turns the results into the confidence score.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

import pytest
from conftest import PRODUCT
from worlds import COUNTRIES, END, HOURS, Account, Drop, runtime

from openads_core.connectors.base import UnsupportedError
from openads_core.files import csv_rows
from openads_core.model import Dimension, Entity, EntityType, Platform, Report, ReportQuery
from openads_core.reconcile.importer import normalise_country
from openads_core.tools import all_tools

Pair = tuple[Any, Any]
FIRST: dict[str, Callable[[], Pair]] = {}
HELD_BACK: dict[str, Callable[[], Pair]] = {}


def first(fn: Callable[[], Pair]) -> Callable[[], Pair]:
    FIRST[fn.__name__] = fn
    return fn


def held(fn: Callable[[], Pair]) -> Callable[[], Pair]:
    HELD_BACK[fn.__name__] = fn
    return fn


def call(tool: str, *accounts: Account, **kw: Any) -> dict[str, Any]:
    out: dict[str, Any] = {t.name: t for t in all_tools(PRODUCT, runtime(*accounts))}[tool].fn(**kw)
    return out


@lru_cache(maxsize=8)
def plain(seed: int, **kw: Any) -> Account:
    """An account with nothing planted (shared between cases, so never add changes to it)."""
    return Account(seed, **kw)


def near(x: float, rel: float = 0.0, places: float = 0.011) -> Any:
    return pytest.approx(x, rel=rel or 1e-9, abs=places)


# --------------------------------------------------------------------------------- revenue drops


def diagnose(a: Account, *, cause: bool = True, **kw: Any) -> dict[str, Any]:
    r = call("diagnose_revenue_drop", a, **kw)
    top = r.get("changes") or []
    out = {
        "where": {w["dimension"]: w["value"] for w in r.get("where", [])},
        "day": r["started_on"],
        "hour": r.get("started_at_hour"),
        "driver": r["bridge_vs_baseline"]["main_driver"],
    }
    if cause:
        out["cause"] = top[0]["entity_id"] if top and "Most likely cause" in r["verdict"] else None
    return out


def truth(
    where: dict[str, str], day: int = 0, hour: int | None = 0, driver: str = "fill", **kw: Any
) -> dict[str, Any]:
    return {
        "where": where,
        "day": (END + timedelta(days=day)).isoformat(),
        "hour": hour,
        "driver": driver,
        **kw,
    }


@first
def drop_partner_on_one_site_with_its_change() -> Pair:
    base = plain(1)
    where = {"site": base.sites[0], "demand_partner": base.partners[1]}
    a = Account(1, [Drop(where, hour=9, fill=0.1)])
    a.change("li-7101", 0, 8, 45).change("li-7301", 0, 8, 50).change("li-8001", -1, 15)
    return diagnose(a), truth(where, hour=9, cause="li-7101")


@first
def drop_whole_partner() -> Pair:
    where = {"demand_partner": plain(2).partners[0]}
    a = Account(2, [Drop(where, hour=13, fill=0.05)]).change("li-7001", 0, 12, 30)
    return diagnose(a), truth(where, hour=13, cause="li-7001")


@first
def drop_site_requests_from_midnight_no_change() -> Pair:
    where = {"site": plain(3).sites[1]}
    return diagnose(Account(3, [Drop(where, requests=0.3)])), truth(
        where, driver="requests", cause=None
    )


@first
def drop_one_country() -> Pair:
    return diagnose(Account(4, [Drop({"country": "GB"}, fill=0.2)])), truth(
        {"country": "GB"}, cause=None
    )


@first
def drop_one_device_ecpm() -> Pair:
    return (
        diagnose(Account(5, [Drop({"device": "mobile"}, hour=7, ecpm=0.5)])),
        truth({"device": "mobile"}, hour=7, driver="ecpm", cause=None),
    )


@first
def drop_partner_on_one_device() -> Pair:
    where = {"demand_partner": plain(6).partners[2], "device": "desktop"}
    a = Account(6, [Drop(where, hour=10, fill=0.05)]).change("li-7201", 0, 9, 40)
    return diagnose(a), truth(where, hour=10, cause="li-7201")


@first
def drop_started_three_days_ago() -> Pair:
    where = {"site": plain(7).sites[2]}
    a = Account(7, [Drop(where, day=-3, hour=14, requests=0.25)])
    return diagnose(a), truth(where, -3, 14, "requests", cause=None)


@first
def drop_started_late_the_evening_before() -> Pair:
    where = {"demand_partner": plain(8).partners[3]}
    a = Account(8, [Drop(where, day=-1, hour=21, fill=0.1)]).change("li-7301", -1, 20, 50)
    return diagnose(a), truth(where, -1, 21, cause="li-7301")


@first
def drop_one_ad_unit() -> Pair:
    base = plain(9)
    unit = base.units[0]
    got = diagnose(Account(9, [Drop({"ad_unit": unit["name"]}, hour=8, requests=0.05)]))
    # Naming the site first is right too: the unit is what matters.
    got["where"].pop("site", None)
    return got, truth({"ad_unit": unit["name"]}, hour=8, driver="requests", cause=None)


@first
def drop_change_after_the_start_is_not_the_cause() -> Pair:
    where = {"demand_partner": plain(10).partners[1]}
    a = Account(10, [Drop(where, hour=6, fill=0.1)]).change("li-7101", 0, 11, 0)
    return diagnose(a), truth(where, hour=6, cause=None)


@first
def drop_partner_dark_all_day() -> Pair:
    where = {"demand_partner": plain(11).partners[0]}
    return diagnose(Account(11, [Drop(where, requests=0)])), truth(where, cause=None)


@first
def drop_everywhere_has_no_single_place() -> Pair:
    return (
        diagnose(Account(12, [Drop({}, hour=12, ecpm=0.6)])),
        truth({}, hour=12, driver="ecpm", cause=None),
    )


@first
def drop_on_an_older_day() -> Pair:
    where = {"site": plain(13).sites[0]}
    a = Account(13, [Drop(where, day=-9, hour=0, requests=0.2, until=-9)])
    day = (END - timedelta(days=9)).isoformat()
    return diagnose(a, day=day), truth(where, -9, driver="requests", cause=None)


@first
def clean_day_is_not_an_anomaly() -> Pair:
    return [call("diagnose_revenue_drop", plain(s))["is_anomaly"] for s in (14, 15, 16)], [
        False
    ] * 3


@first
def growth_is_not_a_drop() -> Pair:
    r = call("diagnose_revenue_drop", Account(17, [Drop({}, ecpm=1.4)]))
    return (r["drop"], "No revenue drop" in r["verdict"]), (False, True)


@first
def drop_in_one_of_two_accounts() -> Pair:
    where = {"site": plain(18).sites[0]}
    bad = Account(18, [Drop(where, requests=0.2)], platform=Platform.SPRINGSERVE, currency="EUR")
    r = call("diagnose_revenue_drop", plain(19), bad)
    lost = bad.total("revenue") - sum(bad.total("revenue", -7 * k, -7 * k) for k in range(1, 5)) / 4
    return (
        (r["platform"], r["actual_revenue"]["currency"], r["gap"]),
        ("springserve", "EUR", near(lost)),
    )


# --------------------------------------------------------------------------------- anomalies


def flags(a: Account, **kw: Any) -> set[tuple[str, ...]]:
    dim = kw.get("dimension")
    out = call("detect_anomalies", a, **kw)["anomalies"]
    return {
        (*((f[dim],) if dim else ()), f["metric"], "down" if f["change"] < 0 else "up") for f in out
    }


@first
def anomaly_partner_fill() -> Pair:
    p = plain(20).partners[2]
    a = Account(20, [Drop({"demand_partner": p}, fill=0.4)])
    return flags(a, dimension="demand_partner"), {(p, "revenue", "down"), (p, "fill_rate", "down")}


@first
def anomaly_partner_went_dark() -> Pair:
    p = plain(21).partners[1]
    a = Account(21, [Drop({"demand_partner": p}, requests=0)])
    got = flags(a, dimension="demand_partner", metrics=["revenue", "requests"])
    return got, {(p, "revenue", "down"), (p, "requests", "down")}


@first
def anomaly_site_requests_and_revenue() -> Pair:
    s = plain(22).sites[3]
    a = Account(22, [Drop({"site": s}, requests=0.5)])
    return flags(a, dimension="site"), {(s, "revenue", "down"), (s, "requests", "down")}


@first
def anomaly_none_on_clean_accounts() -> Pair:
    return [flags(plain(s), dimension=d) for s in (14, 15) for d in ("site", "device")], [set()] * 4


@first
def anomaly_weekend_is_not_a_drop() -> Pair:
    return flags(plain(16), day="2026-11-15"), set()


@first
def anomaly_ecpm_up() -> Pair:
    a = Account(23, [Drop({"country": "US"}, ecpm=1.6)])
    return flags(a, dimension="country"), {("US", "revenue", "up"), ("US", "ecpm", "up")}


# --------------------------------------------------------------------------------- totals


@first
def totals_revenue_summary() -> Pair:
    a = plain(24)
    r = call("revenue_summary", a, start_date="last_7_days")["by_platform"][0]
    rev, prev = a.total("revenue", -6), a.total("revenue", -13, -7)
    imps, req = a.total("impressions", -6), a.total("requests", -6)
    got = (
        r["current"]["revenue"]["amount"], r["current"]["impressions"], r["current"]["fill_rate"],
        r["current"]["ecpm"]["amount"], r["current"]["rpm"]["amount"], r["change"]["revenue"],
    )  # fmt: skip
    return got, (near(rev), round(imps), near(imps / req, places=1e-4), near(rev / imps * 1000),
                 near(rev / req * 1000), near(rev / prev - 1, places=1e-4))  # fmt: skip


@first
def totals_two_currencies_are_not_added() -> Pair:
    r = call("revenue_summary", plain(24), plain(25, platform=Platform.SPRINGSERVE, currency="GBP"))
    return ("total" in r, [p["current"]["revenue"]["currency"] for p in r["by_platform"]]), (
        False,
        ["USD", "GBP"],
    )


@first
def totals_run_report_by_two_dimensions() -> Pair:
    a = plain(26)
    r = call(
        "run_report",
        a,
        start_date="2026-11-10",
        end_date="2026-11-12",
        dimensions=["site", "device"],
    )
    got = {(x["site"], x["device"]): x["revenue"]["amount"] for x in r["rows"]}
    return got, {(s, d): near(a.total("revenue", -8, -6, site=s, device=d))
                 for s in a.sites for d in ("desktop", "mobile")}  # fmt: skip


@first
def totals_bridge_by_country_adds_up() -> Pair:
    a = plain(27)
    r = call("revenue_bridge", a, compare="previous_week", by="country")["bridges"][0]
    got = {x["country"]: x["change"]["amount"] for x in r["by_country"]}
    parts = [r["total"][k]["amount"] for k in ("requests_effect", "fill_effect", "ecpm_effect")]
    want = {
        c: near(a.total("revenue", country=c) - a.total("revenue", -7, -7, country=c))
        for c in COUNTRIES
    }
    return (got, sum(parts)), (
        want,
        near(a.total("revenue") - a.total("revenue", -7, -7), places=0.02),
    )


@first
def totals_yesterday_as_start_and_end() -> Pair:
    r = call("revenue_summary", plain(24), start_date="yesterday", end_date="yesterday")
    return (r["period"]["start"], r["period"]["end"]), ("2026-11-18", "2026-11-18")


@first
def totals_this_month_on_the_first() -> Pair:
    a = plain(28, end=date(2026, 10, 31))
    r = call("change_history", a, start_date="this_month")
    return "2026-11-01" in r["verdict"], True


@first
def totals_unknown_sort_is_refused() -> Pair:
    try:
        call("run_report", plain(24), dimensions=["site"], sort_by="profit")
    except ValueError as exc:
        return "sort_by" in str(exc), True
    return "accepted", True


# --------------------------------------------------------------------------------- partner reports

Row = dict[str, Any]


def partner_rows(
    a: Account, days: int = 21, ids: Iterable[str] = ("li-8001", "li-8101", "li-8201")
) -> list[Row]:
    """What the ad server counted, per line item, day, device and country."""
    out: dict[tuple[str, ...], Row] = {}
    for f in a.facts:
        if f.ids["demand"] not in ids or not -days < (f.day - a.end).days <= 0:
            continue
        key = (f.ids["demand"], f.day.isoformat(), f.dims["device"], f.dims["country"])
        r = out.setdefault(key, {"id": key[0], "name": f.dims["demand"], "date": f.day, "device": key[2],
                                 "country": key[3], "imps": 0.0, "spend": 0.0, "viewable": 0.0})  # fmt: skip
        r["imps"] += f.totals["impressions"]
        r["spend"] += f.totals["revenue"]
        r["viewable"] += f.totals["viewable_impressions"]
    return list(out.values())


def scale(rows: list[Row], by: Callable[[Row], float], *, spend: bool = True) -> list[Row]:
    return [
        {**r, "imps": r["imps"] * by(r), "spend": r["spend"] * (by(r) if spend else 1)}
        for r in rows
    ]


def to_csv(rows: list[Row], cols: dict[str, Callable[[Row], Any]], sep: str = ",") -> str:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=sep)
    w.writerow(cols)
    w.writerows([fn(r) for fn in cols.values()] for r in rows)
    return buf.getvalue()


USUAL: dict[str, Callable[[Row], Any]] = {
    "Date": lambda r: r["date"].isoformat(),
    "Line item ID": lambda r: r["id"],
    "Device": lambda r: r["device"],
    "Country": lambda r: r["country"],
    "Impressions": lambda r: round(r["imps"]),
    "Spend": lambda r: f"{r['spend']:.2f}",
}


def without(*names: str) -> dict[str, Callable[[Row], Any]]:
    return {k: v for k, v in USUAL.items() if k not in names}


def verdicts(a: Account, report: str, **kw: Any) -> dict[str, str]:
    """Line item → its first likely cause, or its status when no cause is given."""
    out = call("reconcile_delivery", a, report=report, **kw)
    return {
        i["id"]: i["likely_causes"][0]["cause"] if i["likely_causes"] else i["status"]
        for i in out["items"]
    }


OK = "within threshold"
CLEAN = {"li-8001": OK, "li-8101": OK, "li-8201": OK}


@first
def partner_agrees() -> Pair:
    a = plain(30)
    rows = scale(partner_rows(a), lambda r: 0.985)
    return verdicts(a, to_csv(rows, USUAL)), CLEAN


@first
def partner_counts_rendered_on_mobile() -> Pair:
    a = plain(31)
    rows = scale(
        partner_rows(a),
        lambda r: 0.72 if r["id"] == "li-8101" and r["device"] == "mobile" else 0.99,
    )
    return verdicts(a, to_csv(rows, USUAL)), {**CLEAN, "li-8101": "counting_method"}


def utc_days(rows: list[Row], hours: int, line: str) -> list[Row]:
    """The same delivery, with the last `hours` hours of each local day booked on the next day."""
    share = sum(HOURS[-hours:]) / sum(HOURS)
    out = {(r["id"], r["date"], r["device"], r["country"]): dict(r) for r in rows}
    for r in rows:
        if r["id"] != line:
            continue
        here = out[r["id"], r["date"], r["device"], r["country"]]
        nxt = out.get((r["id"], r["date"] + timedelta(days=1), r["device"], r["country"]))
        for k in ("imps", "spend"):
            here[k] -= r[k] * share
            if nxt:
                nxt[k] += r[k] * share
    return list(out.values())


@first
def partner_reports_in_utc() -> Pair:
    a = plain(32)
    rows = utc_days(partner_rows(a), 5, "li-8001")
    return verdicts(a, to_csv(rows, USUAL)), {**CLEAN, "li-8001": "time_zone"}


@first
def partner_removes_invalid_traffic() -> Pair:
    a = plain(33)
    cols = {**without("Impressions"), "Net impressions": lambda r: round(r["imps"] * 0.86),
            "IVT impressions": lambda r: round(r["imps"] * 0.14)}  # fmt: skip
    rows = [r for r in partner_rows(a) if r["id"] == "li-8201"]
    return verdicts(
        a, to_csv(scale(rows, lambda r: 1), {**cols, "Spend": lambda r: f"{r['spend'] * 0.86:.2f}"})
    ), {"li-8201": "ivt_filtering"}


@first
def partner_tracker_broke_on_a_day() -> Pair:
    a = plain(34)
    broke = END - timedelta(days=6)
    rows = scale(
        partner_rows(a), lambda r: 0.4 if r["id"] == "li-8001" and r["date"] >= broke else 1.0
    )
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL))
    item = next(i for i in out["items"] if i["id"] == "li-8001")
    top = item["likely_causes"][0]
    return (top["cause"], top["details"].get("onset")), ("sudden_change", broke.isoformat())


@first
def partner_report_misses_three_days() -> Pair:
    a = plain(35)
    gone = {END - timedelta(days=k) for k in (4, 5, 6)}
    rows = [r for r in partner_rows(a) if r["id"] != "li-8101" or r["date"] not in gone]
    return verdicts(a, to_csv(rows, USUAL)), {**CLEAN, "li-8101": "missing_days"}


@first
def partner_counts_viewable_only() -> Pair:
    a = plain(36)
    rows = [{**r, "imps": r["viewable"]} if r["id"] == "li-8201" else r for r in partner_rows(a)]
    return verdicts(a, to_csv(rows, without("Spend"))), {**CLEAN, "li-8201": "viewability"}


@first
def partner_places_users_in_other_countries() -> Pair:
    a = plain(37)
    move = {"GB": 1.35, "DE": 0.65}
    rows = scale(
        partner_rows(a), lambda r: move.get(r["country"], 1.0) if r["id"] == "li-8001" else 1.0
    )
    out = call("reconcile_delivery", a, report=to_csv(rows, without("Spend")))
    item = next(i for i in out["items"] if i["id"] == "li-8001")
    return {s["slice"] for s in item["flagged_slices"]}, {"country=GB", "country=DE"}


@first
def partner_pays_net_of_fees() -> Pair:
    a = plain(38)
    rows = [{**r, "spend": r["spend"] * 0.8, "imps": r["imps"] * 0.95} for r in partner_rows(a)]
    return verdicts(a, to_csv(rows, USUAL)), dict.fromkeys(CLEAN, "pricing")


@first
def partner_steady_gap_everywhere() -> Pair:
    a = plain(39)
    rows = scale(partner_rows(a), lambda r: 0.8 if r["id"] == "li-8101" else 1.0)
    return verdicts(a, to_csv(rows, USUAL)), {**CLEAN, "li-8101": "methodology"}


@first
def partner_counts_more() -> Pair:
    a = plain(40)
    rows = scale(partner_rows(a), lambda r: 1.25 if r["id"] == "li-8001" else 1.0)
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL))
    return {i["id"]: i["status"] for i in out["items"]}, {**CLEAN, "li-8001": "partner higher"}


@first
def partner_line_that_is_not_on_the_ad_server() -> Pair:
    a = plain(41)
    rows = [
        *partner_rows(a),
        {**partner_rows(a)[0], "id": "zz-999", "name": "Northwind Bikes spring", "imps": 5000},
    ]
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL))
    return [u["partner_row"] for u in out["unmatched_partner_items"]], ["zz-999"]


@first
def report_with_comma_decimals_and_semicolons() -> Pair:
    a = plain(42)

    def eu(x: float, places: int) -> str:
        return f"{x:,.{places}f}".translate(str.maketrans(",.", ".,"))

    cols = {**without("Impressions", "Spend"), "Impressions": lambda r: eu(r["imps"], 0),
            "Spend": lambda r: eu(r["spend"], 2)}  # fmt: skip
    rows = [{**r, "imps": r["imps"] * 40, "spend": r["spend"] * 40} for r in partner_rows(a)]
    out = call("reconcile_delivery", a, report=to_csv(rows, cols, ";"))
    want = {
        ln: near(40 * sum(r["spend"] for r in partner_rows(a) if r["id"] == ln), places=2)
        for ln in CLEAN
    }
    return {i["id"]: i["partner_spend"] for i in out["items"]}, want


@first
def report_with_dotted_dates() -> Pair:
    a = plain(43, end=date(2026, 11, 12))
    cols = {"Datum/Date": lambda r: r["date"].strftime("%d.%m.%Y"), **without("Date")}
    out = call("reconcile_delivery", a, report=to_csv(partner_rows(a, days=10), cols))
    return (out["period"]["start"], out["period"]["end"]), ("2026-11-03", "2026-11-12")


@first
def report_with_written_dates() -> Pair:
    a = plain(44)
    cols = {**USUAL, "Date": lambda r: r["date"].strftime("%d %B %Y")}
    return verdicts(a, to_csv(partner_rows(a), cols)), CLEAN


@first
def report_with_title_lines_and_a_total() -> Pair:
    a = plain(45)
    rows = partner_rows(a)
    text = "Delivery report\nCreated 2026-11-19\n\n" + to_csv(rows, USUAL)
    text += f"Grand Total:,,,,{round(sum(r['imps'] for r in rows))},1.00\n"
    out = call("reconcile_delivery", a, report=text)
    return ({i["id"]: i["status"] for i in out["items"]}, out["unmatched_partner_items"]), (
        CLEAN,
        [],
    )


@first
def report_total_line_without_dates() -> Pair:
    a = plain(45)
    text = "Line item ID,Line item,Impressions\n"
    for ln in CLEAN:
        rows = [r for r in partner_rows(a, 30) if r["id"] == ln]
        text += f"{ln},{rows[0]['name']},{round(sum(r['imps'] for r in rows))}\n"
    out = call("reconcile_delivery", a, report=text + "-,Total,999999\n")
    return out["unmatched_partner_items"], []


@first
def report_spend_with_currency_codes() -> Pair:
    a = plain(46, currency="EUR")
    cols = {**USUAL, "Spend": lambda r: f"EUR {r['spend']:.2f}"}
    out = call("reconcile_delivery", a, report=to_csv(partner_rows(a), cols))
    want = {
        ln: near(sum(r["spend"] for r in partner_rows(a) if r["id"] == ln), places=1)
        for ln in CLEAN
    }
    return {i["id"]: i["partner_spend"] for i in out["items"]}, want


@first
def report_names_only() -> Pair:
    a = plain(47)
    cols = {"Campaign": lambda r: r["name"].upper().replace(" ", "_"), **without("Line item ID")}
    return verdicts(a, to_csv(partner_rows(a), cols)), CLEAN


@first
def report_of_flight_two_is_not_flight_one() -> Pair:
    a = Account(48)
    a.ents = [Entity(id=e.id, platform=e.platform, type=e.type, name=f"{e.name} flight 1", attributes=e.attributes)
              if e.id.startswith("li-8") else e for e in a.ents]  # fmt: skip
    text = "Date,Campaign,Impressions\n" + "".join(
        f"{(END - timedelta(days=k)).isoformat()},Trey Research autumn campaign flight 2,5000\n"
        for k in range(10)
    )
    out = call("reconcile_delivery", a, report=text)
    return ([i["id"] for i in out["items"]], len(out["unmatched_partner_items"])), ([], 1)


@first
def report_flight_dates_are_not_report_dates() -> Pair:
    a = plain(49)
    rows = [r for r in partner_rows(a, 30) if r["id"] == "li-8001"]
    text = "Line item ID,Start date,End date,Delivered impressions\n"
    text += f"li-8001,2026-09-01,2026-12-31,{round(sum(r['imps'] for r in rows))}\n"
    out = call("reconcile_delivery", a, report=text)
    return "date" in out["compared_at"], False


# --------------------------------------------------------------------------------- billing


def bill(
    a: Account, rows: list[Row], cols: dict[str, Callable[[Row], Any]] = USUAL, **kw: Any
) -> dict[str, Any]:
    return call("reconcile_billing", a, report=to_csv(rows, cols), **kw)


def spend(rows: list[Row], line: str = "") -> float:
    return sum(r["spend"] for r in rows if line in ("", r["id"]))


@first
def billing_over_the_tolerance() -> Pair:
    a = plain(50)
    rows = partner_rows(a, 15)
    out = bill(a, scale(rows, lambda r: 0.8 if r["id"] == "li-8101" else 0.95))
    return (out["invoiced"]["amount"], out["clawback_risk"]["amount"]), (
        near(spend(rows)), near(spend(rows, "li-8101") * 0.2, places=2),
    )  # fmt: skip


@first
def billing_lower_of_the_two() -> Pair:
    a = plain(51)
    rows = partner_rows(a, 15)
    out = bill(a, scale(rows, lambda r: 0.95 if r["id"] == "li-8101" else 1.1), terms="lower")
    return out["clawback_risk"]["amount"], near(spend(rows, "li-8101") * 0.05, places=2)


@first
def billing_clean() -> Pair:
    a = plain(52)
    out = bill(a, scale(partner_rows(a, 15), lambda r: 0.94))
    return (out["clawback_risk"]["amount"], "No clawback" in out["verdict"]), (0, True)


@first
def billing_two_months() -> Pair:
    a = plain(53)
    rows = [r for r in partner_rows(a, 30) if r["id"] == "li-8001"]
    out = bill(a, scale(rows, lambda r: 0.7 if r["date"].month == 10 else 1.0))
    got = {x["month"]: x["clawback_risk"]["amount"] for x in out["lines"]}
    return got, {
        "2026-10": near(0.3 * sum(r["spend"] for r in rows if r["date"].month == 10), places=1),
        "2026-11": 0,
    }


@first
def billing_without_a_spend_column() -> Pair:
    a = plain(54)
    rows = [r for r in partner_rows(a, 15) if r["id"] == "li-8201"]
    out = bill(a, scale(rows, lambda r: 0.75), without("Spend"), terms="partner")
    return (out["clawback_risk"]["amount"], out["lines"][0]["partner_revenue_estimated"]), (
        near(spend(rows) * 0.25, rel=1e-3), True,
    )  # fmt: skip


@first
def billing_partner_in_another_currency() -> Pair:
    """A partner that agrees on impressions but reports euros owes nothing back to a dollar account."""
    a = plain(55)
    cols = {**without("Spend"), "Spend (EUR)": lambda r: f"{r['spend'] * 0.8:.2f}"}
    out = bill(a, partner_rows(a, 15), cols, terms="partner")
    return out["clawback_risk"]["amount"], near(0, places=2)


# --------------------------------------------------------------------------------- floors


@first
def floor_break_even() -> Pair:
    r = call(
        "floor_breakeven",
        plain(24),
        current_ecpm=3.2,
        new_ecpm=4.0,
        current_fill=0.6,
        expected_fill=0.45,
    )
    return (r["break_even_fill"], r["revenue_change"]), (
        near(0.48),
        near(0.45 * 4 / (0.6 * 3.2) - 1, places=1e-4),
    )


BIDS = "Bid range,Bids,Impressions,Revenue\n{}\n{}\n{}\n"


def bids(*labels: str) -> str:
    return BIDS.format(*(f"{x},{v}" for x, v in zip(labels, ("1000,1000,0.5", "2000,2000,3", "1000,1000,2.5"),
                                                    strict=True)))  # fmt: skip


@first
def floor_landscape_reads_tight_ranges() -> Pair:
    out = call(
        "floor_landscape",
        plain(24),
        bid_report=bids("0.00-1.00", "1.00-2.00", "2.00-3.00"),
        band_width=1,
    )
    return [(b["band"], b["impressions"]) for b in out["bands"] if b["impressions"]], [
        ("0.00–1.00", 1000), ("1.00–2.00", 2000), ("2.00–3.00", 1000),
    ]  # fmt: skip


@first
def floor_landscape_reads_open_ranges() -> Pair:
    out = call(
        "floor_landscape", plain(24), bid_report=bids("<1.00", "1.00 - 2.00", "2.00+"), band_width=1
    )
    return [(b["band"], b["impressions"]) for b in out["bands"] if b["impressions"]][:2], [
        ("0.00–1.00", 1000), ("1.00–2.00", 2000),
    ]  # fmt: skip


@first
def floor_simulate_loses_everything_below() -> Pair:
    out = call("floor_simulate", plain(24), new_floor=1.0, current_floor=0, rebid_share=0,
               bid_report=bids("0.00 - 1.00", "1.00 - 2.00", "2.00 - 3.00"))  # fmt: skip
    return (out["impressions_lost"], out["revenue_lost_under_new_floor"]["amount"]), (1000, 0.5)


@first
def floor_test_that_cost_revenue() -> Pair:
    base = plain(56)
    rule = Entity(id="pr-1", platform=Platform.GAM, type=EntityType.PRICING_RULE, name="Site floor",
                  attributes={"targeted_units": [u["id"] for u in base.units if u["site"] == base.sites[0]],
                              "floor": {"amount": 3, "currency": "USD"}})  # fmt: skip
    a = Account(
        56,
        [
            Drop({"site": base.sites[0]}, day=-8, hour=0, fill=0.6, ecpm=1.2),
            Drop({}, day=-8, ecpm=0.9),
        ],
    )
    a.ents.append(rule)
    a.change("pr-1", -8, 9, fld="floor", old="2.00 USD", new="3.00 USD")
    out = call("floor_test_review", a, pricing_rule_id="pr-1")
    return (out["decision"], out["changed_on"], out["effect_of_floor"]), (
        "roll_back", "2026-11-10", near(0.6 * 1.2 - 1, places=0.03),
    )  # fmt: skip


@first
def floor_test_with_no_effect() -> Pair:
    base = plain(57)
    a = Account(57, [Drop({}, day=-8, ecpm=0.8)])  # the whole market moved, the floor did nothing
    out = call("floor_test_review", a, site=base.sites[1], change_date="2026-11-10")
    return out["decision"], "no_clear_effect"


# --------------------------------------------------------------------------------- reports and alerts


def alerts(a: Account, rules: str | None = None, **kw: Any) -> set[tuple[str, str]]:
    out = call("run_alerts", a, rules=rules, **kw)["alerts"]
    return {(x["rule"], ",".join(x["scope"].values())) for x in out}


@first
def alert_none_on_clean_accounts() -> Pair:
    return [alerts(plain(s)) for s in (14, 15, 16)], [set()] * 3


@first
def alert_partner_went_dark() -> Pair:
    p = plain(58).partners[2]
    got = alerts(Account(58, [Drop({"demand_partner": p}, requests=0)]))
    return {x for x in got if x[1] == p}, {("partner_revenue_below_baseline", p),
                                           ("partner_revenue_down_vs_last_week", p)}  # fmt: skip


@first
def alert_partner_timeouts() -> Pair:
    p = plain(59).partners[0]
    return alerts(Account(59, [Drop({"demand_partner": p}, timeouts=6)])), {
        ("partner_timeouts_high", p)
    }


@first
def alert_rule_with_a_filter_and_no_split() -> Pair:
    s = plain(60).sites[1]
    rule = f'[[rule]]\nname = "one_site"\nmetric = "revenue"\nfilters = {{ site = ["{s}"] }}\n'
    return alerts(Account(60, [Drop({"site": s}, requests=0.4)]), rule), {("one_site", "")}


@first
def morning_summary_numbers_and_top_mover() -> Pair:
    base = plain(61)
    a = Account(61, [Drop({"site": base.sites[2]}, requests=0.3)])
    p = call("morning_summary", a)["platforms"][0]
    down = next(m for m in p["top_movers_down"] if m["dimension"] == "site")
    rev, lw = a.total("revenue"), a.total("revenue", -7, -7)
    return (p["headline"]["revenue"]["yesterday"]["amount"], p["headline"]["revenue"]["vs_last_week"], down["value"],
            p["bridge_vs_last_week"]["main_driver"]), (near(rev), near(rev / lw - 1, places=1e-4), base.sites[2],
                                                       "requests")  # fmt: skip


@first
def morning_summary_names_a_dark_partner() -> Pair:
    p = plain(62).partners[1]
    out = call("morning_summary", Account(62, [Drop({"demand_partner": p}, requests=0)]))[
        "platforms"
    ][0]
    return f"demand_partner={p}" in {x["scope"] for x in out["anomalies"]}, True


@first
def weekly_review_flags_only_the_bad_partners() -> Pair:
    base = plain(63)
    a = Account(63, [Drop({"demand_partner": base.partners[0]}, day=-6, ecpm=0.7),
                     Drop({"demand_partner": base.partners[1]}, day=-6, requests=0)])  # fmt: skip
    out = call("weekly_partner_review", a)["platforms"][0]["partners"]
    got = {p["partner"]: set(p["flags"]) for p in out if p["flags"]}
    return got, {base.partners[0]: {"revenue_down", "ecpm_down"},
                 base.partners[1]: {"went_dark", "share_down"}}  # fmt: skip


@first
def scorecard_last_month() -> Pair:
    a = plain(64)
    sites = call("publisher_scorecard", a, month="2026-10")["platforms"][0]["sites"]
    # days of October and September in the facts: END is 18 November
    got = {s["site"]: s["revenue"]["amount"] for s in sites}
    return got, {s: near(a.total("revenue", -48, -18, site=s)) for s in a.sites}


@first
def scorecard_this_month_is_compared_per_day() -> Pair:
    a = plain(65)
    sites = call("publisher_scorecard", a, month="this_month")["platforms"][0]["sites"]
    got = {s["site"]: s["revenue_per_day_mom"] for s in sites}
    want = {s: near(a.total("revenue", -17, 0, site=s) / 18 / (a.total("revenue", -48, -18, site=s) / 31) - 1,
                    places=1e-3) for s in a.sites}  # fmt: skip
    return got, want


REFRESH = "Test group,Refresh count,Page views,Impressions,Revenue,Measurable impressions,Viewable impressions\n"


@first
def refresh_that_helps() -> Pair:
    text = (
        REFRESH
        + "control,0,1000,3000,6.00,2900,2100\nrefresh,0,1000,3000,6.00,2900,2100\nrefresh,1,0,900,1.40,870,560\n"
    )
    out = call("refresh_impact", plain(24), report=text)
    c = out["comparisons"][0]
    return (c["verdict"], c["page_rpm_change"]), ("helps", near(7.4 / 6 - 1, places=1e-4))


@first
def refresh_test_group_listed_first() -> Pair:
    text = (
        REFRESH
        + "refresh,0,1000,3000,6.00,2900,2100\nrefresh,1,0,900,1.40,870,560\ncontrol,0,1000,3000,6.00,2900,2100\n"
    )
    out = call("refresh_impact", plain(24), report=text)
    return [(x["refresh"], x["impressions"]) for x in out["by_refresh"]["levels"]], [
        ("0", 3000),
        ("1", 900),
    ]


@first
def refresh_page_views_repeated_on_each_level() -> Pair:
    text = (
        REFRESH
        + "control,0,1000,3000,6.00,2900,2100\nrefresh,0,1000,3000,6.00,2900,2100\nrefresh,1,1000,900,1.40,870,560\n"
    )
    out = call("refresh_impact", plain(24), report=text)
    return out["comparisons"][0]["page_rpm_change"], near(7.4 / 6 - 1, places=1e-4)


@first
def lazy_load_that_hurts() -> Pair:
    text = "Period,Page views,Ad requests,Impressions,Revenue\nbefore,1000,2500,2000,4.00\nafter,1000,1500,1200,3.00\n"
    out = call("refresh_impact", plain(24), report=text)["comparisons"][0]
    return (out["verdict"], out["page_rpm_change"]), ("hurts", near(-0.25, places=1e-4))


# =============================================================================== held back


@held
def h_drop_partner_fill_in_one_country() -> Pair:
    where = {"demand_partner": plain(101).partners[3], "country": "US"}
    a = Account(101, [Drop(where, hour=8, fill=0.02)]).change("li-7301", 0, 7, 55)
    return diagnose(a), truth(where, hour=8, cause="li-7301")


@held
def h_drop_partner_ecpm_change_the_day_before() -> Pair:
    where = {"demand_partner": plain(102).partners[1]}
    a = Account(102, [Drop(where, hour=0, ecpm=0.4)]).change("li-7101", -1, 23, 30)
    return diagnose(a), truth(where, driver="ecpm", cause="li-7101")


@held
def h_drop_site_on_mobile() -> Pair:
    where = {"site": plain(103).sites[3], "device": "mobile"}
    return diagnose(Account(103, [Drop(where, hour=11, requests=0.05)])), truth(
        where, hour=11, driver="requests", cause=None
    )


@held
def h_drop_country_requests() -> Pair:
    where = {"country": "DE"}
    return diagnose(Account(104, [Drop(where, hour=5, requests=0.1)])), truth(
        where, hour=5, driver="requests", cause=None
    )


@held
def h_drop_five_days_old() -> Pair:
    where = {"demand_partner": plain(105).partners[2]}
    a = Account(105, [Drop(where, day=-5, hour=10, fill=0.2)]).change("li-7201", -5, 9, 30)
    return diagnose(a), truth(where, -5, 10, cause="li-7201")


@held
def h_drop_whole_account_requests() -> Pair:
    return diagnose(Account(106, [Drop({}, hour=15, requests=0.3)])), truth(
        {}, hour=15, driver="requests", cause=None
    )


@held
def h_drop_picks_the_nearer_of_two_changes() -> Pair:
    where = {"demand_partner": plain(107).partners[0]}
    a = Account(107, [Drop(where, hour=12, fill=0.1)])
    a.change("li-7001", 0, 1, 0, fld="priority").change("li-7001", 0, 11, 50, fld="status")
    r = call("diagnose_revenue_drop", a)
    return r["changes"][0]["field"], "status"


@held
def h_drop_consent_market_is_named() -> Pair:
    r = call("diagnose_revenue_drop", Account(108, [Drop({"country": "GB"}, fill=0.1)]))
    return [x["cause"][:3] for x in r["outside_causes"] if x["status"] == "likely"], ["CMP"]


@held
def h_drop_on_a_sunday() -> Pair:
    where = {"site": plain(109).sites[1]}
    a = Account(109, [Drop(where, hour=9, requests=0.1)], end=date(2026, 11, 15))
    want = truth(where, -3, 9, "requests", cause=None)
    return diagnose(a), want


@held
def h_drop_expected_revenue_is_the_weekday_mean() -> Pair:
    a = Account(110, [Drop({}, fill=0.7)])
    r = call("diagnose_revenue_drop", a)
    return (r["expected_revenue"]["amount"], r["is_anomaly"]), (
        near(sum(a.total("revenue", -7 * k, -7 * k) for k in range(1, 5)) / 4), True,
    )  # fmt: skip


@held
def h_clean_accounts_stay_quiet() -> Pair:
    seeds = (111, 112, 113, 114)
    return [call("diagnose_revenue_drop", plain(s, noise=0.05))["is_anomaly"] for s in seeds], [
        False
    ] * 4


@held
def h_clean_change_is_not_blamed_for_a_normal_day() -> Pair:
    return flags(Account(115).change("li-7001", 0, 9), dimension="demand_partner"), set()


@held
def h_anomaly_site_went_dark() -> Pair:
    s = plain(116).sites[0]
    out = flags(Account(116, [Drop({"site": s}, requests=0)]), dimension="site")
    return out, {(s, "revenue", "down"), (s, "requests", "down")}


@held
def h_anomaly_two_partners() -> Pair:
    p = plain(117).partners
    a = Account(
        117, [Drop({"demand_partner": p[0]}, ecpm=0.6), Drop({"demand_partner": p[3]}, ecpm=1.5)]
    )
    return flags(a, dimension="demand_partner", metrics=["ecpm"]), {
        (p[0], "ecpm", "down"),
        (p[3], "ecpm", "up"),
    }


@held
def h_anomaly_new_partner_is_not_flagged_from_one_week() -> Pair:
    """A partner that started nine days ago has one earlier Wednesday: too little history to judge."""
    p = plain(118).partners[1]
    a = Account(118, [Drop({"demand_partner": p}, day=-90, requests=0, until=-10)])
    return flags(a, dimension="demand_partner"), set()


@held
def h_anomaly_account_requests() -> Pair:
    return flags(Account(119, [Drop({}, requests=0.6)])), {
        ("revenue", "down"),
        ("requests", "down"),
    }


@held
def h_anomaly_older_day_is_judged_on_its_own() -> Pair:
    a = Account(120, [Drop({}, day=-12, fill=0.5, until=-12)])
    return (flags(a, day="2026-11-06"), flags(a, day="2026-11-05")), (
        {("revenue", "down"), ("fill_rate", "down")},
        set(),
    )


@held
def h_totals_last_month() -> Pair:
    a = plain(121)
    r = call("revenue_summary", a, start_date="last_month")
    return (r["by_platform"][0]["current"]["revenue"]["amount"], r["period"]["end"]), (
        near(a.total("revenue", -48, -18)),
        "2026-10-31",
    )


@held
def h_totals_word_and_date_mixed() -> Pair:
    r = call("revenue_summary", plain(121), start_date="2026-11-12", end_date="yesterday")
    return (r["period"]["start"], r["period"]["end"]), ("2026-11-12", "2026-11-18")


@held
def h_totals_filtered_report() -> Pair:
    a = plain(122)
    r = call(
        "run_report",
        a,
        start_date="yesterday",
        dimensions=["country"],
        filters={"demand_partner": [a.partners[0].upper()]},
    )
    return {x["country"]: x["revenue"]["amount"] for x in r["rows"]}, {
        c: near(a.total("revenue", country=c, demand_partner=a.partners[0])) for c in COUNTRIES}  # fmt: skip


@held
def h_totals_sorted_by_fill() -> Pair:
    a = plain(123)
    rows = call(
        "run_report", a, start_date="last_7_days", dimensions=["site"], sort_by="fill_rate"
    )["rows"]
    fill = {
        s: a.total("impressions", -6, site=s) / a.total("requests", -6, site=s) for s in a.sites
    }
    return [r["site"] for r in rows], sorted(fill, key=lambda s: -fill[s])


@held
def h_totals_bridge_by_partner() -> Pair:
    a = plain(124)
    r = call("revenue_bridge", a, start_date="last_7_days", by="demand_partner")["bridges"][0][
        "by_demand_partner"
    ]
    return {x["demand_partner"]: x["change"]["amount"] for x in r}, {
        p: near(a.total("revenue", -6, 0, demand_partner=p) - a.total("revenue", -13, -7, demand_partner=p))
        for p in [*a.partners, "Direct"]}  # fmt: skip


@held
def h_totals_bridge_driver() -> Pair:
    a = Account(125, [Drop({}, day=-6, requests=1.5, ecpm=0.9)])
    return call("revenue_bridge", a, start_date="last_7_days")["bridges"][0]["total"][
        "main_driver"
    ], "requests"


@held
def h_totals_zero_day_range_is_refused() -> Pair:
    try:
        call("revenue_summary", plain(121), start_date="last_0_days")
    except ValueError as exc:
        return "dates must be" in str(exc), True
    return "accepted", True


# partner reports


@held
def h_partner_agrees_with_noise() -> Pair:
    a = plain(130)
    return verdicts(a, to_csv(scale(partner_rows(a), lambda r: 1.01), USUAL)), CLEAN


@held
def h_partner_desktop_lower() -> Pair:
    a = plain(131)
    rows = scale(
        partner_rows(a),
        lambda r: 0.65 if r["id"] == "li-8001" and r["device"] == "desktop" else 1.0,
    )
    return verdicts(a, to_csv(rows, USUAL)), {**CLEAN, "li-8001": "counting_method"}


@held
def h_partner_in_utc_eight_hours() -> Pair:
    a = plain(132, timezone="America/Los_Angeles")
    return verdicts(a, to_csv(utc_days(partner_rows(a), 8, "li-8201"), USUAL)), {
        **CLEAN,
        "li-8201": "time_zone",
    }


@held
def h_partner_ivt_split_columns() -> Pair:
    a = plain(133)
    cols = {**without("Impressions", "Spend"), "Impressions": lambda r: round(r["imps"] * 0.8),
            "GIVT": lambda r: round(r["imps"] * 0.05), "SIVT": lambda r: round(r["imps"] * 0.15)}  # fmt: skip
    return verdicts(a, to_csv(partner_rows(a), cols)), dict.fromkeys(CLEAN, "ivt_filtering")


@held
def h_partner_started_counting_double() -> Pair:
    a = plain(134)
    since = END - timedelta(days=9)
    rows = scale(
        partner_rows(a), lambda r: 2.0 if r["id"] == "li-8101" and r["date"] >= since else 1.0
    )
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL))
    top = next(i for i in out["items"] if i["id"] == "li-8101")["likely_causes"][0]
    return (top["cause"], top["details"].get("onset")), ("sudden_change", since.isoformat())


@held
def h_partner_change_near_the_break_is_quoted() -> Pair:
    a = Account(135).change("li-8001", -7, 16, fld="creative")
    rows = scale(
        partner_rows(a),
        lambda r: 0.3 if r["id"] == "li-8001" and r["date"] >= END - timedelta(days=6) else 1.0,
    )
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL))
    top = next(i for i in out["items"] if i["id"] == "li-8001")["likely_causes"][0]
    return [c["field"] for c in top["details"]["changes"]], ["creative"]


@held
def h_partner_missing_last_day() -> Pair:
    a = plain(136)
    rows = [r for r in partner_rows(a) if r["id"] != "li-8201" or r["date"] != END]
    return verdicts(a, to_csv(rows, USUAL)), {**CLEAN, "li-8201": "missing_days"}


@held
def h_partner_viewable_only_all_lines() -> Pair:
    a = plain(137)
    rows = [{**r, "imps": r["viewable"]} for r in partner_rows(a)]
    return verdicts(a, to_csv(rows, without("Spend", "Country"))), dict.fromkeys(
        CLEAN, "viewability"
    )


@held
def h_partner_gross_price() -> Pair:
    a = plain(138)
    rows = [
        {**r, "spend": r["spend"] * (1.3 if r["id"] == "li-8101" else 1)} for r in partner_rows(a)
    ]
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL), item="li-8101")
    return [(i["id"], i["status"]) for i in out["items"]], [("li-8101", OK)]


@held
def h_partner_threshold_is_respected() -> Pair:
    a = plain(139)
    text = to_csv(scale(partner_rows(a), lambda r: 0.93), USUAL)
    got = [
        {i["status"] for i in call("reconcile_delivery", a, report=text, threshold=t)["items"]}
        for t in (0.05, 0.1)
    ]
    return got, [{"partner lower"}, {OK}]


@held
def h_partner_date_limits() -> Pair:
    a = plain(140)
    text = to_csv(
        scale(partner_rows(a), lambda r: 0.5 if r["date"] < date(2026, 11, 10) else 1.0), USUAL
    )
    out = call("reconcile_delivery", a, report=text, start_date="2026-11-10", end_date="2026-11-16")
    want = round(
        sum(
            r["imps"]
            for r in partner_rows(a)
            if date(2026, 11, 10) <= r["date"] <= date(2026, 11, 16)
        )
    )
    return ({i["status"] for i in out["items"]}, out["totals"]["ad_server"]), ({OK}, want)


@held
def h_report_tabs_and_quoted_thousands() -> Pair:
    a = plain(141)
    cols = {
        **USUAL,
        "Impressions": lambda r: f"{round(r['imps']):,}",
        "Spend": lambda r: f"${r['spend']:,.2f}",
    }
    return verdicts(a, to_csv(partner_rows(a), cols, "\t")), CLEAN


@held
def h_report_day_first_slashes() -> Pair:
    a = plain(142)
    cols = {**USUAL, "Date": lambda r: r["date"].strftime("%d/%m/%Y")}
    return verdicts(a, to_csv(partner_rows(a), cols)), CLEAN


@held
def h_report_day_first_slashes_early_in_the_month() -> Pair:
    a = plain(143, end=date(2026, 11, 9))
    cols = {**USUAL, "Date": lambda r: r["date"].strftime("%d/%m/%y")}
    out = call("reconcile_delivery", a, report=to_csv(partner_rows(a, days=8), cols))
    return (out["period"]["start"], out["period"]["end"]), ("2026-11-02", "2026-11-09")


@held
def h_report_month_first_dashes() -> Pair:
    a = plain(144)
    cols = {**USUAL, "Date": lambda r: r["date"].strftime("%m-%d-%Y")}
    return verdicts(a, to_csv(partner_rows(a), cols)), CLEAN


@held
def h_report_dates_with_times() -> Pair:
    a = plain(145)
    cols = {**USUAL, "Date": lambda r: r["date"].isoformat() + "T00:00:00Z"}
    return verdicts(a, to_csv(partner_rows(a), cols)), CLEAN


@held
def h_report_dotted_thousands_without_decimals() -> Pair:
    a = plain(146)
    rows = [{**r, "imps": r["imps"] * 50} for r in partner_rows(a) if r["id"] == "li-8001"]
    cols = {**without("Spend"), "Impressions": lambda r: f"{round(r['imps']):,}".replace(",", ".")}
    out = call("reconcile_delivery", a, report=to_csv(rows, cols, ";"))
    return out["totals"]["partner"], sum(round(r["imps"]) for r in rows)


@held
def h_report_space_thousands() -> Pair:
    a = plain(147)
    rows = [{**r, "imps": r["imps"] * 50} for r in partner_rows(a) if r["id"] == "li-8001"]
    cols = {
        **without("Spend"),
        "Impressions": lambda r: f"{round(r['imps']):,}".replace(",", "\u202f"),
    }
    out = call("reconcile_delivery", a, report=to_csv(rows, cols))
    return out["totals"]["partner"], sum(round(r["imps"]) for r in rows)


@held
def h_report_net_preferred_over_gross() -> Pair:
    a = plain(148)
    cols = {**without("Impressions", "Spend"), "Gross impressions": lambda r: round(r["imps"] * 1.3),
            "Net impressions": lambda r: round(r["imps"])}  # fmt: skip
    return verdicts(a, to_csv(partner_rows(a), cols)), CLEAN


@held
def h_report_country_and_device_words() -> Pair:
    a = plain(149)
    names = {"US": "United States", "GB": "United Kingdom", "DE": "Germany", "AU": "Australia"}
    cols = {**USUAL, "Device": lambda r: {"mobile": "Smartphone", "desktop": "PC"}[r["device"]],
            "Country": lambda r: names[r["country"]]}  # fmt: skip
    out = call("reconcile_delivery", a, report=to_csv(partner_rows(a), cols))
    return [s for i in out["items"] for s in i["flagged_slices"]], []


@held
def h_report_id_inside_the_name() -> Pair:
    a = plain(150)
    cols = {"Placement": lambda r: f"US_{r['id']}_banner", **without("Line item ID")}
    return verdicts(a, to_csv(partner_rows(a), cols)), CLEAN


@held
def h_report_name_that_fits_two_lines() -> Pair:
    a = Account(151)
    a.ents = [Entity(id=e.id, platform=e.platform, type=e.type, name=f"Tailspin Toys holiday {x}", attributes=e.attributes)
              for e, x in zip(a.ents, ("video", "audio"), strict=False)]  # fmt: skip
    out = call(
        "reconcile_delivery", a, report="Campaign,Impressions\nTailspin Toys holiday,90000\n"
    )
    return ([i["id"] for i in out["items"]], len(out["unmatched_partner_items"])), ([], 1)


@held
def h_report_without_impressions_is_refused() -> Pair:
    try:
        call(
            "reconcile_delivery",
            plain(150),
            report="Date,Line item ID,Clicks\n2026-11-10,li-8001,5\n",
        )
    except ValueError as exc:
        return "no impressions column" in str(exc), True
    return "accepted", True


@held
def h_report_spend_in_brackets_is_a_refund() -> Pair:
    a = plain(152)
    text = (
        to_csv([r for r in partner_rows(a) if r["id"] == "li-8001"], USUAL)
        + "2026-11-10,li-8001,mobile,US,0,(25.00)\n"
    )
    out = call("reconcile_delivery", a, report=text)
    return out["items"][0]["partner_spend"], near(
        spend(partner_rows(a), "li-8001") - 25, places=1.5
    )


# billing


@held
def h_billing_on_our_numbers() -> Pair:
    a = plain(153)
    out = bill(a, scale(partner_rows(a, 15), lambda r: 0.6), terms="ad_server")
    return out["clawback_risk"]["amount"], 0


@held
def h_billing_on_their_numbers() -> Pair:
    a = plain(154)
    rows = partner_rows(a, 15)
    out = bill(a, scale(rows, lambda r: 0.9), terms="partner")
    return out["clawback_risk"]["amount"], near(0.1 * spend(rows), places=2)


@held
def h_billing_own_tolerance() -> Pair:
    a = plain(155)
    rows = partner_rows(a, 15)
    out = bill(a, scale(rows, lambda r: 0.94), tolerance=0.05)
    return out["clawback_risk"]["amount"], near(0.06 * spend(rows), places=2)


@held
def h_billing_partner_counts_more() -> Pair:
    a = plain(156)
    out = bill(a, scale(partner_rows(a, 15), lambda r: 1.3))
    return out["clawback_risk"]["amount"], 0


@held
def h_billing_dollar_sign_on_a_canadian_account() -> Pair:
    a = plain(157, currency="CAD")
    rows = partner_rows(a, 15)
    out = bill(a, scale(rows, lambda r: 0.7), {**USUAL, "Spend": lambda r: f"${r['spend']:.2f}"})
    return (out["clawback_risk"]["amount"], out["clawback_risk"]["currency"]), (
        near(0.3 * spend(rows), places=2),
        "CAD",
    )


# floors


@held
def h_floor_break_even_lower_price() -> Pair:
    r = call("floor_breakeven", plain(121), current_ecpm=2.5, new_ecpm=2.0, current_fill=0.5)
    return (r["break_even_fill"], "rises above 62.5%" in r["verdict"]), (near(0.625), True)


@held
def h_floor_simulate_everyone_rebids() -> Pair:
    out = call("floor_simulate", plain(121), new_floor=1.0, current_floor=0, rebid_share=1,
               bid_report="Price band,Impressions,Revenue\n0.80-1.00,1000,0.9\n1.00-2.00,1000,1.5\n")  # fmt: skip
    return (out["revenue_change"]["amount"], out["impressions_rebid_at_floor"]), (near(0.1), 1000)


@held
def h_floor_simulate_fallback() -> Pair:
    out = call("floor_simulate", plain(121), new_floor=2, current_floor=0, rebid_share=0, fallback_fill=0.5, fallback_ecpm=1,
               bid_report="Bucket,Impressions,Revenue\n$0-$1,4000,2\n$1-$2,2000,3\n$2-$3,1000,2.5\n")  # fmt: skip
    return out["revenue_change"]["amount"], near(-5 + 3000 / 1000)


@held
def h_floor_bid_report_with_decimal_commas() -> Pair:
    out = call(
        "floor_landscape",
        plain(121),
        bid_report='Bid range,Impressions,Revenue\n"0,50-1,00",1000,0.7\n"1,00-1,50",500,0.6\n',
        band_width=0.5,
    )
    return [(b["band"], b["impressions"]) for b in out["bands"] if b["impressions"]], [
        ("0.50–1.00", 1000),
        ("1.00–1.50", 500),
    ]


@held
def h_floor_test_that_paid_off() -> Pair:
    base = plain(160)
    a = Account(160, [Drop({"site": base.sites[2]}, day=-8, fill=0.9, ecpm=1.4)])
    out = call("floor_test_review", a, site=base.sites[2], change_date="2026-11-10")
    return (out["decision"], out["effect_of_floor"]), ("keep", near(0.9 * 1.4 - 1, places=0.03))


@held
def h_floor_test_too_early() -> Pair:
    base = plain(161)
    a = Account(161, [Drop({"site": base.sites[0]}, day=-2, fill=0.5)])
    return call("floor_test_review", a, site=base.sites[0], change_date="2026-11-16")[
        "decision"
    ], "too_early"


# reports and alerts


@held
def h_alert_site_went_dark() -> Pair:
    s = plain(162).sites[1]
    return ("site_revenue_below_baseline", s) in alerts(
        Account(162, [Drop({"site": s}, requests=0)])
    ), True


@held
def h_alert_fixed_lines() -> Pair:
    a = plain(163)
    rules = '[[rule]]\nname = "low"\nmetric = "ecpm"\ncondition = "below"\nvalue = 99\n[[rule]]\nname = "high"\nmetric = "fill_rate"\ncondition = "above"\nvalue = 0.95\n'
    return alerts(a, rules), {("low", "")}


@held
def h_alert_up_vs_last_week() -> Pair:
    base = plain(164)
    rules = '[[rule]]\nname = "jump"\nmetric = "requests"\ncondition = "change"\nvalue = 0.3\ndirection = "up"\ndimension = "site"\n'
    return alerts(Account(164, [Drop({"site": base.sites[0]}, requests=1.5)]), rules), {
        ("jump", base.sites[0])
    }


@held
def h_alert_filter_on_partner_split_by_site() -> Pair:
    base = plain(165)
    p, s = base.partners[1], base.sites[2]
    rules = f'[[rule]]\nname = "pair"\nmetric = "revenue"\ndimension = "site"\nfilters = {{ demand_partner = ["{p}"] }}\n'
    return alerts(Account(165, [Drop({"site": s, "demand_partner": p}, fill=0.3)]), rules), {
        ("pair", s)
    }


@held
def h_alert_quiet_on_clean_accounts() -> Pair:
    return [alerts(plain(s, noise=0.05)) for s in (111, 112, 113)], [set()] * 3


@held
def h_weekly_review_quiet_when_nothing_moved() -> Pair:
    out = call("weekly_partner_review", plain(166))["platforms"][0]
    return ({p["partner"]: p["flags"] for p in out["partners"] if p["flags"]}, out["revenue"]["amount"]), (
        {}, near(plain(166).total("revenue", -6)),
    )  # fmt: skip


@held
def h_weekly_review_timeouts() -> Pair:
    p = plain(167).partners[2]
    out = call(
        "weekly_partner_review", Account(167, [Drop({"demand_partner": p}, day=-6, timeouts=4)])
    )["platforms"][0]
    return {x["partner"]: x["flags"] for x in out["partners"] if x["flags"]}, {p: ["timeouts_high"]}


@held
def h_scorecard_marks_down_the_falling_site() -> Pair:
    s = plain(168).sites[0]
    a = Account(168, [Drop({"site": s}, day=-48, requests=0.8, until=-18)])
    out = call("publisher_scorecard", a)["platforms"][0]["sites"]
    return {
        x["site"] for x in out if any("month on month" in r for r in x["what_moved_the_grade"])
    }, {s}


@held
def h_scorecard_shares_add_up() -> Pair:
    out = call("publisher_scorecard", plain(169))["platforms"][0]["sites"]
    return sum(x["share_of_revenue"] for x in out), near(1, places=5e-4)


@held
def h_morning_summary_mix_shift() -> Pair:
    p = plain(170).partners[0]
    out = call("morning_summary", Account(170, [Drop({"demand_partner": p}, ecpm=2.0)]))[
        "platforms"
    ][0]
    top = max(out["partner_mix"], key=lambda x: abs(x["shift_pts"]))
    return (top["partner"], top["shift_pts"] > 0, out["bridge_vs_last_week"]["main_driver"]), (
        p,
        True,
        "ecpm",
    )


@held
def h_refresh_mixed_when_viewability_falls() -> Pair:
    text = (
        REFRESH
        + "control,0,1000,3000,6.00,2900,2100\nrefresh,0,1000,3000,6.00,2900,2000\nrefresh,1,1000,2000,1.40,1900,400\n"
    )
    out = call("refresh_impact", plain(121), report=text)
    return (out["comparisons"][0]["verdict"], out["by_refresh"]["suggested_cap"]), ("mixed", "0")


@held
def h_refresh_page_views_split_by_device() -> Pair:
    text = "Test group,Refresh count,Device,Page views,Impressions,Revenue\n" + "".join(
        f"{g},{lv},{d},{pv},{i},{r}\n" for g, lv, d, pv, i, r in (
            ("control", 0, "mobile", 600, 1800, 3), ("control", 0, "desktop", 400, 1200, 3),
            ("test", 0, "mobile", 600, 1800, 3), ("test", 0, "desktop", 400, 1200, 3),
            ("test", 1, "mobile", 600, 600, 0.6), ("test", 1, "desktop", 400, 400, 0.6)))  # fmt: skip
    return call("refresh_impact", plain(121), report=text)["comparisons"][0][
        "page_rpm_change"
    ], near(0.2, places=1e-4)


@held
def h_refresh_from_the_ad_server() -> Pair:
    base = plain(171)
    u = base.units[1]
    a = Account(171, [Drop({"ad_unit": u["name"]}, day=-8, ecpm=1.3)])
    out = call("refresh_impact", a, ad_units=[u["name"]], change_date="2026-11-10", days=7)
    c = out["comparisons"][0]
    return (c["verdict"], out["windows"]["after"]), ("helps", ["2026-11-11", "2026-11-17"])


# written after the one miss in the set above (a missing last day read as a time zone)


@held
def i_partner_missing_first_day() -> Pair:
    a = plain(201)
    rows = [
        r for r in partner_rows(a) if r["id"] != "li-8001" or r["date"] != END - timedelta(days=20)
    ]
    # Another line still covers that day, so the period is unchanged.
    return verdicts(a, to_csv(rows, USUAL)), {**CLEAN, "li-8001": "missing_days"}


@held
def i_partner_missing_days_and_utc() -> Pair:
    a = plain(202)
    rows = [
        r for r in utc_days(partner_rows(a), 5, "li-8101") if r["date"] != END - timedelta(days=9)
    ]
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL))
    got = {h["cause"] for i in out["items"] if i["id"] == "li-8101" for h in i["likely_causes"]}
    return {"missing_days", "time_zone"} <= got, True


@held
def i_partner_behind_our_clock() -> Pair:
    """The partner books our first hours on the day before: about 2% a day, too little to report."""
    a = plain(203)
    share, rows = sum(HOURS[:7]) / sum(HOURS), partner_rows(a)
    by = {(r["id"], r["date"], r["device"], r["country"]): r["imps"] for r in rows}
    out = [{**r, "imps": r["imps"] * (1 - share) + share * by.get(
        (r["id"], r["date"] + timedelta(days=1), r["device"], r["country"]), r["imps"])}
        if r["id"] == "li-8001" else r for r in rows]  # fmt: skip
    return verdicts(a, to_csv(out, without("Spend"))), CLEAN


@held
def i_partner_ivt_explains_only_part() -> Pair:
    a = plain(204)
    cols = {**without("Impressions", "Spend"), "Impressions": lambda r: round(r["imps"] * 0.6),
            "IVT": lambda r: round(r["imps"] * 0.05)}  # fmt: skip
    out = call("reconcile_delivery", a, report=to_csv(partner_rows(a), cols))
    return {
        h["confidence"]
        for i in out["items"]
        for h in i["likely_causes"]
        if h["cause"] == "ivt_filtering"
    }, {"low"}


@held
def i_partner_mobile_broke_on_a_day() -> Pair:
    a = plain(205)
    broke = END - timedelta(days=8)
    rows = scale(
        partner_rows(a),
        lambda r: (
            0.2 if (r["id"], r["device"]) == ("li-8201", "mobile") and r["date"] >= broke else 1.0
        ),
    )
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL))
    item = next(i for i in out["items"] if i["id"] == "li-8201")
    return broke.isoformat() in [
        h.get("details", {}).get("onset") for h in item["likely_causes"]
    ], True


@held
def i_partner_two_lines_two_causes() -> Pair:
    a = plain(206)
    broke = END - timedelta(days=5)

    def by(r: Row) -> float:
        if r["id"] == "li-8001":
            return 0.7 if r["device"] == "mobile" else 1.0
        return 0.3 if r["id"] == "li-8101" and r["date"] >= broke else 1.0

    return verdicts(a, to_csv(scale(partner_rows(a), by), USUAL)), {
        "li-8001": "counting_method", "li-8101": "sudden_change", "li-8201": OK}  # fmt: skip


@held
def i_partner_small_line_is_low_volume() -> Pair:
    a = plain(207)
    out = call(
        "reconcile_delivery", a, report=to_csv(partner_rows(a), USUAL), min_impressions=10_000_000
    )
    return {i["status"] for i in out["items"]}, {"low volume"}


@held
def i_partner_note_names_the_worst_line() -> Pair:
    a = plain(208)
    rows = scale(partner_rows(a), lambda r: {"li-8001": 0.85, "li-8101": 0.4}.get(r["id"], 1.0))
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL), partner_name="Northwind DSP")
    subject = out["escalation_note"].splitlines()[0]
    return ("li-8101" in subject, "+60.0%" in subject, "Northwind DSP" in subject), (
        True,
        True,
        True,
    )


@held
def i_report_written_month_first() -> Pair:
    a = plain(209)
    cols = {**USUAL, "Date": lambda r: r["date"].strftime("%b %d, %Y")}
    return verdicts(a, to_csv(partner_rows(a), cols)), CLEAN


@held
def i_report_pipes_and_byte_order_mark() -> Pair:
    a = plain(210)
    return verdicts(a, "\ufeff" + to_csv(partner_rows(a), USUAL, "|")), CLEAN


@held
def i_report_order_level() -> Pair:
    a = Account(211)
    a.ents.append(
        Entity(
            id="ord-1",
            platform=Platform.GAM,
            type=EntityType.ORDER,
            name=f"{a.lines[4]['adv']} 2026",
        )
    )
    rows = [r for r in partner_rows(a) if r["id"] == "li-8001"]
    cols = {**without("Line item ID"), "Insertion order": lambda r: f"{a.lines[4]['adv']} 2026"}
    return verdicts(a, to_csv(rows, cols)), {"ord-1": OK}


@held
def i_report_against_an_ad_server_export() -> Pair:
    a = plain(212)
    rows = partner_rows(a)
    short = scale(rows, lambda r: 0.5 if r["id"] == "li-8001" else 1.0)
    out = call(
        "reconcile_delivery", a, report=to_csv(short, USUAL), ad_server_report=to_csv(rows, USUAL)
    )
    return {i["id"]: i["gap"] for i in out["items"]}, {
        "li-8001": near(0.5, places=0.002), "li-8101": 0, "li-8201": 0}  # fmt: skip


@held
def i_billing_euros_on_both_sides() -> Pair:
    a = plain(213, currency="EUR")
    rows = partner_rows(a, 15)
    cols = {**USUAL, "Spend": lambda r: f"{r['spend']:.2f} €".replace(".", ",")}
    out = call("reconcile_billing", a, report=to_csv(scale(rows, lambda r: 0.7), cols, ";"))
    return out["clawback_risk"]["amount"], near(0.3 * spend(rows), places=2)


@held
def i_billing_unmatched_lines_are_not_billed() -> Pair:
    a = plain(214)
    rows = partner_rows(a, 15)
    extra = [{**rows[0], "id": "zz-1", "name": "Contoso Bikes", "imps": 9e6, "spend": 9e4}]
    return bill(a, rows + extra)["invoiced"]["amount"], near(spend(rows))


@held
def i_drop_site_and_partner_ecpm_overnight() -> Pair:
    where = {"site": plain(215).sites[1], "demand_partner": plain(215).partners[2]}
    a = Account(215, [Drop(where, hour=0, ecpm=0.05)]).change("li-7201", -1, 23, 45)
    return diagnose(a), truth(where, driver="ecpm", cause="li-7201")


@held
def i_drop_that_recovered_the_same_day_before() -> Pair:
    """The drop was three days ago and is over: yesterday is normal."""
    a = Account(216, [Drop({}, day=-3, fill=0.3, until=-3)])
    r = call("diagnose_revenue_drop", a)
    return r["is_anomaly"], False


@held
def i_drop_second_account_is_listed_too() -> Pair:
    one = Account(217, [Drop({}, requests=0.5)])
    two = Account(218, [Drop({}, requests=0.6)], platform=Platform.SPRINGSERVE)
    r = call("diagnose_revenue_drop", one, two)
    return {r["platform"], *(d["platform"] for d in r["other_drops"])}, {"gam", "springserve"}


@held
def i_anomaly_one_ad_unit() -> Pair:
    u = plain(219).units[2]["name"]
    return flags(Account(219, [Drop({"ad_unit": u}, fill=0.4)]), dimension="ad_unit"), {
        (u, "revenue", "down"),
        (u, "fill_rate", "down"),
    }


@held
def i_totals_change_history_window() -> Pair:
    a = (
        Account(220)
        .change("li-7001", -2, 10)
        .change("li-7101", -9, 10)
        .change("li-7201", 0, 23, 59)
    )
    out = call("change_history", a)["changes"]
    return [c["entity_id"] for c in out], ["li-7201", "li-7001"]


@held
def i_floor_lowering_never_pays_for_what_is_not_there() -> Pair:
    """No bid sits under the old floor, so lowering it changes nothing."""
    out = call("floor_simulate", plain(221), new_floor=1, current_floor=2,
               bid_report="Bid range,Bids,Impressions,Revenue\n2.00-3.00,9000,4000,10\n3.00-4.00,3000,2000,7\n")  # fmt: skip
    return out["revenue_change"]["amount"], 0


@held
def i_floor_of_a_supply_tag_is_read() -> Pair:
    a = Account(222, platform=Platform.SPRINGSERVE)
    tag = next(e for e in a.ents if e.type == EntityType.SUPPLY_TAG)
    tag.attributes["floor"] = {"amount": 1.25, "currency": "USD"}
    out = call("floor_landscape", a, ad_unit=tag.id, start_date="last_7_days")
    imps = a.total("impressions", -6, ad_unit=tag.name)
    return (out["current_floor"]["amount"], out["priced_demand"]["impressions"] + out["not_subject_to_floor"]["impressions"]), (
        1.25, pytest.approx(imps, abs=2))  # fmt: skip


@held
def i_alert_message_names_the_filtered_site() -> Pair:
    s = plain(223).sites[0]
    rule = f'[[rule]]\nname = "x"\nmetric = "requests"\nfilters = {{ site = ["{s}"] }}\n'
    out = call("run_alerts", Account(223, [Drop({"site": s}, requests=0.5)]), rules=rule)["alerts"]
    return [s in x["message"] for x in out], [True]


@held
def i_scorecard_one_partner_too_big() -> Pair:
    base = plain(224)
    p = base.partners[0]
    a = Account(224, [Drop({"demand_partner": p, "site": base.sites[1]}, day=-90, ecpm=12)])
    out = call("publisher_scorecard", a)["platforms"][0]["sites"]
    return {x["site"] for x in out if any("of revenue" in r for r in x["what_moved_the_grade"])}, {
        base.sites[1]
    }


@held
def i_weekly_review_partner_back_from_nothing() -> Pair:
    p = plain(225).partners[3]
    out = call(
        "weekly_partner_review",
        Account(225, [Drop({"demand_partner": p}, day=-13, requests=0, until=-7)]),
    )["platforms"][0]
    row = next(x for x in out["partners"] if x["partner"] == p)
    return (row["revenue_last_week"]["amount"], row["revenue_change"], row["flags"]), (0, None, [])


# a third set, written before any of it ran, to have enough cases for the score


@held
def j_drop_format() -> Pair:
    u = next(u for u in plain(301).units if u["format"] == "display")
    a = Account(301, [Drop({"ad_unit": u["name"], "device": "mobile"}, hour=8, fill=0.05)])
    got = diagnose(a)["where"]
    return (got.get("ad_unit") or got.get("site"), got.get("device")), (
        u["name"] if "ad_unit" in got else u["site"], "mobile")  # fmt: skip


@held
def j_drop_two_days_ago_still_going() -> Pair:
    where = {"demand_partner": plain(302).partners[3]}
    return diagnose(Account(302, [Drop(where, day=-2, fill=0.1)])), truth(where, day=-2, hour=0, cause=None)  # fmt: skip


@held
def j_drop_country_on_one_partner() -> Pair:
    where = {"demand_partner": plain(303).partners[0], "country": "DE"}
    a = Account(303, [Drop(where, hour=6, fill=0.0)]).change("li-7001", 0, 5, 50)
    return diagnose(a), truth(where, hour=6, cause="li-7001")


@held
def j_drop_in_japan() -> Pair:
    where = {"site": plain(304).sites[2]}
    a = Account(304, [Drop(where, hour=11, requests=0.1)], timezone="Asia/Tokyo", currency="JPY")
    return diagnose(a), truth(where, hour=11, driver="requests", cause=None)


@held
def j_drop_later_change_is_not_blamed() -> Pair:
    where = {"demand_partner": plain(305).partners[1]}
    a = Account(305, [Drop(where, hour=9, fill=0.1)]).change("li-7101", 0, 15)
    return diagnose(a), truth(where, hour=9, cause=None)


@held
def j_drop_on_a_chosen_date() -> Pair:
    where = {"demand_partner": plain(306).partners[2]}
    a = Account(306, [Drop(where, day=-5, fill=0.1, until=-5)])
    return diagnose(a, day="2026-11-13"), truth(where, day=-5, cause=None)


@held
def j_no_drop_is_said() -> Pair:
    return [call("diagnose_revenue_drop", plain(s))["is_anomaly"] for s in (307, 308)], [
        False,
        False,
    ]


@held
def j_drop_everywhere_blames_no_part() -> Pair:
    r = diagnose(Account(309, [Drop({}, ecpm=0.4)]))
    return (r["where"], r["driver"], r["day"]), ({}, "ecpm", END.isoformat())


@held
def j_anomaly_site_requests_up() -> Pair:
    s = plain(310).sites[0]
    return flags(Account(310, [Drop({"site": s}, requests=2.5)]), dimension="site"), {
        (s, "revenue", "up"), (s, "requests", "up")}  # fmt: skip


@held
def j_anomaly_device_ecpm() -> Pair:
    a = Account(311, [Drop({"device": "desktop"}, ecpm=0.4)])
    return flags(a, dimension="device"), {
        ("desktop", "revenue", "down"),
        ("desktop", "ecpm", "down"),
    }


@held
def j_anomaly_none_by_country() -> Pair:
    return flags(plain(312), dimension="country"), set()


@held
def j_totals_by_country() -> Pair:
    a = plain(313)
    r = call("run_report", a, start_date="last_7_days", dimensions=["country"], sort_by="revenue")
    got = {x["country"]: x["revenue"]["amount"] for x in r["rows"]}
    return got, {c: near(a.total("revenue", -6, country=c)) for c in COUNTRIES}


@held
def j_totals_filtered_to_one_partner() -> Pair:
    a = plain(314)
    p = a.partners[1]
    r = call(
        "run_report",
        a,
        start_date="yesterday",
        dimensions=["site"],
        filters={"demand_partner": [p]},
    )
    got = {x["site"]: x["impressions"] for x in r["rows"]}
    return got, {
        s: near(a.total("impressions", demand_partner=p, site=s), places=1) for s in a.sites
    }


@held
def j_totals_month_to_date() -> Pair:
    a = plain(315)
    r = call("revenue_summary", a, start_date="this_month")["by_platform"][0]
    return r["current"]["revenue"]["amount"], near(a.total("revenue", -17))


@held
def j_bridge_adds_up_by_site() -> Pair:
    a = Account(316, [Drop({"site": plain(316).sites[0]}, day=-6, ecpm=0.5)])
    b = call("revenue_bridge", a, start_date="last_7_days", by="site")["bridges"][0]["total"]
    effects = [b[k]["amount"] for k in ("requests_effect", "fill_effect", "ecpm_effect")]
    return (sum(effects), b["main_driver"]), (
        near(a.total("revenue", -6) - a.total("revenue", -13, -7), places=0.05), "ecpm")  # fmt: skip


@held
def j_changes_of_one_line() -> Pair:
    a = Account(317).change("li-7001", -1, 10).change("li-7101", -1, 11).change("li-7001", -2, 9)
    out = call("change_history", a, entity_id="li-7001")["changes"]
    return [c["entity_id"] for c in out], ["li-7001", "li-7001"]


@held
def j_find_a_line_by_part_of_its_name() -> Pair:
    a = plain(318)
    text = str(call("find_campaign", a, query="woodgrove"))
    return ("li-8101" in text, "li-8001" in text), (True, False)


@held
def j_partner_low_on_one_line_every_day() -> Pair:
    a = plain(319)
    out = call("reconcile_delivery", a, report=to_csv(
        scale(partner_rows(a), lambda r: 0.75 if r["id"] == "li-8201" else 1.0), USUAL))  # fmt: skip
    return {i["id"]: i["gap"] for i in out["items"]}, {
        "li-8001": near(0, places=0.001), "li-8101": near(0, places=0.001), "li-8201": near(0.25, places=0.001)}  # fmt: skip


@held
def j_partner_counts_more() -> Pair:
    a = plain(320)
    out = call("reconcile_delivery", a, report=to_csv(scale(partner_rows(a), lambda r: 1.2), USUAL))
    return {i["status"] for i in out["items"]}, {"partner higher"}


@held
def j_partner_in_utc_new_york() -> Pair:
    a = plain(321)
    return verdicts(a, to_csv(utc_days(partner_rows(a), 5, "li-8001"), USUAL)), {
        **CLEAN,
        "li-8001": "time_zone",
    }


@held
def j_partner_swaps_countries() -> Pair:
    a = plain(322)
    rows = scale(
        partner_rows(a),
        lambda r: {"GB": 0.6, "DE": 1.4}.get(r["country"], 1.0) if r["id"] == "li-8101" else 1.0,
    )
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL))
    causes = {i["id"]: {h["cause"] for h in i["likely_causes"]} for i in out["items"]}
    return ("geo" in causes["li-8101"], "geo" in causes["li-8001"]), (True, False)


@held
def j_partner_stopped_for_good() -> Pair:
    a = plain(323)
    stop = END - timedelta(days=4)
    rows = scale(
        partner_rows(a), lambda r: 0.02 if r["id"] == "li-8001" and r["date"] >= stop else 1.0
    )
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL))
    top = next(i for i in out["items"] if i["id"] == "li-8001")["likely_causes"][0]
    return (top["cause"], top["details"].get("onset")), ("sudden_change", stop.isoformat())


@held
def j_report_matched_by_name_only() -> Pair:
    a = plain(324)
    cols = {**without("Line item ID"), "Campaign name": lambda r: r["name"].upper()}
    return verdicts(a, to_csv(partner_rows(a), cols)), CLEAN


@held
def j_report_with_a_total_row_and_title() -> Pair:
    a = plain(325)
    rows = partner_rows(a)
    text = (
        "Delivery report\n\n"
        + to_csv(rows, USUAL)
        + f"Total,,,,{round(sum(r['imps'] for r in rows))},1\n"
    )
    return verdicts(a, text), CLEAN


@held
def j_report_year_first_slashes() -> Pair:
    a = plain(326)
    return verdicts(
        a, to_csv(partner_rows(a), {**USUAL, "Date": lambda r: r["date"].strftime("%Y/%m/%d")})
    ), CLEAN


@held
def j_report_without_devices_or_countries() -> Pair:
    a = plain(327)
    return verdicts(a, to_csv(partner_rows(a), without("Device", "Country"))), CLEAN


@held
def j_billing_clean_in_yen() -> Pair:
    a = plain(328, currency="JPY")
    out = bill(a, partner_rows(a, 15))
    return (out["clawback_risk"]["amount"], out["invoiced"]["currency"]), (0, "JPY")


@held
def j_billing_one_line_under() -> Pair:
    a = plain(329)
    rows = partner_rows(a, 15)
    out = bill(a, scale(rows, lambda r: 0.5 if r["id"] == "li-8001" else 1.0))
    return out["clawback_risk"]["amount"], near(spend(rows, "li-8001") / 2, places=2)


@held
def j_floor_break_even_figure() -> Pair:
    r = call("floor_breakeven", plain(330), current_ecpm=4, new_ecpm=5, current_fill=0.6)
    return any(near(0.48, places=1e-4) == v for v in r.values() if isinstance(v, float)), True


@held
def j_floor_bid_report_nobody_rebids() -> Pair:
    out = call("floor_simulate", plain(331), new_floor=3, current_floor=1, rebid_share=0,
               bid_report="Bid range,Bids,Impressions,Revenue\n1.00-3.00,9000,4000,8\n3.00-5.00,3000,2000,8\n")  # fmt: skip
    return out["revenue_change"]["amount"], near(-8)


@held
def j_alert_partner_dark() -> Pair:
    p = plain(332).partners[0]
    a = Account(332, [Drop({"demand_partner": p}, requests=0)])
    out = call("run_alerts", a)["alerts"]
    return any(x["scope"] == {"demand_partner": p} and x["severity"] == "high" for x in out), True


@held
def j_alert_below_a_line() -> Pair:
    a = plain(333)
    fill = a.total("impressions") / a.total("requests")
    text = '[[rule]]\nname = "f"\nmetric = "fill_rate"\ncondition = "below"\nvalue = {}\n'
    return [
        len(call("run_alerts", a, rules=text.format(v))["alerts"])
        for v in (fill - 0.01, fill + 0.01)
    ], [0, 1]


@held
def j_weekly_review_partner_down() -> Pair:
    p = plain(334).partners[2]
    out = call(
        "weekly_partner_review", Account(334, [Drop({"demand_partner": p}, day=-6, ecpm=0.6)])
    )["platforms"][0]
    return {
        x["partner"] for x in out["partners"] if {"revenue_down", "ecpm_down"} <= set(x["flags"])
    }, {p}


@held
def j_morning_summary_revenue() -> Pair:
    a = plain(335)
    h = call("morning_summary", a)["platforms"][0]["headline"]["revenue"]
    return (h["yesterday"]["amount"], h["last_week"]["amount"]), (
        near(a.total("revenue")),
        near(a.total("revenue", -7, -7)),
    )


@held
def j_morning_summary_quiet() -> Pair:
    return [call("morning_summary", plain(s))["platforms"][0]["anomalies"] for s in (336, 337)], [
        [],
        [],
    ]


@held
def j_refresh_that_hurts() -> Pair:
    text = "Period,Page views,Impressions,Revenue\nbefore,10000,20000,50\nafter,10000,30000,42\n"
    c = call("refresh_impact", plain(338), report=text)["comparisons"][0]
    return (c["verdict"], c["page_rpm_change"], c["ecpm_change"]), ("hurts", -0.16, -0.44)


# a fourth set, written after the one miss in the third (countries that disagree both ways were never looked at)


@held
def k_countries_one_way_only() -> Pair:
    a = plain(401)
    rows = scale(
        partner_rows(a), lambda r: 0.8 if (r["id"], r["country"]) == ("li-8101", "US") else 1.0
    )
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL))
    return any(h["cause"] == "geo" for i in out["items"] for h in i["likely_causes"]), False


@held
def k_countries_swapped_a_little() -> Pair:
    a = plain(402)
    rows = scale(partner_rows(a), lambda r: {"US": 0.95, "AU": 1.05}.get(r["country"], 1.0))
    return verdicts(a, to_csv(rows, USUAL)), CLEAN


@held
def k_countries_swapped_on_two_lines() -> Pair:
    a = plain(403)
    by = {"US": 0.7, "AU": 1.3}
    rows = scale(
        partner_rows(a), lambda r: by.get(r["country"], 1.0) if r["id"] != "li-8201" else 1.0
    )
    out = call("reconcile_delivery", a, report=to_csv(rows, USUAL))
    return {
        i["id"] for i in out["items"] if any(h["cause"] == "geo" for h in i["likely_causes"])
    }, {"li-8001", "li-8101"}


@held
def k_partner_half_on_desktop() -> Pair:
    a = plain(404)
    rows = scale(
        partner_rows(a), lambda r: 0.5 if (r["id"], r["device"]) == ("li-8201", "desktop") else 0.97
    )
    return verdicts(a, to_csv(rows, USUAL)), {**CLEAN, "li-8201": "counting_method"}


@held
def k_partner_in_utc_from_tokyo() -> Pair:
    """The partner's day starts nine hours after ours: our first nine hours are booked on the day before."""
    a = plain(405, timezone="Asia/Tokyo")
    share, rows = sum(HOURS[:9]) / sum(HOURS), partner_rows(a)
    by = {(r["id"], r["date"], r["device"], r["country"]): r["imps"] for r in rows}
    out = [{**r, "imps": r["imps"] * (1 - share) + share * by.get(
        (r["id"], r["date"] + timedelta(days=1), r["device"], r["country"]), 0.0)} for r in rows]  # fmt: skip
    return set(verdicts(a, to_csv(out, without("Spend"))).values()), {"time_zone"}


@held
def k_partner_two_missing_days() -> Pair:
    a = plain(406)
    gone = {END - timedelta(days=6), END - timedelta(days=7)}
    rows = [r for r in partner_rows(a) if r["id"] != "li-8101" or r["date"] not in gone]
    return verdicts(a, to_csv(rows, USUAL)), {**CLEAN, "li-8101": "missing_days"}


@held
def k_partner_steady_ten_percent_is_within() -> Pair:
    a = plain(407)
    return verdicts(a, to_csv(scale(partner_rows(a), lambda r: 0.91), without("Spend"))), CLEAN


@held
def k_partner_knows_lines_we_do_not() -> Pair:
    a = plain(408)
    rows = partner_rows(a)
    extra = [{**rows[0], "id": "zz-9", "name": "Fourth Coffee Launch"}]
    out = call("reconcile_delivery", a, report=to_csv(rows + extra, USUAL))
    return ({i["id"] for i in out["items"]}, "1 partner item(s) did not match" in out["verdict"]), (
        set(CLEAN),
        True,
    )


@held
def k_report_semicolons_and_german_words() -> Pair:
    a = plain(409)
    cols = {
        **USUAL,
        "Spend": lambda r: f"{r['spend']:.2f}".replace(".", ","),
        "Date": lambda r: r["date"].strftime("%d.%m.%Y"),
    }
    return verdicts(a, to_csv(partner_rows(a), cols, ";")), CLEAN


@held
def k_report_from_excel_in_utf16() -> Pair:
    import tempfile
    from pathlib import Path

    a = plain(410)
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as d:
        f = Path(d) / "partner.csv"
        f.write_bytes(to_csv(partner_rows(a), USUAL, "\t").encode("utf-16"))
        return verdicts(a, str(f)), CLEAN


@held
def k_report_indian_grouping() -> Pair:
    a = plain(411)
    rows = [
        {**r, "imps": 1_250_000 + i} for i, r in enumerate(partner_rows(a)) if r["id"] == "li-8001"
    ]

    def lakh(r: Row) -> str:
        n = str(round(r["imps"]))
        return f"{n[:-5]},{n[-5:-3]},{n[-3:]}"

    out = call(
        "reconcile_delivery", a, report=to_csv(rows, {**without("Spend"), "Impressions": lakh})
    )
    return out["totals"]["partner"], sum(r["imps"] for r in rows)


@held
def k_report_empty_is_refused() -> Pair:
    try:
        call("reconcile_delivery", plain(412), report="Date,Line item ID,Impressions\n")
    except ValueError as e:
        return "no" in str(e).lower(), True
    return "no error", True


@held
def k_billing_tight_tolerance() -> Pair:
    a = plain(413)
    rows = partner_rows(a, 15)
    out = bill(a, scale(rows, lambda r: 0.96 if r["id"] == "li-8201" else 1.0), tolerance=0.02)
    return out["clawback_risk"]["amount"], near(spend(rows, "li-8201") * 0.04, places=2)


@held
def k_billing_all_lines_short() -> Pair:
    a = plain(414)
    rows = partner_rows(a, 15)
    return bill(a, scale(rows, lambda r: 0.6))["clawback_risk"]["amount"], near(
        spend(rows) * 0.4, places=2
    )


@held
def k_drop_partner_and_country_ecpm() -> Pair:
    where = {"demand_partner": plain(415).partners[3], "country": "US"}
    a = Account(415, [Drop(where, hour=5, ecpm=0.05)]).change("li-7301", 0, 4, 40)
    return diagnose(a), truth(where, hour=5, driver="ecpm", cause="li-7301")


@held
def k_drop_small_wobble_is_normal() -> Pair:
    return call("diagnose_revenue_drop", Account(416, [Drop({}, fill=0.97)]))["is_anomaly"], False


@held
def k_rise_is_not_called_a_drop() -> Pair:
    r = call("diagnose_revenue_drop", Account(417, [Drop({"device": "mobile"}, ecpm=2.0)]))
    return ("dropped" in r["verdict"].lower(), r["bridge_vs_baseline"]["main_driver"]), (
        False,
        "ecpm",
    )


@held
def k_drop_of_one_site_in_pounds() -> Pair:
    where = {"site": plain(418).sites[3]}
    a = Account(418, [Drop(where, hour=14, fill=0.05)], currency="GBP", timezone="Europe/London")
    return diagnose(a), truth(where, hour=14, cause=None)


@held
def k_anomaly_partner_timeouts_do_not_move_revenue() -> Pair:
    p = plain(419).partners[0]
    got = flags(Account(419, [Drop({"demand_partner": p}, timeouts=9)]), dimension="demand_partner")
    return {m for name, m, _ in got if m in ("revenue", "ecpm", "fill_rate")}, set()


@held
def k_anomaly_whole_account() -> Pair:
    return flags(Account(420, [Drop({}, requests=0.5)])), {
        ("requests", "down"),
        ("revenue", "down"),
    }


@held
def k_totals_two_weeks_by_device() -> Pair:
    a = plain(421)
    r = call("run_report", a, start_date="last_14_days", dimensions=["device"])
    return {x["device"]: x["impressions"] for x in r["rows"]}, {
        d: near(a.total("impressions", -13, device=d), places=1) for d in ("desktop", "mobile")}  # fmt: skip


@held
def k_floor_raise_by_hand() -> Pair:
    """2,000 impressions at 2.00 are lost, half come back at 3.00: 4.00 becomes 3.00."""
    out = call("floor_simulate", plain(422), new_floor=3, current_floor=1, rebid_share=0.5,
               bid_report="Bid range,Bids,Impressions,Revenue\n1.00-3.00,5000,2000,4\n3.00-5.00,3000,2000,8\n")  # fmt: skip
    return out["revenue_change"]["amount"], near(-1)


@held
def k_alert_direction_up_ignores_falls() -> Pair:
    rule = '[[rule]]\nname = "x"\nmetric = "revenue"\ncondition = "change"\nvalue = 0.2\ndirection = "up"\n'
    return [
        len(call("run_alerts", Account(423, [Drop({}, ecpm=e)]), rules=rule)["alerts"])
        for e in (0.5, 1.5)
    ], [0, 1]


@held
def k_alert_country_split() -> Pair:
    rule = '[[rule]]\nname = "c"\nmetric = "requests"\ndimension = "country"\n'
    out = call("run_alerts", Account(424, [Drop({"country": "AU"}, requests=0.4)]), rules=rule)[
        "alerts"
    ]
    return [x["scope"] for x in out], [{"country": "AU"}]


@held
def k_weekly_review_partner_gone() -> Pair:
    p = plain(425).partners[1]
    out = call(
        "weekly_partner_review", Account(425, [Drop({"demand_partner": p}, day=-6, requests=0)])
    )["platforms"][0]
    return [x["partner"] for x in out["partners"] if "went_dark" in x["flags"]], [p]


@held
def k_scorecard_revenue_of_the_month() -> Pair:
    a = plain(426)
    out = call("publisher_scorecard", a, month="2026-10")["platforms"][0]["sites"]
    return {s["site"]: s["revenue"]["amount"] for s in out}, {
        s: near(a.total("revenue", -48, -18, site=s)) for s in a.sites}  # fmt: skip


@held
def k_morning_summary_biggest_mover() -> Pair:
    p = plain(427).partners[0]
    out = call("morning_summary", Account(427, [Drop({"demand_partner": p}, fill=0.2)]))[
        "platforms"
    ][0]
    down = [m["value"] for m in out["top_movers_down"] if m["dimension"] == "demand_partner"]
    return down[0], p


@held
def k_refresh_no_effect() -> Pair:
    text = "Group,Page views,Impressions,Revenue\ncontrol,10000,20000,50\ntest,10000,20100,50.5\n"
    return call("refresh_impact", plain(428), report=text)["comparisons"][0][
        "verdict"
    ], "no clear effect"


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str) -> None:
    got, want = FIRST[name]()
    assert got == want


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str) -> None:
    got, want = HELD_BACK[name]()
    assert got == want


class NoFormats(Account):
    """Live GAM cannot report by display, video or CTV."""

    def report(self, query: ReportQuery) -> Report:
        if Dimension.FORMAT in query.dimensions:
            raise UnsupportedError("no formats here")
        return super().report(query)


def test_drill_down_skips_what_the_platform_cannot_report() -> None:
    r = call("diagnose_revenue_drop", NoFormats(31, [Drop({"country": "US"}, fill=0.3)]))
    assert r["where"][0]["value"] == "US"


def test_account_wide_drop_says_when_it_started() -> None:
    a = Account(32, [Drop({}, fill=0.5, day=-2)])
    r = call("diagnose_revenue_drop", a)
    assert r["where"] == [] and r["started_on"] == (END - timedelta(days=2)).isoformat()


def test_uk_and_a_title_above_the_table() -> None:
    assert normalise_country("UK") == "GB"
    rows = csv_rows("Order 4711;;;\n;;;\nName;Start;End;CPM\nA;1;2;3\n")
    assert rows[1] == ["Name", "Start", "End", "CPM"]
