"""End to end on a schema the checks weren't built on: Beverly's free-text notes, zeros and repeated IDs."""

import collections

import pytest

from resurvey import checks, network, plan

BUCKETS = {checks.AUTO_CARRY, checks.REVIEW_DATA_ANOMALY, checks.REVIEW_AMBIGUOUS_METADATA, None}


@pytest.fixture(scope="module")
def verdicts(beverly):
    return checks.run(beverly)


@pytest.fixture(scope="module")
def repeated(beverly):
    """IDs on more than one row, and None: 13 rows have no ID."""
    return {i for i, n in collections.Counter(s["id"] for s in beverly["segments"]).items() if n > 1}


def rated_rows(beverly, verdicts, repeated, note):
    """Verdicts for rows with the note, rated in both surveys, on an ID used once."""
    rows = {(s["id"], s["name"]) for s in beverly["segments"]
            if any(note(n) for n in s.get("notes") or []) and s["id"] not in repeated}
    return [v for v in verdicts if (v.id, v.name) in rows]


def checks_of(v):
    return [f.check for f in v.findings]


def test_every_row_lands_in_at_most_one_bucket(verdicts):
    assert verdicts and all(v.status in BUCKETS for v in verdicts)
    assert all((v.proposed_score is not None) == (v.status == checks.AUTO_CARRY) for v in verdicts)


def test_paved_after_the_survey_is_carried(beverly, verdicts, repeated):
    vs = rated_rows(beverly, verdicts, repeated, lambda n: n.strip().upper() == "PAVED 2026")
    assert vs
    for v in vs:
        assert v.status == checks.AUTO_CARRY and v.proposed_score == 100, v.name


def test_paved_in_the_survey_year_is_ambiguous(beverly, verdicts):
    # The one "PAVED 2025" row (Cross Ln) is also on a repeated ID: ambiguous twice over.
    vs = rated_rows(beverly, verdicts, set(), lambda n: n.strip().upper() == "PAVED 2025")
    assert vs
    for v in vs:
        assert "same_year" in checks_of(v) and v.status == checks.REVIEW_AMBIGUOUS_METADATA
        assert v.plan_score == v.now


def test_planned_paving_is_not_done_paving(beverly, verdicts, repeated):
    planned = [s for s in beverly["segments"] if "TO BE PAVED IN 2026" in (s.get("notes") or [])]
    assert planned and all(s["planned_paving"] == 2026 and not s["work"] for s in planned)
    for v in rated_rows(beverly, verdicts, repeated, lambda n: n == "TO BE PAVED IN 2026"):
        assert v.status != checks.AUTO_CARRY
        assert {"resurfaced", "same_year", "resurfaced_low", "not_seen"}.isdisjoint(checks_of(v))


def test_under_construction_is_ambiguous_and_left_out_of_the_baseline(beverly, verdicts, repeated):
    construction = lambda n: "under construction" in n.lower()
    vs = [v for v in rated_rows(beverly, verdicts, repeated, construction) if not checks.is_sentinel(v.now)]
    assert vs
    for v in vs:
        assert "unreadable_work" in checks_of(v) and v.status == checks.REVIEW_AMBIGUOUS_METADATA
    for s in beverly["segments"]:
        if any(construction(n) for n in s.get("notes") or []):
            assert network.cohort(s, 2024, 2025) != "untouched", s["name"]


def test_zero_scores_are_sentinels(beverly, verdicts):
    zeros = [v for v in verdicts if v.now == 0]
    assert len(zeros) == 4  # five 0.0 scores in 2025; one row has no 2024 score
    for v in zeros:
        assert "sentinel_score" in checks_of(v) and "drop" not in checks_of(v)
        assert v.status == checks.REVIEW_AMBIGUOUS_METADATA
        assert v.dollars_at_stake == 0 and v.proposed_score is None
    p = network.compare(beverly, "2024", "2025")
    assert p.sentinel == 4 and p.invalid == 0


def test_repeated_and_missing_ids_are_never_carried_or_priced(beverly, verdicts, repeated):
    assert len(repeated - {None}) == 12 and None in repeated
    # The 13 rows with no ID have no 2025 score: the join audit counts them, the street checks never see them.
    no_id = [s for s in beverly["segments"] if s["id"] is None]
    assert len(no_id) == 13 and all(s["scores"].get("2025") is None for s in no_id)
    assert network.join_audit(beverly, "2024", "2025").missing_ids == 13
    assert all(v.id is not None for v in verdicts)
    dups = [v for v in verdicts if v.id in repeated]
    assert dups
    for v in dups:
        assert "duplicate_id" in checks_of(v)
        # A repeated ID is ambiguous metadata; a rise or drop on the same row still reads as an anomaly.
        assert v.status in (checks.REVIEW_AMBIGUOUS_METADATA, checks.REVIEW_DATA_ANOMALY)
        assert v.signed_cost_delta == 0 and v.proposed_score is None


def test_exposure_is_one_delta_per_flagged_row(verdicts):
    e = plan.exposure(verdicts)
    assert sum(b["segments"] for b in e.values()) == sum(v.flagged for v in verdicts)
    assert sum(b["savings"] + b["shortfall"] for b in e.values()) == pytest.approx(
        sum(v.signed_cost_delta for v in verdicts if v.flagged))
