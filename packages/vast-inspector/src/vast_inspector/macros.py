"""VAST macros: the IAB list, macro detection in any common style, filling, and the CTV signal check.

The macro names, the version each appeared in and where they may be used come from the IAB
Tech Lab's live macro list (github.com/InteractiveAdvertisingBureau/vast, vast4macros). The
short descriptions are written for this tool.
"""

from __future__ import annotations

import ipaddress
import random
import re
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import parse_qsl, quote, urlsplit

from vast_inspector.models import Finding

# name: (VAST version introduced, group, purpose)
IAB_MACROS: dict[str, tuple[str, str, str]] = {
    "TIMESTAMP": ("4.0", "generic", "Time the URL is called, ISO 8601 with milliseconds and zone"),
    "CACHEBUSTING": ("3.0", "generic", "Random 8-digit number so caches do not swallow the call"),
    "CONTENTPLAYHEAD": (
        "3.0",
        "break",
        "Deprecated in 4.1: content position; use ADPLAYHEAD / MEDIAPLAYHEAD",
    ),
    "MEDIAPLAYHEAD": ("4.1", "break", "Playhead of the content (HH:MM:SS.mmm)"),
    "BREAKPOSITION": (
        "4.1",
        "break",
        "Break position: 1 pre-roll, 2 mid-roll, 3 post-roll, 4 standalone",
    ),
    "BLOCKEDADCATEGORIES": ("4.1", "break", "Ad categories the publisher blocks"),
    "ADCATEGORIES": ("4.1", "break", "Ad categories allowed / requested"),
    "ADCOUNT": ("4.1", "break", "Number of ads already played in this break"),
    "TRANSACTIONID": ("4.1", "break", "UUID tying one ad request to its tracking"),
    "PLACEMENTTYPE": ("4.1", "break", "Placement type (linear, companion, nonlinear …)"),
    "ADTYPE": ("4.1", "break", "Ad type: video, audio or hybrid"),
    "UNIVERSALADID": ("4.1", "break", "Registry and ID of the ad that played"),
    "BREAKMAXDURATION": ("4.2", "break", "Maximum length of the break, in seconds"),
    "BREAKMAXADS": ("4.2", "break", "Maximum number of ads in the break"),
    "BREAKMINADLENGTH": ("4.2", "break", "Shortest ad allowed, in seconds"),
    "BREAKMAXADLENGTH": ("4.2", "break", "Longest ad allowed, in seconds"),
    "IFA": ("4.1", "client", "Device advertising ID (RIDA, AFAI, AAID, IDFA …)"),
    "IFATYPE": (
        "4.1",
        "client",
        "Source of the IFA (dpid, ppid, sspid, sessionid; legacy rida/aaid/afai/idfa)",
    ),
    "CLIENTUA": ("4.1", "client", "Player / SDK name and version"),
    "SERVERUA": ("4.1", "client", "Name and version of the server (SSAI) making the call"),
    "DEVICEUA": ("4.1", "client", "The device's own User-Agent"),
    "SERVERSIDE": (
        "4.1",
        "client",
        "0 client, 1 server on the client's behalf, 2 server with no client info",
    ),
    "DEVICEIP": ("4.1", "client", "The device's IP address"),
    "LATLONG": ("4.1", "client", "Device latitude,longitude"),
    "DOMAIN": ("4.1", "publisher", "Top-level domain of the page (web)"),
    "PAGEURL": ("4.1", "publisher", "Full page URL (web)"),
    "APPBUNDLE": (
        "4.1",
        "publisher",
        "App bundle / store ID (Roku channel ID, Fire TV ASIN or package)",
    ),
    "VASTVERSIONS": ("4.1", "capabilities", "VAST versions the player supports"),
    "APIFRAMEWORKS": ("4.1", "capabilities", "API frameworks the player supports (SIMID, OMID …)"),
    "EXTENSIONS": ("4.1", "capabilities", "VAST extensions the player supports"),
    "VERIFICATIONVENDORS": ("4.1", "capabilities", "Verification vendors the player supports"),
    "OMIDPARTNER": ("4.1", "capabilities", "OM SDK partner name / version"),
    "MEDIAMIME": ("4.1", "capabilities", "Media MIME types the player supports"),
    "PLAYERCAPABILITIES": (
        "4.1",
        "capabilities",
        "Player features: skip, mute, autoplay, fullscreen …",
    ),
    "CLICKTYPE": ("4.1", "capabilities", "0 not clickable, 1 clickable, 2 clickable with a button"),
    "PLAYERSTATE": ("4.1", "player", "Player state: muted, fullscreen …"),
    "INVENTORYSTATE": ("4.1", "player", "Inventory state: skippable, autoplayed …"),
    "PLAYERSIZE": ("4.1", "player", "Player width,height in pixels"),
    "ADPLAYHEAD": ("4.1", "player", "Playhead within the ad (HH:MM:SS.mmm)"),
    "ASSETURI": ("3.0", "player", "URI of the media file that played"),
    "CONTENTID": ("4.1", "player", "Registry and ID of the content"),
    "CONTENTURI": ("4.1", "player", "URI of the content"),
    "PODSEQUENCE": ("4.1", "player", "Sequence of the ad within its pod"),
    "ADSERVINGID": ("4.1", "player", "AdServingId from the VAST"),
    "CLICKPOS": ("4.1", "click", "x,y of the click"),
    "ERRORCODE": ("3.0", "error", "VAST error code (Error pixels only)"),
    "REASON": ("4.1", "verification", "Why a verification script did not run"),
    "LIMITADTRACKING": ("4.1", "regulation", "1 when the user limited ad tracking (opt-out)"),
    "REGULATIONS": ("4.1", "regulation", "Regulations that apply (gdpr, coppa …)"),
    "GDPRCONSENT": ("4.1", "regulation", "IAB TCF consent string"),
    "STOREID": ("4.x", "app", "App store ID"),
    "STOREURL": ("4.x", "app", "App store URL"),
    "PLAYBACKMETHODS": ("4.x", "player", "How playback starts (autoplay, click, sound on/off)"),
    "CONTENTCAT": ("4.x", "publisher", "Content category"),
    "GPPSTRING": ("4.x", "regulation", "IAB Global Privacy Platform string"),
    "GPPSECTIONID": ("4.x", "regulation", "GPP section IDs that apply"),
    "DSAREQUIRED": ("next", "regulation", "Whether DSA transparency is required"),
    "DSAPARAMS": ("next", "regulation", "DSA parameters"),
    "DSAPUBRENDER": ("next", "regulation", "Whether the publisher renders the DSA info"),
}

