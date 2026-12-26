"""One campaign from the insertion order to the payment. Every figure below was worked out by hand first.

Display: 310,000 booked at 10.00 CPM, 10,000 a day for 31 days, so delivered in full: 3,100.00.
Video:   620,000 booked at 20.00 CPM, 18,000 a day, so 558,000 delivered: 11,160.00. Owed: 62,000 (1,240.00).
Payable 14,260.00. The client's agency pays 13,903.50 after taking 356.50 (2.5%) off.
"""

from __future__ import annotations

from pathlib import Path

from gam_world import Net, day

from openads_gam.creative_check import png

DISPLAY, VIDEO = "Contoso – Spring – Display", "Contoso – Spring – Video"
CLICK = "https://contoso.example/spring"


def campaign(start: int, end: int) -> tuple[Net, str]:
    """The booked and served campaign, and its insertion order. Offsets count days from yesterday."""
    n = Net()
    page, player = (
        n.unit("contoso-news/home/top"),
        n.unit("contoso-news/video/preroll", sizes=("640x480v",)),
    )
    o = n.order("Contoso Spring", "Contoso")
    a = n.line(DISPLAY, o, [page], start, end, goal=310_000, cpm=10)
    b = n.line(VIDEO, o, [player], start, end, goal=620_000, cpm=20, sizes=("640x480v",),
               creatives=[n.creative("640x480v", CLICK)])  # fmt: skip
    n.serve(a, page, 10_000, (start, min(end, 0)))
    n.serve(b, player, 18_000, (start, min(end, 0)), RENDERED_CREATIVE_SIZE="640 x 480v")
    flight = f"{day(start)},{day(end)}"
    io = (
        "Line name,Advertiser,Start date,End date,Impressions,CPM,Sizes,Click URL\n"
        f"{DISPLAY},Contoso,{flight},310000,10.00,300x250,{CLICK}\n"
        f"{VIDEO},Contoso,{flight},620000,20.00,640x480v,{CLICK}\n"
    )
    return n, io


def test_order_to_payment(tmp_path: Path) -> None:
    # Before launch: the creative and the booking are right.
    n, io = campaign(-15, 15)
    (tmp_path / "spring.png").write_bytes(png(300, 250))
    sheet = f"Creative name,File,Size,Line item,Click URL\nSpring 300x250,spring.png,300x250,{DISPLAY},{CLICK}\n"
    creatives = n.call("gam_check_creatives", sheet=sheet, folder=str(tmp_path))
    assert creatives["creatives"][0]["ready_to_upload"] and not creatives["creatives"][0]["issues"]
    qa = n.call("gam_qa_against_io", io=io)
    assert len(qa["lines"]) == 2 and not qa["mismatches"], qa["verdict"]

    # Halfway: display is on time; video is 10% behind, and the forecast already sees the final gap.
    pacing = {x["name"]: x for x in n.call("gam_pacing_report")["line_items"]}
    assert pacing[DISPLAY]["pace"] == 1.0 and pacing[VIDEO]["pace"] == 0.9
    assert pacing[VIDEO]["shortfall_impressions"] == 62_000

    # After October: the client's report, then the money.
    n, io = campaign(-48, -18)
    assert (str(day(-48)), str(day(-18))) == ("2026-10-01", "2026-10-31")
    report = n.call("gam_campaign_report", order="Contoso Spring")
    assert report["final"] and report["totals"]["impressions"] == 868_000
    assert report["totals"]["delivered_pct_of_booked"] == 0.9333  # 868,000 of 930,000

    paid = "Partner,Month,Final revenue,Deductions,Amount paid\nContoso,2026-10,13903.50,356.50,13903.50\n"
    close = n.call("month_close", month="2026-10", io=io, payments=paid)
    money = {k: v["amount"] for k, v in close["totals"].items() if v}
    assert money["payable"] == 14_260.00 and money["paid"] == 13_903.50
    assert money["deductions"] == 356.50 and money["difference"] == -356.50
    assert [
        (m["line_item"], m["impressions_owed"], m["value"]["amount"]) for m in close["make_goods"]
    ] == [(VIDEO, 62_000, 1_240.00)]
