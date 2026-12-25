"""Month close: refusals, the finance CSV and the demo month. Known answers: test_close_cases.py."""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from typing import Any

import pytest
from test_close_cases import IO_A, IO_B, IO_HEAD, PAY_HEAD, A, B, X, ads, close, counts, rep

from openads_core.connectors.base import ConnectorError
from openads_core.connectors.demo.connector import DemoConnector
from openads_core.connectors.demo.samples import month_close_files
from openads_core.model import Platform
from openads_core.reconcile import close as M
from openads_core.reconcile.close import Line, agreed_count, parse_month, table_currency
from openads_core.runtime import Runtime
from openads_core.tools import reconcile as R

IO = IO_HEAD + IO_A


def tool(rt: Runtime) -> Any:
    return {s.name: s.fn for s in R.build(rt)}["month_close"]


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"io": IO.replace("CPM", "CPM (EUR)")}, "the IO is in EUR and the ad server in USD"),
        ({"io": IO.replace(",10\n", ",€10\n")}, "the IO is in EUR"),
        ({"io": IO.replace("30000", "2.5m")}, "write the number in full"),
        ({"io": IO.replace("30000", "30k")}, "write the number in full"),
        ({"io": IO.replace("30000", "lots")}, "cannot read the booked impressions 'lots'"),
        ({"io": IO.replace("30000", "-5")}, "negative figure"),
        ({"io": IO.replace("2026-11-30", "2026-10-30")}, "ends before it starts"),
        ({"io": "a,b\n1,2\n"}, "the IO needs a line name"),
        ({"payments": "Partner,Note\nAcme Media,hello\n"}, "needs a paid, final revenue"),
        ({"payments": "Date,Amount\n2026-11-01,5\n"}, "the payment file needs a partner"),
        ({"payments": PAY_HEAD + "Acme Media,sometime,1,,1\n"}, "cannot read the month 'sometime'"),
        ({"payments": PAY_HEAD + "Acme Media,2026-11,€1,,$1\n"}, "mixes currencies"),
        ({"payments": "Partner,Paid (GBP)\nAcme Media,5\n"}, "the payment file is in GBP"),
        ({"payments": PAY_HEAD + "Acme Media,2026-11,soon,,\n"}, "cannot read the final amount"),
        ({"terms": "whatever"}, "terms must be one of"),
        ({"tolerance": 10}, "tolerance is a fraction"),
        ({"month": "2026-13"}, "write it as YYYY-MM"),
        ({"month": "2026-12", "tolerance": 1}, "tolerance is a fraction"),
        ({"month": "2027-01"}, "no complete day yet"),
    ],
)
def test_refusals(kw: dict[str, Any], message: str) -> None:
    with pytest.raises((ConnectorError, ValueError), match=message):
        close(ads(A), **kw)


def test_months() -> None:
    for text in ("2026-11", "2026/11", "202611", "11/2026", "Nov 2026", "november-26", "Nov '26",
                 "2026-11-30", "11/30/2026"):  # fmt: skip
        assert parse_month(text) == "2026-11", text
    assert parse_month("1/2027") == "2027-01"
    for text in ("", "0/2026", "2026", "Smarch 2026"):
        with pytest.raises(ConnectorError):
            parse_month(text)


def test_currency_is_read_from_money_only() -> None:
    assert table_currency("Name,Amount paid (USD)\nx,1\n", "it") == ("USD", False)
    assert table_currency("Name,cpm_eur\nx,1\n", "it") == ("EUR", False)
    assert table_currency("Name,Amount\nx,$1.50\n", "it") == ("USD", True)
    assert table_currency("Name,Amount ($)\nx,1\n", "it") == ("USD", True)
    assert table_currency("Name,Currency\nx,gbp\n", "it") == ("GBP", False)
    assert table_currency("Name,Amount\nGBP Spring €5 off,1\n", "it") == (None, False)


