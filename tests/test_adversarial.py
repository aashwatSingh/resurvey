"""Bad inputs are flagged, never silently passed as consistent."""

import math

import pytest

from resurvey import checks
from resurvey.checks import Survey

PREV, NOW = Survey("2023", 2023, "2023-06-15"), Survey("2025", 2025, "2025-10-27")


def seg(before, now, id="x", area=1000.0, work=(), rescored=None):
    return {"id": id, "name": "Test St", "area_sy": area, "scores": {"2023": before, "2025": now},
            "rescored": {"2023": rescored}, "work": list(work), "utility": {}}


@pytest.mark.parametrize("before,now", [
    (float("nan"), 60), (60, float("nan")), (None, 60), (60, None),
    (-5, 60), (60, 100.5), (105, 60), (150, 60), (60, -0.01),
    (float("inf"), 60), (60, float("-inf")), (True, 60), (60, False),
])
def test_missing_nan_or_out_of_range_scores_are_anomalies(before, now):
    # Not a sentinel: -5, 105, inf and booleans (False == 0, but it is not a score) stay anomalies.
    v = checks.check(seg(before, now), PREV, NOW)
    assert [f.check for f in v.findings] == ["invalid_score"]
    assert v.status == checks.REVIEW_DATA_ANOMALY
    assert v.proposed_score is None
    assert not math.isnan(v.abs_cost_delta) and v.abs_cost_delta == 0


@pytest.mark.parametrize("before,now", [(0.1, 50), (50, 100.0), (100.0, 0.1)])
def test_range_edges_are_valid(before, now):
    v = checks.check(seg(before, now), PREV, NOW)
    assert {"invalid_score", "sentinel_score"}.isdisjoint(f.check for f in v.findings)


@pytest.mark.parametrize("bad", [float("nan"), -5, 140])
def test_an_unusable_second_scoring_falls_back_to_the_published_score(bad):
    v = checks.check(seg(70, 66, rescored=bad), PREV, NOW)
    assert v.before == 70 and v.before_source == "as published"
    assert not v.flagged


@pytest.mark.parametrize("area", [None, 0, 0.0, -10, float("nan")])
def test_missing_area_is_ambiguous_and_priced_at_zero(area):
    v = checks.check(seg(40, 38, area=area,
                         work=[{"treatment": "Mill & Overlay", "year": 2025, "after_survey": True}]), PREV, NOW)
    assert "no_area" in [f.check for f in v.findings]
    assert v.status == checks.REVIEW_AMBIGUOUS_METADATA
    assert v.abs_cost_delta == 0 and v.signed_cost_delta == 0


def test_duplicate_segment_ids_are_ambiguous():
    snap = {"surveys": [{"id": "2023", "date": "2023-06-15"}, {"id": "2025", "date": "2025-10-27"}],
            "segments": [seg(70, 66, id="dup"), seg(72, 69, id="dup"), seg(70, 66, id="solo")]}
    verdicts = checks.run(snap)
    assert len(verdicts) == 3
    by = [(v.id, v.status) for v in verdicts]
    assert by.count(("dup", checks.REVIEW_AMBIGUOUS_METADATA)) == 2
    assert ("solo", None) in by


def test_run_skips_unrated_but_keeps_nan_for_review():
    snap = {"surveys": [{"id": "2023"}, {"id": "2025"}],
            "segments": [seg(None, 60, id="unrated"), seg(float("nan"), 60, id="nan")]}
    verdicts = checks.run(snap)
    assert [v.id for v in verdicts] == ["nan"]
    assert verdicts[0].status == checks.REVIEW_DATA_ANOMALY


def test_multi_treatment_string_takes_the_strongest_treatment():
    v = checks.check(seg(40, 38, work=[{"treatment": "Crack Seal; Mill & Overlay", "year": 2025,
                                        "after_survey": True}]), PREV, NOW)
    assert v.status == checks.AUTO_CARRY and v.proposed_score == 100


def test_planned_work_is_not_done_work():
    v = checks.check(seg(40, 38, work=[{"treatment": "Proposed Mill & Overlay", "year": 2026}]), PREV, NOW)
    assert v.proposed_score is None
    assert v.status == checks.REVIEW_AMBIGUOUS_METADATA
