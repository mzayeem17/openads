"""Demo mode: synthetic VAST / VMAP chains served from memory, with planted problems.

Every host is a fictional *.example domain and every company name is made up (Northwind Video,
Contoso DSP, Acme Ads). Latency is simulated with a fake clock, so demos are instant and offline.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx

SSP = "https://ssp.northwind.example"
DSP = "https://bid.contoso-dsp.example"
ADS = "https://serve.acme-ads.example"
CDN = "https://cdn.acme-ads.example"
TRK = "https://t.acme-ads.example"

TEMPLATE = (
    f"{SSP}/vast/ctv?ifa=[IFA]&ifa_type=[IFATYPE]&ip=[DEVICEIP]&ua=[DEVICEUA]"
    "&lmt=[LIMITADTRACKING]&w=1920&h=1080&cb=[CACHEBUSTING]"
)


class DemoClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _wrapper(version: str, system: str, next_url: str, impression: str, extra: str = "") -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<VAST version="{version}">
  <Ad id="w-{system.lower().replace(" ", "-")}">
    <Wrapper>
      <AdSystem>{system}</AdSystem>
      <VASTAdTagURI><![CDATA[{next_url}]]></VASTAdTagURI>
      <Error><![CDATA[{TRK}/err?src={system.split()[0].lower()}&code=[ERRORCODE]]]></Error>
      <Impression><![CDATA[{impression}]]></Impression>
      {extra}
      <Creatives><Creative><Linear><TrackingEvents>
        <Tracking event="start"><![CDATA[{TRK}/w/start?src={system.split()[0].lower()}]]></Tracking>
      </TrackingEvents></Linear></Creative></Creatives>
    </Wrapper>
  </Ad>
</VAST>"""


def _media(*, mp4: list[tuple[int, int, int]], vpaid: bool = False, mezz: bool = False) -> str:
    files = []
    if vpaid:
        files.append(
            f'<MediaFile delivery="progressive" type="application/javascript" apiFramework="VPAID" '
            f'width="640" height="360"><![CDATA[{CDN}/vpaid/player.js]]></MediaFile>'
        )
    for w, h, kbps in mp4:
        files.append(
            f'<MediaFile delivery="progressive" type="video/mp4" width="{w}" height="{h}" '
            f'bitrate="{kbps}" codec="avc1.640028"><![CDATA[{CDN}/v/spot-{h}p.mp4]]></MediaFile>'
        )
    if mezz:
        files.append(
            f'<Mezzanine delivery="progressive" type="video/mp4" width="1920" height="1080">'
            f"<![CDATA[{CDN}/mezz/spot-master.mp4]]></Mezzanine>"
        )
    return "<MediaFiles>" + "".join(files) + "</MediaFiles>"


def _tracking(events: tuple[str, ...]) -> str:
    return (
        "<TrackingEvents>"
        + "".join(f'<Tracking event="{e}"><![CDATA[{TRK}/e/{e}?cb=[CACHEBUSTING]]]></Tracking>' for e in events)
        + "</TrackingEvents>"
    )


ALL_Q = ("start", "firstQuartile", "midpoint", "thirdQuartile", "complete")


def _inline(
    version: str,
    *,
    ad_id: str = "acme-1",
    seq: int | None = None,
    duration: str = "00:00:30",
    uaid: str | None = "ACME0001000H",
    serving_id: bool = True,
    media: str = "",
    events: tuple[str, ...] = ALL_Q,
    verification: bool = False,
    http_imp: bool = False,
) -> str:
    seq_attr = f' sequence="{seq}"' if seq else ""
    uaid_xml = f'<UniversalAdId idRegistry="ad-id.org">{uaid}</UniversalAdId>' if uaid else ""
    verif = (
        '<AdVerifications><Verification vendor="verify.example-omid"><JavaScriptResource '
        'apiFramework="omid" browserOptional="true"><![CDATA[https://verify.example/omid.js]]>'
        "</JavaScriptResource></Verification></AdVerifications>"
        if verification
        else ""
    )
    scheme = "http" if http_imp else "https"
    return f"""<Ad id="{ad_id}"{seq_attr}>
    <InLine>
      <AdSystem version="7.1">Acme Ads</AdSystem>
      <AdTitle>Contoso Coffee — Morning 30s</AdTitle>
      {"<AdServingId>acme-" + ad_id + "-7f3a</AdServingId>" if serving_id else ""}
      <Impression><![CDATA[{scheme}://t.acme-ads.example/imp?ad={ad_id}&cb=[CACHEBUSTING]]]></Impression>
      <Error><![CDATA[{TRK}/err?ad={ad_id}&code=[ERRORCODE]]]></Error>
      {verif}
      <Creatives>
        <Creative id="cr-{ad_id}" adId="{ad_id}">
          {uaid_xml}
          <Linear>
            <Duration>{duration}</Duration>
            {_tracking(events)}
            <VideoClicks><ClickThrough><![CDATA[https://www.contoso-coffee.example/]]></ClickThrough></VideoClicks>
            {media}
          </Linear>
        </Creative>
      </Creatives>
    </InLine>
  </Ad>"""


