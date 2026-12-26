"""Known answers for adagents.json, written from the AdCP 3.3.7 schema and spec page before the tool ran on them.

Errors and warnings must match exactly, so a missed problem and a false alarm both fail. ``FIRST`` may be fixed
against; ``HELD_BACK`` may not. "Today" is 2026-12-26.
"""

from __future__ import annotations

import itertools
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pytest

from adstxt_manager.adagents import check_adagents
from adstxt_manager.check import Context

SITE = "contoso-news.example"
URL = f"https://{SITE}/.well-known/adagents.json"
CDN = "https://files.contoso-media.example/adagents.json"
NOW = datetime(2026, 12, 26, 12, tzinfo=UTC)
DROP = object()


def prop(pid: str = "news", **kw: Any) -> dict[str, Any]:
    p = {"property_id": pid, "property_type": "website", "name": "News",
         "identifiers": [{"type": "domain", "value": SITE}], "tags": ["all", pid]} | kw  # fmt: skip
    return {k: v for k, v in p.items() if v is not DROP}


def agent(n: int = 1, **kw: Any) -> dict[str, Any]:
    a = {"url": f"https://agent{n}.example", "authorized_for": "Everything", "authorization_type": "property_ids",
         "property_ids": ["news"]} | kw  # fmt: skip
    return {k: v for k, v in a.items() if v is not DROP}


def tags(*names: str, n: int = 1, **kw: Any) -> dict[str, Any]:
    return agent(n, authorization_type="property_tags", property_ids=DROP, property_tags=list(names), **kw)


def scoped(kind: str, key: str, value: Any) -> dict[str, Any]:
    return agent(authorization_type=kind, property_ids=DROP, **{key: value})


def others(**selector: Any) -> dict[str, Any]:
    return file(scoped("publisher_properties", "publisher_properties", [selector]))


def file(*agents: Any, **kw: Any) -> dict[str, Any]:
    d = {"properties": [prop(), prop("sport")], "authorized_agents": list(agents) or [agent()]} | kw
    return {k: v for k, v in d.items() if v is not DROP}


def idents(kind: str, value: Any) -> dict[str, Any]:
    return file(properties=[prop(identifiers=[{"type": kind, "value": value}])])


@dataclass
class Case:
    """``body`` is the file (an object, or raw text); ``expect`` lists the errors and warnings."""

    body: Any
    expect: str = ""
    status: str = ""
    info: str | None = None
    routes: dict[str, Any] = field(default_factory=dict)
    ctype: str = "application/json"
    agents: list[str] | None = None  # each agent's status


def to(place: str = CDN, then: Any = None, expect: str = "", ctype: str = "application/json", **kw: Any) -> Case:
    route = (200, ctype, json.dumps(then if then is not None else file())) if not isinstance(then, tuple) else then
    return Case({"authoritative_location": place}, expect, routes={place: route}, **kw)


def hop(*urls: str, expect: str = "") -> Case:
    chain = [URL, *urls]
    routes: dict[str, Any] = {a: (301, b) for a, b in itertools.pairwise(chain)}
    return Case(None, expect, routes=routes | {chain[-1]: (200, "application/json", json.dumps(file()))})


PLACE = [{"placement_id": "top", "name": "Top", "tags": ["premium"]}]
SIGNALS = [{"id": "sports_fans", "name": "Sports fans", "tags": ["interest"]}]

