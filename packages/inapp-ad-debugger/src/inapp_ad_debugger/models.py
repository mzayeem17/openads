"""Data model: what a proxy capture holds and what the debugger found in it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["error", "warning", "info"]
SEVERITY_ORDER: dict[str, int] = {"error": 0, "warning": 1, "info": 2}
Area = Literal["capture", "ids", "consent", "bundle", "app-ads", "waterfall"]
Kind = Literal["bid request", "ad request", "sdk call"]
Outcome = Literal["fill", "no-fill", "error", "no response", "responded"]
Platform = Literal["ios", "android"]


class Finding(BaseModel):
    """One problem or observation. Errors lose revenue or break a privacy rule."""

    severity: Severity
    area: Area
    code: str = Field(description="Stable short id, e.g. 'bundle-mismatch'")
    message: str
    network: str | None = None
    request: int | None = Field(default=None, description="Number of the request in the capture, from 1")
    fix: str | None = None
    assumption: bool = Field(default=False, description="True when the rule is a judgement call, not a spec")


class Exchange(BaseModel):
    """One request and its response, as the proxy recorded them."""

    index: int = Field(description="Position in the capture, from 1")
    started: float | None = Field(default=None, description="Start time, seconds since the Unix epoch")
    method: str = "GET"
    url: str
    scheme: str = "https"
    host: str = ""
    path: str = "/"
    query: dict[str, str] = Field(default_factory=dict)
    request_headers: dict[str, str] = Field(default_factory=dict, description="Lower-cased names")
    request_mime: str | None = None
    request_body: str | None = None
    status: int | None = None
    duration_ms: float | None = None
    response_mime: str | None = None
    response_body: str | None = None
    response_size: int | None = None


class Signals(BaseModel):
    """The identity, privacy and app fields one request carried. IDs are masked unless asked otherwise."""

    bundle: str | None = None
    store_url: str | None = None
    app_version: str | None = None
    platform: Platform | None = None
    ifa: str | None = Field(default=None, description="Advertising ID (IDFA / GAID), masked by default")
    ifa_state: Literal["present", "zeroed", "invalid", "missing"] = "missing"
    lmt: int | None = Field(default=None, description="Limit ad tracking: 1 = limited")
    atts: int | None = Field(default=None, description="iOS App Tracking Transparency status, 0 to 3")
    gdpr: int | None = None
    consent_string: Literal["present", "malformed", "missing"] = "missing"
    us_privacy: str | None = None
    gpp: bool = False
    gpp_sid: list[int] = Field(default_factory=list)
    coppa: int | None = None
    sdk_version: str | None = None
    publisher_ids: list[str] = Field(default_factory=list)
    schain: list[tuple[str, str]] = Field(default_factory=list, description="(asi, sid) per node")


class Bid(BaseModel):
    price: float | None = None
    currency: str | None = None
    seat: str | None = None
    imp: str | None = None
    adomain: list[str] = Field(default_factory=list)
    crid: str | None = None
    deal: str | None = None


class AdCall(BaseModel):
    """One request to an ad SDK, network or exchange."""

    request: int
    at_ms: float | None = Field(default=None, description="Milliseconds after the first request in the capture")
    network: str
    role: str
    kind: Kind
    host: str
    path: str
    secure: bool = True
    status: int | None = None
    duration_ms: float | None = None
    outcome: Outcome = "responded"
    signals: Signals = Field(default_factory=Signals)
    imps: int = 0
    formats: list[str] = Field(default_factory=list)
    floor: float | None = None
    bids: list[Bid] = Field(default_factory=list)
    no_bid_reason: int | None = None


class Step(BaseModel):
    order: int
    request: int
    network: str
    kind: Kind
    offset_ms: float | None = None
    duration_ms: float | None = None
    outcome: Outcome
    price: float | None = None
    currency: str | None = None
    #: The bid is under the request's own floor, so it cannot serve.
    under_floor: bool = False


class Session(BaseModel):
    """One ad opportunity: a mediation call and the network calls that followed it."""

    n: int
    at_ms: float | None = None
    mediation: str | None = None
    mode: Literal["waterfall", "bidding", "single"] = "single"
    steps: list[Step] = Field(default_factory=list)
    result: str = ""
    filled: bool = False


class SdkSeen(BaseModel):
    name: str
    role: str
    requests: int = 0
    ad_requests: int = 0
    fills: int = 0
    hosts: list[str] = Field(default_factory=list)
    version: str | None = None
    ads_txt_domain: str | None = None
    known: bool = True


class AppInfo(BaseModel):
    bundle: str | None = None
    bundles_seen: list[str] = Field(default_factory=list)
    platform: Platform | None = None
    store_url: str | None = None
    version: str | None = None
    advertising_id: str = Field(default="not seen", description="present / zeroed / not seen")
    tracking: str = Field(default="unknown", description="What LMT / ATT said")
    gdpr: str = "unknown"


class AppAdsCheck(BaseModel):
    """app-ads.txt for the app, and whether the sellers in the capture are in it."""

    target: str
    verdict: str
    ok: bool
    url: str | None = None
    developer_url: str | None = None
    records: int = 0
    listed: list[str] = Field(default_factory=list, description="Networks from the capture found in the file")
    not_listed: list[str] = Field(default_factory=list)
    file_errors: int = 0


class Report(BaseModel):
    """Everything found in one capture, verdict first."""

    verdict: str
    ok: bool
    source: str = Field(description="Capture format, e.g. 'HAR 1.2 (mitmproxy)'")
    requests: int = 0
    ad_requests: int = 0
    window_s: float | None = Field(default=None, description="Seconds between the first and last request")
    app: AppInfo = Field(default_factory=AppInfo)
    sdks: list[SdkSeen] = Field(default_factory=list)
    sessions: list[Session] = Field(default_factory=list)
    calls: list[AdCall] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    app_ads: AppAdsCheck | None = None
    notes: list[str] = Field(default_factory=list)

    def count(self, severity: Severity) -> int:
        return sum(1 for f in self.findings if f.severity == severity)
