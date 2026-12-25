"""Edges of billing, matching and import that a wrong sign, limit or default would move.

Written against a list of planted bugs the older tests did not notice. Synthetic data only."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from openads_core.connectors.base import ConnectorError
from openads_core.connectors.demo.connector import DemoConnector
from openads_core.reconcile import engine as E
from openads_core.reconcile import importer as I
from openads_core.reconcile.billing import billing
from openads_core.reconcile.compare import Cell, Key
from openads_core.reconcile.engine import (
    from_connector,
    from_export,
    prepare,
    reconcile,
    reconcile_billing,
)

D = date(2026, 11, 1)


def day(i: int) -> date:
    return D + timedelta(days=i)


def table(rows: list[tuple[Any, ...]], head: str) -> str:
    return head + "\n" + "\n".join(",".join(str(c) for c in r) for r in rows) + "\n"


OURS = "Date,Line Item ID,Line Item,Impressions,Revenue"
THEIRS = "Date,Line Item ID,Impressions,Spend"


def compared(
    ours: list[tuple[Any, ...]], theirs: list[tuple[Any, ...]], head: str = THEIRS, **kw: Any
) -> E.Prepared:
    side = from_export(table(ours, OURS), platform="GAM")
    return prepare(I.read_partner_report(table(theirs, head)), side, **kw)


# ----------------------------------------------------------------------------- billing


def one(ours: float, theirs: float, **kw: Any) -> Any:
    cell = Cell(ours=ours, theirs=theirs, ours_revenue=ours / 100)
    return billing({Key("a", D): cell}, {"a": "Acme"}, **kw)[0]


def test_billing_tolerance_is_inclusive_and_named() -> None:
    at = one(1000, 900)
    assert (at.payable, at.payable_basis) == (10, "ad server (gap within 10%)")
    over = one(1000, 890)
    assert over.payable == pytest.approx(8.9) and over.payable_basis == "partner (gap over 10%)"
    assert one(1000, 740, tolerance=0.25).payable_basis == "partner (gap over 25%)"
    assert one(1000, 800, tolerance=0.25).payable_basis == "ad server (gap within 25%)"


def test_billing_rounding_and_empty_gap() -> None:
    d = one(3000, 2001).as_dict("EUR")
    assert d["gap"] == 0.333 and d["ad_server_revenue"] == {"amount": 30.0, "currency": "EUR"}
    line = one(3333, 1234)
    assert line.as_dict("USD")["gap"] == 0.6298
    assert line.as_dict("USD")["payable"]["amount"] == 12.34
    assert line.as_dict("USD")["partner_revenue"]["amount"] == 12.34
    assert one(0, 0).as_dict("USD")["gap"] is None
    assert one(1000, 1500, terms="partner").clawback == 0
    assert one(1000, 1000, terms="lower").payable_basis == "ad server"
    assert one(1000, 999, terms="lower").payable_basis == "partner"


def test_billing_splits_months() -> None:
    ours = [("2026-10-31", "li-1", "Acme", 1000, 10), ("2026-11-01", "li-1", "Acme", 3000, 30)]
    theirs = [("2026-10-31", "li-1", 500, 5), ("2026-11-01", "li-1", 1500, 14.996)]
    out = reconcile_billing(compared(ours, theirs))
    assert [r["month"] for r in out["lines"]] == ["2026-10", "2026-11"]
    assert out["invoiced"] == {"amount": 40.0, "currency": "USD"}
    assert out["clawback_risk"]["amount"] == 20.0 and out["tolerance"] == 0.10
    assert "20.00 USD of 40.00 USD invoiced (50.0%)" in out["verdict"]
    assert "Largest: Acme 2026-11 15.00 USD (gap +50.0%" in out["verdict"]


def test_billing_small_risk_and_no_risk() -> None:
    ours = [("2026-11-01", "li-1", "Acme", 1000, 10)]
    small = reconcile_billing(compared(ours, [("2026-11-01", "li-1", 940, 9.4)]), terms="partner")
    assert small["verdict"].startswith("Clawback risk 0.60 USD")
    assert small["lines"][0]["clawback_risk"]["amount"] == 0.6
    none = reconcile_billing(compared(ours, [("2026-11-01", "li-1", 1000, 10)]))
    assert none["verdict"].startswith("No clawback risk")
    exact = reconcile_billing(compared(ours, [("2026-11-01", "li-1", 900, 9)]))
    assert exact["verdict"].startswith("No clawback risk")


# ----------------------------------------------------------------------------- engine: sources


def test_export_side_keeps_its_figures_and_dates() -> None:
    text = (
        "Date,Line Item ID,Line Item,Device,Country,Impressions,Revenue,Viewable impressions,"
        "Measurable impressions,Clicks\n"
        "2026-11-01,li-1,Acme,Mobile,US,100,1.5,60,80,4\n"
        "2026-11-02,li-1,Acme,Desktop,CA,200,,,,\n"
        "2026-11-03,li-1,Acme,Desktop,CA,300,3,1,2,3\n"
        "2026-11-02,li-2,Other,Desktop,CA,999,9,9,9,9\n"
    )
    side = from_export(text)
    only = [t for t in side.targets if t.id == "li-1"]
    a, b = side.fetch(only, D, day(1), ("date", "device", "country"))
    assert (a.day, a.device, a.country, a.revenue) == (D, "mobile", "US", 1.5)
    assert (a.viewable, a.measurable, a.clicks) == (60, 80, 4)
    assert (b.impressions, b.revenue, b.viewable, b.measurable, b.clicks) == (200, 0, 0, 0, 0)
    bare = side.fetch(only, None, None, ())
    assert [r.impressions for r in bare] == [100, 200, 300]
    assert {(r.day, r.device, r.country) for r in bare} == {(None, None, None)}
    assert [r.impressions for r in side.fetch(only, day(1), None, ())] == [200, 300]
    undated = from_export("Line Item ID,Impressions\nli-1,5\n")
    assert len(undated.fetch(undated.targets, D, day(1), ("date",))) == 1


def test_connector_side_groups_and_ranges(
    gam: DemoConnector, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn = gam
    side = from_connector(conn)
    groups = {t.id: t.group for t in side.targets}
    ents = {e.id: e for e in conn.entities()}
    for t in side.targets:
        a = ents[t.id].attributes
        partner = a.get("demand_partner")
        if a.get("advertiser"):
            assert groups[t.id] == a["advertiser"]
        elif partner and partner.lower() not in ("direct", "house"):
            assert groups[t.id] == partner
        else:
            parent = ents.get(ents[t.id].parent_id or "")
            assert groups[t.id] == (parent.name if parent else ents[t.id].name)

    asked: list[Any] = []
    real = conn.report

    def report(q: Any) -> Any:
        asked.append(q)
        return real(q)

    monkeypatch.setattr(conn, "report", report)
    today = datetime.now(ZoneInfo(conn.timezone)).date()
    lines = [t for t in side.targets if t.type == "line_item"][:2]
    for start, end in ((None, None), (D, None), (None, D)):
        side.fetch(lines, start, end, ())
        assert asked[-1].end_date == today - timedelta(days=1)
        assert asked[-1].start_date == today - timedelta(days=30)
    rows = side.fetch(lines, D, day(1), ("date",))
    assert {r.entity for r in rows} <= {t.id for t in lines} and {r.day for r in rows} <= {
        D,
        day(1),
    }
    assert list(asked[-1].filters.values()) == [[t.id for t in lines]]

    monkeypatch.setattr(E, "MAX_FILTER", 2)
    side.fetch(lines, D, day(1), ())
    assert asked[-1].filters
    monkeypatch.setattr(E, "MAX_FILTER", 1)
    # Without the filter the answer is the same: other items' rows are dropped here.
    assert side.fetch(lines, D, day(1), ("date",)) == rows and not asked[-1].filters


# ----------------------------------------------------------------------------- engine: prepare


def test_other_items_and_days_are_left_out() -> None:
    ours = [(day(i), li, li, 100, 1) for i in range(-2, 5) for li in ("li-1", "li-2")]
    theirs = [(day(i), li, 90, 1) for i in range(3) for li in ("li-1", "li-2", "zz")]
    p = compared(ours, theirs, entity="LI-1")
    assert set(p.targets) == {"li-1"} and len(p.ledger) == 3
    assert sum(c.ours for c in p.ledger.values()) == 300
    assert sum(c.theirs for c in p.ledger.values()) == 270
    assert p.edges == {"li-1": {day(-1): 100.0, day(3): 100.0}}
    assert p.unmatched == [{"partner_row": "zz", "impressions": 270}]
    cut = compared(ours, theirs, start=D, end=day(1))
    assert sum(c.theirs for c in cut.ledger.values()) == 360
    assert cut.edges["li-2"] == {day(-1): 100.0, day(2): 100.0}


def test_edge_days_add_up_across_devices() -> None:
    head = "Date,Line Item ID,Device,Impressions"
    ours = [(day(i), "li-1", dev, 100) for i in range(4) for dev in ("Mobile", "Desktop")]
    p = prepare(
        I.read_partner_report(table([(day(1), "li-1", "Mobile", 9)], head)),
        from_export(table(ours, head)),
    )
    assert p.edges == {"li-1": {D: 200.0, day(2): 200.0}}


@pytest.mark.parametrize(
    ("spend_head", "cell", "ours", "kept"),
    [
        ("Spend (EUR)", "5", "USD", False),
        ("Spend (USD)", "5", "USD", True),
        ("Spend (USD)", "5", "CAD", False),
        ("Spend", "$5", "CAD", True),
        ("Spend", "$5", "EUR", False),
        ("Spend", "5", "EUR", True),
    ],
)
def test_money_is_compared_only_in_one_currency(
    spend_head: str, cell: str, ours: str, kept: bool
) -> None:
    side = from_export(table([(D, "li-1", "Acme", 100, 5)], OURS), currency=ours)
    head = f"Date,Line Item ID,Impressions,{spend_head}"
    p = prepare(I.read_partner_report(table([(D, "li-1", 100, cell)], head)), side)
    (c,) = p.ledger.values()
    assert (c.theirs_spend == 5) is kept
    assert any("spend was left out" in n for n in side.notes) is not kept


# ----------------------------------------------------------------------------- engine: reconcile


def run(ours: float, theirs: float, n: int = 1, **kw: Any) -> dict[str, Any]:
    p = compared(
        [(day(i), "li-1", "Acme", ours, 1) for i in range(n)],
        [(day(i), "li-1", theirs, 1) for i in range(n)],
    )
    return reconcile(p, **kw)


def test_verdict_numbers() -> None:
    fine = run(3000, 2901)
    assert fine["verdict"] == (
        "All 1 matched item(s) are within 10%; total gap +3.3% (2026-11-01 – 2026-11-01)."
    )
    assert fine["totals"] == {"ad_server": 3000, "partner": 2901, "gap": 0.033}
    assert fine["items"][0]["gap"] == 0.033 and fine["escalation_note"] is None
    assert run(33333, 32345)["totals"]["gap"] == run(33333, 32345)["items"][0]["gap"] == 0.0296
    bad = run(3000, 2400)
    assert bad["verdict"].startswith("1 of 1 matched item(s) are over the 10% threshold. Acme")
    assert "Total gap +20.0%." in bad["verdict"] and "(li-1) +20.0%" in bad["verdict"]
    assert bad["min_impressions"] == 1000 and "(per day: 33)" in bad["assumptions"][1]
    assert "Compared the same dates (2026-11-01 – 2026-11-01) at the date level" in str(
        bad["escalation_note"]
    )


def test_low_volume_limit() -> None:
    assert run(1000, 500)["items"][0]["status"] == "partner lower"
    assert run(999, 500)["items"][0]["status"] == "low volume"
    empty = run(0, 0)
    assert empty["totals"]["gap"] is None and empty["items"][0]["gap"] is None


def test_daily_slices_use_the_daily_limit() -> None:
    ours = [(day(i), "li-1", "Acme", 40, 1) for i in range(30)]
    theirs = [(day(i), "li-1", 20 if i < 7 else 40, 1) for i in range(30)]
    item = reconcile(compared(ours, theirs))["items"][0]
    assert item["status"] == "partner lower"
    assert len(item["flagged_slices"]) == 5
    assert item["flagged_slices"][0]["slice"].startswith("date=2026-11-0")
    quiet = [(d, li, n, 30, r) for d, li, n, _, r in ours]
    halved = [(d, li, 15, s) for d, li, _, s in theirs]
    assert reconcile(compared(quiet, halved))["items"][0]["flagged_slices"] == []


def test_days_that_cancel_out() -> None:
    ours = [(day(i), li, li, 1000, 1) for i in range(12) for li in ("li-1", "li-2")]
    theirs = [
        (day(i), li, 1000 + (300 if i % 2 else -300) * (li == "li-1" and 2 <= i < 6), 1)
        for i in range(12)
        for li in ("li-1", "li-2")
    ]
    out = reconcile(compared(ours, theirs))
    got = {x["id"]: x["status"] for x in out["items"]}
    assert got == {"li-1": "daily gaps cancel", "li-2": "within threshold"}
    assert "li-1 (li-1) agrees over the period but not by day" in out["verdict"]
    assert "2026-11-03" in out["escalation_note"]
    two = [(d, li, 1000 if d >= day(4) else n, s) for d, li, n, s in theirs]
    calm = reconcile(compared(ours, two))
    assert {x["status"] for x in calm["items"]} == {"within threshold"}


def test_changes_are_read_only_when_something_is_off() -> None:
    def ask(theirs: float) -> list[tuple[str, date, date]]:
        p = compared(
            [(day(i), "li-1", "Acme", 10000, 1) for i in range(5)],
            [(day(i), "li-1", theirs, 1) for i in range(5)],
        )
        calls: list[tuple[str, date, date]] = []
        p.side.changes = lambda i, s, e: calls.append((i, s, e)) or []  # type: ignore[func-returns-value]
        reconcile(p)
        return calls

    assert ask(9600) == [("li-1", day(-3), day(4))]
    assert ask(9900) == []


def test_undated_reports() -> None:
    head = "Line Item ID,Impressions"
    p = prepare(
        I.read_partner_report("Line Item ID,Impressions\nli-1,2000\n"),
        from_export(f"{head}\nli-1,4000\n"),
    )
    out = reconcile(p)
    assert out["compared_at"] == ["total"] and out["items"][0]["flagged_slices"] == []
    assert "at the total level" in out["escalation_note"]
    assert "(? – ?)" in out["escalation_note"]
    assert reconcile_billing(p)["lines"][0]["month"] == "all"


# ----------------------------------------------------------------------------- importer


def test_header_choice() -> None:
    d = I.detect_columns
    assert d(["Flight start date", "Our report date", "Imps"]) == {
        "date": "Our report date",
        "impressions": "Imps",
    }
    assert "date" not in d(["End date", "Imps"])
    assert d(["Partner line item", "Imps (net)"])["name"] == "Partner line item"
    assert "ivt" not in d(["IVT notes column", "Imps"])  # three letters are too few to guess on
    assert d(["Imps", "Impressions"])["impressions"] == "Impressions"
    assert d(["Net Impressions", "Our Gross Impressions"]) == {
        "impressions": "Net Impressions",
        "gross_impressions": "Our Gross Impressions",
    }


def test_numbers() -> None:
    n = I.parse_number
    assert n("1.234,56") == 1234.56 and n("1.234.567") == 1234567 and n("12,5") == 12.5
    assert n("1,234,567") == 1234567 and n("12,34,567") == 1234567 and n(",5") == 0.5
    assert n("1.234") == 1.234 and n("1.234", True) == 1234 and n("1,5", True) == 1.5
    assert n("1.5e3") == 1500 and n("5 EUR") == 5 and n("1e999") is None
    assert n(".5") == 0.5 and n("-7") == -7


def test_date_order() -> None:
    o = I.date_order
    assert o(["03/11/2026", "04/11/2026", "05/11/2026"]) == "dmy"
    assert o(["03/11/2026", "04/11/2026"]) == "mdy"
    assert o(["03/11/2026", "04/11/2026", "06/11/2026"]) == "mdy"
    assert o(["03/10/2026", "04/11/2026", "05/11/2026"]) == "mdy"
    assert o(["12/11/2026"]) == "mdy" and o(["13/11/2026"]) == "dmy" and o(["11/13/2026"]) == "mdy"
    assert o(["11/12/2026", "12/12/2026", "10/12/2026"]) == "dmy"


def test_dates() -> None:
    d = I.parse_date
    assert d("11/03/26") == date(2026, 11, 3) and d("03.11.2026") == date(2026, 11, 3)
    assert d("11.13.2026") == date(2026, 11, 13) and d("01.12.2026") == date(2026, 12, 1)
    assert d("2026-11-03 04:00") == d("2026-11-03T04:00:00Z") == date(2026, 11, 3)
    assert d("13/13/2026") is None and d("  ") is None and d("11/03/2026x") is None


def test_devices_and_countries() -> None:
    v = I.normalise_device
    assert v("Samsung smart TV") == "ctv" and v("Android phone") == "mobile"
    assert v("my tv set") == "my tv set"  # two letters are too few to guess on
    assert v("PC") == "desktop" and v("Fridge") == "fridge" and v(" ") is None
    c = I.normalise_country
    assert (c("UK"), c("fr"), c("Germany"), c("12"), c("Peru")) == ("GB", "FR", "DE", "12", "Peru")


def test_decimal_comma() -> None:
    f = I.decimal_comma
    assert f(["1.234"], []) and f(["1.234", "2.345.678"], ["5"]) and f([], ["1,50"])
    assert not f(["1.234", "5.67"], []) and not f([], []) and not f(["1234"], [])
    assert not f([], ["1.50"]) and not f(["1,234"], ["1,234.50"]) and f([], ["1.234,5"])
    assert not f(["1.234", "12.3456"], [])


HEAD = "Date,Deal ID,Impressions"


def notes(body: str, head: str = HEAD) -> str:
    return " | ".join(I.read_partner_report(f"{head}\n{body}\n").notes)


def test_notes_say_what_was_assumed() -> None:
    assert "No day above 12" in notes("11/03/2026,d,5")
    assert notes("11/12/2026,d,5\n11/13/2026,d,5") == "Dates read as month/day/year."
    assert "No day above 12" in notes("11/12/2026,d,5")
    assert notes("13/11/2026,d,5") == notes("03.11.2026,d,5") == "Dates read as day/month/year."
    assert notes("2026-11-03,d,5") == ""
    assert "Skipped 1 row(s)" in notes("2026-11-03,d,5\nTotal,,5")
    assert "Skipped 2 row(s)" in notes("2026-11-03,d,5\nlater,d,5\n2026-11-04,d,")
    assert notes("d,5", "Deal ID,Impressions") == ""


@pytest.mark.parametrize(
    ("head", "cell", "currency", "bare"),
    [
        ("Spend (GBP)", "5", "GBP", False),
        ("Spend", "5 EUR", "EUR", False),
        ("Spend", "£5", "GBP", False),
        ("Spend", "$5", "USD", True),
        ("Spend", "CAD $5", "CAD", False),
        ("Spend", "5", None, False),
    ],
)
def test_report_currency(head: str, cell: str, currency: str | None, bare: bool) -> None:
    t = I.read_partner_report(f"{HEAD},{head}\n2026-11-01,d,9,{cell}\n")
    assert (t.currency, t.dollar_sign) == (currency, bare)
    plain = I.read_partner_report(f"{HEAD}\n2026-11-01,d,9\n")
    assert (plain.currency, plain.dollar_sign) == (None, False)


def test_invalid_traffic_columns() -> None:
    def ivt(head: str, cells: str) -> tuple[bool, float | None]:
        t = I.read_partner_report(f"{HEAD},{head}\n2026-11-01,d,9,{cells}\n")
        return t.has("ivt"), t.rows[0].ivt

    assert ivt("GIVT", "3") == (True, 3) and ivt("SIVT", "4") == (True, 4)
    assert ivt("GIVT,SIVT", "3,4") == (True, 7) and ivt("GIVT,SIVT", ",") == (True, None)
    assert ivt("IVT,GIVT", "9,2") == (True, 9) and ivt("Clicks", "1") == (False, None)
    assert ivt("IVT", "") == (True, None)


def test_report_description_and_labels() -> None:
    t = I.read_partner_report(
        "Title\n\nDate,Deal ID,Deal Name,Impressions\n2026-11-01,d-1,One,5\n2026-11-03,,Two,5\n"
        "2026-11-02,,,5\n"
    )
    assert t.describe()["date_range"] == ["2026-11-01", "2026-11-03"]
    assert [r.key_label for r in t.rows] == ["d-1", "Two", "(no id or name)"]
    assert t.skipped == 0 and t.notes[0].startswith("Skipped 1 line(s) above")
    assert I.read_partner_report("Deal ID,Impressions\nd,5\n").describe()["date_range"] is None


def test_missing_file_or_text() -> None:
    with pytest.raises(I.ReportImportError, match="file not found"):
        I.load_text("nowhere.csv")
    assert I.load_text("a.csv\nb.csv") == "a.csv\nb.csv"
    long = "x" * 1020 + ".csv"
    assert I.load_text(long) == long
    with pytest.raises(I.ReportImportError, match="file not found"):
        I.load_text("x" * 1019 + ".csv")


ORDER = {
    "line_name": ("line_name", "line"),
    "goal_impressions": ("impressions", "goal"),
    "cpm": ("cpm",),
    "start_date": ("start",),
    "end_date": ("end",),
}


def order(text: str) -> list[dict[str, str]]:
    return I.read_order(text, ORDER, ("line_name",))


def test_order_rows() -> None:
    assert order(
        "Order 7\nLine only\nLine,Goal,Impressions,CPM,Start,End\n"
        "A,1000,7,2.50,03/11/2026,13/11/2026\nB,n/a,8\n,,,\nTotal,1000\n"
    ) == [
        {
            "line_name": "A",
            "goal_impressions": "1000",
            "cpm": "2.5",
            "start_date": "2026-11-03",
            "end_date": "2026-11-13",
        },
        {"line_name": "B"},
    ]
    assert order("Line\nA\nB\n") == [{"line_name": "A"}, {"line_name": "B"}]


def test_order_refusals() -> None:
    for text, message in (
        ("gone.csv", "IO file not found: gone.csv"),
        ("", "no header row"),
        ("Goal,CPM\n1,2\n", "the IO needs a line name column"),
        ("Line,Goal\n", "no line rows"),
        ("Line,Start\nA,soon\n", "cannot read the date 'soon'"),
    ):
        with pytest.raises(ConnectorError, match=message):
            order(text)
    assert order("Line,Goal\ngone.csv,5\n")[0]["line_name"] == "gone.csv"


# ----------------------------------------------------------------------------- second pass


def test_billing_cents_and_wide_tolerance() -> None:
    d = one(1000 / 3, 1000 / 3).as_dict("USD")
    assert d["invoiced"]["amount"] == 3.33
    assert one(1000, 500, tolerance=0.6).payable_basis == "ad server (gap within 60%)"
    assert one(1000, 300, tolerance=0.6).payable_basis == "partner (gap over 60%)"
    ours = [("2026-11-01", "li-1", "Acme", 1000, 10.006)]
    out = reconcile_billing(compared(ours, [("2026-11-01", "li-1", 1000, 0.006)]), terms="partner")
    assert out["invoiced"]["amount"] == 10.01 and out["clawback_risk"]["amount"] == 10.0
    assert "(99.9%)" in out["verdict"]


def test_connector_side_splits_and_changes(gam: DemoConnector) -> None:
    side = from_connector(gam)
    lines = [t for t in side.targets if t.type == "line_item"]
    start, end = date(2026, 11, 20), date(2026, 11, 21)
    by_device = side.fetch(lines, start, end, ("device",))
    assert {r.device for r in by_device} > {"mobile"} and {r.country for r in by_device} == {None}
    by_country = side.fetch(lines, start, end, ("country",))
    assert "US" in {r.country for r in by_country} and {r.device for r in by_country} == {None}
    tz = ZoneInfo(gam.timezone)
    log = gam.changes(datetime(2026, 9, 10, tzinfo=tz), datetime(2026, 12, 4, tzinfo=tz))
    first = log[0].entity_id
    got = side.changes(first, date(2026, 9, 10), date(2026, 12, 3))
    assert len(got) == sum(e.entity_id == first for e in log) < len(log)
    assert {g["entity_id"] for g in got} == {first}


def test_labels_filters_and_notes() -> None:
    head = "Date,Line Item ID,Line Item,Impressions,Spend"
    ours = [(D, "li-1", "Acme Spring", 1000, 1), (D, "li-2", "Beta", 5000, 1)]
    theirs = [(D, "li-1", "Acme Spring", 900, 1), (D, "", "Beta", 100, 1)]
    p = compared(ours, theirs, head)
    assert [m["partner_label"] for m in p.matches] == ["li-1 / Acme Spring", "Beta"]
    assert p.side.notes == ["Ad-server side read from an export: no issues"]
    assert set(compared(ours, theirs, head, entity="spring").targets) == {"li-1"}
    assert set(compared(ours, theirs, head, entity="li-1").targets) == {"li-1"}
    with pytest.raises(ValueError, match=r"matched: li-1, li-2\)"):
        compared(ours, theirs, head, entity="gamma")
    out = reconcile(p)
    assert [x["id"] for x in out["items"]] == ["li-2", "li-1"]  # the largest difference first
    assert out["items"][0]["difference"] == 4900
    ids_only = compared(ours, [(D, "li-1", 900, 1)])
    assert ids_only.matches[0]["partner_label"] == "li-1"
    # A column that is there but empty is not a way to compare.
    blank = prepare(
        I.read_partner_report("Date,Line Item ID,Device,Impressions\n2026-11-01,li-1,,5\n"),
        from_export(table(ours, OURS)),
    )
    assert blank.dims == ("date",)


def test_devices_and_countries_are_kept_apart() -> None:
    head = "Date,Line Item ID,Device,Country,Impressions"
    ours = [(D, "li-1", dev, c, 10000) for dev in ("Mobile", "Desktop") for c in ("US", "CA")]
    theirs = [(D, "li-1", dev, c, 12000 if c == "US" else 8000) for _, _, dev, c, _ in ours]
    p = prepare(I.read_partner_report(table(theirs, head)), from_export(table(ours, head)))
    assert {(k.device, k.country) for k in p.ledger} == {
        (d, c) for d in ("mobile", "desktop") for c in ("US", "CA")
    }
    item = reconcile(p)["items"][0]
    assert item["status"] == "within threshold"
    assert {s["slice"]: s["gap"] for s in item["flagged_slices"]} == {
        "country=US": -0.2,
        "country=CA": 0.2,
    }
    assert any(h["cause"] == "geo" for h in item["likely_causes"])
    # One country alone is not "far apart both ways".
    one_off = [(d, li, dev, c, 10500 if c == "US" else 7900) for d, li, dev, c, _ in ours]
    q = prepare(I.read_partner_report(table(one_off, head)), from_export(table(ours, head)))
    assert len(reconcile(q)["items"][0]["flagged_slices"]) == 1


def test_only_undated_devices() -> None:
    head = "Line Item ID,Device,Impressions"
    ours = [("li-1", "Mobile", 3000), ("li-1", "Desktop", 3000)]
    theirs = [("li-1", "Mobile", 1999), ("li-1", "Desktop", 3000)]
    p = prepare(I.read_partner_report(table(theirs, head)), from_export(table(ours, head)))
    out = reconcile(p)
    assert out["items"][0]["flagged_slices"] == [
        {"slice": "device=mobile", "ad_server": 3000, "partner": 1999, "gap": 0.3337}
    ]
    assert "at the device level" in out["escalation_note"]


def test_three_bad_days_in_the_middle_are_noticed() -> None:
    def ask(bad: int) -> list[Any]:
        ours = [(day(i), "li-1", "Acme", 40000, 1) for i in range(30)]
        theirs = [(day(i), "li-1", 34000 if 9 < i < 10 + bad else 40000, 1) for i in range(30)]
        p = compared(ours, theirs)
        calls: list[Any] = []
        p.side.changes = lambda i, s, e: calls.append(i) or []  # type: ignore[func-returns-value]
        status = reconcile(p)["items"][0]["status"]
        return [len(calls), status]

    assert ask(2) == [0, "within threshold"]
    assert ask(3) == [1, "daily gaps cancel"]


def test_a_bad_first_or_last_day_is_noticed() -> None:
    for bad, noticed in ((0, 1), (29, 1), (15, 0)):
        ours = [(day(i), "li-1", "Acme", 40000, 1) for i in range(30)]
        theirs = [(day(i), "li-1", 34000 if i == bad else 40000, 1) for i in range(30)]
        p = compared(ours, theirs)
        calls: list[Any] = []
        p.side.changes = lambda i, s, e, c=calls: c.append(i) or []  # type: ignore[misc]
        reconcile(p)
        assert len(calls) == noticed, bad


def test_long_lists_are_cut_and_figures_rounded() -> None:
    items = [f"li-{i}" for i in range(1, 6)]
    ours = [(D, li, li, 9999, 1.239) for li in items]
    theirs = [(D, li, 6666, 0.826) for li in items]
    p = compared(ours, theirs)
    p.side.changes = lambda i, s, e: [{"at": f"2026-11-0{n}", "n": n} for n in range(1, 9)]
    out = reconcile(p)
    first = out["items"][0]
    assert first["revenue"]["amount"] == 1.24 and first["partner_spend"] == 0.83
    assert first["gap"] == 0.3333 and len(first["changes_nearby"]) == 5
    assert "li-3 (li-3) +33.3%" in out["verdict"] and "li-4" not in out["verdict"]
    assert out["period"]["start"] == out["period"]["end"] == "2026-11-01"
    assert "rows to li-1 by id." in out["escalation_note"]
    wide = reconcile(compared(ours, theirs), threshold=0.6)
    assert wide["verdict"].startswith("All 5 matched item(s) are within 60%")
    strict = [(d, li, 999, s) for d, li, _, s in theirs]
    wide = reconcile(compared(ours, strict), threshold=0.6)
    assert "over the 60% threshold" in wide["verdict"]
    moved = compared(ours, [(day(2), li, 6666, 1) for li in items], start=D, end=day(2))
    assert "(2026-11-01 – 2026-11-03)" in reconcile(moved)["escalation_note"]


def test_a_day_only_the_partner_has() -> None:
    ours = [(day(i), "li-1", "Acme", 5000, 1) for i in range(4)]
    theirs = [(day(i), "li-1", 5000, 1) for i in range(6)]
    item = reconcile(compared(ours, theirs))["items"][0]
    assert {s["slice"]: s["gap"] for s in item["flagged_slices"]} == {
        "date=2026-11-05": -1.0,
        "date=2026-11-06": -1.0,
    }


def test_number_and_date_corners() -> None:
    assert I.parse_number("(5") == 5 and I.parse_number("5)") == 5
    # 10/13, 11/13, 12/13: a run of first parts, but no month has 13 in it.
    assert I.date_order(["10/13/2026", "11/13/2026", "12/13/2026"]) == "mdy"
    assert I.detect_columns(["Partner deal", "Imps"])["name"] == "Partner deal"
    assert I.normalise_device("Roku OTT box") == "ctv"


def test_rows_are_read_in_place() -> None:
    t = I.read_partner_report(
        "Made up\nRegion,Date,Deal ID,Impressions,Clicks\n"
        "Total,2026-11-01,d,99,1\nEast,2026-11-01,d,5\n,2026-11-02,d,n/a\n,soon,d,7\n"
        "Total,2026-11-01,d,99,1\nWest,2026-11-03,d,6,2\n"
    )
    assert [(r.line, r.impressions, r.clicks) for r in t.rows] == [(4, 5, None), (8, 6, 2)]
    assert t.skipped == 4
    two = I.read_partner_report("Made up\nDeal ID,Impressions\nd,5\n")
    assert two.rows[0].entity_id == "d"
    title = I.read_partner_report("Campaign report\nDeal ID,Impressions\nd,5\n")
    assert title.columns == {"id": "Deal ID", "impressions": "Impressions"}


def test_gross_only_and_european_counts() -> None:
    both = I.read_partner_report("Deal ID,Gross Impressions,Net Impressions\nd,9,5\n")
    assert "Compared 'Net Impressions' (not 'Gross Impressions')." in both.notes
    gross = I.read_partner_report("Deal ID,Gross Impressions\nd,9\n")
    assert gross.rows[0].impressions == 9 and gross.notes == []
    eu = I.read_partner_report("Deal ID;Impressions\nd;1.234\n")
    assert eu.rows[0].impressions == 1234 and "decimal comma" in eu.notes[0]


def test_order_header_with_two_known_columns() -> None:
    assert order("Line for Acme\nLine,CPM\nA,5\n") == [{"line_name": "A", "cpm": "5"}]
    assert order("CPM\nLine,CPM\nA,5\n") == [{"line_name": "A", "cpm": "5"}]
