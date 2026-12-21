"""Every flagged segment lands in exactly one decision bucket, and only AUTO_CARRY moves a score."""

import pytest

from resurvey import checks
from resurvey.checks import Survey

PREV, NOW = Survey("2023", 2023, "2023-06-15"), Survey("2025", 2025, "2025-10-27")


def seg(before, now, work=(), rescored=None, area=1000.0, **extra):
    s = {"id": "x", "name": "Test St", "area_sy": area, "scores": {"2023": before, "2025": now},
         "rescored": {"2023": rescored}, "work": list(work), "utility": {}}
    s.update(extra)
    return s


def test_bucket_names():
    assert (checks.AUTO_CARRY, checks.REVIEW_DATA_ANOMALY, checks.REVIEW_AMBIGUOUS_METADATA) == (
        "AUTO_CARRY", "REVIEW_DATA_ANOMALY", "REVIEW_AMBIGUOUS_METADATA")


def test_dated_post_survey_paving_is_auto_carried():
    v = checks.check(seg(40, 38, [{"treatment": "Mill & Overlay", "year": 2025, "after_survey": True}]), PREV, NOW)
    assert v.status == checks.AUTO_CARRY
    assert v.proposed_score == 100 and v.plan_score == 100


def test_paving_in_a_later_year_than_the_survey_is_auto_carried():
    v = checks.check(seg(40, 38, [{"treatment": "Mill & Overlay", "year": 2026}]), PREV, NOW)
    assert v.status == checks.AUTO_CARRY and v.proposed_score == 100


def test_same_year_paving_with_no_order_is_never_overwritten():
    v = checks.check(seg(40, 38, [{"treatment": "Bonded Wearing Course", "year": 2025}]), PREV, NOW)
    assert v.status == checks.REVIEW_AMBIGUOUS_METADATA
    assert v.proposed_score is None
    assert v.plan_score == 38
    assert all(f.proposed is None for f in v.findings)


def test_paving_before_the_survey_that_the_survey_scored_low_is_not_overwritten():
    # 2024 work, scored 85 in late 2025: the survey saw the new surface. Its score stands.
    v = checks.check(seg(50, 85, [{"treatment": "Bonded Wearing Course", "year": 2024}]), PREV, NOW)
    assert v.status == checks.REVIEW_DATA_ANOMALY
    assert v.proposed_score is None and v.plan_score == 85


def test_only_auto_carry_findings_may_propose_a_score():
    with pytest.raises(ValueError):
        checks.Finding("gain", "t", "d", proposed=90.0, status=checks.REVIEW_DATA_ANOMALY)
    with pytest.raises(ValueError):
        checks.Finding("x", "t", "d", proposed=90.0, status=checks.REVIEW_AMBIGUOUS_METADATA)
    assert checks.Finding("resurfaced", "t", "d", proposed=100.0).status == checks.AUTO_CARRY
    assert checks.Finding("gain", "t", "d").status == checks.REVIEW_DATA_ANOMALY


def test_post_survey_paving_supersedes_a_disagreement_about_the_old_baseline():
    # Post-survey paving (AUTO_CARRY) on a segment whose two 2023 scores disagree. The new surface
    # replaces the road the 2023 photos show, so the disagreement can't change the carried score:
    # it stays listed, but it no longer blocks the carry. (Arlington Rd-05/-06, South St-05.)
    v = checks.check(seg(61.7, 40, [{"treatment": "Mill & Overlay", "year": 2025, "after_survey": True}],
                         rescored=26.8), PREV, NOW)
    assert {f.status for f in v.findings} == {checks.AUTO_CARRY, checks.REVIEW_DATA_ANOMALY}
    assert [f.check for f in v.findings] == ["rescored", "resurfaced"]
    assert v.status == checks.AUTO_CARRY
    assert v.proposed_score == 100 and v.plan_score == 100
    assert not v.needs_review


def test_buckets_are_mutually_exclusive_and_a_current_anomaly_wins():
    # Any anomaly about the current survey still beats a carry.
    v = checks.Verdict("x", "Test St", 1000.0, 40.0, "as published", 38.0, findings=[
        checks.Finding("resurfaced", "t", "d", proposed=100.0), checks.Finding("gain", "t", "d")])
    assert v.status == checks.REVIEW_DATA_ANOMALY and v.proposed_score is None and v.needs_review


def test_metadata_ambiguity_still_blocks_post_survey_paving():
    work = [{"treatment": "Mill & Overlay", "year": 2025, "after_survey": True}]
    row = seg(61.7, 40, work, rescored=26.8)
    snap = {"surveys": [{"id": "2023", "date": "2023-06-15"}, {"id": "2025", "date": "2025-10-27"}],
            "segments": [row, dict(row)]}
    for v in checks.run(snap):
        assert v.status == checks.REVIEW_AMBIGUOUS_METADATA and v.proposed_score is None and v.plan_score == 40
    v = checks.check(seg(40, 38, work, area=None), PREV, NOW)
    assert v.status == checks.REVIEW_AMBIGUOUS_METADATA


def test_unflagged_segment_has_no_bucket():
    v = checks.check(seg(70, 66), PREV, NOW)
    assert v.status is None and v.proposed_score is None


@pytest.mark.parametrize("finding_check,expected", [
    ("gain", "REVIEW_DATA_ANOMALY"), ("drop", "REVIEW_DATA_ANOMALY"), ("rescored", "REVIEW_DATA_ANOMALY"),
])
def test_score_anomalies_are_data_anomalies(finding_check, expected):
    cases = {"gain": seg(50, 70), "drop": seg(80, 50), "rescored": seg(61.7, 15.9, rescored=26.8)}
    v = checks.check(cases[finding_check], PREV, NOW)
    assert [f.status for f in v.findings if f.check == finding_check] == [expected]


def test_unreadable_work_text_is_ambiguous_and_never_read_as_no_work():
    v = checks.check(seg(50, 70, [{"treatment": "Line striping + ???", "year": 2024}]), PREV, NOW)
    assert v.status == checks.REVIEW_AMBIGUOUS_METADATA
    assert "gain" not in [f.check for f in v.findings]  # unknown work could explain the rise


def test_work_with_no_year_is_ambiguous():
    v = checks.check(seg(50, 70, [{"treatment": "Mill & Overlay", "year": None}]), PREV, NOW)
    assert v.status == checks.REVIEW_AMBIGUOUS_METADATA and v.proposed_score is None


def test_bike_lane_only_paving_is_not_a_new_road():
    v = checks.check(seg(66.88, 72.53, [{"treatment": "Mill & Overlay - BIKE LANE ONLY", "year": 2025,
                                           "after_survey": True}]), PREV, NOW)
    assert v.proposed_score is None and v.plan_score == 72.53