def test_agreed_count_edges() -> None:
    within = "ad_server_within_tolerance"
    assert agreed_count(100, 90, within, 0.10)[0] == 100
    assert agreed_count(100, 89, within, 0.10) == (89, "partner (gap over 10%)", False)
    assert agreed_count(0, 50, within, 0.10)[0] == 50
    assert agreed_count(100, None, "partner", 0.10)[2] is True
    assert agreed_count(100, None, "ad_server", 0.10)[2] is False
    assert agreed_count(100, 100, "lower", 0.10)[1] == "ad server"


def test_month_that_is_not_over() -> None:
    out = close(
        ads(A, days=range(1, 7), month=12),
        month="this_month",
        io=IO.replace("2026-11-01,2026-11-30", "2026-12-01,2026-12-31"),
        terms="ad_server",
    )
    assert out["month"] == "2026-12" and out["status"] == "month not over"
    assert out["lines"][0]["delivered"] == 6000 and out["make_goods"] == []
    assert "provisional" in out["verdict"]


def test_finance_csv_adds_up_and_is_safe_to_open() -> None:
    evil = '=HYPERLINK("http://x.example")'
    name = evil.replace('"', '""')
    out = close(ads(A, X), io=IO.replace("Acme Media", f'"{name}"'), partner_reports=[rep(X)])
    rows = list(csv.DictReader(io.StringIO(out["finance_csv"])))
    assert sum(float(r["payable"]) for r in rows) == out["totals"]["payable"]["amount"] == 480
    assert rows[0]["partner"] == "'" + evil
    assert [r["provisional"] for r in rows] == ["yes", "no"]


def test_a_missing_figure_stays_empty() -> None:
    out = close(ads(X))
    row = next(csv.DictReader(io.StringIO(out["finance_csv"])))
    assert (row["payable"], row["partner_impressions"], row["provisional"]) == ("", "", "yes")
    assert out["partners"][0]["payable"] is None and out["partners"][0]["paid"] is None
    assert "nothing can be billed yet" in out["verdict"]


def test_nothing_to_close() -> None:
    out = close(ads(A, days=range(1, 5), month=9))
    assert out["verdict"].startswith("Nothing to close for 2026-11")


@pytest.mark.parametrize("platform", ["gam", "springserve"])
def test_demo_month_finds_what_was_planted(rt: Runtime, platform: str) -> None:
    out = tool(rt)(io="demo:month_close", platform=platform)
    assert out["month"] == "2026-11" and out["status"] == "needs files"
    status = [p["status"] for p in out["partners"]]
    assert status.count("short") == 1 and status.count("no payment record") == 1
    short = next(p for p in out["partners"] if p["status"] == "short")
    assert short["likely_reason"] == "the partner's deductions explain all of it"
    assert short["difference"]["amount"] == -short["deductions"]["amount"]
    owed = out["make_goods"]
    assert len(owed) == 1
    assert owed[0]["impressions_owed"] / owed[0]["booked"] == pytest.approx(0.1 / 1.1, abs=1e-3)
    assert len(out["over_delivery"]) == (1 if platform == "gam" else 0)
    assert len(out["missing"]) == 1


def test_which_account(rt: Runtime) -> None:
    with pytest.raises(ValueError, match="name the platform"):
        tool(rt)()
    out = tool(rt)(platform="springserve", month="last month")
    assert out["totals"]["payable"] is None and out["totals"]["estimated"]["amount"] > 0
    rt.today_override = date(2026, 12, 1)
    with pytest.raises(ValueError, match="no complete day yet"):
        tool(rt)(platform="gam", month="this_month")


# ----------------------------------------------------------------------------- the small parts


def line(**kw: Any) -> Line:
    return Line("li-1", "Acme Spring", "Acme", True, **kw)


