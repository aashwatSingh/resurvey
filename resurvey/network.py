"""Survey-level checks: does a whole survey agree with the one before it?

Streets with no work on record between two surveys should, as a group, get a little worse: about
baseline_aging_per_year (1.3) points a year. When their median change sits more than
drift_tolerance (3.0) above that, the second survey shows a systematic positive drift; more than
that below it, a systematic negative drift. Either is an observation, not a cause: a new scoring
model, distresses counted differently, capture conditions, unlogged work, or (for a fall) roads
really deteriorating faster than the baseline rate can all produce it, and the data here can't
tell them apart. Until it's explained, every street-by-street comparison between the two is
suspect. A survey whose scores match the previous one on nearly every street was copied, not driven.

Agreement on the untouched streets is summarized Bland-Altman style: the mean change (bias), its
spread, and the 95% limits of agreement. Survey changes are skewed (a few unlogged failures make a
long falling tail: Brookline's median is +0.6 while its mean is -0.82), so the non-parametric 5th
and 95th percentiles and the interquartile range are reported beside the normal limits. The share
moving more than 5 points is reported against D6433's 5-point allowable error for a section PCI
(the precision a survey's sample size is chosen for), not as an official tolerance between surveys.

join_audit says whether the two surveys rate the same segments: IDs in both, in only one (a
segment split, merged, retired or added), IDs on more than one row, rows with no ID, and the area each rates.
"""

from __future__ import annotations

import collections
import statistics
from dataclasses import dataclass
from typing import Optional

from . import treatments
from .checks import Config, Survey, elapsed_years, is_sentinel, valid_area, valid_score

COPIED = "COPIED"
DRIFT = "SYSTEMATIC_POSITIVE_DRIFT"
NEGATIVE_DRIFT = "SYSTEMATIC_NEGATIVE_DRIFT"
CONSISTENT = "CONSISTENT"

# {aging} is the configured baseline rate. A fall is listed with real deterioration first: the data
# can't tell a harsher-than-baseline road network from a stricter scoring model.
CAUSES = {
    NEGATIVE_DRIFT: ("faster local deterioration than the configured {aging:g}/yr baseline "
                     "(harsher winters, freeze-thaw cycles, heavier traffic or deferred maintenance)",
                     "scoring model or method update between surveys",
                     "distresses counted more strictly, or patches counted as distress",
                     "shadow, wet pavement or lighting at capture",
                     "unlogged utility cuts or trenching",
                     "segments re-cut or different lanes surveyed"),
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
    sentinel: int = 0           # placeholder scores (0, -1, -999, -9999), left out
    aging_per_year: float = 1.3
    expected_change: float = 0.0  # -aging_per_year x elapsed years
    drift_tolerance: float = 0.0
    p05: float = 0.0            # non-parametric spread of the untouched streets' change
    p95: float = 0.0
    iqr: float = 0.0
    join: Optional["JoinAudit"] = None

    @property
    def identical(self) -> bool:
        return self.unchanged_ratio >= self.copy_share

    @property
    def verdict(self) -> str:
        if self.identical:
            return COPIED
        # The median, not the mean (bias): a few unlogged failures drag the mean down without
        # moving the typical street, and the typical street is the signal.
        if self.median_change > self.expected_change + self.drift_tolerance:
            return DRIFT
        if self.median_change < self.expected_change - self.drift_tolerance:
            return NEGATIVE_DRIFT
        return CONSISTENT

    @property
    def plausible_causes(self) -> tuple[str, ...]:
        return tuple(c.format(aging=self.aging_per_year) for c in CAUSES[self.verdict])


@dataclass(frozen=True)
class JoinAudit:
    matched: int          # IDs rated in both surveys
    old_only: int         # rated in the earlier survey only: retired, merged or re-cut
    new_only: int         # rated in the later survey only: added or split out
    duplicate_ids: int    # IDs on more than one row of the layer
    duplicate_rows: int   # rows carrying those IDs
    missing_ids: int      # rows with no ID at all: they can't be joined
    area_prev: float      # square yards rated in the earlier survey
    area_now: float

    @property
    def area_change(self) -> float:
        return self.area_now - self.area_prev


def join_audit(snapshot: dict, prev: str, now: str) -> JoinAudit:
    rows = snapshot["segments"]
    keyed = [s for s in rows if s.get("id") is not None]  # a row with no ID can't be joined
    old = {s["id"] for s in keyed if s["scores"].get(prev) is not None}
    new = {s["id"] for s in keyed if s["scores"].get(now) is not None}
    counts = collections.Counter(s["id"] for s in keyed)

    def area(y):
        return sum(s["area_sy"] for s in rows
                   if s["scores"].get(y) is not None and valid_area(s.get("area_sy")))
    return JoinAudit(len(old & new), len(old - new), len(new - old),
                     sum(n > 1 for n in counts.values()), sum(n for n in counts.values() if n > 1),
                     len(rows) - len(keyed), area(prev), area(now))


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


def _quantiles(xs: list[float], n: int) -> list[float]:
    return statistics.quantiles(xs, n=n, method="inclusive") if len(xs) > 1 else [xs[0] if xs else 0.0] * (n - 1)


def compare(snapshot: dict, prev: str, now: str, rescored: bool = False, noise: float = 8.0,
            label: str | None = None, eps: float = 1e-6, copy_share: float = 0.98,
            cfg: Config = Config()) -> PairCheck:
    start, end = int(prev), int(now)
    changes, same, total, quarantined, invalid, sentinel = [], 0, 0, 0, 0, 0
    for s in snapshot["segments"]:
        a = (s.get("rescored") or {}).get(prev) if rescored else s["scores"].get(prev)
        b = s["scores"].get(now)
        if a is None or b is None:
            continue
        if is_sentinel(a) or is_sentinel(b):
            sentinel += 1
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
    years = elapsed_years(Survey(prev, start, dates.get(prev)), Survey(now, end, dates.get(now)))
    q20, q4 = _quantiles(changes, 20), _quantiles(changes, 4)
    return PairCheck(
        prev, now, label or f"{prev} to {now}", n,
        statistics.median(changes) if n else 0.0,
        sum(c > 0 for c in changes) / n if n else 0.0,
        sum(c > noise for c in changes) / n if n else 0.0,
        same / total if total else 0.0,
        changes,
        copy_share=copy_share, quarantined=quarantined, invalid=invalid, elapsed_years=years,
        bias=bias, sd=sd, loa_low=bias - 1.96 * sd, loa_high=bias + 1.96 * sd,
        share_beyond_5=sum(abs(c) > 5 for c in changes) / n if n else 0.0,
        sentinel=sentinel, aging_per_year=cfg.baseline_aging_per_year,
        expected_change=-cfg.baseline_aging_per_year * years, drift_tolerance=cfg.drift_tolerance,
        p05=q20[0], p95=q20[-1], iqr=q4[2] - q4[0], join=join_audit(snapshot, prev, now),
    )


def history(snapshot: dict, cfg: Config = Config()) -> list[PairCheck]:
    ids = [s["id"] for s in snapshot["surveys"]]
    return [compare(snapshot, a, b, cfg=cfg) for a, b in zip(ids, ids[1:])]
