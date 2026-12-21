"""Aging and fast-drop checks follow the real time between surveys and the road's starting condition."""

import dataclasses

import pytest

from resurvey import checks
from resurvey.checks import Survey

BROOKLINE = (Survey("2023", 2023, "2023-06-15"), Survey("2025", 2025, "2025-10-27"))
ANNUAL = (Survey("2023", 2023), Survey("2024", 2024))
BIENNIAL = (Survey("2023", 2023), Survey("2025", 2025))


def seg(before, now, ids=("2023", "2025"), area=1000.0):
    return {"id": "x", "name": "Test St", "area_sy": area, "scores": {ids[0]: before, ids[1]: now},
            "rescored": {}, "work": [], "utility": {}}


def test_config_is_typed_with_explicit_defaults():
    fields = {f.name: f for f in dataclasses.fields(checks.Config)}
    for name in ("gain_tolerance", "patched_gain_tolerance", "rescore_tolerance", "reset_margin", "paved_floor",
                 "new_surface", "baseline_aging_per_year", "resurface_reset_decay_per_year", "drift_tolerance",
                 "cliff_margin", "drop_noise", "drop_rate_good", "drop_rate_fair", "drop_rate_poor"):
        assert name in fields, name
        assert fields[name].type in (float, "float"), name
        assert fields[name].default is not dataclasses.MISSING, name
    cfg = checks.Config()
    # Flat by default: neither town's untouched streets fall faster below 65.
    assert cfg.drop_rate_poor == cfg.drop_rate_fair == cfg.drop_rate_good


def test_default_limit_is_about_fifteen_points_over_brooklines_interval():
    assert checks.drop_threshold(70, checks.elapsed_years(*BROOKLINE), checks.Config()) == pytest.approx(15, abs=0.1)


def test_elapsed_years_from_dates_and_from_years():
    assert checks.elapsed_years(*BROOKLINE) == pytest.approx(2.368, abs=0.001)
    assert checks.elapsed_years(*ANNUAL) == 1
    assert checks.elapsed_years(*BIENNIAL) == 2


def test_drop_threshold_scales_with_time():
    cfg = checks.Config()
    one = checks.drop_threshold(70, 1, cfg)
    two = checks.drop_threshold(70, 2, cfg)
    assert one < two
    assert two - one == pytest.approx(cfg.drop_rate_fair)


STEEP = checks.Config(drop_rate_good=4.0, drop_rate_fair=5.0, drop_rate_poor=6.0)


def test_band_rates_are_parameters():
    assert checks.drop_threshold(50, 2, STEEP) > checks.drop_threshold(70, 2, STEEP) > checks.drop_threshold(85, 2, STEEP)
    flat = checks.Config()
    assert checks.drop_threshold(50, 2, flat) == checks.drop_threshold(85, 2, flat)


def test_the_same_drop_is_fast_in_one_year_and_ordinary_in_two():
    # 85 -> 73: twelve points. Too fast for one year of good pavement, ordinary over two.
    annual = checks.check(seg(85, 73, ("2023", "2024")), *ANNUAL)
    biennial = checks.check(seg(85, 73), *BIENNIAL)
    assert "drop" in [f.check for f in annual.findings]
    assert "drop" not in [f.check for f in biennial.findings]


def test_with_band_rates_poor_roads_may_fall_further_before_a_flag():
    good = checks.check(seg(88, 72), *BIENNIAL, STEEP)   # 16 points from the good band
    poor = checks.check(seg(60, 44), *BIENNIAL, STEEP)   # 16 points from the poor band
    assert "drop" in [f.check for f in good.findings]
    assert "drop" not in [f.check for f in poor.findings]


def test_by_default_the_same_drop_is_judged_the_same_in_any_band():
    good = checks.check(seg(88, 72), *BIENNIAL)
    poor = checks.check(seg(60, 44), *BIENNIAL)
    assert ("drop" in [f.check for f in good.findings]) == ("drop" in [f.check for f in poor.findings])


def test_drop_finding_names_the_starting_band():
    v = checks.check(seg(88, 60), *BIENNIAL)
    f = next(f for f in v.findings if f.check == "drop")
    assert "Routine Maintenance" in f.detail
    assert v.start_band == "Routine Maintenance"


def test_review_pricing_ages_by_elapsed_years():
    v = checks.check(seg(57.2, 80), *BROOKLINE)  # rise with no work: priced against the aged score
    aged = 57.2 - checks.Config().baseline_aging_per_year * v.elapsed_years
    assert v.elapsed_years == pytest.approx(2.368, abs=0.001)
    from resurvey import plan
    assert v.abs_cost_delta == pytest.approx(abs(plan.cost(aged, 1000) - plan.cost(80, 1000)))


def test_decay_constants_are_separate_and_named():
    cfg = checks.Config()
    assert cfg.baseline_aging_per_year == 1.3           # untouched streets, Brookline
    assert cfg.resurface_reset_decay_per_year == 2.0    # Brookline reviewers' reset convention
    assert (cfg.drift_tolerance, cfg.cliff_margin) == (3.0, 2.0)
    assert not hasattr(cfg, "decay_per_year")


LAST_YEAR = [{"treatment": "BWC/SAMI", "year": 2024}]


def _paved(now, work):
    return {"id": "x", "name": "Test St", "area_sy": 1000.0, "scores": {"2023": 85.0, "2025": now},
            "rescored": {}, "work": list(work), "utility": {}}


def test_reset_decay_is_a_setting():
    v = checks.check(_paved(92.0, LAST_YEAR), *BIENNIAL)
    assert [f.check for f in v.findings] == ["resurfaced_low"] and v.findings[0].implied == 98
    # A thin overlay that loses 4 a year: carried at 96, so 92 is within the margin.
    thin = checks.Config(resurface_reset_decay_per_year=4.0)
    assert not checks.check(_paved(92.0, LAST_YEAR), *BIENNIAL, thin).flagged
    after = [{"treatment": "BWC/SAMI", "year": 2026}]
    assert checks.check(_paved(60.0, after), *BIENNIAL, thin).proposed_score == 100
