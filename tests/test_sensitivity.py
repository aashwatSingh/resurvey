"""A ±20% sweep of the street-level thresholds: how much do recall and the flag count depend on them?"""

import dataclasses

import pytest

from resurvey import checks, evaluate


@pytest.fixture(scope="module")
def sweep(brookline):
    return evaluate.sensitivity(brookline, factor=0.2)


def test_sweep_runs_each_threshold_up_and_down(sweep):
    assert {r.field for r in sweep.runs} == set(evaluate.SWEEP_FIELDS)
    assert len(sweep.runs) == 2 * len(evaluate.SWEEP_FIELDS)
    assert {r.factor for r in sweep.runs} == {0.8, 1.2}
    assert sweep.baseline.field is None and sweep.baseline.factor == 1.0


def test_each_run_moves_one_threshold_only(sweep):
    base = dataclasses.asdict(checks.Config())
    for r in sweep.runs:
        moved = {k for k, x in dataclasses.asdict(r.cfg).items() if x != base[k]}
        expected = {"drop_rate_good", "drop_rate_fair", "drop_rate_poor"} if r.field == "drop_rate" else {r.field}
        assert moved == expected, r.field
        for k in moved:
            assert getattr(r.cfg, k) == pytest.approx(base[k] * r.factor)


def test_baseline_matches_the_pipeline_and_sits_inside_the_range(sweep, brookline):
    s = evaluate.score(brookline, checks.run(brookline))
    assert sweep.baseline.flagged == s.flagged
    assert sweep.baseline.recall_all == s.all_checks.recall_adjusted
    assert sweep.baseline.recall_independent == s.independent_checks_only.recall_adjusted
    for metric in ("flagged", "recall_all", "recall_independent"):
        lo, hi = sweep.range(metric)
        assert lo <= getattr(sweep.baseline, metric) <= hi
    assert 0 < sweep.range("recall_independent")[0] <= sweep.range("recall_all")[1] <= 1
