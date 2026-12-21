"""Checks one road segment's change between two surveys against what its work record allows.

Roads don't heal on their own. Between two surveys a segment's score should fall a little,
unless work on record explains a rise; it should not fall faster than pavement does; and
two scores of the same photos should agree. Each check that fails returns a finding, and
each flagged segment lands in one bucket:

  AUTO_CARRY                 dated work after the survey settles the score; the only bucket
                             that proposes a score for the plan.
  REVIEW_DATA_ANOMALY        the scores don't add up (a rise with no work, a drop faster than
                             pavement, a rescore that disagrees, paving the survey didn't see).
  REVIEW_AMBIGUOUS_METADATA  the record can't say (same-year paving with no order, work text
                             that can't be read, a missing area, a repeated or missing ID, a placeholder
                             score such as 0 or -999).

A segment that fails several checks lands in one bucket, in this order: any other data anomaly,
then ambiguous metadata, then auto-carry, then a baseline-only anomaly (two scores of the earlier
survey's photos that disagree). The baseline-only anomaly is set aside only when the segment would
otherwise be auto-carried: post-survey paving replaces the road those photos show. Without a carry
it counts as a data anomaly like any other, ahead of ambiguous metadata.

Review findings carry the score the record implies and the dollars that ride on the answer,
but they never change the score a plan uses.

The checks read scores, survey dates, the work record and utility work. They never read a
reviewer's notes or adjustments: those are only used to score Resurvey (evaluate.py).
"""

from __future__ import annotations

import collections
import math
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from . import plan, treatments

# Every flagged segment lands in exactly one bucket. Only AUTO_CARRY changes the score a plan uses.
AUTO_CARRY = "AUTO_CARRY"                                # dated work after the survey settles the score
REVIEW_DATA_ANOMALY = "REVIEW_DATA_ANOMALY"              # the scores themselves don't add up
REVIEW_AMBIGUOUS_METADATA = "REVIEW_AMBIGUOUS_METADATA"  # the record can't say (order, text, area, ID)
_PRECEDENCE = (REVIEW_DATA_ANOMALY, REVIEW_AMBIGUOUS_METADATA, AUTO_CARRY)
# Anomalies about the earlier survey alone: superseded when post-survey work settles the score.
BASELINE_ONLY = frozenset({"rescored"})
# Findings that leave the dollars unknowable (which row? how big? what score?): priced at $0, so a
# repeated GIS row or a placeholder can't add treatment dollars to an export's totals.
UNPRICED = frozenset({"no_area", "duplicate_id", "no_id", "sentinel_score"})
# Placeholders GIS layers use for "no score": 0 (unrated, blocked, under construction), -1, -999, -9999.
SENTINELS = frozenset({0.0, -1.0, -999.0, -9999.0})


