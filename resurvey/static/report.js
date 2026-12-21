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
  const cost = (n) => n < 0 ? `${fmt(-n)} savings` : n > 0 ? `${fmt(n)} shortfall` : "no change";
  const STATE = { AUTO_CARRY: "proposed", REVIEW_DATA_ANOMALY: "review", REVIEW_AMBIGUOUS_METADATA: "ambiguous" };
  const CLS = { proposed: "p", review: "r", ambiguous: "a" };
  const BUCKET = { proposed: "Auto-carry", review: "Data anomaly", ambiguous: "Ambiguous record" };
  const byId = new Map(data.queue.map((q) => [q.i, q]));
  let filter = "all";
  let selected = null;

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
    hit.addEventListener("click", () => { if (s.s !== "ok") open(s.i, true); });
    svg.appendChild(hit);
    shapes.set(s.i, p);
  }

  function show(s, ev) {
    const q = byId.get(s.i);
    const what = q ? q.f.map((f) => f.t).join("; ") : "Consistent with the record";
    tip.innerHTML = `<b>${esc(title(s.n))}</b><span>${s.b.toFixed(1)} → ${s.now.toFixed(1)}</span><br>${esc(what)}${q ? `<br><span>${BUCKET[STATE[q.st]]} · ${cost(q.sd)}</span>` : ""}`;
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
    b.dataset.id = q.i;
    b.setAttribute("aria-expanded", "false");
    const change = `${q.b.toFixed(1)} → ${q.now.toFixed(1)}${st === "proposed" ? ` · carry at ${q.p}` : ""}`;
    // A boundary cliff: the dollars hang on one cutoff a point or two from the survey score.
    const cliff = q.cl === null || q.cl === undefined ? "" :
      ` <span class="qcliff" title="${Math.abs(q.now - q.cl).toFixed(1)} points from the ${q.cl} cutoff: a little scoring noise moves the whole amount">cliff ${q.cl}</span>`;
    b.innerHTML = `<span class="qrow"><span class="qn">${esc(title(q.n))}</span><span class="qusd" title="${q.sd < 0 ? "Savings: the survey budgets more than the record supports" : "Shortfall: the survey budgets less than the record supports"}">${q.sd < 0 ? "−" : q.sd > 0 ? "+" : ""}${fmt(q.usd)}</span>
      <span class="qc">${change}${cliff}</span><span class="qt">${esc(q.f.map((f) => f.t).join(" · "))}</span></span>`;
    b.addEventListener("click", () => open(q.i, false));
    b.addEventListener("mouseenter", () => highlight(q.i));
    b.addEventListener("mouseleave", () => highlight(selected));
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
       <dt>Cost</dt><dd>${cost(q.sd)} if the record holds</dd>
       ${q.db === null ? "" : `<dt>Band edge</dt><dd>${q.db.toFixed(1)} points from the nearest treatment cutoff${q.sb ? ` · started in ${esc(q.sb)}` : ""}${q.cl === null || q.cl === undefined ? "" : ` · boundary cliff at ${q.cl}`}</dd>`}
       <dt>Work</dt><dd>${q.w.length ? esc(q.w.join(", ")) : "none on record"}</dd>
       <dt>Reviewers</dt><dd>${esc(q.did)}${q.note ? ` · “${esc(q.note)}”` : ""}</dd></dl>`;
    return d;
  }
  function implied(q) {
    if (!q.rev) return "";
    const m = q.f.map((f) => f.m).filter((x) => x !== null && x !== undefined);
    return m.length ? `<dt>Record implies</dt><dd>${Math.max(...m)}, not applied until a person decides</dd>` : "";
  }
  function render() {
    list.textContent = "";
    const items = data.queue.filter((q) => filter === "all" || STATE[q.st] === filter);
    const frag = document.createDocumentFragment();
    items.slice(0, 120).forEach((q) => frag.appendChild(row(q)));
    if (items.length > 120) {
      const more = document.createElement("li");
      more.className = "qmore";
      more.textContent = `${items.length - 120} more, each under ${fmt(items[119].usd)}. Pick one on the map to see it.`;
      frag.appendChild(more);
    }
    list.appendChild(frag);
    for (const s of data.segs) {
      const p = shapes.get(s.i);
      const visible = s.s === "ok" || filter === "all" || s.s === filter;
      p.classList.toggle("dim", !visible);
    }
    if (selected) expand(selected, false);
  }
  function highlight(id) {
    shapes.forEach((p) => p.classList.remove("sel"));
    if (id && shapes.get(id)) {
      const p = shapes.get(id);
      p.classList.add("sel");
      p.parentNode.appendChild(p);
    }
  }
  function expand(id, scroll) {
    list.querySelectorAll(".qitem").forEach((b) => {
      const on = b.dataset.id === id;
      b.setAttribute("aria-expanded", String(on));
      const li = b.parentElement;
      const old = li.querySelector(".qdetail");
      if (old && !on) old.remove();
      if (on && !old) li.appendChild(detail(byId.get(id)));
      if (on && scroll) list.scrollTo({ top: b.parentElement.offsetTop - list.offsetTop - 8, behavior: "smooth" });
    });
  }
  function open(id, fromMap) {
    const q = byId.get(id);
    if (!q) return;
    selected = selected === id && !fromMap ? null : id;
    if (fromMap && !list.querySelector(`[data-id="${id}"]`)) {
      // Not among the rows shown: put it on top.
      list.prepend(row(q));
    }
    expand(selected, fromMap);
    highlight(selected);
  }

  document.querySelectorAll(".legend button").forEach((b) => b.addEventListener("click", () => {
    filter = b.dataset.filter;
    document.querySelectorAll(".legend button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    render();
  }));
  render();
})();
