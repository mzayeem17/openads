"""Data model: what an ads.txt file says and what the manager found."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from adstxt_manager.domains import root_domain

Severity = Literal["error", "warning", "info"]
SEVERITY_ORDER: dict[str, int] = {"error": 0, "warning": 1, "info": 2}
Kind = Literal["ads.txt", "app-ads.txt"]


class Finding(BaseModel):
    """One problem or observation. Errors mean buyers will likely ignore the line or file."""

    severity: Severity
    code: str = Field(description="Stable short id, e.g. 'bad-relationship'")
    message: str
    line: int | None = Field(default=None, description="1-based line number in the file")
    where: str | None = None
    fix: str | None = None
    assumption: bool = Field(default=False, description="True when the rule is a judgement call, not the spec")


class Record(BaseModel):
    """`<domain>, <account id>, <DIRECT|RESELLER>[, <cert id>]`."""

    line: int
    domain: str
    account_id: str
    relationship: str = Field(description="Upper-cased as written; valid values are DIRECT and RESELLER")
    cert_id: str | None = None
    extension: str | None = None
    raw: str

    @property
    def key(self) -> tuple[str, str]:
        return (self.domain.lower(), self.account_id)

    @property
    def valid_relationship(self) -> bool:
        return self.relationship in ("DIRECT", "RESELLER")

    @property
    def is_placeholder(self) -> bool:
        return self.domain.lower() == "placeholder.example.com"

    def text(self) -> str:
        parts = [self.domain.lower(), self.account_id, self.relationship]
        if self.cert_id:
            parts.append(self.cert_id)
        out = ", ".join(parts)
        return f"{out};{self.extension}" if self.extension else out


class Variable(BaseModel):
    line: int
    name: str = Field(description="Upper-cased variable name")
    value: str
    raw: str


class AdsTxt(BaseModel):
    """A parsed ads.txt / app-ads.txt file."""

    kind: Kind = "ads.txt"
    records: list[Record] = Field(default_factory=list)
    variables: list[Variable] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list, description="Syntax findings, per line")
    lines: int = 0
    comment_lines: int = 0
    size: int = 0
    text: str = Field(default="", exclude=True, description="The decoded file, for cleanups")

    def var(self, name: str) -> list[str]:
        return [v.value for v in self.variables if v.name == name.upper()]

    @property
    def owner_domain(self) -> str | None:
        owners = self.var("OWNERDOMAIN")
        return root_domain(owners[0]) or None if owners else None  # files often say www.acme.com

    @property
    def manager_domains(self) -> list[tuple[str, str | None]]:
        out: list[tuple[str, str | None]] = []
        for v in self.var("MANAGERDOMAIN"):
            parts = [p.strip() for p in v.split(",")]
            out.append((root_domain(parts[0]), parts[1].upper() if len(parts) > 1 and parts[1] else None))
        return out

    @property
    def real_records(self) -> list[Record]:
        return [r for r in self.records if not r.is_placeholder]


class Fetch(BaseModel):
    """How a file was fetched, following the spec's redirect rules."""

    url: str
    final_url: str | None = None
    status: int | None = None
    content_type: str | None = None
    redirects: list[str] = Field(default_factory=list)
    ms: float = 0.0
    bytes: int = 0
    error: str | None = None
    last_modified: str | None = None
    etag: str | None = None


class Seller(BaseModel):
    seller_id: str
    seller_type: str | None = None
    name: str | None = None
    domain: str | None = None
    is_confidential: bool = False
    is_passthrough: bool = False


class SellersInfo(BaseModel):
    """One exchange's sellers.json, summarised."""

    exchange: str
    url: str
    status: Literal["ok", "missing", "unreachable", "invalid"]
    error: str | None = None
    note: str | None = Field(default=None, description="A spec breach that did not stop the file being read")
    version: str | None = None
    sellers: int = 0
    identifiers: list[dict[str, str]] = Field(default_factory=list)
    contact_email: str | None = None
    fetched_at: str | None = None


class LineCheck(BaseModel):
    """One ads.txt line checked against its exchange's sellers.json."""

    line: int
    domain: str
    account_id: str
    relationship: str
    status: Literal["ok", "mismatch", "not-found", "no-sellers-json", "confidential", "skipped"]
    seller_type: str | None = None
    seller_name: str | None = None
    seller_domain: str | None = None
    note: str | None = None


class Report(BaseModel):
    """Everything found for one target, verdict first."""

    verdict: str
    ok: bool
    target: str
    kind: Kind = "ads.txt"
    url: str | None = None
    fetch: Fetch | None = None
    records: int = 0
    direct: int = 0
    reseller: int = 0
    exchanges: int = 0
    variables: dict[str, list[str]] = Field(default_factory=dict)
    findings: list[Finding] = Field(default_factory=list)
    line_checks: list[LineCheck] = Field(default_factory=list)
    sellers: list[SellersInfo] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    file: AdsTxt | None = Field(default=None, exclude=True)

    def count(self, severity: Severity) -> int:
        return sum(1 for f in self.findings if f.severity == severity)
