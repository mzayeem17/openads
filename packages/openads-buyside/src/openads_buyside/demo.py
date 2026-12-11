"""Synthetic sample reports for every tool. All names are fictional; hosts end in .example.

The supply path sample matches the synthetic ads.txt / sellers.json world that ships with
adstxt-manager, so the audit runs end to end with no network.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import httpx
from adstxt_manager.check import Context

# Planted: an unauthorised seller on acme-news (v-777) and on northwind-sports (ssp-four 333), a
# 4-hop chain through a sales house, resellers duplicating direct paths, a site with no ads.txt,
# and an app that cannot be checked from a site.
SPO_REPORT = """\
Report: Domain and app performance by exchange (synthetic)
Advertiser: Adatum Outdoor

App/URL,Exchange,Publisher ID,Supply Chain,Impressions,Media Cost (USD)
acme-news.example,ssp-one.example,1001,"1.0,1!ssp-one.example,1001,1,,,",412000,1854.00
acme-news.example,ssp-two.example,pub-77,"1.0,1!ssp-two.example,pub-77,1,,,",268000,1313.20
acme-news.example,ssp-two.example,res-9,"1.0,1!northwind-sales.example,ns-14,1,,,!ssp-two.example,res-9,1,,,",151000,830.50
acme-news.example,ssp-one.example,1002,"1.0,1!tailspin.example,t-2,1,,,!fabrikam.example,f-88,1,,,!northwind-sales.example,ns-14,1,,,!ssp-one.example,1002,1,,,",98000,588.00
acme-news.example,video-exchange.example,v-777,"1.0,0!video-exchange.example,v-777,1,,,",64000,416.00
northwind-sports.example,ssp-one.example,2001,"1.0,1!ssp-one.example,2001,1,,,",305000,1220.00
northwind-sports.example,ssp-two.example,pub-90,"1.0,1!ssp-two.example,pub-90,1,,,",188000,789.60
northwind-sports.example,video-exchange.example,v-501,"1.0,1!northwind-sales.example,ns-20,1,,,!video-exchange.example,v-501,1,,,",77000,400.40
northwind-sports.example,ssp-four.example,333,,41000,246.00
contoso-streaming.example,video-exchange.example,v-500,"1.0,1!video-exchange.example,v-500,1,,,",120000,2160.00
contoso-streaming.example,ssp-one.example,1002,"1.0,1!northwind-sales.example,ns-14,1,,,!ssp-one.example,1002,1,,,",36000,702.00
tailspin-travel.example,ssp-two.example,pub-88,,52000,208.00
com.contoso.streaming.tv,video-exchange.example,v-500,,88000,1672.00
Total,,,,1900000,12399.70
"""

FIRST_DAY = date(2026, 11, 16)
DAYS = 21  # the report runs to 2026-12-06; flights run 30 days, to 2026-12-15

# (line, exchange, deal, deal type, bid requests a day, bid rate, win rate, CPM)
_SEGMENTS: tuple[tuple[str, str, str, str, int, float, float, float], ...] = (
    (
        "Adatum Outdoor – Spring – Display",
        "ssp-one.example",
        "Open Auction",
        "Public",
        2_400_000,
        0.30,
        0.22,
        3.10,
    ),
    (
        "Adatum Outdoor – Spring – Display",
        "ssp-two.example",
        "Open Auction",
        "Public",
        1_900_000,
        0.28,
        0.20,
        3.40,
    ),
    (
        "Adatum Outdoor – Spring – Display",
        "ssp-one.example",
        "Acme News – Homepage PMP (ACME-PMP-0042)",
        "Private",
        420_000,
        0.55,
        0.48,
        6.20,
    ),
    (
        "Adatum Outdoor – Spring – Video",
        "video-exchange.example",
        "Open Auction",
        "Public",
        800_000,
        0.26,
        0.18,
        14.50,
    ),
    (
        "Adatum Outdoor – Spring – Video",
        "video-exchange.example",
        "Northwind Sports – Video PG (NW-PG-7781)",
        "Private",
        310_000,
        0.0,
        0.0,
        22.00,
    ),
    (
        "Fabrikam Coffee – Launch – CTV",
        "video-exchange.example",
        "Contoso Streaming – CTV PMP (CONTOSO-CTV-118)",
        "Private",
        260_000,
        0.62,
        0.0,
        28.00,
    ),
    (
        "Fabrikam Coffee – Launch – CTV",
        "video-exchange.example",
        "Open Auction",
        "Public",
        520_000,
        0.40,
        0.31,
        21.00,
    ),
    (
        "Fabrikam Coffee – Launch – CTV",
        "ssp-two.example",
        "Fabrikam Blog – PMP (FAB-PMP-9)",
        "Private",
        0,
        0.0,
        0.0,
        9.00,
    ),
    (
        "Tailspin Toys – Retargeting",
        "ssp-one.example",
        "Open Auction",
        "Public",
        1_500_000,
        0.35,
        0.25,
        2.60,
    ),
    (
        "Tailspin Toys – Retargeting",
        "ssp-two.example",
        "Tailspin Travel – PMP (TT-PMP-55)",
        "Private",
        380_000,
        0.50,
        0.40,
        5.10,
    ),
)

PLAN = """\
Line Item,Budget,Impression Goal,Start Date,End Date
Adatum Outdoor – Spring – Display,46000,,2026-11-16,2026-12-15
Adatum Outdoor – Spring – Video,45000,,2026-11-16,2026-12-15
Fabrikam Coffee – Launch – CTV,30000,,2026-11-16,2026-12-15
Tailspin Toys – Retargeting,,6000000,2026-11-16,2026-12-15
"""


def _delivery_report() -> str:
    """21 days of daily delivery. Planted: the Video line under-paces, the CTV line over-paces,
    Tailspin stops in the last week, ssp-two gets dearer and harder to win in the last week, one
    deal gets no requests, one is not bid on, one is bid on and never wins."""
    out = [
        "Date,Line Item,Exchange,Inventory Source,Inventory Source Type,Bid Requests,Bids,Impressions,Media Cost (USD)"
    ]
    for i in range(DAYS):
        d = FIRST_DAY + timedelta(days=i)
        last_week = i >= DAYS - 7
        wave = 1 + 0.06 * ((i * 7) % 5 - 2) / 2  # a small, repeatable day-to-day wobble
        for line, exchange, deal, kind, requests, bid_rate, win_rate, cpm in _SEGMENTS:
            if line.startswith("Tailspin") and last_week:
                requests = 0
            if exchange == "ssp-two.example" and last_week and deal == "Open Auction":
                win_rate, cpm = win_rate * 0.55, cpm * 1.38
            reqs = int(requests * wave)
            bids = int(reqs * bid_rate)
            imps = int(bids * win_rate)
            out.append(
                f"{d.isoformat()},{line},{exchange},{deal},{kind},{reqs},{bids},{imps},{imps * cpm / 1000:.2f}"
            )
    return "\n".join(out) + "\n"


DELIVERY_REPORT = _delivery_report()

# One line per deal for 2026-11-30 to 2026-12-06. Planted, in order: healthy; an ID typed differently
# on the two sides; a floor above the bid; a blocked creative; the buyer not bidding; requests that
# never arrive; a deal only the buyer has; and a 19% impression gap.
PUBLISHER_DEALS = """\
Deal ID,Deal Name,Bid Requests,Bids,Impressions,Revenue,Floor CPM,Bids Below Floor,Creative Blocked
ACME-PMP-0042,Acme News – Homepage PMP,2927400,1610070,772831,4791.57,5.00,12040,0
NW-PG-7781,Northwind Sports – Video PG,2160700,0,0,0.00,22.00,0,0
CONTOSO-CTV-118,Contoso Streaming – CTV PMP,1812200,1123564,0,0.00,32.00,1123564,0
FAB-PMP-9,Fabrikam Blog – PMP,640000,402100,0,0.00,8.00,0,401950
TT-PMP-55,Tailspin Travel – PMP,1330000,0,0,0.00,5.00,0,0
LIT-PMP-301,Litware – Sports PMP,880000,0,0,0.00,6.50,0,0
WING-PMP-12,Wingtip Toys – Video PMP,950000,512000,301000,3311.00,9.00,3100,0
"""

BUYER_DEALS = """\
Inventory Source ID (External),Inventory Source,Bid Requests,Bids,Impressions,Media Cost,Average Bid CPM
ACME-PMP-0042,Acme News – Homepage PMP,2921800,1610070,768900,4767.18,6.20
NW-PG-7718,Northwind Sports – Video PG,0,0,0,0.00,
CONTOSO-CTV-118,Contoso Streaming – CTV PMP,1809000,1123564,0,0.00,28.00
FAB-PMP-9,Fabrikam Blog – PMP,638800,402100,0,0.00,9.40
TT-PMP-55,Tailspin Travel – PMP,1326500,0,0,0.00,
LIT-PMP-301,Litware – Sports PMP,0,0,0,0.00,
ADV-PMP-77,Adventure Works – Display PMP,0,0,0,0.00,
WING-PMP-12,Wingtip Toys – Video PMP,948100,512000,243800,2681.80,11.00
"""

# A search terms export as the Google Ads UI writes it. Adatum Outdoor sells hiking boots. Planted:
# "repair" and "jobs" never convert across several terms, one how-to term and one off-category term
# burn money alone, "cheap" converts at five times the average cost, and one term is already excluded.
SEARCH_TERMS = """\
Search terms report (synthetic)
Search term,Added/Excluded,Campaign,Ad group,Impr.,Clicks,Cost,Conversions,Conv. value
adatum hiking boots,None,Brand,Brand – Exact,4200,210,168.00,42,5460.00
adatum boots repair,None,Brand,Brand – Exact,300,18,14.40,0,0
waterproof hiking boots,None,Boots – Generic,Waterproof,15800,610,915.00,31,4030.00
hiking boots,None,Boots – Generic,Core,31000,905,1176.50,27,3510.00
mens hiking boots size 11,None,Boots – Generic,Core,3900,150,240.00,9,1170.00
hiking boots free shipping,None,Boots – Generic,Core,2100,96,124.80,6,780.00
cheap hiking boots,None,Boots – Generic,Core,9800,300,330.00,2,260.00
hiking boots repair near me,None,Boots – Generic,Core,3100,120,150.00,0,0
boot repair shop,None,Boots – Generic,Core,2600,90,117.00,0,0
hiking boots jobs,None,Boots – Generic,Core,1400,60,66.00,0,0
outdoor store jobs hiring,None,Boots – Generic,Core,1900,85,102.00,0,0
how to clean hiking boots,None,Boots – Generic,Core,6400,210,189.00,0,0
trail running shoes,None,Boots – Generic,Core,7200,250,300.00,0,0
used hiking boots,None,Boots – Generic,Core,900,40,36.00,0,0
hiking boots meme,Excluded,Boots – Generic,Core,800,35,31.50,0,0
Total,,,,91400,3179,3960.20,117,15210.00
"""

# Performance Max search categories as the official Google Ads MCP returns them (JSON rows).
PMAX_TERMS = json.dumps(
    {
        "results": [
            {
                "campaign_search_term_insight": {"category_label": label},
                "campaign": {"name": "PMax – Boots"},
                "metrics": {"impressions": str(i), "clicks": str(c), "conversions": v},
            }
            for label, i, c, v in (
                ("hiking boots", 52000, 410, 21.0),
                ("adatum", 9000, 300, 40.0),
                ("waterproof boots", 21000, 190, 8.0),
                ("boot repair", 14000, 180, 0.0),
                ("shoe repair near me", 8000, 95, 0.0),
                ("camping recipes", 11000, 140, 0.0),
                ("free stuff", 5000, 60, 0.0),
                ("", 30000, 500, 3.0),
            )
        ]
    }
)

# "Where ads showed". Planted: a quiz site with an unreal click rate, a slideshow site whose ads.txt
# is 400 lines of resellers, a site with no ads.txt, a kids' game app and a nursery-rhymes channel.
PLACEMENTS = """\
Placement,Placement URL,Type,Campaign,Impr.,Clicks,Cost,Conversions
Acme News,acme-news.example,Website,Display – Prospecting,120000,240,310.00,6
Northwind Sports,northwind-sports.example,Website,Display – Prospecting,90000,170,220.00,4
Viral Quiz Daily,viral-quiz-daily.example,Website,Display – Prospecting,60000,2400,610.00,0
Fabrikam Slides,fabrikam-slides.example,Website,Display – Prospecting,80000,600,450.00,0
Tailspin Travel,tailspin-travel.example,Website,Display – Prospecting,30000,45,60.00,1
Candy Puzzle Kids,mobileapp::2-com.fabrikam.candypuzzle,Mobile application,Display – Prospecting,150000,3900,520.00,0
Contoso Weather,mobileapp::2-com.contoso.weather,Mobile application,Display – Prospecting,40000,60,45.00,2
Tiny Toys Nursery Rhymes,youtube.com/channel/UC0000000000000000000001,YouTube channel,Video – Awareness,70000,90,130.00,0
Northwind Trail Reviews,youtube.com/channel/UC0000000000000000000002,YouTube channel,Video – Awareness,50000,400,280.00,9
"""

_SLIDES_ADS_TXT = (
    "# ads.txt for fabrikam-slides.example (synthetic): everyone may resell, almost nothing is direct\n"
    + "".join(
        f"{('ssp-one.example', 'ssp-two.example', 'video-exchange.example')[n % 3]}, mfa-{n:04d}, {'DIRECT' if n % 40 == 0 else 'RESELLER'}\n"
        for n in range(400)
    )
)
_VIRAL_ADS_TXT = "ssp-one.example, vq-1, DIRECT\nssp-two.example, vq-2, RESELLER\n"


def placement_context() -> Context:
    """The synthetic ads.txt world of adstxt-manager plus the two sites the placement sample adds."""
    from adstxt_manager import demo as world

    clock = world.DemoClock()
    inner = world.transport(clock)
    extra = {
        "https://fabrikam-slides.example/ads.txt": _SLIDES_ADS_TXT,
        "https://viral-quiz-daily.example/ads.txt": _VIRAL_ADS_TXT,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        body = extra.get(str(request.url).split("?", 1)[0])
        if body is not None:
            return httpx.Response(200, text=body, headers={"content-type": world.TEXT})
        answer: httpx.Response = inner.handler(request)
        return answer

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return Context.create(client=client, clock=clock, cache_dir=None)


SAMPLES: dict[str, str] = {
    "google_ads_search_terms.csv": SEARCH_TERMS,
    "google_ads_pmax_search_categories.json": PMAX_TERMS,
    "google_ads_placements.csv": PLACEMENTS,
    "publisher_deals.csv": PUBLISHER_DEALS,
    "buyer_deals.csv": BUYER_DEALS,
    "dsp_supply_paths.csv": SPO_REPORT,
    "dsp_daily_delivery.csv": DELIVERY_REPORT,
    "dsp_plan.csv": PLAN,
}


def export(directory: Path) -> list[Path]:
    """Write every sample report into ``directory``."""
    directory.mkdir(parents=True, exist_ok=True)
    out = []
    for name, text in SAMPLES.items():
        path = directory / name
        path.write_text(text, encoding="utf-8")
        out.append(path)
    return out
