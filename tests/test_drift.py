"""Survey diagnostics report what is observed (drift, agreement, copies), not a cause."""

import math

import pytest

from resurvey import network


def city(pairs, ids=("2023", "2025")):
    return {"surveys": [{"id": ids[0]}, {"id": ids[1]}],
            "segments": [{"scores": {ids[0]: a, ids[1]: b}, "work": []} for a, b in pairs]}


def test_positive_drift_is_an_observation_with_causes_listed():
    p = network.compare(city([(50, 60), (60, 65), (70, 69)]), "2023", "2025")
    assert p.verdict == network.DRIFT == "SYSTEMATIC_POSITIVE_DRIFT"
    assert p.plausible_causes and all(isinstance(c, str) for c in p.plausible_causes)
    assert any("model" in c or "method" in c for c in p.plausible_causes)
    assert any("unlogged" in c or "unrecorded" in c for c in p.plausible_causes)


def test_consistent_survey_names_no_cause():
    p = network.compare(city([(50, 47), (60, 58), (70, 71)]), "2023", "2025")
    assert p.verdict == network.CONSISTENT == "CONSISTENT"
    assert p.plausible_causes == ()


def test_bland_altman_summary():
    p = network.compare(city([(50, 48), (60, 60), (70, 74)]), "2023", "2025")
    deltas = [-2, 0, 4]
    bias = sum(deltas) / 3
    sd = math.sqrt(sum((d - bias) ** 2 for d in deltas) / 2)
    assert p.bias == pytest.approx(bias)
    assert p.sd == pytest.approx(sd)
    assert p.loa_low == pytest.approx(bias - 1.96 * sd)
    assert p.loa_high == pytest.approx(bias + 1.96 * sd)


def test_share_beyond_five_points():
    p = network.compare(city([(50, 44), (60, 65), (70, 75.5), (80, 79)]), "2023", "2025")
    # -6 and +5.5 move more than 5 points; exactly +5 does not.
    assert p.share_beyond_5 == pytest.approx(0.5)


def test_copied_survey_with_float_drift():
    pairs = [(50 + i % 40, 50 + i % 40 + 1e-9) for i in range(99)] + [(60, 52)]
    p = network.compare(city(pairs), "2023", "2025")
    assert p.unchanged_ratio == pytest.approx(0.99)
    assert p.verdict == network.COPIED == "COPIED"
    assert "copied" not in p.verdict  # the old lower-case verdicts are gone


def test_mostly_identical_but_below_the_copy_share_is_not_copied():
    pairs = [(50, 50)] * 97 + [(60, 55)] * 3
    p = network.compare(city(pairs), "2023", "2025")
    assert p.unchanged_ratio == pytest.approx(0.97)
    assert p.verdict != network.COPIED


def test_copy_share_and_tolerance_are_parameters():
    pairs = [(50, 50.01)] * 10
    assert network.compare(city(pairs), "2023", "2025").verdict != network.COPIED
    assert network.compare(city(pairs), "2023", "2025", eps=0.05).verdict == network.COPIED


def test_elapsed_years_come_from_survey_dates_when_present():
    c = city([(50, 47)])
    c["surveys"] = [{"id": "2023", "date": "2023-06-15"}, {"id": "2025", "date": "2025-10-27"}]
    assert network.compare(c, "2023", "2025").elapsed_years == pytest.approx(2.368, abs=0.001)
    assert network.compare(city([(50, 47)], ("2024", "2025")), "2024", "2025").elapsed_years == 1


def test_invalid_scores_are_counted_not_compared():
    p = network.compare(city([(50, 47), (float("nan"), 60), (60, 101), (-3, 40), (70, 68)]), "2023", "2025")
    assert p.invalid == 3 and p.untouched == 2


def test_brookline_diagnostics(brookline):
    pub = network.compare(brookline, "2023", "2025")
    again = network.compare(brookline, "2023", "2025", rescored=True)
    assert pub.verdict == network.DRIFT and again.verdict == network.CONSISTENT
    assert pub.quarantined == 0 and pub.invalid == 0
    assert pub.loa_low < pub.bias < pub.loa_high


def test_beverly_diagnostics(beverly):
    by_pair = {(p.prev, p.now): p for p in network.history(beverly)}
    assert by_pair[("2021", "2022")].verdict == network.COPIED
    assert by_pair[("2021", "2022")].unchanged_ratio >= 0.98
    assert by_pair[("2024", "2025")].verdict == network.DRIFT
    assert by_pair[("2023", "2024")].verdict == network.CONSISTENT
    # Beverly's free-text notes include work Resurvey can't read ("under construction").
    assert by_pair[("2024", "2025")].quarantined > 0


# ---- drift against expected aging, non-parametric spread, join audit

from resurvey import checks  # noqa: E402


