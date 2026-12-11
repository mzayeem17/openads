"""Data model: a SupplyChain, a sellers.json report and what the validator found."""

from __future__ import annotations

from typing import Any, Literal

from adstxt_manager.models import Fetch, SellersInfo
from pydantic import BaseModel, Field

Severity = Literal["error", "warning", "info"]
SEVERITY_ORDER: dict[str, int] = {"error": 0, "warning": 1, "info": 2}


class Finding(BaseModel):
    """One problem or observation. Errors mean a buyer cannot verify the path or the file."""

    severity: Severity
    code: str = Field(description="Stable short id, e.g. 'sid-not-in-sellers-json'")
    message: str
    node: int | None = Field(default=None, description="1-based node number in the chain")
    where: str | None = Field(default=None, description="JSON path or seller_id the finding is about")
    fix: str | None = None
    assumption: bool = Field(default=False, description="True when the rule is a judgement call, not the spec")


class Node(BaseModel):
    """One SupplyChainNode. Values are kept as received, so the validator can report wrong types."""

    asi: Any = None
    sid: Any = None
    hp: Any = None
    rid: Any = None
    name: Any = None
    domain: Any = None
    ext: Any = None
    extra: dict[str, Any] = Field(default_factory=dict, description="Keys the spec does not define")

    @property
    def system(self) -> str:
        """The advertising system domain, lower-cased, for lookups."""
        return str(self.asi or "").strip().lower()

    @property
    def seller_id(self) -> str:
        return str(self.sid).strip() if self.sid is not None else ""

    def as_dict(self) -> dict[str, Any]:
        out = {k: getattr(self, k) for k in ("asi", "sid", "hp", "rid", "name", "domain", "ext")}
        return {k: v for k, v in {**out, **self.extra}.items() if v is not None}


class SupplyChain(BaseModel):
    """A parsed SupplyChain object plus where it was found."""

    ver: Any = None
    complete: Any = None
    nodes: list[Node] = Field(default_factory=list)
    ext: Any = None
    extra: dict[str, Any] = Field(default_factory=dict)
    found_at: str = Field(default="", description="e.g. 'source.schain', 'schain= URL parameter'")
    findings: list[Finding] = Field(default_factory=list, description="Parse findings")
    # Context read from the bid request or URL, used to find the publisher's ads.txt.
    site_domain: str | None = None
    app_bundle: str | None = None
    app_store_url: str | None = None
    publisher_id: str | None = None

    @property
    def is_complete(self) -> bool:
        return self.complete in (1, "1", True)

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"ver": self.ver, "complete": self.complete, "nodes": [n.as_dict() for n in self.nodes]}
        if self.ext is not None:
            out["ext"] = self.ext
        return {**out, **self.extra}


class Hop(BaseModel):
    """One node checked against its advertising system's sellers.json and the publisher's ads.txt."""

    node: int = Field(description="1-based position in the chain")
    asi: str
    sid: str
    hp: Any = None
    role: str = Field(description="What this hop is on the path, e.g. 'Publisher → SSP'")
    sellers_json: Literal["ok", "missing", "unreachable", "invalid", "skipped"] = "skipped"
    seller: Literal["found", "not-found", "confidential", "unknown"] = "unknown"
    seller_type: str | None = None
    seller_name: str | None = None
    seller_domain: str | None = None
    is_passthrough: bool = False
    ads_txt: Literal["DIRECT", "RESELLER", "both", "not-listed", "skipped"] = "skipped"
    status: Literal["ok", "warning", "error"] = "ok"


class ChainReport(BaseModel):
    """Everything found for one chain, verdict first."""

    verdict: str
    ok: bool
    source: str = Field(description="Where the chain came from")
    found_at: str = ""
    complete: bool = False
    publisher: str | None = Field(default=None, description="The publisher's domain, if known")
    hops: list[Hop] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    ads_txt_target: str | None = None
    ads_txt_url: str | None = None
    ads_txt_status: str | None = None
    sellers: list[SellersInfo] = Field(default_factory=list)
    schain: dict[str, Any] = Field(default_factory=dict, description="The chain as parsed")
    serialized: str | None = Field(default=None, description="The chain as a schain= URL parameter value")
    diagram: str | None = None
    notes: list[str] = Field(default_factory=list)

    def count(self, severity: Severity) -> int:
        return sum(1 for f in self.findings if f.severity == severity)


class SellersReport(BaseModel):
    """A sellers.json file validated against sellers.json 1.0, verdict first."""

    verdict: str
    ok: bool
    target: str
    url: str | None = None
    fetch: Fetch | None = None
    version: str | None = None
    sellers: int = 0
    by_type: dict[str, int] = Field(default_factory=dict)
    confidential: int = 0
    passthrough: int = 0
    identifiers: list[dict[str, str]] = Field(default_factory=list)
    contact_email: str | None = None
    findings: list[Finding] = Field(default_factory=list, description="Up to `examples` findings per code")
    counts: dict[str, int] = Field(default_factory=dict, description="Total findings per code, before the cap")
    notes: list[str] = Field(default_factory=list)

    def count(self, severity: Severity) -> int:
        return sum(1 for f in self.findings if f.severity == severity)
