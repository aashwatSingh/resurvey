"""python -m resurvey: run every check on the committed snapshots and print the results.

python -m resurvey run --segments town.csv --mapping mapping.json [--config config.json] [--out-dir DIR]
runs the same checks on any town's segments and writes diagnostics.json, review_queue.csv and, when
the input has geometry, review_queue.geojson."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

from . import checks, evaluate, export, ingest, network, plan

DATA = Path(__file__).resolve().parent.parent / "data"


def load(city: str) -> dict:
    return json.loads((DATA / f"{city}.json").read_text())


def summary() -> None:
    """The committed snapshots, printed. Bare python -m resurvey; its output never changes shape."""
    brookline, beverly = load("brookline"), load("beverly")

    print("Survey against survey: streets with no work on record")
    pairs = [network.compare(brookline, "2023", "2025", label="Brookline 2023 to 2025, as published"),
             network.compare(brookline, "2023", "2025", rescored=True,
                             label="Brookline 2023 (scored again) to 2025")]
    pairs += [network.compare(beverly, p.prev, p.now, label=f"Beverly {p.label}")
              for p in network.history(beverly)]
    for p in pairs:
        print(f"  {p.label:<42} {p.untouched:>5} streets  median {p.median_change:+5.1f}  "
              f"rose {p.share_risen:4.0%}  -> {p.verdict}")
        if p.bias is not None and p.sd is not None:
            print(f"  {'':<42} bias {p.bias:+5.2f}  sd {p.sd:5.2f}  "
                  f"95% limits {p.loa_low:+5.1f} to {p.loa_high:+5.1f}  "
                  f"beyond 5 pts {p.share_beyond_5:4.0%}  set aside {p.quarantined}")
            print(f"  {'':<42} expected {p.expected_change:+5.1f} +/- {p.drift_tolerance:g}  "
                  f"observed 5th-95th {p.p05:+5.1f} to {p.p95:+5.1f}  IQR {p.iqr:4.1f}  placeholders {p.sentinel}")
    for name, p in (("Brookline", pairs[0]), ("Beverly", pairs[-1])):
        j = p.join
        print(f"  join {name} {p.prev}->{p.now}: {j.matched} in both, {j.old_only} old-only, {j.new_only} new-only, "
              f"{j.duplicate_ids} repeated IDs ({j.duplicate_rows} rows), {j.missing_ids} with no ID, "
              f"rated area {j.area_prev:,.0f} -> {j.area_now:,.0f} sy")

    verdicts = checks.run(brookline)
    s = evaluate.score(brookline, verdicts)
    print("\nBrookline, street by street (2023 scored again, against 2025)")
    print(f"  flagged                 {s.flagged} of {s.segments}")
    for name, c in sorted(s.by_check.items()):
        print(f"    {name:<12} {c['flagged']:>4}  (reviewers adjusted {c['adjusted']}, looked at {c['reviewed']})")
    for status, n in sorted(s.by_status.items()):
        print(f"    {status:<26} {n:>4}")
    ind = s.independent_checks_only
    print(f"  reviewers adjusted      {s.adjusted}; Resurvey flagged {s.adjusted_flagged} of them "
          f"({ind.adjusted_flagged} without the rescore check)")
    print(f"  reviewers looked at     {s.reviewed}; Resurvey flagged {s.reviewed_flagged} of them "
          f"({ind.reviewed_flagged} without the rescore check)")
    print(f"  auto-carried scores     {s.proposals}; final column agrees on {s.proposals_final_agree}; "
          f"{s.proposals_matched} of the {s.proposals_adjusted} reviewers adjusted within 2 points")
    print(f"  flagged, never reviewed {s.flagged_unreviewed}")
    print(f"  treatment cost moved    reviewers ${s.reviewer_dollars:,.0f}; "
          f"Resurvey's proposals ${s.resurvey_dollars:,.0f}")
    print("  exposure by bucket      (PCI-band treatment exposure proxy, one delta per segment; not a paving budget)")
    for status, x in sorted(plan.exposure(verdicts).items()):
        print(f"    {status:<26} {x['segments']:>4}  savings ${x['savings']:>12,.0f}  shortfall ${x['shortfall']:>11,.0f}")
    cliffs = [v for v in verdicts if v.boundary_cliff]
    print(f"  boundary cliffs         {len(cliffs)} flags, ${sum(v.dollars_at_stake for v in cliffs):,.0f}")
    sw = evaluate.sensitivity(brookline)
    lo, hi = sw.range("flagged")
    ra, rb = sw.range("recall_all")
    ia, ib = sw.range("recall_independent")
    print(f"  thresholds +/-20%       flagged {lo}-{hi}; adjusted in queue {ra:.0%}-{rb:.0%} "
          f"({ia:.0%}-{ib:.0%} independent only)")
    print("\n  Largest flags no reviewer looked at:")
    for v in s.unreviewed[:8]:
        print(f"    ${v.dollars_at_stake:>9,.0f}  {v.name:<24} {v.before:5.1f} -> {v.now:5.1f}  "
              f"{', '.join(f.title for f in v.findings)}{f'  [cliff {v.cliff_edge:g}]' if v.boundary_cliff else ''}")


def _config(path: Path | None) -> checks.Config:
    if path is None:
        return checks.Config()
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise ingest.MappingError(f"config {path}: {e}") from None
    valid = [f.name for f in dataclasses.fields(checks.Config)]
    if not isinstance(raw, dict):
        raise ingest.MappingError("the config must be a JSON object of thresholds")
    unknown = sorted(set(raw) - set(valid))
    if unknown:
        raise ingest.MappingError(f"unknown config key(s) {', '.join(unknown)}; valid keys: {', '.join(valid)}")
    bad = [k for k, x in raw.items() if not isinstance(x, (int, float)) or isinstance(x, bool)]
    if bad:
        raise ingest.MappingError(f"config value(s) for {', '.join(bad)} must be numbers")
    return dataclasses.replace(checks.Config(), **{k: float(x) for k, x in raw.items()})


def run(args: argparse.Namespace) -> int:
    try:
        mapping = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise ingest.MappingError(f"mapping {args.mapping}: {e}") from None
    cfg = _config(args.config)
    try:
        snapshot = ingest.load(args.segments, mapping)
    except OSError as e:
        raise ingest.MappingError(f"segments {args.segments}: {e}") from None
    verdicts = checks.run(snapshot, cfg)
    inputs = {"segments": {"file": Path(args.segments).name, "sha256": export.sha256(args.segments)},
              "mapping": {"file": Path(args.mapping).name, "sha256": export.sha256(args.mapping)},
              "config": None if args.config is None else
              {"file": Path(args.config).name, "sha256": export.sha256(args.config)}}
    written = export.write(Path(args.out_dir), snapshot, verdicts, cfg, inputs)
    flagged = [v for v in verdicts if v.flagged]
    n = {b: sum(v.status == b for v in flagged) for b in (checks.AUTO_CARRY, checks.REVIEW_DATA_ANOMALY,
                                                         checks.REVIEW_AMBIGUOUS_METADATA)}
    town = snapshot["city"] or Path(args.segments).stem
    print(f"{town}: {len(snapshot['segments'])} rows, {len(verdicts)} rated in both surveys, {len(flagged)} flagged "
          f"({n[checks.AUTO_CARRY]} auto-carry, {n[checks.REVIEW_DATA_ANOMALY]} data anomaly, "
          f"{n[checks.REVIEW_AMBIGUOUS_METADATA]} ambiguous)")
    for name in written:
        print(f"  wrote {Path(args.out_dir) / name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if not argv:
        summary()
        return 0
    parser = argparse.ArgumentParser(prog="python -m resurvey",
                                     description="Post-survey QA for pavement condition scores.")
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="check any town's segments and write a review queue",
                       description="Check a town's segments against its work record and write diagnostics.json, "
                                   "review_queue.csv and (for GeoJSON input) review_queue.geojson.")
    r.add_argument("--segments", required=True, type=Path, help="segments as .csv or .geojson")
    r.add_argument("--mapping", required=True, type=Path, help="JSON column mapping (see examples/)")
    r.add_argument("--config", type=Path, help="JSON overrides for checks.Config thresholds")
    r.add_argument("--out-dir", default=Path("resurvey-out"), type=Path, help="where to write (default resurvey-out)")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except ingest.MappingError as e:
        print(f"resurvey: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
