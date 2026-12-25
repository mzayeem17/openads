"""Map partner rows to ad-server entities: exact ID, an ID inside a longer string, then fuzzy "
"name."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

FUZZY_MIN = 0.8
TIE = 0.03

_STOP = {
    "the",
    "a",
    "an",
    "and",
    "of",
    "for",
    "line",
    "item",
    "li",
    "deal",
    "tag",
    "campaign",
    "io",
}


@dataclass(frozen=True)
class Target:
    """Something on the ad server a partner row can map to."""

    id: str
    name: str
    type: str = ""
    group: str = ""  # partner / advertiser, for the billing view


@dataclass(frozen=True)
class Match:
    target: Target
    method: str  # "id" | "id_in_text" | "name" | "fuzzy_name"
    confidence: float

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.target.id,
            "name": self.target.name,
            "method": self.method,
            "confidence": round(self.confidence, 2),
        }


def norm_name(s: str) -> str:
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    words = [w for w in s.split() if w not in _STOP]
    return " ".join(words)


def same_numbers(a: str, b: str) -> bool:
    """Flight 1 and Flight 2, or Q3 and Q4, are different items however alike the names are."""
    da, db = ({w for w in norm_name(x).split() if any(ch.isdigit() for ch in w)} for x in (a, b))
    return da <= db or db <= da


def _similarity(a: str, b: str) -> float:
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = set(na.split()), set(nb.split())
    if not same_numbers(a, b):
        return 0.0
    # token-set score: how much of the shorter name the longer one covers, blended with order
    overlap = len(ta & tb) / min(len(ta), len(tb))
    seq = SequenceMatcher(None, na, nb).ratio()
    return max(seq, 0.6 * overlap + 0.4 * seq)


class Matcher:
    def __init__(self, targets: list[Target]) -> None:
        self.targets = targets
        self.by_id = {t.id.lower(): t for t in targets}
        self._cache: dict[tuple[str | None, str | None], Match | None] = {}

    def match(self, entity_id: str | None, name: str | None) -> Match | None:
        key = (entity_id, name)
        if key not in self._cache:
            self._cache[key] = self._match(entity_id, name)
        return self._cache[key]

    def _match(self, entity_id: str | None, name: str | None) -> Match | None:
        if entity_id:
            t = self.by_id.get(entity_id.strip().lower())
            if t:
                return Match(t, "id", 1.0)
        for text in (entity_id, name):
            if not text:
                continue
            for tid, t in self.by_id.items():
                if len(tid) >= 4 and re.search(
                    rf"(?<![a-z0-9]){re.escape(tid)}(?![a-z0-9])", text.lower()
                ):
                    return Match(t, "id_in_text", 0.95)
        if not name:
            return None
        scored = sorted(((_similarity(name, t.name), t) for t in self.targets), key=lambda x: -x[0])
        if not scored or scored[0][0] < FUZZY_MIN:
            return None
        best, target = scored[0]
        # Two items fit about as well: a guess would book one item's numbers on the other.
        rivals = [t for s, t in scored[1:] if t.type == target.type and best - s < TIE]
        if rivals:
            return None
        return Match(target, "name" if best == 1.0 else "fuzzy_name", best)
