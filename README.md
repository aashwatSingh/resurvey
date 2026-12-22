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

![Resurvey's map of Brookline streets, with flagged streets in colour next to the review queue](.github/images/screenshot.jpg)

## Quickstart

Python 3.10+, standard library only. Run the checks on the synthetic sample town in `examples/`:

```bash
python -m resurvey run \
  --segments examples/sample_town.csv \
  --mapping examples/sample_mapping.json \
  --config examples/sample_config.json \
  --out-dir out
```

`out/` then holds `diagnostics.json` and `review_queue.csv`; point `--segments` at a `.geojson` file to get
`review_queue.geojson` for a GIS as well. [Another town](#another-town) covers the mapping.

`run` expects a flat one-row-per-segment CSV or GeoJSON with an area column; join relational PMS tables first, or
compute `length * width` into an area column, before running.

On the demo page, the queue is a reviewer workbench: filter by bucket, boundary cliffs or street, open a row to
accept the reference score, keep the survey or set a custom PCI with a note, and export the full handoff CSV
(every row, whatever the filters show; the same columns as `review_queue.csv`). Decisions are saved only in your
browser, tied to the snapshot, and the filters and open row are kept in the address so a view can be shared.

## What it finds

| | |
|---|---|
| Brookline untouched streets that scored better in 2025 | **53%** as published, **28%** once the 2023 photos are scored again |
| Beverly untouched streets that rose 2024 → 2025 | **79%** (median +9.6, bias +11.2, 95% within −19.2 to +41.5; observed 5th–95th −10.4 to +39.9); 2022 equals 2021 on 100% of 1,675 streets |
| Beverly 2019 → 2021 | **Systematic negative drift**, relative to the 1.3/yr default baseline: median −6.0 against −2.6 expected from aging (not a claim that the change is physically impossible) |
| Brookline segments flagged | **276 of 1,078**: 18 auto-carry, 240 data anomaly, 18 ambiguous record |
| Segments the reviewers adjusted by hand that are in the queue | **116 of 148** with every check; **91 of 148** with the independent checks only |
| Auto-carried scores that match the town's final 2025 column | **18 of 18** (8 of the 9 a reviewer adjusted are within 2 points) |
| Flagged segments no reviewer opened | **67** (largest: Hammond St-01, 57.2 → 66.3, no paving on record, $305k) |
| Boundary cliffs among the flags | **26** ($1.3M): the dollars hang on one cutoff within 2 points of the survey score; Hammond St-01 sits 1.3 over 65 |
| A one-at-a-time ±20% sensitivity check on Brookline | flags **241–348**; hand adjustments in the queue **73–84%** (**57–64%** independent checks only) |

On South St-05, the one carried score a reviewer moved by more than 2 points, the reviewer set 70 ("Not paved")
while the town's final column carries 100: a Mill & Overlay is on record after the survey. Resurvey carries 100
too. That reflects the same post-survey reset rule, not proof the reviewer was wrong.

The checks never read a reviewer column; the tests make sure of it. The reviewers' work is used only as the
answer key.

## The checks

Survey against survey (`resurvey/network.py`): among streets with no work on record between two surveys, the
median change should be a small loss: `baseline_aging_per_year` (1.3) points a year. Streets whose work text or
notes can't be read are set aside, not counted as untouched, and so are placeholder scores (0, −1, −999, −9999).
Each pair gets a Bland–Altman summary (bias, sd, 95% limits of agreement), the observed 5th and 95th percentiles
and IQR (changes skew: Brookline's median is +0.6 while its mean is −0.82), the share that moved more than 5
points, and a verdict that describes the numbers, not a cause:

- `SYSTEMATIC_POSITIVE_DRIFT`: the median untouched street sits more than `drift_tolerance` (3.0) above the
  expected aging. Possible causes to rule out are listed (a model or method update, sealing counted differently,
  capture conditions, unlogged work, re-cut segments).
- `SYSTEMATIC_NEGATIVE_DRIFT`: more than 3.0 below it. Flagged relative to the 1.3/yr default baseline, not a claim
  that the change is physically impossible: faster real deterioration than that baseline (harsher winters,
  freeze-thaw, heavier traffic) is listed first, ahead of a stricter scoring model.
- `COPIED`: at least 98% of untouched streets unchanged within a millionth of a point.
- `CONSISTENT`: none of these.

A join audit says whether the two surveys rate the same segments: IDs in both, in only one (splits, merges,
retirements), IDs on more than one row, rows with no ID, and the area each rates. Beverly 2024 → 2025: 1,621 in
both, 41 only in 2024, 7 only in 2025, 12 repeated IDs, 13 rows with no ID.

5 points is a yardstick only. In ASTM D6433, ±5 PCI is the allowable error used to choose how many sample units
to inspect, not a tolerance between two surveys.

Street by street (`resurvey/checks.py`), on the last two surveys. Every flagged segment lands in one bucket, and
only `AUTO_CARRY` changes the score a plan uses. The thresholds are Brookline-calibrated defaults, not universal
constants: each is a field of `checks.Config`, and `python -m resurvey run --config` overrides them for another town.

| Check | Bucket |
|---|---|
| **Resurfaced after it was scored.** Dated work after the survey: carried at 100, 2 less a year since the work (Brookline's reviewers' convention; thin treatments such as BWC/SAMI can decay faster, so `resurface_reset_decay_per_year` is a setting). | `AUTO_CARRY` |
| **Paved the year it was scored.** Year-only work in the survey's year; the implied reset is shown, never applied. | `REVIEW_AMBIGUOUS_METADATA` |
| **Low score despite recent paving.** Resurfaced before the survey, yet under 70 or more than 5 under a new surface (flags above 90 carry $0 in the treatment matrix because both scores fall in the Defer Maintenance ($0/sq yd) band). | `REVIEW_DATA_ANOMALY` |
| **Better, with no paving on record.** A rise past +8 (+15 with patching). | `REVIEW_DATA_ANOMALY` |
| **Fell faster than roads fall.** A drop past 5 + 4.2 × elapsed years (15 over Brookline's 2.37 years); names the starting band and any utility work. Rates per band are settings in `Config`. | `REVIEW_DATA_ANOMALY` |
| **Two scores for the same photos.** The 2023 photos scored twice, more than 15 apart. | `REVIEW_DATA_ANOMALY` |
| Guards: score outside 0–100 or not a number (anomaly); a placeholder score (0, −1, −999, −9999: possibly unrated, blocked or under construction), no area, unreadable work text, a repeated or missing ID (ambiguous). | either |

A segment that fails several checks lands in one bucket by three-tier precedence: data anomaly, then ambiguous
metadata, then auto-carry. One conditional exception: a baseline-only anomaly (two scores of the earlier photos that
disagree) yields only when the segment would otherwise be auto-carried (3 in Brookline), since the new surface
replaces that road. Without a carry it remains a full data anomaly (2 Brookline segments that also fail the
same-year check stay anomalies). Each
flagged segment is priced once, however many checks it fails, with Brookline's treatment matrix (defer / routine /
preventative / minor rehab / major rehab at $0, $2, $45, $95, $160 per square yard, with strict cutoffs above 90, 80,
65 and 45): `signed_cost_delta` is the treatment cost if the record holds (or ordinary aging, for a drop) minus the
cost as surveyed, so negative is savings and positive a shortfall. A repeated ID, a missing area or a placeholder is
priced at $0. `distance_to_band` is how close the score sits to a cutoff, and `boundary_cliff` marks a flag whose
dollars hang on one cutoff within `cliff_margin` (2) points of the survey score. These dollars are a PCI-band
treatment exposure proxy, not a capital-optimization paving budget.

`evaluate.sensitivity` is a one-at-a-time ±20% sensitivity check on Brookline: it moves each street-level threshold
20% down and up while holding the others, and reports the range of flags and recall (both ways). It shows how much
the results lean on the defaults, not that they transfer to another town.

## Run it

Python 3.10+, standard library only. Tests need `pytest` (`pip install -r requirements-dev.txt`).

```bash
python data/build_snapshot.py            # download both layers again (or --offline to rebuild from data/raw)
python -m resurvey                       # print the results
python -m resurvey.report                # rebuild index.html
python -m pytest -q                      # run the tests
```

The workbench has a separate browser check (51 checks in headless Chromium, including a byte-for-byte
comparison of its export with the CLI's `review_queue.csv`). It needs Playwright, which the runtime and the
pytest suite do not: `pip install playwright && playwright install chromium`, then
`python tests/browser/verify_ui.py`.

### Another town

`python -m resurvey run` takes any town's segments as CSV or GeoJSON, with a JSON mapping that names the columns:
segment ID, area (square yards, feet or meters), one PCI column per survey with its year and date, and optionally a
second scoring of a survey, work columns (treatment, year, after the survey or not) and free-text notes.

```bash
python -m resurvey run --segments examples/sample_town.csv --mapping examples/sample_mapping.json --out-dir out
```

`--config` takes a JSON object of `checks.Config` overrides (`examples/sample_config.json` raises the rise
tolerance). The run writes:

- `diagnostics.json`: every survey pair's drift verdict, quantiles and join audit; buckets and checks; exposure
  by bucket (one delta per segment); boundary cliffs; the resolved config and the inputs' SHA-256.
- `review_queue.csv`: one row per flagged segment, largest dollar change first, with its bucket, findings, prior,
  survey and reference scores (and whether the reference comes from the record or from aging), the signed and
  absolute cost delta, the boundary-cliff flag and cutoff, area and detail, then four reviewer columns:
  `reviewer_action` (`auto_carry` with the carried score as `approved_pci`, or `pending`), `approved_pci`,
  `reviewer_initials` and `reviewer_note`, which the demo page's handoff export fills in. Text cells that start
  like a formula get a leading `'`; numbers are left alone.
- `review_queue.geojson`, when the input has geometry: the same rows on their shapes, for a GIS.

The files are identical from run to run. `examples/sample_town.csv` is 15 made-up rows, one for each kind of flag.

`data/brookline.json` and `data/beverly.json` are the normalized snapshots (fetched 2026-12-20) that every number
here comes from. Raw downloads go to `data/raw/`, which is not committed.

## Limits

- The thresholds are Brookline-calibrated defaults, taken from Brookline's own untouched streets, and Resurvey is
  scored on the same town. A second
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
- Beverly's layer has no work history beyond free-text notes, so the page shows only its survey-level checks, and
  streets whose notes mention work are left out of them. Its street-level run is tested for the parsing alone
  ("PAVED 2026" carried, "to be paved" not counted as work, placeholders and repeated IDs sent to a person).

## Data and licenses

- Brookline: `Brookline_Streets_Master_09082025` FeatureServer on ArcGIS Online (public).
- Beverly: `streets_cyvl_update` FeatureServer on ArcGIS Online (public).
- Fonts: Newsreader and IBM Plex Mono, both under the SIL Open Font License (`assets/fonts/`, license files alongside).

Built by Aashwat Singh as an independent prototype. Not affiliated with Cyvl, Brookline or Beverly.
Built with [Claude Code](https://claude.com/claude-code).
