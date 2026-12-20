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