def test_final_says_whose_count_and_that_it_is_final() -> None:
    assert agreed_count(100, 90, "partner", 0.1) == (90, "partner", False)
    assert agreed_count(100, 90, "lower", 0.1) == (90, "partner (lower)", False)
    assert agreed_count(90, 100, "lower", 0.1) == (90, "ad server", False)


def test_settle_rounds_to_cents_and_warns_about_a_missing_past() -> None:
    nov, end = date(2026, 11, 1), date(2026, 11, 30)
    ln = line(booked=2000, cpm=10.0, delivered=1234.56, partner=1234.56, estimated=1.0)
    ln.flight = (nov, end)
    M._settle(ln, "partner", 0.1, nov, end)
    assert ln.payable == ln.partner_value == 12.35 and ln.notes == []
    assert ln.owed == pytest.approx(765.44)
    ln = line(booked=2000, delivered=3000, estimated=10)
    M._settle(ln, "ad_server", 0.1, nov, end)
    assert ln.payable == 6.67 and ln.not_billable == 1000 and ln.owed == 0
    for prior, begins, warned in ((0, nov - timedelta(days=1), 1), (5, nov - timedelta(days=1), 0),
                                  (0, nov, 0)):  # fmt: skip
        ln = line(booked=2000, cpm=1.0, delivered=1000, prior=prior, flight=(begins, end))
        M._settle(ln, "ad_server", 0.1, nov, end)
        assert len(ln.notes) == warned
    for ends, owed in ((end, 1000), (nov, 1000), (end + timedelta(days=1), 0)):
        ln = line(booked=2000, cpm=1.0, delivered=1000, flight=(nov, ends))
        M._settle(ln, "ad_server", 0.1, nov, end)
        assert ln.owed == owed


def test_reason_limits() -> None:
    def why(diff: float, cut: float | None = None, **kw: Any) -> str:
        return M._reason(diff, 1.0, 100 + diff, cut, [line(payable=100, **kw)]).split(";")[0]

    assert why(-20, 19) == why(-20, 21) == "the partner's deductions explain all of it"
    assert why(-20, 18).startswith("deductions explain 18.00")
    assert why(-20, 22).startswith("unexplained") and why(5, 3).startswith("unexplained")
    assert why(-20, partner_value=81).startswith("paid on the partner")
    assert why(-20, partner_value=82).startswith("unexplained")
    assert why(-20, partner_value=80, cause="IVT").endswith("(IVT)")
    assert why(20, not_billable=2100, cpm=10.0).startswith("over-delivery")
    assert why(20, not_billable=2200, cpm=10.0).startswith("unexplained")
    assert why(20, not_billable=2000).startswith("unexplained")


def test_partner_statuses() -> None:
    def status(final: float | None, paid: float | None, payable: float = 100) -> str:
        pays = [M.Payment("Acme", None, final, None, paid)]
        return str(M._partner("Acme", [line(payable=payable)], pays, True)["status"])

    assert status(100, 101) == status(100, 99) == "settled"
    assert status(100, 98.9) == "short" and status(100, 101.1) == "over"
    assert status(90, None) == "confirmed short, not paid yet"
    assert status(110, None) == "confirmed over, not paid yet"
    assert status(None, 9990, 10000) == "settled" and status(None, 9989, 10000) == "short"
    row = M._partner("Acme", [line(payable=1.005, estimated=1.236)], [], False)
    assert row["estimated"] == 1.24 and row["status"] == "no payment file given"
    pays = [M.Payment("Acme", None, None, None, 33.333)]
    assert M._partner("Acme", [line(payable=10.0)], pays, True)["difference"] == 23.33


