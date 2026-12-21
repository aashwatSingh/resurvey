"""python -m resurvey.report: build index.html from the committed snapshots.

Every number on the page is computed here from data/*.json, so the page cannot drift from
the code. CSS and JavaScript live in resurvey/static/ and are inlined: the page is one file
plus its fonts.
"""

from __future__ import annotations

import collections
import hashlib
import html
import json
import math
from pathlib import Path

from . import checks, evaluate, export, network, plan, treatments
from .__main__ import load

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
REPO = "https://github.com/aashwatSingh/resurvey"

e = html.escape


def pct(x: float) -> str:
    return f"{round(100 * x)}%"


def money(x: float) -> str:
    if x < 0:
        return "&minus;" + money(-x)
    if x >= 1e6:
        return f"${x / 1e6:.1f}M"
    if x >= 1e3:
        return f"${round(x / 1e3):,}k"
    return f"${round(x):,}"


def signed(x: float, digits: int = 1) -> str:
    return f"{x:+.{digits}f}".replace("-", "&minus;")


VERDICT = {network.DRIFT: ("Systematic positive drift", "drift"),
           network.NEGATIVE_DRIFT: ("Systematic negative drift", "drift"),
           network.CONSISTENT: ("Consistent", "consistent"),
           network.COPIED: ("Copied", "copied")}
STATE = {checks.AUTO_CARRY: "proposed", checks.REVIEW_DATA_ANOMALY: "review",
         checks.REVIEW_AMBIGUOUS_METADATA: "ambiguous"}
RESURFACING = ("resurfaced", "same_year", "not_seen", "resurfaced_low")
# Plain names for the thresholds the sensitivity sweep moves.
SWEEP_NAMES = {"gain_tolerance": "the rise tolerance", "patched_gain_tolerance": "the rise tolerance with patching",
               "drop_noise": "the drop noise", "drop_rate": "the drop rate", "rescore_tolerance": "the two-scores tolerance",
               "reset_margin": "the reset margin", "paved_floor": "the paved floor", "new_surface": "the new-surface score"}
PROXY = ("Dollar figures are a PCI-band treatment exposure proxy (Brookline&rsquo;s treatment matrix times area), "
         "not a capital-optimization paving budget.")


# ---------------------------------------------------------------- charts

def strip(p: network.PairCheck, title: str, note: str) -> str:
    """Histogram of score change for streets with no work on record. Bars right of zero
    (got better) in the accent; left of zero (got worse, as roads do) in gray."""
    lo, hi, w = -40, 40, 2
    bins = collections.Counter()
    for c in p.changes:
        c = max(lo, min(hi - 0.001, c))
        bins[math.floor(c / w) * w] += 1
    peak = max(bins.values())
    W, H, pad = 320, 120, 18
    bw = W / ((hi - lo) / w)
    bars = []
    for b in range(lo, hi, w):
        n = bins.get(b, 0)
        if not n:
            continue
        h = (H - pad) * n / peak
        x = (b - lo) / (hi - lo) * W
        cls = "up" if b >= 0 else "down"
        label = f"{n} streets changed {b:+d} to {b + w:+d}"
        bars.append(f'<rect class="{cls}" x="{x + 1:.1f}" y="{H - pad - h:.1f}" width="{bw - 2:.1f}" '
                    f'height="{h:.1f}" rx="1.5"><title>{label}</title></rect>')
    zero = (0 - lo) / (hi - lo) * W
    med = (max(lo, min(hi, p.median_change)) - lo) / (hi - lo) * W
    ticks = "".join(f'<text x="{(t - lo) / (hi - lo) * W:.1f}" y="{H - 2}" text-anchor="middle">{t:+d}</text>'
                    if t else f'<text x="{zero:.1f}" y="{H - 2}" text-anchor="middle">0</text>'
                    for t in (-40, -20, 0, 20, 40))
    verdict, cls = VERDICT[p.verdict]
    if p.bias is not None and p.sd is not None:
        ba = (f'<p class="nums ba" title="Bland&ndash;Altman: mean change, its standard deviation, and the range '
              f'95% of untouched streets fall in">bias <b>{signed(p.bias)}</b> &middot; sd {p.sd:.1f} &middot; '
              f'95% within {signed(p.loa_low)} to {signed(p.loa_high)} &middot; {pct(p.share_beyond_5)} moved &gt;5</p>'
              f'<p class="nums ba" title="Observed, not assumed normal: the 5th and 95th percentile change and the '
              f'interquartile range">observed 5th&ndash;95th {signed(p.p05)} to {signed(p.p95)} &middot; IQR {p.iqr:.1f}</p>')
    else:
        ba = ""
    return f"""
<figure class="strip {cls}" data-verdict="{p.verdict}">
  <figcaption><span class="k">{e(title)}</span><span class="tag">{verdict}</span></figcaption>
  <svg viewBox="0 0 {W} {H}" role="img" aria-label="{e(title)}: median change {p.median_change:+.1f}, {pct(p.share_risen)} of {p.untouched} untouched streets rose">
    {''.join(bars)}
    <line class="zero" x1="{zero:.1f}" x2="{zero:.1f}" y1="0" y2="{H - pad}"/>
    <line class="median" x1="{med:.1f}" x2="{med:.1f}" y1="4" y2="{H - pad}"/>
    <g class="ticks">{ticks}</g>
  </svg>
  <p class="nums"><b>{signed(p.median_change)}</b> median &middot; <b>{pct(p.share_risen)}</b> rose &middot; {p.untouched:,} streets</p>
  {ba}
  <p class="note">{note}</p>
</figure>"""


