"""Which host belongs to which ad SDK, network or exchange.

The list is best effort: hostnames come from what these SDKs are publicly known to call, and they change.
A host that is not listed is still read when its request is an OpenRTB bid request. Add your own entries
with a catalogue file (`--catalog`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from inapp_ad_debugger.models import Exchange

ROLES = ("mediation", "network", "exchange", "measurement", "verification")


@dataclass(frozen=True)
class Sdk:
    name: str
    role: str
    hosts: tuple[str, ...]
    #: Regexes on the path that mark an ad request (as opposed to config, events and tracking).
    ad_paths: tuple[str, ...] = ()
    #: When set, the host only counts if the path matches one of these (for hosts shared with other products).
    only_paths: tuple[str, ...] = ()
    #: The domain this company uses in app-ads.txt lines.
    ads_txt_domain: str | None = None
    _ad: tuple[re.Pattern[str], ...] = field(default=(), repr=False, compare=False)
    _only: tuple[re.Pattern[str], ...] = field(default=(), repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_ad", tuple(re.compile(p, re.I) for p in self.ad_paths))
        object.__setattr__(self, "_only", tuple(re.compile(p, re.I) for p in self.only_paths))

    def matches(self, host: str, path: str) -> bool:
        if not any(host == h or host.endswith("." + h) for h in self.hosts):
            return False
        return not self._only or any(p.search(path) for p in self._only)

    def is_ad_request(self, path: str) -> bool:
        return any(p.search(path) for p in self._ad)


def _s(name: str, role: str, hosts: str, ads: str | None = None, ad: tuple[str, ...] = (), **kw: Any) -> Sdk:
    return Sdk(name, role, tuple(hosts.split()), ad_paths=ad, ads_txt_domain=ads, **kw)


#: Fictional companies on *.example hosts, used by the demo captures and the tests.
DEMO: tuple[Sdk, ...] = (
    _s(
        "Northwind Mediation",
        "mediation",
        "northwind-mediation.example",
        "northwind-mediation.example",
        (r"^/v1/mediate",),
    ),
    _s("Brightpath Ads", "network", "brightpath-ads.example", "brightpath-ads.example", (r"^/ad$",)),
    _s("Harborview Network", "network", "harborview-ads.example", "harborview-ads.example", (r"^/request",)),
    _s("Tidewater Exchange", "exchange", "tidewater-x.example", "tidewater-x.example"),
    _s("Openlane Exchange", "exchange", "openlane-x.example", "openlane-x.example"),
    _s("Contoso Attribution", "measurement", "contoso-attribution.example"),
)

BUILT_IN: tuple[Sdk, ...] = (
    # Mediation platforms
    _s(
        "Google Mobile Ads (AdMob / Ad Manager)",
        "mediation",
        "googleads.g.doubleclick.net pubads.g.doubleclick.net securepubads.g.doubleclick.net "
        "pagead2.googlesyndication.com googleads4.g.doubleclick.net",
        "google.com",
        (r"^/mads/", r"^/gampad/ads", r"^/pagead/ads"),  # /getconfig/pubsetting only loads settings
    ),
    _s("AppLovin MAX", "mediation", "applovin.com applvn.com", "applovin.com", (r"/mediate", r"/\d\.\d/ad\b")),
    _s(
        "Unity LevelPlay (ironSource)",
        "mediation",
        "supersonicads.com ironsrc.mobi ironsrc.net ironsrc.com",
        "ironsrc.com",
        (r"/mediation", r"/auction", r"/gateway"),
    ),
    # Networks with their own SDK
    _s("Unity Ads", "network", "unityads.unity3d.com unityads.unity.cn", "unity.com", (r"/auction", r"/requests")),
    _s("Meta Audience Network", "network", "an.facebook.com", "facebook.com", (r"/placementbid", r"/network_ads")),
    _s(
        "Meta Audience Network",
        "network",
        "graph.facebook.com",
        "facebook.com",
        (r"/network_ads_common",),
        only_paths=(r"/network_ads_common", r"/adnw_"),
    ),
    _s("Liftoff Monetize (Vungle)", "network", "vungle.com liftoff.io", "vungle.com", (r"/ads\b", r"/rtb", r"/bid")),
    _s("Mintegral", "network", "rayjump.com mintegral.com mtgglobals.com", "mintegral.com", (r"/openapi/ad", r"/bid")),
    _s("Pangle", "network", "pangle.io pangleglobal.com pangolin-sdk-toutiao.com", "pangleglobal.com", (r"/get_ads",)),
    _s("InMobi", "network", "inmobi.com", "inmobi.com", (r"/showad", r"/sdk", r"/bid")),
    _s(
        "Chartboost",
        "network",
        "chartboost.com",
        "chartboost.com",
        (r"/auction", r"/webview/v\d/(interstitial|reward)"),
    ),
    _s(
        "Digital Turbine (Fyber)",
        "network",
        "fyber.com inner-active.mobi digitalturbine.com",
        "fyber.com",
        (r"/simpleM2M", r"/bid"),
    ),
    _s(
        "Amazon Publisher Services",
        "network",
        "amazon-adsystem.com",
        "aps.amazon.com",
        (r"/e/msdk/ads", r"/dtb/bid", r"/x/getad"),
    ),
    _s("Smaato", "network", "smaato.net smaato.com", "smaato.com", (r"/oapi/", r"/bid")),
    _s("Moloco", "network", "adsmoloco.com", None, (r"/bid", r"/ad")),
    _s("BidMachine", "network", "bidmachine.io", "bidmachine.io", (r"/openrtb", r"/auction")),
    _s(
        "Verve (PubNative)",
        "network",
        "pubnative.net vervegroupinc.net",
        "pubnative.net",
        (r"/bid", r"/api/v\d/native"),
    ),
    _s("Ogury", "network", "ogury.io presage.io ogury.co", "ogury.com", (r"/ad\b", r"/bid")),
    _s("Start.io", "network", "startappservice.com startappnetwork.com", "startapp.com", (r"/get(html)?ad",)),
    _s("Tapjoy", "network", "tapjoy.com tapjoyads.com", "tapjoy.com", (r"/get_offers", r"/bid")),
    _s("AdColony", "network", "adcolony.com", "adcolony.com", (r"/v\d/ads", r"/bid")),
    _s("HyprMX", "network", "hyprmx.com", "hyprmx.com", (r"/bid", r"/ads")),
    _s("Nimbus", "network", "adsbynimbus.com", "adsbynimbus.com", (r"/rta/", r"/auction")),
    # Exchanges reached over OpenRTB (SDK bidding, Prebid Mobile, server-side mediation)
    _s("PubMatic", "exchange", "pubmatic.com", "pubmatic.com"),
    _s("Magnite", "exchange", "rubiconproject.com", "rubiconproject.com"),
    _s("OpenX", "exchange", "openx.net", "openx.com"),
    _s("Xandr", "exchange", "adnxs.com", "appnexus.com"),
    _s("Index Exchange", "exchange", "casalemedia.com indexww.com", "indexexchange.com"),
    _s("Equativ (Smart AdServer)", "exchange", "smartadserver.com", "smartadserver.com"),
    _s("TripleLift", "exchange", "3lift.com", "triplelift.com"),
    # Not ad requests, but useful to tell apart
    _s("AppsFlyer", "measurement", "appsflyer.com appsflyersdk.com"),
    _s("Adjust", "measurement", "adjust.com adjust.io"),
    _s("Branch", "measurement", "branch.io"),
    _s("Kochava", "measurement", "kochava.com"),
    _s("Singular", "measurement", "singular.net sng.link"),
    _s("Firebase / Google Analytics", "measurement", "app-measurement.com firebaseinstallations.googleapis.com"),
    _s("Moat", "verification", "moatads.com"),
    _s("Integral Ad Science", "verification", "adsafeprotected.com"),
    _s("DoubleVerify", "verification", "doubleverify.com"),
)


class Catalogue:
    def __init__(self, entries: tuple[Sdk, ...] | list[Sdk] | None = None) -> None:
        self.entries: tuple[Sdk, ...] = tuple(entries) if entries is not None else DEMO + BUILT_IN

    def match(self, host: str, path: str = "/") -> Sdk | None:
        return next((s for s in self.entries if s.matches(host.lower(), path)), None)

    def find(self, ex: Exchange) -> Sdk | None:
        return self.match(ex.host, ex.path)

    def by_name(self, name: str) -> Sdk | None:
        return next((s for s in self.entries if s.name == name), None)

    def extend(self, path: Path) -> Catalogue:
        """Catalogue with the entries of a JSON file put first, so they win over the built-in ones."""
        try:
            doc = json.loads(path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Could not read the catalogue {path.name}: {exc}") from exc
        if not isinstance(doc, list):
            raise ValueError("A catalogue file is a JSON list of {name, role, hosts, ad_paths, ads_txt_domain}.")
        extra: list[Sdk] = []
        for n, item in enumerate(doc, 1):
            if not isinstance(item, dict) or not item.get("name") or not item.get("hosts"):
                raise ValueError(f"Catalogue entry {n} needs a name and a list of hosts.")
            role = str(item.get("role") or "network")
            if role not in ROLES:
                raise ValueError(f"Catalogue entry {n}: role must be one of {', '.join(ROLES)}.")
            try:
                extra.append(
                    Sdk(
                        str(item["name"]),
                        role,
                        tuple(str(h).lower().strip(".") for h in item["hosts"]),
                        ad_paths=tuple(str(p) for p in item.get("ad_paths") or ()),
                        ads_txt_domain=str(item["ads_txt_domain"]).lower() if item.get("ads_txt_domain") else None,
                    )
                )
            except re.error as exc:
                raise ValueError(f"Catalogue entry {n}: bad ad_paths pattern ({exc}).") from exc
        return Catalogue(tuple(extra) + self.entries)
