# Resurvey

**Roads don't heal on their own.** When a new pavement survey lands, it has to be reconciled with the city's old
baseline before a paving plan uses it: every street that got better needs a reason. Resurvey is that post-survey
QA pass. It checks each change between two surveys against the work record, carries the scores that dated work
settles, and sends the rest to a person, sorted into data anomalies and records too ambiguous to decide, with the
reason and the plan dollars riding on the answer.

It runs on two public pavement layers from Massachusetts: Brookline's street layer (1,078 rated segments, with
the town's own reviewers' notes and adjustments) and Beverly's `streets_cyvl_update` (1,694 segments, scores
from 2017 to 2025).

Demo: <https://aashwatsingh.github.io/resurvey/>

## What it finds

| | |
|---|---|
| Brookline untouched streets that scored better in 2025 | **53%** as published, **28%** once the 2023 photos are scored again |
| Beverly untouched streets that rose 2024 → 2025 | **79%** (median +9.6, bias +11.0, 95% within −20.3 to +42.3); 2022 equals 2021 on 100% of 1,675 streets |
| Brookline segments flagged | **276 of 1,078**: 15 auto-carry, 243 data anomaly, 18 ambiguous record |
| Segments the reviewers adjusted by hand that are in the queue | **116 of 148** with every check; **91 of 148** with the independent checks only |
| Auto-carried scores that match the town's final 2025 column | **15 of 15** (the 6 a reviewer adjusted are all within 2 points) |
| Flagged segments no reviewer opened | **67** (largest: Hammond St-01, 57.2 → 66.3, no paving on record, $305k) |

The checks never read a reviewer column; the tests make sure of it. The reviewers' work is used only as the
answer key.

## The checks

Survey against survey (`resurvey/network.py`): among streets with no work on record between two surveys, the
median change should be a small loss. Streets whose work text or notes can't be read are set aside, not counted
as untouched. Each pair gets a Bland–Altman summary (bias, sd, 95% limits of agreement), the share that moved
more than 5 points, and a verdict that describes the numbers, not a cause:

- `SYSTEMATIC_POSITIVE_DRIFT`: the median untouched street rose. Possible causes to rule out are listed (a model
  or method update, sealing counted differently, capture conditions, unlogged work, re-cut segments).
- `COPIED`: at least 98% of untouched streets unchanged within a millionth of a point.
- `CONSISTENT`: neither.

5 points is a yardstick only. In ASTM D6433, ±5 PCI is the allowable error used to choose how many sample units
to inspect, not a tolerance between two surveys.

Street by street (`resurvey/checks.py`), on the last two surveys. Every flagged segment lands in one bucket, and
only `AUTO_CARRY` changes the score a plan uses:

| Check | Bucket |
|---|---|
| **Resurfaced after it was scored.** Dated work after the survey: carried at 100, 2 less a year since the work (Brookline's reviewers' convention). | `AUTO_CARRY` |
| **Paved the year it was scored.** Year-only work in the survey's year; the implied reset is shown, never applied. | `REVIEW_AMBIGUOUS_METADATA` |
| **Paving on record, not on the road.** Resurfaced before the survey, yet under 70 or more than 5 under a new surface. | `REVIEW_DATA_ANOMALY` |
| **Better, with no paving on record.** A rise past +8 (+15 with patching). | `REVIEW_DATA_ANOMALY` |
| **Fell faster than roads fall.** A drop past 5 + 4.2 × elapsed years (15 over Brookline's 2.37 years); names the starting band and any utility work. Rates per band are settings in `Config`. | `REVIEW_DATA_ANOMALY` |
| **Two scores for the same photos.** The 2023 photos scored twice, more than 15 apart. | `REVIEW_DATA_ANOMALY` |
| Guards: score outside 0–100 or not a number (anomaly); no area, unreadable work text, repeated ID (ambiguous). | either |

A segment that fails several checks goes to the strictest bucket. Each flag is priced with Brookline's treatment
matrix (defer / routine / preventative / minor rehab / major rehab at $0, $2, $45, $95, $160 per square yard, with
strict cutoffs above 90, 80, 65 and 45): `signed_cost_delta` is the treatment cost if the record holds (or ordinary
aging, for a drop) minus the cost as surveyed, so negative is savings and positive a shortfall; `distance_to_band`
is how close the score sits to a cutoff.

## Run it

Python 3.10+, standard library only. Tests need `pytest` (`pip install -r requirements-dev.txt`).

```bash
python data/build_snapshot.py            # download both layers again (or --offline to rebuild from data/raw)
python -m resurvey                       # print the results
python -m resurvey.report                # rebuild index.html
python -m pytest -q                      # run the tests
```

`data/brookline.json` and `data/beverly.json` are the normalized snapshots (fetched 2026-12-20) that every number
here comes from. Raw downloads go to `data/raw/`, which is not committed.

## Limits

- The thresholds come from Brookline's own untouched streets, and Resurvey is scored on the same town. A second
  town with reviewed data would test them properly.
- The reviewers' adjustments are one team's judgment. 32 of the adjustments Resurvey misses were set from the
  photos, all to round numbers like 40 or 50; nothing in the scores or the record gives those away.
- The two-scores check matches the reviewers' own photo list almost exactly (124 of 125), so it is probably the
  rule they used. Recall is reported both ways: 116 of 148 with every check, 91 of 148 without it.
- Most work is dated by year only (Brookline orders 37 of 1,191 work rows against the survey), so paving in a
  survey's year goes to a person rather than being guessed.
- The drop limit uses one aging rate for every band. Textbook curves fall faster once a road is cracked; on these
  towns' untouched streets they don't, so the rate is a setting, not a claim.
- The public layers don't say who scored each survey or with which model version. A drift or copy verdict
  describes the numbers; the causes listed are possibilities to rule out, not findings.
- Beverly's layer has no work history beyond free-text notes, so only its survey-level checks run, and streets
  whose notes mention work are left out of them.

## Data and licenses

- Brookline: `Brookline_Streets_Master_09082025` FeatureServer on ArcGIS Online (public).
- Beverly: `streets_cyvl_update` FeatureServer on ArcGIS Online (public).
- Fonts: Newsreader and IBM Plex Mono, both under the SIL Open Font License (`assets/fonts/`, license files alongside).

Built by Aashwat Singh as an independent prototype. Not affiliated with Cyvl, Brookline or Beverly.