@dataclass(frozen=True)
class Config:
    """The checks' thresholds: Brookline-calibrated defaults, not universal constants. Each comment
    says where its value comes from; `python -m resurvey run --config` overrides any of them."""

    # Brookline, streets with no work on record, 2023 (scored again) to 2025: the middle
    # 80% changed by -13.9 to +5.6 points. A rise past +8 is more than the scoring noise.
    gain_tolerance: float = 8.0
    # Patching fills potholes and lifts a score a little; allow more before asking why.
    patched_gain_tolerance: float = 15.0
    # A fast drop is one past drop_noise + rate x elapsed years: about 15 points over Brookline's
    # 2.37 years (faster than the slowest 10% of its untouched streets), about 9 in one year. The
    # rate can differ by the band the road started in. It doesn't by default: textbook curves fall
    # faster once a road is cracked, but on Brookline's and Beverly's untouched streets the
    # 5th-percentile yearly change is no steeper below 65. The starting band is named in the finding.
    drop_noise: float = 5.0
    drop_rate_good: float = 4.2   # started above 80
    drop_rate_fair: float = 4.2   # above 65, up to 80
    drop_rate_poor: float = 4.2   # 65 or below
    # Two scores of the same photos, more than this apart, cannot both be right.
    rescore_tolerance: float = 15.0
    # A road resurfaced before the survey and scored this far below its reset value is flagged
    # (Check 3). Kept as is on purpose: of Brookline's 15 such flags scored above 90 (both scores in
    # the Defer Maintenance band at $0/sq yd, so they carry $0), reviewers adjusted 14 to the reset
    # and left none of those they opened.
    reset_margin: float = 5.0
    # A road resurfaced before the survey and still scored below this wasn't seen as paved.
    paved_floor: float = 70.0
    # A previous score this high means the road was already new at that survey.
    new_surface: float = 85.0
    # Expected loss per year for an untouched street (the same Brookline streets: -3.1 points over
    # 2.4 years, about 1.3 a year). Prices a review, and centers the survey-level drift band.
    baseline_aging_per_year: float = 1.3
    # Points a new surface loses per year in the score a plan carries: 100, then 98 a year on.
    # Brookline's reviewers' convention, not a universal rate: thin preservation overlays
    # (BWC/SAMI, microsurfacing) can fall faster than a structural mill and overlay.
    resurface_reset_decay_per_year: float = 2.0
    # Survey against survey: the median untouched street may sit this far either side of
    # -baseline_aging_per_year x elapsed years before it is called a systematic drift.
    drift_tolerance: float = 3.0
    # A flag whose dollars hang on one cutoff this close to the survey score is a boundary cliff.
    cliff_margin: float = 2.0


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
    status: Optional[str] = None       # the bucket; AUTO_CARRY when there's a proposal, else a review
    implied: Optional[float] = None    # what the record would imply if a person confirms it; never carried

    def __post_init__(self) -> None:
        if self.status is None:
            self.status = AUTO_CARRY if self.proposed is not None else REVIEW_DATA_ANOMALY
        if self.status not in _PRECEDENCE:
            raise ValueError(f"unknown status {self.status!r}")
        if (self.proposed is not None) != (self.status == AUTO_CARRY):
            raise ValueError("only an AUTO_CARRY finding proposes a score, and it must")

    @property
    def review(self) -> bool:
        return self.status != AUTO_CARRY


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
    dollars_at_stake: float = 0.0       # = abs_cost_delta
    elapsed_years: float = 0.0
    signed_cost_delta: float = 0.0      # negative: the survey over-budgets; positive: it under-budgets
    distance_to_band: Optional[float] = None  # the survey score's points to the nearest cost threshold
    start_band: str = ""                # the treatment band the road started the interval in
    cliff_edge: Optional[float] = None  # the one cutoff the dollars hang on, when it is within cliff_margin

    @property
    def change(self) -> float:
        return self.now - self.before

    @property
    def flagged(self) -> bool:
        return bool(self.findings)

    @property
    def needs_review(self) -> bool:
        return self.flagged and self.status != AUTO_CARRY

    @property
    def boundary_cliff(self) -> bool:
        return self.cliff_edge is not None

    @property
    def status(self) -> Optional[str]:
        """The one bucket the segment lands in: any other data anomaly, then ambiguous metadata, then
        auto-carry. A baseline-only anomaly is set aside only when the segment would otherwise be
        auto-carried; without a carry it is a data anomaly like any other."""
        carried = any(f.status == AUTO_CARRY for f in self.findings)
        live = [f for f in self.findings if not (carried and f.check in BASELINE_ONLY)]
        for s in _PRECEDENCE:
            if any(f.status == s for f in live):
                return s
        return None

    @property
    def proposed_score(self) -> Optional[float]:
        return self.plan_score if self.status == AUTO_CARRY else None

    @property
    def abs_cost_delta(self) -> float:
        return self.dollars_at_stake


def _number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def is_sentinel(x) -> bool:
    """A GIS placeholder for "no score" (False == 0, but a boolean is not a score)."""
    return _number(x) and x in SENTINELS


def valid_score(x) -> bool:
    return _number(x) and 0 <= x <= 100 and not is_sentinel(x)


def valid_area(x) -> bool:
    return _number(x) and x > 0


def elapsed_years(prev: Survey, now: Survey) -> float:
    """Years between two surveys: from their dates when both are known, else from their years."""
    try:
        return (date.fromisoformat(now.date) - date.fromisoformat(prev.date)).days / 365.25
    except (TypeError, ValueError):
        return float(now.year - prev.year)


def drop_threshold(start: float, years: float, cfg: Config) -> float:
    """The most a road that started at this score should lose in this many years."""
    rate = cfg.drop_rate_good if start > 80 else cfg.drop_rate_fair if start > 65 else cfg.drop_rate_poor
    return cfg.drop_noise + rate * years


def _work_in(segment: dict, start_year: int) -> list[dict]:
    return [w for w in segment.get("work", []) if w.get("year") and w["year"] >= start_year]


def _unreadable(segment: dict, start_year: int) -> list[str]:
    """Work on record Resurvey can't read or date: it could explain any change, so it is never
    read as "no work"."""
    out = []
    for w in segment.get("work") or []:
        k = treatments.kind(w.get("treatment"))
        if w.get("year") is None:
            out.append(f"{w.get('treatment') or 'work'} with no year")
        elif w["year"] >= start_year and k in (treatments.UNKNOWN_WORK, treatments.NONE):
            out.append(f"\u201c{w.get('treatment') or ''}\u201d in {w['year']}")
    return out + [f"\u201c{n}\u201d" for n in treatments.unparsed_notes(segment)]