def _vast(version: str, *ads: str, decl: bool = True) -> str:
    head = '<?xml version="1.0" encoding="UTF-8"?>\n' if decl else ""
    return f'{head}<VAST version="{version}">\n  ' + "\n  ".join(ads) + "\n</VAST>"


GOOD_MEDIA = _media(mp4=[(1920, 1080, 8000), (1280, 720, 4000), (640, 360, 1000)], mezz=True)

PRE_ROLL = _vast("4.3", _inline("4.3", ad_id="acme-pre", duration="00:00:15", media=GOOD_MEDIA), decl=False)

# path → (latency ms, body or status). status-only entries are ints; None = timeout.
Route = tuple[float, str | int | None]

ROUTES: dict[str, Route] = {
    # --- ctv-chain: SSP → DSP → ad server, with planted CTV problems
    "/vast/ctv": (
        180,
        _wrapper(
            "3.0",
            "Northwind Video SSP",
            f"{DSP}/vast/ctv-bid?deal=nw-1",
            f"{SSP}/imp?cb=[CACHEBUSTING]",
        ),
    ),
    "/vast/ctv-bid": (
        1450,
        _wrapper("4.0", "Contoso DSP", f"{ADS}/vast/acme-42.xml", "http://bid.contoso-dsp.example/win"),
    ),
    "/vast/acme-42.xml": (
        320,
        _vast(
            "4.2",
            _inline(
                "4.2",
                ad_id="acme-42",
                uaid=None,
                serving_id=False,
                media=_media(mp4=[(1280, 720, 1200)], vpaid=True),
                events=("start", "firstQuartile", "midpoint", "complete"),
                verification=True,
            ),
        ),
    ),
    # --- clean: a CTV-ready VAST 4.3 ad
    "/vast/clean": (140, _vast("4.3", _inline("4.3", ad_id="acme-7", media=GOOD_MEDIA))),
    # --- pod: three ads for one break, with a sequence gap and a repeated creative
    "/vast/pod": (
        260,
        _vast(
            "4.2",
            _inline("4.2", ad_id="acme-p1", seq=1, uaid="ACME0001000H", media=GOOD_MEDIA),
            _inline("4.2", ad_id="acme-p2", seq=2, uaid="ACME0002000H", media=GOOD_MEDIA),
            _inline(
                "4.2",
                ad_id="acme-p3",
                seq=4,
                uaid="ACME0001000H",
                duration="00:00:15",
                media=GOOD_MEDIA,
            ),
        ),
    ),
    # --- empty: a wrapper that ends in no fill (303)
    "/vast/empty-wrap": (
        150,
        _wrapper("4.1", "Northwind Video SSP", f"{DSP}/vast/nofill", f"{SSP}/imp"),
    ),
    "/vast/nofill": (
        90,
        '<VAST version="4.1"><Error><![CDATA[https://bid.contoso-dsp.example/noad]]></Error></VAST>',
    ),
    # --- loop: a → b → a (302)
    "/vast/loop-a": (
        120,
        _wrapper("4.0", "Northwind Video SSP", f"{DSP}/vast/loop-b", f"{SSP}/imp"),
    ),
    "/vast/loop-b": (110, _wrapper("4.0", "Contoso DSP", f"{SSP}/vast/loop-a", f"{DSP}/imp")),
    # --- timeout on the second hop (301)
    "/vast/slow-wrap": (
        200,
        _wrapper("4.1", "Northwind Video SSP", f"{DSP}/vast/hang", f"{SSP}/imp"),
    ),
    "/vast/hang": (5000, None),
    # --- broken XML (100): unescaped & outside CDATA
    "/vast/broken": (
        100,
        '<VAST version="3.0"><Ad><InLine><AdSystem>Acme & Co</AdSystem></InLine></Ad></VAST>',
    ),
    # --- 404 after a wrapper
    "/vast/dead-wrap": (
        130,
        _wrapper("4.1", "Northwind Video SSP", f"{ADS}/vast/expired-campaign.xml", f"{SSP}/imp"),
    ),
    "/vast/expired-campaign.xml": (60, 404),
    # --- VMAP: pre-roll inline, mid-roll tag → clean, post-roll tag → no fill
    "/vmap/episode-12": (
        150,
        f"""<?xml version="1.0" encoding="UTF-8"?>
<vmap:VMAP xmlns:vmap="http://www.iab.net/videosuite/vmap" version="1.0">
  <vmap:AdBreak timeOffset="start" breakType="linear" breakId="preroll">
    <vmap:AdSource id="pre" allowMultipleAds="false" followRedirects="true">
      <vmap:VASTAdData>{PRE_ROLL}</vmap:VASTAdData>
    </vmap:AdSource>
  </vmap:AdBreak>
  <vmap:AdBreak timeOffset="00:10:00.000" breakType="linear" breakId="midroll-1">
    <vmap:AdSource id="mid" allowMultipleAds="true" followRedirects="true">
      <vmap:AdTagURI templateType="vast4"><![CDATA[{ADS}/vast/clean]]></vmap:AdTagURI>
    </vmap:AdSource>
  </vmap:AdBreak>
  <vmap:AdBreak timeOffset="end" breakType="linear" breakId="postroll">
    <vmap:AdSource id="post" allowMultipleAds="true" followRedirects="true">
      <vmap:AdTagURI templateType="vast4"><![CDATA[{DSP}/vast/nofill]]></vmap:AdTagURI>
    </vmap:AdSource>
  </vmap:AdBreak>
</vmap:VMAP>""",
    ),
}