def project(snapshot: dict):
    pts = [pt for s in snapshot["segments"] for part in s["geometry"] for pt in part]
    lon0, lon1 = min(p[0] for p in pts), max(p[0] for p in pts)
    lat0, lat1 = min(p[1] for p in pts), max(p[1] for p in pts)
    k = math.cos(math.radians((lat0 + lat1) / 2))
    W = 1000
    scale = W / ((lon1 - lon0) * k)
    H = (lat1 - lat0) * scale

    def path(parts):
        return " ".join("M" + "L".join(f"{(x - lon0) * k * scale:.1f} {(lat1 - y) * scale:.1f}" for x, y in part)
                        for part in parts)
    return W, H, path


# ---------------------------------------------------------------- page

def snapshot_sha(snapshot: dict) -> str:
    """SHA-256 of the snapshot's content, not its file bytes: a checkout that rewrites line endings
    builds the same page. The workbench keys saved reviews by it."""
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build() -> str:
    brookline, beverly = load("brookline"), load("beverly")
    cfg = checks.Config()
    verdicts = checks.run(brookline, cfg)
    score = evaluate.score(brookline, verdicts)
    by_id = {s["id"]: s for s in brookline["segments"]}

    pub = network.compare(brookline, "2023", "2025")
    again = network.compare(brookline, "2023", "2025", rescored=True)
    bev = {(p.prev, p.now): p for p in network.history(beverly)}
    b2324, b2425, b2122 = bev[("2023", "2024")], bev[("2024", "2025")], bev[("2021", "2022")]

    # The hand review and where it ended up.
    adjusted = [s for s in brookline["segments"] if s["review"]["status"] == "Reviewed & Adjusted"]
    reverted = [s for s in adjusted if s["review"]["final_2025"] is not None
                and abs(s["review"]["final_2025"] - s["scores"]["2025"]) < 0.01
                and abs(s["review"]["final_2025"] - s["review"]["adjusted_2025"]) >= 0.01]
    notes = collections.Counter(s["review"]["notes"] for s in brookline["segments"] if s["review"]["notes"])
    reviewers = len({(s["review"]["photo_2025"] or s["review"]["photo_2023"] or "")[:3].strip(" -,")
                     for s in brookline["segments"] if s["review"]["photo_2025"] or s["review"]["photo_2023"]} - {""})
    # Hand adjustments back at the raw number on segments whose work record implies a new surface.
    reverted_ids = {s["id"] for s in reverted}
    paved_reverted = []
    for v in verdicts:
        record = [f.proposed if f.proposed is not None else f.implied
                  for f in v.findings if f.check in RESURFACING]
        record = [x for x in record if x is not None]
        final = by_id[v.id]["review"]["final_2025"]
        if v.id in reverted_ids and record and final < max(record) - 5:
            paved_reverted.append((v, final, abs(plan.cost(final, v.area_sy) - plan.cost(max(record), v.area_sy))))
    paved_reverted.sort(key=lambda t: -t[2])
    worst = paved_reverted[0]
    worst_seg = by_id[worst[0].id]
    worst_work = max((w for w in worst_seg["work"] if treatments.kind(w["treatment"]) == treatments.RESURFACE),
                     key=lambda w: w["year"] or 0)

    ind = score.independent_checks_only
    ind_flagged = sum(1 for v in verdicts if any(f.check not in evaluate.MIRRORS_REVIEWERS for f in v.findings))
    missed_round = sum(1 for v, value in score.missed if value is not None and value == round(value))
    by_state = collections.Counter(STATE[v.status] for v in verdicts if v.flagged)
    # Treatment cost if the record (or, for a drop, ordinary aging) holds, against the survey as delivered,
    # one delta per flagged segment. Negative: the survey budgets more than the record supports. Positive: less.
    exposure = plan.exposure(verdicts)

    def ex(*statuses, side):
        return sum(exposure.get(st, {}).get(side, 0.0) for st in statuses)
    reviews = (checks.REVIEW_DATA_ANOMALY, checks.REVIEW_AMBIGUOUS_METADATA)
    set_aside = sum(1 for v in verdicts if v.status == checks.AUTO_CARRY
                    and any(f.check in checks.BASELINE_ONLY for f in v.findings))
    # Carried scores a reviewer set more than 2 points away (South St-05): shown with the final column.
    outliers = []
    for v in verdicts:
        adjusted, _, value = evaluate.labels(by_id[v.id])
        if v.status == checks.AUTO_CARRY and adjusted and value is not None and abs(value - v.proposed_score) > 2:
            outliers.append((v, value, by_id[v.id]["review"]["final_2025"]))
    cliffs = sorted((v for v in verdicts if v.boundary_cliff), key=lambda v: -v.dollars_at_stake)
    top_cliff = cliffs[0]
    big_cliffs = sum(v.boundary_cliff for v in sorted((v for v in verdicts if v.flagged),
                                                      key=lambda v: -v.dollars_at_stake)[:10])
    sweep = evaluate.sensitivity(brookline, cfg)
    flag_lo, flag_hi = sweep.range("flagged")
    rec_lo, rec_hi = sweep.range("recall_all")
    ind_lo, ind_hi = sweep.range("recall_independent")
    touchy = max(sweep.runs, key=lambda r: abs(r.flagged - sweep.baseline.flagged))
    pairs = [("Brookline", "as published", pub), ("Brookline", "2023 scored again", again)] + [
        ("Beverly", "", p) for p in network.history(beverly, cfg)]
    neg = [p for _, _, p in pairs if p.verdict == network.NEGATIVE_DRIFT]
    bj, vj = pub.join, b2425.join
    elapsed = pub.elapsed_years
    drop_limit = checks.drop_threshold(70.0, elapsed, cfg)
    aging = cfg.baseline_aging_per_year * elapsed
    ordered = sum(1 for s in brookline["segments"] for w in s["work"] if w.get("after_survey") is not None)
    work_rows = sum(len(s["work"]) for s in brookline["segments"])

    # Map and queue data.
    W, H, path = project(brookline)
    segs = []
    for v in verdicts:
        s = by_id[v.id]
        state = STATE[v.status] if v.flagged else "ok"
        segs.append({"i": v.id[:8], "d": path(s["geometry"]), "s": state, "n": v.name,
                     "b": round(v.before, 1), "now": v.now})
    queue = []
    # The handoff columns come from export.queue_rows, so the page's CSV and the command's are one schema.
    handoff = {r["_i"]: r for r in export.queue_rows(verdicts, cfg)}
    index = {id(v): i for i, v in enumerate(verdicts)}
    ids = collections.Counter(v.id for v in verdicts)
    for v in sorted((v for v in verdicts if v.flagged), key=lambda v: -v.dollars_at_stake):
        s = by_id[v.id]
        i = index[id(v)]
        h = handoff[i]
        # A reviewer's decision is saved under k: the segment ID, or the row when the ID can't name one.
        k = v.id if v.id and ids[v.id] == 1 else f"{v.id}#{i}" if v.id else f"row:{i}"
        r = s["review"]
        did = ("adjusted to " + f"{r['adjusted_2025']:g}") if r["status"] == "Reviewed & Adjusted" else (
            "looked at, left as is" if (r["status"] or r["photo_2023"] or r["photo_2025"]) else "not looked at")
        queue.append({
            "i": v.id[:8], "n": v.name, "b": round(v.before, 1), "src": v.before_source,
            "pub": s["scores"]["2023"], "now": v.now, "p": v.plan_score,
            "band": plan.band(v.now).name, "pband": plan.band(v.plan_score).name,
            "usd": round(v.dollars_at_stake), "rev": v.needs_review,
            "st": v.status, "sd": round(v.signed_cost_delta), "sb": v.start_band,
            "db": None if v.distance_to_band is None else round(v.distance_to_band, 1),
            "cl": v.cliff_edge,
            # A finding's proposal is shown as one only when the whole segment auto-carries;
            # otherwise it is what the record implies, for the person deciding.
            "f": [{"c": f.check, "t": f.title, "d": f.detail, "x": f.explanation,
                   "p": f.proposed if v.status == checks.AUTO_CARRY else None,
                   "m": f.implied if f.proposed is None else f.proposed}
                  for f in v.findings],
            "w": [f"{w['treatment']} {w['year'] or ''}".strip() for w in s["work"]],
            "did": did, "note": r["notes"],
            "id": h["segment_id"], "k": k, "a": h["area_sy"], "pb": h["prior_pci"], "ref": h["reference_pci"],
            "rs": h["reference_source"] or None, "zr": export.zero_reason(v),
        })
    data = {"segs": segs, "queue": queue, "W": W, "H": round(H, 1), "town": "brookline", "sha": snapshot_sha(brookline),
            "bands": {"cutoffs": [b.above for b in plan.BANDS[:-1]], "rates": [b.unit_cost for b in plan.BANDS],
                      "names": [b.name for b in plan.BANDS]}}

    css = (STATIC / "report.css").read_text()
    js = (STATIC / "report.js").read_text() + "\n" + (STATIC / "page.js").read_text()

    counts = {k: score.by_check.get(k, {"flagged": 0, "adjusted": 0, "reviewed": 0})
              for k in ("resurfaced", "same_year", "not_seen", "resurfaced_low", "gain", "drop", "rescored")}
    # Check 3 is two findings: under the paved floor (not_seen) or well under the reset (resurfaced_low).
    counts["low_paved"] = {k: counts["not_seen"][k] + counts["resurfaced_low"][k] for k in counts["not_seen"]}
    guards = sum(c["flagged"] for k, c in score.by_check.items()
                 if k in ("unreadable_work", "duplicate_id", "no_id", "no_area", "invalid_score", "sentinel_score"))
    pair_rows = "".join(
        f'<tr><th scope=row>{town} {p.prev}&ndash;{p.now}{(", " + e(what)) if what else ""}</th>'
        f'<td>{p.untouched:,}</td><td>{signed(p.median_change)}</td>'
        f'<td>{signed(p.expected_change)} &plusmn; {p.drift_tolerance:g}</td>'
        f'<td>{signed(p.p05)} to {signed(p.p95)}</td><td class="v {VERDICT[p.verdict][1]}">{VERDICT[p.verdict][0]}</td></tr>'
        for town, what, p in pairs)

    def row(key, title):
        c = counts[key]
        return (f"<tr><th scope=row>{title}</th><td>{c['flagged']}</td><td>{c['adjusted']}</td>"
                f"<td>{c['reviewed']}</td></tr>")

    top_unreviewed = "".join(
        f"<li><span class=n>{e(v.name.title())}</span><span class=c>{v.before:.1f} &rarr; {v.now:.1f}</span>"
        f"<span class=t>{e(v.findings[0].title)}"
        f"{f' <span class=qcliff>cliff {v.cliff_edge:g}</span>' if v.boundary_cliff else ''}</span>"
        f"<span class=usd>{money(v.dollars_at_stake)}</span></li>"
        for v in score.unreviewed[:5])

    note_chips = "".join(f"<li><q>{e(n)}</q><span>{c}</span></li>" for n, c in notes.most_common(6))

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Resurvey: roads don't heal on their own</title>
<meta name="description" content="Resurvey is a post-survey QA pass: it reconciles a new pavement survey with the old baseline and the work record before a paving plan uses it. Built on Brookline and Beverly, Massachusetts' public pavement data.">
<meta name="theme-color" content="#0d1012">
<meta property="og:title" content="Resurvey: roads don't heal on their own">
<meta property="og:description" content="Post-survey QA: every change between two road surveys, reconciled with the work record, on Brookline and Beverly's public pavement data.">
<meta property="og:image" content="https://aashwatsingh.github.io/resurvey/assets/social/preview.png">
<meta property="og:url" content="https://aashwatsingh.github.io/resurvey/">
<meta name="twitter:card" content="summary_large_image">
<link rel="preload" href="assets/fonts/newsreader-roman.woff2" as="font" type="font/woff2" crossorigin>
<style>{css}</style>
</head>
<body>
<canvas class="terrain" aria-hidden="true"></canvas>
<a class="skip" href="#main">Skip to content</a>
<header class="bar" data-bar>
  <nav aria-label="Sections">
    <a class="wordmark" href="#top">Resurvey</a>
    <a class="nav-link" href="#baseline">Baseline</a>
    <a class="nav-link" href="#checks">Checks</a>
    <a class="nav-link" href="#results" data-keep>Results</a>
    <a class="nav-link" href="#map" data-keep>Map</a>
    <a class="nav-link" href="#limits">Limits</a>
    <a class="btn btn-small" href="{REPO}">Source <span class="arrow" aria-hidden="true">&#8599;</span></a>
  </nav>
