"""Brookline's own treatment matrix: which repair a score buys, and its cost per square yard.

Read from the town's layer: every segment's Repair_Cat and unit cost follow from its final
2025 score by these bands (tests/test_plan.py checks all 1,077 rated segments). The edges are
strict: a score of exactly 65.0 is Minor Rehabilitation, as Naples Rd-06 is in the layer."""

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
EDGES = tuple(b.above for b in BANDS[:-1])  # 90, 80, 65, 45


def band(score: float) -> Band:
    for b in BANDS:
        if score > b.above:
            return b
    return BANDS[-1]


def cost(score: float, area_sy: float) -> float:
    return band(score).unit_cost * area_sy


def signed_cost_delta(survey_score: float, reference_score: float, area_sy: float) -> float:
    """What the plan should budget minus what a plan built on the survey budgets. Negative: the
    survey over-budgets the segment (savings). Positive: it under-budgets it (a shortfall)."""
    return cost(reference_score, area_sy) - cost(survey_score, area_sy)


def distance_to_band(score: float) -> float:
    """Points to the nearest treatment threshold. Small: a little scoring noise can move the
    segment across a cost cliff. Large: the dollars swing because the score itself moved."""
    return min(abs(score - edge) for edge in EDGES)
