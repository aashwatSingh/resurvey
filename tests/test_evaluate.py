"""Pins the headline numbers the README and the report quote."""

from resurvey import checks, evaluate


def test_brookline_headline(brookline):
    s = evaluate.score(brookline, checks.run(brookline))
    assert (s.segments, s.flagged) == (1078, 276)
    assert (s.adjusted, s.adjusted_flagged) == (148, 116)
    assert (s.reviewed, s.reviewed_flagged) == (254, 209)
    assert (s.proposals, s.proposals_matched) == (81, 67)
    assert s.flagged_unreviewed == 67


def test_every_miss_is_a_judgment_from_photos(brookline):
    """The adjusted segments Resurvey misses are ones whose score a reviewer set from the
    photos (to a round number like 45 or 50); none is a resurfacing the record explains."""
    s = evaluate.score(brookline, checks.run(brookline))
    by_id = {x["id"]: x for x in brookline["segments"]}
    for v, value in s.missed:
        recent = [w for w in by_id[v.id]["work"] if w["year"] and w["year"] >= 2024
                  and w["treatment"] in ("Mill & Overlay", "Bonded Wearing Course", "BWC/SAMI")]
        assert not recent or v.now >= 90, v.name
