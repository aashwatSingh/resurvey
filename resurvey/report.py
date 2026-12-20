"""python -m resurvey.report: build index.html from the committed snapshots.

Every number on the page is computed here from data/*.json, so the page cannot drift from
the code. CSS and JavaScript live in resurvey/static/ and are inlined: the page is one file
plus its fonts.
"""

from __future__ import annotations

import collections
import html
import json
import math
from pathlib import Path

from . import checks, evaluate, network, plan, treatments
from .__main__ import load

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
REPO = "https://github.com/aashwatSingh/aashwatSingh.github.io/tree/main/resurvey"

e = html.escape


def pct(x: float) -> str:
    return f"{round(100 * x)}%"


def money(x: float) -> str:
    if x >= 1e6:
        return f"${x / 1e6:.1f}M"
    if x >= 1e3:
        return f"${round(x / 1e3):,}k"
    return f"${round(x):,}"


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
    verdict = {"different scale": "Different scales", "consistent": "Consistent",
               "copied": "Copied"}[p.verdict]
    return f"""
<figure class="strip {p.verdict.replace(' ', '-')}">
  <figcaption><span class="k">{e(title)}</span><span class="tag">{verdict}</span></figcaption>
  <svg viewBox="0 0 {W} {H}" role="img" aria-label="{e(title)}: median change {p.median_change:+.1f}, {pct(p.share_risen)} of {p.untouched} untouched streets rose">
    {''.join(bars)}
    <line class="zero" x1="{zero:.1f}" x2="{zero:.1f}" y1="0" y2="{H - pad}"/>
    <line class="median" x1="{med:.1f}" x2="{med:.1f}" y1="4" y2="{H - pad}"/>
    <g class="ticks">{ticks}</g>
  </svg>
  <p class="nums"><b>{p.median_change:+.1f}</b> median &middot; <b>{pct(p.share_risen)}</b> rose &middot; {p.untouched:,} streets</p>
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

def build() -> str:
    brookline, beverly = load("brookline"), load("beverly")
    verdicts = checks.run(brookline)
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
    paved_reverted = []
    for v in verdicts:
        f = next((f for f in v.findings if f.proposed is not None), None)
        final = by_id[v.id]["review"]["final_2025"]
        if f and final is not None and final < f.proposed - 5:
            paved_reverted.append((v, final, abs(plan.cost(final, v.area_sy) - plan.cost(f.proposed, v.area_sy))))
    paved_reverted.sort(key=lambda t: -t[2])
    worst = paved_reverted[0]
    worst_seg = by_id[worst[0].id]
    worst_work = max((w for w in worst_seg["work"] if treatments.kind(w["treatment"]) == treatments.RESURFACE),
                     key=lambda w: w["year"] or 0)

    without_rescore = sum(1 for v in verdicts if by_id[v.id]["review"]["status"] == "Reviewed & Adjusted"
                          and any(f.check != "rescored" for f in v.findings))
    missed_round = sum(1 for v, value in score.missed if value is not None and value == round(value))
    review_flags = [v for v in verdicts if v.needs_review]
    proposal_flags = [v for v in verdicts if v.flagged and not v.needs_review]

    # Map and queue data.
    W, H, path = project(brookline)
    segs = []
    for v in verdicts:
        s = by_id[v.id]
        state = "review" if v.needs_review else ("proposed" if v.flagged else "ok")
        segs.append({"i": v.id[:8], "d": path(s["geometry"]), "s": state, "n": v.name,
                     "b": round(v.before, 1), "now": v.now})
    queue = []
    for v in sorted((v for v in verdicts if v.flagged), key=lambda v: -v.dollars_at_stake):
        s = by_id[v.id]
        r = s["review"]
        did = ("adjusted to " + f"{r['adjusted_2025']:g}") if r["status"] == "Reviewed & Adjusted" else (
            "looked at, left as is" if (r["status"] or r["photo_2023"] or r["photo_2025"]) else "not looked at")
        queue.append({
            "i": v.id[:8], "n": v.name, "b": round(v.before, 1), "src": v.before_source,
            "pub": s["scores"]["2023"], "now": v.now, "p": v.plan_score,
            "band": plan.band(v.now).name, "pband": plan.band(v.plan_score).name,
            "usd": round(v.dollars_at_stake), "rev": v.needs_review,
            "f": [{"c": f.check, "t": f.title, "d": f.detail, "x": f.explanation, "p": f.proposed}
                  for f in v.findings],
            "w": [f"{w['treatment']} {w['year'] or ''}".strip() for w in s["work"]],
            "did": did, "note": r["notes"],
        })
    data = {"segs": segs, "queue": queue, "W": W, "H": round(H, 1)}

    css = (STATIC / "report.css").read_text()
    js = (STATIC / "report.js").read_text()

    counts = {k: score.by_check.get(k, {"flagged": 0, "adjusted": 0, "reviewed": 0})
              for k in ("resurfaced", "not_seen", "gain", "drop", "rescored")}

    def row(key, title):
        c = counts[key]
        return (f"<tr><th scope=row>{title}</th><td>{c['flagged']}</td><td>{c['adjusted']}</td>"
                f"<td>{c['reviewed']}</td></tr>")

    top_unreviewed = "".join(
        f"<li><span class=n>{e(v.name.title())}</span><span class=c>{v.before:.1f} &rarr; {v.now:.1f}</span>"
        f"<span class=t>{e(v.findings[0].title)}</span><span class=usd>{money(v.dollars_at_stake)}</span></li>"
        for v in score.unreviewed[:5])

    note_chips = "".join(f"<li><q>{e(n)}</q><span>{c}</span></li>" for n, c in notes.most_common(6))

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Resurvey: roads don't heal on their own</title>
<meta name="description" content="Resurvey checks every change between two road surveys against the work record before a paving plan uses it. Built on Brookline and Beverly, Massachusetts' public pavement data.">
<meta property="og:title" content="Resurvey: roads don't heal on their own">
<meta property="og:description" content="Checks every change between two road surveys against the work record, on Brookline and Beverly's public pavement data.">
<meta property="og:image" content="https://aashwatsingh.github.io/resurvey/assets/social/preview.png">
<meta property="og:url" content="https://aashwatsingh.github.io/resurvey/">
<meta name="twitter:card" content="summary_large_image">
<link rel="preload" href="assets/fonts/public-sans.woff2" as="font" type="font/woff2" crossorigin>
<style>{css}</style>
</head>
<body>
<header class="sheet hero">
  <p class="kicker"><span>Resurvey</span><span>A prototype on public pavement data from Brookline and Beverly, Massachusetts</span></p>
  <h1>Roads don&rsquo;t heal on&nbsp;their&nbsp;own.</h1>
  <p class="lede">When a city scores its streets again, every street that got better needs a reason: paving on
  record, or a scoring problem. Resurvey checks each change against the work record before a paving plan uses it,
  carries the ones the record explains, and sends only the rest to a person.</p>
  <dl class="stats">
    <div><dt>{pct(pub.share_risen)} &rarr; {pct(again.share_risen)}</dt><dd>of Brookline streets with no work on record scored
      better in 2025 than in 2023 as published, and after the 2023 photos were scored again</dd></div>
    <div><dt>{score.adjusted_flagged} of {score.adjusted}</dt><dd>segments Brookline&rsquo;s reviewers changed by hand are in
      Resurvey&rsquo;s queue of {score.flagged} (of {score.segments:,})</dd></div>
    <div><dt>{score.proposals_matched} of {score.proposals}</dt><dd>scores Resurvey proposes from the work record land within
      2 points of the reviewers&rsquo;</dd></div>
  </dl>
</header>

<main>
<section class="sheet" id="scales">
  <div class="head"><p class="num">01</p><h2>Two surveys, two scales</h2></div>
  <p class="wide">Pavement only gets worse until someone works on it. So among streets with <em>no</em> work on record
  between two surveys, the middle change should be a small loss. When it&rsquo;s a gain, the second survey is
  scoring on a different scale (a new model, a new method), and every street-by-street comparison between the
  two is suspect.</p>
  <div class="strips">
    {strip(pub, "Brookline, 2023 to 2025, as published", f"{pct(pub.share_risen)} of untouched streets rose. The town&rsquo;s layer later scored the 2023 photos again.")}
    {strip(again, "Brookline, 2023 scored again, to 2025", f"Same streets, same 2025 scores. Against the 2023 photos scored again, {pct(again.share_risen)} rose: the scoring noise.")}
    {strip(b2324, "Beverly, 2023 to 2024", "One year of ordinary aging.")}
    {strip(b2425, "Beverly, 2024 to 2025", f"{pct(b2425.share_risen)} of untouched streets rose, {pct(b2425.share_risen_past_noise)} by more than 8 points. Nothing in the layer re-scores 2024.")}
  </div>
  <p class="aside">The same check catches a survey that was never driven: Beverly&rsquo;s 2022 column is identical to
  its 2021 column on all {b2122.untouched:,} streets.</p>
</section>

<section class="sheet" id="byhand">
  <div class="head"><p class="num">02</p><h2>Today this is done by hand</h2></div>
  <div class="cols">
    <div>
      <p>Brookline&rsquo;s public street layer records its reconciliation. Reviewers ({reviewers} sets of initials)
      opened the photos for {score.reviewed} segments, adjusted {score.adjusted}, and wrote down why:</p>
      <ul class="notes">{note_chips}</ul>
      <p>That work is careful, and it is the job Resurvey is built to do first, the same way every time.</p>
    </div>
    <div class="callout">
      <p class="eyebrow">Where the hand work went</p>
      <p>The layer&rsquo;s last score column (dated December 15, 2025) is the one its repair categories follow. In
      it, <b>{len(reverted)} of the {score.adjusted}</b> hand adjustments are back at the survey&rsquo;s raw number.</p>
      <p>That includes {len(paved_reverted)} resurfaced segments, worth <b>{money(sum(t[2] for t in paved_reverted))}</b>
      in treatment estimates. {e(worst[0].name.title())} has a new surface ({e(worst_work['treatment'])}) on
      record in {worst_work['year']} and a reviewer&rsquo;s {worst_seg['review']['adjusted_2025']:g}; it is carried at {worst[1]:.1f} and listed for
      <b>{e(plan.band(worst[1]).name.lower())}</b> ({money(worst[2])}).</p>
      <p class="fine">That may be deliberate. Either way, the reconciliation lived in columns someone has to carry
      forward by hand.</p>
    </div>
  </div>
</section>

<section class="sheet" id="checks">
  <div class="head"><p class="num">03</p><h2>The checks</h2></div>
  <p class="wide">Each check reads the two scores, the survey dates, the work record and utility work. None reads a
  reviewer&rsquo;s note. When the record settles a score, Resurvey proposes it; when it doesn&rsquo;t, the segment goes to
  a person with the reason and the dollars riding on the answer.</p>
  <ol class="cards">
    <li class="prop"><h3>Resurfaced after it was scored</h3><p>New surface on record after the survey, or in its year
      with no date to say which. Carried at 100, or 98 a year on: the convention Brookline&rsquo;s reviewers used.</p>
      <p class="ct"><b>{counts['resurfaced']['flagged']}</b> proposed</p></li>
    <li><h3>Paving on record, not on the road</h3><p>Resurfaced before the survey, still scored under 70. The date, the
      extent of the work, or the work itself needs checking.</p><p class="ct"><b>{counts['not_seen']['flagged']}</b> in Brookline</p></li>
    <li><h3>Better, with no paving on record</h3><p>A rise past the scoring noise (+8; +15 with patching). Unrecorded
      paving, shadow, or fewer photos.</p><p class="ct"><b>{counts['gain']['flagged']}</b> to review</p></li>
    <li><h3>Fell faster than roads fall</h3><p>A drop past 15 points in two years. Names gas or utility work when the
      record has some.</p><p class="ct"><b>{counts['drop']['flagged']}</b> to review</p></li>
    <li><h3>Two scores for the same photos</h3><p>The 2023 photos, scored twice, more than 15 points apart. Every
      comparison with 2023 depends on which is right.</p><p class="ct"><b>{counts['rescored']['flagged']}</b> to review</p></li>
  </ol>
</section>

<section class="sheet" id="score">
  <div class="head"><p class="num">04</p><h2>Against the reviewers</h2></div>
  <div class="cols">
    <div>
      <table class="tbl">
        <caption>Brookline, {score.segments:,} rated segments, 2023 (scored again) against 2025</caption>
        <thead><tr><th scope=col>Check</th><th scope=col>Flagged</th><th scope=col>Reviewers adjusted</th><th scope=col>Reviewers looked at</th></tr></thead>
        <tbody>
          {row('resurfaced', 'Resurfaced after it was scored')}
          {row('gain', 'Better, with no paving on record')}
          {row('drop', 'Fell faster than roads fall')}
          {row('rescored', 'Two scores for the same photos')}
        </tbody>
        <tfoot><tr><th scope=row>Any check</th><td>{score.flagged}</td><td>{score.adjusted_flagged} of {score.adjusted}</td><td>{score.reviewed_flagged} of {score.reviewed}</td></tr></tfoot>
      </table>
      <p class="fine">A segment can fail more than one check, so the rows add up to more than the total.</p>
    </div>
    <div class="reading">
      <p><b>The honest reading.</b> The two-scores check matches the reviewers&rsquo; own photo list almost exactly
      ({counts['rescored']['reviewed']} of {counts['rescored']['flagged']}), so it is probably the rule they used. Without
      it, the other checks still find {without_rescore} of the {score.adjusted} adjusted segments.</p>
      <p>The {len(score.missed)} adjusted segments Resurvey misses were set from the photos{(', all to round numbers like 40 or 50' if missed_round == len(score.missed) else f', {missed_round} of them to round numbers like 40 or 50') if missed_round else ''}.
      Nothing in the scores or the record gives those away; that judgment stays with a person.</p>
      <p>{score.flagged_unreviewed} flagged segments were never opened. The largest:</p>
      <ol class="unrev">{top_unreviewed}</ol>
    </div>
  </div>
</section>

<section class="board" id="map">
  <div class="board-head">
    <div class="head"><p class="num">05</p><h2>Brookline, street by street</h2></div>
    <div class="legend" role="group" aria-label="Filter the map and the queue">
      <button type="button" data-filter="all" aria-pressed="true">All flagged <b>{score.flagged}</b></button>
      <button type="button" data-filter="proposed" aria-pressed="false"><i class="sw prop"></i>Score proposed <b>{len(proposal_flags)}</b></button>
      <button type="button" data-filter="review" aria-pressed="false"><i class="sw rev"></i>To a person <b>{len(review_flags)}</b></button>
    </div>
  </div>
  <div class="board-body">
    <figure class="map">
      <svg id="mapsvg" viewBox="0 0 {W} {round(H)}" role="img" aria-label="Map of Brookline's rated street segments; flagged ones in color"></svg>
      <figcaption>Gray: consistent with the record. Dashed blue: a score proposed from the work record. Orange: sent to a
      person. Hover or tap a street.</figcaption>
      <div id="tip" class="tip" hidden></div>
    </figure>
    <div class="queue">
      <p class="qhead">The queue, by plan dollars at stake</p>
      <ol id="queue" class="qlist"></ol>
    </div>
  </div>
</section>

<section class="sheet" id="fit">
  <div class="head"><p class="num">06</p><h2>Where it fits</h2></div>
  <div class="cols">
    <div>
      <p>Cities that drive every street every year, as Takoma Park now does, get a new survey every year. Each one
      should land through a check like this before it touches a five-year plan, so the plan a council approves
      survives the question &ldquo;why did this street get better?&rdquo;</p>
      <p>It is also the data side of checking paving against the plan: a resurfacing on record that the next survey
      doesn&rsquo;t see is either a date to fix or work to ask the contractor about.</p>
    </div>
    <div>
      <p>Public data stops at the score. With the platform&rsquo;s own data, most reviews could become answers:</p>
      <ul class="next">
        <li>shadow and wet-pavement share per segment, and photo count per survey</li>
        <li>change per distress (new cracking versus a patch that hides it)</li>
        <li>the model version behind every score, so old surveys are re-scored before they are compared</li>
        <li>dated work orders instead of a year</li>
      </ul>
    </div>
  </div>
</section>

<section class="sheet" id="limits">
  <div class="head"><p class="num">07</p><h2>Limits</h2></div>
  <ul class="limits">
    <li>The thresholds come from Brookline&rsquo;s own untouched streets, and Resurvey is scored on the same town. A second
    town with reviewed data would test them properly.</li>
    <li>The reviewers&rsquo; adjustments are one team&rsquo;s judgment, used here as the answer key.</li>
    <li>Work is dated by year only, so paving in a survey&rsquo;s year is read as after it unless the record says otherwise.</li>
    <li>The public layers don&rsquo;t say who scored each survey. Beverly works with Cyvl; Brookline&rsquo;s layer counts
    potholes in a column named for Cyvl, but its vendor isn&rsquo;t confirmed here.</li>
    <li>Beverly&rsquo;s layer has no work history beyond free-text notes, so only its survey-level checks run.</li>
  </ul>
</section>
</main>

<footer class="sheet foot">
  <p>Data: <a href="{e(brookline['item'])}">Brookline street layer</a> and <a href="{e(beverly['item'])}">Beverly
  streets_cyvl_update</a> on ArcGIS Online, public, fetched {e(brookline.get('fetched') or '')}. Every number on this page
  is computed from them by the code: <a href="{REPO}">source and tests</a>.</p>
  <p>Built by Aashwat Singh. Not affiliated with Cyvl or either town.</p>
</footer>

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
