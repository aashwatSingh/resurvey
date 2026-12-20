"""Checks one road segment's change between two surveys against what its work record allows.

Roads don't heal on their own. Between two surveys a segment's score should fall a little,
unless work on record explains a rise; it should not fall faster than pavement does; and
two scores of the same photos should agree. Each check that fails returns a finding. A
finding either proposes the score the plan should carry (when the record settles it) or
sends the segment to a person, with the reason and the dollars that ride on the answer.

The checks read scores, survey dates, the work record and utility work. They never read a
reviewer's notes or adjustments: those are only used to score Resurvey (evaluate.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from . import plan, treatments


@dataclass(frozen=True)
class Config:
    # Brookline, streets with no work on record, 2023 (scored again) to 2025: the middle
    # 80% changed by -13.9 to +5.6 points. A rise past +8 is more than the scoring noise.
    gain_tolerance: float = 8.0
    # Patching fills potholes and lifts a score a little; allow more before asking why.
    patched_gain_tolerance: float = 15.0
    # A fall past 15 points in about two years is faster than the slowest 10% of streets.
    drop_tolerance: float = -15.0
    # Two scores of the same photos, more than this apart, cannot both be right.
    rescore_tolerance: float = 15.0
    # A resurfaced road scored this far below its reset value is carried at the reset value.
    reset_margin: float = 5.0
    # A road resurfaced before the survey and still scored below this wasn't seen as paved.
    paved_floor: float = 70.0
    # A previous score this high means the road was already new at that survey.
    new_surface: float = 85.0
    # Expected loss per year for an untouched street (the same Brookline streets: -3.1
    # points over 2.4 years, about 1.3 a year). Used only to price a review.
    decay_per_year: float = 1.3


@dataclass(frozen=True)
class Survey:
    id: str
    year: int
    date: Optional[str] = None


@dataclass
class Finding:
    check: str
    title: str
    detail: str
    proposed: Optional[float] = None  # the score the plan should carry, when the record settles it
    explanation: Optional[str] = None  # something on record that may explain it

    @property
    def review(self) -> bool:
        return self.proposed is None


@dataclass
class Verdict:
    id: str
    name: str
    area_sy: float
    before: float
    before_source: str  # "scored again" or "as published"
    now: float
    findings: list[Finding] = field(default_factory=list)
    plan_score: float = 0.0
    dollars_at_stake: float = 0.0

    @property
    def change(self) -> float:
        return self.now - self.before

    @property
    def flagged(self) -> bool:
        return bool(self.findings)

    @property
    def needs_review(self) -> bool:
        return any(f.review for f in self.findings)


def _work_in(segment: dict, start_year: int) -> list[dict]:
    return [w for w in segment.get("work", []) if w.get("year") and w["year"] >= start_year]


def check(segment: dict, prev: Survey, now: Survey, cfg: Config = Config()) -> Verdict:
    published = segment["scores"][prev.id]
    rescored = (segment.get("rescored") or {}).get(prev.id)
    before = rescored if rescored is not None else published
    current = segment["scores"][now.id]
    v = Verdict(segment["id"], segment.get("name") or segment["id"], segment.get("area_sy") or 0.0,
                before, "scored again" if rescored is not None else "as published", current)
    years = now.year - prev.year

    if rescored is not None and abs(rescored - published) > cfg.rescore_tolerance:
        v.findings.append(Finding(
            "rescored", "Two scores for the same photos",
            f"The {prev.id} survey scored it {published:.1f}; the same photos, scored again, "
            f"gave {rescored:.1f}. Every comparison with {prev.id} depends on which is right."))

    recent = _work_in(segment, prev.year)
    resurfaced = [w for w in recent if treatments.kind(w["treatment"]) == treatments.RESURFACE]
    partial = [w for w in recent if treatments.kind(w["treatment"]) == treatments.PARTIAL]
    patched = any(treatments.kind(w["treatment"]) == treatments.PATCH for w in recent)

    if resurfaced:
        w = max(resurfaced, key=lambda w: w["year"])
        y, t = w["year"], w["treatment"]
        reset = treatments.reset_value(y, now.year)
        after = w.get("after_survey")
        if y > now.year or (y == now.year and after is not False):
            # Paved after the survey drove by, or in the survey's year with no date to say which.
            if current < reset - cfg.reset_margin:
                when = ("after the survey" if after or y > now.year
                        else f"in {y}; the record gives the year only")
                v.findings.append(Finding(
                    "resurfaced", "Resurfaced after it was scored",
                    f"{t} on record {when}. The survey's {current:.1f} is the road before the work; "
                    f"a new surface is carried at {reset:.0f}.", proposed=reset))
        elif y > prev.year or (y == prev.year and before < cfg.new_surface):
            # Paved before this survey: the score should already show it.
            if y == prev.year and current >= cfg.paved_floor:
                pass  # paved around the earlier survey, and the road looks it
            elif current < cfg.paved_floor:
                v.findings.append(Finding(
                    "not_seen", "Paving on record, not on the road",
                    f"{t} on record in {y}, before this survey, but the road scored {current:.1f}. "
                    "The date, the extent of the work, or the work itself needs checking."))
            elif current < reset - cfg.reset_margin and y > prev.year:
                v.findings.append(Finding(
                    "resurfaced", "Resurfaced, scored below a new surface",
                    f"{t} on record in {y}. Scored {current:.1f}; a surface that new is carried at "
                    f"{reset:.0f}.", proposed=reset))
    elif not partial:
        change = current - before
        tolerance = cfg.patched_gain_tolerance if patched else cfg.gain_tolerance
        if change > tolerance:
            work = "only patching" if patched else "no work"
            v.findings.append(Finding(
                "gain", "Better, with no paving on record",
                f"Rose {change:+.1f} points ({before:.1f} to {current:.1f}) with {work} on record. "
                "Roads don't heal: unrecorded paving, or a scoring artifact such as shadow or "
                "fewer photos."))
        if change < cfg.drop_tolerance:
            utility = _utility(segment, prev.year, now.year)
            v.findings.append(Finding(
                "drop", "Fell faster than roads fall",
                f"Fell {change:+.1f} points ({before:.1f} to {current:.1f}) in about {years} years.",
                explanation=utility))

    _price(v, years, cfg)
    return v


def _utility(segment: dict, start: int, end: int) -> Optional[str]:
    u = segment.get("utility") or {}
    gas = u.get("gas_cip")
    if gas and start <= int(gas) <= end:
        return f"Gas main work on record in {gas}: trench patches can explain a real drop."
    if u.get("contractor") and u.get("contract_year") and start <= int(u["contract_year"]) <= end:
        return f"{u['contractor']} work on record in {u['contract_year']}."
    return None


def _price(v: Verdict, years: int, cfg: Config) -> None:
    """The plan carries the proposed score when there is one. A review is priced by how much
    the plan would change if the road had simply aged since the earlier survey."""
    proposed = [f.proposed for f in v.findings if f.proposed is not None]
    v.plan_score = max(proposed) if proposed else v.now
    if proposed:
        v.dollars_at_stake = abs(plan.cost(v.now, v.area_sy) - plan.cost(v.plan_score, v.area_sy))
    elif v.findings:
        aged = v.before - cfg.decay_per_year * years
        v.dollars_at_stake = abs(plan.cost(v.now, v.area_sy) - plan.cost(aged, v.area_sy))


def run(snapshot: dict, cfg: Config = Config()) -> list[Verdict]:
    surveys = [Survey(s["id"], int(s["id"]), s.get("date")) for s in snapshot["surveys"]]
    prev, now = surveys[-2], surveys[-1]
    return [check(s, prev, now, cfg) for s in snapshot["segments"]
            if s["scores"].get(prev.id) is not None and s["scores"].get(now.id) is not None]
