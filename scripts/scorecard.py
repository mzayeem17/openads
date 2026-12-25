"""Work out each tool's accuracy score from pytest result files.

Each argument is NAME=results.xml, written by `pytest tests/test_cases.py --junitxml=results.xml`. Only the known-answer
tests count (test_first and test_held_back); every one is a separate case. The score is the share of right answers we
can be 95% sure of (the exact one-sided binomial bound), so 59 of 59 gives 95.0% and 20 of 20 only 86.1%.

The first set may be fixed against, so it cannot prove anything on its own: the held-back set decides.
Run: python scripts/scorecard.py vast-inspector=vast.xml
"""

import sys
from math import comb
from xml.etree import ElementTree


def lower_bound(right: int, total: int, sure: float = 0.95) -> float:
    """The lowest true accuracy that would still give `right` or more right answers 1 time in 20."""
    if right == 0:
        return 0.0
    low, high = 0.0, 1.0
    for _ in range(60):
        p = (low + high) / 2
        tail = sum(comb(total, k) * p**k * (1 - p) ** (total - k) for k in range(right, total + 1))
        low, high = (p, high) if tail < 1 - sure else (low, p)
    return low


def count(path: str, test: str) -> tuple[int, int]:
    right = total = 0
    for case in ElementTree.parse(path).iter("testcase"):
        if case.get("name", "").split("[")[0] == test and case.find("skipped") is None:
            total += 1
            right += case.find("failure") is None and case.find("error") is None
    return right, total


def main(args: list[str]) -> int:
    assert round(lower_bound(59, 59), 3) == 0.95 and round(lower_bound(92, 93), 2) == 0.95  # known values
    print("| Tool | First set | Held-back set | At least this accurate |\n| --- | --- | --- | --- |")
    below = 0
    for arg in args:
        name, path = arg.split("=", 1)
        first, held = count(path, "test_first"), count(path, "test_held_back")
        score = lower_bound(*held) if held[1] else 0.0
        below += score < 0.95
        print(f"| {name} | {first[0]} of {first[1]} | {held[0]} of {held[1]} | {score:.1%} |")
    return 1 if below else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
