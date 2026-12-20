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


# ---- one delta per segment, repeated IDs unpriced, boundary cliffs

DATES = [{"id": "2023", "date": "2023-06-15"}, {"id": "2025", "date": "2025-10-27"}]


def row(id, before, now, rescored=None, work=(), area=1000.0):
    return {"id": id, "name": id, "area_sy": area, "scores": {"2023": before, "2025": now},
            "rescored": {"2023": rescored}, "work": list(work), "utility": {}}


def test_exposure_counts_a_multi_check_segment_once():
    # Two scores for the 2023 photos disagree AND it rose with no work: two findings, one delta.
    v = checks.check(row("x", 80.0, 80.5, rescored=57.2), PREV, NOW)
    assert sorted(f.check for f in v.findings) == ["gain", "rescored"]
    aged = 57.2 - checks.Config().baseline_aging_per_year * v.elapsed_years
    assert v.signed_cost_delta == plan.signed_cost_delta(80.5, aged, 1000.0) == 93_000
    e = plan.exposure([v, checks.check(row("ok", 70, 66), PREV, NOW)])
    assert e == {checks.REVIEW_DATA_ANOMALY: {"segments": 1, "savings": 0.0, "shortfall": 93_000}}


def test_exposure_with_two_record_findings_uses_one_reference():
    work = [{"treatment": "Bonded Wearing Course", "year": 2024}]
    v = checks.check(row("x", 80.0, 75.0, rescored=40.0, work=work), PREV, NOW)
    assert sorted(f.check for f in v.findings) == ["rescored", "resurfaced_low"]
    assert plan.exposure([v])[checks.REVIEW_DATA_ANOMALY]["savings"] == plan.signed_cost_delta(75.0, 98.0, 1000.0)


def test_repeated_id_rows_are_priced_at_zero():
    gain = row("dup", 57.2, 80.5)
    snap = {"surveys": DATES, "segments": [gain, dict(gain), row("solo", 57.2, 80.5)]}
    vs = checks.run(snap)
    dups = [v for v in vs if v.id == "dup"]
    assert len(dups) == 2 and all(v.signed_cost_delta == 0 == v.dollars_at_stake for v in dups)
    # The rise is still an anomaly (anomaly beats ambiguity); only its dollars are withheld.
    assert all(v.status == checks.REVIEW_DATA_ANOMALY and v.proposed_score is None for v in dups)
    solo = next(v for v in vs if v.id == "solo")
    assert solo.signed_cost_delta > 0
    e = plan.exposure(vs)
    assert e == {checks.REVIEW_DATA_ANOMALY: {"segments": 3, "savings": 0.0, "shortfall": solo.signed_cost_delta}}


def test_rows_with_no_id_are_ambiguous_and_unpriced():
    snap = {"surveys": DATES, "segments": [row(None, 57.2, 80.5), row(None, 60, 58)]}
    for v in checks.run(snap):
        assert "no_id" in [f.check for f in v.findings] and "duplicate_id" not in [f.check for f in v.findings]
        assert v.dollars_at_stake == 0 and v.status in (checks.REVIEW_DATA_ANOMALY, checks.REVIEW_AMBIGUOUS_METADATA)


def test_brookline_has_no_repeated_ids_so_dup_pricing_changes_nothing(brookline):
    assert not any(f.check == "duplicate_id" for v in checks.run(brookline) for f in v.findings)


@pytest.mark.parametrize("survey,reference,margin,edge", [
    (66.31, 54.11, 2.0, 65),    # Hammond St-01: 1.3 over the 65 cutoff
    (66.31, 54.11, 1.0, None),  # outside a tighter margin
    (66.31, 66.0, 2.0, None),   # same band: no cliff, no dollars
    (81.0, 60.0, 2.0, None),    # crosses 80 and 65: the score really moved
    (64.5, 70.0, 2.0, 65),      # just under a cutoff, reference above it
    (65.0, 66.0, 2.0, 65),      # exactly on the edge (65 is Minor Rehab)
])
def test_cliff_edge(survey, reference, margin, edge):
    assert plan.cliff_edge(survey, reference, margin) == edge


def test_hammond_like_rise_is_a_boundary_cliff():
    near = checks.check(row("h", 57.19, 66.31, area=6100.1), PREV, NOW)
    assert [f.check for f in near.findings] == ["gain"]
    assert near.boundary_cliff and near.cliff_edge == 65 and near.dollars_at_stake > 300_000
    far = checks.check(row("f", 40.0, 75.0), PREV, NOW)
    assert far.flagged and not far.boundary_cliff and far.cliff_edge is None
    tight = checks.check(row("h", 57.19, 66.31), PREV, NOW, checks.Config(cliff_margin=1.0))
    assert not tight.boundary_cliff


def test_unpriced_flags_are_never_cliffs():
    v = checks.check(row("s", 66.31, 0.0), PREV, NOW)
    assert not v.boundary_cliff and v.cliff_edge is None
    unflagged = checks.check(row("u", 66.0, 65.5), PREV, NOW)
    assert not unflagged.flagged and not unflagged.boundary_cliff
