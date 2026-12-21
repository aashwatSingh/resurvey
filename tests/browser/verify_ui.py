"""Browser check of the reviewer workbench in index.html: 51 checks in headless Chromium.

Not part of the pytest suite (the runtime and the tests stay standard library + pytest).
Needs Playwright and its Chromium:

    pip install playwright && playwright install chromium
    python tests/browser/verify_ui.py

It serves the repository locally, drives the page, and compares the untouched export byte for byte with
the CLI's review_queue.csv. Exits 1 if any check fails.
"""

import csv
import io
import json
import math
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from resurvey import checks, export  # noqa: E402
from resurvey.__main__ import load  # noqa: E402

HTML = (REPO / "index.html").read_text()
DATA = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', HTML, re.S).group(1))
Q = DATA["queue"]
BY_NAME = {q["n"]: q for q in Q}
REVIEWS = sum(q["st"] != checks.AUTO_CARRY for q in Q)
RESULTS = []


def check(label, ok, detail=""):
    RESULTS.append((label, bool(ok)))
    print(f"{'PASS' if ok else 'FAIL'}  {label}{'' if ok else f'  -- {detail}'}")


# Python mirrors of the page's pricing and money formatting, from the embedded bands only.
def cost(score, area):
    cut, rates = DATA["bands"]["cutoffs"], DATA["bands"]["rates"]
    i = 0
    while i < len(cut) and not score > cut[i]:
        i += 1
    return rates[i] * area


def js_round(x):
    return math.floor(x + 0.5)


def fmt(n):
    if n >= 1e6:
        return f"${n / 1e6:.1f}M"
    if n >= 1e3:
        return f"${js_round(n / 1e3):,}k"
    return f"${n}"


def signed(n):
    r = js_round(n)
    return "$0" if r == 0 else f"{'−' if r < 0 else '+'}{fmt(abs(r))}"


def expected_bar(decisions):
    """decisions: {k: delta}; untouched carries count as carried."""
    total = sum(decisions.get(q["k"], q["sd"] if q["st"] == checks.AUTO_CARRY else 0) for q in Q)
    base = sum(q["sd"] for q in Q if q["st"] == checks.AUTO_CARRY)
    decided = sum(1 for q in Q if q["k"] in decisions and q["st"] != checks.AUTO_CARRY)
    over = sum(1 for q in Q if q["k"] in decisions and q["st"] == checks.AUTO_CARRY)
    tail = f" ({over} auto-carry overridden)" if over else ""
    return f"Reviewed {decided} / {REVIEWS} · Review delta {signed(total - base)} · Plan delta {signed(total)}{tail}"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def find(page, q):
    """Bring a row into the list by searching for its street, then return its button."""
    page.fill("#fsearch", q["n"].lower())
    return page.locator(f'.qitem[data-id="{q["k"]}"]')


def opened(page, q):
    b = find(page, q)
    if b.get_attribute("aria-expanded") != "true":
        b.click()
    return b.locator("xpath=..").locator(".qtri")


def bar(page):
    return " ".join(page.inner_text("#wstat").split())


def download_csv(page, selector="#wexport"):
    with page.expect_download() as info:
        page.click(selector)
    d = info.value
    raw = Path(d.path()).read_bytes()
    return d.suggested_filename, raw, list(csv.DictReader(io.StringIO(raw.decode("utf-8"), newline="")))


def main():
    port = free_port()
    server = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1",
                               "--directory", str(REPO)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}/index.html"
    for _ in range(50):
        try:
            urllib.request.urlopen(url, timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path="/opt/pw-browsers/chromium")
            run(browser, url)
            run_zero_reasons(browser, url)
            browser.close()
    finally:
        server.terminate()
        server.wait()
    failed = [label for label, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)} of {len(RESULTS)} checks passed")
    sys.exit(1 if failed else 0)


