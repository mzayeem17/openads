"""Checks requests and fake responses against Google's own Ad Manager API definition.

``data/admanager_v1.json`` is the public discovery document cut down to the methods OpenAds
calls. Refresh it with ``uv run python tests/gam_contract.py`` and read the diff.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from functools import cache
from pathlib import Path
from typing import Any

import httpx

DATA = Path(__file__).parent / "data" / "admanager_v1.json"
SOAP = Path(__file__).parent / "data" / "forecast_v202608.json"
WSDL = "https://ads.google.com/apis/ads/publisher/v202608/ForecastService?wsdl"
URL = "https://admanager.googleapis.com/$discovery/rest?version=v1"
KEEP = ("type", "format", "enum", "readOnly", "$ref", "items", "additionalProperties")
METHODS = """
GET networks/N
GET networks/N/adUnits
GET networks/N/adUnits/N
GET networks/N/bidders
GET networks/N/changeEvents
GET networks/N/childPublishers
GET networks/N/companies
GET networks/N/companies/N
GET networks/N/creatives
GET networks/N/creatives/N
GET networks/N/customTargetingKeys
GET networks/N/customTargetingValues
GET networks/N/geoTargets
GET networks/N/lineItems
GET networks/N/lineItems/N
GET networks/N/lineItems/N/creatives
GET networks/N/operations/reports/runs/N
GET networks/N/mcmEarnings:fetch
GET networks/N/orders
GET networks/N/orders/N
GET networks/N/pricingRules
GET networks/N/pricingRules/N
GET networks/N/reports/N/results/N:fetchRows
GET networks/N/users
GET networks/N/users/N
GET networks/N/yieldGroups
GET networks/N/yieldGroups/N
PATCH networks/N/pricingRules/N
POST networks/N/companies
POST networks/N/creatives
POST networks/N/customTargetingKeys
POST networks/N/customTargetingValues:batchCreate
POST networks/N/lineItems/N/creatives
POST networks/N/lineItems:batchCreate
POST networks/N/lineItems:batchPause
POST networks/N/lineItems:batchResume
POST networks/N/lineItems:batchUpdate
POST networks/N/orders:batchCreate
POST networks/N/reports
POST networks/N/reports/N:run
""".strip().splitlines()


@cache
def api() -> dict[str, Any]:
    return dict(json.loads(DATA.read_text()))


def problems(schema: dict[str, Any], value: Any, at: str, sent: bool) -> list[str]:
    if "$ref" in schema:
        schema = api()["schemas"][schema["$ref"]]
    kind = schema.get("type")
    if kind == "array":
        if not isinstance(value, list):
            return [f"{at}: expected a list"]
        return [
            p for i, v in enumerate(value) for p in problems(schema["items"], v, f"{at}[{i}]", sent)
        ]
    if kind == "object":
        if not isinstance(value, dict):
            return [f"{at}: expected an object"]
        props = schema.get("properties")
        if props is None:  # a free-form map, such as an operation's response
            return []
        out = []
        for k, v in value.items():
            if k not in props:
                out.append(f"{at}.{k}: no such field")
            elif sent and props[k].get("readOnly") and k != "name":
                out.append(f"{at}.{k}: output only")
            else:
                out += problems(props[k], v, f"{at}.{k}", sent)
        return out
    if "enum" in schema and value not in schema["enum"]:
        return [f"{at}: {value!r} is not one of Google's values"]
    ok = {"string": str, "integer": int, "number": (int, float), "boolean": bool}
    if kind in ok and not isinstance(value, ok[kind]):
        return [f"{at}: expected {kind}, got {value!r}"]
    return []


PER_LINE = {"LINE_ITEM_NAME", "LINE_ITEM_ID", "ORDER_NAME", "ORDER_ID", "ADVERTISER_NAME", "ADVERTISER_ID",
            "RENDERED_CREATIVE_SIZE"}  # fmt: skip


def refused(report: dict[str, Any]) -> list[str]:
    """Metrics GAM answers with HTTP 400 next to these dimensions. The API definition does not say so;
    each pair was tried on a live test network on 2026-12-25."""
    dims = {
        *report["dimensions"],
        *(f["fieldFilter"]["field"]["dimension"] for f in report["filters"]),
    }
    no = set()
    if dims & PER_LINE or "YIELD_GROUP_BUYER_NAME" in dims:
        no |= {"AD_REQUESTS"}
    if dims & (PER_LINE | {"SITE"}):
        no |= {"YIELD_GROUP_CALLOUTS", "YIELD_GROUP_BIDS"}
    if "HOUR" in dims:
        no |= {
            "AD_REQUESTS",
            "REVENUE",
            "ACTIVE_VIEW_MEASURABLE_IMPRESSIONS",
            "ACTIVE_VIEW_VIEWABLE_IMPRESSIONS",
        }
    if "TRAFFIC_SOURCE_NAME" in dims:  # tried live on 2026-12-26
        no |= {"REVENUE", "AD_REQUESTS"}
    navigator = report["reportType"] == "ADS_TRAFFIC_NAVIGATOR"
    no |= {m for m in report["metrics"] if m.startswith("ATN_") != navigator}
    return [f"GAM refuses {m} by {sorted(dims)}" for m in report["metrics"] if m in no]


def check(request: httpx.Request, response: httpx.Response) -> httpx.Response:
    """Fail the test if a call or its fake answer does not fit the API definition."""
    if request.url.host != "admanager.googleapis.com":  # forecasts use the older SOAP API
        return response
    path = request.url.path.removeprefix("/v1/")
    key = f"{request.method} " + re.sub(r"(?<=/)(\d+|me)(?=[/:]|$)", "N", path)
    method = api()["methods"].get(key)
    assert method, f"Google has no method {key}"
    bad = [f"query {p}: no such parameter" for p in request.url.params if p not in method["params"]]
    if request.content:
        assert method["request"], f"{key} takes no body"
        ref = {"$ref": method["request"]}
        body = json.loads(request.content)
        bad += problems(ref, body, "request", sent=True)
        if response.status_code == 200 and "reportDefinition" in body:
            bad += refused(body["reportDefinition"])
    if response.status_code == 200:
        bad += problems({"$ref": method["response"]}, response.json(), "response", sent=False)
    assert not bad, f"{key} does not match Google's API:\n" + "\n".join(bad)
    return response


def soap_problems(node: ET.Element, kind: str, at: str) -> list[str]:
    """The older SOAP API also insists on the order of the fields."""
    spec = json.loads(SOAP.read_text())
    if kind in spec["enums"]:
        ok = node.text in spec["enums"][kind]
        return [] if ok else [f"{at}: {node.text!r} is not one of Google's values"]
    if kind not in spec["types"]:
        good = {"int": r"-?\d+", "long": r"-?\d+", "boolean": "true|false"}.get(kind, r"[\s\S]*")
        return [] if re.fullmatch(good, node.text or "") else [f"{at}: {node.text!r} is no {kind}"]
    fields = spec["types"][kind]
    names, out, last = [f[0] for f in fields], [], 0
    for child in node:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag not in names:
            out.append(f"{at}.{tag}: no such field")
            continue
        if names.index(tag) < last:
            out.append(f"{at}.{tag}: out of order")
        last = names.index(tag)
        out += soap_problems(child, fields[last][1], f"{at}.{tag}")
    return out


def check_soap(xml: str) -> None:
    call = ET.fromstring(xml)[-1][0]
    bad = soap_problems(call, call.tag.rsplit("}", 1)[-1], "request")
    assert not bad, "the forecast request does not match Google's API:\n" + "\n".join(bad)


def cut_down_soap(wsdl: str) -> dict[str, Any]:
    x = "{http://www.w3.org/2001/XMLSchema}"
    root = ET.fromstring(wsdl)
    enums = {
        t.get("name"): [e.get("value") for e in t.iter(f"{x}enumeration")]
        for t in root.iter(f"{x}simpleType")
    }
    calls = ("getAvailabilityForecast", "getAvailabilityForecastById")
    nodes = {t.get("name"): t for t in root.iter(f"{x}complexType") if t.get("name")}
    nodes |= {e.get("name"): e for e in root.iter(f"{x}element") if e.get("name") in calls}

    def fields(name: str) -> list[list[str]]:
        base = next(iter(nodes[name].iter(f"{x}extension")), None)
        own = [
            [str(e.get("name")), str(e.get("type")).rsplit(":", 1)[-1]]
            for e in nodes[name].iter(f"{x}element")
            if e.get("type")
        ]
        return (fields(str(base.get("base")).rsplit(":", 1)[-1]) if base is not None else []) + own

    types: dict[str, Any] = {}
    todo = list(calls)
    while todo:
        if (name := todo.pop()) in nodes and name not in types:
            types[name] = fields(name)
            todo += [t for _, t in types[name]]
    used = {t for f in types.values() for _, t in f}
    return {"types": types, "enums": {k: v for k, v in enums.items() if k in used}}


def cut_down(doc: dict[str, Any]) -> dict[str, Any]:
    methods: dict[str, Any] = {}

    def walk(node: dict[str, Any]) -> None:
        for m in node.get("methods", {}).values():
            path = re.sub(r"\{[^}]+\}", "N", m.get("flatPath", m["path"])).removeprefix("v1/")
            if (key := f"{m['httpMethod']} {path}") in METHODS:
                methods[key] = {
                    "params": sorted(m.get("parameters", {})),
                    "request": m.get("request", {}).get("$ref"),
                    "response": m["response"]["$ref"],
                }
        for child in node.get("resources", {}).values():
            walk(child)

    def slim(s: dict[str, Any]) -> dict[str, Any]:
        out = {k: s[k] for k in KEEP if k in s}
        if "items" in out:
            out["items"] = slim(out["items"])
        if "properties" in s:
            out["properties"] = {k: slim(v) for k, v in sorted(s["properties"].items())}
        return out

    walk(doc)
    if missing := set(METHODS) - set(methods):
        raise SystemExit(f"no longer in Google's API: {sorted(missing)}")
    schemas: dict[str, Any] = {}
    todo = [r for m in methods.values() for r in (m["request"], m["response"]) if r]
    while todo:
        if (name := todo.pop()) not in schemas:
            schemas[name] = slim(doc["schemas"][name])
            todo += re.findall(r'"\$ref": "([^"]+)"', json.dumps(schemas[name]))
    return {
        "revision": doc["revision"],
        "methods": dict(sorted(methods.items())),
        "schemas": dict(sorted(schemas.items())),
    }


if __name__ == "__main__":
    fresh = cut_down(httpx.get(URL, timeout=60).raise_for_status().json())
    DATA.write_text(json.dumps(fresh, indent=1) + "\n")
    SOAP.write_text(
        json.dumps(cut_down_soap(httpx.get(WSDL, timeout=60).text), separators=(",", ":")) + "\n"
    )
    print(f"revision {fresh['revision']}: {len(fresh['schemas'])} schemas")
