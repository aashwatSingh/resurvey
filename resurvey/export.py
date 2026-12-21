"""The artifacts python -m resurvey run writes: diagnostics.json (survey-level), review_queue.csv (one
row per flagged segment) and, when the input has geometry, review_queue.geojson for a GIS.

Every file is byte-for-byte repeatable: keys sorted, no timestamps, no absolute paths.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from . import checks, network, plan
from .checks import Config, Verdict

QUEUE_COLUMNS = ("segment_id", "name", "bucket", "findings", "prior_pci", "survey_pci", "reference_pci",
                 "reference_source", "signed_cost_delta", "abs_cost_delta", "boundary_cliff", "cliff_edge",
                 "area_sy", "detail", "reviewer_action", "approved_pci", "reviewer_initials", "reviewer_note")
# Free text from the input, the checks or a reviewer: quoted, and guarded against spreadsheet formulas.
TEXT_COLUMNS = ("segment_id", "name", "bucket", "findings", "reference_source", "detail", "reviewer_action",
                "reviewer_initials", "reviewer_note")
# Why a flag is priced at $0, as the reviewer workbench needs to know (checks._price prices these at $0).
# A placeholder or impossible score has no survey cost; the others can't be priced even with a score.
_ZERO = (("duplicate_id", "dup_id"), ("no_id", "missing_id"), ("no_area", "no_area"),
         ("sentinel_score", "sentinel"), ("invalid_score", "sentinel"))
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def reference_pci(v: Verdict, cfg: Config) -> tuple[Optional[float], Optional[str]]:
    """The score a flag is priced against, as checks._price chooses it: the highest score the record
    proposes or implies ("record"), else where the road would be had it simply aged since the earlier
    survey ("aged"). None when a score is missing or a placeholder."""
    if not (checks.valid_score(v.before) and checks.valid_score(v.now)):
        return None, None
    record = [f.proposed if f.proposed is not None else f.implied for f in v.findings]
    record = [x for x in record if x is not None]
    if record:
        return max(record), "record"
    return v.before - cfg.baseline_aging_per_year * v.elapsed_years, "aged"


def zero_reason(v: Verdict) -> Optional[str]:
    """None, or why the flag is priced at $0: "dup_id", "missing_id", "no_area" or "sentinel"."""
    found = {f.check for f in v.findings}
    return next((reason for check, reason in _ZERO if check in found), None)


def _num(x, places: int = 2):
    if x is None:
        return None
    r = round(float(x), places)
    return int(r) if r == int(r) else r


def score_value(x):
    """A score for the CSV and the page: two decimals, unless rounding would carry it across a strict
    treatment cutoff (an aged 90.0013 is Defer; 90.00 is Routine). Then it rounds away from the cutoff,
    so a score read back from the export is always priced in the band the pipeline priced."""
    if x is None:
        return None
    r = _num(x)
    if checks.valid_score(x) and plan.band(r) != plan.band(x):
        r = _num((math.floor if r > x else math.ceil)(x * 100) / 100)
    return r


def queue_rows(verdicts: list[Verdict], cfg: Config) -> list[dict]:
    """One row per flagged segment, largest dollar change first, then by segment ID."""
    rows = []
    for i, v in enumerate(verdicts):
        if not v.flagged:
            continue
        ref, source = reference_pci(v, cfg)
        rows.append({"_i": i,
            "segment_id": v.id or "", "name": v.name if v.name != v.id else "",
            "bucket": v.status, "findings": ";".join(f.check for f in v.findings),
            "prior_pci": score_value(v.before) if checks._number(v.before) else None,
            "survey_pci": score_value(v.now) if checks._number(v.now) else None,
            "reference_pci": score_value(ref), "reference_source": source or "",
            "signed_cost_delta": _num(v.signed_cost_delta, 0), "abs_cost_delta": _num(v.dollars_at_stake, 0),
            "boundary_cliff": v.boundary_cliff, "cliff_edge": _num(v.cliff_edge),
            "area_sy": _num(v.area_sy) if v.area_sy else None,
            "detail": " | ".join(f.detail for f in v.findings),
            # Untouched: a carry is applied as carried, a review waits for a person.
            "reviewer_action": "auto_carry" if v.status == checks.AUTO_CARRY else "pending",
            "approved_pci": score_value(ref) if v.status == checks.AUTO_CARRY else None,
            "reviewer_initials": "", "reviewer_note": "",
        })
    rows.sort(key=lambda r: (-r["abs_cost_delta"], r["segment_id"]))
    return rows


def _cell(col: str, x) -> str:
    if x is None:
        return ""
    if isinstance(x, bool):
        return "true" if x else "false"
    if col in TEXT_COLUMNS:
        s = str(x)
        return "'" + s if s.startswith(_FORMULA) else s
    return str(x)


def to_csv(rows: list[dict]) -> str:
    """RFC 4180: CRLF line ends, fields quoted when they hold a comma, quote or line break. Text
    columns that start like a formula get a leading ' ; numbers are written as plain numbers."""
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(QUEUE_COLUMNS)
    for r in rows:
        w.writerow([_cell(c, r.get(c)) for c in QUEUE_COLUMNS])
    return buf.getvalue()