</header>

<main id="main">
<div class="hero" id="top">
  <div class="hero-inner">
    <p class="byline">A prototype by Aashwat Singh, December 2026, on public pavement data from Brookline and Beverly, Massachusetts</p>
    <h1>Resurvey</h1>
    <p class="lede"><em>Roads don&rsquo;t heal on their own.</em> When a new pavement survey lands, it has to be reconciled
    with the city&rsquo;s old baseline before a paving plan uses it, and every street that got better needs a reason.
    Resurvey is that post-survey QA pass. It checks each change against the work record, carries the scores dated work
    settles, and sends the rest to a person, sorted into data anomalies and records too ambiguous to decide.</p>
    <div class="actions">
      <a class="btn btn-primary" href="#map">See the queue <span class="arrow" aria-hidden="true">&rarr;</span></a>
      <a class="btn" href="{REPO}">Read the code <span class="arrow" aria-hidden="true">&#8599;</span></a>
    </div>
  </div>
</div>

<div class="ledger rv" aria-label="Headline results">
  <div class="side">
    <h3>Against Brookline&rsquo;s reviewers</h3>
    <dl>
      <div><dt>Hand adjustments in the queue</dt><dd>{score.adjusted_flagged} of {score.adjusted}</dd></div>
      <div><dt>Without the check that mirrors their photo list</dt><dd>{ind.adjusted_flagged} of {score.adjusted}</dd></div>
      <div><dt>Segments they looked at, flagged</dt><dd>{score.reviewed_flagged} of {score.reviewed}</dd></div>
      <div class="hot"><dt>Flagged, never opened</dt><dd>{score.flagged_unreviewed}</dd></div>
    </dl>
  </div>
  <div class="side">
    <h3>Where the {score.flagged} flags go</h3>
    <dl>
      <div class="carry"><dt>Auto-carry (match the town&rsquo;s final column: {score.proposals_final_agree} of {score.proposals})</dt><dd data-status="{checks.AUTO_CARRY}">{score.by_status.get(checks.AUTO_CARRY, 0)}</dd></div>
      <div class="anom"><dt>Review: data anomaly</dt><dd data-status="{checks.REVIEW_DATA_ANOMALY}">{score.by_status.get(checks.REVIEW_DATA_ANOMALY, 0)}</dd></div>
      <div class="amb"><dt>Review: ambiguous record</dt><dd data-status="{checks.REVIEW_AMBIGUOUS_METADATA}">{score.by_status.get(checks.REVIEW_AMBIGUOUS_METADATA, 0)}</dd></div>
      <div><dt>Untouched streets that rose, as published &rarr; scored again</dt><dd>{pct(pub.share_risen)} &rarr; {pct(again.share_risen)}</dd></div>
    </dl>
  </div>
