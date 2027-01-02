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
  function ptSeg(p, a, b) {
    const dx = b[0] - a[0], dy = b[1] - a[1], l = dx * dx + dy * dy;
    const t = l ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l)) : 0;
    const x = p[0] - a[0] - t * dx, y = p[1] - a[1] - t * dy; return x * x + y * y; // 거리의 제곱(제곱근은 마지막에 한 번만)
  }
  /** 두 선분 사이 거리의 제곱 */
  const segSeg = (a, b, c, d) => segHit(a, b, c, d) ? 0 : Math.min(ptSeg(a, c, d), ptSeg(b, c, d), ptSeg(c, a, b), ptSeg(d, a, b));
  function polyDist(p, q) {
    if (inside(p[0], q) || inside(q[0], p)) return 0;
    let m = Infinity;
    for (let i = 0; i < p.length; i++) for (let j = 0; j < q.length; j++) {
      const d = segSeg(p[i], p[(i + 1) % p.length], q[j], q[(j + 1) % q.length]); if (d < m) m = d;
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
        if (c > 0 && Math.sqrt(segSeg(a, b, q[j], d)) < c - EPS) return false;
      }
    }
    return true;
  }
  /** 변마다 다른 거리로 안쪽으로 민 다각형. 밀다가 사라지는 짧은 변은 빼고 이웃한 변을 잇는다. 모양이 무너지면 null */
  const inset = (p, ds) => { const q = shrink(p, settle(p, ds)); return q && breach(p, ds, q)[0] < 0 ? q : null; };
  /** 선분 c-d 가 변 a-b 의 안쪽 띠(변에 수직으로 내려 만나는 곳)에서 변에 얼마나 다가가는가. 띠 밖이나 변의 바깥쪽이면 무한 */
  function near(a, b, c, d) {
    const l = Math.hypot(b[0] - a[0], b[1] - a[1]), x = (b[0] - a[0]) / l, y = (b[1] - a[1]) / l, U = p => (p[0] - a[0]) * x + (p[1] - a[1]) * y, V = p => (p[1] - a[1]) * x - (p[0] - a[0]) * y, s = 0.01;
    const u = U(c), k = U(d) - u, v = V(c), h = V(d) - v; let t0 = 0, t1 = 1;
    if (Math.abs(k) < EPS) { if (u < s || u > l - s) return Infinity; } else { const p = (s - u) / k, q = (l - s - u) / k; t0 = Math.max(0, Math.min(p, q)); t1 = Math.min(1, Math.max(p, q)); if (t0 > t1) return Infinity; }
    const v0 = v + h * t0, v1 = v + h * t1; return Math.max(v0, v1) < 0 ? Infinity : Math.max(0, Math.min(v0, v1));
  }
  /** q 가 이격 ds 를 가장 크게 어긴 변 [번호, 모자란 거리]. 없으면 [-1, 0.01]. 꼭짓점에서는 만나는 두 변 가운데 작은 이격을 쓴다 */
  function breach(p, ds, q) {
    const n = p.length; let i = -1, w = 0.01;
    for (let e = 0; e < n; e++) {
      const a = p[e], b = p[(e + 1) % n], m = Math.min(ds[e], ds[(e + n - 1) % n]);
      for (let j = 0; j < q.length; j++) { const c = q[j], r = q[(j + 1) % q.length], d = Math.max(ds[e] - near(a, b, c, r), m - Math.sqrt(ptSeg(a, c, r))); if (d > w) { w = d; i = e; } }
    }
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
  /** 반평면(점 p 에서 n 쪽)으로 자른 다각형 */
  function clip(poly, p, n) {
    const h = q => (q[0] - p[0]) * n[0] + (q[1] - p[1]) * n[1], out = [];
    poly.forEach((a, i) => { const b = poly[(i + 1) % poly.length], x = h(a), y = h(b); if (x >= 0) out.push(a); if ((x > EPS && y < -EPS) || (x < -EPS && y > EPS)) { const t = x / (x - y); out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]); } });
    return out.length > 2 && Math.abs(area(out)) > 1 ? out : null;
  }
  /** 저층부 한 덩어리: 바깥선과 가운데 빈 자리. poly 는 둘을 한 줄로 이은 윤곽(넓이·칠하기용), loops 는 선 긋기용 */
  function part(outer, hole) {
    if (!hole) return { poly: outer, outer, hole: null, loops: [outer] };
    const h = hole.slice().reverse(); let bi = 0, bj = 0, m = Infinity; outer.forEach((a, i) => h.forEach((b, j) => { const d = Math.hypot(a[0] - b[0], a[1] - b[1]); if (d < m) { m = d; bi = i; bj = j; } }));
    return { poly: [...outer.slice(0, bi + 1), ...h.slice(bj), ...h.slice(0, bj + 1), ...outer.slice(bi)], outer, hole, loops: [outer, h] };
  }
  const partsOf = b => b.parts || [part(b.poly)];
  /** 사각형 c 가 저층부(기존 건물) 위에 온전히 얹히는가 */
  const onBase = (c, b) => partsOf(b).some(q => fits(c, q.outer) && (!q.hole || polyDist(c, q.hole) > EPS));
  const baseDist = (c, b) => Math.min(...partsOf(b).map(q => polyDist(c, q.outer)));
  const outN = (p, i) => { const a = p[i], b = p[(i + 1) % p.length], l = Math.hypot(b[0] - a[0], b[1] - a[1]); return [(b[1] - a[1]) / l, -(b[0] - a[0]) / l]; };
  const edgeL = (p, i) => { const a = p[i], b = p[(i + 1) % p.length]; return Math.hypot(b[0] - a[0], b[1] - a[1]); };
  const PODS = { full: "넓은 저층부", court: "가운데 정원", u: "길로 열린 마당", split: "가운데 보행길", plaza: "앞마당 광장", slim: "작은 저층부", apart: "길가 저층동과 타워" };
  const SHOP = 11, PLAZA_W = 9, PLAZA_A = 90, WALK = 10, OPEN_DUTY = 10; // 점포 깊이(추정 — 확인 필요), 공개공지 최소 폭·넓이(서울 건축 조례 제26조), 보행길 폭, 공개공지 의무 면적(대지의 %. 넘는 부분만 완화로 센다: 서울특별시고시 제2026-522호)
  /** 대지에 맞는 저층부 유형들. ds: 변마다 띄울 거리, cap: 바닥 한도(㎡). 안 되는 유형은 까닭과 함께 skip 에 남긴다 */
  function podiums(S, ds, cap) {
    const { poly, edges } = S.site, out = [], skip = [], want = S.podium.types, t = S.tower, wide = p => q => !!(q && inset(q, q.map(() => p / 2)));
    const bars = shapes(Object.assign({}, t, { forms: ["bar"] }), Object.assign({ base: null }, S)).map(x => Math.min(x.wings[0].L, x.wings[0].D)), DT = (bars.length ? Math.min(...bars) : 18) + 1; // 타워가 얹힐 깊이
    const len = poly.map((_, i) => edgeL(poly, i)), long = Math.max(...len) * 0.25, real = edges.map((e, i) => len[i] >= long ? e.road || 0 : 0), roads = Math.max(...real) > 0 ? real : edges.map(e => e.road || 0), top = Math.max(...roads); /* 모서리를 딴 짧은 변은 앞이 될 수 없다 */ let fi = 0; poly.forEach((_, i) => { const v = k => (roads[k] >= top * 0.9 ? 1e6 : 0) + len[k] + (outN(poly, k)[1] < -0.5 ? 0.5 : 0); if (v(i) > v(fi)) fi = i; });
    const F = outN(poly, fi), into = [-F[0], -F[1]]; S.front = { edge: fi, known: top > 0 };
    const face = q => { let b = -1; q.forEach((_, i) => { const n = outN(q, i); if (n[0] * F[0] + n[1] * F[1] > 0.9 && (b < 0 || edgeL(q, i) > edgeL(q, b))) b = i; }); return b; };
    const at0 = k => inset(poly, ds.map(d => d + k)), all = Math.sqrt(area(poly)), scan = f => { for (let k = 0; k < all * 0.3; k += 0.5) { const q = at0(k); if (!q) return null; const x = f(q); if (x && x.parts.reduce((m, v) => m + area(v.poly), 0) <= cap * 1.0005) return x; } return null; };
    const put = (type, x, why) => { if (want && want.length && !want.includes(type)) return; if (!x) return skip.push({ type, name: PODS[type], why }); const a = x.parts.reduce((m, v) => m + area(v.poly), 0); out.push({ type, name: PODS[type], parts: x.parts, poly: x.parts[0].poly, area: a, region: x.region || "on", open: (x.open || []).filter(o => o.poly).map(o => Object.assign(o, { area: Math.abs(area(o.poly)) })) }); };
    const full = insetTo(poly, ds, cap); put("full", full && { parts: [part(full)] }, "저층부가 대지에 들어가지 않음");
    if (S.siteArea < 600) return { list: out, skip }; // 작은 대지는 비울 자리가 없다
    // 가운데 정원: 타워가 설 한쪽은 깊게, 나머지는 점포 깊이로 두르고 가운데를 비운다
    put("court", scan(q => { let best = null, deep = 0; const v = i => { const n = outN(q, i); return edgeL(q, i) - (S.law.daylight && n[1] > 0.5 ? 1e4 : 0) - (n[0] * F[0] + n[1] * F[1] > 0.9 ? 1e3 : 0); }; q.forEach((_, i) => { if (v(i) > v(deep)) deep = i; });
      for (let w = SHOP; w <= 30; w += 1) { const h = inset(q, q.map((_, i) => i === deep ? Math.max(DT, w) : w)); if (!h || area(h) < Math.max(120, S.siteArea * 0.04) || !wide(PLAZA_W)(h)) break; const g = { parts: [part(q, h)], open: [{ kind: "정원", poly: h, w: PLAZA_W, note: "1층에 길에서 들어오는 통로를 내야 공개공지로 인정받을 수 있음" }] }; if (area(q) - area(h) > cap && best) break; best = g; } return best; }), `타워 깊이 ${Math.round(DT)}m와 점포를 두르면 가운데에 폭 ${PLAZA_W}m가 남지 않음`);
    // 길로 열린 마당(ㄷ자)
    put("u", scan(q => { const i = face(q); if (i < 0) return null; const a = q[i], L = edgeL(q, i), d = [(q[(i + 1) % q.length][0] - a[0]) / L, (q[(i + 1) % q.length][1] - a[1]) / L], P = (u, v) => [a[0] + d[0] * u + into[0] * v, a[1] + d[1] * u + into[1] * v], need = area(q) - cap;
      for (const k of [0.4, 0.5, 0.6]) { const w = Math.min(L - 2 * SHOP, Math.max(12, L * k)); if (w < 12) return null; const u0 = (L - w) / 2, dep = Math.min(...[u0, L / 2, u0 + w].map(u => rayOut(P(u, 0.1), into, q))), dp = Math.min(dep - DT, Math.max(10, dep * 0.35, need / w)); if (dp < 10) return null; if (w * dp < need - 1) continue;
        const N = [P(u0, 0), P(u0, dp), P(u0 + w, dp), P(u0 + w, 0)]; if (!N.slice(1, 3).every(p => inside(p, q))) return null; return { parts: [part([...q.slice(0, i + 1), ...N, ...q.slice(i + 1)])], open: [{ kind: "마당", poly: ccw([N[0], N[3], N[2], N[1]]), w: Math.min(w, dp) }] }; } return null; }), "길에 닿은 변이 짧거나 대지가 얕아 마당을 낼 수 없음");
    // 둘로 나누고 가운데 보행길
    put("split", scan(q => { const i = face(q); if (i < 0) return null; const a = q[i], b = q[(i + 1) % q.length], L = edgeL(q, i), d = [(b[0] - a[0]) / L, (b[1] - a[1]) / L];
      for (const k of [0.5, 0.6]) { const m = u => [a[0] + d[0] * u, a[1] + d[1] * u], x = clip(q, m(L * k - WALK / 2), [-d[0], -d[1]]), y = clip(q, m(L * k + WALK / 2), d); if (![x, y].every(z => z && area(z) > 150 && wide(SHOP)(z)) || ![x, y].some(wide(DT))) continue;
        const g = clip(clip(q, m(L * k - WALK / 2), d) || [], m(L * k + WALK / 2), [-d[0], -d[1]]); return { parts: [part(x), part(y)], open: [{ kind: "보행길", poly: g, w: WALK }] }; } return null; }), "길에 닿은 변이 짧아 둘로 나누면 타워가 설 자리가 없음");
    // 앞마당 광장: 길 쪽만 물러난다
    put("plaza", scan(q => { const i = face(q); if (i < 0) return null; const a = q[i], dep = Math.max(...q.map(p => (p[0] - a[0]) * into[0] + (p[1] - a[1]) * into[1])); for (let e = PLAZA_W; e <= Math.max(PLAZA_W, dep * 0.4); e += 1) { const c = [a[0] + into[0] * e, a[1] + into[1] * e], z = clip(q, c, into); if (!z || !wide(DT)(z)) return null; if (area(z) <= cap || e + 1 > dep * 0.4) return { parts: [part(z)], open: [{ kind: "앞마당", poly: clip(q, c, F), w: e }] }; } return null; }), `길 쪽으로 ${PLAZA_W}m를 비우면 타워가 설 깊이가 모자람`);
    // 작은 저층부: 바닥을 절반만 쓰고 둘레를 비운다
    const sm = insetTo(poly, ds, cap * 0.55); put("slim", sm && wide(DT)(sm) ? { parts: [part(sm)] } : null, "저층부를 줄이면 타워가 설 자리가 없음");
    // 길가 저층동과 뒤쪽 타워
    const q0 = at0(0), i0 = q0 ? face(q0) : -1; let ap = null; if (i0 >= 0) { const a = q0[i0], dep = Math.max(...q0.map(p => (p[0] - a[0]) * into[0] + (p[1] - a[1]) * into[1])); if (dep >= SHOP + 3 + 6 + DT) { let z = clip(q0, [a[0] + into[0] * (SHOP + 3), a[1] + into[1] * (SHOP + 3)], F); if (z && area(z) > cap * 0.5) { const L = edgeL(q0, i0), d = [(q0[(i0 + 1) % q0.length][0] - a[0]) / L, (q0[(i0 + 1) % q0.length][1] - a[1]) / L], k = L * cap * 0.5 / area(z); z = clip(z, [a[0] + d[0] * k, a[1] + d[1] * k], [-d[0], -d[1]]); } if (z && area(z) > 120) ap = { parts: [part(z)], region: "off" }; } }
    put("apart", ap, "대지가 얕아 저층동 뒤에 타워를 따로 세울 수 없음");
    return { list: out, skip };
  }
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

  const MAX_FLOORS = 49, SLENDER = 7; // 50층부터 초고층 규제, 높이는 건물 짧은 변의 7배까지(추정 — 확인 필요)
  const COR = 1.8, CORE_W = 8.4, END_W = 6; // END_W: 한쪽 복도형의 끝에 두는 코어 폭
  const SELF_MAX = 6, MECH_M2 = 20; // 자주식으로 지하 6층을 넘으면 기계식으로 본다. 기계식은 지하 바닥 20㎡에 1대(승강로·전면공간 포함, 추정 — 확인 필요)
  /** 동 형식별 평면 치수 후보 */
  /** S 가 있으면 대지 크기에 맞춘 큰 한 덩어리(box)와 ㄷ자형도 만든다. 데이터센터·오피스처럼 바닥이 넓을수록 좋은 용도에 쓴다 */
  function shapes(t, S) {
    // 바닥이 깊은 주자산에 방이 늘어선 자산(호텔 등)을 섞으면 두 자산이 다 들어가는 얕은 바닥을 쓴다
    const thin = USES[t.use].plan === "open" && (t.mix || []).find(q => USES[q.use].plan === "corridor"); if (thin) t = Object.assign({}, t, { use: thin.use, unitArea: thin.unitArea });
    const p = USES[t.use].plan, out = [], A = t.unitArea;
    const add = (form, wings) => out.push({ form, wings });
    const bar = (L, D) => [{ u: 0, v: 0, L, D, r: 0, kind: "bar" }];
    const ell = (L, D, M) => [{ u: 0, v: 0, L, D, r: 0, kind: "bar", joint: 1 }, { u: L / 2 - D / 2, v: -(D / 2 + M / 2), L: M, D, r: 1, kind: "bar", tail: 1 }];
    const want = f => t.forms.includes(f);
    if (p === "corridor") {
      const D = 2 * unitDepth(A) + COR, w = A / 0.92 / unitDepth(A);
      for (const n of [8, 12, 16, 20]) { const L = n * w + CORE_W * (n > 14 ? 2 : 1); if (L <= 90 && L > D) { if (want("bar")) add("bar", bar(L, D)); if (want("ell") && n < 18) add("ell", ell(L, D, 5 * w)); } }
      if (S && S.siteArea < 3000) for (const n of [2, 4, 6]) if (want("bar")) add("bar", bar(n * w + CORE_W, D)); // 작은 대지
      if (S && S.siteArea < 6000 && want("slab")) for (const n of [2, 3, 4, 5, 6, 8]) add("slab", [{ u: 0, v: 0, L: n * w + END_W, D: unitDepth(A) + COR, r: 0, kind: "bar", single: 1 }]); // 한쪽 복도: 얕은 대지에도 들어가고 방이 모두 한 방향을 본다
      if (S && S.siteArea < 3000 && want("tower")) { const S0 = 8 + 2 * COR + 2 * unitDepth(A); add("tower", [{ u: 0, v: 0, L: S0, D: S0, r: 0, kind: "ring", core: 8 }]); }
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
      if (S && !big && S.siteArea >= 3000 && S.siteArea < 12000 && t.maxCount > 1) { for (const [L, D] of [[24, 20], [30, 20], [36, 22]]) if (want("bar")) add("bar", bar(L, D)); if (want("tower")) add("tower", [{ u: 0, v: 0, L: 26, D: 26, r: 0, kind: "ring", core: 11.7 }]); } // 여러 동으로 나누기 좋은 크기
      if (S && !big && S.siteArea < 3000) { for (const [L, D] of [[15, 12], [18, 14], [20, 16], [24, 18], [30, 20]]) if (want("bar")) add("bar", bar(L, D)); for (const s of [20, 26]) if (want("tower")) add("tower", [{ u: 0, v: 0, L: s, D: s, r: 0, kind: "ring", core: s * 0.45 }]); } // 작은 대지
      if (S) {
        const side = Math.sqrt(S.siteArea), m6 = v => Math.round(v / 6) * 6, seen = new Set(), room = S.maxFoot - (S.base ? S.base.area : 0), dMax = big ? 84 : 48; // dMax: 깊이 한도(추정). 오피스는 창에서 먼 자리가 늘어나 더 얕게
        for (const l of [0.6, 0.75, 0.9, 1.05]) for (const d of [0.3, 0.42, 0.55, 0.7]) {
          const L = m6(side * l), D = Math.min(dMax, m6(side * d)), k = L + "x" + D;
          if (seen.has(k) || D > L || L > 150 || D < (big ? 36 : 24) || L * D <= (big ? 4400 : 1900) || L * D > room) continue; seen.add(k); if (want("box")) add("box", bar(L, D));
        }
        for (const l of [0.65, 0.85]) { const L = m6(side * l), D = big ? 36 : 22, T = m6(side * 0.3); if (want("u") && L - 2 * D >= 14 && T >= 12 && L * D + 2 * T * D <= room) add("u", [...ell(L, D, T), { u: -(L / 2 - D / 2), v: -(D / 2 + T / 2), L: T, D, r: 1, kind: "bar", tail: 1 }]); }
      }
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
      if (w.single) { // 한쪽 복도: 북쪽에 복도, 끝에 코어
        const q = back, vc = q * (d - COR), wd = t.unitArea / 0.92 / Math.max(4, w.D - COR); out.halls.push(R(-h, h, vc, q * d)); out.cores.push(R(h - END_W, h, -q * d, vc)); row(-h, h - END_W, -q * d, vc, wd, 0.92); return out;
      }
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
    const ST = 3.6, stair = (u0, v0, v1) => out.cores.push(R(u0, u0 + ST, v0, v1)); // 피난계단 한 개소 자리(추정)
    if (w.tail) { const r = R(-h, h - ST, -d, d); out.units.push(r); out.excl += sz(r) * k; stair(h - ST, -4, 4); out.halls.push(R(h - ST, h, -d, -4), R(h - ST, h, 4, d)); return out; } // 날개 끝에 계단
    if (w.L * w.D > (p === "hall" ? 4000 : 1900)) { // 큰 바닥: 코어를 둘로 나눠 양쪽에 둔다(계단까지 거리를 줄인다)
      const cd = Math.min(d * 0.8, w.D > 60 ? 14 : 10), cl = Math.min(w.L * 0.24, 0.08 * w.L * w.D / cd), v0 = d - cd, c = [-1, 1].map(s => [s * w.L / 4 - cl / 2, s * w.L / 4 + cl / 2]), gaps = [[-h, c[0][0]], [c[0][1], c[1][0]], [c[1][1], h]];
      for (const [x, y] of c) out.cores.push(R(x, y, back * v0, back * d));
      if (p === "hall") { // 코어 맞은편 양 끝(길면 가운데도)에 피난계단
        const mid = w.L > 96, parts = mid ? [[-h + ST, -ST / 2], [ST / 2, h - ST]] : [[-h + ST, h - ST]], f0 = -back * d, f1 = -back * (d - 8);
        for (const [x, y] of parts) row(x, y, f0, back * v0, (y - x) / Math.max(1, Math.round((y - x) / 24)) - EPS, k);
        for (const u of [-h, h - ST, ...(mid ? [-ST / 2] : [])]) { stair(u, f0, f1); out.halls.push(R(u, u + ST, f1, back * v0)); }
        for (const [x, y] of gaps) out.halls.push(R(x, y, back * v0, back * d)); }
      else for (const r of [R(-h, h, -back * d, back * v0), ...gaps.map(([x, y]) => R(x, y, back * v0, back * d))]) { out.units.push(r); out.excl += sz(r) * k; }
      return out;
    }
    const cd = Math.min(d * 0.8, 10), cl = Math.min(w.L * 0.5, 0.2 * w.L * w.D / cd), v0 = d - cd;
    out.cores.push(R(-cl / 2, cl / 2, back * v0, back * d));
    if (p === "hall") { // 데이터홀을 두 칸 이상으로 나누고 남는 자리는 전기·기계실
      const n = Math.max(2, Math.round(w.L / 24));
      row(-h, h, -back * d, back * v0, w.L / n - EPS, k);
      out.halls.push(R(-h, -cl / 2, back * v0, back * d), R(cl / 2, h, back * v0, back * d));
    } else for (const r of [R(-h, h, -back * d, back * v0), R(-h, -cl / 2, back * v0, back * d), R(cl / 2, h, back * v0, back * d)]) { out.units.push(r); out.excl += sz(r) * k; }
    return out;
  }

  // ── 기둥과 내력벽(개략) ─────────────────────────────────
  /** 용도별 목표 기둥 간격(m). 데이터센터는 공개 자료의 8.4·9.6·10.8·12m 가운데 9.6, 나머지는 주차 3대(2.5m × 3)와 기둥이 들어가는 8.4(추정 — 확인 필요) */
  const SPAN = { hall: 9.6, open: 8.4, corridor: 8.4 }, SPAN_MAX = 12;
  /** a~b 를 span 에 가깝게 나눈 선. 고정점(코어 면, 복도 면)은 지킨다 */
  function lines(a, b, span, fixed) {
    const p = [a]; for (const x of [...(fixed || [])].sort((q, r) => q - r)) if (x - p[p.length - 1] > 3 && b - x > 3) p.push(x); p.push(b);
    const out = [a]; for (let i = 0; i + 1 < p.length; i++) { const l = p[i + 1] - p[i], n = Math.max(1, Math.round(l / span), Math.ceil(l / SPAN_MAX - EPS)); for (let k = 1; k <= n; k++) out.push(p[i] + l * k / n); } return out;
  }
  /** 기둥 한 변(m): 받는 바닥 × 층수 × 하중 ÷ 13MPa 를 0.1m 로 올림. 구조계산이 아니라 자리를 잡기 위한 어림값 */
  const colSize = (trib, floors, hall) => Math.max(0.6, Math.min(1.5, Math.ceil(Math.sqrt(trib * floors * (hall ? 20 : 13) / 13000) * 10 - EPS) / 10));
  /** 날개 하나의 구조: cols [{u, v}], walls [{u0, u1, v0, v1}], us·vs 는 기둥 열. 공동주택은 벽식으로 보고 세대 경계에 내력벽을 세운다 */
  function structure(w, plan, t, floors) {
    const p = USES[t.use].plan, h = w.L / 2, d = w.D / 2, out = { cols: [], walls: [], us: [], vs: [], size: 0 };
    if (p === "apt") {
      const seen = new Set(); for (const r of plan.units) for (const u of [r.u0, r.u1]) { const x = Math.max(-h + 0.1, Math.min(h - 0.1, u)), k = Math.round(x * 5) + "/" + Math.round(r.v0 * 5); if (!seen.has(k)) { seen.add(k); out.walls.push({ u0: x - 0.1, u1: x + 0.1, v0: r.v0, v1: r.v1 }); } }
      return out;
    }
    const span = +t.span || SPAN[p], c = w.kind === "ring" ? plan.cores[0] : null, g = COR / 2, H = p === "corridor";
    const s = out.size = colSize(Math.min(span, w.L) * Math.min(span, w.D), floors, p === "hall"), e = s / 2, gap = H ? COR + e : 0;
    if (H && !c) { // 복도형: 세대 경계에 맞춘 열 × 외벽과 복도 벽
      const low = Math.min(...plan.units.map(r => r.v0)), row = plan.units.filter(r => r.v0 < low + EPS && r.u1 - r.u0 < w.L - EPS), high = plan.units.filter(r => r.v0 > low + EPS), full = row.length >= high.length ? row : high, xs = [...new Set(full.flatMap(r => [r.u0, r.u1]).map(x => Math.round(x * 100) / 100))].sort((a, b) => a - b), k = Math.max(1, Math.round(span / Math.max(1, (xs[xs.length - 1] - xs[0]) / Math.max(1, full.length))));
      out.us = xs.filter((x, i) => i % k === 0); const end = xs[xs.length - 1]; if (end - out.us[out.us.length - 1] > EPS) { if (end - out.us[out.us.length - 1] < span * 0.45 && out.us.length > 1) out.us.pop(); out.us.push(end); }
      out.us = out.us.map(x => Math.max(-h + e, Math.min(h - e, x))); out.vs = [-d + e, -g - e, g + e, d - e]; if (w.single) { const q = plan.back; out.vs = [-q * (d - e), q * (d - COR - e)].sort((a, b) => a - b); }
    } else {
      out.us = lines(-h + e, h - e, span, c ? [c.u0 - gap, c.u1 + gap] : []); out.vs = lines(-d + e, d - e, span, c ? [c.v0 - gap, c.v1 + gap] : []);
    }
    for (const u of out.us) for (const v of out.vs) if (![...plan.cores, ...(H ? plan.halls : [])].some(r => u > r.u0 - e + EPS && u < r.u1 + e - EPS && v > r.v0 - e + EPS && v < r.v1 + e - EPS)) out.cols.push({ u, v }); // 코어 벽이 받는 자리와 ㄱ자 꺾임 통로는 뺀다
    return out;
  }
  const box = (w, u, v, s) => localRect(w, { u0: u - s / 2, u1: u + s / 2, v0: v - s / 2, v1: v + s / 2 });
  /** 저층부·지하처럼 모양이 자유로운 판의 기둥: 가장 긴 변에 나란한 격자에서 안쪽에 들고 동 밖인 점 */
  function gridCols(poly, span, s, skip, hole) {
    const a = longest(poly), c = centroid(poly), f = { x: c[0], y: c[1], a, L: 1, D: 1 }, n = Math.ceil(Math.sqrt(area(poly)) * 1.6 / span), out = [], q = inset(poly, poly.map(() => 0.2)) || poly;
    for (let i = -n; i <= n; i++) for (let j = -n; j <= n; j++) { const b = box(f, i * span, j * span, s); if (b.every(p => inside(p, q)) && (!hole || polyDist(b, hole) > 0.2) && !skip.some(k => inside(at(f, i * span, j * span), k))) out.push(b); } return out;
  }
  /** 안 하나의 기둥 모두: 동(층 묶음마다 g.st), 저층부 o.baseCols. 위에서 깎인 층은 아래 기둥 가운데 남는 것만 쓴다 */
  function frame(S, o) {
    const t = S.tower;
    for (const x of o.towers) {
      const low = x.groups.filter(g => g.f0 === 0); low.forEach(g => { g.st = structure(g.w, g.plan, Object.assign({}, t, { use: g.use }), x.floors); });
      for (const g of x.groups) if (!g.st) {
        const b = low[x.groups.filter(q => q.f0 === g.f0).indexOf(g)] || low[0], [U, V] = axes(g.w), st = structure(g.w, g.plan, Object.assign({}, t, { use: g.use }), x.floors); if (b.st.walls.length) { g.st = st; continue; }
        const loc = ({ u, v }) => { const p = at(b.w, u, v), dx = p[0] - g.w.x, dy = p[1] - g.w.y; return { u: dx * U[0] + dy * U[1], v: dx * V[0] + dy * V[1] }; }, e = b.st.size / 2 - EPS;
        g.st = Object.assign(st, { size: b.st.size, us: b.st.us.map(u => loc({ u, v: 0 }).u).filter(u => Math.abs(u) <= g.w.L / 2 - e), vs: b.st.vs.map(v => loc({ u: 0, v }).v).filter(v => Math.abs(v) <= g.w.D / 2 - e), cols: b.st.cols.map(loc).filter(c => Math.abs(c.u) <= g.w.L / 2 - e && Math.abs(c.v) <= g.w.D / 2 - e && !g.plan.cores.some(r => c.u > r.u0 && c.u < r.u1 && c.v > r.v0 && c.v < r.v1)) });
      }
    }
    o.colSize = Math.max(0, ...o.towers.map(x => x.groups[0].st.size));
  }
  /** 저층부 기둥. 기존 건물의 기둥은 알 수 없어 비운다 */
  function baseColumns(S, o) {
    if (!o.base || o.base.existing) return []; const feet = o.region === "on" ? o.towers.flatMap(x => x.groups.filter(g => g.f0 === 0).map(g => corners(g.w))) : [];
    return partsOf(o.base).flatMap(q => gridCols(q.outer, +S.tower.span || SPAN.open, 0.7, feet, q.hole));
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
  const MOD = 8.4;
  /** 동의 기둥·벽이 내려와 못 쓰는 주차칸의 이름들 */
  function blocked(S, o) {
    const { f } = S.basement, bad = new Set(); if (!f) return bad; const [U, V] = axes(f);
    const hit = p => { const dx = p[0] - f.x, dy = p[1] - f.y, u = dx * U[0] + dy * U[1], v = dx * V[0] + dy * V[1], i = Math.floor(u / MOD), k = Math.floor(v / 16), a = u - i * MOD - 0.45, b = v - k * 16; if (a > 0 && a < 7.5 && (b < 5 || b > 11)) bad.add([i, k, b > 11 ? 1 : 0, Math.floor(a / 2.5)].join()); };
    for (const x of o.towers) for (const g of x.groups) if (g.f0 === 0) {
      for (const c of g.st.cols) box(g.w, c.u, c.v, g.st.size).forEach(hit);
      for (const r of g.st.walls) for (let v = r.v0; v < r.v1; v += 1) hit(at(g.w, (r.u0 + r.u1) / 2, v));
    }
    return bad;
  }
  function basementGrid(site, clear) {
    const p = inset(site.poly, site.edges.map(() => clear)); if (!p) return { poly: null, stalls: [] };
    const a = longest(p), c = centroid(p), f = { x: c[0], y: c[1], a, L: 1, D: 1 }, R = Math.sqrt(area(p)) * 2, stalls = [];
    // 주차 3대(7.5m)마다 기둥 자리 0.9m: 8.4m 모듈. 7모듈마다 한 칸은 가로 통로. 기둥은 칸 앞쪽에서 1m 물러난 줄(간격 8m)
    const n = Math.ceil(R / MOD), at7 = i => ((i % 7) + 7) % 7 === 6, cols = [];
    for (let k = Math.floor(-R / 16); k <= R / 16; k++) for (const top of [0, 1]) for (let i = -n; i <= n; i++) {
      const v = k * 16 + top * 11, c = box(f, i * MOD, k * 16 + (top ? 12 : 4), 0.7); if (fits(c, p)) cols.push(c);
      if (!at7(i)) for (const j of [0, 1, 2]) { const u = i * MOD + 0.45 + j * 2.5, r = localRect(f, { u0: u, u1: u + 2.5, v0: v, v1: v + 5 }); if (fits(r, p)) { r.key = [i, k, top, j].join(); stalls.push(r); } }
    }
    return { poly: p, stalls, cols, f, area: area(p), a };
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
    const t = S.tower = Object.assign({ forms: ["bar", "slab", "ell", "tower", "box", "u"], maxCount: 3 }, S.tower), U = USES[t.use];
    t.fh = t.fh || U.fh; t.unitArea = t.unitArea || U.unit; t.gapK = t.gapK == null ? U.gapK : t.gapK; t.minGap = U.gapK || area(S.site.poly) >= 3000 ? U.minGap : 6; /* 작은 대지의 비주거 동은 6m까지(추정 — 확인 필요) */ t.maxFloors = t.maxFloors || U.maxFloors || MAX_FLOORS;
    // 탑의 아래쪽 층을 쓰는 복합자산. floors(층수)나 pct(탑 연면적 비율)로 받는다
    t.mix = (t.mix || []).filter(q => USES[q.use] && q.use !== t.use && (q.floors > 0 || q.pct > 0)).map(q => ({ use: q.use, pct: q.pct, floors: Math.round(q.floors || 0), fh: q.fh || USES[q.use].fh, unitArea: q.unitArea || USES[q.use].unit }));
    S.clear = edges.map(e => Math.max(e.setback || 0, isHousing(t.use) ? (law.aptSetback == null ? 3 : law.aptSetback) : 0)); // 아파트는 건축선·인접 경계에서 3m(서울 건축조례)
    S.base = null; S.warn = [];
    if (n < 3 || S.siteArea < 1 || crossed(poly)) { S.bad = true; S.baseFar = 0; S.basement = { poly: null, stalls: [] }; S.warn.push(n > 3 && crossed(poly) ? "대지 경계선이 서로 엇갈립니다. 꼭짓점을 둘레 순서대로 넣어 주세요." : "대지 윤곽이 닫힌 모양이 아닙니다."); return S; }
    if (S.mode === "extend") {
      const e = S.existing, foot = e.foot_m2 || e.gfa_m2 / Math.max(1, e.floors);
      const p = e.poly ? ccw(e.poly) : insetTo(poly, edges.map(() => 0.5), foot, sideWeights(poly, e.side));
      if (p) S.base = { poly: p, area: area(p), floors: e.floors, fh: e.fh || 4.5, use: e.use || "retail", far: e.far_m2 || area(p) * e.floors, existing: true };
      else S.warn.push("기존 건물 바닥이 대지에 들어가지 않습니다.");
    } else if (S.podium && (S.podium.floors > 0 || (S.podium.mix || []).some(q => q.floors > 0))) {
      const pm = (S.podium.mix || []).filter(q => USES[q.use] && q.floors > 0).map(q => ({ use: q.use, floors: Math.round(q.floors) })); if (!pm.length) pm.push({ use: S.podium.use || "retail", floors: S.podium.floors });
      S.podium = Object.assign({}, S.podium, { mix: pm, use: pm[0].use, floors: pm.reduce((s, q) => s + q.floors, 0) });
      const z = S.podium.floors * S.podium.fh, bonus = bonusOf(S.site, false);
      const ds = edges.map((e, i) => { // 저층부도 정북 일조를 지킨다
        const a = poly[i], b = poly[(i + 1) % n], ny = -(b[0] - a[0]) / Math.hypot(b[0] - a[0], b[1] - a[1]);
        return law.daylight && ny > 0.02 ? Math.max(S.clear[i], daylightSetback(z) * ny - bonus[i]) : S.clear[i];
      });
      const cap = Math.min(S.maxFoot, S.siteArea * (S.podium.cover || law.bcr) / 100, S.maxFar / S.podium.floors);
      const pod = podiums(S, ds, cap), k = { floors: S.podium.floors, fh: S.podium.fh, use: S.podium.use, mix: S.podium.mix, top: z };
      S.bases = pod.list.map(b => Object.assign(b, k, { far: b.area * k.floors })); S.podSkip = pod.skip;
      if (S.bases.length) S.base = S.bases[0];
      else S.warn.push("상업 저층부가 대지에 들어가지 않습니다.");
    }
    if (S.base) { S.base.top = S.base.floors * S.base.fh; if (S.base.far == null) S.base.far = S.base.area * S.base.floors; }
    S.baseFar = S.base ? S.base.far : 0; S.basement = basementGrid(S.site, 2);
    return S;
  }

  /** 저층부(기존 건물이면 그 건물)의 자산별 [{ use, floors, far }] */
  const baseParts = b => !b ? [] : (b.mix || [{ use: b.use, floors: b.floors }]).map(q => ({ use: q.use, floors: q.floors, far: b.far * q.floors / b.floors }));
  /** 저층부 i층(0부터)의 자산 */
  const baseUse = (b, i) => { let k = i; for (const q of b.mix || []) { if (k < q.floors) return q.use; k -= q.floors; } return b.use; };
  function evaluate(S, wingsList, form, region, why) {
    const t = S.tower; if (!t.mix || !t.mix.some(q => !q.floors)) return stack(S, wingsList, form, region, why);
    const o = stack(Object.assign({}, S, { tower: Object.assign({}, t, { mix: t.mix.filter(q => q.floors) }) }), wingsList, form, region, why); if (!o) return o; // 비율은 층수를 알아야 나눌 수 있어 한 번 쌓아 보고 정한다
    const n = Math.max(...o.towers.map(x => x.floors)); return stack(Object.assign({}, S, { tower: Object.assign({}, t, { mix: t.mix.map(q => q.floors ? q : Object.assign({}, q, { floors: Math.max(1, Math.round(n * q.pct / 100)) })) }) }), wingsList, form, region, why);
  }
  /** 일조 때문에 깎인 층에서도 방이 방다운 크기인가. 너비·깊이 2.7m, 평균 면적은 목표의 65%부터(추정 — 확인 필요) */
  function roomy(ws, tt) {
    if (!USES[tt.use].unitWord) return true;
    const p = ws.map(w => floorPlan(w, tt)), u = p.flatMap(x => x.units);
    return u.length > 0 && u.every(x => x.u1 - x.u0 >= 2.7 && x.v1 - x.v0 >= 2.7) && p.reduce((s, x) => s + x.excl, 0) / u.length >= tt.unitArea * 0.65;
  }
  function stack(S, wingsList, form, region, why) {
    const fail = t => { if (why) why.push(t); return null; };
    const { site, law, tower: t } = S, half = isHousing(t.use), on = region === "on", z0 = on && S.base ? S.base.top : 0;
    let foot = S.base ? S.base.area : 0, far = S.baseFar, res = 0; const resMax = half && ZONES[law.zone] && ZONES[law.zone].resFar ? Math.min(S.siteArea * ZONES[law.zone].resFar / 100, S.baseFar ? S.baseFar * 9 : 1e9) : 0; // 주거 아닌 용도 10% 이상이 되게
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
    const tw = wingsList.map((ws, i) => ({ form: Array.isArray(form) ? form[i] : form, cur: ws, cut: 0, floors: 0, z: z0, z0, groups: [], plan: null, cap: cap[i], stop: false, units: 0, excl: 0, gfa: 0, main: 0, sub: {} }));
    const useAt = i => { for (const q of t.mix || []) { if (i < q.floors) return q; i -= q.floors; } return null; };
    const below = on && S.base ? S.base.floors : 0, maxFloors = Math.min(t.maxFloors - below, S.mode === "extend" && on ? (S.existing.maxAdd || 99) : 99), minD = USES[t.use].minD;
    for (let guard = 0; guard < 400 && tw.some(x => !x.stop); guard++) {
      const x = tw.filter(q => !q.stop).sort((p, q) => p.floors - q.floors)[0], q = useAt(x.floors), z1 = x.z + (q ? q.fh : t.fh);
      if (z1 > x.cap + EPS || x.floors >= maxFloors) { x.stop = true; continue; }
      let ws = x.cur, cut = 0;
      if (law.daylight) {
        while (ws && !ws.every(w => northOk(w, z1, site, half))) {
          cut += 1; ws = x.cur.length > 1 ? null : x.cur.map(w => trim(w, cut));
          if (ws && (ws.some(w => w.D < minD || w.L < minD) || !roomy(ws, q ? { use: q.use, unitArea: q.unitArea, combo: t.combo } : t))) ws = null;
        }
        if (!ws) { x.stop = true; continue; }
      }
      const A = ws.reduce((s, w) => s + wingArea(w), 0);
      if (far + A > S.maxFar * 1.0001 || (resMax && !q && res + A > resMax * 1.0001)) { x.stop = true; continue; }
      if (cut || !x.groups.length || x.q !== q) {
        x.q = q; x.cur = ws; const tt = q ? { use: q.use, unitArea: q.unitArea, combo: t.combo } : t; x.plan = ws.map(w => floorPlan(w, tt));
        x.act = ws.map((w, i) => { const g = { w, plan: x.plan[i], z0: x.z, z1: x.z, f0: x.floors, n: 0, use: tt.use, fh: z1 - x.z }; x.groups.push(g); return g; });
      }
      x.act.forEach(g => { g.z1 = z1; g.n++; });
      x.z = z1; x.floors++; far += A; x.gfa += A;
      const at = q ? x.sub[q.use] || (x.sub[q.use] = { units: 0, excl: 0, gfa: 0, floors: 0 }) : x;
      if (q) { at.gfa += A; at.floors++; } else { x.main += A; res += A; }
      x.plan.forEach(p => { at.units += p.units.length; at.excl += p.excl; });
    }
    const ok = tw.filter(x => x.floors > 0); if ((t.mix || []).length && ok.some(x => !x.main)) return fail("복합자산 층이 많아 주자산이 들어갈 층이 없습니다");
    if (!ok.length || ok.length < tw.length) return fail("한 층도 올릴 수 없는 자리입니다(일조·채광·높이)");
    const forms = [...new Set(ok.map(x => x.form))], o = { form: forms.length > 1 ? "mix" : forms[0], region, wings: wingsList, towers: ok, base: S.base, foot, far };
    o.towerGfa = ok.reduce((s, x) => s + x.main, 0); o.units = USES[t.use].unitWord ? ok.reduce((s, x) => s + x.units, 0) : 0;
    o.excl = ok.reduce((s, x) => s + x.excl, 0); o.eff = o.excl / o.towerGfa * 100;
    o.bcrPct = foot / S.siteArea * 100; o.farPct = far / S.siteArea * 100; o.height = Math.max(S.base ? S.base.top : 0, ...ok.map(x => x.z));
    o.floors = Math.max(S.base && !on ? S.base.floors : 0, ...ok.map(x => x.floors + (on && S.base ? S.base.floors : 0)));
    o.count = ok.length;
    // 자산별 실제 면적. 주자산이 맨 앞. units 는 방이 있는 자산만
    o.mix = [{ use: t.use, at: "tower", gfa: o.towerGfa, units: o.units, excl: o.excl, floors: Math.max(...ok.map(x => x.floors - Object.values(x.sub).reduce((s, q) => s + q.floors, 0))) }];
    for (const { use } of t.mix || []) { const a = ok.map(x => x.sub[use]).filter(Boolean), sum = k => a.reduce((s, q) => s + q[k], 0); if (a.length && !o.mix.some(q => q.at === "tower" && q.use === use)) o.mix.push({ use, at: "tower", gfa: sum("gfa"), units: USES[use].unitWord ? sum("units") : 0, excl: sum("excl"), floors: Math.max(...a.map(q => q.floors)) }); }
    if (S.base && !S.base.existing) for (const q of baseParts(S.base)) o.mix.push({ use: q.use, at: "podium", gfa: q.far, units: 0, excl: 0, floors: q.floors });
    openSpace(S, o); parking(S, o); return o;
  }

  /** 배치가 하나도 안 나올 때, 조건을 하나씩 풀어 보고 무엇이 막는지 말해 준다 */
  function whyNone(spec, ms) {
    if (prepare(spec).bad) return { key: "윤곽", text: "대지 윤곽을 고친 뒤 다시 계산해 주세요." };
    const L = spec.law, P = spec.podium, T = spec.tower, pf = P ? P.floors : 0, tries = [
      [L.height > 0, "높이 한도", `높이 한도 ${L.height}m 안에서는 이 조합이 들어가지 않습니다.`, { law: Object.assign({}, L, { height: 0 }) }],
      [L.daylight, "일조", "정북 일조 사선 때문에 올릴 수 있는 층이 없습니다.", { law: Object.assign({}, L, { daylight: false }) }],
      [(T.mix || []).length, "복합자산", "주자산 건물의 아래층에 넣은 복합자산 층이 많아 주자산이 들어갈 자리가 없습니다. 복합자산 층수를 줄여 보세요.", { tower: Object.assign({}, T, { mix: [] }) }],
      [pf > 0, "저층부", `저층부 ${pf}개 층이 바닥이나 용적률을 많이 써서 위에 주자산이 들어가지 않습니다. 저층부 층수를 줄여 보세요.`, { podium: Object.assign({}, P, { floors: 0, mix: undefined }) }],
      [(T.forms || []).length, "건물 형식", "고른 건물 형식으로는 들어가지 않습니다. 다른 형식도 켜 보세요.", { tower: Object.assign({}, T, { forms: undefined }) }],
      [true, "용적률", `용적률 ${Math.round(L.far)}%로는 이 자산의 가장 작은 건물도 지을 수 없습니다.`, { law: Object.assign({}, L, { far: 2000 }) }],
      [true, "건폐율", `건폐율 ${Math.round(L.bcr)}%로는 이 자산의 가장 작은 건물도 지을 수 없습니다.`, { law: Object.assign({}, L, { far: 2000, bcr: 95 }) }]];
    for (const [on, key, text, ch] of tries) { if (!on) continue; const s = Object.assign({}, spec, ch); if (ch.tower && "forms" in ch.tower && !ch.tower.forms) { s.tower = Object.assign({}, ch.tower); delete s.tower.forms; } if (searchAll(s, ms || 60).options.length) return { key, text }; }
    return { key: "대지", text: `대지 ${Math.round(Math.abs(area(spec.site.poly))).toLocaleString("ko-KR")}㎡에는 ${USES[T.use].name}의 가장 작은 평면이 들어가지 않습니다. 옆 필지를 함께 넣거나 다른 자산을 골라 보세요.` };
  }

  /** 비운 자리 가운데 공개공지로 쓸 만한 것(폭 9m, 90㎡ 이상, 2곳까지)과 의무 면적을 넘는 만큼 받을 수 있는 용적률(서울 건축 조례 제26조, 건축법 시행령 제27조의2) */
  function openSpace(S, o) {
    const q = ((o.base || {}).open || []).filter(x => x.w >= PLAZA_W - EPS && x.area >= PLAZA_A).sort((a, b) => b.area - a.area).slice(0, 2);
    o.open = q; o.openArea = q.reduce((s, x) => s + x.area, 0); o.openPct = o.openArea / S.siteArea * 100; o.openFar = S.law.far * (1 + Math.min(20, Math.max(0, o.openPct - OPEN_DUTY)) / 100);
  }

  /** 손으로 옮긴 배치를 다시 계산한다. { opt } 또는 { why: 안 되는 이유 } */
  function replan(S, wingsList, forms, region, base) {
    if (base && base !== S.base) S = Object.assign({}, S, { base, baseFar: base.far }); const why = [], on = region === "on";
    for (const ws of wingsList) for (const w of ws) {
      const c = corners(w);
      if (on ? !onBase(c, S.base) : !fits(c, S.site.poly, S.clear)) why.push(region === "on" ? "아래층 건물 밖으로 나갑니다" : "건축 가능선을 벗어납니다");
      else if (region === "off" && baseDist(c, S.base) < 6) why.push("저층 건물과 6m 안으로 붙습니다");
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
    frame(S, o);
    const t = S.tower, P = Object.assign({}, PARK_M2, S.parkM2 || {});
    const rows = [];
    for (const q of [...o.mix.filter(q => q.at === "podium"), ...o.mix.filter(q => q.at === "tower")]) {
      const main = q === o.mix[0], u = USES[q.use], ua = main ? t.unitArea : ((t.mix || []).find(k => k.use === q.use) || {}).unitArea;
      if (q.at === "tower" && u.unitWord && !BY_AREA.includes(q.use)) { const r = main && S.carsPerUnit || perUnitCars(ua); q.cars = q.units * r; rows.push({ use: q.use, qty: q.units, unit: u.unitWord, rate: r, cars: q.cars }); }
      else { const r = P[q.use] || 134; q.cars = q.gfa / r; rows.push({ use: q.use, qty: q.gfa, unit: "㎡", rate: r, cars: q.cars }); }
    }
    o.parkRows = rows; o.cars = Math.ceil(rows.reduce((s, r) => s + r.cars, 0) - 1e-9);
    if (S.mode === "extend") { o.stalls = 0; o.bFloors = S.existing.basements || 0; o.bArea = 0; return; } // 기존 주차장 사정은 모른다
    const cores = []; o.towers.forEach(x => { const g = x.groups; g.forEach(q => { if (q.f0 === 0) q.plan.cores.forEach(c => cores.push(localRect(q.w, c))); }); });
    o.bCores = cores; const lost = blocked(S, o); o.stallPolys = S.basement.stalls.filter(s => !lost.has(s.key) && !cores.some(c => rectGap(s, c, 0.3) < 0.3));
    const ramp = Math.ceil(o.stallPolys.length * 0.06); // 경사로·기계실 몫
    o.stallPolys = o.stallPolys.slice(ramp); o.stalls = o.stallPolys.length;
    o.bFloors = o.stalls ? Math.ceil(o.cars / o.stalls) : 0; o.mech = false; const a = S.basement.area || 0;
    if (o.cars && a && (!o.stalls || o.bFloors > SELF_MAX)) { o.mech = true; o.stallPolys = []; o.stalls = Math.max(1, Math.floor(a / MECH_M2)); o.bFloors = Math.ceil(o.cars / o.stalls); }
    o.bArea = o.bFloors * a;
  }

  const now = () => typeof performance === "undefined" ? Date.now() : performance.now();
  /** 배치 탐색. slice(ms)마다 진행 상황을 내주어 화면이 멈추지 않게 한다. 내주는 때는 결과에 영향이 없다 */
  function* search(spec, budget, slice) {
    const S = prepare(spec), t = S.tower, rand = rng(7), list = []; let tried = 0, mark = now(), done = 0;
    if (S.bad) return { S, tried, found: 0, options: [] };
    const late = () => now() - mark > (slice || 40), prog = () => ({ done, tried, found: list.length });
    const hosts = S.mode !== "extend" && S.base ? S.bases.map((b, i) => ({ rg: b.region, id: b.type + ":", i, S: i ? Object.assign({}, S, { base: b, baseFar: b.far }) : S })) : (S.mode === "extend" ? (!S.base ? [] : { vertical: ["on"], horizontal: ["off"], both: ["on", "off"] }[S.existing.how || "both"]) : S.podium && S.podium.floors > 0 && !S.base ? [] : ["ground"]).map((rg, i) => ({ rg, id: rg, i, S })); // 저층부가 안 들어가면 저층부 없는 안으로 바꿔치지 않는다
    const angs = []; S.site.poly.map((a, i) => { const b = S.site.poly[(i + 1) % S.site.poly.length]; return [Math.hypot(b[0] - a[0], b[1] - a[1]), Math.atan2(b[1] - a[1], b[0] - a[0])]; })
      .sort((p, q) => q[0] - p[0]).forEach(([, a]) => { const m = ((a / DEG) % 90 + 90) % 90; if (angs.length < 3 && !angs.some(x => { const d = Math.abs(x - m); return Math.min(d, 90 - d) < 6; })) angs.push(m); });
    const shp = shapes(t, S), step = Math.max(3, Math.sqrt(S.siteArea) / 26), jobs = [];
    for (const h of hosts) for (const a of h.i ? angs.slice(0, 1) : angs) for (const s of shp) for (let m = 1; m <= Math.min(t.maxCount, 4); m++) if (m === 1 || m * s.wings.reduce((x, w) => x + w.L * w.D, 0) <= S.maxFoot) jobs.push([h, a, s, m]);
    const seeds = Math.max(2, Math.min(10, Math.round((budget || 500) / Math.max(1, jobs.length)))), cache = new Map();
    for (let q = 0; q < jobs.length; q++) {
      const [h, a, s, m] = jobs[q], { rg } = h, S = h.S, key = h.id + a + "/" + shp.indexOf(s);
      if (!cache.has(key)) {
        const host = S.site.poly, c = centroid(host), R = Math.sqrt(area(host)) * 1.6, spots = [], f = { x: c[0], y: c[1], a: a * DEG, L: 1, D: 1 }, tryAt = (p, ang) => {
          if (!inside(p, S.site.poly)) return;
          const ws = place(s, p[0], p[1], ang), ps = ws.map(corners);
          if (!ps.every(k => rg === "on" ? onBase(k, S.base) : fits(k, host, S.clear))) return;
          if (rg === "off" && ps.some(k => baseDist(k, S.base) < 6)) return;
          if (S.law.daylight && !ws.every(w => northOk(w, Math.min(10, t.fh * 2), S.site, isHousing(t.use)))) return;
          spots.push({ ws, ps, form: s.form, plate: ws.reduce((x, w) => x + wingArea(w), 0) });
        };
        // 저층부 외벽에 0.5m 안쪽으로 나란히 붙인 자리: 폭이 빠듯한 유형은 격자로는 놓이지 않는다
        if (rg === "on" && s.wings.length === 1) for (const q of partsOf(S.base)) q.outer.forEach((A, i) => { const B = q.outer[(i + 1) % q.outer.length], L = edgeL(q.outer, i), d = [(B[0] - A[0]) / L, (B[1] - A[1]) / L], n = [-d[1], d[0]], e = Math.atan2(d[1], d[0]), w = s.wings[0], turn = (((e / DEG - a) % 90) + 90) % 90; if (Math.min(turn, 90 - turn) > 1) return; for (const [along, dep, r] of w.L === w.D ? [[w.L, w.D, 0]] : [[w.L, w.D, 0], [w.D, w.L, Math.PI / 2]]) for (const k of [0, 0.25, 0.5, 0.75, 1]) { const u = along / 2 + 0.5 + (L - along - 1) * k, v = dep / 2 + 0.5; if (L >= along + 1) tryAt([A[0] + d[0] * u + n[0] * v, A[1] + d[1] * u + n[1] * v], e + r); } });
        for (const r of s.wings.length > 1 ? [0, 90, 180, 270] : s.form === "tower" ? [0] : [0, 90]) for (let u = -R; u <= R; u += step) {
          if (late()) { yield prog(); mark = now(); }
          for (let v = -R; v <= R; v += step) tryAt(at(f, u, v), (a + r) * DEG);
        }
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
        if (o) { o.src = { key, pick, S }; const e = exposure(o, S.law.lat || 37.5, 12, 18, 1); o.sunAvg = e.sunAvg; o.sunPct = e.sunPct; o.viewPct = e.viewPct; list.push(o); }
        if (m === 1 && spots.length <= k) break;
      }
      done = 0.6 * (q + 1) / jobs.length;
    }
    // 한 동씩 놓기: 한쪽 끝부터 놓고, 놓을 때마다 동간거리에 걸리는 자리를 지운다
    const ORDER = { N: p => -p[1], S: p => p[1], W: p => p[0], E: p => -p[0] }, top0 = t.maxFloors * t.fh;
    if (t.maxCount > 1) for (const hs of hosts) for (let ai = 0; ai < (hs.i ? 1 : angs.length); ai++) {
      const { rg } = hs, S = hs.S, room = S.maxFar - S.baseFar;
      const keys = shp.map((s, i) => ({ key: hs.id + angs[ai] + "/" + i, s, plate: s.wings.reduce((x, w) => x + w.L * w.D, 0) })), z0 = rg === "on" ? S.base.top : 0;
      for (const mix of [...keys.map(k => [k]), keys.slice().sort((p, q) => q.plate - p.plate)]) for (const hk of hs.i ? [0.5, 0.8] : [0.35, 0.5, 0.65, 0.8, 1]) {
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
          if (opt) { opt.src = { key: mix[0].key, pick: got, mix: mix.length > 1, S }; const e = exposure(opt, S.law.lat || 37.5, 12, 18, 1); opt.sunAvg = e.sunAvg; opt.sunPct = e.sunPct; opt.viewPct = e.viewPct; list.push(opt); }
        }
      }
      done = 0.6 + 0.3 * (ai + 1) / angs.length;
    }
    // 좋은 안 몇 개를 골라 동 하나씩 옮겨 보며 다듬는다
    const measure = o => { const e = exposure(o, S.law.lat || 37.5, 12, 18, 1); o.sunAvg = e.sunAvg; o.sunPct = e.sunPct; o.viewPct = e.viewPct; return o; };
    const tops = {}; list.filter(o => !o.src.mix).forEach(o => { const k = o.src.key + "/" + o.count; if (!tops[k] || o.far > tops[k].far) tops[k] = o; });
    const starts = Object.values(tops).sort((a, b) => b.far - a.far).slice(0, 24 + 4 * (hosts.length - 1)), rounds = Math.round((budget || 500) / 12);
    for (let q = 0; q < starts.length; q++) {
      let best = starts[q]; if (best.far > S.maxFar * 0.985) continue;
      const spots = cache.get(best.src.key);
      for (let k = 0; k < rounds; k++) {
        if (late()) { yield prog(); mark = now(); }
        const pick = best.src.pick.slice(); pick[Math.floor(rand() * pick.length)] = spots[Math.floor(rand() * spots.length)];
        const o = evaluate(best.src.S, pick.map(x => x.ws), best.form, best.region); tried++;
        if (o && o.far > best.far + 1) { o.src = { key: best.src.key, pick, S: best.src.S }; best = o; }
      }
      if (best !== starts[q]) list.push(measure(best));
      done = 0.9 + 0.1 * (q + 1) / starts.length;
    }
    return { S, tried, found: list.length, options: rank(list, spec.priority, spec.target, t.use) };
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
  // 데이터센터는 창과 볕이 중요하지 않다. 대신 외벽이 적고 바닥이 넓은 안(compact = 연면적 ÷ 외벽 면적)을 앞에 둔다
  const HALL_WEIGHTS = { farPct: 6, excl: 3, compact: 2 };
  const compactOf = o => o.towers.reduce((s, t) => s + t.gfa, 0) / Math.max(1, o.towers.reduce((s, t) => s + t.groups.reduce((q, g) => q + 2 * (g.w.L + g.w.D) * (g.z1 - g.z0), 0), 0));
  const WEIGHTS = { profit: { farPct: 6, excl: 3, sunAvg: 0.5, viewPct: 0.5 }, balance: { farPct: 6, excl: 3, sunAvg: 1.5, viewPct: 1 }, light: { farPct: 2, excl: 1, sunAvg: 4, viewPct: 3 } };
  /** target: { far(지상 연면적 ㎡), units, floors } 이 있으면 그 값에 가까운 안을 앞에 둔다(사업수지에 맞춘 2차안) */
  function rank(list, priority, target, use) {
    for (const o of list) o.compact = compactOf(o);
    const even = list.filter(o => Math.min(...o.towers.map(t => t.floors)) * 3 >= Math.max(...o.towers.map(t => t.floors))); if (even.length) list = even; // 한 동만 유난히 낮은 안은 뺀다
    const w = USES[use] && USES[use].plan === "hall" ? HALL_WEIGHTS : WEIGHTS[priority] || WEIGHTS.balance, rg = {};
    for (const k in w) { const v = list.map(o => o[k]); rg[k] = [Math.min(...v), Math.max(...v)]; }
    for (const o of list) { let s = 0, W = 0; for (const k in w) { const [a, b] = rg[k]; s += w[k] * (b > a ? (o[k] - a) / (b - a) : 1); W += w[k]; } o.score = s / W * 100; if (target) { let e = 0, n = 0; for (const [k, q] of [["far", 4], ["units", 1], ["floors", 0.5]]) if (target[k]) { e += q * Math.min(1, Math.abs(o[k] - target[k]) / target[k]); n += q; } if (n) o.score = 97 * (1 - e / n) + o.score * 0.03; } }
    list.sort((a, b) => b.score - a.score); const seen = {}, out = [];
    // 비슷한 안은 종류마다 하나씩 먼저 올리고, 자리가 남으면 4개까지 채운다
    // 먼저 동수마다, 형식마다 가장 좋은 안을 하나씩 올려 서로 다른 안이 빠지지 않게 한다
    const add = o => { const k = keyOf(o); seen[k[1]] = 1; seen[k[0]] = (seen[k[0]] || 0) + 1; out.push(o); }, keyOf = o => { const k = [podOf(o), o.region, o.form, o.count, Math.round(o.towerGfa / o.count / 50)].join("/"); return [k, k + "/" + Math.round(o.sunAvg * 5) + "/" + Math.round(o.viewPct / 5)]; };
    if (!target) for (const kind of [podOf, o => podOf(o) + (o.count > 1), o => "n" + o.count, o => (o.count === 1 ? "one-" : "many-") + o.form]) { const got = new Set(out.map(kind)); for (const o of list) if (out.length < 14 && !got.has(kind(o))) { got.add(kind(o)); if (!out.includes(o)) add(o); } }
    for (const max of [1, 2, 4]) for (const o of list) {
      const [k, one] = keyOf(o);
      if (out.length >= 18 || seen[one] || (seen[k] || 0) >= max) continue;
      add(o);
    }
    out.sort((a, b) => b.score - a.score);
    out.forEach((o, i) => { o.rank = i + 1; }); return out;
  }
  const podOf = o => o.base && o.base.type || "";
  function searchAll(spec, budget) { const g = search(spec, budget); let r = g.next(); while (!r.done) r = g.next(); return r.value; }

  // ── 간이 사업성 ────────────────────────────────────────
  /** 용도별 공사비(만원/평)·공기(개월): estimator 가 연면적 60,000㎡ 서울 신축에 내는 값(추정 — 확인 필요, 데이터센터 전용설비·호텔 집기 제외).
   *  price: 공개 통계가 있는 것만(공동주택 = HUG 서울 평균 분양가, 오피스 = JLL 서울 Grade A 실질임대료), 나머지는 사용자가 넣는다. */
  const ECON = {
    officetel: { kind: "sale", unit: "만원/전용평", build: 732, months: 35, price: null },
    housing: { kind: "sale", unit: "만원/공급평", build: 726, months: 35, price: 6264 },
    office: { kind: "rent", unit: "월 만원/평", build: 1212, months: 52, price: 15.3, cap: 4.2, occ: 95.5 },
    datacenter: { kind: "mw", unit: "억원/MW", build: 1407, months: 53, price: null, kw: 1.04, costMw: 131.2 }, // kw: 수전용량 기준, 공개 사례 6곳의 가운데값(추정 — 확인 필요). capMw: 전력 한도. costMw: 토지·금융까지 든 총사업비 사례(억원/MW), asset_inputs.dc_cost 의 가운데값. 총사업비가 이 값이 되도록 전용설비·수전 공사 몫을 채운다. 비우면(null) 건물 공사비만 센다
    hotel: { kind: "rent", unit: "월 만원/평", build: 1257, months: 52, price: null, cap: 5.1, occ: 100 },
    senior: { kind: "care", unit: "보증금 만원/전용평", build: 738, months: 49, price: null }, // 임대형 노인복지주택. 보증금(price)은 돌려줄 부채라 매출이 아니고, 매출 = 연 운영이익 ÷ 매각 Cap. 월 관리비·식비·입소율은 careGuess 가 공개 요금으로 추정하고, 운영비 비율·Cap 은 공개 자료가 없어 비워 둔다(이름은 사업수지 모델과 같음)
    retail: { kind: "sale", unit: "만원/계약평", build: 740, months: 49, price: null },
    community: { kind: "none", unit: "", build: 738, months: 49, price: null },
  };
  const COST = { acq: 4.6, design: 9.7, contingency: 5, rate: 5.5, fee: 1.5, supply: 75, vatBldg: 50 }; // %. supply: 공동주택 전용 ÷ 공급면적. vatBldg: 분양가에서 부가세가 붙는 건물 몫(추정 — 확인 필요)
  const PY = 3.305785;
  /** 본 용도 몫의 연면적(지상 + 지하를 지상 면적 비율로 나눈 몫). 임대면적과 데이터센터 전력은 이 값으로 센다 */
  const shareOf = (o, m2) => m2 ? m2 + (o.bArea || 0) * m2 / o.mix.reduce((s, q) => s + q.gfa, 0) : 0;
  const grossOf = o => shareOf(o, o.towerGfa);
  /** 새로 짓는 부분에서 한 자산의 지상 면적(탑과 저층부 합) */
  const areaOf = (o, use) => o.mix.filter(q => q.use === use).reduce((s, q) => s + q.gfa, 0);
  /** 데이터센터 수전용량(MW): 면적에 담을 수 있는 양과 전력 한도 가운데 작은 값 */
  const powerOf = (m2, x) => { const area = m2 * x.kw / 1000, cap = +x.capMw || 0; return { area, cap, mw: cap ? Math.min(area, cap) : area }; };
  const CARE = { mgmt_fee_month: "월 관리비", meal_fee_month: "월 식비", labor_pct: "인건비 비율", food_cost_pct: "식당 부대비용 비율", other_opex_pct: "그 밖 운영비 비율", exit_cap_pct: "매각 Cap" };
  /** 시니어하우징 공개 요금(1인, 만원/월). sizes: [전용㎡, 식비를 뺀 월 관리비]. meal: 의무식 월액. 수도권 시설만 있고, 시설마다 관리비에 든 항목(냉난방, 청소)이 다르다.
   *  pension-pick 은 시설에 전화로 확인했다고 적은 비교 사이트. 가양은 월 생활비에서 식비를 뺀 값. 전용면적을 모르는 시설은 식비만 쓴다 */
  const CARE_FEES = [
    { name: "서울시니어스 강서타워", date: "2026-07-29", url: "https://pension-pick.com/silvertown/seoul-seniors-gangseo-tower", sizes: [[38.6, 202.7]], meal: 55.8, meals: 60 },
    { name: "서울시니어스 가양타워", date: "2026-07-29", url: "https://pension-pick.com/silvertown/seoul-seniors-gayang-tower", sizes: [[50, 131.5], [60, 145.4], [72.9, 168], [77.4, 173.2], [80.7, 178.3], [84.7, 183.2]], meal: 57, meals: 60 },
    { name: "서울시니어스 분당타워", date: "2026-07-20", url: "https://pension-pick.com/silvertown/seoul-seniors-bundang-tower", sizes: [[41.5, 160.6]], meal: 47, meals: 0 },
    { name: "위례 심포니아", date: "2026-07-20", url: "https://pension-pick.com/silvertown/wirye-symphonia", sizes: [[43, 150], [56.2, 180], [86, 250]], meal: 60, meals: 50 },
    { name: "VL르웨스트", date: "2026-11-17", url: "https://economist.co.kr/article/view/ecn202611160026", sizes: [[51, 170]], meal: 45, meals: 0 },
    { name: "서울시니어스 강남타워", date: "2026-07-25", url: "https://pension-pick.com/silvertown/seoul-seniors-gangnam-tower", sizes: [], meal: 57, meals: 60 },
    { name: "더시그넘하우스 강남", date: "2026-07-20", url: "https://pension-pick.com/silvertown/the-signum-house-gangnam", sizes: [], meal: 72, meals: 60 },
    { name: "더시그넘하우스 청라", date: "2026-07-28", url: "https://pension-pick.com/silvertown/the-signum-house-cheongna", sizes: [], meal: 72, meals: 60 },
  ];
  const KIRI = { text: "보험연구원 연구보고서 2024-19, 23쪽: 2022년 말 전국 노인복지주택 입소율(정원 대비 현원) 91.9%", url: "https://www.kiri.or.kr/pdf/%EC%A0%84%EB%AC%B8%EC%9E%90%EB%A3%8C/nre2024-19.pdf", date: "2022-12" };
  const CARE_NONE = {
    opex: { why: "국내 시설의 비용을 인건비, 식당, 그 밖으로 나눈 공개 자료를 찾지 못함", ask: "운영사 제안서나 비슷한 시설의 운영 손익", basis: [
      { text: "참고만: 더시그넘하우스 2022년 영업이익률 약 4.3%. 감가상각 등이 이미 빠진 값일 수 있고 항목이 나뉘지 않아 쓰지 않음", url: "http://www.kueherald.co.kr/news/articleView.html?idxno=51987", date: "2024-05-13" }] },
    exit_cap_pct: { why: "국내 노인복지주택이 팔린 가격과 환원율이 함께 공개된 거래를 찾지 못함. 미국 등 해외 값은 금리와 보증금 구조가 달라 쓰지 않음", ask: "매각 사례나 투자자가 제시한 환원율", basis: [] } };
  /** 세대 전용면적으로 보는 추정값. { 이름: { value, low, high, basis, method, confidence } }, 근거가 모자라면 value 없이 why */
  function careGuess(m2) {
    const near = CARE_FEES.map(f => { const s = f.sizes.slice().sort((a, b) => Math.abs(a[0] - m2) - Math.abs(b[0] - m2))[0]; return s && Math.abs(s[0] - m2) <= m2 * 0.3 ? { f, a: s[0], v: s[1] } : null; }).filter(Boolean);
    const of = (v, more) => { const s = v.slice().sort((a, b) => a - b), n = s.length, k = n >> 1; return Object.assign({ value: +(n % 2 ? s[k] : (s[k - 1] + s[k]) / 2).toFixed(1), low: s[0], high: s[n - 1], confidence: "low" }, more); }, src = (f, t) => ({ text: `${f.name}: ${t}`, url: f.url, date: f.date });
    const why = k => ({ why: CARE_NONE[k].why, ask: CARE_NONE[k].ask, basis: CARE_NONE[k].basis });
    return {
      mgmt_fee_month: near.length >= 2 ? of(near.map(x => x.v), { method: `전용 ${m2.toFixed(0)}㎡와 30% 안에서 가장 비슷한 평형, 수도권 ${near.length}곳의 가운데 값(1인)`, basis: near.map(x => src(x.f, `전용 ${x.a}㎡ 월 ${x.v}만원`)) }) : { why: `전용 ${m2.toFixed(0)}㎡와 비슷한 평형의 공개 요금이 ${near.length}곳뿐임`, ask: "비슷한 평형의 월 관리비", basis: near.map(x => src(x.f, `전용 ${x.a}㎡ 월 ${x.v}만원`)) },
      meal_fee_month: of(CARE_FEES.map(f => f.meal), { method: `꼭 내야 하는 식비, 수도권 ${CARE_FEES.length}곳의 가운데 값(1인)`, basis: CARE_FEES.map(f => src(f, `월 ${f.meal}만원${f.meals ? `(${f.meals}식)` : ""}`)) }),
      move_in_pct: { value: 91.9, low: 91.9, high: 91.9, confidence: "medium", method: "전국 노인복지주택의 평균 입소율", basis: [KIRI] },
      labor_pct: why("opex"), food_cost_pct: why("opex"), other_opex_pct: why("opex"), exit_cap_pct: why("exit_cap_pct") };
  }
  /** 시니어하우징 매출 한 줄. 단가 = 입소 세대당 월 운영이익(만원), 사업수지 모델의 senior_ebitda_month 와 같은 식. 모르는 값이 하나라도 있으면 need 에 이름을 적고 단가를 비운다 */
  function careRow(use, x, units, excl) {
    const g0 = careGuess(units ? excl / units : USES.senior.unit), own = k => !(x[k] == null || x[k] === "" || !isFinite(x[k])), n = k => own(k) ? +x[k] : (g0[k] || {}).value ?? null, used = ["mgmt_fee_month", "meal_fee_month", "move_in_pct"].filter(k => !own(k) && n(k) != null), need = Object.keys(CARE).filter(k => n(k) == null || (k === "exit_cap_pct" && n(k) <= 0)).map(k => CARE[k]), occ = (n("move_in_pct") ?? 100) / 100, g = n("mgmt_fee_month"), f = n("meal_fee_month");
    const price = need.length ? null : g * (1 - n("labor_pct") / 100) + f * (1 - n("food_cost_pct") / 100) - (g + f) * n("other_opex_pct") / 100, k = n("exit_cap_pct") > 0 ? 12e-4 * occ / (n("exit_cap_pct") / 100) : null;
    return { use, qty: units, unit: "세대", price, priceUnit: "입소 세대당 월 운영이익 만원", k, need, guess: g0, used, deposit: n("price") == null ? null : excl / PY * n("price") * 1e-4 * occ, amount: price == null ? null : units * price * k };
  }
  /** 안 하나의 매출·총사업비·이익(억원). e: { land, other, by: { 용도: { price, build, cap, occ, kw } } }. 모르는 단가는 null 로 두고 손익분기로 답한다 */
  function feas(S, o, e) {
    const main = S.tower.use, get = u => Object.assign({}, ECON[u], (e.by || {})[u]), num = v => v == null || v === "" || !isFinite(v) ? null : +v, rev = [];
    const add = (use, m2, isMain) => { // qty × price × k = 억원
      const x = get(use); let qty = m2 / PY, unit = "평", k = 1e-4;
      if (x.kind === "none") return; if (x.kind === "care") { rev.push(careRow(use, x, o.units, o.excl)); return; }
      if (isMain && use === "housing") qty = o.units * S.tower.unitArea / (COST.supply / 100) / PY;
      else if (isMain) qty = o.excl / PY;
      if (isMain && x.kind === "rent") qty = grossOf(o) / PY;
      if (x.kind === "rent") k = 12e-4 * x.occ / 100 / (x.cap / 100);
      if (x.kind === "mw") { qty = powerOf(isMain ? grossOf(o) : m2, x).mw; unit = "MW"; k = 1; }
      const price = num(x.price); rev.push({ use, qty, unit, price, priceUnit: x.unit, k, amount: price == null ? null : qty * price * k });
    };
    add(main, 0, true); const lp = num(e.landPrice), std = (o.far + (o.bArea || 0)) * 2419990, vat = 0.1 * (lp ? std / (std + lp * S.siteArea) : COST.vatBldg / 100), // 건물 몫 = 건물 기준시가 ÷ (건물 기준시가 + 토지 공시지가). 사업수지 모델과 같은 식이고, 공시지가를 모르면 어림값
      taxed = u => get(u).kind === "sale" && !(u === "housing" && S.tower.unitArea <= 85); // 분양가는 부가세 포함. 85㎡ 이하 주택은 면세
    for (const q of o.mix.slice(1)) if (q.at === "tower") { // 탑을 나눠 쓰는 자산: 분양은 전용면적, 임대는 지하 몫까지 넣은 면적
      const x = get(q.use); if (x.kind === "none") continue; if (x.kind === "care") { rev.push(careRow(q.use, x, q.units, q.excl)); continue; }
      const qty = x.kind === "mw" ? powerOf(shareOf(o, q.gfa), x).mw : (x.kind === "rent" ? shareOf(o, q.gfa) : q.excl) / PY, k = x.kind === "rent" ? 12e-4 * x.occ / 100 / (x.cap / 100) : x.kind === "mw" ? 1 : 1e-4, price = num(x.price);
      rev.push({ use: q.use, qty, unit: x.kind === "mw" ? "MW" : "평", price, priceUnit: x.unit, k, amount: price == null ? null : qty * price * k });
    }
    for (const q of baseParts(o.base)) add(q.use, q.far, false);
    for (const x of rev) if (taxed(x.use)) { x.k /= 1 + vat; if (x.amount != null) x.amount /= 1 + vat; x.vat = true; }
    const ext = !!(o.base && o.base.existing), m = get(main), bld = o.mix.map(q => [q.use, q.gfa]);
    if (o.bArea) bld.push(["지하", o.bArea]);
    const build = bld.reduce((s, [u, a]) => s + a / PY * (u === "지하" ? m : get(u)).build * 1e-4, 0), land = num(e.land), other = num(e.other) || 0;
    const design = build * COST.design / 100, spare = build * COST.contingency / 100, bare = build + design + spare + other;
    // 이자: 토지비는 공기 내내, 나머지는 고르게 나간다고 보아 절반 기간. 전액 차입으로 본다
    const yr = m.months / 12, kl = yr * COST.rate / 100 + COST.fee / 100, ks = yr / 2 * COST.rate / 100 + COST.fee / 100;
    // 전용설비 몫 = (사례 총사업비 − 이미 센 비용). 사례에 든 토지비는 기준 토지비(landRef)로 보고, 사람이 토지비를 바꾸면 그만큼 이익이 움직이게 한다
    const ref = num(e.landRef) ?? land ?? 0, goal = m.kind === "mw" && +m.costMw && !ext ? rev[0].qty * m.costMw : 0, equip = goal ? Math.max(0, (goal - ref * (1 + COST.acq / 100) * (1 + kl) - bare * (1 + ks)) / (1 + ks)) : 0, soft = bare + equip;
    const acq = (land || 0) * COST.acq / 100, lands = (land || 0) + acq, own = soft, fin = (lands * yr + own * yr / 2) * COST.rate / 100 + (lands + own) * COST.fee / 100;
    const r = { vatShare: Math.round(vat * 1000), byCase: equip > 0, equip, rev, build, design, spare, other, acq, fin, land, months: m.months, cost: land == null ? null : lands + soft + fin, exLand: soft + fin, miss: [] };
    if (land == null) r.miss.push("토지비"); rev.filter(x => x.amount == null).forEach(x => r.miss.push(...(x.need ? x.need.map(t => `${USES[x.use].name} ${t}`) : [USES[x.use].name + " 단가"])));
    const known = rev.reduce((s, x) => s + (x.amount || 0), 0), blank = rev.filter(x => x.amount == null);
    r.total = blank.length ? null : known;
    if (r.total != null) r.landMax = (r.total - soft - own * ks) / ((1 + COST.acq / 100) * (1 + kl)); // 이익이 0 이 되는 토지비
    if (r.cost != null) {
      r.bePy = r.cost / (o.far / PY) * 1e4; // 지상 연면적 평당 손익분기 매출(만원)
      if (r.total != null) { r.profit = r.total - r.cost; r.margin = r.total > 0 ? r.profit / r.total * 100 : null; }
      const x = rev[0], rest = rev.slice(1); r.be = rest.every(q => q.amount != null) && x.qty && x.k ? Math.max(0, (r.cost - rest.reduce((s, q) => s + q.amount, 0)) / (x.qty * x.k)) : null; // 본 용도 손익분기 단가
    }
    return r;
  }

  // ── 피난·승강기와 인허가 문턱(건축법 시행령 34·35·90조, 도시교통정비법 시행령 별표1 등) ──
  const TRAFFIC = { officetel: 25000, office: 25000, housing: 60000, hotel: 40000, datacenter: 43000, retail: 11000 }; // 교통영향평가 연면적 ㎡
  /** 용도지역이 용도에 따로 거는 한도. farMax: 그 용도의 용적률 한도(%), ban: 지을 수 없음 */
  const ZONES = { "seoul-ind": { name: "서울 준공업지역", home: 250, ban: ["hotel"], text: "공동주택·노인복지주택·오피스텔은 섞어 지어도 250%. 공공시설 등을 내놓는 지구단위계획으로만 400%까지(도시계획 조례 제50조)" },
    // 도시계획 조례 제50조제1호, 별표 16(2025-05-19 개정)
    "seoul-com": { name: "서울 상업지역", home: null, resFar: 400, other: 10, ban: [], text: "공동주택을 섞으면 주거 부분은 용적률 400%까지. 임대주택을 더 내놓으면 600%(서울도심 일반상업·근린상업은 500%)까지(도시계획 조례 제50조, 별표 16)" } };
  const LIVING = ["housing", "officetel", "senior"]; // 별표 16 의 '주거용 외 비율'을 셀 때 빼는 주택과 준주택
  const zoneRule = (zone, use) => { const z = ZONES[zone]; return z ? { ban: z.ban.includes(use), farMax: ["housing", "officetel", "senior"].includes(use) ? z.home : null, name: z.name, text: z.text, resFar: z.resFar, other: z.other } : { ban: false, farMax: null }; };
  /** 섞은 자산 전체로 본 용도지역 한도: 하나라도 막히면 ban 에 그 자산, 한도는 가장 낮은 값 */
  const zoneRules = (zone, uses) => { const rs = uses.map(u => [u, zoneRule(zone, u)]), bad = rs.find(r => r[1].ban), caps = rs.map(r => r[1].farMax).filter(Boolean); return Object.assign({}, rs[0][1], { ban: bad ? bad[0] : (ZONES[zone] || {}).other && uses.includes("housing") && uses.every(u => LIVING.includes(u)) ? "housing" : "", farMax: caps.length ? Math.min(...caps) : null }); };
  /** 검토 항목 목록. level: ok 맞음 / need 갖춰야 함 / bad 고쳐야 함 */
  function checks(S, o, e) {
    const u = S.tower.use, out = [], add = (level, name, text) => out.push({ level, name, text }), nf = v => Math.round(v).toLocaleString("ko-KR"), homes = ["housing"].includes(u), below = o.region === "on" && o.base ? o.base.floors : 0;
    const zr = zoneRules(S.law.zone, o.mix.map(q => q.use)), over = S.law.planFar && o.farPct > S.law.planFar * 1.001, zover = zr.farMax && o.farPct > zr.farMax * 1.001;
    if (zr.ban) add("bad", "용도 허용", zr.other ? `${zr.name}에는 공동주택만 지을 수 없음. 상업시설 같은 주거 아닌 용도를 연면적의 ${zr.other}% 이상 섞어야 함(준주택인 오피스텔·노인복지주택은 빼고 셈)` : `${zr.name}에는 ${USES[zr.ban].name}을 지을 수 없음`);
    else if (zr.other && homes) { const all = o.mix.reduce((s, q) => s + q.gfa, 0), pct = o.mix.filter(q => !LIVING.includes(q.use)).reduce((s, q) => s + q.gfa, 0) / all * 100; add(pct < zr.other ? "bad" : "ok", "주거 아닌 용도 비율", `지상 연면적의 ${pct.toFixed(1)}%, 기준 ${zr.other}% 이상(별표 16)`); }
    if (zr.resFar && homes) add("need", "주거 부분 용적률", `${(o.towerGfa / S.siteArea * 100).toFixed(0)}%, 한도 ${zr.resFar}%. ${zr.text}`);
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
    const tot = grossOf(o), ret = shareOf(o, areaOf(o, "retail"));
    if (TRAFFIC[u] && tot >= TRAFFIC[u]) add("need", "교통영향평가", `${USES[u].name} 연면적 ${nf(tot)}㎡, 기준 ${nf(TRAFFIC[u])}㎡`); else if (ret >= TRAFFIC.retail) add("need", "교통영향평가", `상업시설 연면적 ${nf(ret)}㎡, 기준 ${nf(TRAFFIC.retail)}㎡`);
    if (o.far + (o.bArea || 0) >= 100000) add("need", "환경영향평가(서울)", `연면적 ${nf(o.far + (o.bArea || 0))}㎡, 기준 100,000㎡`);
    if (["office", "officetel"].includes(u) && tot >= 25000 || ret >= 15000) add("need", "과밀부담금(서울)", u === "officetel" && ret < 15000 ? "업무시설 25,000㎡ 이상. 오피스텔에 붙는지는 확인 필요" : "업무 25,000㎡ 또는 판매 15,000㎡ 이상");
    if (["office", "officetel", "hotel"].includes(u) || ret) if (o.far >= 5000) add("need", "공개공지", `업무·판매·숙박 5,000㎡ 이상이라 둬야 함. 서울은 대지의 10%, 폭 ${PLAZA_W}m 이상. ${o.openArea ? `이 안은 ${o.open.map(x => x.kind).join(", ")} ${nf(o.openArea)}㎡(대지의 ${o.openPct.toFixed(1)}%)${o.openPct < 10 ? "로 모자랄 수 있음" : ""}` : "이 안에는 따로 잡아 둔 자리가 없음"}`);
    if (u === "datacenter") { const q = powerOf(tot, Object.assign({}, ECON.datacenter, ((e || {}).by || {}).datacenter)); o.mw = q.mw; if (q.mw >= 10) add("need", "전력계통영향평가", `수전 약 ${nf(q.mw)}MW, 기준 10MW. ${q.cap && q.cap < q.area ? `면적으로는 약 ${nf(q.area)}MW까지 담지만 전력 한도 ${nf(q.cap)}MW에서 멈춤` : "면적보다 전력이 먼저 한도가 될 수 있음"}`); }
    if (u === "senior") { add(o.units >= 30 ? "ok" : "bad", "노인복지주택 세대수", `${nf(o.units)}세대, 기준 30세대 이상`); add(S.tower.unitArea >= 20 ? "need" : "bad", "노인복지주택 시설", "침실 20㎡ 이상, 식당·의료·체력단련실 등 공용시설을 갖춰야 함"); add("need", "주차 기준 확인", `면적 기준(200㎡당 1대)으로 ${nf(o.cars)}대. 세대당 ${S.tower.unitArea <= 60 ? 0.2 : 0.3}대를 적용하면 본 용도는 ${nf(Math.ceil(o.units * (S.tower.unitArea <= 60 ? 0.2 : 0.3)))}대. 구청 확인 필요`); }
    if (S.mode !== "extend" && o.mech) add("need", "주차 방식", `대지가 작아 자주식만으로는 지하 ${SELF_MAX}층을 넘으므로 기계식으로 봄(지하 바닥 ${MECH_M2}㎡에 1대, 추정). 조례가 기계식 비율이나 용도를 제한하는지 확인해야 함${o.bFloors > SELF_MAX ? `. 그래도 지하 ${o.bFloors}층이라 규모를 줄이거나 주차 완화를 검토해야 함` : ""}`);
    if (o.base && o.base.existing) add("need", "구조 확인", "기존 기둥·기초의 여유와 내진 성능은 구조기술사 검토가 있어야 함");
    return out;
  }

  /** 입면: 바깥 법선 n 쪽에서 본 면들을 뒤에서 앞 순서로. x 는 화면 오른쪽 좌표 */
  function elevation(o, n) {
    const r = [-n[1], n[0]], X = p => p[0] * r[0] + p[1] * r[1], Z = p => p[0] * n[0] + p[1] * n[1], out = [];
    const add = (p, z0, z1, extra) => p.forEach((a, i) => { const b = p[(i + 1) % p.length], l = Math.hypot(b[0] - a[0], b[1] - a[1]), k = ((b[1] - a[1]) * n[0] - (b[0] - a[0]) * n[1]) / l; if (k > 0.05) out.push(Object.assign({ x0: Math.min(X(a), X(b)), x1: Math.max(X(a), X(b)), z0, z1, len: l, k, depth: (Z(a) + Z(b)) / 2 }, extra)); });
    if (o.base) partsOf(o.base).forEach(q => q.loops.forEach(l => add(l, 0, o.base.top, { base: true, floors: o.base.floors })));
    o.towers.forEach((t, i) => t.groups.forEach(g => add(corners(g.w), g.z0, g.z1, { tower: i, floors: g.n })));
    return out.sort((a, b) => a.depth - b.depth);
  }

  /** 직선(p, 방향 d)이 다각형을 지나는 구간들 */
  function cut(poly, p, d) {
    const ts = [];
    for (let i = 0; i < poly.length; i++) { const a = poly[i], b = poly[(i + 1) % poly.length], sa = d[0] * (a[1] - p[1]) - d[1] * (a[0] - p[0]), sb = d[0] * (b[1] - p[1]) - d[1] * (b[0] - p[0]); if ((sa > 0) === (sb > 0)) continue; const k = sa / (sa - sb), q = [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k]; ts.push((q[0] - p[0]) * d[0] + (q[1] - p[1]) * d[1]); }
    ts.sort((a, b) => a - b); const out = []; for (let i = 0; i + 1 < ts.length; i += 2) out.push([ts[i], ts[i + 1]]); return out;
  }

  /** 맨 아래층 동의 기둥(벽식이면 내력벽)의 윤곽 */
  const towerColumns = o => o.towers.flatMap(x => x.groups.filter(g => g.f0 === 0).flatMap(g => [...g.st.cols.map(c => box(g.w, c.u, c.v, g.st.size)), ...g.st.walls.map(r => localRect(g.w, r))]));
  /** 지하 기둥: 동 아래는 동의 기둥이 그대로 내려오고, 나머지는 주차 모듈에 맞춘 기둥 */
  function basementColumns(S, o) {
    if (!S.basement.cols || S.mode === "extend") return []; const feet = o.towers.flatMap(x => x.groups.filter(g => g.f0 === 0).map(g => corners(g.w)));
    return [...S.basement.cols.filter(c => !feet.some(q => inside(centroid(c), q)) && !(o.bCores || []).some(q => polyDist(c, q) < 0.1)), ...towerColumns(o)];
  }

  /** 한 층의 기둥과 내력벽(대지 좌표, m). floor: 1, 2, … 또는 "B1". 반환 { columns: [{ x, y, size, angle }], walls: [[[x, y] × 4]] } */
  function columnsAt(S, o, floor) {
    const out = { columns: [], walls: [] }, quad = q => { const c = centroid(q), l = Math.hypot(q[1][0] - q[0][0], q[1][1] - q[0][1]); out.columns.push({ x: c[0], y: c[1], size: l, angle: Math.atan2(q[1][1] - q[0][1], q[1][0] - q[0][0]) }); };
    const wing = g => { for (const c of g.st.cols) { const p = at(g.w, c.u, c.v); out.columns.push({ x: p[0], y: p[1], size: g.st.size, angle: g.w.a }); } for (const r of g.st.walls) out.walls.push(localRect(g.w, r)); }, low = o.towers.flatMap(x => x.groups.filter(g => g.f0 === 0));
    if (String(floor)[0] === "B") { if (S.mode === "extend") return out; const n = low.reduce((s, g) => s + g.st.cols.length + g.st.walls.length, 0), all = basementColumns(S, o); all.slice(0, all.length - n).forEach(quad); low.forEach(wing); return out; }
    const up = o.region === "on" && o.base ? o.base.floors : 0, f = +floor;
    if (o.base && f <= o.base.floors) { baseColumns(S, o).forEach(quad); if (up && !o.base.existing) low.forEach(wing); if (up) return out; }
    for (const x of o.towers) for (const g of x.groups) if (f > up + g.f0 && f <= up + g.f0 + g.n) wing(g);
    return out;
  }

  // ── DXF ───────────────────────────────────────────────
  const LAYERS = { SITE: 1, SETBACK: 2, PODIUM: 3, EXISTING: 8, SLAB: 9, UNIT: 4, CORE: 6, HALL: 253, COLUMN: 7, PARKING: 5, BASEMENT: 252, MASS: 4 };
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
    if (o.base) { const lay = o.base.existing ? "EXISTING" : "PODIUM"; for (const l of partsOf(o.base).flatMap(q => q.loops)) { for (let i = 0; i <= o.base.floors; i++) poly(lay, l, i * o.base.fh); walls(lay, l, 0, o.base.top); } for (const q of o.base.open || []) poly("OPEN_SPACE", q.poly, 0); }
    o.towers.forEach(t => t.groups.forEach(q => {
      const c = corners(q.w); walls("MASS", c, q.z0, q.z1); face("MASS", c.map(v => [...v, q.z1]));
      for (let i = 0; i <= q.n; i++) poly("SLAB", c, q.z0 + i * q.fh);
      for (let i = 0; i < q.n; i++) for (const [lay, rs] of [["UNIT", q.plan.units], ["CORE", q.plan.cores], ["HALL", q.plan.halls]]) for (const r of rs) poly(lay, localRect(q.w, r), q.z0 + i * q.fh);
      for (let i = 0; i < q.n; i++) { for (const c of q.st.cols) poly("COLUMN", box(q.w, c.u, c.v, q.st.size), q.z0 + i * q.fh); for (const r of q.st.walls) poly("COLUMN", localRect(q.w, r), q.z0 + i * q.fh); }
      for (const r of q.plan.cores) walls("CORE", localRect(q.w, r), 0, q.z1 + 3);
    }));
    if (o.bFloors && S.basement.poly && o.stallPolys) for (let i = 1; i <= o.bFloors; i++) { poly("BASEMENT", S.basement.poly, -i * 3.6); for (const s of o.stallPolys) poly("PARKING", s, -i * 3.6); for (const c of basementColumns(S, o)) poly("COLUMN", c, -i * 3.6); }
    if (o.base && !o.base.existing) for (let i = 0; i < o.base.floors; i++) { for (const c of baseColumns(S, o)) poly("COLUMN", c, i * o.base.fh); if (o.region === "on") for (const c of towerColumns(o)) poly("COLUMN", c, i * o.base.fh); }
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
    prism(S.site.poly, -0.5, 0); if (o.base) partsOf(o.base).forEach(q => prism(q.poly, 0, o.base.top));
    o.towers.forEach(t => t.groups.forEach(g => { prism(corners(g.w), g.z0, g.z1); if (g.z1 >= t.z) g.plan.cores.forEach(c => prism(localRect(g.w, c), g.z1, g.z1 + 3)); }));
    L.push("endsolid massing"); return L.join("\n") + "\n";
  }
  /** DXF 에서 가장 큰 닫힌 폴리라인을 대지 경계로 읽는다 */
  /** 닫힌 폴리라인에서 대지 윤곽을 읽는다. 대지면적(area_m2)을 알면 도면틀이나 건물선이 아니라 면적이 맞는 선을 고르고 단위(m, cm, mm)도 면적으로 맞춘다 */
  function readDxf(text, area_m2) {
    const ls = text.split(/\r\n|\r|\n/), out = []; let cur = null, vert = null, type = "", x = null;
    const end = () => { if (cur && cur.length > 2) out.push(cur); cur = null; };
    for (let i = 0; i + 1 < ls.length; i += 2) {
      const c = parseInt(ls[i].trim(), 10), v = ls[i + 1].trim();
      if (c === 0) { if (v === "VERTEX") { type = "V"; } else { if (type !== "S") end(); type = v === "LWPOLYLINE" ? "L" : v === "POLYLINE" ? "P" : v === "SEQEND" ? "S" : ""; if (type === "L" || type === "P") cur = []; } vert = null; if (v === "SEQEND") end(); continue; }
      if (cur && (type === "L" || type === "V")) { if (c === 10) x = parseFloat(v); else if (c === 20 && x != null) { cur.push([x, parseFloat(v)]); x = null; } }
    }
    end();
    const miss = p => [1, 0.01, 0.001].map(k => [Math.abs(Math.log(Math.abs(area(p)) * k * k / area_m2)), k]).sort((a, b) => a[0] - b[0])[0]; // 면적이 얼마나 어긋나는지와 그때의 단위
    let best = null; for (let p of out) { p = p.filter((v, i) => { const q = p[(i + 1) % p.length]; return Math.hypot(v[0] - q[0], v[1] - q[1]) > 1e-6; }); if (p.length > 2 && (!best || (area_m2 > 0 ? miss(p)[0] < miss(best)[0] : Math.abs(area(p)) > Math.abs(area(best))))) best = p; }
    if (!best) return null;
    const xs = best.map(p => p[0]), ys = best.map(p => p[1]), span = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)), k = area_m2 > 0 ? miss(best)[1] : span > 3000 ? 0.001 : 1; // 3km 넘으면 mm 도면
    const cx = (Math.max(...xs) + Math.min(...xs)) / 2, cy = (Math.max(...ys) + Math.min(...ys)) / 2;
    return ccw(best.map(p => [(p[0] - cx) * k, (p[1] - cy) * k]));
  }

  const api = { OPEN_DUTY, tidy, PODS, partsOf, podiums, clip, onBase, whyNone, USES, ECON, COST, feas, checks, zoneRule, grossOf, shareOf, areaOf, baseParts, baseUse, zoneRules, powerOf, careGuess, CARE, structure, frame, baseColumns, basementColumns, towerColumns, columnsAt, colBox: box, SPAN, elevation, MAX_FLOORS, PARK_M2, perUnitCars, area, ccw, centroid, inside, inset, insetTo, fits, polyDist, corners, localRect, axes, at, cut, daylightSetback, northOk, daylightMaxH, windowMaxH, facing, pairGap, hitBox, replan, heightAt, envelope, floorPlan, shapes, sunDirs, exposure, prepare, evaluate, search, searchAll, rank, dxf, stl, triangles, readDxf, longest };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.Massing = api;
})(typeof self !== "undefined" ? self : this);
