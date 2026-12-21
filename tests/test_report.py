"""The page is a build product: its numbers come from the pipeline and its data keeps a fixed shape."""

import json
import re
from pathlib import Path

import pytest

from resurvey import checks, evaluate, export, network, plan, report

ROOT = Path(__file__).resolve().parent.parent
BUCKETS = {checks.AUTO_CARRY, checks.REVIEW_DATA_ANOMALY, checks.REVIEW_AMBIGUOUS_METADATA}
STATES = {"ok", "proposed", "review", "ambiguous"}


@pytest.fixture(scope="module")
def page():
    return report.build()


@pytest.fixture(scope="module")
def data(page):
    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', page, re.S).group(1))


def test_committed_page_is_the_current_build(page):
    # A stale index.html is a stale number: rebuild with python -m resurvey.report.
    assert (ROOT / "index.html").read_text() == page


def test_map_contract(data):
    assert set(data) == {"segs", "queue", "W", "H", "bands", "sha", "town"}
    for s in data["segs"]:
        assert set(s) == {"i", "d", "s", "n", "b", "now"} and s["s"] in STATES


def test_queue_contract(data):
    for q in data["queue"]:
        assert {"i", "n", "b", "src", "pub", "now", "p", "band", "pband", "usd", "rev", "f", "w", "did",
                "note", "st", "sd", "db"} <= set(q)
        assert q["st"] in BUCKETS and q["rev"] == (q["st"] != checks.AUTO_CARRY)
        assert q["usd"] == abs(q["sd"])
        if q["st"] != checks.AUTO_CARRY:
            assert q["p"] == q["now"]                       # review never changes the plan's score
            assert all(f["p"] is None for f in q["f"])


def test_filters_match_states(page, data):
    used = {s["s"] for s in data["segs"]}
    buttons = set(re.findall(r'data-filter="(\w+)"', page))
    assert buttons == {"all"} | (used - {"ok"})


def test_headline_figures_come_from_the_pipeline(page, brookline):
    s = evaluate.score(brookline, checks.run(brookline))
    pub = network.compare(brookline, "2023", "2025")
    text = re.sub(r"\s+", " ", page)
    assert f"{s.adjusted_flagged} of {s.adjusted}" in text
    assert f"{s.independent_checks_only.adjusted_flagged} of {s.adjusted}" in text
    assert f"{s.proposals_final_agree} of {s.proposals}" in text
    assert f"{pub.bias:+.1f}".replace("-", "&minus;") in text
    for status, n in s.by_status.items():
        assert f'data-status="{status}">{n}<' in text


def test_copy_states_observations_not_causes(page):
    for claim in ("different scale", "never driven", "Different scales"):
        assert claim not in page
    assert "allowable error" in page   # ASTM D6433's 5 points is a sampling term, said so on the page


def test_readme_quotes_the_pipeline(brookline, beverly):
    readme = (ROOT / "README.md").read_text()
    s = evaluate.score(brookline, checks.run(brookline))
    b = {(p.prev, p.now): p for p in network.history(beverly)}[("2024", "2025")]
    for figure in (f"{s.flagged} of {s.segments:,}", f"{s.adjusted_flagged} of {s.adjusted}",
                   f"{s.independent_checks_only.adjusted_flagged} of {s.adjusted}",
                   f"{s.proposals_final_agree} of {s.proposals}",
                   f"{s.by_status[checks.AUTO_CARRY]} auto-carry",
                   f"{s.by_status[checks.REVIEW_DATA_ANOMALY]} data anomaly",
                   f"{s.by_status[checks.REVIEW_AMBIGUOUS_METADATA]} ambiguous record",
                   f"median {b.median_change:+.1f}", f"bias {b.bias:+.1f}"):
        assert figure in readme, figure


def _m2_figures(brookline, beverly):
    """The diagnostics added in the hardening pass, as the page and README quote them."""
    vs = checks.run(brookline)
    cliffs = [v for v in vs if v.boundary_cliff]
    sweep = evaluate.sensitivity(brookline)
    h = {(p.prev, p.now): p for p in network.history(beverly)}
    return vs, cliffs, sweep, h


def test_readme_quotes_the_new_diagnostics(brookline, beverly):
    readme = re.sub(r"\s+", " ", (ROOT / "README.md").read_text())
    vs, cliffs, sweep, h = _m2_figures(brookline, beverly)
    b, neg, j = h[("2024", "2025")], h[("2019", "2021")], h[("2024", "2025")].join
    lo, hi = sweep.range("flagged")
    pct = lambda x: round(100 * x)
    m = lambda x: f"{x:+.1f}".replace("-", "−")
    for figure in (f"**{len(cliffs)}** (${sum(v.dollars_at_stake for v in cliffs) / 1e6:.1f}M)",
                   f"flags **{lo}–{hi}**",
                   f"**{pct(sweep.range('recall_all')[0])}–{pct(sweep.range('recall_all')[1])}%**",
                   f"**{pct(sweep.range('recall_independent')[0])}–{pct(sweep.range('recall_independent')[1])}%**",
                   f"observed 5th–95th {m(b.p05)} to {m(b.p95)}", f"95% within {m(b.loa_low)} to {m(b.loa_high)}",
                   f"median {m(neg.median_change)} against {m(neg.expected_change)} expected",
                   f"{j.matched:,} in", f"{j.old_only} only in 2024", f"{j.new_only} only in 2025",
                   f"{j.duplicate_ids} repeated IDs", f"{j.missing_ids} rows with no ID",
                   "Low score despite recent paving", "PCI-band treatment exposure proxy"):
        assert figure in readme, figure
    assert neg.verdict == network.NEGATIVE_DRIFT
    assert "Paving on record, not on the road" not in readme


