"""Survey-level checks: does a whole survey agree with the one before it?

Streets with no work on record between two surveys should, as a group, get worse. If their
middle score rises, the two surveys are on different scales (a new model, a new vendor, a
new method), and every street-by-street comparison between them is suspect until one is
scored again. A survey whose scores are identical to the previous one was copied, not driven.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass


@dataclass
class PairCheck:
    prev: str
    now: str
    label: str
    untouched: int
    median_change: float
    share_risen: float          # share of untouched streets that rose at all
    share_risen_past_noise: float
    identical: bool
    changes: list[float]

    @property
    def verdict(self) -> str:
        if self.identical:
            return "copied"
        if self.median_change > 0:
            return "different scale"
        return "consistent"


def untouched(segment: dict, start: int, end: int) -> bool:
    """No work on record from the earlier survey's year through the later one's."""
    return not any(w.get("year") and start <= w["year"] <= end for w in segment.get("work", []))


def compare(snapshot: dict, prev: str, now: str, rescored: bool = False, noise: float = 8.0,
            label: str | None = None) -> PairCheck:
    start, end = int(prev), int(now)
    changes, same, total = [], 0, 0
    for s in snapshot["segments"]:
        a = (s.get("rescored") or {}).get(prev) if rescored else s["scores"].get(prev)
        b = s["scores"].get(now)
        if a is None or b is None:
            continue
        total += 1
        same += a == b
        if untouched(s, start, end):
            changes.append(round(b - a, 2))
    n = len(changes)
    return PairCheck(
        prev, now, label or f"{prev} to {now}", n,
        statistics.median(changes) if n else 0.0,
        sum(c > 0 for c in changes) / n if n else 0.0,
        sum(c > noise for c in changes) / n if n else 0.0,
        total > 0 and same == total,
        changes,
    )


def history(snapshot: dict) -> list[PairCheck]:
    ids = [s["id"] for s in snapshot["surveys"]]
    return [compare(snapshot, a, b) for a, b in zip(ids, ids[1:])]
