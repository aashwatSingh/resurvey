(() => {
  const root = document.documentElement;
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");

  // Buttons: the light follows the pointer.
  document.addEventListener("pointermove", (ev) => {
    const btn = ev.target instanceof Element && ev.target.closest(".btn");
    if (!btn) return;
    const r = btn.getBoundingClientRect();
    btn.style.setProperty("--mx", (ev.clientX - r.left) + "px");
    btn.style.setProperty("--my", (ev.clientY - r.top) + "px");
  }, { passive: true });

  // The bar fades out while scrolling down and back in while scrolling up, and marks the section in view.
  const bar = document.querySelector("[data-bar]");
  if (bar) {
    let lastY = window.scrollY, queued = false;
    const onScroll = () => {
      queued = false;
      const y = window.scrollY, dy = y - lastY;
      if (y < 160 || dy < -8) bar.classList.remove("is-hidden");
      else if (dy > 8 && !bar.contains(document.activeElement)) bar.classList.add("is-hidden");
      if (Math.abs(dy) > 8 || y < 160) lastY = y;
    };
    window.addEventListener("scroll", () => { if (!queued) { queued = true; requestAnimationFrame(onScroll); } }, { passive: true });
    bar.addEventListener("focusin", () => bar.classList.remove("is-hidden"));
    const links = new Map([...bar.querySelectorAll("a.nav-link")].map((a) => [a.hash.slice(1), a]));
    const spy = new IntersectionObserver((entries) => {
      for (const en of entries) {
        if (!en.isIntersecting) continue;
        links.forEach((a, id) => (id === en.target.id ? a.setAttribute("aria-current", "true") : a.removeAttribute("aria-current")));
      }
    }, { rootMargin: "-45% 0px -50% 0px" });
    links.forEach((_, id) => { const s = document.getElementById(id); if (s) spy.observe(s); });
  }

  // Where CSS scroll timelines are missing, reveal pieces below the fold with an observer, once each.
  if (!(window.CSS && CSS.supports("animation-timeline: view()")) && "IntersectionObserver" in window) {
    root.classList.add("io-reveal");
    const io = new IntersectionObserver((entries) => {
      for (const en of entries) {
        if (!en.isIntersecting) continue;
        en.target.classList.remove("is-out");
        io.unobserve(en.target);
      }
    }, { rootMargin: "0px 0px -3% 0px" });
    const fold = window.innerHeight;
    document.querySelectorAll(".rv").forEach((el) => {
      if (el.getBoundingClientRect().top <= fold) return;
      el.classList.add("is-out");
      io.observe(el);
    });
  }

  // The terrain: faint survey contours that drift on matte black, drawn at half resolution.
  const canvas = document.querySelector("canvas.terrain");
  const gl = canvas && canvas.getContext("webgl", { alpha: false, antialias: false, depth: false, stencil: false, powerPreference: "low-power" });
  if (!gl) { if (canvas) canvas.remove(); return; }
  const VERT = "attribute vec2 p; void main() { gl_Position = vec4(p, 0.0, 1.0); }";
  const FRAG = `
    precision highp float;
    uniform vec2 u_res;
    uniform float u_time;
    uniform float u_scroll;
    uniform vec4 u_rip[4];
    float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
    float noise(vec2 p) {
      vec2 i = floor(p), f = fract(p);
      vec2 u = f * f * (3.0 - 2.0 * f);
      return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x), mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
    }
    // A slowly changing height field: three octaves, each drifting its own way.
    float height(vec2 p, float t) {
      float h = 0.0, a = 0.55;
      for (int k = 0; k < 3; k++) {
        float fk = float(k);
        h += a * noise(p + vec2(t * (0.05 + 0.02 * fk), -t * (0.03 + 0.015 * fk)) + fk * 17.3);
        p = p * 2.03 + vec2(1.7, 9.2);
        a *= 0.5;
      }
      return h;
    }
    void main() {
      vec2 frag = gl_FragCoord.xy;
      float t = u_time;
      float bump = 0.0, ring = 0.0;
      for (int k = 0; k < 4; k++) {
        vec4 r = u_rip[k];
        float age = t - r.z;
        if (r.w > 0.0 && age > 0.0 && age < 4.0) {
          float dist = length((frag - r.xy) / u_res.y);
          float front = age * 0.3;
          float env = exp(-abs(dist - front) * 11.0) * exp(-age * 0.9) * r.w;
          bump += env * 0.09 * sin((dist - front) * 55.0);
          ring += env;
        }
      }
      vec2 p = frag / u_res.y * 2.4 - vec2(0.0, u_scroll);
      float h = height(p, t) + bump;
      // Contour lines every 1/18 of the height; every fifth is an index contour, a little brighter.
      float lv = h * 18.0;
      float d = abs(fract(lv) - 0.5);
      float e = 0.5 - d;
      float line = smoothstep(0.085, 0.0, e);
      float index = step(4.5, mod(floor(lv + 0.5), 5.0));
      vec2 s = frag / u_res;
      float light = smoothstep(1.25, 0.05, length((s - vec2(0.5, 1.08)) * vec2(0.9, 1.25)));
      float breathe = 0.88 + 0.12 * sin(t * 0.22);
      vec3 col = vec3(0.051, 0.063, 0.071);
      col += vec3(0.7, 0.74, 0.76) * line * (0.05 + 0.05 * index) * mix(0.4, 1.0, light) * breathe;
      col += vec3(0.94, 0.85, 0.55) * 0.018 * light;
      col += vec3(0.94, 0.85, 0.55) * ring * line * 0.12;
      col += (fract(sin(dot(frag, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) * 0.01;
      gl_FragColor = vec4(col, 1.0);
    }`;
  const shader = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  const prog = gl.createProgram();
  gl.attachShader(prog, shader(gl.VERTEX_SHADER, VERT));
  gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, FRAG));
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { canvas.remove(); return; }
  gl.useProgram(prog);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(prog, "p");
  gl.enableVertexAttribArray(loc);
  gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const uRes = gl.getUniformLocation(prog, "u_res");
  const uTime = gl.getUniformLocation(prog, "u_time");
  const uScroll = gl.getUniformLocation(prog, "u_scroll");
  const uRip = gl.getUniformLocation(prog, "u_rip");

  const SCALE = 0.5, STILL = 14, RIPPLES = 4;
  const rip = new Float32Array(RIPPLES * 4);
  const t0 = performance.now();
  let raf = 0, last = 0, next = 0;
  const size = () => {
    const k = Math.min(window.devicePixelRatio || 1, 1.5) * SCALE;  // faint lines need few pixels; spare the battery
    const w = Math.max(1, Math.round(window.innerWidth * k)), h = Math.max(1, Math.round(window.innerHeight * k));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; gl.viewport(0, 0, w, h); }
  };
  const draw = (t) => {
    size();
    gl.uniform2f(uRes, canvas.width, canvas.height);
    gl.uniform1f(uTime, t);
    gl.uniform1f(uScroll, window.scrollY / Math.max(window.innerHeight, 1) * 0.6);  // drifts slower than the page
    gl.uniform4fv(uRip, rip);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  };
  const frame = (now) => {
    raf = requestAnimationFrame(frame);
    if (now - last < 31) return;  // about 30 frames a second is plenty for terrain this slow
    last = now;
    draw((now - t0) / 1000);
  };
  const start = () => {
    cancelAnimationFrame(raf);
    if (reduce.matches) draw(STILL);
    else raf = requestAnimationFrame(frame);
  };
  document.addEventListener("visibilitychange", () => { if (document.hidden) cancelAnimationFrame(raf); else start(); });
  if (reduce.addEventListener) reduce.addEventListener("change", start);
  window.addEventListener("resize", () => { if (reduce.matches) draw(STILL); }, { passive: true });
  // A click outside the map sends a swell through the contours; a button sends a stronger one.
  window.addEventListener("pointerdown", (ev) => {
    if (reduce.matches || (ev.target instanceof Element && ev.target.closest(".map, .queue"))) return;
    const k = canvas.width / window.innerWidth;
    const strong = ev.target instanceof Element && ev.target.closest(".btn, .chip, .nav-link");
    rip.set([ev.clientX * k, (window.innerHeight - ev.clientY) * k, (performance.now() - t0) / 1000, strong ? 1 : 0.6], (next++ % RIPPLES) * 4);
  }, { passive: true });
  canvas.addEventListener("webglcontextlost", (ev) => { ev.preventDefault(); cancelAnimationFrame(raf); canvas.remove(); });
  start();
  requestAnimationFrame(() => canvas.classList.add("is-live"));
})();
