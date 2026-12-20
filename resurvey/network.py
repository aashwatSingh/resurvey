"""Survey-level checks: does a whole survey agree with the one before it?

Streets with no work on record between two surveys should, as a group, get worse. If their
middle score rises instead, the second survey shows a systematic positive drift. That is an
observation, not a cause: a new scoring model, distresses counted differently, shadow or wet
pavement, and unlogged work can all produce it, and the data here can't tell them apart. Until
it's explained, every street-by-street comparison between the two is suspect. A survey whose
scores match the previous one on nearly every street was copied, not driven.

Agreement on the untouched streets is summarized Bland-Altman style: the mean change (bias), its
spread, and the 95% limits of agreement. Real aging is part of that change, so a small negative
bias is expected. The share moving more than 5 points is reported against D6433's 5-point
allowable error for a section PCI (the precision a survey's sample size is chosen for), not as
an official tolerance between surveys.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from . import treatments
from .checks import Survey, elapsed_years, valid_score

COPIED = "COPIED"
DRIFT = "SYSTEMATIC_POSITIVE_DRIFT"
CONSISTENT = "CONSISTENT"

CAUSES = {
    DRIFT: ("scoring model or method update between surveys",
            "crack sealing or patches counted differently as distress",
            "shadow, wet pavement or lighting at capture",
            "unlogged paving or maintenance",
            "segments re-cut or different lanes surveyed"),
    COPIED: ("scores carried forward instead of re-surveyed",
             "an export or join that repeated the earlier column"),
    CONSISTENT: (),
}


@dataclass
class PairCheck:
    prev: str
    now: str
    label: str
    untouched: int
    median_change: float
    share_risen: float          # share of untouched streets that rose at all
    share_risen_past_noise: float
    unchanged_ratio: float      # share of all paired streets whose score did not move (within eps)
    changes: list[float]
    copy_share: float = 0.98
    quarantined: int = 0        # no readable work, but unreadable or undated work on record
    invalid: int = 0            # NaN or out-of-range scores, left out
    elapsed_years: float = 0.0
    bias: float = 0.0           # mean change on untouched streets
    sd: float = 0.0
    loa_low: float = 0.0        # bias - 1.96 sd
    loa_high: float = 0.0       # bias + 1.96 sd
    share_beyond_5: float = 0.0  # untouched streets that moved more than 5 points either way

    @property
    def identical(self) -> bool:
        return self.unchanged_ratio >= self.copy_share

    @property
    def verdict(self) -> str:
        if self.identical:
            return COPIED
        # The median, not the mean (bias): untouched pavement ages slowly, so a typical street
        # that rises is the signal; a few unlogged failures drag the mean down without changing it.
        if self.median_change > 0:
            return DRIFT
        return CONSISTENT

    @property
    def plausible_causes(self) -> tuple[str, ...]:
        return CAUSES[self.verdict]


def cohort(segment: dict, start: int, end: int) -> str:
    """"work": readable work from the earlier survey's year through the later one's.
    "quarantined": none of that, but work on record that can't be read or dated, so the street
    can't stand for "no work". "untouched": the baseline cohort."""
    unreadable = bool(treatments.unparsed_notes(segment))
    for w in segment.get("work") or []:
        y, k = w.get("year"), treatments.kind(w.get("treatment"))
        if y is None:
            unreadable = True
        elif start <= y <= end:
            if k in (treatments.UNKNOWN_WORK, treatments.NONE):  # dated, but no readable treatment
                unreadable = True
            else:
                return "work"
    return "quarantined" if unreadable else "untouched"


def untouched(segment: dict, start: int, end: int) -> bool:
    """No work on record from the earlier survey's year through the later one's, readable or not."""
    return cohort(segment, start, end) == "untouched"


def _dates(snapshot: dict) -> dict:
    return {s["id"]: s.get("date") for s in snapshot.get("surveys", [])}


def compare(snapshot: dict, prev: str, now: str, rescored: bool = False, noise: float = 8.0,
            label: str | None = None, eps: float = 1e-6, copy_share: float = 0.98) -> PairCheck:
    start, end = int(prev), int(now)
    changes, same, total, quarantined, invalid = [], 0, 0, 0, 0
    for s in snapshot["segments"]:
        a = (s.get("rescored") or {}).get(prev) if rescored else s["scores"].get(prev)
        b = s["scores"].get(now)
        if a is None or b is None:
            continue
        if not (valid_score(a) and valid_score(b)):
            invalid += 1
            continue
        total += 1
        same += abs(a - b) <= eps
        status = cohort(s, start, end)
        if status == "untouched":
            changes.append(round(b - a, 2))
        quarantined += status == "quarantined"
    n = len(changes)
    bias = statistics.fmean(changes) if n else 0.0
    sd = statistics.stdev(changes) if n > 1 else 0.0
    dates = _dates(snapshot)
    return PairCheck(
        prev, now, label or f"{prev} to {now}", n,
        statistics.median(changes) if n else 0.0,
        sum(c > 0 for c in changes) / n if n else 0.0,
        sum(c > noise for c in changes) / n if n else 0.0,
        same / total if total else 0.0,
        changes,
        copy_share=copy_share, quarantined=quarantined, invalid=invalid,
        elapsed_years=elapsed_years(Survey(prev, start, dates.get(prev)), Survey(now, end, dates.get(now))),
        bias=bias, sd=sd, loa_low=bias - 1.96 * sd, loa_high=bias + 1.96 * sd,
        share_beyond_5=sum(abs(c) > 5 for c in changes) / n if n else 0.0,
    )


def history(snapshot: dict) -> list[PairCheck]:
    ids = [s["id"] for s in snapshot["surveys"]]
    return [compare(snapshot, a, b) for a, b in zip(ids, ids[1:])]
