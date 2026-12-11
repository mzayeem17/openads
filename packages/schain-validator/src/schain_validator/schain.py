"""Parse a SupplyChain object from a bid request, a bare JSON object, a URL or a serialized `schain=` value,
and check its structure against the IAB SupplyChain object spec (ver 1.0)."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote, unquote

from adstxt_manager.domains import hostname, is_domain

from schain_validator.models import Finding, Node, SupplyChain

SPEC_VERSION = "1.0"
SID_MAX = 64
NODE_FIELDS = ("asi", "sid", "hp", "rid", "name", "domain", "ext")
CHAIN_FIELDS = ("ver", "complete", "nodes", "ext")
LONG_PATH = 4
PARAM = "schain"

# Where a SupplyChain lives in a bid request, newest location first.
LOCATIONS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("source", "schain"), "OpenRTB 2.6 / 3.0"),
    (("source", "ext", "schain"), "OpenRTB 2.5"),
    (("ext", "schain"), "OpenRTB 2.4 or earlier"),
)

_PARAM = re.compile(r"(?:^|[?&;#])" + PARAM + r"=([^&#;]*)", re.I)
_ENC_COMMA = re.compile(r"%2c", re.I)
_ENC_BANG = re.compile(r"%21", re.I)


def _f(severity: str, code: str, message: str, **kw: Any) -> Finding:
    return Finding(severity=severity, code=code, message=message, **kw)


# --- parsing ---------------------------------------------------------------------------------------


def parse_schain(source: str | dict[str, Any]) -> SupplyChain:
    """Parse a chain from whatever the user has: a bid request (JSON text or dict), a bare schain object,
    a `{"schain": ...}` wrapper, an ad tag / request URL with `schain=`, or the serialized value itself.

    Never raises: problems come back as findings, and `nodes` is empty when nothing could be read.
    """
    if isinstance(source, dict):
        chain = _from_json(source)
    else:
        text = source.strip().lstrip("﻿")
        if not text:
            chain = SupplyChain(findings=[_f("error", "no-schain", "Nothing to parse: the input is empty.")])
        elif text[0] in "{[":
            chain = _from_json_text(text)
        elif _PARAM.search(text):
            chain = parse_serialized(_PARAM.search(text).group(1), found_at=f"{PARAM}= URL parameter")  # type: ignore[union-attr]
        elif "://" in text or text.startswith("?") or ("=" in text and "!" not in text):
            chain = SupplyChain(
                found_at="URL",
                findings=[
                    _f(
                        "error",
                        "no-schain",
                        f"The URL has no {PARAM}= parameter, so the buyer gets no supply chain.",
                        fix=f"Add {PARAM}=<ver>,<complete>!<asi>,<sid>,<hp> to the request.",
                    )
                ],
            )
        else:
            chain = parse_serialized(text, found_at="serialized string")
    chain.findings.extend(check_structure(chain))
    return chain


def _from_json_text(text: str) -> SupplyChain:
    try:
        data = json.loads(text)
    except ValueError as exc:
        return SupplyChain(findings=[_f("error", "not-json", f"The input looks like JSON but does not parse: {exc}")])
    if not isinstance(data, dict):
        return SupplyChain(
            findings=[_f("error", "no-schain", "Expected a JSON object (a bid request or a schain), got a list.")]
        )
    return _from_json(data)


def _dig(data: Any, path: tuple[str, ...]) -> Any:
    for key in path:
        if not isinstance(data, dict) or key not in data:
            return None
        data = data[key]
    return data


def _from_json(data: dict[str, Any]) -> SupplyChain:
    findings: list[Finding] = []
    request = data
    wrapped = _dig(data, ("openrtb", "request"))  # OpenRTB 3.0 envelope
    if isinstance(wrapped, dict):
        request = wrapped

    found = [(path, label, _dig(request, path)) for path, label in LOCATIONS]
    found = [x for x in found if isinstance(x[2], dict)]
    if found:
        path, label, raw = found[0]
        found_at = ".".join(path)
        if path != LOCATIONS[0][0]:
            findings.append(
                _f(
                    "info",
                    "legacy-location",
                    f"The chain is at {found_at}, the {label} location. OpenRTB 2.6 and later read source.schain.",
                    where=found_at,
                )
            )
        for other_path, _, other in found[1:]:
            if other != raw:
                findings.append(
                    _f(
                        "warning",
                        "conflicting-schain",
                        f"The request also has a different chain at {'.'.join(other_path)}. Buyers may read "
                        "either one.",
                        where=".".join(other_path),
                        fix="Send one chain, or make both locations identical.",
                    )
                )
    elif isinstance(request.get("schain"), dict):
        raw, found_at = request["schain"], "schain"
    elif any(k in request for k in ("nodes", "ver", "complete", "config")):
        raw, found_at = request, "schain object"
    else:
        looks_like_request = any(k in request for k in ("imp", "site", "app", "source", "id"))
        return SupplyChain(
            found_at="bid request" if looks_like_request else "",
            findings=[
                _f(
                    "error",
                    "no-schain",
                    "No SupplyChain object found. Looked at source.schain, source.ext.schain and ext.schain."
                    if looks_like_request
                    else "No SupplyChain object found in the JSON.",
                    fix="Send source.schain with ver, complete and nodes.",
                )
            ],
            **_context(request),
        )
    # Prebid's wrapper: {"validation": "strict", "config": {...}}
    if isinstance(raw.get("config"), dict) and "nodes" not in raw:
        raw, found_at = raw["config"], f"{found_at}.config"

    nodes: list[Node] = []
    raw_nodes = raw.get("nodes")
    if isinstance(raw_nodes, list):
        for i, n in enumerate(raw_nodes, 1):
            if not isinstance(n, dict):
                findings.append(_f("error", "bad-node", f"Node {i} is not an object.", node=i, where=f"nodes[{i - 1}]"))
                continue
            known = {k: n.get(k) for k in NODE_FIELDS}
            nodes.append(Node(**known, extra={k: v for k, v in n.items() if k not in NODE_FIELDS}))
    elif raw_nodes is not None:
        findings.append(_f("error", "no-nodes", "`nodes` must be an array of SupplyChainNode objects.", where="nodes"))
    return SupplyChain(
        ver=raw.get("ver"),
        complete=raw.get("complete"),
        nodes=nodes,
        ext=raw.get("ext"),
        extra={k: v for k, v in raw.items() if k not in CHAIN_FIELDS},
        found_at=found_at,
        findings=findings,
        **(_context(request) if request is not raw else {}),
    )


def _context(request: dict[str, Any]) -> dict[str, str | None]:
    """Who the publisher is, as far as the bid request says."""

    def text(*path: str) -> str | None:
        v = _dig(request, path)
        return str(v).strip() if isinstance(v, str | int) and not isinstance(v, bool) and str(v).strip() else None

    site = text("site", "domain") or (hostname(text("site", "page") or "") or None)
    return {
        "site_domain": site.lower() if site else None,
        "app_bundle": text("app", "bundle"),
        "app_store_url": text("app", "storeurl"),
        "publisher_id": text("site", "publisher", "id") or text("app", "publisher", "id"),
    }


def _num(value: str | None) -> Any:
    """'1' → 1, so a serialized chain validates the same way as a JSON one."""
    if value is not None and re.fullmatch(r"-?\d+", value):
        return int(value)
    return value


def parse_serialized(raw: str, *, found_at: str = "serialized string") -> SupplyChain:
    """`{ver},{complete}!{asi},{sid},{hp},{rid},{name},{domain}[,{ext}]!…` with URL-encoded values."""
    findings: list[Finding] = []
    raw = raw.strip()
    if "," not in raw and _ENC_COMMA.search(raw):
        findings.append(
            _f(
                "info",
                "encoded-separators",
                "The separators are percent-encoded (%2C, %21). The spec says the commas that separate "
                "properties should not be encoded; some parsers will read this as one field.",
                fix="Encode each value, then join the values with literal , and !",
            )
        )
        raw = unquote(raw)
    elif "!" not in raw and _ENC_BANG.search(raw):
        raw = _ENC_BANG.sub("!", raw)
    if not raw:
        return SupplyChain(
            found_at=found_at, findings=[_f("error", "no-schain", f"The {PARAM}= parameter is empty."), *findings]
        )

    head, *parts = raw.split("!")
    props = [unquote(p).strip() for p in head.split(",")]
    if len(props) != 2:
        findings.append(
            _f(
                "error",
                "bad-serialization",
                f"The value must start with `ver,complete` then `!`. Got {head!r}.",
                fix="Example: 1.0,1!exchange.example,1234,1",
            )
        )
    ver = props[0] or None if props else None
    complete = _num(props[1] or None) if len(props) > 1 else None

    nodes: list[Node] = []
    for i, part in enumerate(parts, 1):
        if not part.strip():
            findings.append(_f("warning", "empty-node", f"Node {i} is empty (a stray `!`).", node=i))
            continue
        fields = part.split(",")
        if len(fields) > len(NODE_FIELDS):  # ext is exchange specific and may hold commas
            fields = [*fields[:6], ",".join(fields[6:])]
        vals: list[str | None] = [unquote(x).strip() or None for x in fields]
        vals += [None] * (len(NODE_FIELDS) - len(vals))
        nodes.append(
            Node(asi=vals[0], sid=vals[1], hp=_num(vals[2]), rid=vals[3], name=vals[4], domain=vals[5], ext=vals[6])
        )
    return SupplyChain(ver=ver, complete=complete, nodes=nodes, found_at=found_at, findings=findings)


def serialize(chain: SupplyChain) -> str:
    """The chain as a `schain=` URL parameter value, in the form the spec's examples use."""

    def enc(v: Any) -> str:
        return "" if v is None else quote(str(v), safe="")

    out = [f"{enc(chain.ver)},{enc(chain.complete)}"]
    for n in chain.nodes:
        fields = [enc(n.asi), enc(n.sid), enc(n.hp), enc(n.rid), enc(n.name), enc(n.domain)]
        if isinstance(n.ext, str) and n.ext:
            fields.append(enc(n.ext))
        out.append(",".join(fields))
    return "!".join(out)


