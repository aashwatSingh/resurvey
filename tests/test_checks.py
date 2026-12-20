import copy

import pytest

from resurvey import checks
from resurvey.checks import Survey

PREV, NOW = Survey("2023", 2023), Survey("2025", 2025)


def seg(before, now, work=(), rescored=None, utility=None, area=1000.0):
    return {"id": "x", "name": "Test St", "area_sy": area,
            "scores": {"2023": before, "2025": now},
            "rescored": {"2023": rescored}, "work": list(work), "utility": utility or {}}


def kinds(v):
    return [f.check for f in v.findings]


def test_aging_road_passes():
    v = checks.check(seg(70, 66), PREV, NOW)
    assert not v.flagged and v.plan_score == 66


def test_paved_after_the_survey_is_carried_at_100():
    v = checks.check(seg(40, 38, [{"treatment": "Mill & Overlay", "year": 2025, "after_survey": True}]),
                     PREV, NOW)
    assert kinds(v) == ["resurfaced"]
    assert v.findings[0].proposed == 100 and v.plan_score == 100
    assert not v.needs_review
    # Major rehabilitation at $160/SY is no longer needed.
    assert v.dollars_at_stake == 160 * 1000


def test_paving_in_the_survey_year_with_no_date_goes_to_a_person_not_a_reset():
    # Same-year paving with no order is ambiguous: the reset is shown, never applied.
    v = checks.check(seg(40, 38, [{"treatment": "Bonded Wearing Course", "year": 2025}]), PREV, NOW)
    assert kinds(v) == ["same_year"] and v.status == checks.REVIEW_AMBIGUOUS_METADATA
    assert v.findings[0].proposed is None and v.findings[0].implied == 100
    assert v.proposed_score is None and v.plan_score == 38


def test_paving_before_the_survey_but_a_low_score_goes_to_a_person():
    v = checks.check(seg(50, 52, [{"treatment": "Mill & Overlay", "year": 2024}]), PREV, NOW)
    assert kinds(v) == ["not_seen"] and v.needs_review


def test_paving_marked_before_the_survey_is_not_reset_when_it_shows():
    v = checks.check(seg(50, 97, [{"treatment": "Mill & Overlay", "year": 2025, "after_survey": False}]),
                     PREV, NOW)
    assert not v.flagged


def test_last_years_paving_scored_below_a_new_surface_goes_to_a_person():
    v = checks.check(seg(50, 85, [{"treatment": "Bonded Wearing Course", "year": 2024}]), PREV, NOW)
    assert kinds(v) == ["resurfaced_low"] and v.status == checks.REVIEW_DATA_ANOMALY
    assert v.findings[0].proposed is None and v.findings[0].implied == 98
    assert v.proposed_score is None and v.plan_score == 85


def test_paving_before_the_earlier_survey_is_not_this_intervals_work():
    # Paved in 2023 and already new at the June 2023 survey.
    v = checks.check(seg(93, 84, [{"treatment": "Mill & Overlay", "year": 2023}]), PREV, NOW)
    assert not v.flagged


def test_rise_with_no_work_goes_to_a_person():
    v = checks.check(seg(57.2, 66.3), PREV, NOW)
    assert kinds(v) == ["gain"] and v.needs_review


@pytest.mark.parametrize("rise,flagged", [(12, False), (16, True)])
def test_patching_allows_a_larger_rise(rise, flagged):
    v = checks.check(seg(50, 50 + rise, [{"treatment": "Patching", "year": 2024}]), PREV, NOW)
    assert v.flagged is flagged


def test_steep_drop_names_gas_work_when_there_was_some():
    v = checks.check(seg(70, 50, utility={"gas_cip": 2024}), PREV, NOW)
    assert kinds(v) == ["drop"]
    assert "Gas main" in v.findings[0].explanation


def test_partial_paving_skips_the_rise_and_drop_checks():
    v = checks.check(seg(50, 80, [{"treatment": "Mill & Overlay - HALF PAVE", "year": 2024}]), PREV, NOW)
    assert not v.flagged


def test_two_scores_of_the_same_photos_that_disagree():
    v = checks.check(seg(61.7, 15.9, rescored=26.8), PREV, NOW)
    assert "rescored" in kinds(v)
    assert v.before == 26.8 and v.before_source == "scored again"


def test_the_rescored_baseline_is_used_when_there_is_one():
    # As published it rose 9 points; against the second scoring it fell 3.
    v = checks.check(seg(57, 66, rescored=69), PREV, NOW)
    assert not v.flagged


def test_checks_never_read_the_reviewers_columns(brookline):
    stripped = copy.deepcopy(brookline)
    for s in stripped["segments"]:
        s.pop("review")
    a = [(v.id, kinds(v), v.plan_score) for v in checks.run(brookline)]
    b = [(v.id, kinds(v), v.plan_score) for v in checks.run(stripped)]
    assert a == b


DEFER_BAND = [{"treatment": "Bonded Wearing Course", "year": 2024}]


def test_check3_flags_a_defer_band_road_below_its_reset_and_prices_it_at_zero():
    # Locked on purpose. The Step 1 audit: of Brookline's 15 Check 3 flags scored above 90, reviewers
    # adjusted 14 to the reset and left none they opened. The rule stays; reset_margin tunes it.
    v = checks.check(seg(85, 92.0, DEFER_BAND), PREV, NOW)
    assert kinds(v) == ["resurfaced_low"] and v.status == checks.REVIEW_DATA_ANOMALY
    assert v.findings[0].implied == 98 and v.signed_cost_delta == 0
    assert not checks.check(seg(85, 93.1, DEFER_BAND), PREV, NOW).flagged      # 98 - 5 = 93
    assert not checks.check(seg(85, 92.0, DEFER_BAND), PREV, NOW, checks.Config(reset_margin=10)).flagged


def test_brookline_defer_band_check3_flags_carry_no_dollars(brookline):
    high = [v for v in checks.run(brookline) if v.now > 90 and "resurfaced_low" in kinds(v)]
    assert high and all(v.dollars_at_stake == 0 for v in high)