</div>
<p class="note rv">Of the {score.proposals} scores Resurvey carries on its own, <b>{score.proposals_final_agree} of {score.proposals}</b> match the
town&rsquo;s final 2025 column. Everything else goes to a person, with the reason and the plan dollars riding on the answer.</p>

<section id="baseline">
  <h2 class="rv">Survey against baseline</h2>
  <p class="rv">Pavement only gets worse until someone works on it. So among streets with <em>no</em> work on record
  between two surveys, the middle change should be a small loss: about {aging:.1f} points over Brookline&rsquo;s
  {elapsed:.1f} years at {cfg.baseline_aging_per_year:g} a year. When the middle street sits more than {cfg.drift_tolerance:g}
  points above that, the two surveys disagree systematically, and the reason should be found before any street-by-street
  comparison is trusted. Streets whose notes or work text can&rsquo;t be read are set aside, not counted as untouched, and
  so are placeholder scores (0, &minus;1, &minus;999).</p>
  <div class="panel strips rv">
    {strip(pub, "Brookline, 2023 to 2025, as published", f"{pct(pub.share_risen)} of untouched streets rose. The mean ({signed(pub.bias)}) sits below the median because a few streets fell far; the verdict follows the median. The town&rsquo;s layer later scored the 2023 photos again.")}
    {strip(again, "Brookline, 2023 scored again, to 2025", f"Same streets, same 2025 scores. Against the 2023 photos scored again, {pct(again.share_risen)} rose: the scoring noise.")}
    {strip(b2324, "Beverly, 2023 to 2024", "One year of ordinary aging.")}
    {strip(b2425, "Beverly, 2024 to 2025", f"{pct(b2425.share_risen)} of untouched streets rose, {pct(b2425.share_risen_past_noise)} by more than {cfg.gain_tolerance:g} points; {b2425.quarantined} with unreadable work notes set aside. Nothing in the layer re-scores 2024.")}
  </div>
  <div class="panel rv">
    <div class="xscroll"><table class="tbl pairs">
      <caption>Every survey pair, untouched streets only. Expected: {cfg.baseline_aging_per_year:g} points a year of aging, give or take {cfg.drift_tolerance:g}.</caption>
      <thead><tr><th scope=col>Surveys</th><th scope=col>Streets</th><th scope=col>Median</th><th scope=col>Expected</th><th scope=col>Middle 90%</th><th scope=col>Verdict</th></tr></thead>
      <tbody>{pair_rows}</tbody>
    </table></div>
    <p class="note">{"".join(f"Beverly {p.prev}&ndash;{p.now} fell faster than expected (median {signed(p.median_change)} against {signed(p.expected_change)} expected). It is flagged relative to the {cfg.baseline_aging_per_year:g}/yr default baseline, not a claim that the change is physically impossible: harsher winters or heavier wear than that baseline are as likely as a stricter scorer, and the data can&rsquo;t tell them apart. " for p in neg)}The middle 90% is observed, not assumed normal: changes skew, and Brookline&rsquo;s median ({signed(pub.median_change)}) sits above its mean ({signed(pub.bias)}).</p>
    <p class="note">Do the surveys rate the same segments? Brookline 2023&ndash;2025: {bj.matched:,} IDs in both, {bj.old_only} only in one, {bj.duplicate_ids} repeated.
    Beverly 2024&ndash;2025: {vj.matched:,} in both, {vj.old_only} only in 2024, {vj.new_only} only in 2025, {vj.duplicate_ids} IDs on more than
    one row, {vj.missing_ids} rows with no ID, and {b2425.sentinel} placeholder scores of 0 set aside; rated area {signed(vj.area_change / 1000, 0)}k square yards.</p>
  </div>
  <div class="two rv">
    <div>
      <h3>Possible causes of drift, to rule out</h3>
      <ul class="limits">{''.join(f"<li>{e(c)}</li>" for c in pub.plausible_causes)}</ul>
      <p class="note">Public data can&rsquo;t tell these apart. The verdict describes the numbers, not who produced them.</p>
    </div>
    <div>
      <h3>A column carried forward</h3>
      <p>The same check catches a copy: Beverly&rsquo;s 2022 scores equal its 2021 scores on
      {pct(b2122.unchanged_ratio)} of {b2122.untouched:,} streets (a copy is {pct(b2122.copy_share)} or more, within a
      millionth of a point). Possible causes: {e("; ".join(b2122.plausible_causes))}.</p>
      <p class="note">&ldquo;Moved &gt;5&rdquo; uses 5 points as a yardstick only. In ASTM D6433, &plusmn;5 PCI is the
      allowable error used to choose how many sample units to inspect, not a tolerance between two surveys.</p>
    </div>
  </div>