FIRST: dict[str, Case] = {
    # clean
    "simple": Case(file(), agents=["active"]),
    "all-common-fields": Case(file(agent(delegation_type="direct", exclusive=True, countries=["US", "GB"], effective_from="2026-01-01T00:00:00Z", effective_until="2027-01-01T00:00:00Z"), contact={"name": "Contoso"}, last_updated="2026-12-01T00:00:00Z")),
    "by-tag": Case(file(tags("all"))),
    "inline": Case(file(scoped("inline_properties", "properties", [prop()]), properties=DROP)),
    "other-publishers-all": Case(others(selection_type="all", publisher_domain="fabrikam.example")),
    "other-publishers-many": Case(others(selection_type="by_tag", publisher_domains=["fabrikam.example", "tailspin.example"], property_tags=["news"])),
    "other-publishers-by-id": Case(others(selection_type="by_id", publisher_domain="fabrikam.example", property_ids=["home"])),
    "empty-list-with-catalog": Case(file(authorized_agents=[]), info="no-agents"),
    "extra-fields-allowed": Case(file(agent(ext={"x": 1}), ext={"y": 2})),
    "two-agents-same-property": Case(file(agent(1), agent(2))),
    "exclusive-in-other-country": Case(file(agent(1, exclusive=True, countries=["US"]), agent(2, countries=["GB"]))),
    "exclusive-after-the-other-ended": Case(file(agent(1, exclusive=True, effective_from="2027-01-01T00:00:00Z"), agent(2, effective_until="2027-01-01T00:00:00Z")), info="not-started"),
    "exclusive-other-property": Case(file(agent(1, exclusive=True), agent(2, property_ids=["sport"]))),
    "exclusive-same-agent-two-addresses": Case(file(agent(1, exclusive=True, url="https://a.example/mcp"), agent(1, url="https://a.example/a2a"))),
    "redirect-to-www": hop(f"https://www.{SITE}/.well-known/adagents.json"),
    "pointer": to(),
    "charset": Case(file(), ctype="application/json; charset=utf-8"),
    "missing-file": Case(None, status="missing", info="not-found"),
    "wildcard-domain": Case(idents("domain", f"*.{SITE}")),
    "app-property": Case(file(properties=[prop(property_type="mobile_app", identifiers=[{"type": "ios_bundle", "value": "com.Contoso.News"}])])),
    "placement-scope": Case(file(agent(placement_ids=["top"]), placements=PLACE)),
    "signals": Case(file(scoped("signal_ids", "signal_ids", ["sports_fans"]), properties=DROP, signals=SIGNALS)),
    # broken files
    "not-json": Case("{oops", "not-json"),
    "web-page": Case("<html>Not found</html>", "not-json wrong-content-type", ctype="text/html"),
    "a-list": Case("[]", "not-json"),
    "no-agent-list": Case({"properties": [prop()]}, "no-agents-list"),
    "agents-not-a-list": Case({"authorized_agents": {}}, "no-agents-list"),
    "nothing-at-all": Case({"authorized_agents": []}, "nothing-declared"),
    "text-plain": Case(file(), "wrong-content-type", ctype="text/plain"),
    "contact-no-name": Case(file(contact={"email": "a@b.example"}), "bad-contact"),
    "bad-date": Case(file(last_updated="December 2026"), "bad-date"),
    "future-date": Case(file(last_updated="2027-12-01T00:00:00Z"), "future-date"),
    "superseded": Case(file(superseded_by="https://new.example/adagents.json"), "superseded"),
    # agents
    "agent-without-url": Case(file(agent(url=DROP)), "bad-agent-url"),
    "agent-url-is-a-domain": Case(file(agent(url="agent.example")), "bad-agent-url"),
    "agent-http": Case(file(agent(url="http://agent.example")), "agent-not-https"),
    "no-description": Case(file(agent(authorized_for=DROP)), "bad-description"),
    "no-type": Case(file(agent(authorization_type=DROP)), "bad-authorization-type"),
    "unknown-type": Case(file(agent(authorization_type="everything")), "bad-authorization-type"),
    "scope-field-missing": Case(file(agent(property_ids=DROP)), "empty-scope"),
    "scope-empty": Case(file(agent(property_ids=[])), "empty-scope"),
    "inline-in-wrong-field": Case(file(scoped("inline_properties", "inline_properties", [prop()])), "empty-scope"),
    "unknown-property": Case(file(agent(property_ids=["weather"])), "unknown-property"),
    "one-unknown-property": Case(file(agent(property_ids=["news", "weather"])), "unknown-property"),
    "unknown-tag": Case(file(tags("premium")), "unknown-tag"),
    "bad-country": Case(file(agent(countries=["USA"])), "bad-country"),
    "expired": Case(file(agent(effective_until="2026-06-30T00:00:00Z")), "expired", agents=["expired"]),
    "window-backwards": Case(file(agent(effective_from="2027-02-01T00:00:00Z", effective_until="2027-01-01T00:00:00Z")), "window-backwards"),
    "bad-delegation": Case(file(agent(delegation_type="reseller")), "bad-delegation"),
    "exclusive-conflict": Case(file(agent(1, exclusive=True), agent(2)), "exclusive-conflict"),
    "repeated-agent": Case(file(agent(), agent()), "duplicate-agent"),
    "both-domain-forms": Case(others(selection_type="all", publisher_domain="a.example", publisher_domains=["b.example"]), "bad-selector"),
    "no-publisher": Case(others(selection_type="all"), "bad-selector"),
    # properties
    "property-without-name": Case(file(properties=[prop(name=DROP), prop("sport")]), "bad-property"),
    "property-unknown-type": Case(file(properties=[prop(property_type="site")]), "unknown-type"),
    "domain-is-a-url": Case(idents("domain", f"https://{SITE}/"), "bad-identifier"),
    "id-with-dash": Case(file(agent(property_ids=["my-site"]), properties=[prop("my-site", tags=DROP)]), "bad-id"),
    "same-id-twice": Case(file(properties=[prop(), prop()]), "duplicate-property"),
    # delivery
    "redirect-off-site": hop("https://cdn.example/adagents.json", expect="bad-redirect"),
    "pointer-http": Case({"authoritative_location": "http://files.example/adagents.json"}, "bad-pointer"),
    "pointer-to-pointer": to(then={"authoritative_location": "https://x.example/a.json"}, expect="pointer-chain"),
    "pointer-404": to(then=(404, "text/plain", ""), expect="pointer-failed"),
    "server-error": Case(None, "fetch-failed", status="unreachable", routes={URL: (500, "text/plain", "")}),
    "blocked": Case(None, "blocked", status="unreachable", routes={URL: (403, "text/html", "")}),
}  # fmt: skip