# Common non-IAB spellings (SSPs and ad servers) → the IAB macro they mean.
_ALIASES = {
    "IFA": [
        "DEVICEID",
        "ADVERTISINGID",
        "ADID",
        "IDFA",
        "RIDA",
        "AAID",
        "AFAI",
        "DID",
        "MAID",
        "UID",
        "ADVERTISINGIDENTIFIER",
        "DEVICEIFA",
        "IFA",
    ],
    "IFATYPE": ["IFATYPE", "DEVICEIDTYPE", "IDTYPE"],
    "DEVICEIP": ["IP", "DEVICEIP", "IPADDRESS", "UIP", "CLIENTIP", "USERIP"],
    "DEVICEUA": ["UA", "USERAGENT", "DEVICEUA", "DEVICEUSERAGENT"],
    "APPBUNDLE": ["APPBUNDLE", "BUNDLE", "BUNDLEID", "APPID", "APPBUNDLEID"],
    "STOREURL": ["STOREURL", "APPSTOREURL"],
    "CACHEBUSTING": ["CACHEBUSTING", "CACHEBUSTER", "CB", "RANDOM", "CORRELATOR", "RND"],
    "LIMITADTRACKING": ["LIMITADTRACKING", "LMT", "DNT", "ISLAT", "LAT"],
    "GDPRCONSENT": ["GDPRCONSENT", "CONSENT", "GDPRCONSENTSTRING"],
    "GPPSTRING": ["GPPSTRING", "GPP"],
    "GPPSECTIONID": ["GPPSECTIONID", "GPPSID"],
    "USPRIVACY": ["USPRIVACY", "USP", "CCPA"],
}
ALIAS_TO_IAB = {a: iab for iab, names in _ALIASES.items() for a in names} | {k: k for k in IAB_MACROS}
APP_NAME_KEYS = {"APPNAME", "APP", "AN"}

