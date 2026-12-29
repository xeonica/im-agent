/* 규모검토 배치 엔진. 화면(massing.html)과 테스트(node)가 같이 쓴다. 외부 라이브러리 없음.
 * 좌표: 미터, x=동쪽, y=북쪽. 대지는 꼭짓점 목록, 건물은 직사각형 날개(wing)의 묶음이다.
 * 법정 산식은 imagent/estimate/scale_review.py 와 같아야 한다(tests/test_massing.py 가 대조). */
(function (root) {
  "use strict";
  const DEG = Math.PI / 180, EPS = 1e-6;

  // ── 도형 ──────────────────────────────────────────────
  const area = p => { let s = 0; for (let i = 0; i < p.length; i++) { const a = p[i], b = p[(i + 1) % p.length]; s += a[0] * b[1] - b[0] * a[1]; } return s / 2; };
  const ccw = p => area(p) < 0 ? p.slice().reverse() : p.slice();
  const centroid = p => { let x = 0, y = 0, s = 0; for (let i = 0; i < p.length; i++) { const a = p[i], b = p[(i + 1) % p.length], k = a[0] * b[1] - b[0] * a[1]; s += k; x += (a[0] + b[0]) * k; y += (a[1] + b[1]) * k; } return [x / (3 * s), y / (3 * s)]; };
  function inside(q, p) {
    let c = false;
    for (let i = 0, j = p.length - 1; i < p.length; j = i++) {
      const a = p[i], b = p[j];
      if ((a[1] > q[1]) !== (b[1] > q[1]) && q[0] < (b[0] - a[0]) * (q[1] - a[1]) / (b[1] - a[1]) + a[0]) c = !c;
    }
    return c;
  }
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const segHit = (a, b, c, d) => cross(a, b, c) * cross(a, b, d) < -EPS && cross(c, d, a) * cross(c, d, b) < -EPS;
  // 배치 탐색에서 가장 많이 불리는 거리 계산. 제곱으로 비교하고 제곱근은 마지막에 한 번만 푼다
  function ptSeg2(p, a, b) {
    const dx = b[0] - a[0], dy = b[1] - a[1], px = p[0] - a[0], py = p[1] - a[1], l = dx * dx + dy * dy;
    let t = l ? (px * dx + py * dy) / l : 0; if (t < 0) t = 0; else if (t > 1) t = 1;
    const x = px - t * dx, y = py - t * dy; return x * x + y * y;
  }
  const segSeg2 = (a, b, c, d) => segHit(a, b, c, d) ? 0 : Math.min(ptSeg2(a, c, d), ptSeg2(b, c, d), ptSeg2(c, a, b), ptSeg2(d, a, b));
  const segSeg = (a, b, c, d) => Math.sqrt(segSeg2(a, b, c, d));
  function polyDist(p, q) {
    if (inside(p[0], q) || inside(q[0], p)) return 0;
    let m = Infinity;
    for (let i = 0; i < p.length; i++) for (let j = 0; j < q.length; j++) {
      const d = segSeg2(p[i], p[(i + 1) % p.length], q[j], q[(j + 1) % q.length]); if (d < m) m = d;
    }
    return Math.sqrt(m);
  }
  /** 두 직사각형 사이 거리. lim 보다 먼 것이 외접원만으로 분명하면 그 하한(lim 이상)을 바로 돌려준다 — lim 과 견줄 때만 쓴다 */
  function rectGap(p, q, lim) {
    const x = (p[0][0] + p[2][0] - q[0][0] - q[2][0]) / 2, y = (p[0][1] + p[2][1] - q[0][1] - q[2][1]) / 2;
    const far = Math.sqrt(x * x + y * y) - Math.hypot(p[0][0] - p[2][0], p[0][1] - p[2][1]) / 2 - Math.hypot(q[0][0] - q[2][0], q[0][1] - q[2][1]) / 2;
    return far > lim ? far : polyDist(p, q);
  }
  /** q 가 p 안에 있고, p 의 i 번째 변에서 clear[i] 이상 떨어져 있는가 */
  function fits(q, p, clear) {
    for (const v of q) if (!inside(v, p)) return false;
    for (let i = 0; i < p.length; i++) {
      const a = p[i], b = p[(i + 1) % p.length], c = clear ? clear[i] : 0;
      for (let j = 0; j < q.length; j++) {
        const d = q[(j + 1) % q.length];
        if (segHit(a, b, q[j], d)) return false;
        if (c > 0 && segSeg(a, b, q[j], d) < c - EPS) return false;
      }
    }
    return true;
  }
  /** 변마다 다른 거리로 안쪽으로 민 다각형. 밀다가 사라지는 짧은 변은 빼고 이웃한 변을 잇는다. 모양이 무너지면 null */
  const inset = (p, ds) => { const q = shrink(p, settle(p, ds)); return q && breach(p, ds, q)[0] < 0 ? q : null; };
  /** q 가 이격 ds 를 가장 크게 어긴 변 [번호, 모자란 거리]. 없으면 [-1, 0.01] */
  function breach(p, ds, q) {
    let i = -1, w = 0.01;
    for (let e = 0; e < p.length; e++) { const a = p[e], b = p[(e + 1) % p.length]; for (let j = 0; j < q.length; j++) { const d = ds[e] - segSeg(a, b, q[j], q[(j + 1) % q.length]); if (d > w) { w = d; i = e; } } }
    return [i, w];
  }
  /** 거의 일직선인 두 변의 거리가 다르면 짧은 쪽이 사라지면서 이웃 변의 이격을 어길 수 있다. 어긴 변이 없어질 때까지 이웃을 같은 거리로 맞춘다(안전한 쪽) */
  function settle(p, ds) {
    const n = p.length;
    for (let k = 0; k < 2 * n; k++) {
      const q = shrink(p, ds); if (!q) return ds;
      const i = breach(p, ds, q)[0]; if (i < 0) return ds;
      const up = ds.slice(); for (const j of [(i + n - 1) % n, (i + 1) % n]) up[j] = Math.max(up[j], ds[i]);
      if (up.every((d, j) => d === ds[j])) { const m = Math.max(...ds); if (ds.every(d => d === m)) return ds; ds = ds.map(() => m); } else ds = up; // 이웃을 맞춰도 어기면 모든 변을 가장 먼 거리로
    }
    return ds;
  }
  function shrink(p, ds) {
    let L = p.map((a, i) => { const b = p[(i + 1) % p.length], l = Math.hypot(b[0] - a[0], b[1] - a[1]), d = [(b[0] - a[0]) / l, (b[1] - a[1]) / l]; return { o: [a[0] - d[1] * ds[i], a[1] + d[0] * ds[i]], d }; });
    for (;;) {
      const n = L.length, out = []; if (n < 3) return null;
      for (let i = 0; i < n; i++) {
        const A = L[(i + n - 1) % n], B = L[i], k = A.d[0] * B.d[1] - A.d[1] * B.d[0];
        if (Math.abs(k) < 1e-4) { if (n < p.length) return null; out.push(B.o.slice()); continue; }
        const t = ((B.o[0] - A.o[0]) * B.d[1] - (B.o[1] - A.o[1]) * B.d[0]) / k;
        out.push([A.o[0] + A.d[0] * t, A.o[1] + A.d[1] * t]);
      }
      const len = i => { const a = out[i], b = out[(i + 1) % n]; return (b[0] - a[0]) * L[i].d[0] + (b[1] - a[1]) * L[i].d[1]; }, flip = L.map((_, i) => i).filter(i => len(i) <= 0).sort((a, b) => len(b) - len(a));
      if (flip.length) { if (flip.length > n - 3) return null; L = L.filter((_, i) => i !== flip[0]); continue; } // 가장 먼저 사라진 변 하나를 빼고 다시
      for (let i = 0; i < n; i++) for (let j = i + 2; j < n; j++) if ((j + 1) % n !== i && segHit(out[i], out[(i + 1) % n], out[j], out[(j + 1) % n])) return null;
      return area(out) > 1 ? out : null;
    }
  }
  /** 넓이가 target 이하가 되도록 더 민다. wt[i]: 그 변을 미는 비율(없으면 고르게) */
  function insetTo(p, ds, target, wt) {
    const need = ds; ds = settle(p, ds); let best = shrink(p, ds);
    if (!best || breach(p, need, best)[0] >= 0) return null;
    if (area(best) <= target) return best;
    let lo = 0, hi = Math.sqrt(area(p)) * 2;
    for (let k = 0; k < 40; k++) {
      const t = (lo + hi) / 2, q = shrink(p, ds.map((d, i) => d + t * (wt ? wt[i] : 1)));
      if (q && area(q) > target) lo = t; else { hi = t; if (q) best = q; }
    }
    return area(best) <= target * 1.001 && breach(p, need, best)[0] < 0 ? best : null;
  }
  /** 건물을 한쪽(N·S·E·W)에 붙이려면 반대쪽 변을 주로 민다 */
  function sideWeights(p, side) {
    const d = { N: [0, 1], S: [0, -1], E: [1, 0], W: [-1, 0] }[side]; if (!d) return null;
    return p.map((a, i) => { const b = p[(i + 1) % p.length], l = Math.hypot(b[0] - a[0], b[1] - a[1]); return ((b[1] - a[1]) * d[0] - (b[0] - a[0]) * d[1]) / l < -0.5 ? 1 : 0.08; });
  }
  function rayOut(p, d, poly, bonus) { // p 에서 d 방향으로 대지 경계까지. bonus[i]: 그 변 바깥 도로 폭
    let m = Infinity;
    for (let i = 0; i < poly.length; i++) {
      const a = poly[i], b = poly[(i + 1) % poly.length], ex = b[0] - a[0], ey = b[1] - a[1];
      const k = d[0] * ey - d[1] * ex;
      if (Math.abs(k) < EPS) continue;
      const t = ((a[0] - p[0]) * ey - (a[1] - p[1]) * ex) / k, u = ((a[0] - p[0]) * d[1] - (a[1] - p[1]) * d[0]) / k;
      if (t < -EPS || u < -EPS || u > 1 + EPS) continue;
      const l = Math.hypot(ex, ey);
      m = Math.min(m, t + (bonus ? bonus[i] * l / Math.abs(k) : 0));
    }
    return m;
  }

  // ── 직사각형 날개 ──────────────────────────────────────
  const axes = w => { const c = Math.cos(w.a), s = Math.sin(w.a); return [[c, s], [-s, c]]; };
  const at = (w, u, v) => { const [U, V] = axes(w); return [w.x + U[0] * u + V[0] * v, w.y + U[1] * u + V[1] * v]; };
  const corners = w => [at(w, -w.L / 2, -w.D / 2), at(w, w.L / 2, -w.D / 2), at(w, w.L / 2, w.D / 2), at(w, -w.L / 2, w.D / 2)];
  const localRect = (w, r) => [at(w, r.u0, r.v0), at(w, r.u1, r.v0), at(w, r.u1, r.v1), at(w, r.u0, r.v1)];
  const wingArea = w => w.L * w.D;

  // ── 법규 ──────────────────────────────────────────────
  /** 정북 일조(건축법 61조 1항, 2026-11-12 시행): 높이 z 인 부분이 정북 경계에서 떨어질 거리 */
  const daylightSetback = z => z <= 10 ? 1.5 : z <= 17 ? 5 : z / 2;
  const isHousing = use => use === "housing";
  const bonusOf = (site, half) => site.edges.map(e => (e.road || 0) * (half ? 0.5 : 1));
  /** 건물 윤곽에서 정북 경계(도로 등이 있으면 건너편, 공동주택은 그 중심선)까지 가장 가까운 거리 */
  function northDist(w, site, half) {
    const cs = corners(w), bonus = bonusOf(site, half), xs = cs.map(c => c[0]), x0 = Math.min(...xs), x1 = Math.max(...xs), probes = cs.slice();
    for (const v of site.poly) if (v[0] > x0 && v[0] < x1) { // 대지 꼭짓점 바로 아래의 건물 윗변
      let y = -Infinity;
      for (let i = 0; i < 4; i++) { const a = cs[i], b = cs[(i + 1) % 4]; if ((a[0] - v[0]) * (b[0] - v[0]) < 0) y = Math.max(y, a[1] + (b[1] - a[1]) * (v[0] - a[0]) / (b[0] - a[0])); }
      if (y > -Infinity) probes.push([v[0], y]);
    }
    return Math.min(...probes.map(p => rayOut(p, [0, 1], site.poly, bonus)));
  }
  const northOk = (w, z, site, half) => northDist(w, site, half) >= daylightSetback(z) - 1e-3;
  /** daylightSetback 의 역: 정북 거리 d 에서 지을 수 있는 높이 */
  const daylightMaxH = d => d < 1.5 - 1e-3 ? 0 : d < 5 - 1e-3 ? 10 : Math.max(17, 2 * d);
  /** 채광창이 있는 벽: 긴 두 면, 네 귀퉁이형(quad)은 네 면. [바깥 방향, 벽 방향, 벽까지 거리, 벽 반길이] */
  function litWalls(w) {
    const [U, V] = axes(w), neg = q => [-q[0], -q[1]], out = [[V, U, w.D / 2, w.L / 2], [neg(V), U, w.D / 2, w.L / 2]];
    if (w.kind === "quad") out.push([U, V, w.L / 2, w.D / 2], [neg(U), V, w.L / 2, w.D / 2]);
    return out;
  }
  /** 공동주택 채광(시행령 86조 3항 1호): 창 있는 벽에서 경계까지 거리의 k 배 이하 높이 */
  function windowMaxH(w, site, k) {
    const bonus = bonusOf(site, true); let m = Infinity;
    for (const [n, t, off, half] of litWalls(w)) for (let i = 0; i <= 4; i++) {
      const u = (i / 4 - 0.5) * 2 * half;
      m = Math.min(m, rayOut([w.x + n[0] * off + t[0] * u, w.y + n[1] * off + t[1] * u], n, site.poly, bonus));
    }
    return m * k;
  }
  /** 창 있는 벽에서 직각으로 나간 띠에 다각형 q 가 걸리는 가장 가까운 거리(안 걸리면 Infinity) */
  function facing(w, q) {
    let m = Infinity;
    for (const [n, t, off, half] of litWalls(w)) {
      const h = half - 0.01, z = q[q.length - 1]; // a0·a1: 벽을 따라, 벽에서 바깥으로 잰 좌표
      let a0 = (z[0] - w.x) * t[0] + (z[1] - w.y) * t[1], a1 = (z[0] - w.x) * n[0] + (z[1] - w.y) * n[1] - off;
      for (let i = 0; i < q.length; i++) {
        const p = q[i], b0 = (p[0] - w.x) * t[0] + (p[1] - w.y) * t[1], b1 = (p[0] - w.x) * n[0] + (p[1] - w.y) * n[1] - off;
        if (b0 < h && b0 > -h && b1 > -0.01 && b1 < m) m = b1;
        if ((a0 + h) * (b0 + h) < 0) { const v = a1 + (b1 - a1) * (-h - a0) / (b0 - a0); if (v > -0.01 && v < m) m = v; }
        if ((a0 - h) * (b0 - h) < 0) { const v = a1 + (b1 - a1) * (h - a0) / (b0 - a0); if (v > -0.01 && v < m) m = v; }
        a0 = b0; a1 = b1;
      }
    }
    return m < 0 ? 0 : m;
  }
  const FACE_MIN = 10, SIDE_MIN = 4; // 공동주택: 창 있는 벽이 마주보면 10m 이상, 측벽끼리는 4m(시행령 86조 3항 2호)
  /** 두 동(날개 묶음) 사이: near=가장 가까운 거리(lim 과 견줄 값), a·b=각 동의 창 있는 벽에서 상대 동까지 직각 거리(lit 일 때만) */
  function pairGap(A, pa, B, pb, lim, lit) {
    let near = Infinity, a = Infinity, b = Infinity;
    for (const p of pa) for (const q of pb) near = Math.min(near, rectGap(p, q, lim));
    if (!lit || near < lim - EPS) return { near, a, b };
    for (const w of A) for (const q of pb) a = Math.min(a, facing(w, q));
    for (const w of B) for (const p of pa) b = Math.min(b, facing(w, p));
    return { near, a, b };
  }

  // ── 용도별 기본값(추정 — 확인 필요) ────────────────────
  const USES = {
    officetel: { name: "오피스텔", fh: 3.3, unit: 29, plan: "corridor", minD: 14, unitWord: "호실", gapK: 0, minGap: 10 },
    housing: { name: "공동주택", fh: 3.0, unit: 59, plan: "apt", minD: 9.5, unitWord: "세대", gapK: 0.5, minGap: 10 },
    office: { name: "오피스", fh: 4.2, unit: 0, plan: "open", minD: 16, unitWord: "", gapK: 0, minGap: 10 },
    datacenter: { name: "데이터센터", fh: 6.0, unit: 0, plan: "hall", minD: 28, unitWord: "", gapK: 0, minGap: 12, maxFloors: 12 },
    hotel: { name: "호텔", fh: 3.5, unit: 26, plan: "corridor", minD: 14, unitWord: "객실", gapK: 0, minGap: 10 },
    senior: { name: "시니어하우징", fh: 3.0, unit: 46, plan: "corridor", minD: 14, unitWord: "세대", gapK: 0, minGap: 10 },
    retail: { name: "상업시설", fh: 4.5, unit: 0, plan: "open", minD: 12, unitWord: "" },
    community: { name: "커뮤니티·의료시설", fh: 4.5, unit: 0, plan: "open", minD: 12, unitWord: "" },
  };
  /** 주차 기준. perArea: ㎡/대, 없으면 세대·호실당 대수(전용 30㎡ 이하 0.5, 60㎡ 이하 0.8, 초과 1.0) */
  const PARK_M2 = { retail: 134, office: 100, hotel: 134, datacenter: 400, senior: 200, community: 200 }; // senior·community: 노유자시설 = 조례의 "그 밖의 건축물"
  const BY_AREA = ["hotel", "senior"]; // 실·세대가 있어도 주차는 면적으로 세는 용도
  const perUnitCars = m2 => m2 <= 30 ? 0.5 : m2 <= 60 ? 0.8 : m2 <= 85 ? 1.0 : m2 / 65; // 85㎡ 초과: scale_review.py 와 같은 식

  const MAX_FLOORS = 49, SLENDER = 10; // 50층부터 초고층 규제, 높이는 건물 짧은 변의 10배까지(추정 — 확인 필요)
  const COR = 1.8, CORE_W = 8.4;
  /** 동 형식별 평면 치수 후보 */
  function shapes(t) {
    const p = USES[t.use].plan, out = [], A = t.unitArea;
    const add = (form, wings) => out.push({ form, wings });
    const bar = (L, D) => [{ u: 0, v: 0, L, D, r: 0, kind: "bar" }];
    const ell = (L, D, M) => [{ u: 0, v: 0, L, D, r: 0, kind: "bar", joint: 1 }, { u: L / 2 - D / 2, v: -(D / 2 + M / 2), L: M, D, r: 1, kind: "bar", tail: 1 }];
    const want = f => t.forms.includes(f);
    if (p === "corridor") {
      const D = 2 * unitDepth(A) + COR, w = A / 0.92 / unitDepth(A);
      for (const n of [8, 12, 16, 20]) { const L = n * w + CORE_W * (n > 14 ? 2 : 1); if (L <= 90 && L > D) { if (want("bar")) add("bar", bar(L, D)); if (want("ell") && n < 18) add("ell", ell(L, D, 5 * w)); } }
      if (want("tower")) for (const c of [9, 12]) { const S = c + 2 * COR + 2 * unitDepth(A); add("tower", [{ u: 0, v: 0, L: S, D: S, r: 0, kind: "ring", core: c }]); }
    } else if (p === "apt") {
      const D = A <= 60 ? 11 : 12.5, w = A / 0.84 / D, k = t.combo || 4, mod = k * w + 6;
      for (const n of [1, 2, 3]) { if (n * mod > 95) continue; if (want("bar") && n * mod > 18) add("bar", bar(n * mod, D)); if (want("ell")) { add("ell", ell(n * mod, D, 2 * w)); } }
      if (want("tower")) { const d = Math.max(8, Math.sqrt(A) * 1.05), wa = A / 0.84 / d; add("tower", [{ u: 0, v: 0, L: 2 * wa + 6.5, D: 2 * d, r: 0, kind: "quad" }]); }
    } else {
      const big = p === "hall";
      for (const [L, D] of big ? [[60, 36], [72, 42], [90, 48]] : [[42, 24], [54, 26], [66, 28]]) if (want("bar")) add("bar", bar(L, D));
      for (const [L, D, M] of big ? [[66, 36, 30]] : [[48, 22, 24], [60, 24, 30]]) if (want("ell")) add("ell", ell(L, D, M));
      for (const s of big ? [44, 54] : [32, 38, 44]) if (want("tower")) add("tower", [{ u: 0, v: 0, L: s, D: s, r: 0, kind: "ring", core: s * 0.45 }]);
    }
    return out;
  }
  const unitDepth = A => A <= 22 ? 6.6 : A <= 35 ? 7.8 : A <= 60 ? 9 : 10.5;

  /** 한 층의 구획: 코어, 복도, 유닛(지역좌표 직사각형). excl = 전용(임대)면적 */
  function floorPlan(w, t) {
    const p = USES[t.use].plan, h = w.L / 2, d = w.D / 2, out = { cores: [], halls: [], units: [], excl: 0, back: 1 };
    const back = Math.cos(w.a) >= 0 ? 1 : -1; // 코어는 북쪽 면에 둔다
    out.back = back;
    const R = (u0, u1, v0, v1) => ({ u0: Math.min(u0, u1), u1: Math.max(u0, u1), v0: Math.min(v0, v1), v1: Math.max(v0, v1) });
    const sz = r => (r.u1 - r.u0) * (r.v1 - r.v0);
    const row = (a, b, v0, v1, wd, k) => { const n = Math.floor((b - a) / wd + 0.02); for (let i = 0; i < n; i++) { const r = R(a + (b - a) * i / n, a + (b - a) * (i + 1) / n, v0, v1); out.units.push(r); out.excl += sz(r) * k; } };
    const col = (u0, u1, a, b, wd, k) => { const n = Math.floor((b - a) / wd + 0.02); for (let i = 0; i < n; i++) { const r = R(u0, u1, a + (b - a) * i / n, a + (b - a) * (i + 1) / n); out.units.push(r); out.excl += sz(r) * k; } };
    if (w.kind === "quad") {
      const c = 3.25;
      out.cores.push(R(-c, c, -d * 0.55, d * 0.55)); out.halls.push(R(-c, c, -d, -d * 0.55), R(-c, c, d * 0.55, d));
      for (const s of [-1, 1]) for (const q of [-1, 1]) { const r = R(s * c, s * h, 0, q * d); out.units.push(r); out.excl += sz(r) * 0.84; }
      return out;
    }
    if (w.kind === "ring") {
      const c = w.core / 2, cv = Math.min(c, d - (d > c + 6 ? 6 : 3)), g = p === "corridor" ? COR : 0;
      out.cores.push(R(-c, c, -cv, cv));
      if (p === "corridor") {
        const wd = t.unitArea / 0.92 / Math.max(4, h - c - g);
        out.halls.push(R(-c - g, c + g, cv, cv + g), R(-c - g, c + g, -cv - g, -cv), R(-c - g, -c, -cv, cv), R(c, c + g, -cv, cv));
        row(-h, h, cv + g, d, wd, 0.92); row(-h, h, -d, -cv - g, wd, 0.92);
        col(-h, -c - g, -cv - g, cv + g, wd, 0.92); col(c + g, h, -cv - g, cv + g, wd, 0.92);
      } else {
        const k = p === "hall" ? 0.8 : 0.94;
        for (const r of [R(-h, h, cv, d), R(-h, h, -d, -cv), R(-h, -c, -cv, cv), R(c, h, -cv, cv)]) { out.units.push(r); out.excl += sz(r) * k; }
      }
      return out;
    }
    if (p === "corridor") {
      const g = COR / 2, wd = t.unitArea / 0.92 / Math.max(4, d - g);
      if (w.tail) { out.halls.push(R(-h, h, -g, g)); row(-h, h, g, d, wd, 0.92); row(-h, h, -d, -g, wd, 0.92); return out; }
      out.halls.push(R(-h, h, -g, g));
      const side = w.joint ? -1 : back; // ㄱ자는 꺾이는 안쪽에 코어를 둔다
      const cs = w.joint ? [[h - 2 * d, h]] : w.L > 60 ? [[-w.L / 4 - CORE_W / 2, -w.L / 4 + CORE_W / 2], [w.L / 4 - CORE_W / 2, w.L / 4 + CORE_W / 2]] : [[-CORE_W / 2, CORE_W / 2]];
      row(-h, h, -side * g, -side * d, wd, 0.92);
      let a = -h;
      for (const [x, y] of cs) {
        if (w.joint) { out.cores.push(R(x, x + 2 * d - 2 * COR, side * g, side * d)); out.halls.push(R(y - 2 * COR, y, side * g, side * d)); }
        else out.cores.push(R(x, y, side * g, side * d));
        row(a, x, side * g, side * d, wd, 0.92); a = y;
      }
      row(a, h, side * g, side * d, wd, 0.92);
      return out;
    }
    if (p === "apt") {
      const wd = t.unitArea / 0.84 / w.D, k = w.tail ? Math.max(1, Math.round(w.L / wd)) : (t.combo || 4);
      if (w.tail) { row(-h, h, -d, d, wd, 0.84); return out; }
      const mod = k * wd + 6, n = Math.max(1, Math.floor(w.L / mod + 0.02)), m = w.L / n;
      for (let i = 0; i < n; i++) {
        const a = -h + i * m, uw = (m - 6) / k, L = Math.ceil(k / 2);
        row(a, a + L * uw, -d, d, uw - EPS, 0.84); row(a + L * uw + 6, a + m, -d, d, uw - EPS, 0.84);
        const c = a + L * uw; out.cores.push(R(c, c + 6, back * -d * 0.1, back * d)); out.halls.push(R(c, c + 6, back * -d, back * -d * 0.1));
      }
      return out;
    }
    const k = p === "hall" ? 0.8 : 0.94;
    if (w.tail) { const r = R(-h, h, -d, d); out.units.push(r); out.excl += sz(r) * k; return out; }
    const cd = Math.min(d * 0.8, 10), cl = Math.min(w.L * 0.5, 0.2 * w.L * w.D / cd), v0 = d - cd;
    out.cores.push(R(-cl / 2, cl / 2, back * v0, back * d));
    if (p === "hall") { // 데이터홀을 두 칸 이상으로 나누고 남는 자리는 전기·기계실
      const n = Math.max(2, Math.round(w.L / 24));
      row(-h, h, -back * d, back * v0, w.L / n - EPS, k);
      out.halls.push(R(-h, -cl / 2, back * v0, back * d), R(cl / 2, h, back * v0, back * d));
    } else for (const r of [R(-h, h, -back * d, back * v0), R(-h, -cl / 2, back * v0, back * d), R(cl / 2, h, back * v0, back * d)]) { out.units.push(r); out.excl += sz(r) * k; }
    return out;
  }

  // ── 해 ────────────────────────────────────────────────
  /** 동지 9~15시(진태양시) 태양 방향 벡터(동, 북, 위). step 시간 간격 */
  function sunDirs(lat, step) {
    const f = lat * DEG, de = -23.44 * DEG, out = [];
    for (let h = 9 + step / 2; h < 15; h += step) {
      const H = (h - 12) * 15 * DEG;
      out.push([-Math.cos(de) * Math.sin(H), Math.cos(f) * Math.sin(de) - Math.sin(f) * Math.cos(de) * Math.cos(H), Math.sin(f) * Math.sin(de) + Math.cos(f) * Math.cos(de) * Math.cos(H)]);
    }
    return out;
  }
  function hitBox(p, s, b) { // 반직선이 기둥(직사각형 × z0~z1)에 닿는 거리
    const [U, V] = axes(b.w), dx = p[0] - b.w.x, dy = p[1] - b.w.y;
    let t0 = 0.05, t1 = Infinity;
    for (const [o, d, h] of [[dx * U[0] + dy * U[1], s[0] * U[0] + s[1] * U[1], b.w.L / 2], [dx * V[0] + dy * V[1], s[0] * V[0] + s[1] * V[1], b.w.D / 2], [p[2] - (b.z0 + b.z1) / 2, s[2], (b.z1 - b.z0) / 2]]) {
      if (Math.abs(d) < 1e-9) { if (Math.abs(o) >= h - 1e-6) return Infinity; continue; }
      let a = (-h - o) / d, c = (h - o) / d; if (a > c) [a, c] = [c, a];
      t0 = Math.max(t0, a); t1 = Math.min(t1, c); if (t0 >= t1 - 1e-6) return Infinity;
    }
    return t0;
  }
  /** 창 면 표본: 동마다 네 면 */
  function faces(opt, stepU, stepZ) {
    const out = [];
    opt.towers.forEach((t, ti) => t.groups.forEach(g => {
      const [U, V] = axes(g.w);
      for (const [n, len, off, dir] of [[[-V[0], -V[1]], g.w.L, g.w.D / 2, U], [V, g.w.L, g.w.D / 2, U], [U, g.w.D, g.w.L / 2, V], [[-U[0], -U[1]], g.w.D, g.w.L / 2, V]]) {
        const nu = Math.max(1, Math.round(len / stepU)), nz = Math.max(1, Math.round((g.z1 - g.z0) / stepZ));
        for (let i = 0; i < nu; i++) for (let j = 0; j < nz; j++) {
          const u = ((i + 0.5) / nu - 0.5) * len;
          out.push({ ti, n, dir, w: len / nu, h: (g.z1 - g.z0) / nz, p: [g.w.x + n[0] * (off + 0.05) + dir[0] * u, g.w.y + n[1] * (off + 0.05) + dir[1] * u, g.z0 + (j + 0.5) / nz * (g.z1 - g.z0)] });
        }
      }
    }));
    return out;
  }
  function exposure(opt, lat, stepU, stepZ, stepH) {
    const boxes = [], suns = sunDirs(lat, stepH); opt.towers.forEach(t => t.groups.forEach(g => boxes.push(g)));
    const fs = faces(opt, stepU, stepZ).filter(f => !boxes.some(b => { const [U, V] = axes(b.w), dx = f.p[0] - b.w.x, dy = f.p[1] - b.w.y; return f.p[2] > b.z0 && f.p[2] < b.z1 && Math.abs(dx * U[0] + dy * U[1]) < b.w.L / 2 && Math.abs(dx * V[0] + dy * V[1]) < b.w.D / 2; }));
    let sum = 0, two = 0, open = 0, A = 0;
    for (const f of fs) {
      let h = 0; const a = f.w * f.h;
      for (const s of suns) if (s[0] * f.n[0] + s[1] * f.n[1] > 0 && !boxes.some(b => hitBox(f.p, s, b) < Infinity)) h += stepH;
      f.sun = h; f.view = Math.min(...boxes.map(b => hitBox(f.p, [f.n[0], f.n[1], 0], b)));
      A += a; sum += h * a; if (h >= 2) two += a; if (f.view >= 50) open += a;
    }
    return { faces: fs, sunAvg: A ? sum / A : 0, sunPct: A ? two / A * 100 : 0, viewPct: A ? open / A * 100 : 0 };
  }

  // ── 지하주차 ──────────────────────────────────────────
  function basementGrid(site, clear) {
    const p = inset(site.poly, site.edges.map(() => clear)); if (!p) return { poly: null, stalls: [] };
    const a = longest(p), c = centroid(p), f = { x: c[0], y: c[1], a, L: 1, D: 1 }, R = Math.sqrt(area(p)) * 2, stalls = [];
    for (let k = Math.floor(-R / 16); k <= R / 16; k++) for (const v of [k * 16, k * 16 + 11])
      for (let i = Math.floor(-R / 2.5); i <= R / 2.5; i++) {
        if (((i % 23) + 23) % 23 >= 20) continue; // 20칸마다 7.5m 가로 통로
        const r = localRect(f, { u0: i * 2.5, u1: i * 2.5 + 2.5, v0: v, v1: v + 5 });
        if (fits(r, p)) stalls.push(r);
      }
    return { poly: p, stalls, area: area(p), a };
  }
  function longest(p) { let m = 0, a = 0; for (let i = 0; i < p.length; i++) { const b = p[(i + 1) % p.length], l = Math.hypot(b[0] - p[i][0], b[1] - p[i][1]); if (l > m) { m = l; a = Math.atan2(b[1] - p[i][1], b[0] - p[i][0]); } } return a; }

  // ── 배치안 만들기 ──────────────────────────────────────
  function rng(seed) { return () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
  function place(shape, x, y, a) {
    const f = { x, y, a, L: 1, D: 1 };
    return shape.wings.map(s => { const p = at(f, s.u, s.v); return Object.assign({}, s, { x: p[0], y: p[1], a: s.r ? a - Math.PI / 2 : a }); });
  }
  function trim(w, by) { // 북쪽 면을 by 만큼 깎는다
    const [U, V] = axes(w), cand = [[V[1], 0, 1], [-V[1], 0, -1], [U[1], 1, 1], [-U[1], 1, -1]].sort((p, q) => q[0] - p[0])[0];
    const [, along, s] = cand, r = Object.assign({}, w), n = along ? U : V;
    if (along) r.L -= by; else r.D -= by;
    r.x -= n[0] * s * by / 2; r.y -= n[1] * s * by / 2; return r;
  }

  /** 입력 윤곽 정리: 겹친 꼭짓점(첫 점을 끝에 한 번 더 적은 경우 포함)과 그 변을 뺀다. 길이 0 인 변은 이격 계산을 무너뜨린다 */
  function cleanSite(site) {
    const p = site.poly, e = site.edges || [], keep = p.map((a, i) => i).filter(i => { const a = p[i], b = p[(i + 1) % p.length]; return Math.hypot(b[0] - a[0], b[1] - a[1]) > 0.01; });
    return keep.length === p.length ? site : Object.assign({}, site, { poly: keep.map(i => p[i]), edges: keep.map(i => e[i] || { road: 0, setback: 1 }) });
  }
  /** 경계선이 서로 엇갈리는가(8자 모양) */
  function crossed(p) {
    const n = p.length;
    for (let i = 0; i < n; i++) for (let j = i + 2; j < n; j++) if ((j + 1) % n !== i && segHit(p[i], p[(i + 1) % n], p[j], p[(j + 1) % n])) return true;
    return false;
  }
  /** 손으로 넣거나 DXF 로 읽은 윤곽 다듬기: 겹친 꼭짓점을 빼고, 전과 양 끝이 같은 변은 도로 폭·이격을 이어받는다 */
  function tidy(poly, old) {
    const p = ccw(cleanSite({ poly }).poly), at = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]) < 0.02;
    if (p.length > 3 && crossed(p)) return { why: "대지 경계선이 서로 엇갈립니다. 꼭짓점을 둘레 순서대로 넣어 주세요" };
    if (p.length < 3 || Math.abs(area(p)) < 30) return { why: "꼭짓점을 3개 이상, 30㎡ 넘게 넣어 주세요" };
    const o = old && old.poly || [], edges = p.map((a, i) => { const b = p[(i + 1) % p.length], j = o.findIndex((c, k) => { const d = o[(k + 1) % o.length]; return at(a, c) && at(b, d) || at(a, d) && at(b, c); }); return Object.assign({ road: 0, setback: 1 }, j >= 0 && old.edges[j]); });
    return { poly: p, edges, cut: poly.length - p.length };
  }
  function prepare(spec) {
    spec = Object.assign({}, spec, { site: cleanSite(spec.site) });
    const poly = ccw(spec.site.poly), flip = area(spec.site.poly) < 0, n = poly.length;
    let edges = (spec.site.edges || []).slice(0, n); while (edges.length < n) edges.push({ road: 0, setback: 1 });
    if (flip) { const e = edges; edges = poly.map((_, i) => e[(2 * n - 2 - i) % n]); }
    const S = Object.assign({}, spec, { site: { poly, edges } }), law = S.law;
    S.siteArea = spec.site.area || area(poly); S.maxFar = S.siteArea * law.far / 100; S.maxFoot = S.siteArea * law.bcr / 100;
    const t = S.tower = Object.assign({ forms: ["bar", "ell", "tower"], maxCount: 3 }, S.tower), U = USES[t.use];
    t.fh = t.fh || U.fh; t.unitArea = t.unitArea || U.unit; t.gapK = t.gapK == null ? U.gapK : t.gapK; t.minGap = U.minGap; t.maxFloors = t.maxFloors || U.maxFloors || MAX_FLOORS;
    S.clear = edges.map(e => Math.max(e.setback || 0, isHousing(t.use) ? (law.aptSetback == null ? 3 : law.aptSetback) : 0)); // 아파트는 건축선·인접 경계에서 3m(서울 건축조례)
    S.base = null; S.warn = [];
    if (n < 3 || S.siteArea < 1 || crossed(poly)) { S.bad = true; S.baseFar = 0; S.basement = { poly: null, stalls: [] }; S.warn.push(n > 3 && crossed(poly) ? "대지 경계선이 서로 엇갈립니다. 꼭짓점을 둘레 순서대로 넣어 주세요." : "대지 윤곽이 닫힌 모양이 아닙니다."); return S; }
    if (S.mode === "extend") {
      const e = S.existing, foot = e.foot_m2 || e.gfa_m2 / Math.max(1, e.floors);
      const p = e.poly ? ccw(e.poly) : insetTo(poly, edges.map(() => 0.5), foot, sideWeights(poly, e.side));
      if (p) S.base = { poly: p, area: area(p), floors: e.floors, fh: e.fh || 4.5, use: e.use || "retail", far: e.far_m2 || area(p) * e.floors, existing: true };
      else S.warn.push("기존 건물 바닥이 대지에 들어가지 않습니다.");
    } else if (S.podium && S.podium.floors > 0) {
      const z = S.podium.floors * S.podium.fh, bonus = bonusOf(S.site, false);
      const ds = edges.map((e, i) => { // 저층부도 정북 일조를 지킨다
        const a = poly[i], b = poly[(i + 1) % n], ny = -(b[0] - a[0]) / Math.hypot(b[0] - a[0], b[1] - a[1]);
        return law.daylight && ny > 0.02 ? Math.max(S.clear[i], daylightSetback(z) * ny - bonus[i]) : S.clear[i];
      });
      const cap = Math.min(S.maxFoot, S.siteArea * (S.podium.cover || law.bcr) / 100, S.maxFar / S.podium.floors);
      const p = insetTo(poly, ds, cap);
      if (p) S.base = { poly: p, area: area(p), floors: S.podium.floors, fh: S.podium.fh, use: S.podium.use || "retail" };
      else S.warn.push("상업 저층부가 대지에 들어가지 않습니다.");
    }
    if (S.base) { S.base.top = S.base.floors * S.base.fh; if (S.base.far == null) S.base.far = S.base.area * S.base.floors; }
    S.baseFar = S.base ? S.base.far : 0; S.basement = basementGrid(S.site, 2);
    return S;
  }

  function evaluate(S, wingsList, form, region, why) {
    const fail = t => { if (why) why.push(t); return null; };
    const { site, law, tower: t } = S, half = isHousing(t.use), on = region === "on", z0 = on && S.base ? S.base.top : 0;
    let foot = S.base ? S.base.area : 0, far = S.baseFar;
    if (!on) for (const ws of wingsList) for (const w of ws) foot += wingArea(w);
    if (foot > S.maxFoot * 1.001 && !(S.base && S.base.existing && on)) return fail("건폐율을 넘습니다");
    const polys = wingsList.map(ws => ws.map(corners)), cap = wingsList.map(ws => Math.min(law.height || 1e9, z0 + SLENDER * Math.min(ws[0].L, ws[0].D)));
    for (let i = 0; i < polys.length; i++) for (let j = i + 1; j < polys.length; j++) {
      const g = pairGap(wingsList[i], polys[i], wingsList[j], polys[j], t.gapK > 0 ? SIDE_MIN : t.minGap, t.gapK > 0);
      if (t.gapK > 0) { // 공동주택: 창 있는 벽에서 직각 거리로 높이가 정해진다
        if (g.near < SIDE_MIN - EPS || Math.min(g.a, g.b) < FACE_MIN - EPS) return fail("동간거리가 모자랍니다");
        cap[i] = Math.min(cap[i], z0 + g.a / t.gapK); cap[j] = Math.min(cap[j], z0 + g.b / t.gapK);
      } else if (g.near < t.minGap - EPS) return fail("동간거리가 모자랍니다");
    }
    if (half && law.window) wingsList.forEach((ws, i) => ws.forEach(w => { cap[i] = Math.min(cap[i], z0 + windowMaxH(w, site, law.window)); }));
    const tw = wingsList.map((ws, i) => ({ form: Array.isArray(form) ? form[i] : form, cur: ws, cut: 0, floors: 0, z: z0, z0, groups: [], plan: null, cap: cap[i], stop: false, units: 0, excl: 0, gfa: 0 }));
    const below = on && S.base ? S.base.floors : 0, maxFloors = Math.min(t.maxFloors - below, S.mode === "extend" && on ? (S.existing.maxAdd || 99) : 99), minD = USES[t.use].minD;
    for (let guard = 0; guard < 400 && tw.some(x => !x.stop); guard++) {
      const x = tw.filter(q => !q.stop).sort((p, q) => p.floors - q.floors)[0], z1 = x.z + t.fh;
      if (z1 > x.cap + EPS || x.floors >= maxFloors) { x.stop = true; continue; }
      let ws = x.cur, cut = 0;
      if (law.daylight) {
        while (ws && !ws.every(w => northOk(w, z1, site, half))) {
          cut += 1; ws = x.cur.length > 1 ? null : x.cur.map(w => trim(w, cut));
          if (ws && ws.some(w => w.D < minD || w.L < minD)) ws = null;
        }
        if (!ws) { x.stop = true; continue; }
      }
      const A = ws.reduce((s, w) => s + wingArea(w), 0);
      if (far + A > S.maxFar * 1.0001) { x.stop = true; continue; }
      if (cut || !x.groups.length) {
        x.cur = ws; x.plan = ws.map(w => floorPlan(w, t));
        x.act = ws.map((w, i) => { const g = { w, plan: x.plan[i], z0: x.z, z1: x.z, f0: x.floors, n: 0 }; x.groups.push(g); return g; });
      }
      x.act.forEach(g => { g.z1 = z1; g.n++; });
      x.z = z1; x.floors++; far += A; x.gfa += A;
      x.plan.forEach(p => { x.units += p.units.length; x.excl += p.excl; });
    }
    const ok = tw.filter(x => x.floors > 0);
    if (!ok.length || ok.length < tw.length) return fail("한 층도 올릴 수 없는 자리입니다(일조·채광·높이)");
    const forms = [...new Set(ok.map(x => x.form))], o = { form: forms.length > 1 ? "mix" : forms[0], region, wings: wingsList, towers: ok, base: S.base, foot, far };
    o.towerGfa = ok.reduce((s, x) => s + x.gfa, 0); o.units = USES[t.use].unitWord ? ok.reduce((s, x) => s + x.units, 0) : 0;
    o.excl = ok.reduce((s, x) => s + x.excl, 0); o.eff = o.excl / o.towerGfa * 100;
    o.bcrPct = foot / S.siteArea * 100; o.farPct = far / S.siteArea * 100; o.height = Math.max(S.base ? S.base.top : 0, ...ok.map(x => x.z));
    o.floors = Math.max(S.base && !on ? S.base.floors : 0, ...ok.map(x => x.floors + (on && S.base ? S.base.floors : 0)));
    o.count = ok.length; parking(S, o); return o;
  }

  /** 손으로 옮긴 배치를 다시 계산한다. { opt } 또는 { why: 안 되는 이유 } */
  function replan(S, wingsList, forms, region) {
    const why = [], host = region === "on" ? S.base.poly : S.site.poly, clear = region === "on" ? null : S.clear;
    for (const ws of wingsList) for (const w of ws) {
      const c = corners(w);
      if (!fits(c, host, clear)) why.push(region === "on" ? "아래층 건물 밖으로 나갑니다" : "건축 가능선을 벗어납니다");
      else if (region === "off" && polyDist(c, S.base.poly) < 6) why.push("기존 건물과 6m 안으로 붙습니다");
    }
    if (why.length) return { why: why[0] };
    const o = evaluate(S, wingsList, forms, region, why);
    if (!o) return { why: why[0] || "조건에 맞지 않습니다" };
    const e = exposure(o, S.law.lat || 37.5, 12, 18, 1); o.sunAvg = e.sunAvg; o.sunPct = e.sunPct; o.viewPct = e.viewPct; o.edited = true; return { opt: o };
  }
  /** 점 p 에서 법규상 지을 수 있는 높이. 공동주택 채광은 벽 방향(dirs) 가운데 유리한 쪽으로 본다 */
  function heightAt(S, p, dirs) {
    const { law, site } = S, half = isHousing(S.tower.use); let h = law.height || S.tower.maxFloors * S.tower.fh + (S.base ? S.base.top : 0);
    if (law.daylight) h = Math.min(h, daylightMaxH(rayOut(p, [0, 1], site.poly, bonusOf(site, half))));
    if (half && law.window) { const b = bonusOf(site, true), low = S.base ? S.base.top : 0; h = Math.min(h, low + law.window * Math.max(...dirs.map(a => { const n = [Math.cos(a), Math.sin(a)]; return Math.min(rayOut(p, n, site.poly, b), rayOut(p, [-n[0], -n[1]], site.poly, b)); }))); }
    return h;
  }
  /** 지을 수 있는 최대 덩어리: 윗면 격자(quads)와 옆면(walls) */
  function envelope(S) {
    const p = inset(S.site.poly, S.clear); if (!p) return null;
    const a = longest(p), c = centroid(p), f = { x: c[0], y: c[1], a, L: 1, D: 1 }, dirs = [a, a + Math.PI / 2], R = Math.sqrt(area(p)) * 1.8, st = Math.max(2, R / 45), cell = {}, quads = [], walls = [];
    const H = q => heightAt(S, q, dirs), node = (i, j) => { const k = i + "," + j; if (!cell[k]) { const q = at(f, i * st, j * st); cell[k] = inside(q, p) ? [...q, H(q)] : [q[0], q[1], -1]; } return cell[k]; };
    const n = Math.ceil(R / st);
    for (let i = -n; i < n; i++) for (let j = -n; j < n; j++) { const q = [node(i, j), node(i + 1, j), node(i + 1, j + 1), node(i, j + 1)]; if (q.every(v => v[2] >= 0)) quads.push(q); }
    p.forEach((u, i) => { const v = p[(i + 1) % p.length], m = Math.max(1, Math.round(Math.hypot(v[0] - u[0], v[1] - u[1]) / st)); for (let k = 0; k < m; k++) { const e = [k / m, (k + 1) / m].map(t => { const q = [u[0] + (v[0] - u[0]) * t, u[1] + (v[1] - u[1]) * t], z = [q[0] + (c[0] - q[0]) * 1e-3, q[1] + (c[1] - q[1]) * 1e-3]; return [...q, H(z)]; }); walls.push(e); } });
    return { quads, walls, top: Math.max(0, ...quads.flat().map(v => v[2])) };
  }

  function parking(S, o) {
    const t = S.tower, P = Object.assign({}, PARK_M2, S.parkM2 || {});
    const rows = [];
    if (S.base && !S.base.existing) rows.push({ use: S.base.use, qty: S.base.far, unit: "㎡", rate: P[S.base.use] || 134, cars: S.base.far / (P[S.base.use] || 134) });
    if (USES[t.use].unitWord && !BY_AREA.includes(t.use)) { const r = S.carsPerUnit || perUnitCars(t.unitArea); rows.push({ use: t.use, qty: o.units, unit: USES[t.use].unitWord, rate: r, cars: o.units * r }); }
    else rows.push({ use: t.use, qty: o.towerGfa, unit: "㎡", rate: P[t.use], cars: o.towerGfa / P[t.use] });
    o.parkRows = rows; o.cars = Math.ceil(rows.reduce((s, r) => s + r.cars, 0) - 1e-9);
    if (S.mode === "extend") { o.stalls = 0; o.bFloors = S.existing.basements || 0; o.bArea = 0; return; } // 기존 주차장 사정은 모른다
    const cores = []; o.towers.forEach(x => { const g = x.groups; g.forEach(q => { if (q.f0 === 0) q.plan.cores.forEach(c => cores.push(localRect(q.w, c))); }); });
    o.bCores = cores; o.stallPolys = S.basement.stalls.filter(s => !cores.some(c => rectGap(s, c, 0.3) < 0.3));
    const ramp = Math.ceil(o.stallPolys.length * 0.06); // 경사로·기계실 몫
    o.stallPolys = o.stallPolys.slice(ramp); o.stalls = o.stallPolys.length;
    o.bFloors = o.stalls ? Math.ceil(o.cars / o.stalls) : 0; o.bArea = o.bFloors * (S.basement.area || 0);
  }

  const now = () => typeof performance === "undefined" ? Date.now() : performance.now();
  /** 배치 탐색. slice(ms)마다 진행 상황을 내주어 화면이 멈추지 않게 한다. 내주는 때는 결과에 영향이 없다 */
  function* search(spec, budget, slice) {
    const S = prepare(spec), t = S.tower, rand = rng(7), list = []; let tried = 0, mark = now(), done = 0;
    if (S.bad) return { S, tried, found: 0, options: [] };
    const late = () => now() - mark > (slice || 40), prog = () => ({ done, tried, found: list.length });
    const regions = S.mode === "extend" ? (!S.base ? [] : { vertical: ["on"], horizontal: ["off"], both: ["on", "off"] }[S.existing.how || "both"]) : S.podium && S.podium.floors > 0 && !S.base ? [] : [S.base ? "on" : "ground"]; // 저층부가 안 들어가면 저층부 없는 안으로 바꿔치지 않는다
    const angs = []; S.site.poly.map((a, i) => { const b = S.site.poly[(i + 1) % S.site.poly.length]; return [Math.hypot(b[0] - a[0], b[1] - a[1]), Math.atan2(b[1] - a[1], b[0] - a[0])]; })
      .sort((p, q) => q[0] - p[0]).forEach(([, a]) => { const m = ((a / DEG) % 90 + 90) % 90; if (angs.length < 3 && !angs.some(x => { const d = Math.abs(x - m); return Math.min(d, 90 - d) < 6; })) angs.push(m); });
    const shp = shapes(t), step = Math.max(3, Math.sqrt(S.siteArea) / 26), jobs = [];
    for (const rg of regions) for (const a of angs) for (const s of shp) for (let m = 1; m <= Math.min(t.maxCount, 4); m++) jobs.push([rg, a, s, m]);
    const seeds = Math.max(2, Math.min(10, Math.round((budget || 500) / Math.max(1, jobs.length)))), cache = new Map();
    for (let q = 0; q < jobs.length; q++) {
      const [rg, a, s, m] = jobs[q], key = rg + a + "/" + shp.indexOf(s);
      if (!cache.has(key)) {
        const host = rg === "on" ? S.base.poly : S.site.poly, clear = rg === "on" ? null : S.clear, c = centroid(host), R = Math.sqrt(area(host)) * 1.6, spots = [], f = { x: c[0], y: c[1], a: a * DEG, L: 1, D: 1 };
        for (const r of s.wings.length > 1 ? [0, 90, 180, 270] : s.form === "tower" ? [0] : [0, 90]) for (let u = -R; u <= R; u += step) { if (late()) { yield prog(); mark = now(); } for (let v = -R; v <= R; v += step) {
          const p = at(f, u, v); if (!inside(p, S.site.poly)) continue;
          const ws = place(s, p[0], p[1], (a + r) * DEG), ps = ws.map(corners);
          if (!ps.every(k => fits(k, host, clear))) continue;
          if (rg === "off" && ps.some(k => polyDist(k, S.base.poly) < 6)) continue;
          if (S.law.daylight && !ws.every(w => northOk(w, Math.min(10, t.fh * 2), S.site, isHousing(t.use)))) continue;
          spots.push({ ws, ps, form: s.form, plate: ws.reduce((x, w) => x + wingArea(w), 0) });
        } }
        cache.set(key, spots);
      }
      const spots = cache.get(key), plate = s.wings.reduce((x, w) => x + w.L * w.D, 0), estH = Math.min((S.law.height || 1e9), t.maxFloors * t.fh, Math.max(0, S.maxFar - S.baseFar) / (m * plate) * t.fh);
      for (let k = 0; k < seeds && spots.length; k++) {
        if (late()) { yield prog(); mark = now(); }
        let pick = [spots[Math.floor(rand() * spots.length)]], pool = spots;
        for (let j = 1; j < m; j++) {
          const last = pick[j - 1]; pool = pool.filter(x => clearOf(t, x, last, k % 2 ? estH * 0.6 : estH));
          if (!pool.length) break; pick.push(pool[Math.floor(rand() * pool.length)]);
        }
        tried++; if (pick.length < m) continue;
        const o = evaluate(S, pick.map(x => x.ws), s.form, rg);
        if (o) { o.src = { key, pick }; const e = exposure(o, S.law.lat || 37.5, 12, 18, 1); o.sunAvg = e.sunAvg; o.sunPct = e.sunPct; o.viewPct = e.viewPct; list.push(o); }
        if (m === 1 && spots.length <= k) break;
      }
      done = 0.6 * (q + 1) / jobs.length;
    }
    // 한 동씩 놓기: 한쪽 끝부터 놓고, 놓을 때마다 동간거리에 걸리는 자리를 지운다
    const ORDER = { N: p => -p[1], S: p => p[1], W: p => p[0], E: p => -p[0] }, top0 = t.maxFloors * t.fh, room = S.maxFar - S.baseFar;
    if (t.maxCount > 1) for (const rg of regions) for (let ai = 0; ai < angs.length; ai++) {
      const keys = shp.map((s, i) => ({ key: rg + angs[ai] + "/" + i, s, plate: s.wings.reduce((x, w) => x + w.L * w.D, 0) })), z0 = rg === "on" ? S.base.top : 0;
      for (const mix of [...keys.map(k => [k]), keys.slice().sort((p, q) => q.plate - p.plate)]) for (const hk of [0.35, 0.5, 0.65, 0.8, 1]) {
        const H = Math.max(t.fh * 3, Math.min(top0 * hk, (S.law.height || 1e9) - z0)), dir = "NSWE"[(ai + Math.round(hk * 20) + list.length) % 4];
        for (const o of new Set(["N", dir])) {
          const got = []; let foot = 0; if (late()) { yield prog(); mark = now(); }
          for (const { key, s } of mix) {
            if (got.length >= t.maxCount) break;
            let pool = cache.get(key).filter(x => limitH(S, x, z0) >= H - 1e-6 && got.every(g => clearOf(t, x, g, H))).sort((p, q) => ORDER[o](centerOf(p)) - ORDER[o](centerOf(q)));
            while (pool.length && got.length < t.maxCount && foot * H / t.fh < room) {
              if (late()) { yield prog(); mark = now(); }
              const x = pool[0]; if (rg !== "on" && (S.base ? S.base.area : 0) + foot + x.plate > S.maxFoot) break;
              got.push(x); foot += x.plate; pool = pool.filter(y => clearOf(t, y, x, H));
            }
            tried++;
          }
          if (!got.length) continue;
          const opt = evaluate(S, got.map(x => x.ws), got.map(x => x.form), rg);
          if (opt) { opt.src = { key: mix[0].key, pick: got, mix: mix.length > 1 }; const e = exposure(opt, S.law.lat || 37.5, 12, 18, 1); opt.sunAvg = e.sunAvg; opt.sunPct = e.sunPct; opt.viewPct = e.viewPct; list.push(opt); }
        }
      }
      done = 0.6 + 0.3 * (ai + 1) / angs.length;
    }
    // 좋은 안 몇 개를 골라 동 하나씩 옮겨 보며 다듬는다
    const measure = o => { const e = exposure(o, S.law.lat || 37.5, 12, 18, 1); o.sunAvg = e.sunAvg; o.sunPct = e.sunPct; o.viewPct = e.viewPct; return o; };
    const tops = {}; list.filter(o => !o.src.mix).forEach(o => { const k = o.src.key + "/" + o.count; if (!tops[k] || o.far > tops[k].far) tops[k] = o; });
    const starts = Object.values(tops).sort((a, b) => b.far - a.far).slice(0, 24), rounds = Math.round((budget || 500) / 12);
    for (let q = 0; q < starts.length; q++) {
      let best = starts[q]; if (best.far > S.maxFar * 0.985) continue;
      const spots = cache.get(best.src.key);
      for (let k = 0; k < rounds; k++) {
        if (late()) { yield prog(); mark = now(); }
        const pick = best.src.pick.slice(); pick[Math.floor(rand() * pick.length)] = spots[Math.floor(rand() * spots.length)];
        const o = evaluate(S, pick.map(x => x.ws), best.form, best.region); tried++;
        if (o && o.far > best.far + 1) { o.src = { key: best.src.key, pick }; best = o; }
      }
      if (best !== starts[q]) list.push(measure(best));
      done = 0.9 + 0.1 * (q + 1) / starts.length;
    }
    return { S, tried, found: list.length, options: rank(list, spec.priority) };
  }
  /** 높이 H 로 올릴 때 두 자리가 동간거리를 지키는가 */
  function clearOf(t, x, y, H) {
    const c = centerOf(x), d = centerOf(y); if ((c[0] - d[0]) ** 2 + (c[1] - d[1]) ** 2 < 64) return false;
    const lit = t.gapK > 0, g = pairGap(x.ws, x.ps, y.ws, y.ps, lit ? SIDE_MIN : t.minGap, lit); if (!lit) return g.near >= t.minGap - EPS;
    return g.near >= SIDE_MIN - EPS && Math.min(g.a, g.b) >= Math.max(FACE_MIN, t.gapK * H) - EPS;
  }
  const centerOf = x => [x.ws[0].x, x.ws[0].y];
  /** 이 자리에서 대지 경계 때문에 정해지는 높이(z0 위) */
  function limitH(S, x, z0) {
    if (x.lim == null) { const half = isHousing(S.tower.use); let h = 1e9; for (const w of x.ws) { if (S.law.daylight) h = Math.min(h, daylightMaxH(northDist(w, S.site, half)) - z0); if (half && S.law.window) h = Math.min(h, windowMaxH(w, S.site, S.law.window)); } x.lim = h; }
    return x.lim;
  }
  const WEIGHTS = { profit: { farPct: 6, excl: 3, sunAvg: 0.5, viewPct: 0.5 }, balance: { farPct: 6, excl: 3, sunAvg: 1.5, viewPct: 1 }, light: { farPct: 2, excl: 1, sunAvg: 4, viewPct: 3 } };
  function rank(list, priority) {
    const even = list.filter(o => Math.min(...o.towers.map(t => t.floors)) * 3 >= Math.max(...o.towers.map(t => t.floors))); if (even.length) list = even; // 한 동만 유난히 낮은 안은 뺀다
    const w = WEIGHTS[priority] || WEIGHTS.balance, rg = {};
    for (const k in w) { const v = list.map(o => o[k]); rg[k] = [Math.min(...v), Math.max(...v)]; }
    for (const o of list) { let s = 0, W = 0; for (const k in w) { const [a, b] = rg[k]; s += w[k] * (b > a ? (o[k] - a) / (b - a) : 1); W += w[k]; } o.score = s / W * 100; }
    list.sort((a, b) => b.score - a.score); const seen = {}, out = [];
    // 비슷한 안은 종류마다 2개까지만 올리고, 자리가 남으면 5개까지 채운다
    for (const max of [2, 5]) for (const o of list) {
      const k = [o.region, o.form, o.count, Math.round(o.towerGfa / o.count / 50)].join("/"), one = k + "/" + Math.round(o.sunAvg * 5) + "/" + Math.round(o.viewPct / 5);
      if (out.length >= 15 || seen[one] || (seen[k] || 0) >= max) continue;
      seen[one] = 1; seen[k] = (seen[k] || 0) + 1; out.push(o);
    }
    out.sort((a, b) => b.score - a.score);
    out.forEach((o, i) => { o.rank = i + 1; }); return out;
  }
  function searchAll(spec, budget) { const g = search(spec, budget); let r = g.next(); while (!r.done) r = g.next(); return r.value; }

  // ── 간이 사업성 ────────────────────────────────────────
  /** 용도별 공사비(만원/평)·공기(개월): estimator 가 연면적 60,000㎡ 서울 신축에 내는 값(추정 — 확인 필요, 데이터센터 전용설비·호텔 집기 제외).
   *  price: 공개 통계가 있는 것만(공동주택 = HUG 서울 평균 분양가, 오피스 = JLL 서울 Grade A 실질임대료), 나머지는 사용자가 넣는다. */
  const ECON = {
    officetel: { kind: "sale", unit: "만원/전용평", build: 732, months: 35, price: null },
    housing: { kind: "sale", unit: "만원/공급평", build: 726, months: 35, price: 6264 },
    office: { kind: "rent", unit: "월 만원/평", build: 1212, months: 52, price: 15.3, cap: 4.2, occ: 95.5 },
    datacenter: { kind: "mw", unit: "억원/MW", build: 1407, months: 53, price: null, kw: 0.8 },
    hotel: { kind: "rent", unit: "월 만원/평", build: 1257, months: 52, price: null, cap: 5.1, occ: 100 },
    senior: { kind: "sale", unit: "보증금 만원/전용평", build: 738, months: 49, price: null },
    retail: { kind: "sale", unit: "만원/계약평", build: 740, months: 49, price: null },
    community: { kind: "none", unit: "", build: 738, months: 49, price: null },
  };
  const COST = { acq: 4.6, design: 9.7, contingency: 5, rate: 5.5, fee: 1.5, supply: 75 }; // %. supply: 공동주택 전용 ÷ 공급면적
  const PY = 3.305785;
  /** 본 용도 몫의 연면적(지상 + 지하를 지상 면적 비율로 나눈 몫). 임대면적과 데이터센터 전력은 이 값으로 센다 */
  const grossOf = o => o.towerGfa + (o.bArea || 0) * o.towerGfa / (o.towerGfa + (o.base && !o.base.existing ? o.base.far : 0));
  /** 안 하나의 매출·총사업비·이익(억원). e: { land, other, by: { 용도: { price, build, cap, occ, kw } } }. 모르는 단가는 null 로 두고 손익분기로 답한다 */
  function feas(S, o, e) {
    const main = S.tower.use, get = u => Object.assign({}, ECON[u], (e.by || {})[u]), num = v => v == null || v === "" || !isFinite(v) ? null : +v, rev = [];
    const add = (use, m2, isMain) => { // qty × price × k = 억원
      const x = get(use); let qty = m2 / PY, unit = "평", k = 1e-4;
      if (x.kind === "none") return;
      if (isMain && use === "housing") qty = o.units * S.tower.unitArea / (COST.supply / 100) / PY;
      else if (isMain) qty = o.excl / PY;
      if (isMain && x.kind === "rent") qty = grossOf(o) / PY;
      if (x.kind === "rent") k = 12e-4 * x.occ / 100 / (x.cap / 100);
      if (x.kind === "mw") { qty = (isMain ? grossOf(o) : m2) * x.kw / 1000; unit = "MW"; k = 1; }
      const price = num(x.price); rev.push({ use, qty, unit, price, priceUnit: x.unit, k, amount: price == null ? null : qty * price * k });
    };
    add(main, 0, true); if (o.base) add(o.base.use, o.base.far, false);
    const ext = !!(o.base && o.base.existing), m = get(main), bld = [[main, o.towerGfa]];
    if (o.base && !ext) bld.push([o.base.use, o.base.far]); if (o.bArea) bld.push(["지하", o.bArea]);
    const build = bld.reduce((s, [u, a]) => s + a / PY * (u === "지하" ? m : get(u)).build * 1e-4, 0), land = num(e.land), other = num(e.other) || 0;
    const design = build * COST.design / 100, spare = build * COST.contingency / 100, soft = build + design + spare + other;
    // 이자: 토지비는 공기 내내, 나머지는 고르게 나간다고 보아 절반 기간. 전액 차입으로 본다
    const yr = m.months / 12, acq = (land || 0) * COST.acq / 100, lands = (land || 0) + acq, fin = (lands * yr + soft * yr / 2) * COST.rate / 100 + (lands + soft) * COST.fee / 100;
    const r = { rev, build, design, spare, other, acq, fin, land, months: m.months, cost: land == null ? null : lands + soft + fin, exLand: soft + fin, miss: [] };
    if (land == null) r.miss.push("토지비"); rev.filter(x => x.amount == null).forEach(x => r.miss.push(USES[x.use].name + " 단가"));
    const known = rev.reduce((s, x) => s + (x.amount || 0), 0), blank = rev.filter(x => x.amount == null);
    r.total = blank.length ? null : known; const kl = yr * COST.rate / 100 + COST.fee / 100, ks = yr / 2 * COST.rate / 100 + COST.fee / 100;
    if (r.total != null) r.landMax = (r.total - soft * (1 + ks)) / ((1 + COST.acq / 100) * (1 + kl)); // 이익이 0 이 되는 토지비
    if (r.cost != null) {
      r.bePy = r.cost / (o.far / PY) * 1e4; // 지상 연면적 평당 손익분기 매출(만원)
      if (r.total != null) { r.profit = r.total - r.cost; r.margin = r.total ? r.profit / r.total * 100 : null; }
      const x = rev[0], rest = rev.slice(1); r.be = rest.every(q => q.amount != null) && x.qty ? Math.max(0, (r.cost - rest.reduce((s, q) => s + q.amount, 0)) / (x.qty * x.k)) : null; // 본 용도 손익분기 단가
    }
    return r;
  }

  // ── 피난·승강기와 인허가 문턱(건축법 시행령 34·35·90조, 도시교통정비법 시행령 별표1 등) ──
  const TRAFFIC = { officetel: 25000, office: 25000, housing: 60000, hotel: 40000, datacenter: 43000, retail: 11000 }; // 교통영향평가 연면적 ㎡
  /** 용도지역이 용도에 따로 거는 한도. farMax: 그 용도의 용적률 한도(%), ban: 지을 수 없음 */
  const ZONES = { "seoul-ind": { name: "서울 준공업지역", home: 250, ban: ["hotel"], text: "공동주택·노인복지주택·오피스텔은 섞어 지어도 250%. 공공시설 등을 내놓는 지구단위계획으로만 400%까지(도시계획 조례 제50조)" } };
  const zoneRule = (zone, use) => { const z = ZONES[zone]; return z ? { ban: z.ban.includes(use), farMax: ["housing", "officetel", "senior"].includes(use) ? z.home : null, name: z.name, text: z.text } : { ban: false, farMax: null }; };
  /** 검토 항목 목록. level: ok 맞음 / need 갖춰야 함 / bad 고쳐야 함 */
  function checks(S, o, e) {
    const u = S.tower.use, out = [], add = (level, name, text) => out.push({ level, name, text }), nf = v => Math.round(v).toLocaleString("ko-KR"), homes = ["housing"].includes(u), below = o.region === "on" && o.base ? o.base.floors : 0;
    const zr = zoneRule(S.law.zone, u), over = S.law.planFar && o.farPct > S.law.planFar * 1.001, zover = zr.farMax && o.farPct > zr.farMax * 1.001;
    if (zr.ban) add("bad", "용도 허용", `${zr.name}에는 ${USES[u].name}을 지을 수 없음`);
    const high = S.law.planFloors && o.floors > S.law.planFloors;
    if (over || zover || high) add("need", "계획 변경 필요", [high ? `지구단위계획 층수 ${S.law.planFloors}층을 넘음` : "", over ? `지구단위계획 용적률 ${S.law.planFar}%를 넘음` : "", zover ? `${zr.name}: ${zr.text}` : ""].filter(Boolean).join(". "));
    let far = 0, two = 0, plate = 0;
    o.towers.forEach(t => {
      const gs = t.groups.filter(g => g.f0 === 0), cores = gs.flatMap(g => g.plan.cores.map(c => localRect(g.w, c)));
      if (cores.length) for (const g of gs) for (const q of g.plan.units) for (const v of localRect(g.w, q)) far = Math.max(far, Math.min(...cores.map(c => { const [U, V] = axes(g.w); let bx = Infinity, by = Infinity; const a = c.map(k => (k[0] - v[0]) * U[0] + (k[1] - v[1]) * U[1]), b = c.map(k => (k[0] - v[0]) * V[0] + (k[1] - v[1]) * V[1]); bx = Math.max(0, Math.min(...a), -Math.max(...a)); by = Math.max(0, Math.min(...b), -Math.max(...b)); return bx + by; })));
      const net = gs.reduce((s, g) => s + g.plan.excl, 0), n = gs.reduce((s, g) => s + g.plan.units.length, 0); plate = Math.max(plate, gs.reduce((s, g) => s + wingArea(g.w), 0));
      two = Math.max(two, homes ? (n > 4 && net >= 300 ? 1 : 0) : u === "officetel" ? (net >= 300 ? 1 : 0) : net >= 400 ? 1 : 0);
    });
    const lim = homes && o.floors >= 16 ? 40 : 50;
    add(far > lim ? "bad" : "ok", "계단까지 보행거리", `가장 먼 곳 약 ${far.toFixed(1)}m, 한도 ${lim}m(내화구조)${far > lim ? ". 계단을 더 두어야 함" : ""}`);
    if (two) add("need", "직통계단 2개소", "층 바닥이 커서 계단이 2개 필요함. 코어 안에 떨어뜨려 두거나 코어를 나눠야 함");
    if (o.floors >= (homes ? 16 : 11)) add("need", "특별피난계단", `${homes ? 16 : 11}층 이상이라 전실이 있는 계단이 필요함`);
    if (o.height > 31) add("need", "비상용 승강기", `동마다 ${1 + Math.max(0, Math.ceil((plate - 1500) / 3000))}대 이상(높이 31m 초과, 가장 큰 층 ${nf(plate)}㎡)`);
    const tot = grossOf(o), ret = o.base && !o.base.existing && o.base.use === "retail" ? o.far + (o.bArea || 0) - tot : 0;
    if (TRAFFIC[u] && tot >= TRAFFIC[u]) add("need", "교통영향평가", `${USES[u].name} 연면적 ${nf(tot)}㎡, 기준 ${nf(TRAFFIC[u])}㎡`); else if (ret >= TRAFFIC.retail) add("need", "교통영향평가", `상업시설 연면적 ${nf(ret)}㎡, 기준 ${nf(TRAFFIC.retail)}㎡`);
    if (o.far + (o.bArea || 0) >= 100000) add("need", "환경영향평가(서울)", `연면적 ${nf(o.far + (o.bArea || 0))}㎡, 기준 100,000㎡`);
    if (["office", "officetel"].includes(u) && tot >= 25000 || ret >= 15000) add("need", "과밀부담금(서울)", u === "officetel" && ret < 15000 ? "업무시설 25,000㎡ 이상. 오피스텔에 붙는지는 확인 필요" : "업무 25,000㎡ 또는 판매 15,000㎡ 이상");
    if (["office", "officetel", "hotel"].includes(u) || ret) if (o.far >= 5000) add("need", "공개공지", "업무·판매·숙박 5,000㎡ 이상. 대지의 10% 이내에서 조례로 정함");
    if (u === "datacenter") { const mw = tot * Object.assign({}, ECON.datacenter, ((e || {}).by || {}).datacenter).kw / 1000; o.mw = mw; if (mw >= 10) add("need", "전력계통영향평가", `약 ${nf(mw)}MW, 기준 10MW. 면적보다 전력이 먼저 한도가 될 수 있음`); }
    if (u === "senior") { add(o.units >= 30 ? "ok" : "bad", "노인복지주택 세대수", `${nf(o.units)}세대, 기준 30세대 이상`); add(S.tower.unitArea >= 20 ? "need" : "bad", "노인복지주택 시설", "침실 20㎡ 이상, 식당·의료·체력단련실 등 공용시설을 갖춰야 함"); add("need", "주차 기준 확인", `면적 기준(200㎡당 1대)으로 ${nf(o.cars)}대. 세대당 ${S.tower.unitArea <= 60 ? 0.2 : 0.3}대를 적용하면 본 용도는 ${nf(Math.ceil(o.units * (S.tower.unitArea <= 60 ? 0.2 : 0.3)))}대. 구청 확인 필요`); }
    if (o.base && o.base.existing) add("need", "구조 확인", "기존 기둥·기초의 여유와 내진 성능은 구조기술사 검토가 있어야 함");
    return out;
  }

  /** 입면: 바깥 법선 n 쪽에서 본 면들을 뒤에서 앞 순서로. x 는 화면 오른쪽 좌표 */
  function elevation(o, n) {
    const r = [-n[1], n[0]], X = p => p[0] * r[0] + p[1] * r[1], Z = p => p[0] * n[0] + p[1] * n[1], out = [];
    const add = (p, z0, z1, extra) => p.forEach((a, i) => { const b = p[(i + 1) % p.length], l = Math.hypot(b[0] - a[0], b[1] - a[1]), k = ((b[1] - a[1]) * n[0] - (b[0] - a[0]) * n[1]) / l; if (k > 0.05) out.push(Object.assign({ x0: Math.min(X(a), X(b)), x1: Math.max(X(a), X(b)), z0, z1, len: l, k, depth: (Z(a) + Z(b)) / 2 }, extra)); });
    if (o.base) add(o.base.poly, 0, o.base.top, { base: true, floors: o.base.floors });
    o.towers.forEach((t, i) => t.groups.forEach(g => add(corners(g.w), g.z0, g.z1, { tower: i, floors: g.n })));
    return out.sort((a, b) => a.depth - b.depth);
  }

  /** 직선(p, 방향 d)이 다각형을 지나는 구간들 */
  function cut(poly, p, d) {
    const ts = [];
    for (let i = 0; i < poly.length; i++) { const a = poly[i], b = poly[(i + 1) % poly.length], sa = d[0] * (a[1] - p[1]) - d[1] * (a[0] - p[0]), sb = d[0] * (b[1] - p[1]) - d[1] * (b[0] - p[0]); if ((sa > 0) === (sb > 0)) continue; const k = sa / (sa - sb), q = [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k]; ts.push((q[0] - p[0]) * d[0] + (q[1] - p[1]) * d[1]); }
    ts.sort((a, b) => a - b); const out = []; for (let i = 0; i + 1 < ts.length; i += 2) out.push([ts[i], ts[i + 1]]); return out;
  }

  // ── DXF ───────────────────────────────────────────────
  const LAYERS = { SITE: 1, SETBACK: 2, PODIUM: 3, EXISTING: 8, SLAB: 9, UNIT: 4, CORE: 6, HALL: 253, PARKING: 5, BASEMENT: 252, MASS: 4 };
  function dxf(S, o) {
    const L = []; const g = (c, v) => L.push(c, v), n = x => (Math.round(x * 1000) / 1000).toString();
    g(0, "SECTION"); g(2, "HEADER"); g(9, "$ACADVER"); g(1, "AC1009"); g(9, "$INSUNITS"); g(70, 6); g(0, "ENDSEC");
    g(0, "SECTION"); g(2, "TABLES"); g(0, "TABLE"); g(2, "LAYER"); g(70, Object.keys(LAYERS).length);
    for (const k in LAYERS) { g(0, "LAYER"); g(2, k); g(70, 0); g(62, LAYERS[k]); g(6, "CONTINUOUS"); }
    g(0, "ENDTAB"); g(0, "ENDSEC"); g(0, "SECTION"); g(2, "ENTITIES");
    const poly = (lay, p, z) => { g(0, "POLYLINE"); g(8, lay); g(66, 1); g(70, 9); g(10, 0); g(20, 0); g(30, 0); for (const v of p) { g(0, "VERTEX"); g(8, lay); g(10, n(v[0])); g(20, n(v[1])); g(30, n(z)); g(70, 32); } g(0, "SEQEND"); };
    const face = (lay, q) => { g(0, "3DFACE"); g(8, lay); q.forEach((v, i) => { g(10 + i, n(v[0])); g(20 + i, n(v[1])); g(30 + i, n(v[2])); }); };
    const walls = (lay, p, z0, z1) => p.forEach((a, i) => { const b = p[(i + 1) % p.length]; face(lay, [[...a, z0], [...b, z0], [...b, z1], [...a, z1]]); });
    poly("SITE", S.site.poly, 0); const sb = inset(S.site.poly, S.clear); if (sb) poly("SETBACK", sb, 0);
    if (o.base) { const lay = o.base.existing ? "EXISTING" : "PODIUM"; for (let i = 0; i <= o.base.floors; i++) poly(lay, o.base.poly, i * o.base.fh); walls(lay, o.base.poly, 0, o.base.top); }
    o.towers.forEach(t => t.groups.forEach(q => {
      const c = corners(q.w); walls("MASS", c, q.z0, q.z1); face("MASS", c.map(v => [...v, q.z1]));
      for (let i = 0; i <= q.n; i++) poly("SLAB", c, q.z0 + i * S.tower.fh);
      for (let i = 0; i < q.n; i++) for (const [lay, rs] of [["UNIT", q.plan.units], ["CORE", q.plan.cores], ["HALL", q.plan.halls]]) for (const r of rs) poly(lay, localRect(q.w, r), q.z0 + i * S.tower.fh);
      for (const r of q.plan.cores) walls("CORE", localRect(q.w, r), 0, q.z1 + 3);
    }));
    if (o.bFloors && S.basement.poly && o.stallPolys) for (let i = 1; i <= o.bFloors; i++) { poly("BASEMENT", S.basement.poly, -i * 3.6); for (const s of o.stallPolys) poly("PARKING", s, -i * 3.6); }
    g(0, "ENDSEC"); g(0, "EOF"); return L.join("\r\n") + "\r\n";
  }
  /** 오목한 다각형도 되는 귀 자르기 삼각 분할(반시계) */
  function triangles(p) {
    const v = p.slice(), out = []; let guard = 0;
    while (v.length > 3 && guard++ < 999) {
      const i = v.findIndex((b, i) => { const a = v[(i + v.length - 1) % v.length], c = v[(i + 1) % v.length]; return cross(a, b, c) > 0 && !v.some(q => q !== a && q !== b && q !== c && cross(a, b, q) >= 0 && cross(b, c, q) >= 0 && cross(c, a, q) >= 0); });
      if (i < 0) break; out.push([v[(i + v.length - 1) % v.length], v[i], v[(i + 1) % v.length]]); v.splice(i, 1);
    }
    out.push(v); return out;
  }
  /** 덩어리(대지판·저층부·동·코어)만 담은 STL(미터). DXF 를 내보낼 수 없는 곳에서 쓴다 */
  function stl(S, o) {
    const L = ["solid massing"], n = x => x.toFixed(3), tri = (a, b, c) => { const u = [0, 1, 2].map(i => b[i] - a[i]), v = [0, 1, 2].map(i => c[i] - a[i]), m = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]], l = Math.hypot(...m) || 1; L.push("facet normal " + m.map(x => n(x / l)).join(" "), "outer loop"); for (const q of [a, b, c]) L.push("vertex " + q.map(n).join(" ")); L.push("endloop", "endfacet"); };
    const prism = (p, z0, z1) => { p.forEach((a, i) => { const b = p[(i + 1) % p.length]; tri([...a, z0], [...b, z0], [...b, z1]); tri([...a, z0], [...b, z1], [...a, z1]); }); for (const [a, b, c] of triangles(p)) { tri([...a, z1], [...b, z1], [...c, z1]); tri([...a, z0], [...c, z0], [...b, z0]); } };
    prism(S.site.poly, -0.5, 0); if (o.base) prism(o.base.poly, 0, o.base.top);
    o.towers.forEach(t => t.groups.forEach(g => { prism(corners(g.w), g.z0, g.z1); if (g.z1 >= t.z) g.plan.cores.forEach(c => prism(localRect(g.w, c), g.z1, g.z1 + 3)); }));
    L.push("endsolid massing"); return L.join("\n") + "\n";
  }
  /** DXF 에서 가장 큰 닫힌 폴리라인을 대지 경계로 읽는다 */
  function readDxf(text) {
    const ls = text.split(/\r\n|\r|\n/), out = []; let cur = null, vert = null, type = "", x = null;
    const end = () => { if (cur && cur.length > 2) out.push(cur); cur = null; };
    for (let i = 0; i + 1 < ls.length; i += 2) {
      const c = parseInt(ls[i].trim(), 10), v = ls[i + 1].trim();
      if (c === 0) { if (v === "VERTEX") { type = "V"; } else { if (type !== "S") end(); type = v === "LWPOLYLINE" ? "L" : v === "POLYLINE" ? "P" : v === "SEQEND" ? "S" : ""; if (type === "L" || type === "P") cur = []; } vert = null; if (v === "SEQEND") end(); continue; }
      if (cur && (type === "L" || type === "V")) { if (c === 10) x = parseFloat(v); else if (c === 20 && x != null) { cur.push([x, parseFloat(v)]); x = null; } }
    }
    end();
    let best = null; for (let p of out) { p = p.filter((v, i) => { const q = p[(i + 1) % p.length]; return Math.hypot(v[0] - q[0], v[1] - q[1]) > 1e-6; }); if (p.length > 2 && (!best || Math.abs(area(p)) > Math.abs(area(best)))) best = p; }
    if (!best) return null;
    const xs = best.map(p => p[0]), ys = best.map(p => p[1]), span = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)), k = span > 3000 ? 0.001 : 1; // 3km 넘으면 mm 도면
    const cx = (Math.max(...xs) + Math.min(...xs)) / 2, cy = (Math.max(...ys) + Math.min(...ys)) / 2;
    return ccw(best.map(p => [(p[0] - cx) * k, (p[1] - cy) * k]));
  }

  const api = { tidy, USES, ECON, COST, feas, checks, zoneRule, grossOf, elevation, MAX_FLOORS, PARK_M2, perUnitCars, area, ccw, centroid, inside, inset, insetTo, fits, polyDist, corners, localRect, axes, at, cut, daylightSetback, northOk, daylightMaxH, windowMaxH, facing, pairGap, hitBox, replan, heightAt, envelope, floorPlan, shapes, sunDirs, exposure, prepare, evaluate, search, searchAll, rank, dxf, stl, triangles, readDxf, longest };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.Massing = api;
})(typeof self !== "undefined" ? self : this);