# --- structure -------------------------------------------------------------------------------------


def check_structure(chain: SupplyChain) -> list[Finding]:
    """Field-level rules from the SupplyChain object spec. Lookups against sellers.json come later."""
    if any(f.code in ("no-schain", "not-json") for f in chain.findings):
        return []
    out: list[Finding] = []
    from_param = chain.found_at in (f"{PARAM}= URL parameter", "serialized string")

    if chain.ver is None:
        out.append(_f("error", "missing-ver", "`ver` is required.", where="ver", fix='Set "ver": "1.0".'))
    elif str(chain.ver).strip() != SPEC_VERSION:
        out.append(
            _f(
                "error",
                "bad-ver",
                f'`ver` is {chain.ver!r}; the only published version is "{SPEC_VERSION}".',
                where="ver",
                fix='Set "ver": "1.0".',
            )
        )
    elif not isinstance(chain.ver, str):
        out.append(
            _f(
                "warning",
                "ver-not-string",
                f'`ver` is the number {chain.ver!r}; it must be the string "1.0".',
                where="ver",
            )
        )

    if chain.complete is None:
        out.append(
            _f(
                "error",
                "missing-complete",
                "`complete` is required (1 = the chain goes back to the owner, 0 = it does not).",
                where="complete",
            )
        )
    elif isinstance(chain.complete, bool) or (isinstance(chain.complete, str) and chain.complete.strip() in ("0", "1")):
        out.append(
            _f(
                "warning",
                "complete-not-integer",
                f"`complete` is {chain.complete!r}; it must be the integer 0 or 1.",
                where="complete",
            )
        )
    elif chain.complete not in (0, 1) or isinstance(chain.complete, float):
        out.append(
            _f("error", "bad-complete", f"`complete` is {chain.complete!r}; it must be 0 or 1.", where="complete")
        )

    if not chain.nodes:
        if not any(f.code in ("no-nodes", "bad-node") for f in chain.findings):
            out.append(
                _f(
                    "error",
                    "no-nodes",
                    "`nodes` is required and must hold at least one node: every system in the path adds itself.",
                    where="nodes",
                )
            )
        return out
    if not from_param and chain.ext is not None and not isinstance(chain.ext, dict):
        out.append(_f("warning", "bad-type", "`ext` must be an object.", where="ext"))
    for key in chain.extra:
        out.append(
            _f("info", "unknown-field", f"`{key}` is not a SupplyChain field. Custom data belongs in `ext`.", where=key)
        )

    seen: dict[str, int] = {}
    prev: tuple[str, str] | None = None
    for i, n in enumerate(chain.nodes, 1):
        out.extend(_check_node(i, n, from_param))
        pair = (n.system, n.seller_id)
        if n.system and prev == pair:
            out.append(
                _f(
                    "warning",
                    "duplicate-node",
                    f"Node {i} repeats node {i - 1} ({n.system}, {n.seller_id}). A system adds itself once.",
                    node=i,
                    fix="Remove the repeated node.",
                )
            )
        elif n.system and n.system in seen and seen[n.system] != i - 1:
            out.append(
                _f(
                    "warning",
                    "loop",
                    f"{n.system} appears at node {seen[n.system]} and again at node {i}: the inventory went "
                    "through the same system twice.",
                    node=i,
                    assumption=True,
                )
            )
        if n.system:
            seen[n.system] = i
        prev = pair

    if len(chain.nodes) >= LONG_PATH:
        out.append(
            _f(
                "info",
                "long-path",
                f"{len(chain.nodes)} hops between the publisher and the buyer. Each hop usually takes a fee, and "
                "many buyers prefer the shortest path.",
                assumption=True,
            )
        )
    last = chain.nodes[-1]
    if chain.publisher_id and last.seller_id and chain.publisher_id != last.seller_id:
        out.append(
            _f(
                "warning",
                "publisher-id-mismatch",
                f"publisher.id is {chain.publisher_id!r} but the last node's sid is {last.seller_id!r}. The spec "
                "says sid is the same value as publisher.id in the request the last system sends.",
                node=len(chain.nodes),
                where="publisher.id",
            )
        )
    return out