def check(segment: dict, prev: Survey, now: Survey, cfg: Config = Config()) -> Verdict:
    published = segment["scores"].get(prev.id)
    rescored = (segment.get("rescored") or {}).get(prev.id)
    if not valid_score(rescored):
        rescored = None  # an unusable second scoring: fall back to the published one
    before = rescored if rescored is not None else published
    current = segment["scores"].get(now.id)
    area = segment.get("area_sy")
    v = Verdict(segment["id"], segment.get("name") or segment["id"] or "", area if valid_area(area) else 0.0,
                before, "scored again" if rescored is not None else "as published", current,
                elapsed_years=elapsed_years(prev, now))
    years = v.elapsed_years

    if not valid_area(area):
        v.findings.append(Finding(
            "no_area", "No area on record",
            "The segment has no usable area, so the plan dollars riding on it can't be priced.",
            status=REVIEW_AMBIGUOUS_METADATA))
    if is_sentinel(before) or is_sentinel(current):
        v.findings.append(Finding(
            "sentinel_score", "Placeholder score",
            f"Scores on record: {before!r} ({prev.id}) and {current!r} ({now.id}). A score of 0, -1, -999 or "
            "-9999 is a common GIS placeholder: possible unrated, blocked, or under-construction segment. "
            "It isn't priced or compared until someone confirms a real score.",
            status=REVIEW_AMBIGUOUS_METADATA))
        v.plan_score = current
        return v
    if not (valid_score(before) and valid_score(current)):
        v.findings.append(Finding(
            "invalid_score", "Score missing or out of range",
            f"Scores on record: {before!r} ({prev.id}) and {current!r} ({now.id}). A PCI runs from 0 to "
            "100; nothing else can be checked until the score is fixed.", status=REVIEW_DATA_ANOMALY))
        v.plan_score = current
        return v
    v.start_band = plan.band(before).name
    v.distance_to_band = plan.distance_to_band(current)

    if rescored is not None and published is not None and abs(rescored - published) > cfg.rescore_tolerance:
        v.findings.append(Finding(
            "rescored", "Two scores for the same photos",
            f"The {prev.id} survey scored it {published:.1f}; the same photos, scored again, "
            f"gave {rescored:.1f}. Every comparison with {prev.id} depends on which is right."))

    recent = _work_in(segment, prev.year)
    resurfaced = [w for w in recent if treatments.kind(w["treatment"]) == treatments.RESURFACE]
    partial = [w for w in recent if treatments.kind(w["treatment"]) == treatments.PARTIAL]
    patched = any(treatments.kind(w["treatment"]) == treatments.PATCH for w in recent)
    unreadable = _unreadable(segment, prev.year)

    if unreadable:
        v.findings.append(Finding(
            "unreadable_work", "Work on record that can't be read",
            f"On record: {'; '.join(unreadable)}. It may explain the change, so the change isn't "
            "judged until someone reads the record.", status=REVIEW_AMBIGUOUS_METADATA))

    if resurfaced:
        w = max(resurfaced, key=lambda w: w["year"])
        y, t = w["year"], w["treatment"]
        reset = treatments.reset_value(y, now.year, cfg.resurface_reset_decay_per_year)
        after = w.get("after_survey")
        if y > now.year or (y == now.year and after is True):
            # Paved after the survey drove by: the survey scored the road before the work.
            if current < reset - cfg.reset_margin:
                v.findings.append(Finding(
                    "resurfaced", "Resurfaced after it was scored",
                    f"{t} on record after the {now.id} survey. The survey's {current:.1f} is the road "
                    f"before the work; a new surface is carried at {reset:.0f}.", proposed=reset))
        elif y == now.year and after is None:
            # Paved in the survey's year with nothing to say which came first: never overwritten.
            if current < reset - cfg.reset_margin:
                v.findings.append(Finding(
                    "same_year", "Paved in the survey's year, order unknown",
                    f"{t} on record in {y}, the year of the survey, with no date to say which came first. "
                    f"The survey's {current:.1f} stands; if the work came after it, the plan should carry "
                    f"{reset:.0f}.", status=REVIEW_AMBIGUOUS_METADATA, implied=reset))
        elif y > prev.year or (y == prev.year and before < cfg.new_surface):
            # Paved before this survey: the score should already show it.
            if y == prev.year and current >= cfg.paved_floor:
                pass  # paved around the earlier survey, and the road looks it
            elif current < cfg.paved_floor:
                v.findings.append(Finding(
                    "not_seen", "Low score despite recent paving",
                    f"{t} on record in {y}, before this survey, but the road scored {current:.1f}. "
                    "The date, the extent of the work, or the work itself needs checking.", implied=reset))
            elif current < reset - cfg.reset_margin and y > prev.year:
                # Fires in the Defer Maintenance band too (a 2024 surface scored 92): both scores carry
                # $0/sq yd there, but the work's date or extent is still worth a look. See Config.reset_margin.
                v.findings.append(Finding(
                    "resurfaced_low", "Resurfaced before the survey, scored low",
                    f"{t} on record in {y}, before this survey, which scored it {current:.1f}. A surface "
                    f"that new is usually carried at {reset:.0f}, but the survey saw the road: its score "
                    "stands until someone checks the work's date and extent.", implied=reset))
    elif not partial and not unreadable:
        change = current - before
        tolerance = cfg.patched_gain_tolerance if patched else cfg.gain_tolerance
        if change > tolerance:
            work = "only patching" if patched else "no work"
            v.findings.append(Finding(
                "gain", "Better, with no paving on record",
                f"Rose {change:+.1f} points ({before:.1f} to {current:.1f}) with {work} on record. "
                "Roads don't heal: unrecorded paving, or a scoring artifact such as shadow or "
                "fewer photos."))
        limit = drop_threshold(before, years, cfg)
        if change < -limit:
            utility = _utility(segment, prev.year, now.year)
            v.findings.append(Finding(
                "drop", "Fell faster than roads fall",
                f"Fell {change:+.1f} points ({before:.1f} to {current:.1f}) in {years:.1f} years. A road "
                f"that starts in {v.start_band} is expected to lose at most about {limit:.0f} in that time.",
                explanation=utility))

    if any(f.status == AUTO_CARRY for f in v.findings):
        for f in v.findings:
            if f.check in BASELINE_ONLY:
                f.explanation = ("The paving after the survey replaces the road these photos show, so this "
                                 "doesn't change the score the paving sets.")
    _price(v, cfg)
    return v