def test_page_quotes_the_new_diagnostics(page, data, brookline, beverly):
    text = re.sub(r"\s+", " ", page)
    vs, cliffs, sweep, h = _m2_figures(brookline, beverly)
    lo, hi = sweep.range("flagged")
    assert f"{len(cliffs)} flags ({report.money(sum(v.dollars_at_stake for v in cliffs))})" in text
    assert f"flags between {lo} and {hi}" in text
    assert "Systematic negative drift" in text and "PCI-band treatment exposure proxy" in text
    assert "Low score despite recent paving" in text and "Paving on record, not on the road" not in text
    assert "BWC/SAMI can lose condition faster" in text
    j = h[("2024", "2025")].join
    assert f"{j.missing_ids} rows with no ID" in text and f"{j.duplicate_ids} IDs on more than one row" in text
    tagged = {q["i"] for q in data["queue"] if q.get("cl") is not None}
    assert tagged == {v.id[:8] for v in cliffs}


# The reviewer workbench: the page prices decisions with plan.py's own bands and exports the same
# schema as python -m resurvey run.

JS = (ROOT / "resurvey" / "static" / "report.js").read_text()
ZERO_REASONS = {None, "sentinel", "dup_id", "missing_id", "no_area"}


def _js_list(name):
    m = re.search(rf"const {name} = \[(.*?)\];", JS, re.S)
    assert m, name
    return re.findall(r'"(\w+)"', m.group(1))


def _js_function(name):
    """The body of `function name(...) { ... }` in report.js, braces balanced."""
    start = JS.index(f"function {name}(")
    i = JS.index("{", start)
    depth = 0
    for j in range(i, len(JS)):
        depth += {"{": 1, "}": -1}.get(JS[j], 0)
        if depth == 0:
            return JS[i + 1:j]
    raise AssertionError(name)


def test_page_embeds_plan_bands_and_the_snapshot_hash(data, brookline):
    assert data["bands"] == {"cutoffs": [b.above for b in plan.BANDS[:-1]],
                             "rates": [b.unit_cost for b in plan.BANDS],
                             "names": [b.name for b in plan.BANDS]}
    canonical = json.dumps(brookline, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert data["sha"] == __import__("hashlib").sha256(canonical.encode("utf-8")).hexdigest()
    assert data["town"] == "brookline"


def test_queue_rows_carry_the_handoff_fields(data, brookline):
    cfg = checks.Config()
    vs = checks.run(brookline, cfg)
    by = {}
    for q in data["queue"]:
        assert {"id", "k", "a", "ref", "rs", "zr", "pb"} <= set(q)
        assert q["zr"] in ZERO_REASONS and q["rs"] in (None, "record", "aged")
        assert q["k"] not in by
        by[q["k"]] = q
        if q["zr"] is None and q["ref"] is not None and q["a"]:
            # The browser's accept-reference price is the pipeline's: same bands, same reference.
            assert abs(plan.signed_cost_delta(q["now"], q["ref"], q["a"]) - q["sd"]) <= 1
    assert len(by) == sum(v.flagged for v in vs)


def _js_number(x):
    return int(x) if isinstance(x, float) and x.is_integer() else x


def page_csv(data):
    """The untouched handoff CSV the browser builds from the page data, mirrored here line for line."""
    rows = []
    for q in data["queue"]:
        carried = q["st"] == checks.AUTO_CARRY
        rows.append({k: _js_number(x) for k, x in {
            "segment_id": q["id"], "name": "" if q["n"] == q["id"] else q["n"], "bucket": q["st"],
            "findings": ";".join(f["c"] for f in q["f"]), "prior_pci": q["pb"], "survey_pci": q["now"],
            "reference_pci": q["ref"], "reference_source": q["rs"] or "", "signed_cost_delta": q["sd"],
            "abs_cost_delta": q["usd"], "boundary_cliff": q["cl"] is not None, "cliff_edge": q["cl"],
            "area_sy": q["a"], "detail": " | ".join(f["d"] for f in q["f"]),
            "reviewer_action": "auto_carry" if carried else "pending",
            "approved_pci": q["ref"] if carried else None, "reviewer_initials": "", "reviewer_note": "",
        }.items()})
    rows.sort(key=lambda r: (-r["abs_cost_delta"], r["segment_id"]))
    return export.to_csv(rows)


def test_page_handoff_matches_the_cli_queue(data, brookline):
    cfg = checks.Config()
    assert page_csv(data) == export.to_csv(export.queue_rows(checks.run(brookline, cfg), cfg))


def test_report_js_columns_match_export():
    assert tuple(_js_list("COLUMNS")) == export.QUEUE_COLUMNS
    assert tuple(_js_list("TEXT")) == export.TEXT_COLUMNS


def test_report_js_prices_only_from_the_page_bands():
    body = _js_function("cost")
    assert "data.bands" in body
    for rate in (b.unit_cost for b in plan.BANDS):
        if rate:
            assert not re.search(rf"(?<![\w.]){rate}(?![\w.])", body), rate
    assert not re.search(r"(?<![\w.])(45|95|160)(?![\w.])", JS)   # nowhere else either


def test_report_js_knows_the_five_actions_and_zero_reasons():
    for word in ("auto_carry", "pending", "accept_reference", "keep_survey", "custom",
                 "sentinel", "dup_id", "missing_id", "no_area", "encodeURIComponent", "decodeURIComponent",
                 "history.replaceState", "localStorage"):
        assert f'{word}' in JS, word


def test_page_has_the_workbench_controls(page):
    for el in ('id="fcliff"', 'id="fsearch"', 'id="wstat"', 'id="winit"', 'id="wexport"', 'id="wfilt"',
               'id="wreset"'):
        assert el in page, el
