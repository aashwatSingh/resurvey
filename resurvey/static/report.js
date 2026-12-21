(() => {
  const data = JSON.parse(document.getElementById("data").textContent);
  const svg = document.getElementById("mapsvg");
  const tip = document.getElementById("tip");
  const list = document.getElementById("queue");
  const NS = "http://www.w3.org/2000/svg";
  const fmt = (n) => n >= 1e6 ? `$${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `$${Math.round(n / 1e3).toLocaleString()}k` : `$${n}`;
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const title = (s) => s.toLowerCase().replace(/\b([a-z])/g, (m) => m.toUpperCase()).replace(/\b(Eb|Wb|Nb|Sb)\b/g, (m) => m.toUpperCase());
  // Signed treatment cost if the record holds, against the survey as delivered.
  const cost$ = (n) => n < 0 ? `${fmt(-n)} savings` : n > 0 ? `${fmt(n)} shortfall` : "no change";
  const signed = (n) => { const r = Math.round(n); return r === 0 ? "$0" : `${r < 0 ? "−" : "+"}${fmt(Math.abs(r))}`; };
  const STATE = { AUTO_CARRY: "proposed", REVIEW_DATA_ANOMALY: "review", REVIEW_AMBIGUOUS_METADATA: "ambiguous" };
  const CLS = { proposed: "p", review: "r", ambiguous: "a" };
  const BUCKET = { proposed: "Auto-carry", review: "Data anomaly", ambiguous: "Ambiguous record" };
  const FILTERS = new Set(["all", "proposed", "review", "ambiguous"]);

  // The handoff CSV: the same columns, in the same order, as python -m resurvey run's review_queue.csv
  // (export.QUEUE_COLUMNS; a test holds them equal). Text columns are guarded against formulas.
  const COLUMNS = ["segment_id", "name", "bucket", "findings", "prior_pci", "survey_pci", "reference_pci",
    "reference_source", "signed_cost_delta", "abs_cost_delta", "boundary_cliff", "cliff_edge", "area_sy", "detail",
    "reviewer_action", "approved_pci", "reviewer_initials", "reviewer_note"];
  const TEXT = ["segment_id", "name", "bucket", "findings", "reference_source", "detail", "reviewer_action",
    "reviewer_initials", "reviewer_note"];
  // A decision is one of three actions; an untouched row exports as "auto_carry" or "pending".
  const LABEL = { accept_reference: "✓ reference", keep_survey: "✓ survey", custom: "✓ custom" };
  // Flags the pipeline prices at $0. These three stay at $0 whatever a person decides: a repeated or
  // missing ID or a missing area can't say which road, or how much of it, the money is for.
  const ZERO_ALWAYS = { dup_id: "the segment ID is on more than one row", missing_id: "the row has no segment ID",
    no_area: "the segment has no area" };
  // A "sentinel" survey score (0, -999, ...) has no survey cost: only a custom PCI prices it, at full cost.

  const byId = new Map(data.queue.map((q) => [q.i, q]));
  const byK = new Map(data.queue.map((q) => [q.k, q]));
  const S = { f: "all", c: false, q: "", sel: null };

  // Treatment cost from plan.py's bands, embedded in the page: strict cutoffs, rates per square yard.
  function cost(score, area) {
    const { cutoffs, rates } = data.bands;
    let i = 0;
    while (i < cutoffs.length && !(score > cutoffs[i])) i += 1;
    return rates[i] * area;
  }

  // Decisions, saved in this browser under the snapshot's hash: a new snapshot never inherits them.
  const KEY = `resurvey:reviews:${data.sha}`;
  let store = { v: 1, initials: "", rows: {} };
  let canSave = true;
  const validPci = (x) => typeof x === "number" && Number.isFinite(x) && x > 0 && x <= 100;
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || "null");
    if (saved && saved.v === 1 && saved.rows && typeof saved.rows === "object") {
      store.initials = String(saved.initials || "").replace(/[^A-Z]/g, "").slice(0, 4);
      for (const [k, d] of Object.entries(saved.rows)) {
        if (!byK.has(k) || !d || typeof d !== "object") continue;
        const ok = !d.a || (d.a === "custom" ? validPci(d.p) : d.a in LABEL);
        if (ok) store.rows[k] = { a: d.a || null, p: d.a === "custom" ? d.p : null, n: String(d.n || "").slice(0, 120) };
      }
    }
    localStorage.setItem(`${KEY}:probe`, "1");
    localStorage.removeItem(`${KEY}:probe`);
  } catch (err) {
    canSave = false;
  }
  function save() {
    if (!canSave) return;
    try { localStorage.setItem(KEY, JSON.stringify(store)); } catch (err) { canSave = false; saveWarning(); }
  }

  const decision = (q) => { const d = store.rows[q.k]; return d && d.a ? d : null; };
  const approved = (q, d) => d.a === "accept_reference" ? q.ref : d.a === "keep_survey" ? q.now : d.p;
  function decisionDelta(q, d) {
    if (q.zr in ZERO_ALWAYS || !(q.a > 0)) return 0;
    if (q.zr === "sentinel") return d.a === "custom" && validPci(d.p) ? cost(d.p, q.a) : 0;
    const s = approved(q, d);
    return s === null || s === undefined ? 0 : cost(s, q.a) - cost(q.now, q.a);
  }
  // What the plan moves by on this row: a decision's delta, else the carry as carried, else nothing yet.
  function activeDelta(q) {
    const d = decision(q);
    return d ? decisionDelta(q, d) : q.st === "AUTO_CARRY" ? q.sd : 0;
  }
  const baselineAutoCarry = data.queue.reduce((t, q) => t + (q.st === "AUTO_CARRY" ? q.sd : 0), 0);

  // Map: gray streets first, flagged ones on top, a wide transparent hit path on each.
  const shapes = new Map();
  const order = { ok: 0, ambiguous: 1, proposed: 2, review: 3 };
  for (const s of [...data.segs].sort((a, b) => order[a.s] - order[b.s])) {
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", s.d);
    p.setAttribute("class", s.s);
    svg.appendChild(p);
    const hit = document.createElementNS(NS, "path");
    hit.setAttribute("d", s.d);
    hit.setAttribute("class", "hit");
    hit.addEventListener("pointerenter", (ev) => show(s, ev));
    hit.addEventListener("pointermove", (ev) => move(ev));
    hit.addEventListener("pointerleave", () => (tip.hidden = true));
    hit.addEventListener("click", () => { const q = byId.get(s.i); if (s.s !== "ok" && q) open(q.k, true); });
    svg.appendChild(hit);
    shapes.set(s.i, p);
  }

  function show(s, ev) {
    const q = byId.get(s.i);
    const what = q ? q.f.map((f) => f.t).join("; ") : "Consistent with the record";
    tip.innerHTML = `<b>${esc(title(s.n))}</b><span>${s.b.toFixed(1)} → ${s.now.toFixed(1)}</span><br>${esc(what)}${q ? `<br><span>${BUCKET[STATE[q.st]]} · ${cost$(q.sd)}</span>` : ""}`;
    tip.hidden = false;
    move(ev);
  }
  function move(ev) {
    const box = svg.parentElement.getBoundingClientRect();
    let x = ev.clientX - box.left + 14, y = ev.clientY - box.top + 14;
    if (x + 260 > box.width) x = ev.clientX - box.left - 270;
    tip.style.left = `${Math.max(4, x)}px`;
    tip.style.top = `${y}px`;
  }

  // Queue.
  function row(q) {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.type = "button";
    const st = STATE[q.st];
    b.className = `qitem ${CLS[st]}`;
    b.dataset.id = q.k;
    b.setAttribute("aria-expanded", "false");
    const change = `${q.b.toFixed(1)} → ${q.now.toFixed(1)}${st === "proposed" ? ` · carry at ${q.p}` : ""}`;
    // A boundary cliff: the dollars hang on one cutoff a point or two from the survey score.
    const cliff = q.cl === null || q.cl === undefined ? "" :
      ` <span class="qcliff" title="${Math.abs(q.now - q.cl).toFixed(1)} points from the ${q.cl} cutoff: a little scoring noise moves the whole amount">cliff ${q.cl}</span>`;
    const d = decision(q);
    const done = d ? ` <span class="qdone">${d.a === "custom" ? `✓ ${d.p}` : LABEL[d.a]}</span>` : "";
    b.innerHTML = `<span class="qrow"><span class="qn">${esc(title(q.n))}</span><span class="qusd" title="${q.sd < 0 ? "Savings: the survey budgets more than the record supports" : "Shortfall: the survey budgets less than the record supports"}">${q.sd < 0 ? "−" : q.sd > 0 ? "+" : ""}${fmt(q.usd)}</span>
      <span class="qc">${change}${cliff}${done}</span><span class="qt">${esc(q.f.map((f) => f.t).join(" · "))}</span></span>`;
    b.addEventListener("click", () => open(q.k, false));
    b.addEventListener("mouseenter", () => highlight(q.k));
    b.addEventListener("mouseleave", () => highlight(S.sel));
    li.appendChild(b);
    return li;
  }
  function detail(q) {
    const d = document.createElement("div");
    d.className = "qdetail";
    d.innerHTML = q.f.map((f) => `<p>${esc(f.d)}${f.x ? ` <span class="fx">${esc(f.x)}</span>` : ""}</p>`).join("") +
      `<dl><dt>2023</dt><dd>${q.pub.toFixed(1)} published${q.src === "scored again" ? `, ${q.b.toFixed(1)} scored again` : ""}</dd>
       <dt>2025</dt><dd>${q.now.toFixed(1)} · ${esc(q.band)}</dd>
       ${q.rev ? "" : `<dt>Plan</dt><dd>${q.p} · ${esc(q.pband)}</dd>`}
       ${implied(q)}
       <dt>Bucket</dt><dd>${BUCKET[STATE[q.st]]}</dd>
       <dt>Cost</dt><dd>${cost$(q.sd)} if the record holds</dd>
       ${q.db === null ? "" : `<dt>Band edge</dt><dd>${q.db.toFixed(1)} points from the nearest treatment cutoff${q.sb ? ` · started in ${esc(q.sb)}` : ""}${q.cl === null || q.cl === undefined ? "" : ` · boundary cliff at ${q.cl}`}</dd>`}
       <dt>Work</dt><dd>${q.w.length ? esc(q.w.join(", ")) : "none on record"}</dd>
       <dt>Reviewers</dt><dd>${esc(q.did)}${q.note ? ` · “${esc(q.note)}”` : ""}</dd></dl>`;
    d.appendChild(triage(q));
    return d;
  }
  function implied(q) {
    if (!q.rev) return "";
    const m = q.f.map((f) => f.m).filter((x) => x !== null && x !== undefined);
    return m.length ? `<dt>Record implies</dt><dd>${Math.max(...m)}, not applied until a person decides</dd>` : "";
  }

  // Triage: only on the open row. Accept the reference, keep the survey, or set a custom PCI.
  function checkCustom(text) {
    const t = String(text).trim();
    if (t === "") return { msg: "Enter a PCI above 0, up to 100." };
    const n = Number(t);
    if (!Number.isFinite(n)) return { msg: "Not a number. Enter a PCI above 0, up to 100." };
    if (n === 0) return { msg: "0 is the placeholder GIS layers use for “no score”. Enter the road’s real PCI, above 0." };
    if (n < 0 || n > 100) return { msg: "A PCI runs above 0, up to 100." };
    return { value: Math.round(n * 100) / 100 };
  }
  function triage(q) {
    const box = document.createElement("div");
    box.className = "qtri";
    const d = decision(q);
    const noRef = q.ref === null || q.ref === undefined;
    const placeholder = q.zr === "sentinel";
    const pressed = (a) => `aria-pressed="${d ? d.a === a : false}"`;
    const zero = q.zr in ZERO_ALWAYS ? `Priced at $0 whatever you decide: ${ZERO_ALWAYS[q.zr]}.` :
      placeholder ? "The survey score is a placeholder, so it has no survey cost: a custom PCI is priced at its full treatment cost." : "";
    box.innerHTML = `<div class="qact" role="group" aria-label="Decision for ${esc(title(q.n))}">
        <button type="button" data-act="accept_reference" ${pressed("accept_reference")} ${noRef || placeholder ? `disabled title="${placeholder ? "Enter a custom PCI to replace a placeholder or invalid survey score." : "No reference score: a missing score has nothing to compare against"}"` : ""}>Accept reference${noRef ? "" : ` ${q.ref}${q.rs ? ` (${q.rs})` : ""}`}</button>
        <button type="button" data-act="keep_survey" ${pressed("keep_survey")} ${placeholder ? `disabled title="Placeholder or invalid survey score cannot be kept as PCI."` : ""}>Keep survey${placeholder ? "" : ` ${q.now}`}</button>
        <input class="qcus" inputmode="decimal" placeholder="PCI" aria-label="Custom PCI" value="${d && d.a === "custom" ? d.p : ""}">
        <button type="button" data-act="custom" ${pressed("custom")}>Set custom</button>
        ${d ? `<button type="button" data-act="clear" title="Undo the decision on this street only">Clear</button>` : ""}
      </div>
      <input class="qnote" maxlength="120" placeholder="Note (optional)" aria-label="Reviewer note" value="${esc((store.rows[q.k] || {}).n || "")}">
      <p class="qerr" role="alert"></p>${zero ? `<p class="qz">${zero}</p>` : ""}${placeholder && d && d.a === "custom" && q.a > 0 ? `<p class="qz">Full treatment cost from unrated/placeholder baseline</p>` : ""}`;
    const err = box.querySelector(".qerr");
    const custom = box.querySelector(".qcus");
    const note = box.querySelector(".qnote");
    const setCustom = () => {
      const r = checkCustom(custom.value);
      if (r.msg) {
        err.textContent = r.msg;
        custom.setAttribute("aria-invalid", "true");
        return;
      }
      decide(q, "custom", r.value);
    };
    box.addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-act]");
      if (!b || b.disabled) return;
      const act = b.dataset.act;
      if (act === "custom") setCustom();
      else if (act === "clear") { delete store.rows[q.k]; save(); refresh(q); }
      else decide(q, act, null);
    });
    custom.addEventListener("keydown", (ev) => { if (ev.key === "Enter") setCustom(); });
    custom.addEventListener("input", () => { err.textContent = ""; custom.removeAttribute("aria-invalid"); });
    note.addEventListener("input", () => {
      store.rows[q.k] = { a: null, p: null, ...(store.rows[q.k] || {}), n: note.value.slice(0, 120) };
      save();
    });
    return box;
  }
  function decide(q, a, p) {
    store.rows[q.k] = { a, p, n: (store.rows[q.k] || {}).n || "" };
    save();
    refresh(q);
  }
  // Redraw one row in place (the list keeps its scroll) and the bar.
  function refresh(q) {
    const b = list.querySelector(`.qitem[data-id="${CSS.escape(q.k)}"]`);
    if (b) {
      const li = row(q);
      b.parentElement.replaceWith(li);
      if (S.sel === q.k) {
        li.firstChild.setAttribute("aria-expanded", "true");
        li.appendChild(detail(q));
      }
    }
    bar();
  }

  // The bar: reviewed review rows, and the plan's movement with and without the carries.
  const wstat = document.getElementById("wstat");
  const winit = document.getElementById("winit");
  const wfilt = document.getElementById("wfilt");
  const wsave = document.getElementById("wsave");
  function bar() {
    let decided = 0, reviews = 0, total = 0, overridden = 0;
    for (const q of data.queue) {
      const d = decision(q);
      if (q.st === "AUTO_CARRY") overridden += d && d.a !== "accept_reference" ? 1 : 0;
      else { reviews += 1; decided += d ? 1 : 0; }
      total += activeDelta(q);
    }
    wstat.innerHTML = `Reviewed <b>${decided} / ${reviews}</b> · <span class="help" title="Exposure change from your triage decisions beyond auto-carried scores">Review delta <b>${signed(total - baselineAutoCarry)}</b></span> · <span class="help" title="Combined exposure change of auto-carries plus your decisions vs. raw survey scores">Plan delta <b>${signed(total)}</b></span>${overridden ? ` (${overridden} auto-carry overridden)` : ""}`;
  }
  function saveWarning() {
    if (canSave) return;
    wsave.textContent = "This browser isn’t saving decisions (storage is blocked). Export before you leave the page.";
    wsave.classList.add("warn");
  }

  // Filters, search and the selected row, mirrored in the address: #map&f=review&c=1&q=beacon&sel=<k>.
  function visible(q) {
    if (S.f !== "all" && STATE[q.st] !== S.f) return false;
    if (S.c && (q.cl === null || q.cl === undefined)) return false;
    if (!S.q) return true;
    const t = S.q.toLowerCase();
    return q.n.toLowerCase().includes(t) || String(q.id).toLowerCase().startsWith(t);
  }
  const filtered = () => S.f !== "all" || S.c || S.q !== "";
  function readHash() {
    const h = location.hash.slice(1);
    if (!h.startsWith("map&")) return false;
    Object.assign(S, { f: "all", c: false, q: "", sel: null });
    for (const part of h.split("&").slice(1)) {
      const eq = part.indexOf("=");
      if (eq < 0) continue;
      let val;
      try { val = decodeURIComponent(part.slice(eq + 1)); } catch (err) { continue; }
      const key = part.slice(0, eq);
      if (key === "f" && FILTERS.has(val)) S.f = val;
      else if (key === "c") S.c = val === "1";
      else if (key === "q") S.q = val.slice(0, 80);
      else if (key === "sel" && byK.has(val)) S.sel = val;
    }
    return true;
  }
  function writeHash() {
    const parts = [];
    if (S.f !== "all") parts.push(`f=${S.f}`);
    if (S.c) parts.push("c=1");
    if (S.q) parts.push(`q=${encodeURIComponent(S.q)}`);
    if (S.sel) parts.push(`sel=${encodeURIComponent(S.sel)}`);
    const want = parts.length ? `#map&${parts.join("&")}` : location.hash.startsWith("#map") ? "#map" : "";
    if (want !== location.hash) history.replaceState(null, "", want || location.pathname + location.search);
  }
  function syncControls() {
    document.querySelectorAll(".legend button").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.filter === S.f)));
    document.getElementById("fcliff").setAttribute("aria-pressed", String(S.c));
    document.getElementById("fsearch").value = S.q;
  }

  function render() {
    list.textContent = "";
    const items = data.queue.filter(visible);
    const frag = document.createDocumentFragment();
    items.slice(0, 120).forEach((q) => frag.appendChild(row(q)));
    if (items.length > 120) {
      const more = document.createElement("li");
      more.className = "qmore";
      more.textContent = `${items.length - 120} more, each under ${fmt(items[119].usd)}. Pick one on the map to see it.`;
      frag.appendChild(more);
    } else if (!items.length) {
      const none = document.createElement("li");
      none.className = "qmore";
      none.textContent = "Nothing in the queue matches.";
      frag.appendChild(none);
    }
    list.appendChild(frag);
    for (const s of data.segs) {
      const q = byId.get(s.i);
      shapes.get(s.i).classList.toggle("dim", s.s !== "ok" && !(q && visible(q)));
    }
    wfilt.hidden = !filtered();
    wfilt.querySelector("span").textContent = String(items.length);
    if (S.sel) {
      if (!list.querySelector(`.qitem[data-id="${CSS.escape(S.sel)}"]`)) list.prepend(row(byK.get(S.sel)));
      expand(S.sel, false);
    }
    highlight(S.sel);
  }
  function highlight(k) {
    shapes.forEach((p) => p.classList.remove("sel"));
    const q = k ? byK.get(k) : null;
    const p = q ? shapes.get(q.i) : null;
    if (p) {
      p.classList.add("sel");
      p.parentNode.appendChild(p);
    }
  }
  function expand(k, scroll) {
    list.querySelectorAll(".qitem").forEach((b) => {
      const on = b.dataset.id === k;
      b.setAttribute("aria-expanded", String(on));
      const li = b.parentElement;
      const old = li.querySelector(".qdetail");
      if (old && !on) old.remove();
      if (on && !old) li.appendChild(detail(byK.get(k)));
      if (on && scroll) list.scrollTo({ top: b.parentElement.offsetTop - list.offsetTop - 8, behavior: "smooth" });
    });
  }
  function open(k, fromMap) {
    const q = byK.get(k);
    if (!q) return;
    S.sel = S.sel === k && !fromMap ? null : k;
    if (S.sel && !list.querySelector(`.qitem[data-id="${CSS.escape(k)}"]`)) {
      // Not among the rows shown: put it on top.
      list.prepend(row(q));
    }
    expand(S.sel, fromMap);
    highlight(S.sel);
    writeHash();
  }

  // Export: every row by default, so a GIS import never silently loses a segment to a filter.
  function base(q) {
    return {
      segment_id: q.id, name: q.n === q.id ? "" : q.n, bucket: q.st, findings: q.f.map((f) => f.c).join(";"),
      prior_pci: q.pb, survey_pci: q.now, reference_pci: q.ref, reference_source: q.rs || "",
      signed_cost_delta: q.sd, abs_cost_delta: q.usd, boundary_cliff: q.cl !== null && q.cl !== undefined,
      cliff_edge: q.cl, area_sy: q.a, detail: q.f.map((f) => f.d).join(" | "),
    };
  }
  function handoff(q) {
    const r = base(q);
    const d = decision(q);
    if (d) {
      // Initials are read now, at export: typed after triage, they still sign every decision.
      Object.assign(r, { reviewer_action: d.a, approved_pci: approved(q, d), reviewer_initials: store.initials,
        reviewer_note: d.n || "" });
    } else if (q.st === "AUTO_CARRY") {
      Object.assign(r, { reviewer_action: "auto_carry", approved_pci: q.ref, reviewer_initials: "", reviewer_note: "" });
    } else {
      Object.assign(r, { reviewer_action: "pending", approved_pci: null, reviewer_initials: "", reviewer_note: "" });
    }
    return r;
  }
  // RFC 4180 with CRLF; a text cell that starts like a formula gets a leading ' (never a number).
  function cell(col, x) {
    if (x === null || x === undefined) return "";
    if (typeof x === "boolean") return x ? "true" : "false";
    let s = String(x);
    if (TEXT.includes(col) && /^[=+\-@\t\r]/.test(s)) s = `'${s}`;
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  }
  function csv(rows) {
    const sorted = rows.slice().sort((a, b) => b.usd - a.usd || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
    const lines = [COLUMNS.join(",")];
    for (const q of sorted) {
      const r = handoff(q);
      lines.push(COLUMNS.map((c) => cell(c, r[c])).join(","));
    }
    return `${lines.join("\r\n")}\r\n`;
  }
  function download(rows, suffix) {
    const blob = new Blob([csv(rows)], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `resurvey-${data.town}-handoff${suffix}-${data.sha.slice(0, 8)}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  document.querySelectorAll(".legend button").forEach((b) => b.addEventListener("click", () => {
    S.f = b.dataset.filter;
    syncControls();
    render();
    writeHash();
  }));
  document.getElementById("fcliff").addEventListener("click", () => {
    S.c = !S.c;
    syncControls();
    render();
    writeHash();
  });
  document.getElementById("fsearch").addEventListener("input", (ev) => {
    S.q = ev.target.value.trim().slice(0, 80);
    render();
    writeHash();
  });
  winit.value = store.initials;
  winit.addEventListener("input", () => {
    store.initials = winit.value.toUpperCase().replace(/[^A-Z]/g, "").slice(0, 4);
    winit.value = store.initials;
    save();
  });
  document.getElementById("wexport").addEventListener("click", () => download(data.queue, ""));
  wfilt.addEventListener("click", () => download(data.queue.filter(visible), "-filtered"));
  document.getElementById("wreset").addEventListener("click", () => {
    const n = Object.values(store.rows).filter((d) => d.a).length;
    if (!n && !store.initials && !Object.keys(store.rows).length) return;
    if (!confirm(`Clear ${n} saved decision${n === 1 ? "" : "s"}, notes and initials for this snapshot?`)) return;
    store = { v: 1, initials: "", rows: {} };
    try { localStorage.removeItem(KEY); } catch (err) { /* nothing saved */ }
    winit.value = "";
    render();
    bar();
  });
  window.addEventListener("hashchange", () => {
    if (readHash()) { syncControls(); render(); } else if (location.hash === "#map") writeHash();
  });

  const restored = readHash();
  syncControls();
  render();
  bar();
  saveWarning();
  if (restored) {
    document.getElementById("map").scrollIntoView();
    if (S.sel) expand(S.sel, true);   // the shared row, scrolled into view in the list
  }
})();