# [NAME]  {{NAME}}  %%NAME%%  ${NAME}
MACRO_RE = re.compile(
    r"\[([A-Z][A-Z0-9_]{1,40})\]|\{\{\s*([A-Za-z][A-Za-z0-9_.]{1,40})\s*\}\}|%%([A-Z][A-Z0-9_]{1,40})%%|\$\{([A-Za-z][A-Za-z0-9_]{1,40})\}",
)
ENCODED_MACRO_RE = re.compile(r"%5B([A-Z][A-Z0-9_]{1,40})%5D", re.I)

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
ZERO_IFA = "00000000-0000-0000-0000-000000000000"
IFA_TYPES = {"dpid", "ppid", "sspid", "sessionid"}
LEGACY_IFA_TYPES = {
    "rida",
    "aaid",
    "idfa",
    "afai",
    "msai",
    "tifa",
    "vida",
    "lgudid",
    "vaid",
    "tvos",
    "oaid",
}
SERVER_UA = re.compile(
    r"(python-|curl/|go-http-client|okhttp|java/|axios|node-fetch|wget|libwww|apache-httpclient)",
    re.I,
)
REVERSE_DNS = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")
ASIN = re.compile(r"^B0[A-Z0-9]{8}$")
DOC_NETS = tuple(
    ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")
)
PLACEHOLDER_VALUES = {"null", "undefined", "none", "nil", "unknown", "-", "n/a", "na", "0", "false"}