def test_notes_and_report_numbers() -> None:
    old = rep(X).replace("2026-11-", "2026-09-")
    out = close(ads(A, X), io=IO, partner_reports=[counts(("li-101", 1000)), old])
    assert "partner report 2" in [m["what"] for m in out["missing"]]
    notes = " ".join(close(ads(A), io=IO, terms="ad_server")["assumptions"])
    assert "similar name" not in notes and "another month" not in notes
    near = (
        "Line item,Advertiser,Start,End,Goal,CPM\nAcme Sprng,Acme,2026-11-01,2026-11-30,30000,10\n"
    )
    pay = PAY_HEAD + "Contoso Exchang,2026-11,1,,1\nContoso Exchang,2026-10,1,,1\n"
    out = close(ads(A, X), io=near, terms="ad_server", partner_reports=[rep(X)], payments=pay)
    notes = " ".join(out["assumptions"])
    assert "IO line 'Acme Sprng' was matched to 'Acme Spring'" in notes
    assert "Payment 'Contoso Exchang' was matched" in notes
    assert "1 payment row(s) are for another month" in notes
    exact = close(
        ads(X), partner_reports=[rep(X)], payments=PAY_HEAD + "Contoso Exchange,2026-11,1,,1\n"
    )
    assert "similar name" not in " ".join(exact["assumptions"])


def test_flight_edges() -> None:
    first = IO.replace("2026-11-30,30000", "2026-11-01,1000")
    last = IO.replace("2026-11-01,2026-11-30,30000", "2026-11-30,2026-12-10,1000")
    for text in (first, last):
        out = close(ads(A), io=text, terms="ad_server")
        assert out["lines"][0]["delivered"] == 1000 and out["totals"]["payable"]["amount"] == 10
        assert "29,000 impressions ran outside the IO dates" in str(out["lines"][0])


def test_small_unpaid_revenue_and_values() -> None:
    tiny = ads(A) + "2026-11-03,tag-201,Contoso Exchange,1,0.01\n"
    out = close(tiny, io=IO, terms="ad_server")
    assert [m["what"] for m in out["missing"]] == ["Contoso Exchange"]
    assert "0.01 USD" in out["missing"][0]["missing"]
    assert out["lines"][-1]["on_io"] is False and out["lines"][-1]["billed_on"] is None
    over = close(ads(B), io=IO_HEAD + IO_B.replace("60000", "50000"), terms="ad_server")
    assert over["over_delivery"][0]["value"] == {"amount": 40.0, "currency": "USD"}


def test_likely_reason_is_in_the_verdict() -> None:
    pay = PAY_HEAD + "Contoso Exchange,2026-11,{0},,{0}\n"
    out = close(ads(X), partner_reports=[rep(X)], payments=pay.format(150))
    assert "largest: Contoso Exchange 30.00 USD short (unexplained" in out["verdict"]
    out = close(ads(X), partner_reports=[rep(X)], payments=pay.format(200))
    assert "20.00 USD over (unexplained" in out["verdict"]
    drop = counts(("li-101", 1000), days=range(1, 16)) + "".join(
        f"2026-11-{d},li-101,700\n" for d in range(16, 31)
    )
    out = close(ads(A), io=IO, partner_reports=[drop], tolerance=0.2,
                payments=PAY_HEAD + "Acme Media,2026-11,255,,255\n")  # fmt: skip
    assert "paid on the partner's own count (" in str(out["partners"][0]["likely_reason"])


def test_a_day_the_partner_skipped() -> None:
    def gone(extra: int) -> int:
        ours = ads(A, days=range(1, 30)) + f"2026-11-30,li-101,Acme Spring,{extra},1\n"
        out = close(ours, io=IO, partner_reports=[counts(("li-101", 1000), days=range(1, 30))])
        return len(out["missing"])

    assert gone(290) == 0 and gone(300) == 1  # 1% of the month is the limit


def test_currency_must_match_exactly() -> None:
    server = ads(A).replace("Revenue", "Revenue (CAD)")
    ok = close(server, io=IO.replace(",10\n", ",$10\n"), terms="ad_server")  # CAD is written $ too
    assert ok["totals"]["payable"] == {"amount": 300.0, "currency": "CAD"}
    with pytest.raises(ConnectorError, match="in USD and the ad server in CAD"):
        close(server, io=IO.replace("CPM", "CPM (USD)"))
    assert close(server, io=IO.replace("CPM", "CPM (CAD)"), terms="ad_server")["month"] == "2026-11"


