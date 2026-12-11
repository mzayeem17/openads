"""CTV request emulator: send a VAST request as a Roku, Fire TV or Android TV would.

Two modes:
- client (default): the device calls the ad server itself, so its User-Agent is the device's.
- ssai: a server calls on the device's behalf, with X-Device-IP / X-Device-User-Agent headers
  (VAST 4.3 §1.1.3) and the device values in the macros.

Bundles, store URLs and IDs here are fictional placeholders; pass your own with overrides.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from vast_inspector import __version__
from vast_inspector.macros import ALIAS_TO_IAB, fill_macros, find_macros, mask, norm

DOC_IP = "203.0.113.10"  # RFC 5737 documentation address: safe default, but not geo-locatable


@dataclass(frozen=True)
class Device:
    key: str
    name: str
    platform: str
    user_agent: str
    legacy_ifa_type: str
    bundle: str
    store_url: str
    app_name: str
    player: str


DEVICES: dict[str, Device] = {
    "roku": Device(
        key="roku",
        name="Roku (Roku OS 14)",
        platform="roku",
        user_agent="Roku/DVP-14.0 (14.0.0.4183-46)",
        legacy_ifa_type="rida",
        bundle="123456",
        store_url="https://channelstore.roku.com/details/123456",
        app_name="Contoso Streaming",
        player="RokuRAF/4.0",
    ),
    "firetv": Device(
        key="firetv",
        name="Amazon Fire TV Stick 4K (Fire OS 7)",
        platform="firetv",
        user_agent=(
            "Mozilla/5.0 (Linux; Android 9; AFTKA Build/PS7633.3445N; wv) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Version/4.0 Chrome/130.0.6723.102 Mobile Safari/537.36"
        ),
        legacy_ifa_type="afai",
        bundle="com.contoso.streaming",
        store_url="https://www.amazon.com/dp/B000000000",
        app_name="Contoso Streaming",
        player="ExoPlayer/2.19",
    ),
    "androidtv": Device(
        key="androidtv",
        name="Android TV / Google TV (Android 12)",
        platform="androidtv",
        user_agent=(
            "Mozilla/5.0 (Linux; Android 12; Chromecast Build/STTE.230615.001; wv) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Version/4.0 Chrome/130.0.6723.102 Mobile Safari/537.36"
        ),
        legacy_ifa_type="aaid",
        bundle="com.contoso.streaming",
        store_url="https://play.google.com/store/apps/details?id=com.contoso.streaming",
        app_name="Contoso Streaming",
        player="IMA-Android/3.35",
    ),
}


@dataclass
class EmulatedRequest:
    device: Device
    url: str
    headers: dict[str, str]
    values: dict[str, str]
    mode: str
    assumptions: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, object]:
        shown = dict(self.values)
        if "IFA" in shown:
            shown["IFA"] = mask(shown["IFA"])
        return {
            "device": self.device.name,
            "mode": self.mode,
            "values": shown,
            "headers": {k: v for k, v in self.headers.items()},
            "assumptions": self.assumptions,
        }


def list_devices() -> list[dict[str, str]]:
    return [
        {
            "key": d.key,
            "name": d.name,
            "user_agent": d.user_agent,
            "legacy_ifa_type": d.legacy_ifa_type,
        }
        for d in DEVICES.values()
    ]


def emulate(
    tag_url: str,
    device: str,
    *,
    ssai: bool = False,
    ifa: str | None = None,
    ip: str | None = None,
    bundle: str | None = None,
    lmt: bool = False,
    legacy_ifa_type: bool = False,
    extra: dict[str, str] | None = None,
) -> EmulatedRequest:
    """Fill the tag's macros with the device's values and build the request headers."""
    if device not in DEVICES:
        raise ValueError(f"Unknown device {device!r}; choose one of {', '.join(DEVICES)}.")
    d = DEVICES[device]
    assumptions: list[str] = []
    asked = {ALIAS_TO_IAB.get(norm(n), norm(n)) for _, n in find_macros(tag_url)}
    if ip is None:
        ip = DOC_IP
        assumptions.append(
            f"Device IP {DOC_IP} is a documentation address: ad servers cannot geo-locate "
            "it and may return no ad. Pass a real public IP to test geo-targeted demand."
        )
    if ifa is None:
        ifa = "00000000-0000-0000-0000-000000000000" if lmt else str(uuid.uuid4())
        if not lmt and "IFA" in asked:
            assumptions.append(
                "IFA is a random UUID: it has no history, so frequency caps and audience targeting will not match."
            )
    if bundle is None:
        bundle = d.bundle
        if "APPBUNDLE" in asked:
            assumptions.append(f"App bundle '{bundle}' is a placeholder; pass the real one for supply-path checks.")
    values = {
        "IFA": ifa,
        "IFATYPE": d.legacy_ifa_type if legacy_ifa_type else "dpid",
        "DEVICEIP": ip,
        "DEVICEUA": d.user_agent,
        "CLIENTUA": d.player,
        "APPBUNDLE": bundle,
        "STOREURL": d.store_url,
        "LIMITADTRACKING": "1" if lmt else "0",
        "SERVERSIDE": "1" if ssai else "0",
        "VASTVERSIONS": "2,3,5,6,7,8,11,12,13,14",
        "MEDIAMIME": "video/mp4",
        "PLAYERSIZE": "1920,1080",
        "REGULATIONS": "",
        "USPRIVACY": "1---",
    }
    values.update(extra or {})
    url = fill_macros(tag_url, values)
    if ssai:
        headers = {
            "User-Agent": f"vast-inspector-ssai/{__version__}",
            "X-Device-IP": ip,
            "X-Device-User-Agent": d.user_agent,
            "X-Device-Accept-Language": "en-US",
        }
        values["SERVERUA"] = headers["User-Agent"]
    else:
        headers = {"User-Agent": d.user_agent, "Accept-Language": "en-US"}
        assumptions.append(
            "Client mode sends the device User-Agent from this machine's IP; the ad server "
            "sees your IP, not the device IP, unless it reads the IP macro."
        )
    return EmulatedRequest(d, url, headers, values, "ssai" if ssai else "client", assumptions)