def test_drift_is_judged_against_expected_aging():
    # Two years with no dates: 1.3/yr predicts -2.6, give or take 3.0.
    aging = network.compare(city([(50, 48), (60, 58), (70, 68)]), "2023", "2025")
    assert aging.expected_change == pytest.approx(-2.6)
    assert aging.drift_tolerance == 3.0
    assert aging.verdict == network.CONSISTENT
    # A median of +0.2 used to be drift (anything above 0); it is inside the band now.
    assert network.compare(city([(50, 50.2), (60, 60.2), (70, 70.2)]), "2023", "2025").verdict == network.CONSISTENT
    assert network.compare(city([(50, 51), (60, 61), (70, 71)]), "2023", "2025").verdict == network.DRIFT


def test_systematic_negative_drift_lists_real_deterioration_first():
    p = network.compare(city([(50, 43), (60, 53), (70, 63)]), "2023", "2025")
    assert p.verdict == network.NEGATIVE_DRIFT == "SYSTEMATIC_NEGATIVE_DRIFT"
    first = p.plausible_causes[0]
    assert "deterioration" in first and "winter" in first and "1.3" in first
    assert any("model" in c or "method" in c for c in p.plausible_causes)


def test_drift_band_is_configurable():
    falling = city([(50, 43), (60, 53), (70, 63)])
    assert network.compare(falling, "2023", "2025", cfg=checks.Config(drift_tolerance=8.0)).verdict == network.CONSISTENT
    fast = checks.Config(baseline_aging_per_year=3.5)
    p = network.compare(falling, "2023", "2025", cfg=fast)
    assert p.expected_change == pytest.approx(-7.0) and p.verdict == network.CONSISTENT
    slow = network.compare(falling, "2023", "2025", cfg=checks.Config(baseline_aging_per_year=0.5))
    assert slow.verdict == network.NEGATIVE_DRIFT and "0.5" in slow.plausible_causes[0]


def test_nonparametric_spread():
    p = network.compare(city([(50, 50 + d) for d in range(-10, 11)]), "2023", "2025")
    assert (p.p05, p.p95, p.iqr) == (pytest.approx(-9), pytest.approx(9), pytest.approx(10))


def test_skewed_brookline_spread_is_reported_beside_the_normal_limits(brookline):
    pub = network.compare(brookline, "2023", "2025")
    assert pub.median_change > 0 > pub.bias           # median +0.6, mean -0.82: skewed
    assert pub.p05 < pub.median_change < pub.p95
    assert pub.iqr > 0 and pub.p95 < pub.loa_high      # the long tail is on the falling side


def test_verdicts_across_both_towns(brookline, beverly):
    assert network.compare(brookline, "2023", "2025").verdict == network.DRIFT
    assert network.compare(brookline, "2023", "2025", rescored=True).verdict == network.CONSISTENT
    got = {(p.prev, p.now): p.verdict for p in network.history(beverly)}
    assert got == {("2017", "2019"): network.CONSISTENT, ("2019", "2021"): network.NEGATIVE_DRIFT,
                   ("2021", "2022"): network.COPIED, ("2022", "2023"): network.CONSISTENT,
                   ("2023", "2024"): network.CONSISTENT, ("2024", "2025"): network.DRIFT}


def _row(id, a, b, area):
    return {"id": id, "area_sy": area, "scores": {"2023": a, "2025": b}, "work": []}


def test_join_audit_reports_matched_old_only_new_only_and_repeated_ids():
    snap = {"surveys": [{"id": "2023"}, {"id": "2025"}], "segments": [
        _row("a", 60, 58, 100), _row("b", 70, 69, 200),
        _row("c", 50, None, 80),                       # retired or merged away
        _row("d1", None, 90, 30), _row("d2", None, 88, 20),  # split out
        _row("e", 40, 39, 10), _row("e", 41, 40, 10),  # one ID, two rows
        _row(None, 55, 54, 5),                         # no ID: rated, but can't be joined
    ]}
    j = network.join_audit(snap, "2023", "2025")
    assert (j.matched, j.old_only, j.new_only) == (3, 1, 2)
    assert (j.duplicate_ids, j.duplicate_rows, j.missing_ids) == (1, 2, 1)
    assert (j.area_prev, j.area_now, j.area_change) == (405, 375, -30)
    assert network.compare(snap, "2023", "2025").join == j


def test_join_audit_on_both_towns(brookline, beverly):
    j = network.join_audit(brookline, "2023", "2025")
    assert (j.matched, j.old_only, j.new_only, j.duplicate_ids, j.missing_ids, j.area_change) == (1078, 0, 0, 0, 0, 0)
    j = network.join_audit(beverly, "2024", "2025")
    assert (j.matched, j.old_only, j.new_only, j.duplicate_ids, j.duplicate_rows, j.missing_ids) == (
        1621, 41, 7, 12, 24, 13)
    assert j.area_change == pytest.approx(j.area_now - j.area_prev) and j.area_change < 0