SCENARIOS: dict[str, tuple[str, str]] = {
    "ctv-chain": (
        TEMPLATE,
        "3-hop CTV chain (SSP → DSP → ad server) with VPAID, no mezzanine, a slow hop, "
        "low bitrate and missing trackers",
    ),
    "clean": (f"{ADS}/vast/clean", "A CTV-ready VAST 4.3 ad that should pass"),
    "pod": (
        f"{ADS}/vast/pod",
        "A 3-ad pod with a sequence gap and a repeated creative (try --break 60 --max-ads 2)",
    ),
    "empty": (f"{SSP}/vast/empty-wrap", "A wrapper that ends in no fill (VAST error 303)"),
    "loop": (f"{SSP}/vast/loop-a", "Two wrappers pointing at each other (302)"),
    "timeout": (f"{SSP}/vast/slow-wrap", "The second hop never answers (301)"),
    "broken": (f"{ADS}/vast/broken", "Malformed XML (100)"),
    "dead": (f"{SSP}/vast/dead-wrap", "A wrapper whose next hop is a 404"),
    "vmap": (
        f"{SSP}/vmap/episode-12",
        "VMAP with pre-roll (inline), mid-roll (tag) and post-roll (no fill)",
    ),
}


def transport(clock: DemoClock) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        route = ROUTES.get(request.url.path)
        if route is None:
            clock.now += 0.05
            return httpx.Response(404, text="not found")
        latency, body = route
        clock.now += latency / 1000
        if body is None:
            raise httpx.ReadTimeout("demo: no answer", request=request)
        if isinstance(body, int):
            return httpx.Response(body, text="")
        return httpx.Response(200, text=body, headers={"content-type": "application/xml"})

    return httpx.MockTransport(handler)


def demo_client() -> tuple[httpx.Client, Callable[[], float]]:
    clock = DemoClock()
    return httpx.Client(transport=transport(clock), follow_redirects=True), clock


def resolve(tag: str) -> str:
    """`demo:ctv-chain` → its first URL."""
    name = tag.split(":", 1)[1].strip() or "ctv-chain"
    if name not in SCENARIOS:
        raise ValueError(f"Unknown demo scenario {name!r}; choose one of {', '.join(SCENARIOS)}.")
    return SCENARIOS[name][0]
