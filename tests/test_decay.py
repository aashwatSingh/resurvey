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
                 "new_surface", "decay_per_year", "drop_noise", "drop_rate_good", "drop_rate_fair",
                 "drop_rate_poor"):
        assert name in fields, name
        assert fields[name].type in (float, "float"), name
        assert fields[name].default is not dataclasses.MISSING, name
    cfg = checks.Config()
    assert cfg.drop_rate_poor > cfg.drop_rate_fair > cfg.drop_rate_good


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


def test_drop_threshold_is_steeper_for_roads_in_worse_shape():
    cfg = checks.Config()
    assert checks.drop_threshold(50, 2, cfg) > checks.drop_threshold(70, 2, cfg) > checks.drop_threshold(85, 2, cfg)


def test_the_same_drop_is_fast_in_one_year_and_ordinary_in_two():
    # 85 -> 73: twelve points. Too fast for one year of good pavement, ordinary over two.
    annual = checks.check(seg(85, 73, ("2023", "2024")), *ANNUAL)
    biennial = checks.check(seg(85, 73), *BIENNIAL)
    assert "drop" in [f.check for f in annual.findings]
    assert "drop" not in [f.check for f in biennial.findings]


def test_poor_roads_may_fall_further_before_a_flag():
    good = checks.check(seg(88, 72), *BIENNIAL)   # 16 points from the good band
    poor = checks.check(seg(60, 44), *BIENNIAL)   # 16 points from the poor band
    assert "drop" in [f.check for f in good.findings]
    assert "drop" not in [f.check for f in poor.findings]


def test_drop_finding_names_the_starting_band():
    v = checks.check(seg(88, 60), *BIENNIAL)
    f = next(f for f in v.findings if f.check == "drop")
    assert "Routine Maintenance" in f.detail
    assert v.start_band == "Routine Maintenance"


def test_review_pricing_ages_by_elapsed_years():
    v = checks.check(seg(57.2, 80), *BROOKLINE)  # rise with no work: priced against the aged score
    aged = 57.2 - checks.Config().decay_per_year * v.elapsed_years
    assert v.elapsed_years == pytest.approx(2.368, abs=0.001)
    from resurvey import plan
    assert v.abs_cost_delta == pytest.approx(abs(plan.cost(aged, 1000) - plan.cost(80, 1000)))