def test_undated_sources_say_so() -> None:
    server = "Line item ID,Line item,Impressions,Revenue\nli-101,Acme Spring,30000,300\n"
    report = "Placement ID,Impressions\nli-101,29000\n"
    said = " ".join(close(server, io=IO, partner_reports=[report])["assumptions"])
    assert "Partner report 1 has no dates" in said and "ad-server export has no dates" in said
    dated = close(ads(A), io=IO, partner_reports=[counts(("li-101", 990))])["assumptions"]
    assert "has no dates" not in " ".join(dated)


def test_verdict_counts_and_largest_first() -> None:
    pay = (
        PAY_HEAD
        + "Contoso Exchange,2026-11,150,,150\nAcme Media,2026-11,200,,200\nWho,2026-11,1,,1\n"
    )
    report = rep(X) + "2026-11-03,PMP-77,500,4.00\n"
    out = close(ads(A, X, B), io=IO, terms="ad_server", partner_reports=[report], payments=pay)
    assert "2 partner(s) do not match; largest: Acme Media 100.00 USD short" in out["verdict"]
    # One line with no paperwork, one deal and one payer nobody knows.
    assert "Not ready: 3 item(s)" in out["verdict"]
    assert "first Northwind Launch: an IO line or a partner report" in out["verdict"]


def test_fractions_of_an_impression_are_not_reported() -> None:
    server = ads(("li-101", 1000.01, 10))
    out = close(server, io=IO, terms="ad_server")
    assert out["over_delivery"] == [] and out["make_goods"] == []
    out = close(ads(A), io=IO.replace("30000", "30001"), terms="ad_server")
    assert out["make_goods"][0]["impressions_owed"] == 1
    out = close(ads(A), io=IO.replace("30000", "29999"), terms="ad_server")
    assert out["over_delivery"][0]["impressions_not_billable"] == 1


def test_no_spend_and_no_delivery_needs_a_price() -> None:
    other = ads(X) + "2026-11-01,tag-202,Fabrikam Marketplace,0,0\n"
    out = close(other, partner_reports=[rep(X), counts(("tag-202", 500))])
    assert [m["what"] for m in out["missing"]] == ["Fabrikam Marketplace"]
    assert "a price" in out["missing"][0]["missing"]


def test_year_and_edge_of_the_reasons() -> None:
    assert parse_month("Nov 99") == "2099-11" and parse_month("Nov 00") == "2000-11"
    assert (
        agreed_count(100, 60, "ad_server_within_tolerance", 0.6)[1] == "ad server (gap within 60%)"
    )
    ln = line(payable=100, not_billable=1500.0, cpm=10.0)
    assert M._reason(15, 1.0, 115, None, [ln]).startswith("over-delivery")
    assert M._reason(-0.5, 0.1, 99.5, 0.3, [line(payable=100)]).startswith(
        "deductions explain 0.30"
    )
    assert M._sum([1.111, 1.111]) == 2.22 and M._sum([None]) is None


def test_exchange_figures_are_in_cents() -> None:
    out = close(ads(X), partner_reports=[rep(("tag-201", 1000, 1.2344))])
    assert out["partners"][0]["payable"]["amount"] == 37.03
    row = next(csv.DictReader(io.StringIO(out["finance_csv"])))
    assert len(row["payable"].split(".")[1]) == 2


def test_demo_month_without_a_direct_line() -> None:
    c = DemoConnector(Platform.SPRINGSERVE, date(2026, 12, 25))
    io_csv, reports, _ = month_close_files(c, date(2026, 11, 1), date(2026, 11, 30))
    assert io_csv is None and len(reports) == 1