HELD_BACK: dict[str, Case] = {
    "tag-hits-both": Case(file(tags("news", "sport"))),
    "only-properties-other-domain": Case(file(properties=[prop(identifiers=[{"type": "domain", "value": "fabrikam.example"}])]), info="domain-not-listed"),
    "subdomain-property": Case(idents("subdomain", f"m.{SITE}")),
    "publisher-domain-names-site": Case(file(properties=[prop(identifiers=[{"type": "network_id", "value": "77"}], publisher_domain=SITE)]), info=""),
    "network-id-only": Case(idents("network_id", "77"), info=""),
    "starts-next-year": Case(file(agent(effective_from="2027-01-01T00:00:00+05:30")), info="not-started", agents=["not started"]),
    "ends-next-year": Case(file(agent(effective_until="2027-01-01T00:00:00Z")), agents=["active"]),
    "fractional-seconds": Case(file(last_updated="2026-12-01T00:00:00.123Z")),
    "agent-with-port-and-path": Case(file(agent(url="https://platform.example:8443/tenants/contoso/mcp"))),
    "agent-upper-case-host": Case(file(agent(url="HTTPS://Agent.Example/mcp"))),
    "same-agent-two-scopes": Case(file(agent(), agent(property_ids=["sport"]))),
    "same-agent-two-countries": Case(file(agent(countries=["US"]), agent(countries=["CA"]))),
    "not-exclusive-false": Case(file(agent(1, exclusive=False), agent(2))),
    "exclusive-expired": Case(file(agent(1, exclusive=True, effective_until="2026-01-01T00:00:00Z"), agent(2)), "expired"),
    "exclusive-vs-expired": Case(file(agent(1, exclusive=True), agent(2, effective_until="2026-01-01T00:00:00Z")), "expired"),
    "exclusive-by-placement": Case(file(agent(1, exclusive=True, placement_ids=["top"]), agent(2)), "unknown-placement"),
    "exclusive-by-known-placement": Case(file(agent(1, exclusive=True, placement_ids=["top"]), agent(2), placements=PLACE)),
    "exclusive-tag-against-id": Case(file(tags("all", exclusive=True), agent(2)), "exclusive-conflict"),
    "both-exclusive": Case(file(agent(1, exclusive=True), agent(2, exclusive=True)), "exclusive-conflict"),
    "exclusive-against-two": Case(file(agent(1, exclusive=True), agent(2), agent(3)), "exclusive-conflict exclusive-conflict"),
    "exclusive-one-country-against-world": Case(file(agent(1, exclusive=True, countries=["US"]), agent(2)), "exclusive-conflict"),
    "placement-tag": Case(file(agent(placement_tags=["premium"]), placements=PLACE)),
    "unknown-placement-tag": Case(file(agent(placement_tags=["cheap"]), placements=PLACE), "unknown-placement-tag"),
    "empty-placements": Case(file(agent(placement_ids=[]), placements=PLACE), "empty-scope"),
    "signal-tags": Case(file(scoped("signal_tags", "signal_tags", ["interest"]), signals=SIGNALS)),
    "unknown-signal": Case(file(scoped("signal_ids", "signal_ids", ["cat_fans"]), signals=SIGNALS), "unknown-signal"),
    "unknown-signal-tag": Case(file(scoped("signal_tags", "signal_tags", ["cats"]), signals=SIGNALS), "unknown-signal-tag"),
    "catalog-only-formats": Case({"authorized_agents": [], "formats": [{"format_option_id": "x"}]}, info="no-agents"),
    "empty-catalogs": Case({"authorized_agents": [], "formats": [], "signals": []}, "nothing-declared"),
    "properties-empty-list": Case(file(scoped("inline_properties", "properties", [prop()]), properties=[]), "bad-property"),
    "ids-without-properties": Case(file(properties=DROP), "unknown-property"),
    "inline-one-broken": Case(file(scoped("inline_properties", "properties", [prop(), prop(identifiers=[])])), "bad-property"),
    "inline-domain-with-path": Case(file(scoped("inline_properties", "properties", [prop(identifiers=[{"type": "domain", "value": f"{SITE}/news"}])])), "bad-identifier"),
    "identifiers-missing": Case(file(properties=[prop(identifiers=DROP)]), "bad-property"),
    "property-is-text": Case(file(properties=[prop(), "sport"]), "bad-property"),
    "property-missing-two": Case(file(properties=[prop(name=DROP, property_type=DROP)]), "bad-property"),
    "identifier-without-value": Case(file(properties=[prop(identifiers=[{"type": "domain"}])]), "bad-identifier"),
    "unknown-identifier-type": Case(idents("website", SITE), "unknown-type"),
    "upper-case-domain": Case(idents("domain", "Contoso-News.example"), "bad-identifier"),
    "wildcard-subdomain": Case(idents("subdomain", f"*.{SITE}"), "bad-identifier"),
    "tag-with-space": Case(file(properties=[prop(tags=["home page"])]), "bad-id"),
    "upper-case-id": Case(file(agent(property_ids=["News"])), "unknown-property"),
    "agent-is-text": Case(file("https://agent.example"), "bad-agent"),
    "agent-not-a-web-address": Case(file(agent(url="ftp://agent.example")), "bad-agent-url"),
    "agent-url-fragment": Case(file(agent(url="https://agent.example/#mcp")), "agent-url-fragment"),
    "description-empty": Case(file(agent(authorized_for="")), "bad-description"),
    "description-500": Case(file(agent(authorized_for="x" * 500))),
    "description-501": Case(file(agent(authorized_for="x" * 501)), "bad-description"),
    "lower-case-country": Case(file(agent(countries=["us"])), "bad-country"),
    "no-countries": Case(file(agent(countries=[])), "bad-country"),
    "until-is-a-date": Case(file(agent(effective_until="2027-01-01")), "bad-date"),
    "until-without-zone": Case(file(agent(effective_until="2027-01-01T00:00:00")), "bad-date"),
    "zero-length-window": Case(file(agent(effective_from="2027-01-01T00:00:00Z", effective_until="2027-01-01T00:00:00Z")), "window-backwards", agents=["never active"]),
    "three-problems": Case(file(agent(url=DROP, authorized_for=DROP, property_ids=[])), "bad-agent-url bad-description empty-scope"),
    "selector-by-id-many": Case(others(selection_type="by_id", publisher_domains=["a.example"], property_ids=["x"]), "bad-selector"),
    "selector-by-tag-no-tags": Case(others(selection_type="by_tag", publisher_domain="a.example"), "bad-selector"),
    "selector-no-type": Case(others(publisher_domain="a.example"), "bad-selector"),
    "selector-url": Case(others(selection_type="all", publisher_domain="https://a.example"), "bad-selector"),
    "selector-empty-list": Case(others(selection_type="all", publisher_domains=[]), "bad-selector"),
    "revoked": Case(file(revoked_publisher_domains=[{"publisher_domain": "old.example", "revoked_at": "2026-12-01T00:00:00Z"}])),
    "revoked-still-listed": Case(others(selection_type="all", publisher_domain="old.example") | {"revoked_publisher_domains": [{"publisher_domain": "old.example", "revoked_at": "2026-12-01T00:00:00Z"}]}, "revoked-still-listed"),
    "revoked-without-date": Case(file(revoked_publisher_domains=[{"publisher_domain": "old.example"}]), "bad-revocation"),
    "contact-is-text": Case(file(contact="ops@contoso.example"), "bad-contact"),
    "byte-order-mark": Case("\ufeff" + json.dumps(file())),
    "empty-file": Case("", "not-json"),
    "json-text": Case('"hello"', "not-json"),
    "trailing-comma": Case('{"authorized_agents": [],}', "not-json"),
    "three-redirects": hop(*(f"https://{h}.{SITE}/a.json" for h in ("a", "b", "c"))),
    "four-redirects": hop(*(f"https://{h}.{SITE}/a.json" for h in ("a", "b", "c", "d")), expect="bad-redirect"),
    "redirect-to-http": hop(f"http://www.{SITE}/a.json", expect="bad-redirect"),
    "redirect-to-404": Case(None, status="missing", info="not-found", routes={URL: (301, f"https://www.{SITE}/x")}),
    "pointer-redirects": Case({"authoritative_location": CDN}, "pointer-redirects", routes={CDN: (302, CDN + ".v2"), CDN + ".v2": (200, "application/json", json.dumps(file()))}),
    "pointer-text-plain": to(expect="wrong-content-type", ctype="text/plain"),
    "pointer-broken-content": to(then=file(agent(property_ids=["weather"])), expect="unknown-property"),
    "pointer-and-agents": Case(file(authoritative_location=CDN), "pointer-wins", routes={CDN: (200, "application/json", json.dumps(file()))}),
    "bad-pointer-and-agents": Case(file(authoritative_location="files/adagents.json"), "bad-pointer"),
    "rate-limited": Case(None, "blocked", status="unreachable", routes={URL: (429, "text/plain", "")}),
    "gone": Case(None, status="missing", info="not-found", routes={URL: (410, "text/plain", "")}),
    "no-connection": Case(None, "fetch-failed", status="unreachable", routes={URL: None}),
}  # fmt: skip


def run(case: Case, web: Callable[..., Context]) -> None:
    routes = dict(case.routes)
    if case.body is not None:
        routes[URL] = (200, case.ctype, case.body if isinstance(case.body, str) else json.dumps(case.body))
    out = check_adagents(SITE, ctx=web(routes), now=NOW)
    found = sorted(f["code"] for f in out["findings"] if f["severity"] != "info")
    assert found == sorted(case.expect.split()), out["findings"]
    errors = any(f["severity"] == "error" for f in out["findings"])
    assert out["status"] == (case.status or ("invalid" if errors else "valid"))
    if case.info is not None:
        assert [f["code"] for f in out["findings"] if f["severity"] == "info"] == case.info.split()
    if case.agents is not None:
        assert [a["status"] for a in out["agents"]] == case.agents
    assert out["spec"] in out["assumptions"][0]


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str, web: Callable[..., Context]) -> None:
    run(FIRST[name], web)


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str, web: Callable[..., Context]) -> None:
    run(HELD_BACK[name], web)
