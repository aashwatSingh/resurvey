"""python -m resurvey run: any town's CSV or GeoJSON, a column mapping, three artifacts.
Bare python -m resurvey keeps printing exactly what it printed before."""

import csv
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from resurvey import checks, export, ingest, plan

ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "examples"


def _cli(*args, cwd=ROOT):
    return subprocess.run([sys.executable, "-m", "resurvey", *map(str, args)], cwd=cwd,
                          capture_output=True, text=True, encoding="utf-8")


def _run(out, segments=EX / "sample_town.csv", mapping=EX / "sample_mapping.json", *extra):
    r = _cli("run", "--segments", segments, "--mapping", mapping, "--out-dir", out, *extra)
    assert r.returncode == 0, r.stderr
    return r


def _queue(out):
    with open(out / "review_queue.csv", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_bare_command_prints_what_it_always_printed():
    r = _cli()
    assert r.returncode == 0, r.stderr
    assert r.stdout == (ROOT / "tests" / "fixtures" / "legacy_cli.txt").read_text(encoding="utf-8")


def test_sample_town_runs_end_to_end(tmp_path):
    _run(tmp_path)
    d = json.loads((tmp_path / "diagnostics.json").read_text())
    assert d["street_level"]["flagged"] == 13 and d["ingest"]["rows"] == 15
    assert d["street_level"]["buckets"] == {checks.AUTO_CARRY: 2, checks.REVIEW_DATA_ANOMALY: 5,
                                            checks.REVIEW_AMBIGUOUS_METADATA: 6}
    for check in ("gain", "drop", "rescored", "resurfaced", "same_year", "resurfaced_low",
                  "sentinel_score", "no_area", "duplicate_id", "no_id"):
        assert d["street_level"]["checks"].get(check), check
    assert d["street_level"]["boundary_cliffs"]["count"] == 1
    assert d["config"] == {k: float(v) for k, v in vars(checks.Config()).items()}
    assert [p["now"] for p in d["pairs"]] == ["2024", "2024"]  # as published, then scored again
    assert d["pairs"][0]["join"]["duplicate_ids"] == 1 and d["pairs"][0]["join"]["missing_ids"] == 1
    assert d["artifacts"] == ["diagnostics.json", "review_queue.csv"]  # a CSV has no geometry
    rows = _queue(tmp_path)
    assert len(rows) == 13 and list(rows[0]) == list(export.QUEUE_COLUMNS)
    deltas = [float(r["abs_cost_delta"]) for r in rows]
    assert deltas == sorted(deltas, reverse=True)
    pine = next(r for r in rows if r["name"] == "Pine St")
    assert (pine["bucket"], pine["reference_pci"], pine["reference_source"]) == (checks.AUTO_CARRY, "100", "record")
    assert float(pine["signed_cost_delta"]) < 0 and not pine["signed_cost_delta"].startswith("'")
    cedar = next(r for r in rows if r["name"] == "Cedar Ln")
    assert (cedar["boundary_cliff"], cedar["cliff_edge"], cedar["reference_source"]) == ("true", "65", "aged")
    sycamore = next(r for r in rows if r["name"] == "Sycamore Ave")
    assert sycamore["findings"] == "resurfaced_low" and sycamore["signed_cost_delta"] == "0"
    poplar = next(r for r in rows if r["name"] == "Poplar St")
    assert poplar["area_sy"] == "" and poplar["signed_cost_delta"] == "0"
    assert next(r for r in rows if r["name"] == "Chestnut St")["segment_id"] == ""


def test_runs_are_byte_for_byte_repeatable(tmp_path):
    _run(tmp_path / "a")
    _run(tmp_path / "b")
    for name in ("diagnostics.json", "review_queue.csv"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_config_overrides_a_threshold(tmp_path):
    _run(tmp_path, EX / "sample_town.csv", EX / "sample_mapping.json", "--config", EX / "sample_config.json")
    d = json.loads((tmp_path / "diagnostics.json").read_text())
    assert d["config"]["gain_tolerance"] == 12.0
    assert "Cedar Ln" not in {r["name"] for r in _queue(tmp_path)}  # +11 is under the raised tolerance
    assert d["street_level"]["flagged"] == 12


def test_geojson_input_also_writes_a_gis_handoff(tmp_path):
    _run(tmp_path, EX / "sample_town.geojson")
    d = json.loads((tmp_path / "diagnostics.json").read_text())
    assert d["artifacts"] == ["diagnostics.json", "review_queue.csv", "review_queue.geojson"]
    gj = json.loads((tmp_path / "review_queue.geojson").read_text())
    rows = _queue(tmp_path)
    assert gj["type"] == "FeatureCollection" and len(gj["features"]) == len(rows) == 2
    f = gj["features"][0]
    assert f["geometry"]["type"] == "LineString" and set(f["properties"]) == set(export.QUEUE_COLUMNS)
    assert isinstance(f["properties"]["signed_cost_delta"], (int, float))


@pytest.mark.parametrize("change, message", [
    (lambda m: m["surveys"][1].update(pci="PCI_2099"), "PCI_2099"),
    (lambda m: m.update(colour="x"), "colour"),
    (lambda m: m.update(surveys=m["surveys"][:1]), "two surveys"),
    (lambda m: m.pop("id"), "id"),
])
def test_a_bad_mapping_exits_2_and_says_why(tmp_path, change, message):
    m = json.loads((EX / "sample_mapping.json").read_text())
    change(m)
    p = tmp_path / "m.json"
    p.write_text(json.dumps(m))
    r = _cli("run", "--segments", EX / "sample_town.csv", "--mapping", p, "--out-dir", tmp_path / "out")
    assert r.returncode == 2 and message in r.stderr and "Traceback" not in r.stderr
    assert not (tmp_path / "out").exists()


def test_an_unknown_config_key_lists_the_valid_ones(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"gain_tol": 9}')
    r = _cli("run", "--segments", EX / "sample_town.csv", "--mapping", EX / "sample_mapping.json",
             "--config", p, "--out-dir", tmp_path / "out")
    assert r.returncode == 2 and "gain_tol" in r.stderr and "gain_tolerance" in r.stderr


def test_ingest_never_carries_a_review_column(tmp_path):
    snap = ingest.load(EX / "sample_town.csv", json.loads((EX / "sample_mapping.json").read_text()))
    assert all("review" not in s for s in snap["segments"])


def _brookline_csv(brookline, path):
    """Brookline's snapshot written out as a flat GIS export, the way another town would send it."""
    n = max(len(s["work"]) for s in brookline["segments"])
    cols = ["ID", "NAME", "AREA", "P2023", "R2023", "P2025"] + [f"{k}{i}" for i in range(n) for k in ("T", "Y", "A")]
    flag = {True: "true", False: "false", None: ""}
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for s in brookline["segments"]:
            val = lambda x: "" if x is None else repr(x)
            row = [s["id"] or "", s["name"] or "", val(s["area_sy"]), val(s["scores"].get("2023")),
                   val((s.get("rescored") or {}).get("2023")), val(s["scores"].get("2025"))]
            for i in range(n):
                wk = s["work"][i] if i < len(s["work"]) else {}
                row += [wk.get("treatment") or "", "" if wk.get("year") is None else wk["year"],
                        flag[wk.get("after_survey")]]
            w.writerow(row)
    dates = {x["id"]: x.get("date") for x in brookline["surveys"]}
    return {"town": "Brookline", "id": "ID", "name": "NAME", "area": {"column": "AREA", "unit": "sq_yd"},
            "surveys": [{"year": 2023, "date": dates["2023"], "pci": "P2023"},
                        {"year": 2025, "date": dates["2025"], "pci": "P2025"}],
            "rescored": {"year": 2023, "pci": "R2023"},
            "work": [{"treatment": f"T{i}", "year": f"Y{i}", "after_survey": f"A{i}"} for i in range(n)]}


def test_brookline_through_the_new_path_gives_the_same_answers(brookline, tmp_path):
    mapping = _brookline_csv(brookline, tmp_path / "b.csv")
    a = checks.run(brookline)
    b = checks.run(ingest.load(tmp_path / "b.csv", mapping))
    key = lambda vs: [(v.id, v.status, sorted(f.check for f in v.findings), round(v.signed_cost_delta, 6),
                       v.cliff_edge) for v in vs]
    assert key(a) == key(b)
    ea, eb = plan.exposure(a), plan.exposure(b)
    assert ea.keys() == eb.keys()
    for k in ea:
        assert ea[k] == pytest.approx(eb[k])


def test_reference_pci_reprices_every_flag(brookline, beverly):
    cfg = checks.Config()
    seen = 0
    for snap in (brookline, beverly):
        for v in checks.run(snap, cfg):
            if not v.flagged or not v.signed_cost_delta:
                continue
            ref, source = export.reference_pci(v, cfg)
            assert source in ("record", "aged")
            assert plan.signed_cost_delta(v.now, ref, v.area_sy) == pytest.approx(v.signed_cost_delta)
            seen += 1
    assert seen > 200


def test_text_cells_are_escaped_and_numbers_are_not():
    row = {c: "" for c in export.QUEUE_COLUMNS}
    row.update(segment_id="=1+1", name='Main St, "upper"', findings="gain", detail="-rose\nfast",
               signed_cost_delta=-1234, reference_pci=-5.5, boundary_cliff=False)
    out = list(csv.reader(io.StringIO(export.to_csv([row]), newline="")))
    got = dict(zip(out[0], out[1]))
    assert got["segment_id"] == "'=1+1" and got["name"] == 'Main St, "upper"' and got["detail"] == "'-rose\nfast"
    assert got["signed_cost_delta"] == "-1234" and got["reference_pci"] == "-5.5"
    assert got["boundary_cliff"] == "false"
    assert set(export.TEXT_COLUMNS) < set(export.QUEUE_COLUMNS)
    assert not {"signed_cost_delta", "abs_cost_delta", "survey_pci", "reference_pci"} & set(export.TEXT_COLUMNS)


def test_cli_prefills_the_reviewer_columns(tmp_path):
    _run(tmp_path)
    rows = _queue(tmp_path)
    assert list(rows[0])[-4:] == ["reviewer_action", "approved_pci", "reviewer_initials", "reviewer_note"]
    for r in rows:
        if r["bucket"] == checks.AUTO_CARRY:
            assert (r["reviewer_action"], r["approved_pci"]) == ("auto_carry", r["reference_pci"])
        else:
            assert (r["reviewer_action"], r["approved_pci"]) == ("pending", "")
        assert r["reviewer_initials"] == r["reviewer_note"] == ""


def test_zero_reasons(tmp_path):
    snap = ingest.load(EX / "sample_town.csv", json.loads((EX / "sample_mapping.json").read_text()))
    got = {v.name: export.zero_reason(v) for v in checks.run(snap) if v.flagged}
    assert got["Willow St"] == "dup_id" and got["Chestnut St"] == "missing_id"
    assert got["Poplar St"] == "no_area" and got["Hickory Dr"] == "sentinel"
    assert {n for n, z in got.items() if z} == {"Willow St", "Chestnut St", "Poplar St", "Hickory Dr"}


def test_readme_quickstart_runs(tmp_path):
    readme = (ROOT / "README.md").read_text()
    block = readme.split("## Quickstart", 1)[1].split("```bash", 1)[1].split("```", 1)[0]
    lines = block.strip().splitlines()
    assert len(lines) == 5
    args = " ".join(l.rstrip("\\ ").strip() for l in lines).split()
    assert args[:4] == ["python", "-m", "resurvey", "run"]
    args[args.index("--out-dir") + 1] = str(tmp_path)
    r = _cli(*args[3:])
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "review_queue.csv").exists()


def test_rounded_scores_never_change_the_treatment_band(brookline):
    # Carlton St-03's aged reference is 90.0013: Defer Maintenance. Rounded to 90.00 it would price as
    # Routine, and a reviewer accepting it in the browser would move $568 the pipeline never priced.
    assert export.score_value(90.00128678986995) == 90.01
    assert export.score_value(64.996) == 65.0 and export.score_value(65.004) == 65.01
    assert export.score_value(57.3805) == 57.38
    cfg = checks.Config()
    for r in export.queue_rows(checks.run(brookline, cfg), cfg):
        for col in ("prior_pci", "survey_pci", "reference_pci", "approved_pci"):
            assert r[col] is None or isinstance(r[col], (int, float))
    for v in checks.run(brookline, cfg):
        ref, _ = export.reference_pci(v, cfg)
        if v.flagged and ref is not None:
            assert plan.band(export.score_value(ref)) == plan.band(ref)
