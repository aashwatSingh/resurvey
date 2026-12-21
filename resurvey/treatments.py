"""What a recorded treatment should do to a road's score."""

from __future__ import annotations

import re

RESURFACE = "resurface"  # a new wearing surface: the score should reset near 100
PARTIAL = "partial"      # part of the segment resurfaced: its score is a mix
PRESERVE = "preserve"    # crack seal, microsurfacing: slows decay, small or no rise
PATCH = "patch"          # potholes and patches filled: small rise at most
UNKNOWN_WORK = "unknown_work"  # text is there but can't be read, or the work is only planned
OTHER = UNKNOWN_WORK     # the old name: unrecognized work was never "no work"
NONE = "none"            # nothing on record

_EMPTY = {"", "<null>", "null", "none", "n/a", "na"}
# Planned or proposed work is not done work, whatever treatment it names.
_PLANNED = re.compile(r"\b(PLANNED|PROPOSED|TO BE|TBD|SCHEDULED|FUTURE)\b")
# Work-like words in a free-text note.
_WORK_HINT = re.compile(r"construct|closed|blocked|pav|mill|overlay|seal|patch|reclaim|resurf|trench|"
                        r"excavat|utility|gas main|water main|sewer", re.I)
_PLANNED_NOTE = re.compile(r"to be paved|planned|proposed", re.I)


def kind(treatment: str | None) -> str:
    """Classify a work-history string. Text naming several treatments takes the one that moves
    the score most (a partial pave stays partial). Text that can't be read is UNKNOWN_WORK."""
    if not isinstance(treatment, str) or treatment.strip().lower() in _EMPTY:
        return NONE
    t = " ".join(treatment.upper().split())
    if _PLANNED.search(t):
        return UNKNOWN_WORK
    if re.search(r"HALF|PARTIAL", t):
        return PARTIAL
    if re.search(r"MILL|OVERLAY|WEARING|BWC|RECLAM|RECONSTR|PAVING", t):
        # "Mill & Overlay - BIKE LANE ONLY": the travel lanes weren't paved.
        return PARTIAL if re.search(r"\bONLY\b|BIKE LANE|SHOULDER", t) else RESURFACE
    if re.search(r"CRACK|MICRO|SEAL", t):
        return PRESERVE
    if "PATCH" in t:
        return PATCH
    return UNKNOWN_WORK


def unparsed_notes(segment: dict) -> list[str]:
    """Free-text notes that read like work but that no work entry came from. Beverly's notes
    are its only work history; "Under construction" there is work Resurvey can't date."""
    sources = {w.get("source") for w in segment.get("work") or []}
    return [n for n in segment.get("notes") or []
            if kind(n) != NONE and n not in sources and not _PLANNED_NOTE.search(n) and _WORK_HINT.search(n)]


def reset_value(work_year: int, survey_year: int, per_year: float = 2.0) -> float:
    """The score a just-resurfaced road is carried at in a plan: 100 in its first season,
    `per_year` points less for each year since. The default 2 is the convention Brookline's
    reviewers used (98 for 2024 work, 100 for 2025 work, both against the 2025 survey), not a
    universal rate: a thin preservation overlay (BWC/SAMI, microsurfacing) can lose its new-surface
    score faster than a structural mill and overlay. Config.resurface_reset_decay_per_year sets it."""
    return 100.0 - per_year * max(0, survey_year - work_year)
