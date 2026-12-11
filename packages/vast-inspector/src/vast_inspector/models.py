"""Data model: what a VAST response contains and what the inspector found."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["error", "warning", "info"]
SEVERITY_ORDER: dict[str, int] = {"error": 0, "warning": 1, "info": 2}


class Finding(BaseModel):
    """One problem or observation. Errors will likely stop the ad; warnings are risks."""

    severity: Severity
    code: str = Field(description="Stable short id, e.g. 'missing-impression'")
    message: str
    where: str | None = Field(default=None, description="Hop and element path")
    fix: str | None = None
    vast_error: int | None = Field(default=None, description="VAST error code a player would most likely report")
    assumption: bool = Field(default=False, description="True when the rule rests on a judgement-call threshold")


class MediaFile(BaseModel):
    url: str
    delivery: str | None = None
    type: str | None = None
    width: int | None = None
    height: int | None = None
    bitrate: int | None = Field(default=None, description="kbps")
    min_bitrate: int | None = None
    max_bitrate: int | None = None
    codec: str | None = None
    api_framework: str | None = None
    file_size: int | None = None
    media_type: str | None = None


class Mezzanine(BaseModel):
    url: str
    delivery: str | None = None
    type: str | None = None
    width: int | None = None
    height: int | None = None
    codec: str | None = None
    via_extension: bool = False


class InteractiveFile(BaseModel):
    url: str
    type: str | None = None
    api_framework: str | None = None


class Tracking(BaseModel):
    event: str
    url: str
    offset: str | None = None


class UniversalAdId(BaseModel):
    registry: str | None = None
    value: str


class Creative(BaseModel):
    kind: Literal["linear", "nonlinear", "companion"]
    id: str | None = None
    ad_id: str | None = None
    sequence: int | None = None
    universal_ad_ids: list[UniversalAdId] = Field(default_factory=list)
    duration_raw: str | None = None
    duration_s: float | None = None
    skipoffset: str | None = None
    media_files: list[MediaFile] = Field(default_factory=list)
    mezzanines: list[Mezzanine] = Field(default_factory=list)
    interactive_files: list[InteractiveFile] = Field(default_factory=list)
    tracking: list[Tracking] = Field(default_factory=list)
    click_through: str | None = None
    click_tracking: list[str] = Field(default_factory=list)
    icons: int = 0
    width: int | None = None
    height: int | None = None
    resources: list[str] = Field(default_factory=list, description="Static/IFrame/HTML resources")


class Verification(BaseModel):
    vendor: str | None = None
    url: str | None = None
    api_framework: str | None = None


class Ad(BaseModel):
    kind: Literal["inline", "wrapper"]
    id: str | None = None
    sequence: int | None = None
    ad_type: str | None = None
    ad_system: str | None = None
    ad_title: str | None = None
    ad_serving_id: str | None = None
    advertiser: str | None = None
    categories: list[str] = Field(default_factory=list)
    impressions: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    creatives: list[Creative] = Field(default_factory=list)
    verifications: list[Verification] = Field(default_factory=list)
    extension_types: list[str] = Field(default_factory=list)
    wrapper_url: str | None = None
    follow_additional_wrappers: bool | None = None
    allow_multiple_ads: bool | None = None
    fallback_on_no_ad: bool | None = None
    blocked_categories: list[str] = Field(default_factory=list)

    @property
    def linear(self) -> Creative | None:
        return next((c for c in self.creatives if c.kind == "linear"), None)


class VastDoc(BaseModel):
    version: str | None
    ads: list[Ad] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list, description="Root-level <Error> URIs")


class AdBreak(BaseModel):
    """A VMAP ad break."""

    id: str | None = None
    time_offset: str | None = None
    break_type: str | None = None
    source: Literal["vast", "tag", "custom", "none"] = "none"
    tag_url: str | None = None
    vast: VastDoc | None = None
    allow_multiple_ads: bool | None = None
    follow_redirects: bool | None = None


class VmapDoc(BaseModel):
    version: str | None
    breaks: list[AdBreak] = Field(default_factory=list)


class Hop(BaseModel):
    """One HTTP request in the chain (or the pasted XML at depth 0)."""

    index: int
    depth: int
    parent: int | None = None
    url: str | None = None
    status: int | None = None
    ms: float = 0.0
    bytes: int = 0
    kind: Literal["wrapper", "inline", "mixed", "no-ad", "vmap", "error"]
    version: str | None = None
    ads: int = 0
    error: str | None = None


class ResolvedAd(BaseModel):
    """An InLine ad at the end of a chain, with every wrapper's trackers merged in."""

    hop: int
    path: list[int] = Field(description="Hop indexes from the first request to this ad")
    ad: Ad
    impressions: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    tracking: list[Tracking] = Field(default_factory=list)
    click_tracking: list[str] = Field(default_factory=list)
    verifications: list[Verification] = Field(default_factory=list)


class TrackerCall(BaseModel):
    event: str
    url: str
    status: int | None = None
    ms: float | None = None
    error: str | None = None


class Inspection(BaseModel):
    """Everything the inspector found, verdict first."""

    verdict: str
    ok: bool
    input: str
    version: str | None = None
    device: str | None = None
    hops: list[Hop] = Field(default_factory=list)
    total_ms: float = 0.0
    ads: list[ResolvedAd] = Field(default_factory=list)
    breaks: list[AdBreak] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    tracker_calls: list[TrackerCall] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    def count(self, severity: Severity) -> int:
        return sum(1 for f in self.findings if f.severity == severity)
