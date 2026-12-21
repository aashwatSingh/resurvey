"""The page is a build product: its numbers come from the pipeline and its data keeps a fixed shape."""

import json
import re
from pathlib import Path

import pytest

from resurvey import checks, evaluate, network, report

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
    assert set(data) == {"segs", "queue", "W", "H"}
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
