from resurvey import network


def city(pairs, work=None):
    return {"surveys": [{"id": "2023"}, {"id": "2025"}],
            "segments": [{"scores": {"2023": a, "2025": b}, "work": work or []} for a, b in pairs]}


def test_untouched_streets_that_rise_are_systematic_drift():
    p = network.compare(city([(50, 60), (60, 65), (70, 69)]), "2023", "2025")
    assert p.median_change == 5 and p.verdict == network.DRIFT


def test_untouched_streets_that_fall_are_consistent():
    p = network.compare(city([(50, 47), (60, 58), (70, 71)]), "2023", "2025")
    assert p.verdict == network.CONSISTENT


def test_identical_scores_mean_a_copied_survey():
    assert network.compare(city([(50, 50), (60, 60)]), "2023", "2025").verdict == network.COPIED


def test_streets_with_work_are_left_out():
    c = city([(50, 95)], work=[{"treatment": "Mill & Overlay", "year": 2024}])
    assert network.compare(c, "2023", "2025").untouched == 0


def test_brookline_as_published_and_scored_again(brookline):
    published = network.compare(brookline, "2023", "2025")
    again = network.compare(brookline, "2023", "2025", rescored=True)
    assert published.verdict == network.DRIFT and round(published.share_risen, 2) == 0.53
    assert again.verdict == network.CONSISTENT and round(again.median_change, 1) == -3.0


def test_beverly_history(beverly):
    verdicts = {(p.prev, p.now): p.verdict for p in network.history(beverly)}
    assert verdicts[("2021", "2022")] == network.COPIED
    assert verdicts[("2024", "2025")] == network.DRIFT
    assert verdicts[("2023", "2024")] == network.CONSISTENT
