/* The toy problem shipped with arkit's selftest: 12 points in the unit square, maximise the smallest distance.
   Three simple algorithms stand in for three routes. score() is the only judge; what a route reports is never used. */
(function (g) {
  const N = 12, BASE = 1 / 3, KNOWN = 0.3887;
  function rng(s) { return () => { s = (s + 0x6D2B79F5) | 0; let t = Math.imul(s ^ (s >>> 15), 1 | s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  const clip = v => Math.max(0, Math.min(1, v));
  function closest(p) {
    let d = 9, a = 0, b = 1;
    for (let i = 0; i < N; i++) for (let j = i + 1; j < N; j++) { const q = Math.hypot(p[i][0] - p[j][0], p[i][1] - p[j][1]); if (q < d) { d = q; a = i; b = j; } }
    return { d, a, b };
  }
  const score = p => closest(p).d;
  const near = (p, i) => { let d = 9; for (let j = 0; j < N; j++) if (j !== i) d = Math.min(d, Math.hypot(p[i][0] - p[j][0], p[i][1] - p[j][1])); return d; };
  const copy = p => p.map(q => q.slice());
  const grid = () => Array.from({ length: N }, (_, i) => [(i % 4) / 3, Math.floor(i / 4) / 2]);
  const rand = r => Array.from({ length: N }, () => [r(), r()]);
  // each route: step(t) with t in 0..1 changes its working points
  const makers = [
    r => { let p = grid(); return { get p() { return p; }, step(t) { for (let k = 0; k < 12; k++) { const i = Math.floor(r() * N), o = p[i], was = near(p, i), s = 0.07 * (1 - t) + 0.002; p[i] = [clip(o[0] + (r() - .5) * s), clip(o[1] + (r() - .5) * s)]; if (near(p, i) < was) p[i] = o; } } }; },
    r => { let p = rand(r); return { get p() { return p; }, step(t) { const pw = 3 + 60 * t, h = 0.03 * (1 - t) + 0.0004; for (let k = 0; k < 4; k++) { const m = score(p); p = p.map((a, i) => { let x = 0, y = 0; for (let j = 0; j < N; j++) if (j !== i) { const dx = a[0] - p[j][0], dy = a[1] - p[j][1], d = Math.hypot(dx, dy) + 1e-9, f = Math.pow(m / d, pw); x += f * dx / d; y += f * dy / d; } const l = Math.max(1, Math.hypot(x, y)); return [clip(a[0] + h * x / l), clip(a[1] + h * y / l)]; }); } } }; },
    r => { let p = rand(r); return { get p() { return p; }, step(t) { for (let k = 0; k < 16; k++) { const i = Math.floor(r() * N), o = p[i], was = near(p, i), T = 0.03 * Math.pow(1 - t, 2) + 1e-5, s = 0.35 * (1 - t) + 0.004; p[i] = [clip(o[0] + (r() - .5) * s), clip(o[1] + (r() - .5) * s)]; const d = near(p, i) - was; if (d < 0 && r() > Math.exp(d / T)) p[i] = o; } } }; }
  ];
  function race(seed) {
    const routes = makers.map((m, i) => { const w = m(rng(seed * 101 + i * 7 + 1)); return { w, best: copy(w.p), s: score(w.p), trace: [score(w.p)] }; });
    return { routes, step(t) { for (const q of routes) { q.w.step(t); const s = score(q.w.p); if (s > q.s) { q.s = s; q.best = copy(q.w.p); } q.trace.push(q.s); } } };
  }
  g.Arkit = { race, score, closest, BASE, KNOWN, N };
})(typeof window === 'undefined' ? globalThis : window);
