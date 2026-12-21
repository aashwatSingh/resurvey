"""Scores Resurvey against what Brookline's reviewers did by hand.

Brookline's layer records its review: which segments were checked from photos, which were
"Reviewed & Adjusted", and the 2025 score each adjusted segment was given. Those columns
are the labels here. The checks never see them.

Recall is reported twice. The two-scores check ("rescored") flags the segments whose 2023 photos
were scored twice and disagree, and that is almost exactly the list the reviewers opened, so it
mirrors their own filter. `independent_checks_only` leaves it out.
"""

from __future__ import annotations

import dataclasses
from dataclasses import asdict, dataclass, field
from typing import Optional

from . import checks, plan
from .checks import AUTO_CARRY, Config, Verdict

MIRRORS_REVIEWERS = frozenset({"rescored"})
# The street-level thresholds the sweep moves, one at a time. "drop_rate" moves all three band rates.
SWEEP_FIELDS = ("gain_tolerance", "patched_gain_tolerance", "drop_noise", "drop_rate", "rescore_tolerance",
                "reset_margin", "paved_floor", "new_surface")
_DROP_RATES = ("drop_rate_good", "drop_rate_fair", "drop_rate_poor")


@dataclass
class Recall:
    adjusted: int = 0
    adjusted_flagged: int = 0
    reviewed: int = 0
    reviewed_flagged: int = 0

    @property
    def recall_adjusted(self) -> float:
        return self.adjusted_flagged / self.adjusted if self.adjusted else 0.0

    @property
    def recall_reviewed(self) -> float:
        return self.reviewed_flagged / self.reviewed if self.reviewed else 0.0

    def add(self, adjusted: bool, reviewed: bool, flagged: bool) -> None:
        self.adjusted += adjusted
        self.adjusted_flagged += adjusted and flagged
        self.reviewed += reviewed
        self.reviewed_flagged += reviewed and flagged

    def as_dict(self) -> dict:
        return {**asdict(self), "recall_adjusted": self.recall_adjusted, "recall_reviewed": self.recall_reviewed}


@dataclass
class Score:
    segments: int = 0
    flagged: int = 0
    adjusted: int = 0             # segments the reviewers changed
    adjusted_flagged: int = 0     # ... that Resurvey flagged
    reviewed: int = 0             # segments the reviewers looked at, changed or not
    reviewed_flagged: int = 0
    flagged_unreviewed: int = 0   # flagged, never looked at by a reviewer
    proposals: int = 0            # segments auto-carried at a proposed score (AUTO_CARRY)
    proposals_adjusted: int = 0   # ... that the reviewers adjusted by hand
    proposals_matched: int = 0    # ... of those, within 2 points of the reviewers' score
    proposals_final_agree: int = 0  # auto-carried scores within 2 points of the town's final column
    by_check: dict = field(default_factory=dict)
    by_status: dict = field(default_factory=dict)  # flagged segments per decision bucket
    reviewer_dollars: float = 0.0   # plan dollars the reviewers' adjustments moved
    resurvey_dollars: float = 0.0   # plan dollars Resurvey's auto-carried scores move
    missed: list = field(default_factory=list)
    unreviewed: list = field(default_factory=list)
    all_checks: Recall = field(default_factory=Recall)
    independent_checks_only: Recall = field(default_factory=Recall)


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
        s.all_checks.add(adjusted, reviewed, v.flagged)
        s.independent_checks_only.add(adjusted, reviewed,
                                       any(f.check not in MIRRORS_REVIEWERS for f in v.findings))
        for f in v.findings:
            c = s.by_check.setdefault(f.check, {"flagged": 0, "adjusted": 0, "reviewed": 0})
            c["flagged"] += 1
            c["adjusted"] += adjusted
            c["reviewed"] += reviewed
        if v.flagged:
            s.by_status[v.status] = s.by_status.get(v.status, 0) + 1
        if v.status == AUTO_CARRY:
            s.proposals += 1
            s.resurvey_dollars += v.dollars_at_stake
            # Only an adjusted segment has a reviewer's score; elsewhere the column repeats the survey.
            if adjusted and value is not None:
                s.proposals_adjusted += 1
                s.proposals_matched += abs(value - v.proposed_score) <= 2
            final = (seg.get("review") or {}).get("final_2025")
            s.proposals_final_agree += final is not None and abs(final - v.proposed_score) <= 2
    s.unreviewed.sort(key=lambda v: -v.dollars_at_stake)
    return s


@dataclass
class SweepRun:
    field: Optional[str]        # None for the baseline
    factor: float
    cfg: Config
    flagged: int
    recall_all: float           # adjusted segments flagged, every check
    recall_independent: float   # ... without the check that mirrors the reviewers' photo list


@dataclass
class Sweep:
    baseline: SweepRun
    runs: list[SweepRun]

    def range(self, metric: str) -> tuple[float, float]:
        xs = [getattr(r, metric) for r in [self.baseline, *self.runs]]
        return min(xs), max(xs)


def _run(snapshot: dict, name: Optional[str], factor: float, cfg: Config) -> SweepRun:
    s = score(snapshot, checks.run(snapshot, cfg))
    return SweepRun(name, factor, cfg, s.flagged, s.all_checks.recall_adjusted,
                    s.independent_checks_only.recall_adjusted)


def sensitivity(snapshot: dict, cfg: Config = Config(), factor: float = 0.2,
                fields: tuple[str, ...] = SWEEP_FIELDS) -> Sweep:
    """A one-at-a-time ±20% sensitivity check on Brookline (with the default factor): move each
    threshold down and up by `factor`, alone, and score each run against the reviewers. A narrow
    range says the headline doesn't hang on one tuned default; a wide one names the setting it hangs
    on. It doesn't show that the defaults transfer to another town."""
    runs = []
    for name in fields:
        for f in (round(1 - factor, 6), round(1 + factor, 6)):
            keys = _DROP_RATES if name == "drop_rate" else (name,)
            moved = dataclasses.replace(cfg, **{k: getattr(cfg, k) * f for k in keys})
            runs.append(_run(snapshot, name, f, moved))
    return Sweep(_run(snapshot, None, 1.0, cfg), runs)
