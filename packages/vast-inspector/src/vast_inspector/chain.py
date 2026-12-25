"""Follow a VAST wrapper chain (or a VMAP's breaks) hop by hop.

Every wrapper in a pod is followed, like a player would. Impression, error, tracking, click
tracking and verification URLs from each wrapper are merged into the InLine ad they lead to.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from vast_inspector.fetch import Fetcher
from vast_inspector.models import (
    Ad,
    AdBreak,
    Finding,
    Hop,
    ResolvedAd,
    Tracking,
    VastDoc,
    Verification,
    VmapDoc,
)
from vast_inspector.parse import ParseError, parse_document
from vast_inspector.rules import is_http_url, validate_vast

MAX_WRAPPERS = 5  # VAST 4.3 §2.3.5.1: "should be limited to five"
MAX_HOPS = 40
SLOW_HOP_MS = 1000.0
SLOW_CHAIN_MS = 3000.0

_VMAP_OFFSET = re.compile(r"^(start|end|\d{1,2}:[0-5]\d:[0-5]\d(\.\d{1,3})?|(100(\.0+)?|\d{1,2}(\.\d+)?)%|#\d+)$")
_BREAK_TYPES = {"linear", "nonlinear", "display"}


@dataclass
class _Inherited:
    impressions: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    tracking: list[Tracking] = field(default_factory=list)
    click_tracking: list[str] = field(default_factory=list)
    verifications: list[Verification] = field(default_factory=list)
    follow_more: bool = True

    def plus(self, ad: Ad) -> _Inherited:
        tracking = [t for c in ad.creatives if c.kind == "linear" for t in c.tracking]
        clicks = [u for c in ad.creatives if c.kind == "linear" for u in c.click_tracking]
        return _Inherited(
            impressions=self.impressions + [u for u in ad.impressions if u],
            errors=self.errors + [u for u in ad.errors if u],
            tracking=self.tracking + tracking,
            click_tracking=self.click_tracking + clicks,
            verifications=self.verifications + ad.verifications,
            follow_more=ad.follow_additional_wrappers is not False,
        )


@dataclass
class ChainResult:
    hops: list[Hop] = field(default_factory=list)
    ads: list[ResolvedAd] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    breaks: list[AdBreak] = field(default_factory=list)
    root_version: str | None = None
    vmap: bool = False

    @property
    def longest_ms(self) -> float:
        """What the player waits for: the slowest path from the first request to an ad."""
        by_index = {h.index: h for h in self.hops}
        paths = [a.path for a in self.ads] or [[h.index] for h in self.hops]
        best = 0.0
        for path in paths:
            best = max(best, sum(by_index[i].ms for i in path if i in by_index))
        # chains that ended in errors / no-ad: walk each hop up to the root
        for h in self.hops:
            total, cur = 0.0, h
            while True:
                total += cur.ms
                if cur.parent is None:
                    break
                cur = by_index[cur.parent]
            best = max(best, total)
        return round(best, 1)


class ChainFollower:
    def __init__(self, fetcher: Fetcher, max_wrappers: int = MAX_WRAPPERS) -> None:
        self.fetcher = fetcher
        self.max_wrappers = max_wrappers
        self.result = ChainResult()

    # entry points ---------------------------------------------------------
    def from_url(self, url: str) -> ChainResult:
        self._visit_url(url, depth=0, parent=None, path=[], seen=[], inh=_Inherited())
        self._timing_findings()
        return self.result

    def from_xml(self, xml: str | bytes) -> ChainResult:
        hop = self._new_hop(depth=0, parent=None, url=None)
        hop.bytes = len(xml.encode() if isinstance(xml, str) else xml)
        self._process_body(hop, xml, path=[], seen=[], inh=_Inherited())
        self._timing_findings()
        return self.result

    # internals --------------------------------------------------------------
    def _new_hop(self, depth: int, parent: int | None, url: str | None) -> Hop:
        hop = Hop(index=len(self.result.hops), depth=depth, parent=parent, url=url, kind="error")
        self.result.hops.append(hop)
        return hop

    def _finding(self, **kw: object) -> None:
        self.result.findings.append(Finding(**kw))

    def _visit_url(
        self,
        url: str,
        depth: int,
        parent: int | None,
        path: list[int],
        seen: list[str],
        inh: _Inherited,
    ) -> None:
        if len(self.result.hops) >= MAX_HOPS:
            self._finding(
                severity="warning",
                code="hop-cap",
                where=f"hop {parent}",
                message=f"Stopped after {MAX_HOPS} requests; the rest of the pod was not followed.",
            )
            return
        hop = self._new_hop(depth, parent, url)
        res = self.fetcher.get(url)
        hop.status, hop.ms, hop.bytes = res.status, res.ms, len(res.body)
        where = f"hop {hop.index}"
        after = " after a wrapper" if depth > 0 else ""
        if res.timed_out:
            hop.error = res.error
            self._finding(
                severity="error",
                code="timeout",
                where=where,
                vast_error=301 if depth else None,
                message=f"Request timed out{after} ({_host(url)} took over {self.fetcher.timeout:g} s).",
                fix="Ask this partner to answer faster, or remove this hop from the chain.",
            )
            return
        if res.error:
            hop.error = res.error
            self._finding(
                severity="error",
                code="fetch-failed",
                where=where,
                vast_error=301 if depth else None,
                message=f"Could not fetch {_host(url)}{after}: {res.error}",
            )
            return
        if res.status is not None and res.status == 204:
            hop.kind = "no-ad"
            self._no_ad(hop, depth, "HTTP 204 (no content)")
            return
        if res.status is not None and res.status >= 400:
            hop.error = f"HTTP {res.status}"
            self._finding(
                severity="error",
                code="http-error",
                where=where,
                vast_error=301 if depth else None,
                message=f"{_host(url)} answered HTTP {res.status}{after}.",
                fix="Check the tag URL and its parameters; 4xx usually means a bad or expired tag.",
            )
            return
        self._process_body(hop, res.body, path, [*seen, url], inh)

    def _process_body(self, hop: Hop, body: str | bytes, path: list[int], seen: list[str], inh: _Inherited) -> None:
        where = f"hop {hop.index}"
        try:
            doc = parse_document(body)
        except ParseError as exc:
            hop.error = str(exc)
            if not body.strip():
                hop.kind = "no-ad"
                self._no_ad(hop, hop.depth, "an empty body")
                return
            self._finding(
                severity="error",
                code="xml-parse",
                where=where,
                vast_error=100,
                message=f"{_host(hop.url) or 'The XML'}: {exc}",
                fix="The endpoint must return well-formed VAST XML (wrap URLs in CDATA).",
            )
            return
        if isinstance(doc, VmapDoc):
            hop.kind, hop.version = "vmap", doc.version
            self.result.vmap = True
            if hop.index == 0:
                self.result.root_version = doc.version
            self._process_vmap(doc, hop, path, seen, inh)
            return
        hop.version = doc.version
        if hop.index == 0:
            self.result.root_version = doc.version
        self._process_vast(doc, hop, path, seen, inh, where)

    def _process_vast(
        self, doc: VastDoc, hop: Hop, path: list[int], seen: list[str], inh: _Inherited, where: str
    ) -> None:
        hop.ads = len(doc.ads)
        self.result.findings += validate_vast(doc, where=f"{where} ")
        if not doc.ads:
            hop.kind = "no-ad"
            self._no_ad(hop, hop.depth, "an empty <VAST> (no <Ad>)")
            return
        kinds = {a.kind for a in doc.ads}
        hop.kind = "mixed" if len(kinds) > 1 else ("inline" if kinds == {"inline"} else "wrapper")
        here = [*path, hop.index]
        for ad in doc.ads:
            if ad.kind == "inline":
                linear_tracking = [t for c in ad.creatives if c.kind == "linear" for t in c.tracking]
                clicks = [u for c in ad.creatives if c.kind == "linear" for u in c.click_tracking]
                self.result.ads.append(
                    ResolvedAd(
                        hop=hop.index,
                        path=here,
                        ad=ad,
                        impressions=inh.impressions + [u for u in ad.impressions if u],
                        errors=inh.errors + [u for u in ad.errors if u],
                        tracking=inh.tracking + linear_tracking,
                        click_tracking=inh.click_tracking + clicks,
                        verifications=inh.verifications + ad.verifications,
                    )
                )
                continue
            if not ad.wrapper_url or not is_http_url(ad.wrapper_url):
                continue  # already reported by the rules
            if not inh.follow_more:
                self._finding(
                    severity="warning",
                    code="follow-additional-wrappers",
                    where=where,
                    vast_error=302,
                    message='A previous wrapper set followAdditionalWrappers="false", '
                    "but this hop is another wrapper; players will drop it.",
                )
            if hop.depth + 1 > self.max_wrappers:
                self._finding(
                    severity="error",
                    code="wrapper-limit",
                    where=where,
                    vast_error=302,
                    message=f"More than {self.max_wrappers} wrappers before an InLine ad; players give up here.",
                    fix="Shorten the chain: buy closer to the source, drop resellers.",
                )
                continue
            if ad.wrapper_url.strip() in seen:
                self._finding(
                    severity="error",
                    code="wrapper-loop",
                    where=where,
                    vast_error=302,
                    message=f"Wrapper loop: this hop points back to {_host(ad.wrapper_url)}, "
                    "already requested earlier in the chain.",
                    fix="Fix the tag so it does not point back up the chain.",
                )
                continue
            self._visit_url(ad.wrapper_url.strip(), hop.depth + 1, hop.index, here, seen, inh.plus(ad))

    def _process_vmap(self, doc: VmapDoc, hop: Hop, path: list[int], seen: list[str], inh: _Inherited) -> None:
        where = f"hop {hop.index}"
        if not doc.breaks:
            self._finding(
                severity="warning",
                code="vmap-no-breaks",
                where=where,
                message="VMAP has no <AdBreak>.",
            )
        here = [*path, hop.index]
        for n, brk in enumerate(doc.breaks, 1):
            self.result.breaks.append(brk)
            at = f"{where} AdBreak[{n}]"
            if not brk.time_offset or not _VMAP_OFFSET.match(brk.time_offset):
                self._finding(
                    severity="warning",
                    code="vmap-bad-offset",
                    where=at,
                    message=f"timeOffset {brk.time_offset!r} is not start, end, HH:MM:SS(.mmm), n% or #n.",
                )
            types = {t.strip() for t in (brk.break_type or "").split(",") if t.strip()}
            if not types or not types <= _BREAK_TYPES:
                self._finding(
                    severity="warning",
                    code="vmap-bad-breaktype",
                    where=at,
                    message=f"breakType {brk.break_type!r} must be linear, nonlinear and/or display.",
                )
            if brk.source == "vast" and brk.vast is not None:
                self._process_vast(brk.vast, hop, path, seen, inh, at)
                hop.kind = "vmap"
            elif brk.source == "tag" and brk.tag_url and is_http_url(brk.tag_url):
                self._visit_url(brk.tag_url.strip(), hop.depth + 1, hop.index, here, seen, inh)
            elif brk.source == "none":
                self._finding(
                    severity="warning",
                    code="vmap-no-source",
                    where=at,
                    message="AdBreak has no <AdSource>; nothing will play in this break.",
                )
            elif brk.source == "tag":
                self._finding(
                    severity="error",
                    code="vmap-bad-tag",
                    where=at,
                    message=f"AdTagURI is not an http(s) URL: {brk.tag_url!r}",
                )

    def _no_ad(self, hop: Hop, depth: int, what: str) -> None:
        where = f"hop {hop.index}"
        if depth > 0:
            self._finding(
                severity="error",
                code="no-ad-after-wrapper",
                where=where,
                vast_error=303,
                message=f"{_host(hop.url)} returned {what} after {depth} hop(s): no fill at the end of the chain.",
                fix="This is no-fill from the last hop. Check that hop's targeting, floor and "
                "device signals (IFA, IP, UA, bundle).",
            )
        else:
            self._finding(
                severity="info",
                code="no-ad",
                where=where,
                message=f"The tag returned {what}: no ad (no fill). Not a broken tag by itself.",
                fix="Retry a few times, or emulate a real device so targeting matches.",
            )

    def _timing_findings(self) -> None:
        for h in self.result.hops:
            if h.url and h.ms > SLOW_HOP_MS and h.error is None:
                self.result.findings.append(
                    Finding(
                        severity="warning",
                        code="slow-hop",
                        where=f"hop {h.index}",
                        assumption=True,
                        message=f"{_host(h.url)} took {h.ms:,.0f} ms (over {SLOW_HOP_MS:,.0f} ms).",
                        fix="Slow hops add up to timeouts (VAST error 301) on CTV and SSAI.",
                    )
                )
        total = self.result.longest_ms
        if total > SLOW_CHAIN_MS:
            self.result.findings.append(
                Finding(
                    severity="warning",
                    code="slow-chain",
                    where="chain",
                    assumption=True,
                    vast_error=301,
                    message=f"The slowest path takes {total:,.0f} ms end to end (over {SLOW_CHAIN_MS:,.0f} ms); "
                    "many players and SSAI vendors time out around 2–3 s.",
                    fix="Remove hops or ask the slowest partner to speed up.",
                )
            )


def _host(url: str | None) -> str:
    if not url:
        return ""
    m = re.match(r"^\w+://([^/?#]+)", url)
    return m.group(1) if m else url[:60]
