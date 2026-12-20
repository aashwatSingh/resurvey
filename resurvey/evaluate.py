"""Scores Resurvey against what Brookline's reviewers did by hand.

Brookline's layer records its review: which segments were checked from photos, which were
"Reviewed & Adjusted", and the 2025 score each adjusted segment was given. Those columns
are the labels here. The checks never see them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import plan
from .checks import Verdict


@dataclass
class Score:
    segments: int = 0
    flagged: int = 0
    adjusted: int = 0             # segments the reviewers changed
    adjusted_flagged: int = 0     # ... that Resurvey flagged
    reviewed: int = 0             # segments the reviewers looked at, changed or not
    reviewed_flagged: int = 0
    flagged_unreviewed: int = 0   # flagged, never looked at by a reviewer
    proposals: int = 0            # scores Resurvey proposed
    proposals_matched: int = 0    # ... within 2 points of the reviewers' score
    by_check: dict = field(default_factory=dict)
    reviewer_dollars: float = 0.0   # plan dollars the reviewers' adjustments moved
    resurvey_dollars: float = 0.0   # plan dollars Resurvey's proposals move
    missed: list = field(default_factory=list)
    unreviewed: list = field(default_factory=list)


def labels(segment: dict) -> tuple[bool, bool, float | None]:
    r = segment.get("review") or {}
    adjusted = r.get("status") == "Reviewed & Adjusted"
    reviewed = bool(r.get("status") or r.get("photo_2023") or r.get("photo_2025"))
    return adjusted, reviewed, r.get("adjusted_2025")


def score(snapshot: dict, verdicts: list[Verdict]) -> Score:
    by_id = {s["id"]: s for s in snapshot["segments"]}
    s = Score(segments=len(verdicts))
    for v in verdicts:
        seg = by_id[v.id]
        adjusted, reviewed, value = labels(seg)
        s.flagged += v.flagged
        s.adjusted += adjusted
        s.adjusted_flagged += adjusted and v.flagged
        s.reviewed += reviewed
        s.reviewed_flagged += reviewed and v.flagged
        if v.flagged and not reviewed:
            s.flagged_unreviewed += 1
            s.unreviewed.append(v)
        if adjusted and not v.flagged:
            s.missed.append((v, value))
        if adjusted and value is not None:
            s.reviewer_dollars += abs(plan.cost(v.now, v.area_sy) - plan.cost(value, v.area_sy))
        for f in v.findings:
            c = s.by_check.setdefault(f.check, {"flagged": 0, "adjusted": 0, "reviewed": 0})
            c["flagged"] += 1
            c["adjusted"] += adjusted
            c["reviewed"] += reviewed
            if f.proposed is not None:
                s.proposals += 1
                if value is not None and abs(value - f.proposed) <= 2:
                    s.proposals_matched += 1
        if any(f.proposed is not None for f in v.findings):
            s.resurvey_dollars += v.dollars_at_stake
    s.unreviewed.sort(key=lambda v: -v.dollars_at_stake)
    return s
