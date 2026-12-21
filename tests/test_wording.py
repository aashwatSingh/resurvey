"""The precise wording: what the numbers do and don't claim, said the same way in the README,
on the page and in the docstrings."""

import html
import inspect
import re
from pathlib import Path

import pytest

from resurvey import checks, evaluate, network, report

ROOT = Path(__file__).resolve().parent.parent


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(s))


@pytest.fixture(scope="module")
def text():
    return _flat(re.sub(r"<[^>]+>", "", report.build()))


@pytest.fixture(scope="module")
def readme():
    return _flat((ROOT / "README.md").read_text())


@pytest.fixture(scope="module")
def outlier(brookline):
    """The one auto-carried score a reviewer adjusted by more than 2 points (South St-05)."""
    by_id = {s["id"]: s for s in brookline["segments"]}
    out = []
    for v in checks.run(brookline):
        adjusted, _, value = evaluate.labels(by_id[v.id])
        if v.status == checks.AUTO_CARRY and adjusted and value is not None and abs(value - v.proposed_score) > 2:
            out.append((v, value, by_id[v.id]["review"]["final_2025"]))
    assert len(out) == 1
    return out[0]


def test_south_st_05_is_framed_as_the_reset_rule(text, readme, outlier):
    v, value, final = outlier
    assert (v.name.title(), value, final) == ("South St-05", 70.0, 100.0)
    for doc in (text, readme):
        assert "South St-05" in doc
        assert f"the reviewer set {value:g}" in doc and f"final column carries {final:g}" in doc
        assert "same post-survey reset rule" in doc and "not proof the reviewer was wrong" in doc


def test_precedence_names_all_four_tiers(text, readme, brookline):
    # The baseline-only anomaly yields only to an auto-carry: with ambiguous metadata it still wins
    # (two Brookline segments fail both the two-scores and same-year checks; they stay anomalies).
    vs = checks.run(brookline)
    set_aside = sum(1 for v in vs if v.status == checks.AUTO_CARRY and any(f.check == "rescored" for f in v.findings))
    both = sum(1 for v in vs if {f.check for f in v.findings} == {"rescored", "same_year"})
    assert set_aside == 3 and both == 2
    assert all(v.status == checks.REVIEW_DATA_ANOMALY for v in vs
               if {f.check for f in v.findings} == {"rescored", "same_year"})
    order = "any other data anomaly, then ambiguous metadata, then auto-carry"
    rule = "is set aside only when the segment would otherwise be auto-carried"
    for doc in (text, readme, _flat(checks.__doc__)):
        assert order in doc and rule in doc
    assert f"auto-carried ({set_aside} in Brookline)" in text
    assert f"auto-carried ({set_aside} in Brookline)" in readme
    assert "strictest bucket" not in text + readme + checks.__doc__


def test_defer_band_is_priced_not_free(text, readme):
    phrase = "carry $0 in the treatment matrix because both scores fall in the Defer Maintenance ($0/sq yd) band"
    assert phrase in text and phrase in readme
    src = inspect.getsource(checks)
    for old in ("moves no dollars", "deferred either way", "Defer either way", "costs nothing"):
        assert old not in text and old not in readme and old not in src, old


def test_thresholds_are_brookline_calibrated_defaults(text, readme):
    for doc in (text, readme, _flat(checks.Config.__doc__ or "")):
        assert "Brookline-calibrated defaults" in doc
    assert "--config" in readme


def test_sweep_is_a_one_at_a_time_sensitivity_check(text, readme):
    phrase = "one-at-a-time ±20% sensitivity check on Brookline"
    assert phrase in text and phrase in readme and phrase in _flat(evaluate.sensitivity.__doc__ or "")


def test_negative_drift_is_relative_to_the_baseline(text, readme, beverly):
    neg = {(p.prev, p.now): p for p in network.history(beverly)}[("2019", "2021")]
    assert neg.verdict == network.NEGATIVE_DRIFT
    for doc in (text, readme):
        assert "relative to the 1.3/yr default baseline" in doc
        assert "not a claim that the change is physically impossible" in doc
    assert "faster than aging allows" not in text
