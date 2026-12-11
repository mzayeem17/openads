"""Semantic diff of two ads.txt files: lines added, removed, changed; variables changed."""

from __future__ import annotations

from pydantic import BaseModel, Field

from adstxt_manager.models import AdsTxt


class Change(BaseModel):
    domain: str
    account_id: str
    before: str | None = None
    after: str | None = None
    line: int | None = None


class Diff(BaseModel):
    verdict: str
    changed: bool
    added: list[Change] = Field(default_factory=list)
    removed: list[Change] = Field(default_factory=list)
    relationship_changed: list[Change] = Field(default_factory=list)
    cert_changed: list[Change] = Field(default_factory=list)
    variables_added: list[str] = Field(default_factory=list)
    variables_removed: list[str] = Field(default_factory=list)


def _index(doc: AdsTxt) -> dict[tuple[str, str], tuple[set[str], set[str], int]]:
    out: dict[tuple[str, str], tuple[set[str], set[str], int]] = {}
    for r in doc.real_records:
        rels, certs, _line = out.setdefault(r.key, (set(), set(), r.line))
        rels.add(r.relationship)
        if r.cert_id:
            certs.add(r.cert_id.lower())
    return out


def diff(old: AdsTxt, new: AdsTxt) -> Diff:
    """What changed from `old` to `new`, ignoring order, case of domains, whitespace and comments."""
    a, b = _index(old), _index(new)
    d = Diff(verdict="", changed=False)
    for key in sorted(b.keys() - a.keys()):
        d.added.append(Change(domain=key[0], account_id=key[1], after="/".join(sorted(b[key][0])), line=b[key][2]))
    for key in sorted(a.keys() - b.keys()):
        d.removed.append(Change(domain=key[0], account_id=key[1], before="/".join(sorted(a[key][0])), line=a[key][2]))
    for key in sorted(a.keys() & b.keys()):
        if a[key][0] != b[key][0]:
            d.relationship_changed.append(
                Change(
                    domain=key[0],
                    account_id=key[1],
                    before="/".join(sorted(a[key][0])),
                    after="/".join(sorted(b[key][0])),
                    line=b[key][2],
                )
            )
        if a[key][1] != b[key][1]:
            d.cert_changed.append(
                Change(
                    domain=key[0],
                    account_id=key[1],
                    before=",".join(sorted(a[key][1])) or None,
                    after=",".join(sorted(b[key][1])) or None,
                    line=b[key][2],
                )
            )
    va = {f"{v.name}={v.value}" for v in old.variables}
    vb = {f"{v.name}={v.value}" for v in new.variables}
    d.variables_added, d.variables_removed = sorted(vb - va), sorted(va - vb)
    parts = [
        (len(d.added), "added"),
        (len(d.removed), "removed"),
        (len(d.relationship_changed), "relationship changed"),
        (len(d.cert_changed), "cert ID changed"),
        (len(d.variables_added) + len(d.variables_removed), "variable change(s)"),
    ]
    shown = [f"{n} {label}" for n, label in parts if n]
    d.changed = bool(shown)
    d.verdict = ("Changed: " + ", ".join(shown) + ".") if shown else "No change in authorised sellers or variables."
    return d