</section>

<section id="byhand">
  <h2 class="rv">Today this is done by hand</h2>
  <p class="rv">Brookline&rsquo;s public street layer records its reconciliation. Reviewers ({reviewers} sets of initials)
  opened the photos for {score.reviewed} segments, adjusted {score.adjusted}, and wrote down why:</p>
  <ul class="notes rv">{note_chips}</ul>
  <div class="panel callout rv">
    <h3>Where the hand work went</h3>
    <p>The layer&rsquo;s final 2025 score column is the one its repair categories follow. In it,
    <b>{len(reverted)} of the {score.adjusted}</b> hand adjustments are back at the survey&rsquo;s raw number.</p>
    <p>That includes {len(paved_reverted)} segments with resurfacing on record, worth
    <b>{money(sum(t[2] for t in paved_reverted))}</b> in treatment estimates. {e(worst[0].name.title())} has a new surface ({e(worst_work['treatment'])}) on
    record in {worst_work['year']} and a reviewer&rsquo;s {worst_seg['review']['adjusted_2025']:g}; it is carried at {worst[1]:.1f} and listed for
    <b>{e(plan.band(worst[1]).name.lower())}</b> ({money(worst[2])}).</p>
    <p class="note">That may be deliberate. Either way, the reconciliation lived in columns someone has to carry
    forward by hand.</p>
  </div>
