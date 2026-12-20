"""Signed plan dollars and how close a score sits to a treatment cliff."""

import pytest

from resurvey import checks, plan
from resurvey.checks import Survey

PREV, NOW = Survey("2023", 2023, "2023-06-15"), Survey("2025", 2025, "2025-10-27")


@pytest.mark.parametrize("score,band", [
    (90.0, "Routine Maintenance"), (90.000001, "Defer Maintenance"),
    (80.0, "Preventative Maintenance"), (80.000001, "Routine Maintenance"),
    (65.0, "Minor Rehabilitation"), (65.000001, "Preventative Maintenance"),
    (45.0, "Major Rehabilitation"), (45.000001, "Minor Rehabilitation"),
    (100.0, "Defer Maintenance"), (0.0, "Major Rehabilitation"),
])
def test_exact_band_boundaries_are_strictly_above(score, band):
    assert plan.band(score).name == band


def test_signed_cost_delta():
    # The survey says 38 (major rehab, $160/SY); the record says a new surface (defer, $0).
    # A plan built on the survey over-budgets: negative = savings.
    assert plan.signed_cost_delta(38, 100, 1000) == -160_000
    # The survey says 95 (defer); the reference says 60 (minor rehab, $95/SY): a shortfall.
    assert plan.signed_cost_delta(95, 60, 1000) == 95_000
    assert plan.signed_cost_delta(70, 70, 1000) == 0


@pytest.mark.parametrize("score,distance", [
    (66, 1), (65.0, 0), (72.5, 7.5), (100, 10), (0, 45), (85, 5), (44.5, 0.5),
])
def test_distance_to_band(score, distance):
    assert plan.distance_to_band(score) == pytest.approx(distance)


def seg(before, now, work=(), area=1000.0):
    return {"id": "x", "name": "Test St", "area_sy": area, "scores": {"2023": before, "2025": now},
            "rescored": {}, "work": list(work), "utility": {}}


def test_verdict_carries_signed_and_absolute_deltas():
    v = checks.check(seg(40, 38, [{"treatment": "Mill & Overlay", "year": 2025, "after_survey": True}]), PREV, NOW)
    assert v.signed_cost_delta == -160_000
    assert v.abs_cost_delta == 160_000
    assert v.dollars_at_stake == v.abs_cost_delta


def test_rise_with_no_work_prices_a_shortfall_or_savings_by_sign():
    # Surveyed 80.5 (routine, $2/SY) but the aged expectation is about 54 (minor rehab, $95/SY):
    # if the rise is a scoring artifact, the survey-based plan is short.
    v = checks.check(seg(57.2, 80.5), PREV, NOW)
    assert v.signed_cost_delta > 0
    assert v.abs_cost_delta == abs(v.signed_cost_delta)


def test_boundary_cliff_is_visible():
    near = checks.check(seg(57.2, 65.5), PREV, NOW)
    far = checks.check(seg(40.0, 75.0), PREV, NOW)
    assert near.distance_to_band == pytest.approx(0.5)
    assert far.distance_to_band == pytest.approx(5.0)
