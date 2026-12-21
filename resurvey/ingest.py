"""Reads any town's segments (CSV or GeoJSON) through a column mapping into the snapshot shape the
checks already use, so checks.run, network.compare and plan.exposure run on it unchanged.

A mapping is a JSON object (see examples/sample_mapping.json):

  town        optional label
  id          column with the segment ID (a blank cell is a row with no ID)
  name        optional column with a street name
  area        column, or {"column": ..., "unit": "sq_yd" | "sq_ft" | "sq_m"}; square yards by default
  surveys     two or more {"year": 2024, "date": "2024-06-20" (optional), "pci": column}
  rescored    optional {"year": ..., "pci": column}: a second scoring of that survey's photos
  work        optional list of {"treatment": column, "year": column, "after_survey": column (optional)}
  notes       optional list of free-text columns that may describe work

Nothing here reads or keeps a reviewer's columns: only the mapped columns are read.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

UNITS = {"sq_yd": 1.0, "sq_ft": 1 / 9, "sq_m": 1.19599}
KEYS = {"town", "id", "name", "area", "surveys", "rescored", "work", "notes"}
_TRUE, _FALSE = {"true", "t", "yes", "y", "1"}, {"false", "f", "no", "n", "0"}


class MappingError(ValueError):
    """The mapping or the input can't be read as described. The message says what to fix."""


def _blank(x) -> bool:
    return x is None or (isinstance(x, str) and x.strip() == "")


def _column(spec, what: str) -> str:
    if not isinstance(spec, str) or not spec.strip():
        raise MappingError(f"{what} must name a column")
    return spec


def validate(mapping: dict) -> dict:
    """The mapping, checked and normalized: every column it names, and how to read each one."""
    if not isinstance(mapping, dict):
        raise MappingError("the mapping must be a JSON object")
    unknown = sorted(set(mapping) - KEYS)
    if unknown:
        raise MappingError(f"unknown mapping key(s) {', '.join(unknown)}; valid keys: {', '.join(sorted(KEYS))}")
    if "id" not in mapping:
        raise MappingError("the mapping needs an id column")
    m = {"town": str(mapping.get("town") or ""), "id": _column(mapping["id"], "id"),
         "name": _column(mapping["name"], "name") if mapping.get("name") is not None else None}

    area = mapping.get("area")
    if area is None:
        raise MappingError("the mapping needs an area column")
    if isinstance(area, str):
        area = {"column": area}
    unit = area.get("unit", "sq_yd") if isinstance(area, dict) else None
    if unit not in UNITS:
        raise MappingError(f"area unit must be one of {', '.join(UNITS)}")
    m["area"] = (_column(area.get("column"), "area"), UNITS[unit])

    surveys = mapping.get("surveys")
    if not isinstance(surveys, list) or len(surveys) < 2:
        raise MappingError("the mapping needs at least two surveys")
    m["surveys"] = []
    for s in surveys:
        if not isinstance(s, dict) or not isinstance(s.get("year"), int) or isinstance(s.get("year"), bool):
            raise MappingError("each survey needs an integer year, e.g. {\"year\": 2024, \"pci\": \"PCI_2024\"}")
        if s.get("date") is not None and not str(s["date"]).startswith(str(s["year"])):
            raise MappingError(f"survey date {s['date']} is not in {s['year']}")
        m["surveys"].append({"id": str(s["year"]), "date": s.get("date"), "pci": _column(s.get("pci"), "survey pci")})
    m["surveys"].sort(key=lambda s: s["id"])
    if len({s["id"] for s in m["surveys"]}) != len(m["surveys"]):
        raise MappingError("two surveys share a year; Resurvey compares one survey a year")

    r = mapping.get("rescored")
    m["rescored"] = None
    if r is not None:
        if not isinstance(r, dict) or str(r.get("year")) not in {s["id"] for s in m["surveys"]}:
            raise MappingError("rescored needs the year of one of the surveys")
        m["rescored"] = (str(r["year"]), _column(r.get("pci"), "rescored pci"))

    m["work"] = []
    for w in mapping.get("work") or []:
        if not isinstance(w, dict):
            raise MappingError("each work entry maps treatment, year and (optionally) after_survey columns")
        m["work"].append({"treatment": _column(w.get("treatment"), "work treatment"),
                          "year": _column(w.get("year"), "work year"),
                          "after_survey": _column(w["after_survey"], "work after_survey")
                          if w.get("after_survey") is not None else None})
    m["notes"] = [_column(n, "notes") for n in mapping.get("notes") or []]
    return m