def run(browser, url):
    ctx = browser.new_context(accept_downloads=True, viewport={"width": 1400, "height": 1000})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())
    page.goto(url)

    # Untouched export: byte-for-byte the command's review_queue.csv for the same snapshot.
    cfg = checks.Config()
    cli = export.to_csv(export.queue_rows(checks.run(load("brookline"), cfg), cfg)).encode("utf-8")
    name, raw, rows = download_csv(page)
    check("untouched full export is byte-identical to the CLI review_queue.csv", raw == cli,
          f"{len(raw)} vs {len(cli)} bytes")
    check("export file is named for the town and snapshot", name == f"resurvey-brookline-handoff-{DATA['sha'][:8]}.csv", name)
    check(f"initial bar: {expected_bar({})}", bar(page) == expected_bar({}), bar(page))

    # (a) Filters, cliffs, search and selection go into the hash and come back on reload.
    hammond = BY_NAME["HAMMOND ST-01"]
    page.click('.legend button[data-filter="review"]')
    page.click("#fcliff")
    page.fill("#fsearch", "hammond st")
    page.click(f'.qitem[data-id="{hammond["k"]}"]')
    want = f"#map&f=review&c=1&q=hammond%20st&sel={hammond['k']}"
    check("hash mirrors filters, encoded search and selection", page.evaluate("location.hash") == want,
          page.evaluate("location.hash"))
    page.reload()
    check("reload restores the bucket pill", page.get_attribute('.legend button[data-filter="review"]', "aria-pressed") == "true")
    check("reload restores the cliffs toggle", page.get_attribute("#fcliff", "aria-pressed") == "true")
    check("reload restores the decoded search", page.input_value("#fsearch") == "hammond st")
    check("reload re-opens the selected row",
          page.get_attribute(f'.qitem[data-id="{hammond["k"]}"]', "aria-expanded") == "true")
    check("filtered export link shows the filtered count", page.is_visible("#wfilt")
          and page.inner_text("#wfilt span") == str(sum(1 for q in Q if q["st"] != checks.AUTO_CARRY
                                                       and q["cl"] is not None and "hammond st" in q["n"].lower())))
    page.click('.legend button[data-filter="all"]')
    page.click("#fcliff")
    page.fill("#fsearch", "")
    page.click(f'.qitem[data-id="{hammond["k"]}"]')  # close it
    check("all defaults leave a plain #map", page.evaluate("location.hash") == "#map", page.evaluate("location.hash"))

    # (b) Triage: invalid custom input is refused, one accept-reference and one custom PCI move the bar.
    decisions = {}
    tri = opened(page, hammond)
    for bad, words in (("0", "placeholder"), ("101", "above 0, up to 100"), ("abc", "Not a number"), ("", "Enter a PCI")):
        tri.locator(".qcus").fill(bad)
        tri.locator('button[data-act="custom"]').click()
        check(f"custom PCI {bad!r} is refused inline", words in tri.locator(".qerr").inner_text(),
              tri.locator(".qerr").inner_text())
    check("refused input decides nothing", bar(page) == expected_bar({}), bar(page))
    tri.locator('button[data-act="accept_reference"]').click()
    decisions[hammond["k"]] = cost(hammond["ref"], hammond["a"]) - cost(hammond["now"], hammond["a"])
    check("accept reference on Hammond St-01 prices at its pipeline delta", abs(decisions[hammond["k"]] - hammond["sd"]) <= 1)
    check(f"bar after accept: {expected_bar(decisions)}", bar(page) == expected_bar(decisions), bar(page))
    opened(page, hammond).locator(".qnote").fill("Photos show fresh patching")

    carlton = BY_NAME["CARLTON ST-03"]   # aged reference 90.0013: must price as Defer, not Routine
    tri = opened(page, carlton)
    tri.locator('button[data-act="accept_reference"]').click()
    decisions[carlton["k"]] = cost(carlton["ref"], carlton["a"]) - cost(carlton["now"], carlton["a"])
    check("Carlton St-03's band-edge reference prices at its pipeline delta",
          abs(decisions[carlton["k"]] - carlton["sd"]) <= 1, (decisions[carlton["k"]], carlton["sd"]))
    check("bar after the second accept", bar(page) == expected_bar(decisions), bar(page))

    custom_row = next(q for q in Q if q["st"] == checks.REVIEW_DATA_ANOMALY and q["zr"] is None and q["a"]
                      and q["k"] not in decisions and cost(72, q["a"]) != cost(q["now"], q["a"]))
    tri = opened(page, custom_row)
    tri.locator(".qcus").fill("72")
    tri.locator(".qcus").press("Enter")
    decisions[custom_row["k"]] = cost(72, custom_row["a"]) - cost(custom_row["now"], custom_row["a"])
    check(f"bar after a custom 72 on {custom_row['n'].title()}", bar(page) == expected_bar(decisions), bar(page))
    check("decided row shows its tag when collapsed",
          "✓ 72" in find(page, custom_row).inner_text())

    # Single-row Clear, on an overridden auto-carry.
    carry = next(q for q in Q if q["st"] == checks.AUTO_CARRY and q["sd"] != 0)
    tri = opened(page, carry)
    tri.locator('button[data-act="keep_survey"]').click()
    with_carry = {**decisions, carry["k"]: 0}
    check("keeping the survey on a carry shows one override", bar(page) == expected_bar(with_carry)
          and "(1 auto-carry overridden)" in bar(page), bar(page))
    opened(page, carry).locator('button[data-act="clear"]').click()
    check("Clear undoes that street only", bar(page) == expected_bar(decisions), bar(page))
    check("a cleared row has no Clear button", opened(page, carry).locator('button[data-act="clear"]').count() == 0)

    # (c) Decisions survive a reload.
    page.reload()
    check("reload keeps the decisions and the bar", bar(page) == expected_bar(decisions), bar(page))
    tri = opened(page, hammond)
    check("reload keeps the pressed action and the note",
          tri.locator('button[data-act="accept_reference"]').get_attribute("aria-pressed") == "true"
          and tri.locator(".qnote").input_value() == "Photos show fresh patching")

    # (d) Initials typed after triage still sign every decision at export; the CSV parses cleanly.
    page.fill("#winit", "ab")
    check("initials are upper-cased", page.input_value("#winit") == "AB")
    _, raw, rows = download_csv(page)
    by = {(r["segment_id"], r["name"]): r for r in rows}
    check("full handoff has every queue row", len(rows) == len(Q), len(rows))
    check("header is export.QUEUE_COLUMNS", list(rows[0]) == list(export.QUEUE_COLUMNS))
    h = by[(hammond["id"], hammond["n"])]
    check("accepted row: accept_reference, approved = reference, initials, note",
          (h["reviewer_action"], h["approved_pci"], h["reviewer_initials"], h["reviewer_note"])
          == ("accept_reference", h["reference_pci"], "AB", "Photos show fresh patching"), h)
    c = by[(custom_row["id"], custom_row["n"])]
    check("custom row: custom, approved 72, initials", (c["reviewer_action"], c["approved_pci"], c["reviewer_initials"])
          == ("custom", "72", "AB"), c)
    u = by[(carry["id"], carry["n"])]
    check("untouched carry: auto_carry with the carried score, no initials",
          (u["reviewer_action"], u["approved_pci"], u["reviewer_initials"]) == ("auto_carry", u["reference_pci"], ""), u)
    pend = [r for r in rows if r["bucket"] != checks.AUTO_CARRY and (r["segment_id"], r["name"]) not in
            {(hammond["id"], hammond["n"]), (custom_row["id"], custom_row["n"]), (carlton["id"], carlton["n"])}]
    check("untouched reviews: pending, blank approved, initials and note",
          all((r["reviewer_action"], r["approved_pci"], r["reviewer_initials"], r["reviewer_note"]) == ("pending", "", "", "")
              for r in pend))
    numeric = [c for c in export.QUEUE_COLUMNS if c not in export.TEXT_COLUMNS and c != "boundary_cliff"]
    negatives = [r["signed_cost_delta"] for r in rows if r["signed_cost_delta"].startswith("-")]
    check("negative deltas are plain numbers", negatives and all(re.fullmatch(r"-\d+", x) for x in negatives), negatives[:3])
    check("no numeric cell is formula-escaped", all(not r[c].startswith("'") for r in rows for c in numeric))
    check("numeric cells parse as numbers", all(r[c] == "" or float(r[c]) is not None for r in rows for c in numeric))
    check("CSV uses CRLF line ends", raw.count(b"\r\n") == len(rows) + 1 and b"\n" not in raw.replace(b"\r\n", b""))

    # (e) Reset clears decisions, notes, initials and the saved state.
    page.click("#wreset")
    check("reset empties the bar", bar(page) == expected_bar({}), bar(page))
    check("reset empties initials", page.input_value("#winit") == "")
    key = f"resurvey:reviews:{DATA['sha']}"
    check("reset removes the saved state", page.evaluate(f"localStorage.getItem({json.dumps(key)})") is None)
    page.reload()
    check("reset holds after reload", bar(page) == expected_bar({}) and page.input_value("#winit") == "", bar(page))
    check("no page errors", not errors, errors)
    ctx.close()


