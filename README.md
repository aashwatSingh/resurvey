# Resurvey

**Roads don't heal on their own.** When a city scores its streets again, every street that got better needs a
reason: paving on record, or a scoring problem. Resurvey checks each change between two pavement surveys against
the work record before a paving plan uses it. It carries the changes the record explains and sends only the rest
to a person, with the reason and the plan dollars riding on the answer.

It runs on two public pavement layers from Massachusetts: Brookline's street layer (1,078 rated segments, with
the town's own reviewers' notes and adjustments) and Beverly's `streets_cyvl_update` (1,694 segments, scores
from 2017 to 2025).

Demo: <https://aashwatsingh.github.io/resurvey/>

## What it finds

| | |
|---|---|
| Brookline untouched streets that scored better in 2025 | **53%** as published, **28%** once the 2023 photos are scored again |
| Beverly untouched streets that rose 2024 → 2025 | **78%** (median +9.5); 2022 is a copy of 2021 on all 1,685 streets |
| Brookline segments flagged | **276 of 1,078** |
| Segments the reviewers adjusted by hand that are in the queue | **116 of 148** |
| Scores proposed from the work record that land within 2 points of the reviewers' | **67 of 81** |
| Flagged segments no reviewer opened | **67** (largest: Hammond St-01, 57.2 → 66.3, no paving on record, $305k) |

The checks never read a reviewer column; the tests make sure of it. The reviewers' work is used only as the
answer key.

## The checks

Survey against survey (`resurvey/network.py`): among streets with no work on record between two surveys, the
median change should be a small loss. A median gain means the second survey scores on a different scale, and a
change of exactly zero on every street means the survey was copied.

Street by street (`resurvey/checks.py`), on the last two surveys:

1. **Resurfaced after it was scored.** A new surface on record after the survey, or in its year with no date to
   say which. Carried at 100, or 98 a year on, the convention Brookline's reviewers used. *Proposes a score.*
2. **Paving on record, not on the road.** Resurfaced before the survey but still scored under 70. *Review.*
3. **Better, with no paving on record.** A rise past the scoring noise (+8; +15 with patching). *Review.*
4. **Fell faster than roads fall.** A drop past 15 points in two years; names gas or utility work when the record
   has some. *Review.*
5. **Two scores for the same photos.** The 2023 photos scored twice, more than 15 points apart. *Review.*

Each flag is priced with Brookline's treatment matrix (defer / routine / preventative / minor rehab / major rehab
at $0, $2, $45, $95, $160 per square yard): the difference in treatment cost between the score as surveyed and
the score proposed (or the score expected from ordinary aging).

## Run it

Python 3.10+, standard library only. Tests need `pytest` (`pip install -r requirements-dev.txt`).

```bash
python data/build_snapshot.py            # download both layers again (or --offline to rebuild from data/raw)
python -m resurvey                       # print the results
python -m resurvey.report                # rebuild index.html
python -m pytest -q                      # 40 tests
```

`data/brookline.json` and `data/beverly.json` are the normalized snapshots (fetched 2026-12-20) that every number
here comes from. Raw downloads go to `data/raw/`, which is not committed.

## Limits

- The thresholds come from Brookline's own untouched streets, and Resurvey is scored on the same town. A second
  town with reviewed data would test them properly.
- The reviewers' adjustments are one team's judgment. 32 of the adjustments Resurvey misses were set from the
  photos, all to round numbers like 40 or 50; nothing in the scores or the record gives those away.
- The two-scores check matches the reviewers' own photo list almost exactly (124 of 125), so it is probably the
  rule they used. Without it the other checks still find 91 of the 148 adjusted segments.
- Work is dated by year only, so paving in a survey's year is read as after it unless the record says otherwise.
- The public layers don't say who scored each survey. Beverly works with Cyvl; Brookline's layer counts potholes
  in a column named for Cyvl, but its vendor isn't confirmed.
- Beverly's layer has no work history beyond free-text notes, so only its survey-level checks run.

## Data and licenses

- Brookline: `Brookline_Streets_Master_09082025` FeatureServer on ArcGIS Online (public).
- Beverly: `streets_cyvl_update` FeatureServer on ArcGIS Online (public).
- Fonts: Public Sans and IBM Plex Mono, both under the SIL Open Font License (`assets/fonts/`).

Built by Aashwat Singh as an independent prototype. Not affiliated with Cyvl, Brookline or Beverly.
