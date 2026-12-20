from resurvey import plan


def test_bands_reproduce_brooklines_repair_categories(brookline):
    rated = [s for s in brookline["segments"]
             if s["review"]["repair_category"] and s["review"]["final_2025"] is not None]
    assert len(rated) == 1077
    for s in rated:
        assert plan.band(s["review"]["final_2025"]).name == s["review"]["repair_category"], s["name"]


def test_band_edges():
    assert plan.band(90).name == "Routine Maintenance"
    assert plan.band(90.01).name == "Defer Maintenance"
    assert plan.band(65).name == "Minor Rehabilitation"
    assert plan.band(45).name == "Major Rehabilitation"
    assert plan.band(0).name == "Major Rehabilitation"


def test_cost_is_unit_cost_times_area():
    assert plan.cost(50, 100) == 9500
    assert plan.cost(95, 100) == 0