def norm(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", name.upper())


def find_macros(text: str) -> list[tuple[str, str]]:
    """(style, name) for every unreplaced macro, e.g. ('iab', 'IFA') or ('curly', 'DEVICE_ID')."""
    out: list[tuple[str, str]] = []
    for m in MACRO_RE.finditer(text):
        iab, curly, pct, dollar = m.groups()
        if iab:
            out.append(("iab", iab))
        elif curly:
            out.append(("curly", curly))
        elif pct:
            out.append(("percent", pct))
        elif dollar:
            out.append(("dollar", dollar))
    out += [("iab-encoded", m.group(1).upper()) for m in ENCODED_MACRO_RE.finditer(text)]
    return out


def _auto_value(iab: str) -> str | None:
    if iab == "CACHEBUSTING":
        return f"{random.randint(10_000_000, 99_999_999)}"
    if iab == "TIMESTAMP":
        return datetime.now(UTC).isoformat(timespec="milliseconds")
    return None


def fill_macros(url: str, values: dict[str, str]) -> str:
    """Replace macros (any style) whose meaning we know. `values` is keyed by IAB macro name.

    CACHEBUSTING and TIMESTAMP are always filled. Unknown macros are left untouched.
    """

    def value_for(name: str) -> str | None:
        iab = ALIAS_TO_IAB.get(norm(name))
        if iab is None:
            return None
        if iab in values:
            return values[iab]
        return _auto_value(iab)

    def repl(m: re.Match[str]) -> str:
        name = next(g for g in m.groups() if g)
        v = value_for(name)
        return m.group(0) if v is None else quote(v, safe="")

    url = MACRO_RE.sub(repl, url)
    return ENCODED_MACRO_RE.sub(repl, url)


# --------------------------------------------------------------------- check

SIGNALS = ("IFA", "IFATYPE", "DEVICEIP", "DEVICEUA", "APPBUNDLE", "LIMITADTRACKING")
_SIGNAL_LABEL = {
    "IFA": "device ID (IFA)",
    "IFATYPE": "IFA type",
    "DEVICEIP": "device IP",
    "DEVICEUA": "device user agent",
    "APPBUNDLE": "app bundle",
    "LIMITADTRACKING": "limit-ad-tracking flag",
}


def mask(value: str) -> str:
    """Hide most of a device ID: it is personal data."""
    if UUID_RE.match(value) and value != ZERO_IFA:
        return value[:8] + "-****-****-****-************"
    return value if len(value) <= 6 else value[:4] + "…"


def check_macros(url: str, platform: str | None = None) -> dict[str, object]:
    """Check a VAST request URL for the CTV signals a buyer needs.

    Works on a template (values are macros) and on a URL as sent (values filled in).
    `platform` is roku, firetv or androidtv when known (tightens the bundle check).
    """
    findings: list[Finding] = []
    parts = urlsplit(url.strip())
    raw_query = parts.query
    params = parse_qsl(raw_query, keep_blank_values=True)
    raw_pairs = [p.split("=", 1) for p in raw_query.split("&") if p]
    raw_by_key = {k: (v[0] if v else "") for k, *v in raw_pairs}

    def f(sev: str, code: str, msg: str, fix: str | None = None, where: str | None = None) -> None:
        findings.append(Finding(severity=sev, code=code, message=msg, fix=fix, where=where))

    if not parts.scheme or not parts.netloc:
        f("error", "not-a-url", "This is not an absolute URL.")
        return {
            "verdict": "Not a URL: paste the full VAST request URL.",
            "findings": [x.model_dump() for x in findings],
        }

    found: dict[str, tuple[str, str]] = {}  # signal → (param, value)
    templated: list[str] = []
    unknown_macros: list[str] = []
    for key, value in params:
        iab = ALIAS_TO_IAB.get(norm(key))
        if iab in SIGNALS and iab not in found:
            found[iab] = (key, value)
        macros = find_macros(value) or find_macros(raw_by_key.get(key, ""))
        for _style, name in macros:
            if ALIAS_TO_IAB.get(norm(name)) is None:
                unknown_macros.append(f"{key}={name}")
            templated.append(key)

    is_template = bool(templated)
    for sig in SIGNALS:
        label = _SIGNAL_LABEL[sig]
        if sig not in found:
            sev = "warning" if sig != "IFATYPE" else "info"
            f(
                sev,
                f"missing-{sig.lower()}",
                f"No {label} parameter in the request.",
                f"Pass the {label} (IAB macro [{sig}]); CTV buyers often no-bid without it.",
            )
            continue
        key, value = found[sig]
        where = f"param {key}"
        if find_macros(value) or find_macros(raw_by_key.get(key, "")):
            continue  # a macro: checked below as a template
        if value.strip() == "":
            f(
                "warning",
                f"empty-{sig.lower()}",
                f"{label} parameter '{key}' is empty.",
                "The macro was not replaced: check the player / SSAI macro mapping.",
                where,
            )
            continue
        if "%25" in raw_by_key.get(key, "") or re.search(r"%[0-9A-F]{2}", value, re.I):
            f(
                "warning",
                "double-encoded",
                f"'{key}' looks double-encoded ({raw_by_key.get(key, '')[:40]}).",
                "Encode the value once.",
                where,
            )
        if value.strip().lower() in PLACEHOLDER_VALUES and sig not in ("LIMITADTRACKING",):
            f(
                "warning",
                f"placeholder-{sig.lower()}",
                f"{label} is a placeholder value ({value!r}).",
                None,
                where,
            )
            continue
        _check_value(sig, key, value, raw_by_key.get(key, ""), platform, found, f)

    if unknown_macros:
        f(
            "info",
            "unknown-macro",
            f"Macros the inspector does not recognise: {', '.join(unknown_macros[:8])}. "
            "Fine if your player / SSP knows them.",
        )
    leftovers = find_macros(url)
    if is_template:
        verdict_head = f"Template with {len(leftovers)} macro(s); the player or SSAI must replace them before sending."
    else:
        verdict_head = "Request as sent (no macros left)."
    problems = [x for x in findings if x.severity in ("error", "warning")]
    signals = {
        _SIGNAL_LABEL[s]: (
            {"param": found[s][0], "value": mask(found[s][1]) if s == "IFA" else found[s][1][:120]}
            if s in found
            else None
        )
        for s in SIGNALS
    }
    verdict = (
        f"{verdict_head} All key CTV signals look right."
        if not problems
        else f"{verdict_head} {len(problems)} problem(s): " + "; ".join(p.message for p in problems[:3])
    )
    return {
        "verdict": verdict,
        "template": is_template,
        "signals": signals,
        "macros_left": [f"{s}:{n}" for s, n in leftovers],
        "findings": [x.model_dump(exclude_none=True) for x in findings],
    }


class _Add(Protocol):
    def __call__(self, sev: str, code: str, msg: str, fix: str | None = None, where: str | None = None) -> None: ...


def _check_value(
    sig: str,
    key: str,
    value: str,
    raw: str,
    platform: str | None,
    found: dict[str, tuple[str, str]],
    add: _Add,
) -> None:
    where = f"param {key}"
    v = value.strip()
    if sig == "IFA":
        lmt = found.get("LIMITADTRACKING", ("", ""))[1].strip().lower() in ("1", "true", "yes")
        if v == ZERO_IFA:
            if not lmt:
                add(
                    "warning",
                    "zero-ifa",
                    "IFA is all zeros but limit-ad-tracking is not 1.",
                    "Send lmt=1 when the user opted out, or pass the real IFA.",
                    where,
                )
        elif not UUID_RE.match(v):
            add(
                "warning",
                "bad-ifa",
                f"IFA {mask(v)!r} is not a UUID (RIDA, AFAI and AAID are UUIDs).",
                None,
                where,
            )
    elif sig == "IFATYPE":
        t = v.lower()
        if t in LEGACY_IFA_TYPES:
            add(
                "info",
                "legacy-ifa-type",
                f"ifa_type '{v}' is a legacy value (OpenRTB now uses dpid); many SSPs "
                "still expect it, so keep it if your partners do.",
                None,
                where,
            )
        elif t not in IFA_TYPES:
            add(
                "warning",
                "unknown-ifa-type",
                f"ifa_type '{v}' is not a known value (dpid, ppid, sspid, sessionid).",
                None,
                where,
            )
    elif sig == "DEVICEIP":
        try:
            ip = ipaddress.ip_address(v)
        except ValueError:
            add("warning", "bad-ip", f"'{v}' is not an IP address.", None, where)
            return
        if any(ip in net for net in DOC_NETS):
            add(
                "warning",
                "private-ip",
                f"Device IP {v} is a documentation (RFC 5737 / 3849) address: fine for a test, but "
                "geo targeting fails, so expect less demand.",
                "Pass the viewer's public IP.",
                where,
            )
        elif ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_link_local:
            add(
                "warning",
                "private-ip",
                f"Device IP {v} is private / reserved: geo targeting fails and it may "
                "be your server's address, not the viewer's.",
                "Pass the viewer's public IP.",
                where,
            )
    elif sig == "DEVICEUA":
        if " " in raw:
            add(
                "error",
                "unencoded-ua",
                "User agent contains raw spaces: it is not URL-encoded, so the request breaks at the first space.",
                "URL-encode the UA once.",
                where,
            )
        if SERVER_UA.search(v):
            add(
                "error",
                "server-ua",
                f"User agent looks like a server library ({v[:40]}), not a TV: buyers treat it as invalid traffic.",
                "Pass the device's own UA (X-Device-User-Agent / [DEVICEUA]).",
                where,
            )
    elif sig == "APPBUNDLE":
        if platform == "roku" and not v.isdigit():
            add(
                "warning",
                "bad-bundle",
                f"Roku bundle should be the numeric channel ID, got '{v}'.",
                None,
                where,
            )
        elif platform == "firetv" and not (REVERSE_DNS.match(v) or ASIN.match(v)):
            add(
                "warning",
                "bad-bundle",
                f"Fire TV bundle should be a package (com.x.y) or an ASIN (B0…), got '{v}'.",
                None,
                where,
            )
        elif platform == "androidtv" and not REVERSE_DNS.match(v):
            add(
                "warning",
                "bad-bundle",
                f"Android TV bundle should be a package name (com.x.y), got '{v}'.",
                None,
                where,
            )
        elif platform is None and not (v.isdigit() or REVERSE_DNS.match(v) or ASIN.match(v)):
            add(
                "info",
                "odd-bundle",
                f"Bundle '{v}' is neither a package name, a numeric store ID nor an ASIN.",
                None,
                where,
            )
    elif sig == "LIMITADTRACKING" and v.lower() not in ("0", "1", "true", "false"):
        add("warning", "bad-lmt", f"Limit-ad-tracking should be 0 or 1, got '{v}'.", None, where)