</section>

<section id="checks">
  <h2 class="rv">What it checks</h2>
  <p class="rv">Each check reads the two scores, the survey dates, the work record and utility work. None reads a
  reviewer&rsquo;s note. Every flagged segment lands in one of three buckets, and only the first changes the score a
  plan uses.</p>
  <dl class="buckets rv">
    <div class="carry"><dt><span class="sw"></span>Auto-carry</dt>
      <dd>Dated work after the survey settles the score. Carried, with the reason.</dd></div>
    <div class="anom"><dt><span class="sw"></span>Review: data anomaly</dt>
      <dd>The scores don&rsquo;t add up against the record. A person decides; the survey&rsquo;s score stands until then.</dd></div>
    <div class="amb"><dt><span class="sw"></span>Review: ambiguous record</dt>
      <dd>The record can&rsquo;t say: paving in the survey&rsquo;s year with no order, work text that can&rsquo;t be read, a
      missing area, a repeated ID. Never resolved by guessing.</dd></div>
  </dl>
  <ol class="checks rv">
    <li class="carry"><div><b>Resurfaced after it was scored.</b> New surface on record after the survey date. Carried at
      {treatments.reset_value(2025, 2025):g}, less {cfg.resurface_reset_decay_per_year:g} a year
      since the work: the convention Brookline&rsquo;s reviewers used. Thin preservation treatments such as BWC/SAMI can lose
      condition faster than a structural overlay, so the rate is a setting.</div><span class="ct"><b>{counts['resurfaced']['flagged']}</b> found</span></li>
    <li class="amb"><div><b>Paved the year it was scored.</b> Work dated by year only, in the survey&rsquo;s year. Before or
      after the photos? The record implies a reset but can&rsquo;t say, so it isn&rsquo;t applied.</div><span class="ct"><b>{counts['same_year']['flagged']}</b> found</span></li>
    <li class="anom"><div><b>Low score despite recent paving.</b> Resurfaced before the survey, yet scored under {cfg.paved_floor:g}, or
      more than {cfg.reset_margin:g} under a new surface a year on. The date, the extent, or the work needs checking. Flags above 90
      carry $0 in the treatment matrix because both scores fall in the Defer Maintenance ($0/sq yd) band; they are listed for the record.</div><span class="ct"><b>{counts['low_paved']['flagged']}</b> found</span></li>
    <li class="anom"><div><b>Better, with no paving on record.</b> A rise past the scoring noise (+{cfg.gain_tolerance:g}; +{cfg.patched_gain_tolerance:g}
      with patching). Unrecorded paving, shadow, or fewer photos.</div><span class="ct"><b>{counts['gain']['flagged']}</b> found</span></li>
    <li class="anom"><div><b>Fell faster than roads fall.</b> A drop past {cfg.drop_noise:g} points of noise plus {cfg.drop_rate_fair:g} a year:
      {drop_limit:.0f} points over {elapsed:.1f} years. Names the band it started in, and gas or utility work on record.</div><span class="ct"><b>{counts['drop']['flagged']}</b> found</span></li>
    <li class="anom"><div><b>Two scores for the same photos.</b> The 2023 photos, scored twice, more than {cfg.rescore_tolerance:g} points
      apart. Every comparison with 2023 depends on which is right.</div><span class="ct"><b>{counts['rescored']['flagged']}</b> found</span></li>
  </ol>
  <p class="note rv">A segment that fails more than one check lands in one bucket, so the checks add up to more than the
  buckets. In order: any other data anomaly, then ambiguous metadata, then auto-carry, then a baseline-only anomaly (two
  scores of the 2023 photos that disagree). The baseline-only anomaly is set aside only when the segment would otherwise be
  auto-carried ({set_aside} in Brookline), because the new surface replaces the road those photos show; without a carry it
  is a data anomaly like any other.
  Guards that send a segment to a person before any check runs (a score outside 0&ndash;100 or a placeholder like 0, no
  area, unreadable work text, a repeated or missing ID): {guards} in Brookline. A repeated ID, a missing area or a
  placeholder is priced at $0.</p>
</section>

