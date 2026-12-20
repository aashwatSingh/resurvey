"""Brookline's own treatment matrix: which repair a score buys, and its cost per square yard.

Read from the town's layer: every segment's Repair_Cat and unit cost follow from its final
2025 score by these bands (tests/test_plan.py checks all 1,077 rated segments)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Band:
    name: str
    above: float     # a score strictly above this lands in the band
    unit_cost: int   # dollars per square yard


BANDS = (
    Band("Defer Maintenance", 90, 0),
    Band("Routine Maintenance", 80, 2),
    Band("Preventative Maintenance", 65, 45),
    Band("Minor Rehabilitation", 45, 95),
    Band("Major Rehabilitation", float("-inf"), 160),
)


def band(score: float) -> Band:
    for b in BANDS:
        if score > b.above:
            return b
    return BANDS[-1]


def cost(score: float, area_sy: float) -> float:
    return band(score).unit_cost * area_sy