def run_zero_reasons(browser, url):
    """Brookline has no $0-priced flags, so two rows are relabeled in a served copy of the page."""
    data = json.loads(json.dumps(DATA))
    pool = [q for q in data["queue"] if q["st"] != checks.AUTO_CARRY and q["zr"] is None and q["a"] and q["sd"]]
    dup, sent = pool[0], pool[1]
    dup["zr"] = "dup_id"
    sent["zr"], sent["ref"], sent["rs"] = "sentinel", None, None
    html = re.sub(r'(<script id="data" type="application/json">).*?(</script>)',
                  lambda m: m.group(1) + json.dumps(data, separators=(",", ":")) + m.group(2), HTML, flags=re.S)
    ctx = browser.new_context(viewport={"width": 1400, "height": 1000})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    zurl = url.replace("index.html", "zero.html")
    page.route(zurl, lambda route: route.fulfill(status=200, content_type="text/html", body=html))
    page.goto(zurl)
    base = expected_bar({})

    tri = opened(page, dup)
    tri.locator(".qcus").fill("40")
    tri.locator('button[data-act="custom"]').click()
    check("dup_id row stays $0 with a custom PCI", bar(page) == base.replace(f"Reviewed 0 / {REVIEWS}", f"Reviewed 1 / {REVIEWS}"),
          bar(page))
    check("dup_id row says why it is $0", "Priced at $0" in opened(page, dup).inner_text())

    tri = opened(page, sent)
    check("sentinel row disables Accept reference", tri.locator('button[data-act="accept_reference"]').is_disabled())
    keep = tri.locator('button[data-act="keep_survey"]')
    check("sentinel row disables Keep survey, with a reason", keep.is_disabled() and "cannot be kept as PCI" in (keep.get_attribute("title") or ""))
    acc = tri.locator('button[data-act="accept_reference"]')
    check("sentinel Accept reference explains the custom path", "Enter a custom PCI" in (acc.get_attribute("title") or ""))
    tri.locator(".qcus").fill("50")
    tri.locator('button[data-act="custom"]').click()
    full = cost(50, sent["a"])
    want = expected_bar({dup["k"]: 0, sent["k"]: full})
    check(f"sentinel custom 50 prices at the full treatment cost (+{full:,.0f})", bar(page) == want, (bar(page), want))
    check("sentinel custom shows the full-cost note", "Full treatment cost from unrated/placeholder baseline" in opened(page, sent).inner_text())
    check("bar labels carry help tooltips", page.get_attribute("#wstat .help", "title").startswith("Exposure change from your triage"))
    check("no page errors on the relabeled page", not errors, errors)
    ctx.close()


if __name__ == "__main__":
    main()
