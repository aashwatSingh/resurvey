"""GIS placeholder scores (0, -1, -999, -9999) are a record that can't say, not a failed road."""

import math

import pytest

from resurvey import checks, network
from resurvey.checks import Survey

PREV, NOW = Survey("2023", 2023, "2023-06-15"), Survey("2025", 2025, "2025-10-27")
PAVED_AFTER = [{"treatment": "Mill & Overlay", "year": 2025, "after_survey": True}]


def seg(before, now, work=(), rescored=None, area=1000.0):
    return {"id": "x", "name": "Test St", "area_sy": area, "scores": {"2023": before, "2025": now},
            "rescored": {"2023": rescored}, "work": list(work), "utility": {}}


@pytest.mark.parametrize("x", [0, 0.0, -1, -1.0, -999, -9999])
def test_sentinel_values(x):
    assert checks.is_sentinel(x)
    assert not checks.valid_score(x)


@pytest.mark.parametrize("x", [0.1, 100.0, -5, 105, False, True, None, float("nan"), float("-inf"), "0"])
def test_not_sentinels(x):
    assert not checks.is_sentinel(x)


@pytest.mark.parametrize("before,now", [(60, 0.0), (0, 60), (60, -1), (-999, 60), (60, -9999)])
def test_sentinel_scores_are_ambiguous_and_unpriced(before, now):
    v = checks.check(seg(before, now), PREV, NOW)
    assert [f.check for f in v.findings] == ["sentinel_score"]
    assert v.status == checks.REVIEW_AMBIGUOUS_METADATA
    assert "unrated" in v.findings[0].detail and "under-construction" in v.findings[0].detail
    assert v.proposed_score is None
    assert v.signed_cost_delta == 0 and v.dollars_at_stake == 0
    assert not math.isnan(v.abs_cost_delta)


def test_a_zero_is_never_priced_as_major_rehab_or_carried():
    # Before: 0.0 passed as a score, landed in Major Rehabilitation ($160/sy) and could be carried.
    v = checks.check(seg(95, 0.0, work=PAVED_AFTER), PREV, NOW)
    assert v.status == checks.REVIEW_AMBIGUOUS_METADATA
    assert v.proposed_score is None and v.plan_score == 0.0
    assert v.dollars_at_stake == 0


def test_a_sentinel_second_scoring_falls_back_to_the_published_score():
    v = checks.check(seg(70, 66, rescored=0.0), PREV, NOW)
    assert v.before == 70 and v.before_source == "as published" and not v.flagged


def test_survey_baseline_leaves_sentinels_out_and_counts_them():
    snap = {"surveys": [{"id": "2023"}, {"id": "2025"}],
            "segments": [{"scores": {"2023": a, "2025": b}, "work": []}
                         for a, b in [(50, 47), (60, 0.0), (-999, 40), (70, 68), (-3, 40)]]}
    p = network.compare(snap, "2023", "2025")
    assert p.sentinel == 2 and p.invalid == 1 and p.untouched == 2