def _check_node(i: int, n: Node, from_param: bool) -> list[Finding]:
    out: list[Finding] = []
    at = f"nodes[{i - 1}]"

    if n.asi in (None, ""):
        out.append(
            _f(
                "error",
                "missing-asi",
                f"Node {i} has no `asi` (the advertising system's domain).",
                node=i,
                where=f"{at}.asi",
            )
        )
    elif not isinstance(n.asi, str):
        out.append(
            _f(
                "error",
                "asi-not-domain",
                f"Node {i}: `asi` must be a domain string, got {n.asi!r}.",
                node=i,
                where=f"{at}.asi",
            )
        )
    else:
        asi = n.asi.strip()
        if "://" in asi or "/" in asi or not is_domain(asi):
            host = hostname(asi)
            out.append(
                _f(
                    "error",
                    "asi-not-domain",
                    f"Node {i}: `asi` is {asi!r}. It must be the system's bare domain, the same value used in "
                    "ads.txt, with no scheme or path.",
                    node=i,
                    where=f"{at}.asi",
                    fix=f"Use {host!r}." if host and is_domain(host) and host != asi.lower() else None,
                )
            )

    if n.sid in (None, ""):
        out.append(
            _f(
                "error",
                "missing-sid",
                f"Node {i} has no `sid` (the seller's account ID in {n.system or 'the system'}).",
                node=i,
                where=f"{at}.sid",
            )
        )
    else:
        if not isinstance(n.sid, str):
            out.append(
                _f(
                    "warning",
                    "sid-not-string",
                    f"Node {i}: `sid` is {n.sid!r}; it must be a string.",
                    node=i,
                    where=f"{at}.sid",
                    fix=f'Send "{n.sid}".',
                )
            )
        if len(str(n.sid)) > SID_MAX:
            out.append(
                _f(
                    "error",
                    "sid-too-long",
                    f"Node {i}: `sid` is {len(str(n.sid))} characters; the limit is {SID_MAX}.",
                    node=i,
                    where=f"{at}.sid",
                )
            )

    if n.hp is None:
        out.append(
            _f(
                "error",
                "missing-hp",
                f"Node {i} has no `hp`. It is required and should be 1.",
                node=i,
                where=f"{at}.hp",
                fix='Set "hp": 1.',
            )
        )
    elif isinstance(n.hp, bool) or (isinstance(n.hp, str) and n.hp.strip() in ("0", "1")):
        out.append(
            _f(
                "warning",
                "hp-not-integer",
                f"Node {i}: `hp` is {n.hp!r}; it must be the integer 1.",
                node=i,
                where=f"{at}.hp",
            )
        )
    elif n.hp == 0 and not isinstance(n.hp, float):
        out.append(
            _f(
                "warning",
                "hp-not-1",
                f"Node {i}: hp=0 means {n.system or 'this system'} is not in the flow of payment. In version 1.0 "
                "every node should have hp=1; systems that do not handle payment are left out of the chain.",
                node=i,
                where=f"{at}.hp",
            )
        )
    elif n.hp != 1 or isinstance(n.hp, float):
        out.append(_f("error", "bad-hp", f"Node {i}: `hp` is {n.hp!r}; it must be 1.", node=i, where=f"{at}.hp"))

    for field in ("rid", "name", "domain"):
        v = getattr(n, field)
        if v is not None and not isinstance(v, str):
            out.append(
                _f(
                    "warning",
                    "bad-type",
                    f"Node {i}: `{field}` must be a string, got {v!r}.",
                    node=i,
                    where=f"{at}.{field}",
                )
            )
    if isinstance(n.domain, str) and n.domain.strip() and not is_domain(n.domain):
        out.append(
            _f(
                "warning",
                "node-domain-not-domain",
                f"Node {i}: `domain` is {n.domain!r}; it must be a bare business domain.",
                node=i,
                where=f"{at}.domain",
            )
        )
    if not from_param and n.ext is not None and not isinstance(n.ext, dict):
        out.append(_f("warning", "bad-type", f"Node {i}: `ext` must be an object.", node=i, where=f"{at}.ext"))
    for key in n.extra:
        out.append(
            _f(
                "info",
                "unknown-field",
                f"Node {i}: `{key}` is not a SupplyChainNode field. Custom data belongs in `ext`.",
                node=i,
                where=f"{at}.{key}",
            )
        )
    return out