def _pair(p: network.PairCheck) -> dict:
    keep = ("prev", "now", "label", "untouched", "median_change", "expected_change", "drift_tolerance", "p05",
            "p95", "iqr", "bias", "sd", "share_risen", "share_beyond_5", "sentinel", "invalid", "quarantined",
            "elapsed_years")
    out = {k: _num(getattr(p, k), 4) if isinstance(getattr(p, k), float) else getattr(p, k) for k in keep}
    out["verdict"] = p.verdict
    out["plausible_causes"] = list(p.plausible_causes)
    out["join"] = {k: _num(x, 4) if isinstance(x, float) else x for k, x in asdict(p.join).items()}
    out["join"]["area_change"] = _num(p.join.area_change, 4)
    return out


def diagnostics(snapshot: dict, verdicts: list[Verdict], cfg: Config, inputs: dict) -> dict:
    ids = [s["id"] for s in snapshot["surveys"]]
    pairs = [network.compare(snapshot, a, b, cfg=cfg) for a, b in zip(ids, ids[1:])]
    prev, now = ids[-2], ids[-1]
    if any((s.get("rescored") or {}).get(prev) is not None for s in snapshot["segments"]):
        pairs.append(network.compare(snapshot, prev, now, rescored=True, cfg=cfg,
                                     label=f"{prev} (scored again) to {now}"))
    flagged = [v for v in verdicts if v.flagged]
    buckets, found = {}, {}
    for v in flagged:
        buckets[v.status] = buckets.get(v.status, 0) + 1
        for f in v.findings:
            found[f.check] = found.get(f.check, 0) + 1
    cliffs = [v for v in flagged if v.boundary_cliff]
    exposure = {k: {"segments": x["segments"], "savings": _num(x["savings"], 0), "shortfall": _num(x["shortfall"], 0)}
                for k, x in plan.exposure(verdicts).items()}
    return {
        "town": snapshot.get("city") or "",
        "inputs": inputs,
        "config": {k: float(x) for k, x in asdict(cfg).items()},
        "surveys": snapshot["surveys"],
        "ingest": snapshot.get("ingest") or {},
        "pairs": [_pair(p) for p in pairs],
        "street_level": {
            "prev": prev, "now": now, "compared": len(verdicts), "flagged": len(flagged),
            "buckets": buckets, "checks": found,
            "exposure": exposure,  # one signed delta per flagged segment, never one per finding
            "boundary_cliffs": {"count": len(cliffs), "dollars": _num(sum(v.dollars_at_stake for v in cliffs), 0)},
        },
        "note": "Dollar figures are a PCI-band treatment exposure proxy, not a paving budget.",
    }


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(out_dir: Path, snapshot: dict, verdicts: list[Verdict], cfg: Config, inputs: dict) -> list[str]:
    """Write the artifacts; returns their names."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = queue_rows(verdicts, cfg)
    written = ["diagnostics.json", "review_queue.csv"]
    (out_dir / "review_queue.csv").write_bytes(to_csv(rows).encode("utf-8"))
    # checks.run keeps the segments rated in both surveys, in order: pair each verdict with its row's
    # geometry, so a repeated ID or a row with no ID still gets its own shape.
    prev, now = snapshot["surveys"][-2]["id"], snapshot["surveys"][-1]["id"]
    rated = [s for s in snapshot["segments"] if s["scores"].get(prev) is not None and s["scores"].get(now) is not None]
    geometry = [s.get("geometry") for s in rated]
    if any(geometry):
        feats = [{"type": "Feature", "geometry": geometry[r["_i"]],
                  "properties": {c: r[c] for c in QUEUE_COLUMNS}} for r in rows]
        (out_dir / "review_queue.geojson").write_text(
            json.dumps({"type": "FeatureCollection", "features": feats}, sort_keys=True, indent=1) + "\n",
            encoding="utf-8")
        written.append("review_queue.geojson")
    d = diagnostics(snapshot, verdicts, cfg, inputs)
    d["artifacts"] = written
    (out_dir / "diagnostics.json").write_text(json.dumps(d, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return written