def columns(m: dict) -> list[str]:
    out = [m["id"], m["area"][0]] + ([m["name"]] if m["name"] else []) + [s["pci"] for s in m["surveys"]]
    out += [m["rescored"][1]] if m["rescored"] else []
    for w in m["work"]:
        out += [w["treatment"], w["year"]] + ([w["after_survey"]] if w["after_survey"] else [])
    return out + m["notes"]


def _rows(path: Path) -> tuple[list[dict], list[dict | None], set[str]]:
    """Rows as {column: value}, each row's geometry (GeoJSON only) and the columns present."""
    if path.suffix.lower() in (".geojson", ".json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("type") != "FeatureCollection":
            raise MappingError(f"{path.name} is not a GeoJSON FeatureCollection")
        feats = doc.get("features") or []
        props = [f.get("properties") or {} for f in feats]
        return props, [f.get("geometry") for f in feats], set().union(*map(set, props)) if props else set()
    if path.suffix.lower() != ".csv":
        raise MappingError(f"{path.name}: segments must be a .csv or .geojson file")
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        return rows, [None] * len(rows), set(reader.fieldnames or [])


def load(path, mapping: dict) -> dict:
    """The segments file read through the mapping, as a snapshot dict."""
    path = Path(path)
    m = validate(mapping)
    rows, geoms, present = _rows(path)
    missing = [c for c in columns(m) if c not in present]
    if missing:
        raise MappingError(f"{path.name} has no column {', '.join(dict.fromkeys(missing))}")
    unparsed: dict[str, int] = {}

    def number(row, col):
        x = row.get(col)
        if _blank(x):
            return None
        try:
            v = float(x) if not isinstance(x, bool) else None
        except (TypeError, ValueError):
            v = None
        if v is None or not math.isfinite(v):
            unparsed[col] = unparsed.get(col, 0) + 1  # text where a number belongs: read as no value
            return None
        return v

    def flag(row, col):
        x = row.get(col) if col else None
        if isinstance(x, bool):
            return x
        t = "" if _blank(x) else str(x).strip().lower()
        return True if t in _TRUE else False if t in _FALSE else None

    segments = []
    for row, geom in zip(rows, geoms):
        sid = None if _blank(row.get(m["id"])) else str(row[m["id"]]).strip()
        area = number(row, m["area"][0])
        seg = {"id": sid,
               "name": None if not m["name"] or _blank(row.get(m["name"])) else str(row[m["name"]]).strip(),
               "area_sy": None if area is None else area * m["area"][1],
               "scores": {s["id"]: number(row, s["pci"]) for s in m["surveys"]},
               "rescored": {}, "work": [], "notes": [], "utility": {}, "geometry": geom}
        if m["rescored"]:
            seg["rescored"][m["rescored"][0]] = number(row, m["rescored"][1])
        for w in m["work"]:
            t = row.get(w["treatment"])
            y = number(row, w["year"])
            if _blank(t) and y is None:
                continue  # an empty work slot, not work with no year
            seg["work"].append({"treatment": None if _blank(t) else str(t).strip(),
                                "year": None if y is None else int(y),
                                "after_survey": flag(row, w["after_survey"]), "source": None})
        seg["notes"] = [str(row[c]).strip() for c in m["notes"] if not _blank(row.get(c))]
        segments.append(seg)
    return {"city": m["town"], "surveys": [{"id": s["id"], "date": s["date"]} for s in m["surveys"]],
            "segments": segments, "ingest": {"rows": len(rows), "unparsed": dict(sorted(unparsed.items()))}}