def _utility(segment: dict, start: int, end: int) -> Optional[str]:
    u = segment.get("utility") or {}
    gas = u.get("gas_cip")
    if gas and start <= int(gas) <= end:
        return f"Gas main work on record in {gas}: trench patches can explain a real drop."
    if u.get("contractor") and u.get("contract_year") and start <= int(u["contract_year"]) <= end:
        return f"{u['contractor']} work on record in {u['contract_year']}."
    return None


def _price(v: Verdict, cfg: Config) -> None:
    """Only AUTO_CARRY changes the score the plan carries. Each flagged segment is priced once,
    against one reference score however many checks it fails: the highest score the record proposes
    or implies, or else where the road would be had it simply aged since the earlier survey.
    Signed: what the plan should budget minus what the survey's score budgets. A repeated ID, a
    missing area or a placeholder score is priced at $0."""
    v.cliff_edge = None
    if not (valid_score(v.before) and valid_score(v.now)):
        v.plan_score, v.signed_cost_delta, v.dollars_at_stake = v.now, 0.0, 0.0
        return
    record = [f.proposed if f.proposed is not None else f.implied for f in v.findings]
    record = [x for x in record if x is not None]
    v.plan_score = max(record) if v.status == AUTO_CARRY else v.now
    if any(f.check in UNPRICED for f in v.findings):
        v.signed_cost_delta, v.dollars_at_stake = 0.0, 0.0
        return
    if not v.findings:
        reference = v.now
    elif record:
        reference = max(record)
    else:
        reference = v.before - cfg.baseline_aging_per_year * v.elapsed_years
    v.signed_cost_delta = plan.signed_cost_delta(v.now, reference, v.area_sy)
    v.dollars_at_stake = abs(v.signed_cost_delta)
    if v.signed_cost_delta:
        v.cliff_edge = plan.cliff_edge(v.now, reference, cfg.cliff_margin)


def run(snapshot: dict, cfg: Config = Config()) -> list[Verdict]:
    surveys = [Survey(s["id"], int(s["id"]), s.get("date")) for s in snapshot["surveys"]]
    prev, now = surveys[-2], surveys[-1]
    ids = collections.Counter(s["id"] for s in snapshot["segments"])
    out = []
    for s in snapshot["segments"]:
        if s["scores"].get(prev.id) is None or s["scores"].get(now.id) is None:
            continue  # not rated in one of the surveys
        v = check(s, prev, now, cfg)
        if s["id"] is None:
            v.findings.append(Finding(
                "no_id", "No segment ID",
                f"The row has no segment ID ({ids[None]} rows in the layer have none), so its scores and work "
                "can't be tied to a segment from one survey to the next.", status=REVIEW_AMBIGUOUS_METADATA))
            _price(v, cfg)
        elif ids[s["id"]] > 1:
            v.findings.append(Finding(
                "duplicate_id", "Segment ID used more than once",
                f"{ids[s['id']]} rows share the ID {s['id']}, so scores and work can't be tied to one "
                "segment.", status=REVIEW_AMBIGUOUS_METADATA))
            _price(v, cfg)
        out.append(v)
    return out
