"""What a recorded treatment should do to a road's score."""

from __future__ import annotations

import re

RESURFACE = "resurface"  # a new wearing surface: the score should reset near 100
PARTIAL = "partial"      # part of the segment resurfaced: its score is a mix
PRESERVE = "preserve"    # crack seal, microsurfacing: slows decay, small or no rise
PATCH = "patch"          # potholes and patches filled: small rise at most
OTHER = "other"


def kind(treatment: str) -> str:
    t = treatment.upper()
    if re.search(r"HALF|PARTIAL", t):
        return PARTIAL
    if re.search(r"MILL|OVERLAY|WEARING|BWC|RECLAM|RECONSTR|PAVING", t):
        return RESURFACE
    if re.search(r"CRACK|MICRO|SEAL", t):
        return PRESERVE
    if "PATCH" in t:
        return PATCH
    return OTHER


def reset_value(work_year: int, survey_year: int) -> float:
    """The score a just-resurfaced road is carried at in a plan: 100 in its first season,
    2 points less for each year since. This is the convention Brookline's reviewers used
    (98 for 2024 work, 100 for 2025 work, both against the 2025 survey)."""
    return 100.0 - 2.0 * max(0, survey_year - work_year)
