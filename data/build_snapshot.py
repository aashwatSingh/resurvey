"""Download two cities' public pavement layers and write the snapshots Resurvey reads.

    python data/build_snapshot.py            # download, then normalize
    python data/build_snapshot.py --offline  # normalize files already in data/raw/

The snapshots (data/brookline.json, data/beverly.json) are committed, so nothing else
needs the network. Every score and work record comes straight from the layer. Brookline's
review columns (what its consultant checked and changed) are kept apart, under "review",
and are used only to score Resurvey; the checks never read them.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"

LAYERS = {
    "brookline": "https://services5.arcgis.com/4nnVuHGKuOkLg4id/arcgis/rest/services/"
    "Brookline_Streets_Master_09082025/FeatureServer/0",
    "beverly": "https://services1.arcgis.com/IVwtHDf2UjOF6PcX/arcgis/rest/services/"
    "streets_cyvl_update/FeatureServer/0",
}
ITEMS = {
    "brookline": "https://www.arcgis.com/home/item.html?id=05d6cd856e3c4eabb34748da52be4422",
    "beverly": "https://www.arcgis.com/home/item.html?id=f4e9f7df4c9149cc9a8bb744f777e32a",
}
PAGE = 1000


def download(city: str) -> None:
    RAW.mkdir(exist_ok=True)
    features, offset = [], 0
    while True:
        query = urllib.parse.urlencode({
            "where": "1=1", "outFields": "*", "returnGeometry": "true", "outSR": 4326,
            "f": "geojson", "orderByFields": "OBJECTID",
            "resultOffset": offset, "resultRecordCount": PAGE,
        })
        with urllib.request.urlopen(f"{LAYERS[city]}/query?{query}", timeout=120) as resp:
            page = json.load(resp)["features"]
        features += page
        if len(page) < PAGE:
            break
        offset += PAGE
    out = {"type": "FeatureCollection", "fetched": date.today().isoformat(), "features": features}
    (RAW / f"{city}.geojson").write_text(json.dumps(out))
    print(f"{city}: {len(features)} features", file=sys.stderr)


def lines(geometry: dict | None) -> list[list[list[float]]]:
    """Polyline parts as [[lon, lat], ...], rounded to about a metre, repeats dropped."""
    if not geometry:
        return []
    parts = geometry["coordinates"]
    if geometry["type"] == "LineString":
        parts = [parts]
    out = []
    for part in parts:
        pts = []
        for lon, lat, *_ in part:
            p = [round(lon, 5), round(lat, 5)]
            if not pts or pts[-1] != p:
                pts.append(p)
        if len(pts) > 1:
            out.append(pts)
    return out


def num(v):
    return None if v in (None, "", " ") else float(v)


def text(v):
    v = (v or "").strip()
    return v or None


def brookline(raw: dict) -> dict:
    segments = []
    for f in raw["features"]:
        p = f["properties"]
        s23, s25 = num(p["Insp_PCI_2023_06_15"]), num(p["Insp_PCI_2025_10_27"])
        if s23 is None or s25 is None:
            continue  # private, state or unaccepted ways the town does not rate
        work = []
        for t, y in ((p["WkHst_Treatment"], p["WkHst_Yr"]), (p["PrevWkHst_Treatment"], p["PrevWkHst_Yr"])):
            if text(t):
                work.append({"treatment": text(t), "year": int(y) if y else None})
        after = {"Yes": True, "No": False}.get(p["PvdAfter2025Insp"])
        if after is not None:  # the layer's own "paved after the 2025 inspection" field
            # The field is about paving, so it belongs to the 2025 paving entry, if there is one.
            in_2025 = [w for w in work if w["year"] == 2025]
            paving = [w for w in in_2025 if not re.search(r"patch|crack", w["treatment"], re.I)]
            if paving or in_2025:
                (paving or in_2025)[0]["after_survey"] = after
        segments.append({
            "id": p["GlobalID"],
            "name": text(p["Seg_Name"]) or text(p["St_Name"]),
            "street": text(p["St_Name"]),
            "from": text(p["St_From"]),
            "to": text(p["St_To"]),
            "class": text(p["Func_Class"]),
            "area_sy": round(num(p["SY"]) or 0, 1),
            "scores": {"2023": s23, "2025": s25},
            "rescored": {"2023": num(p["Rev_2023_PCI_2025_12_15"])},
            "work": work,
            "utility": {"gas_cip": p["GasCIP"], "contractor": text(p["Contractor"]),
                        "contract_year": text(p["ContractYr"])},
            "geometry": lines(f["geometry"]),
            "review": {
                "status": text(p["PCIReview"]),
                "adjusted_2025": num(p["Adj_PCI_2025_10_27"]),
                "photo_2023": text(p["PCIReview_2023"]),
                "photo_2025": text(p["PCIReview_2025"]),
                "work_history": text(p["WkHst_Review"]),
                "notes": text(p["Notes"]),
                "repair_category": text(p["Repair_Cat"]),
                "final_2025": num(p["Adj_Rev_2025_PCI_2025_12_15"]),
            },
        })
    return {
        "city": "Brookline, MA",
        "layer": LAYERS["brookline"], "item": ITEMS["brookline"], "fetched": raw.get("fetched"),
        "surveys": [{"id": "2023", "date": "2023-06-15"}, {"id": "2025", "date": "2025-10-27"}],
        "rescore_note": "Rev_2023_PCI_2025_12_15: the 2023 survey scored again on 2025-12-15.",
        "segments": segments,
    }


NOTE = re.compile(r"(paved|crack ?seal)\s*(\d{4})", re.I)


def beverly(raw: dict) -> dict:
    years = ["2017", "2019", "2021", "2022", "2023", "2024", "2025"]
    segments = []
    for f in raw["features"]:
        p = f["properties"]
        scores = {y: num(p[f"pci_{y}"]) for y in years}
        work, planned = [], None
        for field in ("notes", "notes2021", "Notes_2024"):
            note = text(p[field])
            if not note:
                continue
            if m := re.search(r"to be paved in (\d{4})", note, re.I):
                planned = int(m.group(1))
                continue
            for kind, year in NOTE.findall(note):
                work.append({"treatment": "Paving" if kind.lower() == "paved" else "Crack Seal",
                             "year": int(year), "source": note})
        segments.append({
            "id": p["ASSET_ID"],
            "name": text(p["streetname"]),
            "from": text(p["fromstreetname"]),
            "to": text(p["tostreetname"]),
            "class": text(p["functional_class"]),
            "area_sy": round(num(p["area_sy"]) or 0, 1),
            "scores": scores,
            "work": work,
            "planned_paving": planned,
            "notes": [n for n in (text(p["notes"]), text(p["notes2021"]), text(p["Notes_2024"])) if n],
            "geometry": lines(f["geometry"]),
        })
    return {
        "city": "Beverly, MA",
        "layer": LAYERS["beverly"], "item": ITEMS["beverly"], "fetched": raw.get("fetched"),
        "surveys": [{"id": y, "date": None} for y in years],
        "segments": segments,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="use data/raw/*.geojson as they are")
    args = ap.parse_args()
    for city, build in (("brookline", brookline), ("beverly", beverly)):
        if not args.offline:
            download(city)
        raw = json.loads((RAW / f"{city}.geojson").read_text())
        snap = build(raw)
        (HERE / f"{city}.json").write_text(json.dumps(snap, separators=(",", ":")))
        print(f"{city}: {len(snap['segments'])} segments", file=sys.stderr)


if __name__ == "__main__":
    main()
