/** 토지이음 확인도면(그림) → 필지 경계. 화면(붙여넣은 그림)과 node 가 함께 쓴다.
 *  도면은 가운데 빨간 동그라미가 대상 필지이고, 지적선은 검은 1px 선이며 용도지역선이 그 위를 점선처럼 덮는다. */
(function (root, make) { if (typeof module === "object" && module.exports) module.exports = make(); else root.ParcelImage = make(); })(typeof self !== "undefined" ? self : this, function () {
  const M_PER_PX = scale => scale * 0.0254 / 96;                       // 96dpi 로 그려진다(면적으로 대조함)
  const dark = (d, i) => d[i] < 75 && d[i + 1] < 75 && d[i + 2] < 75;
  function mask(img) { const n = img.width * img.height, m = new Uint8Array(n); for (let i = 0; i < n; i++) m[i] = dark(img.data, i * 4) ? 1 : 0; return m; }
  const flip = m => m.map(v => v ? 0 : 1);
  /** 끊긴 지적선 잇기: 어느 방향으로든 양쪽에 검은 선이 있고 그 사이가 L px 이하인 칸을 채운다. only 가 있으면 색 선이 덮은 칸만 */
  function bridge(m, w, h, L, only) {
    if (!L) return m; const o = Uint8Array.from(m), dirs = []; for (let i = 0; i < 24; i++) dirs.push([Math.cos(i * Math.PI / 24), Math.sin(i * Math.PI / 24)]);
    const hit = (x, y, dx, dy, max) => { for (let t = 1; t <= max; t++) { const u = Math.round(x + dx * t), v = Math.round(y + dy * t); if (u < 0 || v < 0 || u >= w || v >= h) return 99; if (m[v * w + u]) return t; } return 99; };
    for (let i = 0; i < m.length; i++) if (!m[i] && (!only || only[i])) { const x = i % w, y = (i - x) / w; for (const [dx, dy] of dirs) { const a = hit(x, y, dx, dy, L - 1); if (a < 99 && a + hit(x, y, -dx, -dy, L - a) <= L) { o[i] = 1; break; } } }
    return o;
  }
  function flood(bar, w, h, seeds) { const f = new Uint8Array(w * h), q = seeds.filter(i => !bar[i]); q.forEach(i => f[i] = 1); let edge = false; while (q.length) { const i = q.pop(), x = i % w, y = (i - x) / w; if (!x || !y || x === w - 1 || y === h - 1) edge = true; for (const [j, ok] of [[i - 1, x > 0], [i + 1, x < w - 1], [i - w, y > 0], [i + w, y < h - 1]]) if (ok && !bar[j] && !f[j]) { f[j] = 1; q.push(j); } } return { f, edge }; }
  function fillHoles(f, w, h) { const s = []; for (let x = 0; x < w; x++) s.push(x, (h - 1) * w + x); for (let y = 0; y < h; y++) s.push(y * w, y * w + w - 1); return flip(flood(f, w, h, s).f); }
  /** 칸 경계를 따라 도는 바깥 윤곽(px 모서리 좌표). 가장 긴 고리 */
  function trace(f, w, h) {
    const at = (x, y) => x >= 0 && y >= 0 && x < w && y < h && f[y * w + x], next = new Map(), key = (x, y) => y * (w + 1) + x, add = (a, b) => { const k = key(...a); (next.get(k) || next.set(k, []).get(k)).push(b); };
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (at(x, y)) { if (!at(x, y - 1)) add([x, y], [x + 1, y]); if (!at(x + 1, y)) add([x + 1, y], [x + 1, y + 1]); if (!at(x, y + 1)) add([x + 1, y + 1], [x, y + 1]); if (!at(x - 1, y)) add([x, y + 1], [x, y]); }
    let best = [];
    while (next.size) { const k0 = next.keys().next().value, ring = []; let p = [k0 % (w + 1), Math.floor(k0 / (w + 1))]; for (;;) { const k = key(...p), v = next.get(k); if (!v) break; ring.push(p); const q = v.pop(); if (!v.length) next.delete(k); p = q; } if (ring.length > best.length) best = ring; }
    return best;
  }
  const area = p => p.reduce((s, a, i) => { const b = p[(i + 1) % p.length]; return s + a[0] * b[1] - b[0] * a[1]; }, 0) / 2, hyp = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  const off = (p, a, b) => { const l = hyp(a, b); return l ? Math.abs((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / l : hyp(p, a); };
  /** 꺾인 점을 찾고(더글라스-포이커), 변마다 최소제곱 직선을 맞춰 이웃 변과의 교점을 꼭짓점으로 쓴다 */
  function fit(ring, tol) {
    const n = ring.length, mid = ring.map((p, i) => { const q = ring[(i + 1) % n]; return [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2]; });
    let s = 0; for (let i = 1; i < n; i++) if (hyp(mid[0], mid[i]) > hyp(mid[0], mid[s])) s = i;
    const R = mid.slice(s).concat(mid.slice(0, s)), keep = new Set([0]), go = (a, b) => { let k = -1, m = tol; for (let i = a + 1; i < b; i++) { const d = off(R[i], R[a], R[b % n]); if (d > m) { m = d; k = i; } } if (k > 0) { keep.add(k); go(a, k); go(k, b); } };
    let far = 0; for (let i = 1; i < n; i++) if (hyp(R[0], R[i]) > hyp(R[0], R[far])) far = i; keep.add(far); go(0, far); go(far, n);
    let ks = [...keep].sort((a, b) => a - b); if (ks.length > 3) ks = ks.filter((k, i) => off(R[k], R[ks[(i + ks.length - 1) % ks.length]], R[ks[(i + 1) % ks.length]]) > tol * 0.6);
    const line = ks.map((k, i) => { const e = i + 1 < ks.length ? ks[i + 1] : ks[0] + n, L = e - k, cut = Math.min(3, Math.floor(L / 5)), P = []; for (let j = k + cut; j <= e - cut; j++) P.push(R[j % n]); const cx = P.reduce((t, p) => t + p[0], 0) / P.length, cy = P.reduce((t, p) => t + p[1], 0) / P.length; let xx = 0, xy = 0, yy = 0; P.forEach(p => { xx += (p[0] - cx) ** 2; xy += (p[0] - cx) * (p[1] - cy); yy += (p[1] - cy) ** 2; }); const t = Math.atan2(2 * xy, xx - yy) / 2; return { c: [cx, cy], d: [Math.cos(t), Math.sin(t)] }; });
    return ks.map((k, i) => { const a = line[(i + ks.length - 1) % ks.length], b = line[i], det = a.d[0] * b.d[1] - a.d[1] * b.d[0], raw = R[k]; if (Math.abs(det) < 0.05) return raw; const t = ((b.c[0] - a.c[0]) * b.d[1] - (b.c[1] - a.c[1]) * b.d[0]) / det, p = [a.c[0] + t * a.d[0], a.c[1] + t * a.d[1]]; return hyp(p, raw) < 6 ? p : raw; });
  }
  const grow = (p, d) => p.map((b, i) => { const a = p[(i + p.length - 1) % p.length], c = p[(i + 1) % p.length], s = area(p) > 0 ? 1 : -1, N = (u, v) => { const l = hyp(u, v) || 1; return [s * (v[1] - u[1]) / l, -s * (v[0] - u[0]) / l]; }, n1 = N(a, b), n2 = N(b, c), k = Math.max(0.35, 1 + n1[0] * n2[0] + n1[1] * n2[1]); return [b[0] + d * (n1[0] + n2[0]) / k, b[1] + d * (n1[1] + n2[1]) / k]; });
  /** 지적선을 덮은 색 선(용도지역선 등)만 1. 면을 칠한 색은 이웃 여덟 칸이 거의 같은 색이라 구별된다 */
  function overlay(img) {
    const w = img.width, h = img.height, d = img.data, C = new Uint32Array(w * h), n = new Map(), o = new Uint8Array(w * h); for (let i = 0; i < C.length; i++) C[i] = d[i * 4] << 16 | d[i * 4 + 1] << 8 | d[i * 4 + 2];
    for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) { const i = y * w + x, c = C[i], v = n.get(c) || n.set(c, [0, 0]).get(c); v[0]++; if (C[i - 1] === c && C[i + 1] === c && C[i - w] === c && C[i + w] === c && C[i - w - 1] === c && C[i + w + 1] === c && C[i - w + 1] === c && C[i + w - 1] === c) v[1]++; }
    for (let i = 0; i < C.length; i++) { const v = n.get(C[i]); o[i] = v && v[1] > v[0] * 0.3 ? 0 : 1; } return o;
  }
  /** img: {width, height, data(RGBA)}, scale: 축척 분모, official: 토지대장 면적(㎡). → {poly(m, x=동 y=북, 그림 가운데가 원점, 반시계), area_m2, diff_pct, gap} 또는 {why} */
  function outline(img, scale, official) {
    const w = img.width, h = img.height, k = M_PER_PX(scale), m = mask(img), over = overlay(img), cx = w / 2, cy = h / 2; let best = null, open = false;
    for (const [r, any] of [0, 4, 8, 12, 18, 26, 36].map(r => [r, false]).concat([3, 5, 8, 12, 18].map(r => [r, true]))) {
      const bar = bridge(m, w, h, r, any ? null : over), seeds = []; for (let y = -22; y <= 12; y++) for (let x = -22; x <= 22; x++) if (Math.abs(Math.hypot(x, y + 5) - 20) < 2) seeds.push(Math.round(cy + y) * w + Math.round(cx + x));
      const tally = seeds.map(i => i).filter(i => !bar[i]); if (!tally.length) continue;
      let hit = null; const seen = new Uint8Array(w * h); for (const s of tally) { if (seen[s]) continue; const g = flood(bar, w, h, [s]); for (let i = 0; i < g.f.length; i++) if (g.f[i]) seen[i] = 1; const n = tally.filter(i => g.f[i]).length; if (!hit || n > hit.n) hit = { n, ...g }; }
      if (hit.edge) { open = true; continue; }
      const ring = trace(fillHoles(hit.f, w, h), w, h); if (ring.length < 12) continue;
      const p = grow(fit(ring, 1.1), 0.5), a = Math.abs(area(p)) * k * k, diff = official ? (a / official - 1) * 100 : null, c = { p, a, diff, gap: r, any, f: fillHoles(hit.f, w, h) };
      if (!best || (official && Math.abs(diff) < Math.abs(best.diff) - 0.5)) best = c; if (!official || Math.abs(diff) < 1.5) break;
    }
    if (!best) return { why: open ? "필지가 도면 밖까지 이어짐. 축척을 더 작게(분모를 크게) 해서 받아야 함" : "필지 경계를 찾지 못함", open };
    let poly = best.p.map(q => [(q[0] - cx) * k, (cy - q[1]) * k]); if (area(poly) < 0) poly.reverse();
    poly = poly.map(q => q.map(v => Math.round(v * 100) / 100));
    return { poly, area_m2: Math.round(best.a * 10) / 10, diff_pct: best.diff == null ? null : Math.round(best.diff * 100) / 100, gap: best.gap, bridged: best.any, ok: best.diff == null || Math.abs(best.diff) <= 3, region: best.f };
  }
  /** 변마다 바깥으로 붙은 필지가 길쭉한지와 그 폭. 길쭉하면 도로로 추정(guess), 지목은 도면 글자로 사람이 확인해야 한다 */
  function sides(img, scale, poly) {
    const w = img.width, h = img.height, k = M_PER_PX(scale), m = mask(img), over = overlay(img), bar = bridge(m, w, h, 18, over), memo = new Map();
    const px = p => [p[0] / k + w / 2, h / 2 - p[1] / k], at = p => { const x = Math.floor(p[0]), y = Math.floor(p[1]); return x < 0 || y < 0 || x >= w || y >= h ? -1 : y * w + x; };
    const region = i => { for (const [f, v] of memo) if (f[i]) return v; const g = flood(bar, w, h, [i]), F = fillHoles(g.f, w, h); let a = 0, e = 0; for (let j = 0; j < F.length; j++) if (F[j]) { a++; const x = j % w; if (x && !F[j - 1]) e++; if (x < w - 1 && !F[j + 1]) e++; if (j >= w && !F[j - w]) e++; if (j < w * (h - 1) && !F[j + w]) e++; } const wide = a / Math.max(1, e / 2 * 0.8), v = { wide, long: e / 2 * 0.8, open: g.edge }; memo.set(g.f, v); return v; };
    return poly.map((a, i) => {
      const b = poly[(i + 1) % poly.length], L = hyp(a, b), n = [(b[1] - a[1]) / L, -(b[0] - a[0]) / L], got = [];
      for (const t of [0.2, 0.35, 0.5, 0.65, 0.8]) { const q = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]; let s = 1.2, z = at(px([q[0] + n[0] * s, q[1] + n[1] * s])); while (z >= 0 && bar[z] && s < 3) { s += k / 2; z = at(px([q[0] + n[0] * s, q[1] + n[1] * s])); } if (z < 0 || bar[z]) continue; const r = region(z); let e = s; for (; e < 80; e += k / 2) { const j = at(px([q[0] + n[0] * e, q[1] + n[1] * e])); if (j < 0) { e = null; break; } if (m[j] || (bar[j] && over[j])) break; } got.push({ road: r.long > r.wide * 5 && e < 45, w: e }); }
      const yes = got.filter(g => g.road && g.w), ws = yes.map(g => g.w).sort((x, y) => x - y); return yes.length * 2 > got.length ? { road: Math.round(ws[ws.length >> 1] * 10) / 10, open: "도", guess: true } : { road: 0, open: null };
    });
  }
  const inside = (p, r) => { let c = false; for (let i = 0, j = r.length - 1; i < r.length; j = i++) if ((r[i][1] > p[1]) !== (r[j][1] > p[1]) && p[0] < (r[j][0] - r[i][0]) * (p[1] - r[i][1]) / (r[j][1] - r[i][1]) + r[i][0]) c = !c; return c; };
  const toEdge = (p, r) => Math.min(...r.map((a, i) => { const b = r[(i + 1) % r.length], L = hyp(a, b) ** 2, t = L ? Math.max(0, Math.min(1, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / L)) : 0; return hyp(p, [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])]); }));
  const along = r => r.flatMap((a, i) => { const b = r[(i + 1) % r.length], n = Math.max(1, Math.ceil(hyp(a, b))); return Array.from({ length: n }, (_, k) => [a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n]); });
  /** 같은 축척의 두 도면에서 b 의 가운데가 a 좌표의 어디인지(m). 검은 선이 많이 겹치는 이동을 추린 뒤, 두 필지가 겹치지 않고 맞닿는 것을 고른다.
   *  맞닿는 이동이 없으면 ok=false(떨어진 필지이거나 도면이 겹치지 않음) */
  /** want: [동, 북] m. 두 필지의 좌표로 어림한 b 의 자리. 있으면 거기서 tol 넘게 벗어난 자리는 버린다(떨어진 필지를 맞닿은 것으로 붙이지 않게) */
  function shift(a, b, scale, pa, pb, want, tol) {
    const w = a.width, h = a.height, k = M_PER_PX(scale), pts = m => { const o = []; for (let i = 0; i < m.length; i++) if (m[i]) o.push(i); return o; }, A = pts(mask(a)), B = pts(mask(b)), W = 2 * w, H = 2 * h, V = new Uint32Array(W * H);
    for (const i of A) { const x = i % w + w, y = (i - i % w) / w + h; for (const j of B) V[(y - (j - j % w) / w) * W + x - j % w]++; }
    const top = []; for (let n = 0; n < 40; n++) { let t = 0; for (let i = 1; i < V.length; i++) if (V[i] > V[t]) t = i; const x = t % W, y = (t - x) / W; if (V[t] < 60) break; top.push({ dx: (x - w) * k, dy: (h - y) * k, votes: V[t] }); for (let v = Math.max(0, y - 1); v <= Math.min(H - 1, y + 1); v++) for (let u = Math.max(0, x - 1); u <= Math.min(W - 1, x + 1); u++) V[v * W + u] = 0; }
    const rim = along(pb), core = [], xs = pb.map(p => p[0]), ys = pb.map(p => p[1]); for (let i = 0; i < 20; i++) for (let j = 0; j < 20; j++) { const p = [Math.min(...xs) + (Math.max(...xs) - Math.min(...xs)) * (i + 0.5) / 20, Math.min(...ys) + (Math.max(...ys) - Math.min(...ys)) * (j + 0.5) / 20]; if (inside(p, pb)) core.push(p); }
    top.forEach(c => { const mv = p => [p[0] + c.dx, p[1] + c.dy]; c.over = core.filter(p => inside(mv(p), pa)).length / core.length; c.touch = rim.filter(p => toEdge(mv(p), pa) < Math.max(0.6, k * 1.2)).length; });
    const fit = top.filter(c => c.over < 0.02 && c.touch >= 3 && (!want || Math.hypot(c.dx - want[0], c.dy - want[1]) <= tol)), best = fit.sort((p, q) => q.votes * Math.min(1, q.touch / 8) - p.votes * Math.min(1, p.touch / 8))[0];
    return best ? { ...best, ok: true } : { ...(top[0] || { dx: 0, dy: 0, votes: 0 }), ok: false };
  }
  /** 맞닿은 필지들의 칸을 한 판에 겹쳐 하나의 윤곽으로. parts: [{region, px: [가로, 세로] 이동}] */
  function union(parts, w, h) {
    const x0 = Math.min(...parts.map(p => p.px[0])) - 3, y0 = Math.min(...parts.map(p => p.px[1])) - 3, W = Math.max(...parts.map(p => p.px[0])) + w + 3 - x0, H = Math.max(...parts.map(p => p.px[1])) + h + 3 - y0, u = new Uint8Array(W * H);
    for (const p of parts) for (let i = 0; i < p.region.length; i++) if (p.region[i]) { const x = i % w; u[((i - x) / w + p.px[1] - y0) * W + x + p.px[0] - x0] = 1; }
    const f = fillHoles(bridge(u, W, H, 4, null), W, H), first = f.indexOf(1), g = flood(flip(f), W, H, [first]).f; if (f.some((v, i) => v && !g[i])) return null;
    return { ring: trace(f, W, H), x0, y0 };
  }
  /** 도면들 → 화면이 쓰는 대지 {poly, edges, origin, area_m2, diff_pct, parcels}. items: [{img, area_m2, pt: [경도, 위도](있으면 위치를 견준다)}], 축척은 모두 같아야 한다.
   *  필지가 여럿이면 도면의 지적선끼리 겹쳐 위치를 맞추고 하나로 합친다. 실패하면 {why, open(축척을 키워야 함), at(몇 번째 필지)} */
  function site(items, scale, base) {
    const k = M_PER_PX(scale), out = [], { width: w, height: h } = items[0].img;
    for (const it of items) {
      if (it.img.width !== w || it.img.height !== h) return { why: "도면 크기가 서로 다름", at: out.length };
      const o = outline(it.img, scale, it.area_m2); if (o.why || !o.ok) return { why: o.why || `도면에서 잰 면적 ${o.area_m2.toLocaleString()}㎡가 토지대장 ${it.area_m2.toLocaleString()}㎡와 3% 넘게 다름`, open: !!o.open, at: out.length };
      out.push({ ...o, img: it.img, pt: it.pt, pos: null });
    }
    out[0].pos = [0, 0];
    const mid = p => { const x = p.map(q => q[0]), y = p.map(q => q[1]); return [(Math.min(...x) + Math.max(...x)) / 2, (Math.min(...y) + Math.max(...y)) / 2]; };
    const want = (a, b) => { if (!a.pt || !b.pt) return null; const m = mid(a.poly), n = mid(b.poly); return [(b.pt[0] - a.pt[0]) * 111320 * Math.cos(a.pt[1] * Math.PI / 180) + m[0] - n[0], (b.pt[1] - a.pt[1]) * 110540 + m[1] - n[1]]; };
    for (let left = out.length - 1; left > 0; left--) { let done = false; for (const b of out) { if (b.pos) continue; for (const a of out) { if (!a.pos) continue; const s = shift(a.img, b.img, scale, a.poly, b.poly, want(a, b), 5 + 0.2 * Math.sqrt(Math.max(Math.abs(area(a.poly)), Math.abs(area(b.poly))))); if (s.ok) { b.pos = [a.pos[0] + s.dx, a.pos[1] + s.dy]; done = true; break; } } if (done) break; } if (!done) return { why: "다른 필지와 맞닿지 않아 하나의 대지로 합칠 수 없음", at: out.findIndex(o => !o.pos) }; }
    let poly = out[0].poly;
    if (out.length > 1) { const u = union(out.map(o => ({ region: o.region, px: [Math.round(o.pos[0] / k), -Math.round(o.pos[1] / k)] })), w, h); if (!u) return { why: "필지가 한 점에서만 닿거나 떨어져 있어 하나의 대지로 합칠 수 없음" }; poly = grow(fit(u.ring, 1.1), 0.5).map(q => [(q[0] + u.x0 - w / 2) * k, (h / 2 - q[1] - u.y0) * k]); if (area(poly) < 0) poly.reverse(); poly = poly.map(q => q.map(v => Math.round(v * 100) / 100)); }
    const near = out.map(o => ({ o, ring: o.poly.map(p => [p[0] + o.pos[0], p[1] + o.pos[1]]), sides: sides(o.img, scale, poly.map(p => [p[0] - o.pos[0], p[1] - o.pos[1]])) }));
    const edges = poly.map((a, i) => { const b = poly[(i + 1) % poly.length], m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]; return near.map(n => [toEdge(m, n.ring), n.sides[i]]).sort((p, q) => p[0] - q[0])[0][1]; });
    const total = items.every(i => i.area_m2) ? items.reduce((s, i) => s + i.area_m2, 0) : null, A = area(poly), diff = total ? Math.round((A / total - 1) * 1e4) / 100 : null;
    if (diff != null && Math.abs(diff) > 3) return { why: `합친 윤곽 ${Math.round(A).toLocaleString()}㎡가 토지대장 합계 ${Math.round(total).toLocaleString()}㎡와 3% 넘게 다름` };
    return { poly, edges, ...(base ? { lat: base[1], origin: base } : {}), area_m2: Math.round(A * 10) / 10, diff_pct: diff, parcels: out.map(o => ({ area_m2: o.area_m2, diff_pct: o.diff_pct })), source: "토지이음 토지이용계획 확인도면(국토교통부, 공공누리 출처표시)" };
  }
  /** 면적으로 고른 축척. 도면(600×500px) 안에 다 들어갈 만한 가장 자세한 것. 모자라면 다음 축척으로 */
  const SCALES = [500, 600, 1000, 1200, 2400, 3000, 6000], pick = m2 => SCALES.find(s => Math.sqrt(m2) * 1.7 < 500 * M_PER_PX(s)) || 6000;
  return { outline, sides, shift, site, pick, SCALES, M_PER_PX, area };
});
