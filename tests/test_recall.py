"""Recall is reported twice: with every check, and without the check that mirrors the reviewers' own filter."""

from resurvey import checks, evaluate


def test_two_recall_objects(brookline):
    s = evaluate.score(brookline, checks.run(brookline))
    a, i = s.all_checks, s.independent_checks_only
    assert a.adjusted == i.adjusted == s.adjusted
    assert a.reviewed == i.reviewed == s.reviewed
    assert a.adjusted_flagged == s.adjusted_flagged
    assert i.adjusted_flagged < a.adjusted_flagged
    assert i.reviewed_flagged <= a.reviewed_flagged
    assert 0 < i.recall_adjusted < a.recall_adjusted <= 1
    assert a.recall_adjusted == a.adjusted_flagged / a.adjusted


def test_independent_recall_ignores_the_two_score_check():
    seg = {"id": "a", "review": {"status": "Reviewed & Adjusted", "adjusted_2025": 40.0}}
    v = checks.Verdict("a", "A", 1.0, 60.0, "scored again", 50.0,
                       findings=[checks.Finding("rescored", "t", "d")])
    s = evaluate.score({"segments": [seg]}, [v])
    assert s.all_checks.adjusted_flagged == 1
    assert s.independent_checks_only.adjusted_flagged == 0


def test_recall_objects_serialize(brookline):
    s = evaluate.score(brookline, checks.run(brookline))
    d = s.all_checks.as_dict()
    assert set(d) >= {"adjusted", "adjusted_flagged", "recall_adjusted", "reviewed", "reviewed_flagged",
                      "recall_reviewed"}


def test_bucket_counts_add_up(brookline):
    verdicts = checks.run(brookline)
    s = evaluate.score(brookline, verdicts)
    assert sum(s.by_status.values()) == s.flagged
    assert set(s.by_status) <= {checks.AUTO_CARRY, checks.REVIEW_DATA_ANOMALY, checks.REVIEW_AMBIGUOUS_METADATA}
    assert s.proposals == s.by_status.get(checks.AUTO_CARRY, 0)
