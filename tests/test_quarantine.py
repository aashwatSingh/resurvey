"""Work text Resurvey can't read is UNKNOWN_WORK: never "no work", and kept out of the baseline cohort."""

import pytest

from resurvey import network
from resurvey import treatments as t


@pytest.mark.parametrize("text", ["Line striping", "asdf", "Line striping + ???", "Proposed Mill & Overlay",
                                  "TO BE PAVED IN 2026", "Planned paving", "Under construction"])
def test_unrecognized_or_planned_work_is_unknown(text):
    assert t.kind(text) == t.UNKNOWN_WORK


def test_other_is_unknown_work():
    assert t.OTHER == t.UNKNOWN_WORK


@pytest.mark.parametrize("text", [None, "", "   ", "<Null>", "null"])
def test_empty_work_text_is_none(text):
    assert t.kind(text) == t.NONE


@pytest.mark.parametrize("text,kind", [
    ("Crack Seal; Mill & Overlay", t.RESURFACE),
    ("Patching / Crack Seal", t.PRESERVE),
    ("  bonded   wearing  course ", t.RESURFACE),
    ("mill&overlay", t.RESURFACE),
    ("Mill & Overlay - BIKE LANE ONLY", t.PARTIAL),
    ("Patching, Patching", t.PATCH),
])
def test_dirty_and_multi_treatment_text(text, kind):
    assert t.kind(text) == kind


def test_unparsed_notes_are_work_like_notes_no_work_entry_came_from():
    s = {"notes": ["Under construction", "Merged with ss_id 12", "paved 2019 - was 45",
                   "TO BE PAVED IN 2026", "<Null>", "Road partially closed"],
         "work": [{"treatment": "Paving", "year": 2019, "source": "paved 2019 - was 45"}]}
    assert t.unparsed_notes(s) == ["Under construction", "Road partially closed"]


def city(rows):
    return {"surveys": [{"id": "2023"}, {"id": "2025"}],
            "segments": [{"scores": {"2023": a, "2025": b}, "work": w, "notes": n} for a, b, w, n in rows]}


def test_cohort_status():
    paved = {"scores": {}, "work": [{"treatment": "Mill & Overlay", "year": 2024}]}
    unknown = {"scores": {}, "work": [{"treatment": "Line striping", "year": 2024}]}
    undated = {"scores": {}, "work": [{"treatment": "Crack Seal", "year": None}]}
    noted = {"scores": {}, "work": [], "notes": ["Under construction"]}
    old = {"scores": {}, "work": [{"treatment": "Line striping", "year": 2018}]}
    clean = {"scores": {}, "work": []}
    assert network.cohort(paved, 2023, 2025) == "work"
    assert network.cohort(unknown, 2023, 2025) == "quarantined"
    assert network.cohort(undated, 2023, 2025) == "quarantined"
    assert network.cohort(noted, 2023, 2025) == "quarantined"
    assert network.cohort(old, 2023, 2025) == "untouched"
    assert network.cohort(clean, 2023, 2025) == "untouched"


def test_quarantined_rows_leave_the_baseline_and_are_counted():
    c = city([(50, 47, [], []),
              (60, 58, [], []),
              (40, 90, [{"treatment": "Paving TBD", "year": 2024}], []),
              (40, 92, [], ["under construction"])])
    p = network.compare(c, "2023", "2025")
    assert p.untouched == 2 and p.quarantined == 2
    assert p.median_change == pytest.approx(-2.5)