<section id="results">
  <h2 class="rv">Against the reviewers</h2>
  <div class="panel rv">
    <table class="tbl">
      <caption>Brookline, {score.segments:,} rated segments, 2023 (scored again) against 2025</caption>
      <thead><tr><th scope=col>Check</th><th scope=col>Flagged</th><th scope=col>Reviewers adjusted</th><th scope=col>Reviewers looked at</th></tr></thead>
      <tbody>
        {row('resurfaced', 'Resurfaced after it was scored')}
        {row('same_year', 'Paved the year it was scored')}
        {row('low_paved', 'Low score despite recent paving')}
        {row('gain', 'Better, with no paving on record')}
        {row('drop', 'Fell faster than roads fall')}
        {row('rescored', 'Two scores for the same photos')}
      </tbody>
      <tfoot><tr><th scope=row>Any check</th><td>{score.flagged}</td><td>{score.adjusted_flagged} of {score.adjusted}</td><td>{score.reviewed_flagged} of {score.reviewed}</td></tr>
        <tr title="Every check except the two-scores check, which matches the reviewers&rsquo; own photo list"><th scope=row>Independent checks only</th><td>{ind_flagged}</td><td>{ind.adjusted_flagged} of {ind.adjusted}</td><td>{ind.reviewed_flagged} of {ind.reviewed}</td></tr></tfoot>
    </table>
    <p class="note">A segment can fail more than one check, so the rows add up to more than the total.</p>
  </div>
  <p class="rv"><b>The honest reading.</b> The two-scores check matches the reviewers&rsquo; own photo list almost exactly
  ({counts['rescored']['reviewed']} of {counts['rescored']['flagged']}), so it is probably the rule they used. Recall is
  reported both ways: {pct(score.all_checks.recall_adjusted)} of adjusted segments with every check, and
  {pct(ind.recall_adjusted)} ({ind.adjusted_flagged} of {score.adjusted}) with the independent checks only.</p>
  <p class="rv">Of the {score.proposals} scores Resurvey carries on its own, the town&rsquo;s final column agrees on
  {score.proposals_final_agree}. A reviewer adjusted {score.proposals_adjusted} of them, and {score.proposals_matched} of
  those adjustments are within 2 points of the carried score.{"".join(f" On {e(v.name.title())}, the reviewer set {value:g} while the town&rsquo;s final column carries {final:g}: paving is on record after the survey. Resurvey carries {v.proposed_score:g} too, which reflects the same post-survey reset rule, not proof the reviewer was wrong." for v, value, final in outliers)}</p>
  <p class="rv"><b>What rides on it.</b> Carried scores take <span class="num">{money(-ex(checks.AUTO_CARRY, side="savings"))}</span> of treatment out of the
  plan. On the segments sent to a person, the record (or ordinary aging, for a drop) would take out
  <span class="num">{money(-ex(*reviews, side="savings"))}</span> and add
  <span class="num">{money(ex(*reviews, side="shortfall"))}</span>. Neither is applied
  until someone decides. Each segment counts once, however many checks it fails.</p>
  <p class="note rv">{PROXY}</p>
  <p class="rv"><b>Boundary cliffs.</b> {len(cliffs)} flags ({money(sum(v.dollars_at_stake for v in cliffs))}) hang on a single cutoff the
  survey score sits within {cfg.cliff_margin:g} points of, so a point or two of scoring noise moves the whole amount.
  {e(top_cliff.name.title())} is one: {top_cliff.now:.1f}, {abs(top_cliff.now - top_cliff.cliff_edge):.1f} from the {top_cliff.cliff_edge:g} cutoff,
  {money(top_cliff.dollars_at_stake)}. They are tagged in the queue. Among the 10 largest flags, {big_cliffs} {"is a cliff" if big_cliffs == 1 else "are cliffs"}.</p>
  <p class="rv"><b>How much it hangs on the settings.</b> The thresholds are Brookline-calibrated defaults, not universal
  constants. A one-at-a-time &plusmn;20% sensitivity check on Brookline (each threshold moved alone) keeps the flags between
  {flag_lo} and {flag_hi}, and the share of hand adjustments in the queue between {pct(rec_lo)} and {pct(rec_hi)}
  ({pct(ind_lo)} to {pct(ind_hi)} with the independent checks only). The count moves most with {SWEEP_NAMES[touchy.field]}.</p>
  <p class="rv">The {len(score.missed)} adjusted segments Resurvey misses were set from the photos{(', all to round numbers like 40 or 50' if missed_round == len(score.missed) else f', {missed_round} of them to round numbers like 40 or 50') if missed_round else ''}.
  Nothing in the scores or the record gives those away; that judgment stays with a person.</p>
  <p class="rv">{score.flagged_unreviewed} flagged segments were never opened. The largest:</p>
  <ol class="unrev rv">{top_unreviewed}</ol>
</section>

