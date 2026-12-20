import pytest

from resurvey import treatments as t


@pytest.mark.parametrize("name,kind", [
    ("Mill & Overlay", t.RESURFACE),
    ("Bonded Wearing Course", t.RESURFACE),
    ("BWC/SAMI", t.RESURFACE),
    ("Full Depth Reclamation", t.RESURFACE),
    ("Full Depth Reconstruction", t.RESURFACE),
    ("Paving", t.RESURFACE),
    ("Mill & Overlay - HALF PAVE", t.PARTIAL),
    ("Mill & Overlay - PARTIAL", t.PARTIAL),
    ("Crack Seal", t.PRESERVE),
    ("Microsurfacing", t.PRESERVE),
    ("Patching", t.PATCH),
    ("Line striping", t.OTHER),
])
def test_kind(name, kind):
    assert t.kind(name) == kind


def test_every_treatment_in_the_data_is_known(brookline, beverly):
    names = {w["treatment"] for city in (brookline, beverly)
             for s in city["segments"] for w in s["work"]}
    assert names and all(t.kind(n) != t.OTHER for n in names), names


def test_reset_value():
    assert t.reset_value(2025, 2025) == 100
    assert t.reset_value(2024, 2025) == 98
    assert t.reset_value(2026, 2025) == 100


def test_reset_decay_rate_is_a_parameter():
    assert t.reset_value(2023, 2025, per_year=3.0) == 94
    assert t.reset_value(2026, 2025, per_year=3.0) == 100