<section class="board" id="map">
  <div class="board-head">
    <h2 class="rv">Brookline, street by street</h2>
    <div class="legend" role="group" aria-label="Filter the map and the queue">
      <button type="button" class="chip" data-filter="all" aria-pressed="true">All flagged <b>{score.flagged}</b></button>
      <button type="button" class="chip" data-filter="proposed" aria-pressed="false" title="Dated work after the survey settles the score"><i class="sw prop"></i>Auto-carry <b>{by_state['proposed']}</b></button>
      <button type="button" class="chip" data-filter="review" aria-pressed="false" title="The scores don&rsquo;t add up against the record"><i class="sw rev"></i>Data anomaly <b>{by_state['review']}</b></button>
      <button type="button" class="chip" data-filter="ambiguous" aria-pressed="false" title="The record can&rsquo;t say which way it goes"><i class="sw amb"></i>Ambiguous record <b>{by_state['ambiguous']}</b></button>
    </div>
    <div class="tools" role="group" aria-label="Narrow the queue">
      <button type="button" class="chip" id="fcliff" aria-pressed="false" title="Flags whose dollars hang on one cutoff within {cfg.cliff_margin:g} points of the survey score">Cliffs only <b>{len(cliffs)}</b></button>
      <input type="search" id="fsearch" class="fsearch" placeholder="Street or ID" aria-label="Search the queue by street name or segment ID" autocomplete="off" spellcheck="false">
    </div>
  </div>
  <div class="board-body">
    <figure class="map panel">
      <svg id="mapsvg" viewBox="0 0 {W} {round(H)}" role="img" aria-label="Map of Brookline's rated street segments; flagged ones in color"></svg>
      <figcaption>Gray: consistent with the record. Dashed blue: score carried from dated work. Coral: a data anomaly for a
      person. Dotted light: a record too ambiguous to decide. Hover or tap a street.</figcaption>
      <div id="tip" class="tip" hidden></div>
    </figure>
    <div class="queue panel">
      <p class="qhead" title="Treatment cost if the record holds, against the survey as delivered. Savings: the survey budgets more than the record supports. Shortfall: less. A PCI-band treatment exposure proxy, not a paving budget.">The queue, by plan dollars at stake</p>
      <div class="wbar" id="wbar">
        <p class="wstat" id="wstat" aria-live="polite"></p>
        <div class="wctl">
          <label class="winit">Initials <input id="winit" maxlength="4" size="4" autocomplete="off" spellcheck="false" aria-describedby="wsave"></label>
          <button type="button" class="btn btn-small" id="wexport" title="Every row in the queue, whatever the filters show, with your decisions">Export full handoff ({score.flagged})</button>
          <button type="button" class="wlink" id="wfilt" hidden>filtered (<span class="num">0</span>)</button>
          <button type="button" class="wlink" id="wreset">Reset reviews</button>
        </div>
        <p class="wsave" id="wsave">Decisions stay in this browser only, tied to this snapshot. Export to hand them on.</p>
      </div>
      <ol id="queue" class="qlist"></ol>
    </div>
  </div>
</section>

<section id="fit">
  <h2 class="rv">Where it fits</h2>
  <p class="rv">Onboarding a city means taking over its old baseline. The first new survey has to be reconciled with it,
  street by street, before it touches a five-year plan, so the plan a council approves survives the question
  &ldquo;why did this street get better?&rdquo; Cities that survey every year need the same pass every year.</p>
  <p class="rv">It is also the data side of checking paving against the plan: a resurfacing on record that the next survey
  doesn&rsquo;t see is a date to fix or a work record to confirm.</p>
  <p class="rv">Public data stops at the score. With the platform&rsquo;s own data, most reviews could become answers:</p>
  <ul class="limits rv">
    <li>shadow and wet-pavement share per segment, and photo count per survey</li>
    <li>change per distress (new cracking versus a patch that hides it)</li>
    <li>the model version behind every score, so old surveys are re-scored before they are compared</li>
    <li>dated work orders instead of a year</li>
  </ul>
</section>

<section id="limits">
  <h2 class="rv">Limits</h2>
  <ul class="limits rv">
    <li>The thresholds are Brookline-calibrated defaults, taken from Brookline&rsquo;s own untouched streets, and Resurvey is scored on the same town. A second
    town with reviewed data would test them properly.</li>
    <li>The reviewers&rsquo; adjustments are one team&rsquo;s judgment, used here as the answer key.</li>
    <li>Most work is dated by year only (Brookline orders {ordered} of {work_rows:,} work rows against the survey), so
    paving in a survey&rsquo;s year goes to a person rather than being guessed.</li>
    <li>The drop limit uses one aging rate for every band. Textbook curves fall faster once a road is cracked; on these
    towns&rsquo; untouched streets they don&rsquo;t, so the rate is a setting, not a claim.</li>
    <li>The public layers don&rsquo;t say who scored each survey or with which model version. A drift or copy verdict
    describes the numbers; the causes listed are possibilities to rule out, not findings.</li>
    <li>Beverly&rsquo;s layer has no work history beyond free-text notes, so this page shows only its survey-level checks,
    and streets whose notes mention work are left out of them. Its street-level run is tested for the parsing alone:
    &ldquo;PAVED 2026&rdquo; carried, &ldquo;to be paved&rdquo; not counted as work, placeholders and repeated IDs sent to a person.</li>
  </ul>
</section>

<footer>
  <p>Data: <a href="{e(brookline['item'])}">Brookline street layer</a> and <a href="{e(beverly['item'])}">Beverly
  streets_cyvl_update</a> on ArcGIS Online, public, fetched {e(brookline.get('fetched') or '')}. Every number on this page
  is computed from them by the code: <a href="{REPO}">source and tests</a>.</p>
  <p>Built by Aashwat Singh. Not affiliated with Cyvl or either town.</p>
</footer>
</main>

<script id="data" type="application/json">{json.dumps(data, separators=(",", ":"))}</script>
<script>{js}</script>
</body>
</html>
"""


def main() -> None:
    (ROOT / "index.html").write_text(build())
    print("wrote", ROOT / "index.html")


if __name__ == "__main__":
    main()
