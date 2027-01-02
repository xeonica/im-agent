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
  /** 두 다각형이 lim 보다 가까운가. 둘레 상자만으로 먼 것이 분명하면 변끼리 재지 않는다(답은 polyDist(p, q) < lim 과 같다) */
  function within(p, q, lim) {
    let a = Infinity, b = -Infinity, c = Infinity, d = -Infinity, e = Infinity, f = -Infinity, g = Infinity, h = -Infinity;
    for (const z of p) { if (z[0] < a) a = z[0]; if (z[0] > b) b = z[0]; if (z[1] < c) c = z[1]; if (z[1] > d) d = z[1]; }
    for (const z of q) { if (z[0] < e) e = z[0]; if (z[0] > f) f = z[0]; if (z[1] < g) g = z[1]; if (z[1] > h) h = z[1]; }
    return !(e - b > lim || a - f > lim || g - d > lim || c - h > lim) && polyDist(p, q) < lim;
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
  const COR = 2, CORE_W = 9.8, END_W = 6.4, AC = 6.4, APT_K = 0.84, STRIP = 1.5, LOBBY = 2.4; // 복도 2m: 벽을 뺀 유효너비 1.8m. 코어 폭 9.8m: 계단 2.8m와 승강기 세 대 자리(추정). AC: 공동주택 코어 폭. STRIP: 바깥 세대로 가는 편복도
  /** 코어가 차지하는 방 칸 수. 코어 벽을 방 경계선에 맞춰야 기둥과 벽이 한 줄에 선다 */
  const coreN = (w, c = CORE_W) => Math.max(1, Math.ceil(c / w - 0.3)), endN = w => Math.max(1, Math.round(END_W / w));
  /** 공동주택 한 코어 묶음의 세대 폭: 바깥 세대는 깊이 전부, 안쪽 세대는 편복도 뒤까지 쓴다. */
  const aptMod = (A, D, k) => { const o = A / APT_K / D, i = A / APT_K / (D - STRIP), n = Math.max(0, k - 2); return { o, i, n, w: k > 2 ? 2 * o + n * i : k * o }; };
  // END_W: 한쪽 복도형의 끝에 두는 코어 폭
  /** 직통계단 2개소 기준이 되는 층 바닥면적(㎡, 건축법 시행령 제34조제2항) */
  const TWO_M2 = { hotel: 200, senior: 200, retail: 200, community: 200, officetel: 300, housing: 300 }, twoM2 = use => TWO_M2[use] || 400, ES = 3; // ES: 복도 끝 계단실 폭
  /** 계단 두 곳을 코어의 대각 모서리에 둘 때, 문 사이가 평면 대각선의 1/3 이상이 되는 코어 한 변 */
  const ringCore = ud => { let c = 9.6; while (Math.hypot(c - 1.6, c) < (c + 2 * COR + 2 * ud) * Math.SQRT2 / 3 + 0.3) c += 0.2; return c; };
  /** 소형 평면(대지 1,500㎡ 미만): 계단 2.8m와 승강기 한 대를 나란히 둔 코어 폭, 층고 4.5m 까지 계단이 들어가는 코어 깊이(추정 — 확인 필요). SCD_VEST: 지하가 400㎡ 를 넘어 부속실이 필요할 수 있는 대지 */
  const SCW = 4.9, SCD = 5.9, SCD_VEST = 7.4, SMALL_SITE = 1500, TINY_SITE = 600;
  const SELF_MAX = 6, MECH_M2 = 20; // 자주식으로 지하 6층을 넘으면 기계식으로 본다. 기계식은 지하 바닥 20㎡에 1대(승강로·전면공간 포함, 추정 — 확인 필요)
  /** 동 형식별 평면 치수 후보 */
  /** S 가 있으면 대지 크기에 맞춘 큰 한 덩어리(box)와 ㄷ자형도 만든다. 데이터센터·오피스처럼 바닥이 넓을수록 좋은 용도에 쓴다 */
  /** 작은 대지의 한 동짜리 평면. 층 바닥이 계단 두 곳 기준보다 작은 것만 만든다. lay: s 한쪽 복도, f 방 두 줄, c 코어 양옆 두 집, o 트인 바닥 */
  function smallShapes(t, cd, ks = [1, 0.88]) { // ks: 좁은 대지에 맞춰 방을 줄이는 비율(추정). 400㎡ 미만 대지는 코어 깊이 5m 짜리도 쓴다(층고 3.5m 까지 계단이 들어간다)
    const p = USES[t.use].plan, A = t.unitArea, out = [], seen = new Set(), net = p === "apt" ? APT_K : p === "corridor" ? 0.92 : 0.94;
    const add = (lay, L, D, n) => { const k = lay + L.toFixed(1) + D.toFixed(1); if (seen.has(k) || D > 15 || L > 22 || Math.max(L, D) > 3 * Math.min(L, D) || (L * D - SCW * cd) * net >= twoM2(t.use)) return; seen.add(k); out.push({ form: "tower", wings: [{ u: 0, v: 0, L, D, r: 0, kind: "bar", small: lay, n, cd }] }); };
    if (p === "corridor") {
      for (const ud of [cd, Math.max(cd, Math.min(unitDepth(A), A / 0.92 / 3.2))]) for (const k of ks) for (const n of A >= 40 ? [1, 2, 3, 4] : [2, 3, 4]) add("s", SCW + n * Math.max(3.2, A * k / 0.92 / ud), ud + COR, n);
      const cw = Math.max(SCW, A / 0.92 / 8), fd = Math.max(5, A / 0.92 / cw), bd = Math.max(cd, fd);
      for (const n of [2, 3, 4]) add("f", n * cw, fd + COR + bd, n);
    }
    if (p === "apt" || p === "corridor" && A >= 24) for (const k of p === "apt" ? [1] : ks) for (const D of p === "apt" ? [9, 10, 11.5] : [cd + COR, 9]) { const x = A * k / net / D; if (x >= 3.6) add("c", SCW + 2 * x, D, 2); }
    if (p === "open") for (const D of [cd + 1.6, 9, 11, 13]) for (const L of [9, 11, 13, 15, 18]) if (L >= D && D >= cd + 1.5) add("o", L, D, 1);
    return out;
  }
  function shapes(t, S) {
    if (S && S.siteArea < SMALL_SITE && t.forms.includes("tower")) return (S.stacked ? [] : shapes0(t, S)).concat(smallShapes(t, S.siteArea < 480 ? SCD : SCD_VEST), S.siteArea < 400 ? smallShapes(t, USES[t.use].plan === "open" ? 5.5 : 5, [1, 0.88, 0.72]) : []); return shapes0(t, S);
  }
  function shapes0(t, S) {
    // 바닥이 깊은 주자산에 방이 늘어선 자산(호텔 등)을 섞으면 두 자산이 다 들어가는 얕은 바닥을 쓴다
    const thin = USES[t.use].plan === "open" && (t.mix || []).find(q => USES[q.use].plan === "corridor"); if (thin) t = Object.assign({}, t, { use: thin.use, unitArea: thin.unitArea });
    const p = USES[t.use].plan, out = [], A = t.unitArea;
    const add = (form, wings) => out.push({ form, wings });
    const bar = (L, D) => [{ u: 0, v: 0, L, D, r: 0, kind: "bar" }];
    const ell = (L, D, M) => [{ u: 0, v: 0, L, D, r: 0, kind: "bar", joint: 1 }, { u: L / 2 - D / 2, v: -(D / 2 + M / 2), L: M, D, r: 1, kind: "bar", tail: 1 }];
    const want = f => t.forms.includes(f);
    if (p === "corridor") {
      const D = 2 * unitDepth(A) + COR, w = A / 0.92 / unitDepth(A);
      for (const n of [8, 12, 16, 20]) { const L = (n + coreN(w, t.coreW) * (n > 14 ? 2 : 1)) * w; if (L <= 90 && L > D) { if (want("bar")) add("bar", bar(L, D)); if (want("ell") && n < 18) add("ell", ell(L, D, 5 * w)); } }
      if (S && S.siteArea < 3000) for (const n of [2, 3, 4, 5, 6]) if (want("bar")) add("bar", bar((n + coreN(w, t.coreW)) * w, D)); // 작은 대지
      if (S && S.siteArea < 6000 && want("slab")) for (const n of [2, 3, 4, 5, 6, 8]) add("slab", [{ u: 0, v: 0, L: (n + endN(w)) * w, D: unitDepth(A) + COR, r: 0, kind: "bar", single: 1 }]); // 한쪽 복도: 얕은 대지에도 들어가고 방이 모두 한 방향을 본다
      if (S && S.siteArea < 3000 && want("tower")) { const c = ringCore(unitDepth(A)), S0 = c + 2 * COR + 2 * unitDepth(A); add("tower", [{ u: 0, v: 0, L: S0, D: S0, r: 0, kind: "ring", core: c }]); }
      if (want("tower")) for (const c of [ringCore(unitDepth(A)), ringCore(unitDepth(A)) + 2]) { const S = c + 2 * COR + 2 * unitDepth(A); add("tower", [{ u: 0, v: 0, L: S, D: S, r: 0, kind: "ring", core: c }]); }
    } else if (p === "apt") {
      const D = A <= 60 ? 11 : 12.5, w = A / APT_K / D, k = t.combo || 4, mod = aptMod(A, D, k).w + AC;
      for (const n of [1, 2, 3]) { if (n * mod > 95) continue; if (want("bar") && n * mod > 18) add("bar", bar(n * mod, D)); if (want("ell")) { add("ell", ell(n * mod, D, 2 * w + 6)); } }
      if (want("tower")) { const d = Math.max(8, Math.sqrt(A) * 1.05), wa = A / 0.84 / d; add("tower", [{ u: 0, v: 0, L: 2 * wa + 6.5, D: 2 * d, r: 0, kind: "quad" }]); }
    } else {
      const big = p === "hall";
      for (const [L, D] of big ? [[60, 36], [72, 42], [90, 48]] : [[42, 24], [54, 26], [66, 28]]) if (want("bar")) add("bar", bar(L, D));
      if (big && S && S.siteArea < 9000) for (const [L, D] of [[36, 28], [42, 30], [48, 30], [54, 32], [66, 30]]) if (want("bar")) add("bar", bar(L, D)); // 작거나 꺾인 대지의 데이터센터(추정)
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
        for (const l of [0.65, 0.85]) { const L = m6(side * l), D = big ? 36 : 22, T = m6(side * 0.3); if (want("u") && L - 2 * D >= 14 && T >= 12 && L * D + 2 * T * D <= room) add("u", [Object.assign(ell(L, D, T)[0], { joint: 2 }), ell(L, D, T)[1], { u: -(L / 2 - D / 2), v: -(D / 2 + T / 2), L: T, D, r: 1, kind: "bar", tail: 1 }]); }
      }
    }
    return out;
  }
  const unitDepth = A => A <= 22 ? 6.6 : A <= 35 ? 7.8 : A <= 60 ? 9 : 10.5;

  /** 북쪽 일조 때문에 깎인 층은 원래 층의 구획을 그대로 두고 깎인 만큼만 잘라 낸다(벽·기둥·코어가 위아래로 이어진다). 코어가 잘리면 bad */
  function floorPlan(w, t) {
    if (!w.ref) return planOf(w, t); const p0 = planOf(w.ref, t), [U, V] = axes(w), dx = w.x - w.ref.x, dy = w.y - w.ref.y, du = dx * U[0] + dy * U[1], dv = dx * V[0] + dy * V[1], h = w.L / 2, d = w.D / 2, k = p0.k, apt = USES[t.use].unitWord;
    const clipR = r => Object.assign({}, r, { u0: Math.max(-h, r.u0 - du), u1: Math.min(h, r.u1 - du), v0: Math.max(-d, r.v0 - dv), v1: Math.min(d, r.v1 - dv) }), good = r => r.u1 - r.u0 > 0.05 && r.v1 - r.v0 > 0.05;
    const out = { cores: p0.cores.map(clipR), halls: p0.halls.map(clipR).filter(good), units: p0.units.map(clipR).filter(good), excl: 0, back: p0.back, k };
    if (out.cores.some((c, i) => Math.abs((c.u1 - c.u0) * (c.v1 - c.v0) - (p0.cores[i].u1 - p0.cores[i].u0) * (p0.cores[i].v1 - p0.cores[i].v0)) > 0.01)) out.bad = true;
    if (apt) for (const r of out.units.filter(r => r.u1 - r.u0 < 3)) { const q = out.units.find(x => x !== r && Math.abs(x.v0 - r.v0) < EPS && Math.abs(x.v1 - r.v1) < EPS && x.u1 - x.u0 >= 3 && (Math.abs(x.u1 - r.u0) < EPS || Math.abs(x.u0 - r.u1) < EPS)); if (!q) continue; q.u0 = Math.min(q.u0, r.u0); q.u1 = Math.max(q.u1, r.u1); out.units.splice(out.units.indexOf(r), 1); } // 좁아진 끝 방은 옆방에 합친다
    for (const r of out.units) out.excl += (r.u1 - r.u0) * (r.v1 - r.v0) * k; return out;
  }
  /** 한 층의 구획: 코어, 복도, 유닛(지역좌표 직사각형). excl = 전용(임대)면적 */
  function planOf(w, t) {
    const p = USES[t.use].plan, h = w.L / 2, d = w.D / 2, kx = p === "apt" ? APT_K : p === "corridor" ? 0.92 : p === "hall" ? 0.8 : 0.94, out = { cores: [], halls: [], units: [], excl: 0, back: 1, k: kx };
    const back = (Math.cos(w.a) >= 0 ? 1 : -1) * (t.coreS ? -1 : 1); // 코어는 북쪽 면에 둔다. 정북 일조로 위층이 깎이는 대지에서는 깎이지 않는 남쪽에 둔다
    out.back = back;
    const R = (u0, u1, v0, v1) => ({ u0: Math.min(u0, u1), u1: Math.max(u0, u1), v0: Math.min(v0, v1), v1: Math.max(v0, v1) });
    const sz = r => (r.u1 - r.u0) * (r.v1 - r.v0), unit = r => { if (r.u1 - r.u0 < 0.05 || r.v1 - r.v0 < 0.05) return; out.units.push(r); out.excl += sz(r) * kx; };
    const cells = (a, b, wd) => Math.floor((b - a) / wd + 0.02), row = (a, b, v0, v1, n) => { for (let i = 0; i < n; i++) unit(R(a + (b - a) * i / n, a + (b - a) * (i + 1) / n, v0, v1)); }, col = (u0, u1, a, b, n) => { for (let i = 0; i < n; i++) unit(R(u0, u1, a + (b - a) * i / n, a + (b - a) * (i + 1) / n)); };
    if (w.small) return smallPlan();
    if (w.kind === "quad") { // 가운데 홀을 사이에 두고 승강기 쪽과 계단 쪽 코어가 마주 본다. 네 세대 모두 홀에서 들어간다
      const c = 3.25, g = LOBBY / 2;
      out.cores.push(R(-c, c, g, d), R(-c, c, -d, -g)); out.halls.push(R(-c, c, -g, g));
      for (const q of [-1, 1]) for (const s of [-1, 1]) unit(R(s * c, s * h, 0, q * d));
      return out;
    }
    if (w.kind === "ring") {
      const c = w.core / 2, cv = Math.min(c, d - (d > c + 6 ? 6 : 3)), g = p === "corridor" ? COR : 0;
      out.cores.push(R(-c, c, -cv, cv));
      if (p === "corridor") { // 모서리·가운데·모서리로 나눠 방 경계와 기둥 열을 복도 벽에 맞춘다. 위아래 복도는 끝 방 문 앞까지 간다
        const wd = t.unitArea / 0.92 / Math.max(4, h - c - g), a = c + g, nc = Math.max(1, cells(a, h, wd)), nm = Math.max(1, Math.round(2 * a / wd)), e = Math.min(h, a + (h - a) * (nc - 1) / nc + 1.2), ns = Math.max(1, Math.round(2 * cv / wd));
        for (const s of [1, -1]) { out.halls.push(R(-e, e, s * cv, s * a)); for (const [x, y, n] of [[-h, -a, nc], [-a, a, nm], [a, h, nc]]) row(x, y, s * a, s * d, n); col(s * a, s * h, -cv, cv, ns); out.halls.push(R(s * c, s * a, -cv, cv)); if (h - e > 0.1) for (const q of [1, -1]) out.halls.push(Object.assign(R(s * e, s * h, q * cv, q * a), { store: 1 })); }
      } else for (const r of [R(-h, h, cv, d), R(-h, h, -d, -cv), R(-h, -c, -cv, cv), R(c, h, -cv, cv)]) unit(r);
      return out;
    }
    if (p === "corridor") {
      if (w.single) { // 한쪽 복도: 한 면에 복도, 끝에 코어
        const q = back, vc = q * (d - COR), es = (w.L - END_W) * (w.D - COR) >= twoM2(t.use), wd = t.unitArea / 0.92 / Math.max(4, w.D - COR), N = Math.max(2, cells(-h, h, wd)), m = w.L / N, x = h - Math.min(N - 1, endN(m)) * m; out.halls.push(R(-h, h, vc, q * d)); out.cores.push(Object.assign(R(x, h, -q * d, vc), { one: 1 })); const n = Math.round((x + h) / m), k = m < ES - 0.1 ? 2 : 1; if (!es || n <= k) { row(-h, x, -q * d, vc, n); return out; } const e = k * m > 4.6 ? ES : k * m; out.cores.push(Object.assign(R(-h, -h + e, -q * d, vc), { st: 1 })); if (e < k * m - 0.05) out.halls.push(Object.assign(R(-h + e, -h + k * m, -q * d, vc), { store: 1 })); row(-h + k * m, x, -q * d, vc, n - k); return out;
      }
      const g = COR / 2, wd = t.unitArea / 0.92 / Math.max(4, d - g);
      // 복도 끝 계단: 방 한 칸(좁으면 두 칸)을 계단실로 쓰고, 칸이 넓으면 남는 자리는 공용 창고로 둔다. 방이 시작되는 칸 번호를 돌려준다
      const endStair = (x, dir, m, q0, q1) => { const k = m < ES - 0.1 ? 2 : 1, wide = k * m > 4.6, e = x + dir * (wide ? ES : k * m); out.cores.push(Object.assign(R(x, e, q0, q1), { st: 1 })); if (wide) out.halls.push(Object.assign(R(e, x + dir * k * m, q0, q1), { store: 1 })); return k; };
      if (w.tail) { out.halls.push(R(-h, h, -g, g)); const n = Math.max(1, cells(-h, h, wd)); row(-h, h, g, d, n); row(-h, h, -d, -g, n); return out; }
      out.halls.push(R(-h, h, -g, g));
      if (w.joint) { // ㄱ자: 꺾이는 자리 안쪽에 코어 두 쪽을 두고 그 사이로 날개 복도를 잇는다
        const x = h - 2 * d, m = h - d, n = Math.max(1, cells(-h, x, wd)); row(-h, x, g, d, n); { const m1 = (x + h) / n, k = n > 2 ? endStair(-h, 1, m1, -d, -g) : 0; row(-h + k * m1, x, -d, -g, n - k); } for (const [a, b] of [[x, m - g], [m + g, h]]) { row(a, b, g, d, Math.max(1, cells(a, b, wd))); out.cores.push(R(a, b, -d, -g)); } const last = out.units.filter(r => r.v0 > 0 && r.u1 <= m - g + EPS).pop(), next = out.units.find(r => r.v0 > 0 && r.u0 >= m + g - EPS); out.excl += (m - last.u1 + next.u0 - m) * (d - g) * kx; last.u1 = m; next.u0 = m; out.halls.push(R(m - g, m + g, -d, -g)); return out;
      }
      const N = Math.max(2, cells(-h, h, wd)), m = w.L / N, nc = Math.min(N - 1, coreN(m, t.coreW)), side = back, X = i => -h + i * m, two = w.L > 60 && N >= 4 * nc, at0 = two ? [Math.round(N / 4 - nc / 2), N - nc - Math.round(N / 4 - nc / 2)] : [Math.floor((N - nc) / 2)];
      row(-h, h, -side * g, -side * d, N); let a = 0; const net = w.L * (w.D - COR) - nc * m * (d - g), es = !two && net >= twoM2(t.use) && N - at0[0] - nc > (m < ES - 0.1 ? 1 : 0); for (const i of at0) { out.cores.push(Object.assign(R(X(i), X(i + nc), side * g, side * d), two || es ? { one: 1 } : {})); row(X(a), X(i), side * g, side * d, i - a); a = i + nc; } const k = es ? endStair(h, -1, m, side * g, side * d) : 0; row(X(a), X(N - k), side * g, side * d, N - k - a); return out;
    }
    if (p === "apt") { // 코어 앞 승강기홀. 안쪽 세대는 홀에서, 바깥 세대는 편복도로 들어간다
      const k = w.tail ? 2 : (t.combo || 4), q = aptMod(t.unitArea, w.D, k), n = w.tail ? 1 : Math.max(1, Math.floor(w.L / (q.w + AC) + 0.02)), m = w.L / n, f = (m - AC) / q.w, b = y => back * y;
      for (let i = 0; i < n; i++) {
        const a = -h + i * m, left = Math.ceil(q.n / 2), c = a + (k > 2 ? q.o + left * q.i : Math.ceil(k / 2) * q.o) * f, e = c + AC, in0 = a + q.o * f, in1 = a + m - q.o * f;
        if (k > 2) { unit(R(a, in0, -d, d)); for (let j = 0; j < left; j++) unit(R(in0 + j * q.i * f, in0 + (j + 1) * q.i * f, b(-d), b(d - STRIP))); for (let j = 0; j < q.n - left; j++) unit(R(e + j * q.i * f, e + (j + 1) * q.i * f, b(-d), b(d - STRIP))); unit(R(in1, a + m, -d, d)); out.halls.push(R(in0, in1, b(d - STRIP), b(d)), R(c, e, b(d - STRIP - LOBBY), b(d - STRIP))); out.cores.push(R(c, e, b(-d), b(d - STRIP - LOBBY))); }
        else { for (let j = 0; j < k; j++) { const x = j < Math.ceil(k / 2) ? a + j * q.o * f : e + (j - Math.ceil(k / 2)) * q.o * f; unit(R(x, x + q.o * f, -d, d)); } out.halls.push(R(c, e, b(d - LOBBY), b(d))); out.cores.push(R(c, e, b(-d), b(d - LOBBY))); }
      }
      return out;
    }
    function smallPlan() { // 작은 대지: 계단 하나와 승강기 한 대
      const B = back, f = B > 0 ? "v1" : "v0", core = (u0, u1, v0, v1, side) => out.cores.push(Object.assign(R(u0, u1, v0, v1), { one: 1, front: side })), V = y => B * y, flip = f === "v1" ? "v0" : "v1";
      if (w.small === "o") { const v0 = Math.max(-d, d - w.cd), x = h - SCW; core(x, h, V(v0), V(d), flip); unit(R(-h, h, V(-d), V(v0))); unit(R(-h, x, V(v0), V(d))); return out; }
      if (w.small === "f") { const m = w.L / w.n, bd = Math.max(w.cd, (w.D - COR) / 2), v1 = d - bd, v0 = v1 - COR, x = h - m; if (p === "open") { unit(R(-h, h, V(-d), V(v1))); unit(R(-h, x, V(v1), V(d))); core(x, h, V(v1), V(d), flip); return out; } out.halls.push(R(-h, h, V(v0), V(v1))); row(-h, h, V(-d), V(v0), w.n); row(-h, x, V(v1), V(d), w.n - 1); core(x, h, V(v1), V(d), flip); return out; }
      const v = d - COR, all = p === "open"; // 아래층 상가처럼 트인 층은 코어만 같은 자리에 두고 나머지를 하나로 쓴다
      if (all && w.small === "c") { const x = SCW / 2; core(-x, x, V(-d), V(v), f); unit(R(-h, h, V(v), V(d))); unit(R(-h, -x, V(-d), V(v))); unit(R(x, h, V(-d), V(v))); return out; }
      if (all) { const x = h - SCW; core(x, h, V(-d), V(v), f); unit(R(-h, h, V(v), V(d))); unit(R(-h, x, V(-d), V(v))); return out; }
      if (w.small === "c") { const x = SCW / 2; out.halls.push(R(-x, x, V(v), V(d))); core(-x, x, V(-d), V(v), f); unit(R(-h, -x, -d, d)); unit(R(x, h, -d, d)); return out; }
      const x = h - SCW; out.halls.push(R(-h, h, V(v), V(d))); core(x, h, V(-d), V(v), f); row(-h, x, V(-d), V(v), w.n); return out;
    }
    const DCW = 2.4, ST = 3.6, stair = (u0, v0, v1) => out.cores.push(Object.assign(R(u0, u0 + ST, v0, v1), { st: 1 })); // 피난계단 한 개소 자리(추정)
    if (w.tail) { unit(R(-h, h - ST, -d, d)); stair(h - ST, -4, 4); out.halls.push(R(h - ST, h, -d, -4), R(h - ST, h, 4, d)); return out; } // 날개 끝에 계단
    // 기둥 칸을 먼저 나누고 코어 폭을 칸 수에 맞춘다. 코어 넓이는 깊이로 맞춘다
    const nb = Math.max(1, Math.round(w.L / (+t.span || SPAN[p])), Math.ceil(w.L / SPAN_MAX - EPS)), bay = w.L / nb, X = i => -h + i * bay, snap = (A, cd) => { const c = Math.max(1, Math.min(nb - 1 || 1, Math.round(A / cd / bay))); return [c, Math.max(7.3, Math.min(d * 1.1, A / (c * bay)))]; };
    if (w.L * w.D > (p === "hall" ? 3000 : 1900)) { // 큰 바닥: 코어를 둘로 나눠 양쪽에 둔다(계단까지 거리를 줄인다)
      const [nc, cd] = snap(0.08 * w.L * w.D, Math.min(d * 0.8, w.D > 60 ? 14 : 10)), v0 = d - cd, i0 = Math.max(0, Math.round(nb / 4 - nc / 2)), c = [[X(i0), X(i0 + nc)], [X(nb - i0 - nc), X(nb - i0)]], gaps = [[-h, c[0][0]], [c[0][1], c[1][0]], [c[1][1], h]].filter(q => q[1] - q[0] > 0.1);
      for (const [x, y] of c) out.cores.push(R(x, y, back * v0, back * d));
      if (p === "hall") { // 코어 맞은편 양 끝(길면 가운데도)에 피난계단
        const mid = w.L >= 72, parts = mid ? [[-h + ST, -ST / 2], [ST / 2, h - ST]] : [[-h + ST, h - ST]], f0 = -back * d, f1 = -back * (d - 8);
        for (const [x, y] of parts) { const n = Math.max(1, Math.round((y - x) / 24)), xs = [x]; for (let i = 1; i < n; i++) { const u = X(Math.round((x + (y - x) * i / n + h) / bay)); if (u > xs[xs.length - 1] + 6 && u < y - 6) xs.push(u); } xs.push(y); for (let i = 0; i + 1 < xs.length; i++) unit(R(xs[i], xs[i + 1], f0, back * (v0 - DCW))); }
        out.halls.push(Object.assign(R(-h, h, back * (v0 - DCW), back * v0), { cor: 1 })); // 데이터홀과 코어 사이 복도
        for (const u of [-h, h - ST, ...(mid ? [-ST / 2] : [])]) { stair(u, f0, f1); out.halls.push(R(u, u + ST, f1, back * (v0 - DCW))); }
        for (const [x, y] of gaps) out.halls.push(R(x, y, back * v0, back * d)); }
      else for (const r of [R(-h, h, -back * d, back * v0), ...gaps.map(([x, y]) => R(x, y, back * v0, back * d))]) unit(r);
      return out;
    }
    const [nc, cd] = snap(0.2 * w.L * w.D, Math.min(d * 0.8, 10)), v0 = d - cd, i0 = Math.floor((nb - nc) / 2), c0 = X(i0), c1 = X(i0 + nc);
    out.cores.push(R(c0, c1, back * v0, back * d));
    if (p === "hall") { // 데이터홀을 두 칸 이상으로 나누고 남는 자리는 전기·기계실
      const n = Math.max(2, Math.round(w.L / 24)), xs = [...new Set(Array.from({ length: n + 1 }, (_, i) => Math.round(nb * i / n)))].map(X); for (let i = 0; i + 1 < xs.length; i++) unit(R(xs[i], xs[i + 1], -back * d, back * (v0 - DCW)));
      out.halls.push(Object.assign(R(-h, h, back * (v0 - DCW), back * v0), { cor: 1 }));
      for (const [x, y] of [[-h, c0], [c1, h]]) if (y - x > 0.1) out.halls.push(R(x, y, back * v0, back * d));
    } else for (const r of [R(-h, h, -back * d, back * v0), R(-h, c0, back * v0, back * d), R(c1, h, back * v0, back * d)]) unit(r);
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
  /** 기둥 단면적(㎡): 받는 바닥 × 층수 × 하중 ÷ 13MPa. 구조계산이 아니라 자리를 잡기 위한 어림값 */
  const colArea = (trib, floors, hall) => trib * floors * (hall ? 20 : 13) / 13000, up10 = x => Math.ceil(x * 10 - 1e-6) / 10;
  /** 방 경계선 xs 가운데 span 에 가까운 간격으로 기둥 열을 고른다. 고정점(복도·코어 벽)은 지킨다 */
  function pick(xs, span, fixed) {
    const q = [...new Set(xs.map(x => Math.round(x * 1000) / 1000))].sort((a, b) => a - b), at = x => q.reduce((m, v, i) => Math.abs(v - x) < Math.abs(q[m] - x) ? i : m, 0), stop = [...new Set([0, ...fixed.map(at), q.length - 1])].sort((a, b) => a - b), out = [0];
    for (let i = 0; i + 1 < stop.length; i++) { const a = stop[i], b = stop[i + 1], n = b - a, L = q[b] - q[a], g = Math.min(n, Math.max(1, Math.round(L / span), Math.ceil(L / SPAN_MAX - EPS))), cutAt = m => Array.from({ length: m }, (_, k) => a + Math.round(n * (k + 1) / m)), wide = c => c.some((x, k) => q[x] - q[k ? c[k - 1] : a] > SPAN_MAX + EPS); let c = cutAt(g); for (let m = g + 1; wide(c) && m <= n; m++) c = cutAt(m); out.push(...c); } // 방 칸 수가 나누어떨어지지 않아 한 칸이 너무 넓어지면 더 나눈다
    return [...new Set(out)].map(i => q[i]);
  }
  /** 날개 하나의 구조: cols [{u, v, sx, sy}], walls [{u0, u1, v0, v1}], us·vs 는 기둥 열. 공동주택은 벽식으로 보고 세대 경계에 내력벽을 세운다 */
  function structure(w, plan, t, floors) {
    const p = USES[t.use].plan, h = w.L / 2, d = w.D / 2, out = { cols: [], walls: [], us: [], vs: [], size: 0 };
    if (p === "apt") {
      const seen = new Set(); for (const r of plan.units) for (const u of [r.u0, r.u1]) { const x = Math.max(-h + 0.1, Math.min(h - 0.1, u)), k = Math.round(x * 5) + "/" + Math.round(r.v0 * 5); if (!seen.has(k)) { seen.add(k); out.walls.push({ u0: x - 0.1, u1: x + 0.1, v0: r.v0, v1: r.v1 }); } }
      out.us = [...new Set(out.walls.map(r => Math.round((r.u0 + r.u1) * 500) / 1000))].sort((a, b) => a - b); out.vs = [-d + 0.15, d - 0.15]; return out;
    }
    const span = +t.span || SPAN[p], c = w.kind === "ring" ? plan.cores[0] : null, g = COR / 2, H = p === "corridor", hall = p === "hall", keep = [...plan.cores, ...(H ? plan.halls.filter(r => !r.store) : [])];
    if (H && w.small) { // 소형 평면: 방 경계 벽 안, 외벽과 복도 벽 뒤에만 세운다
      const q = plan.back, lay = w.small, A = colArea(Math.min(span, 8) * w.D / 2, floors, false), thin = Math.max(0.4, Math.min(0.6, up10(Math.sqrt(A / 2)))), long = Math.max(0.5, Math.min(1.2, up10(A / thin))), t2 = thin / 2, l2 = long / 2, us = lay === "c" ? [-h, -SCW / 2, SCW / 2, h] : [...new Set(plan.units.flatMap(r => [r.u0, r.u1]).concat([-h, h]).map(x => Math.round(x * 1000) / 1000))].sort((a, b) => a - b), c0 = plan.cores[0], hall = plan.halls.find(r => !r.store); out.size = long;
      const pu = u => lay === "c" && Math.abs(u) < h - 0.1 ? u + Math.sign(u) * t2 : Math.max(-h + t2, Math.min(h - t2, u)), put = (u, v) => { const k = { u, v, sx: thin, sy: long }; if (!keep.some(r => u > r.u0 - t2 + EPS && u < r.u1 + t2 - EPS && v > r.v0 - l2 + EPS && v < r.v1 + l2 - EPS)) out.cols.push(k); };
      const sel = lay === "s" ? pick([...us], span, [c0.u0]) : us, vs = lay === "c" ? [-d + l2, d - l2] : lay === "s" ? [-q * (d - l2), (q > 0 ? hall.v0 - l2 : hall.v1 + l2)] : [-d + l2, hall.v0 - l2, hall.v1 + l2, d - l2];
      for (const u of sel) for (const v of vs) put(pu(u), v); out.us = sel.map(pu); out.vs = vs.slice().sort((a, b) => a - b); return out;
    }
    if (H) { // 방 경계 벽 안에 세운다: 벽 방향으로 길고 얇은 기둥. 바깥 기둥은 외벽에, 안쪽 기둥은 복도 벽 뒤에 붙인다
      const edge = k => plan.units.flatMap(r => [r[k + 0], r[k + 1]]), ring = !!c, dep = ring ? h - c.u1 - COR : w.single ? w.D - COR : d - g, trib = span * (dep / 2 + (w.single ? 0 : g)), A = colArea(trib, floors, false), thin = Math.max(0.4, Math.min(0.8, up10(Math.sqrt(A / 2.4)))), long = Math.max(0.6, Math.min(1.8, up10(A / thin))), t2 = thin / 2, l2 = long / 2; out.size = long;
      const put = (u, v, sx, sy) => { u = Math.max(-h + sx / 2, Math.min(h - sx / 2, u)); v = Math.max(-d + sy / 2, Math.min(d - sy / 2, v)); if (keep.some(r => u > r.u0 - sx / 2 + EPS && u < r.u1 + sx / 2 - EPS && v > r.v0 - sy / 2 + EPS && v < r.v1 + sy / 2 - EPS) || out.cols.some(q => Math.abs(q.u - u) < (q.sx + sx) / 2 + 0.3 && Math.abs(q.v - v) < (q.sy + sy) / 2 + 0.3)) return; out.cols.push({ u, v, sx, sy }); };
      if (ring) {
        const a = c.u1 + COR, b = c.v1 + COR, top = plan.units.filter(r => r.v0 >= b - EPS), side = plan.units.filter(r => r.u0 >= a - EPS && r.v1 <= c.v1 + EPS && r.v0 >= c.v0 - EPS);
        out.us = pick(top.flatMap(r => [r.u0, r.u1]), span, [-a, a]); const vs = pick(side.flatMap(r => [r.v0, r.v1]), span, []);
        for (const q of [1, -1]) { for (const u of out.us) { put(u, q * d, thin, long); put(u, q * (b + l2), thin, long); } for (const v of vs) { put(q * h, v, long, thin); put(q * (a + l2), v, long, thin); } } out.vs = [-d, -b, ...vs, b, d]; out.us = out.us.map(u => Math.max(-h + t2, Math.min(h - t2, u))); out.vs = out.vs.map(v => Math.max(-d + l2, Math.min(d - l2, v)));
      } else {
        const rows = {}; for (const r of plan.units) (rows[r.v0 > -EPS ? 1 : -1] = rows[r.v0 > -EPS ? 1 : -1] || []).push(r); const ce = plan.cores.filter(r => !r.st).flatMap(r => [r.u0, r.u1]), full = w.single ? [1, -1].filter(k => rows[k]) : [1, -1];
        const all = plan.units.flatMap(r => [r.u0, r.u1]).concat(w.single ? [h] : []), far = w.joint ? null : pick(all.filter(x => x), span, ce);
        if (w.single) { const q = plan.back; out.us = far; for (const u of far) { put(u, -q * d, thin, long); put(u, q * (d - COR - l2), thin, long); } out.vs = [-q * (d - l2), q * (d - COR - l2)].sort((a, b) => a - b); }
        else { const fixed = w.joint ? [h - 2 * d, h - d] : ce; for (const q of full) { const rs = rows[q] || [], us = pick(w.joint ? [...rs.flatMap(r => [r.u0, r.u1])] : all, span, fixed); if (us.length > out.us.length) out.us = us; for (const u of us) { put(u, q * d, thin, long); put(u, q * (g + l2), thin, long); } } out.vs = [-d + l2, -g - l2, g + l2, d - l2]; }
        out.us = out.us.map(u => Math.max(-h + t2, Math.min(h - t2, u)));
      }
      return out;
    }
    const nb = Math.max(1, Math.round(w.L / span), Math.ceil(w.L / SPAN_MAX - EPS)), us = c ? lines(-h, h, span, [c.u0, c.u1]) : Array.from({ length: nb + 1 }, (_, i) => -h + w.L * i / nb), main = plan.cores[0], vs = lines(-d, d, span, c ? [c.v0, c.v1] : w.tail ? [] : [plan.back > 0 ? main.v0 : main.v1]);
    const gap = a => Math.max(...a.slice(1).map((x, i) => x - a[i])), s = out.size = Math.max(0.6, Math.min(1.5, up10(Math.sqrt(colArea(gap(us) * gap(vs), floors, hall))))), e = s / 2 + (hall ? 0 : 0.3), cu = x => Math.max(-h + e, Math.min(h - e, x)), cv = x => Math.max(-d + e, Math.min(d - e, x)); // 사무실은 기둥을 커튼월에서 0.3m 들인다
    out.us = us.map(cu); out.vs = vs.map(cv);
    const c0 = w.small && plan.cores[0]; for (const u of out.us) for (const v of out.vs) if (!(c0 && u > c0.u0 - s / 2 && v > c0.v0 - 1.2 - s / 2 && v < c0.v1 + 1.2 + s / 2) && !keep.some(r => u > r.u0 - s / 2 + EPS && u < r.u1 + s / 2 - EPS && v > r.v0 - s / 2 + EPS && v < r.v1 + s / 2 - EPS)) out.cols.push({ u, v, sx: s, sy: s }); // 코어 벽이 받는 자리는 뺀다
    return out;
  }
  const colRect = (w, c) => localRect(w, { u0: c.u - c.sx / 2, u1: c.u + c.sx / 2, v0: c.v - c.sy / 2, v1: c.v + c.sy / 2 });
  // ── 도면 상세(벽 두께, 창, 문, 계단, 승강기) ────────────────────
  // 평면·단면·입면·DXF 가 모두 이 목록을 쓴다. 지역좌표(m). 벽 w {u0,u1,v0,v1,k}, 개구부 o {t:"win"|"door"|"gap", r 사각형, side, …}
  const TH = { ext: 0.3, core: 0.25, party: 0.2, in: 0.1 }, STAIR = 2.8, VEST = 1.6, EVW = 2.1; // 계단 폭 2.8m: 한쪽 1.2m 이상. VEST: 특별피난계단 부속실 깊이(안치수 3㎡ 이상)
  /** 직사각형 r 의 한 변을 기준으로 한 좌표: t 는 변을 따라, s 는 안쪽으로. flip 이면 t 를 뒤집는다 */
  function sideFrame(r, side, flip) {
    const H = side === "v0" || side === "v1", W = H ? r.u1 - r.u0 : r.v1 - r.v0, D = H ? r.v1 - r.v0 : r.u1 - r.u0, T = t => flip ? W - t : t;
    const pt = (t, q) => side === "v0" ? [r.u0 + T(t), r.v0 + q] : side === "v1" ? [r.u0 + T(t), r.v1 - q] : side === "u0" ? [r.u0 + q, r.v0 + T(t)] : [r.u1 - q, r.v0 + T(t)];
    return { W, D, pt, rect: (t0, t1, s0, s1) => { const a = pt(t0, s0), b = pt(t1, s1); return { u0: Math.min(a[0], b[0]), u1: Math.max(a[0], b[0]), v0: Math.min(a[1], b[1]), v1: Math.max(a[1], b[1]) }; } };
  }
  const SIDES = ["v0", "v1", "u0", "u1"], across = { v0: "v1", v1: "v0", u0: "u1", u1: "u0" };
  /** 방 r 의 변 side 에 사각형 q 가 맞닿은 구간(t 좌표) */
  function touch(r, side, q) {
    const H = side[0] === "v", edge = r[side], other = q[across[side]]; if (Math.abs(edge - other) > 0.02) return null;
    const a = H ? Math.max(r.u0, q.u0) - r.u0 : Math.max(r.v0, q.v0) - r.v0, b = H ? Math.min(r.u1, q.u1) - r.u0 : Math.min(r.v1, q.v1) - r.v0; return b - a > 0.05 ? [a, b] : null;
  }
  function detail(g) {
    if (g.det) return g.det; const w = g.w, plan = g.plan, kind = USES[g.use].plan, h = w.L / 2, d = w.D / 2, D = { walls: [], opens: [], stairs: [], evs: [], labels: [], lines: [], vests: [], lob: [] }, esc = g.esc || {}, need = (() => { const n = Math.ceil(g.fh / (g.fh > 4.6 ? 2 : 1) / 0.175 - 1e-6), run = Math.ceil(n / 2) - 1; return 2.4 + run * 0.28; })();
    const isExt = (r, s) => !(w.tail && s === "u0") && Math.abs(Math.abs(r[s]) - (s[0] === "u" ? h : d)) < 0.02, wall = (r, k) => { const q = { u0: Math.max(-h, r.u0), u1: Math.min(h, r.u1), v0: Math.max(-d, r.v0), v1: Math.min(d, r.v1), k }; if (q.u1 - q.u0 > 0.01 && q.v1 - q.v0 > 0.01) D.walls.push(q); };
    const edge = (r, side, th, k) => { const e = isExt(r, side), x = r[side], a = e ? (side[1] === "0" ? x : x - TH.ext) : x - th / 2, b = e ? (side[1] === "0" ? x + TH.ext : x) : x + th / 2; if (side[0] === "u") wall({ u0: a, u1: b, v0: r.v0 - th / 2, v1: r.v1 + th / 2 }, e ? "ext" : k); else wall({ u0: r.u0 - th / 2, u1: r.u1 + th / 2, v0: a, v1: b }, e ? "ext" : k); };
    // t0~t1: 변 위의 구간. 외벽이면 벽 두께가 안쪽으로만 있다
    const open = (r, side, t0, t1, t, x) => { const F = sideFrame(r, side), e = isExt(r, side), q = F.rect(t0, t1, e ? 0 : -0.13, e ? TH.ext : 0.13); D.opens.push(Object.assign({ t, r: q, side, ext: e }, x)); };
    const inWall = (F, t0, t1, s0, s1) => wall(F.rect(t0, t1, s0, s1), "in"), label = (F, t, s, text, size) => D.labels.push({ p: F.pt(t, s), text, size: size || 0.9 });
    const inDoor = (F, t0, t1, s0, s1, side) => D.opens.push({ t: "door", r: F.rect(t0, t1, s0, s1), in: 1, side });
    const windows = (r, side, a, b, sill, head, o = {}) => { const W = sideFrame(r, side).W, x0 = Math.max(a, 0.35), x1 = Math.min(b, W - 0.35); if (x1 - x0 < 0.5) return; const cs = (g.st ? g.st.cols : []).map(c => side[0] === "v" ? (Math.abs(c.v - r[side]) < c.sy / 2 + 0.35 ? [c.u - c.sx / 2 - r.u0, c.u + c.sx / 2 - r.u0] : null) : (Math.abs(c.u - r[side]) < c.sx / 2 + 0.35 ? [c.v - c.sy / 2 - r.v0, c.v + c.sy / 2 - r.v0] : null)).filter(Boolean); let L = [[x0, x1]]; if (!o.curtain) for (const c of cs) L = minus(L, c[0] - 0.05, c[1] + 0.05); if (w.joint && side === "v0") for (const [a, b] of [[h - w.D, h], ...(w.joint > 1 ? [[-h, -h + w.D]] : [])]) L = minus(L, a - r.u0 - 0.2, b - r.u0 + 0.2); for (const q of L) if (q[1] - q[0] > 0.45) open(r, side, q[0], q[1], "win", { sill, head, curtain: o.curtain }); };
    for (const s of SIDES) if (isExt({ u0: -h, u1: h, v0: -d, v1: d }, s)) edge({ u0: -h, u1: h, v0: -d, v1: d }, s, 0, "ext");
    // 꺾인 건물: 두 날개가 만나는 벽은 복도(사무실이면 바닥 폭)만큼 튼다
    const cross = (kind === "corridor" ? COR : kind === "apt" ? 0 : w.D - 2) / 2; if (cross) { if (w.tail) D.opens.push({ t: "gap", r: { u0: -h - 0.13, u1: -h + 0.13, v0: -cross, v1: cross }, side: "u0" }); if (w.joint) for (const u of [h - d, ...(w.joint > 1 ? [-h + d] : [])]) D.opens.push({ t: "gap", r: { u0: u - cross, u1: u + cross, v0: -d, v1: -d + TH.ext }, side: "v0" }); }
    const sqm = r => Math.round((r.u1 - r.u0) * (r.v1 - r.v0) * plan.k) + "㎡", free = kind === "open" || kind === "hall", bear = new Set(plan.halls.filter(q => !q.store));
    const onCol = q => (g.st ? g.st.cols : []).some(c => c.u + c.sx / 2 > q.u0 && c.u - c.sx / 2 < q.u1 && c.v + c.sy / 2 > q.v0 && c.v - c.sy / 2 < q.v1);
    // 방
    plan.units.forEach((r, i) => {
      if (free) {
        for (const s of SIDES) if (kind === "hall" && !isExt(r, s)) edge(r, s, TH.party, "party");
        for (const s of SIDES) if (isExt(r, s)) { const W = sideFrame(r, s).W; if (kind === "open") windows(r, s, 0.3, W - 0.3, 0.15, g.fh - 0.9, { curtain: 1 }); else { const n = Math.max(1, Math.round(W / 9.6)); for (let j = 0; j < n; j++) windows(r, s, W * (j + 0.3) / n, W * (j + 0.7) / n, 3.2, 4.4); } }
        if (kind === "hall") { let best = null; for (const s of SIDES) for (const q of [...plan.halls, ...plan.cores]) { const c = touch(r, s, q); if (c && (!best || c[1] - c[0] > best.c[1] - best.c[0])) best = { s, c }; } const hit = []; for (const s of SIDES) for (const q of [...bear, ...plan.cores]) { const c = touch(r, s, q); if (c && c[1] - c[0] > 2.8) hit.push({ s, c }); } // 데이터홀마다 떨어진 문 두 곳
          const gate = (s, c, m0, dir) => { const Q = sideFrame(r, s); let m = m0; for (let j = 0; j < 40 && onCol(Q.rect(m - 1, m + 1, -0.2, 0.2)); j++) m += 0.2 * dir; if (m - 1.1 > c[0] && m + 1.1 < c[1]) open(r, s, m - 1, m + 1, "door", { double: 1 }); };
          if (best) { const { s, c } = best; if (c[1] - c[0] > 9) { gate(s, c, c[0] + 1.6, 1); gate(s, c, c[1] - 1.6, -1); } else gate(s, c, (c[0] + c[1]) / 2, 1); for (const q of hit) if (q.s !== s && !plan.cores.some(k => !k.st && touch(r, q.s, k))) gate(q.s, q.c, (q.c[0] + q.c[1]) / 2, 1); } const F = sideFrame(r, "v0"), nr = Math.floor((F.D - 5) / 3.6); for (let j = 0; j < nr; j++) for (let k = 0, m = Math.floor((F.W - 3) / 9); k < Math.max(1, m); k++) { const L = (F.W - 3) / Math.max(1, m); D.lines.push({ rect: F.rect(1.5 + k * L + 0.8, 1.5 + (k + 1) * L - 0.8, 2.5 + j * 3.6, 3.7 + j * 3.6), kind: "rack" }); } }
        return;
      }
      for (const s of SIDES) edge(r, s, TH.party, "party");
      let best = null; for (const s of SIDES) for (const q of bear) { const c = touch(r, s, q); if (c && c[1] - c[0] > 1 && (!best || c[1] - c[0] > best.c[1] - best.c[0] + 0.05)) best = { s, c }; }
      if (!best) { D.noDoor = (D.noDoor || 0) + 1; best = { s: r.v0 > 0 ? "v0" : "v1", c: null }; }
      if (kind === "apt") return aptUnit(r, best); const W0 = sideFrame(r, best.s).W;
      const c = best.c || [0, W0], flip = c[0] > 0.3 || c[1] < W0 - 0.3 ? c[0] > 0.3 : Math.round(((best.s[0] === "v" ? r.u0 : r.v0) + 400) / W0) % 2 === 1, F = sideFrame(r, best.s, flip), W = F.W, L = F.D; // 이웃한 방끼리 욕실이 등을 맞대게 번갈아 뒤집는다
      let t0 = 0.5; while (t0 < W - 1.2 && onCol(F.rect(t0, t0 + 0.95, -0.13, 0.13))) t0 += 0.1; const t1 = t0 + 0.95, a = flip ? W - t1 : t0; if (best.c) open(r, best.s, a, a + 0.95, "door", { flip, inn: 1 });
      const bw = Math.min(2.1, W - t1 - 0.25), bd = Math.min(2.4, L * 0.34), bx = W - TH.party / 2 - bw; if (bw > 1.1) { inWall(F, bx - 0.1, bx, 0.1, bd + 0.1); inWall(F, bx - 0.1, W - 0.1, bd, bd + 0.1); inDoor(F, bx - 0.13, bx + 0.03, bd - 1, bd - 0.25); label(F, bx + bw / 2, bd / 2, "욕실", 0.55); D.lines.push({ rect: F.rect(W - 0.75, W - 0.15, 0.2, 0.9), kind: "fix" }, { rect: F.rect(bx + 0.1, bx + 0.9, 0.15, 0.6), kind: "fix" }); }
      if (g.use !== "hotel") D.lines.push({ rect: F.rect(0.12, 0.72, 1.9, Math.min(L * 0.55, 4.2)), kind: "kit" });
      const ex = SIDES.filter(s => isExt(r, s)), main = across[best.s]; let room = [0, W];
      if (W >= 5 && L >= 7) { const x = W * 0.54, y = Math.max(bd + 1.2, L - 3.8); inWall(F, x, x + 0.1, y, L - 0.3); inWall(F, x, W - 0.1, y - 0.1, y); inDoor(F, x + 0.2, x + 1.05, y - 0.13, y + 0.03); label(F, (x + W) / 2, (y + L) / 2, "침실", 0.7); label(F, x / 2, (y + L) / 2, "거실", 0.7); label(F, W / 2, (bd + y) / 2 + 0.4, sqm(r), 0.62); room = null; }
      else label(F, W / 2, (bd + L) / 2 + 0.5, (g.use === "hotel" ? "객실 " : "") + sqm(r), 0.62);
      for (const s of ex) { const S = sideFrame(r, s).W; if (s === main) { if (!room) { const x = flip ? W - W * 0.54 : W * 0.54; windows(r, s, 0.5, x - 0.35, 0.3, 2.4); windows(r, s, x + 0.45, S - 0.5, 0.9, 2.4); } else windows(r, s, 0.45, S - 0.45, g.use === "hotel" ? 0.6 : 0.9, 2.4); } else { const k = s === "u0" || s === "u1" ? (best.s === "v0" ? [S * 0.55, S * 0.85] : best.s === "v1" ? [S * 0.15, S * 0.45] : [S * 0.3, S * 0.7]) : (best.s === "u0" ? [S * 0.55, S * 0.85] : [S * 0.15, S * 0.45]); windows(r, s, k[0], k[1], 0.9, 2.4); } }
    });
    /** 공동주택 세대: 현관·욕실·방 한 칸이 들어가는 쪽에, 거실과 안방이 반대쪽(발코니)에 온다 */
    function aptUnit(r, best) {
      const strip = plan.halls.some(q => touch(r, "v0", q) || touch(r, "v1", q)), up = best.s === "v0" || best.s === "v1" ? best.s : (() => { const m = best.c ? (best.c[0] + best.c[1]) / 2 : 0, H = r.v1 - r.v0; return m > H / 2 ? "v1" : "v0"; })();
      const f0 = sideFrame(r, up), cu = (() => { if (best.s === "u0") return 0; if (best.s === "u1") return 1; const k = (r.u0 + r.u1) / 2, n = plan.cores.reduce((a, b) => Math.abs((b.u0 + b.u1) / 2 - k) < Math.abs((a.u0 + a.u1) / 2 - k) ? b : a, plan.cores[0]); return (n.u0 + n.u1) / 2 > k ? 1 : 0; })(), F = sideFrame(r, up, cu === 1), W = F.W, L = F.D, bal = 1.4, z1 = Math.min(3.3, L * 0.27), z2 = z1 + Math.min(3.2, L * 0.27), en = 1.75; // t=0 이 코어 쪽
      if (best.c) { if (best.s[0] === "u") { const H = r.v1 - r.v0, m = (Math.max(best.c[0], 0) + Math.min(best.c[1], H)) / 2, a = Math.max(best.c[0] + 0.15, m - 0.5); open(r, best.s, a, a + 1, "door", { inn: 1 }); } else { const a = cu === 1 ? W - 1.45 : 0.45, lo = Math.max(best.c[0] + 0.1, Math.min(best.c[1] - 1.1, a)); open(r, best.s, lo, lo + 1, "door", { inn: 1 }); } }
      const m = W * 0.54; inWall(F, en, en + 0.1, 0.1, z1); inWall(F, en, W - 0.1, z1, z1 + 0.1); inDoor(F, en - 0.03, en + 0.13, z1 - 1, z1 - 0.15); label(F, (en + W) / 2, z1 / 2, "침실", 0.7); label(F, en / 2, 1.9, "현관", 0.5);
      const bx = W - 2.1; inWall(F, bx, bx + 0.1, z1, z2); inWall(F, bx, W - 0.1, z2, z2 + 0.1); inDoor(F, bx - 0.03, bx + 0.13, z2 - 1, z2 - 0.2); label(F, bx + 1.05, (z1 + z2) / 2, "욕실", 0.55); label(F, bx / 2, (z1 + z2) / 2, "주방·식당", 0.6); D.lines.push({ rect: F.rect(0.12, 0.74, z1 + 0.3, z2 - 0.1), kind: "kit" });
      const y = L - bal; inWall(F, m, m + 0.1, z2, y); inDoor(F, m + 0.25, m + 1.1, z2 - 0.03, z2 + 0.13); label(F, m / 2, (z2 + y) / 2, "거실", 0.8); label(F, bx / 2, (z1 + z2) / 2 + 0.95, sqm(r), 0.55); label(F, (m + W) / 2, (z2 + y) / 2, "안방", 0.7); D.lines.push({ rect: F.rect(0.1, W - 0.1, y, y + 0.08), kind: "glass" }); label(F, W / 2, L - bal / 2 - 0.1, "발코니", 0.5);
      const dn = across[up], x = cu === 1 ? W - m : m; if (isExt(r, dn)) { windows(r, dn, 0.4, x - 0.25, 0.3, 2.3); windows(r, dn, x + 0.25, W - 0.4, 0.3, 2.3); } const far = [en + 0.5, W - 0.5], q = cu === 1 ? [W - far[1], W - far[0]] : far; if (isExt(r, up)) windows(r, up, q[0], q[1], 0.9, 2.3); else if (strip) open(r, up, q[0], q[1], "win", { sill: 1.2, head: 2.3 });
      for (const s of ["u0", "u1"]) if (isExt(r, s)) { const H = r.v1 - r.v0, k = up === "v0" ? [0.9, Math.min(2.4, z1 - 0.3)] : [H - Math.min(2.4, z1 - 0.3), H - 0.9]; windows(r, s, k[0], k[1], 0.9, 2.3); }
    }
    // 코어
    for (const c of plan.cores) { const e0 = D.evs.length;
      for (const s of SIDES) edge(c, s, TH.core, "core"); const near = s => Math.max(0, ...[...bear].map(q => { const x = touch(c, s, q); return x ? x[1] - x[0] : 0; })), un = s => Math.max(0, ...plan.units.map(q => { const x = touch(c, s, q); return x ? x[1] - x[0] : 0; })), score = s => isExt(c, s) ? -1 : near(s) * (free ? 1 : 10) + un(s);
      const front = c.front || SIDES.slice().sort((a, b) => score(b) - score(a))[0], W = sideFrame(c, front).W, L = sideFrame(c, front).D;
      if (c.st) { stairCell(c); continue; }
      if (L > 13 && score(across[front]) > 0) { const m = front[0] === "v" ? [{ ...c, v0: (c.v0 + c.v1) / 2 }, { ...c, v1: (c.v0 + c.v1) / 2 }] : [{ ...c, u0: (c.u0 + c.u1) / 2 }, { ...c, u1: (c.u0 + c.u1) / 2 }], mid = front[0] === "v" ? [["v1", m[0]], ["v0", m[1]]] : [["u1", m[0]], ["u0", m[1]]]; edge(m[0], across[mid[0][0]], TH.party, "core"); mid.forEach(([s, r], i) => coreIn(w.kind === "ring" ? Object.assign(r, { one: 1 }) : r, s, i === 1)); } else coreIn(c, front);
      D.evs.slice(e0).forEach((q, i) => { q.turn = i; });
    }
    /** 계단실 하나: F 의 t0~t1 칸, 문은 s=s0 쪽. 특별피난계단이면 앞에 부속실을 둔다. along 이면 부속실 옆으로 나란히 오른다 */
    function stairIn(F, t0, t1, L, along) {
      const sp = esc.sp ? VEST : 0, dr = (x0, x1, y0, y1, side) => D.opens.push({ t: "door", r: F.rect(x0, x1, y0, y1), in: 1, fire: 1, side }), W = t1 - t0, put = (r, run, door, gate, room) => { D.stairs.push({ r, run, door, gate, tight: room < need - 0.15 }); };
      const V = F.pt(0, 1)[0] === F.pt(0, 0)[0];
      if (along) { const v = Math.max(sp, 1.4), SL = Math.min(Math.max(5.6, need), W - v); dr(t0 + 0.25, t0 + 1.2, -0.13, 0.13); if (sp) { D.vests.push(Object.assign(F.rect(t0, t0 + v, 0, L), { p: F.pt(t0 + v / 2, L * 0.72) })); wall(F.rect(t0 + v - 0.1, t0 + v + 0.1, 0, L), "core"); dr(t0 + v - 0.13, t0 + v + 0.13, L / 2 - 0.5, L / 2 + 0.45); } put(F.rect(t0 + v, t0 + v + SL, 0, L), V ? "u" : "v", F.pt(t0 + v + 0.4, L / 2), F.pt(t0 + 0.72, 0), SL); return v + SL; }
      const SL = Math.min(Math.max(5.6, need), L - sp); dr(t0 + 0.4, t0 + 1.35, -0.13, 0.13); if (sp) { D.vests.push(Object.assign(F.rect(t0, t1, 0, sp), { p: F.pt(t0 + W * 0.72, sp / 2) })); wall(F.rect(t0, t1, sp - 0.1, sp + 0.1), "core"); dr(t0 + 0.4, t0 + 1.35, sp - 0.13, sp + 0.13); }
      put(F.rect(t0, t1, sp, sp + SL), V ? "v" : "u", F.pt(t0 + 0.9, sp + 0.4), F.pt(t0 + 0.9, 0), SL); if (L - sp - SL > 1.3) { wall(F.rect(t0, t1, sp + SL - 0.1, sp + SL + 0.1), "core"); label(F, (t0 + t1) / 2, (sp + SL + L) / 2, "EPS·PS", w.small ? 0.36 : 0.5); } return sp + SL;
    }
    /** 계단만 있는 칸: 복도(없으면 방)에 닿은 변에서 들어간다 */
    function stairCell(c) {
      let best = null; for (const s of SIDES) if (!isExt(c, s)) for (const [k, q] of [...[...bear].map(q => [10, q]), ...plan.units.map(q => [1, q])]) { const x = touch(c, s, q); if (x && x[1] - x[0] > 1.3 && (!best || k * (x[1] - x[0]) > best.v)) best = { s, x, v: k * (x[1] - x[0]) }; }
      if (!best) { D.noStairDoor = 1; return; } const W = sideFrame(c, best.s).W, L = sideFrame(c, best.s).D, flip = best.x[0] > 0.3, F = sideFrame(c, best.s, flip);
      if (L < need + (esc.sp ? VEST : 0) - 0.15 && W > L) stairIn(F, 0, W, L, true); else stairIn(F, 0, W, L);
    }
    function coreIn(c, side, flip) {
      const ring = w.kind === "ring", F0 = sideFrame(c, side), W = F0.W, L = F0.D, F = sideFrame(c, side, flip), far = across[side], diag = ring && !c.one;
      if (W < 4.2 || L < 4.2) return stairCell(c);
      const st = t0 => stairIn(F, t0, t0 + STAIR, L), front = (a, b) => { const r = F.rect(a, b, -0.13, 0.13); if (!esc.em) { D.opens.push({ t: "gap", r, side, ext: false }); return; } const m = (a + b) / 2, e = Math.min(0.95, (b - a) / 2 - 0.05); D.opens.push({ t: "door", r: F.rect(m - e, m + e, -0.13, 0.13), side, fire: 1, double: e > 0.7 ? 1 : 0 }); };
      if (W < 6.9 && !w.small) { // 좁은 코어: 계단, 홀, 승강기가 나란히
        st(0); const a = STAIR, e = Math.max(a + 1.4, W - EVW), lob = Math.min(L, 5); wall(F.rect(a - 0.1, a + 0.1, 0, L), "core"); wall(F.rect(e - 0.1, e + 0.1, 0, lob), "core"); front(a + 0.15, e - 0.15); D.lob.push(F.rect(a, e, 0, lob));
        const n = Math.min(2, Math.floor(lob / 2.2)); for (let i = 0; i < n; i++) { const y = i * lob / n; D.evs.push(F.rect(e, W, y + 0.1, y + lob / n - 0.05)); if (i) wall(F.rect(e, W, y - 0.1, y + 0.1), "core"); D.opens.push({ t: "ev", r: F.rect(e - 0.13, e + 0.13, y + lob / n / 2 - 0.5, y + lob / n / 2 + 0.5) }); }
        label(F, (a + e) / 2, lob / 2, "홀", 0.55); if (L - lob > 1) { wall(F.rect(a, W, lob - 0.1, lob + 0.1), "core"); label(F, (a + W) / 2, (lob + L) / 2, "설비", 0.55); } return;
      }
      const two = diag || !c.one && W >= 2 * STAIR + 3.9; st(0); wall(F.rect(STAIR - 0.1, STAIR + 0.1, 0, L), "core"); if (two) { if (diag) { const G = sideFrame(c, far, !flip); const used = stairIn(G, 0, STAIR, L); if (L - used > 0.5) wall(G.rect(0, STAIR, used - 0.1, used + 0.1), "core"); } else st(W - STAIR); wall(F.rect(W - STAIR - 0.1, W - STAIR + 0.1, 0, L), "core"); }
      let a = STAIR, b = two ? W - STAIR : W; const lob = Math.min(2.5, L * 0.36), back = Math.min(L, lob + 2.4), y0 = back; front(a + 0.2, b - 0.2); D.lob.push(F.rect(a, b, 0, lob));
      if (free && b - a > 11 && L > 6) { for (const [x0, x1, t] of [[a, a + 2.8, "남 화장실"], [b - 2.8, b, "여 화장실"]]) { wall(F.rect(x0 === a ? x1 - 0.1 : x0 - 0.1, x0 === a ? x1 + 0.1 : x0 + 0.1, lob, L), "core"); wall(F.rect(x0, x1, lob - 0.08, lob + 0.08), "party"); D.opens.push({ t: "door", r: F.rect(x0 + 1.5, x0 + 2.4, lob - 0.13, lob + 0.13), in: 1 }); label(F, (x0 + x1) / 2, (lob + L) / 2, t, 0.6); const nf = Math.floor((L - lob - 1) / 1.05); for (let i = 0; i < nf; i++) D.lines.push({ rect: F.rect(x0 === a ? x0 + 0.1 : x1 - 1.5, x0 === a ? x0 + 1.5 : x1 - 0.1, lob + 0.5 + i * 1.05, lob + 1.5 + i * 1.05), kind: "fix" }); } a += 2.8; b -= 2.8; }
      const end = b, n = Math.max(1, Math.min(kind === "hall" ? 3 : 8, Math.floor((b - a + 0.05) / EVW))), ew = Math.min(2.7, (b - a) / n); if (b - a - n * ew > 2) { b = a + n * ew; wall(F.rect(b - 0.1, b + 0.1, lob, L), "core"); D.opens.push({ t: "door", r: F.rect((b + end) / 2 - 0.5, (b + end) / 2 + 0.5, lob - 0.13, lob + 0.13), in: 1 }); wall(F.rect(b, (b + end) / 2 - 0.5, lob - 0.1, lob + 0.1), "core"); wall(F.rect((b + end) / 2 + 0.5, end, lob - 0.1, lob + 0.1), "core"); label(F, (b + end) / 2, (lob + L) / 2, kind === "hall" ? "전기실(UPS)·공조실" : "공용 창고", 0.8); } wall(F.rect(a, b, lob - 0.1, lob + 0.1), "core"); for (let i = 0; i < n; i++) { const x = a + i * ew; if (i) wall(F.rect(x - 0.1, x + 0.1, lob, y0), "core"); D.evs.push(F.rect(x + 0.1, x + ew - 0.1, lob + 0.1, y0 - 0.05)); D.opens.push({ t: "ev", r: F.rect(x + ew / 2 - 0.5, x + ew / 2 + 0.5, lob - 0.13, lob + 0.13) }); }
      if (L - y0 > 0.9) { wall(F.rect(a, b, y0 - 0.1, y0 + 0.1), "core"); label(F, (a + b) / 2, (y0 + L) / 2, w.small ? "PS·EPS" : free ? "공조실·PS·EPS" : "PS·EPS", w.small ? 0.36 : 0.55); } label(F, (a + b) / 2, lob / 2, w.small ? "홀" : "승강기홀", w.small ? 0.45 : 0.6);
    }
    for (const q of plan.halls) { if (kind === "apt") for (const s of SIDES) if (isExt(q, s) && q.u1 - q.u0 > 2) windows(q, s, 0.5, sideFrame(q, s).W - 0.5, 1.2, 2.3); if (kind === "corridor" && !q.store) for (const s of ["u0", "u1", "v0", "v1"]) if (isExt(q, s) && sideFrame(q, s).W < 2.5) windows(q, s, 0.4, sideFrame(q, s).W - 0.4, 0.9, 2.3); else if (isExt(q, s) && (w.single || w.small === "s")) windows(q, s, 0.5, sideFrame(q, s).W - 0.5, 1.2, 2.3); }
    if (kind === "corridor") for (const q of plan.halls) if (q.store) { for (const s of SIDES) edge(q, s, TH.party, "party"); } if (kind === "hall") for (const q of plan.halls) if (!q.cor && (q.u1 - q.u0) * (q.v1 - q.v0) > 40 && q.u1 - q.u0 > 4) { for (const s of SIDES) if (!isExt(q, s)) edge(q, s, TH.party, "party"); D.labels.push({ p: [(q.u0 + q.u1) / 2, (q.v0 + q.v1) / 2], text: "전기·기계실", size: 0.9 }); }
    if (esc.em) D.evs.slice().sort((a, b) => a.turn - b.turn).slice(0, Math.ceil(esc.em / esc.wings)).forEach(q => { q.em = 1; }); // 비상용은 코어마다 돌아가며 정해 서로 떨어뜨린다
    return g.det = D;
  }
  const box = (w, u, v, s) => localRect(w, { u0: u - s / 2, u1: u + s / 2, v0: v - s / 2, v1: v + s / 2 });
  /** 저층부·지하처럼 모양이 자유로운 판의 기둥: 가장 긴 변에 나란한 격자에서 안쪽에 들고 동 밖인 점 */
  function gridCols(poly, span, s, skip, hole) {
    const a = longest(poly), c = centroid(poly), f = { x: c[0], y: c[1], a, L: 1, D: 1 }, n = Math.ceil(Math.sqrt(area(poly)) * 1.6 / span), out = [], q = inset(poly, poly.map(() => 0.2)) || poly;
    for (let i = -n; i <= n; i++) for (let j = -n; j <= n; j++) { const b = box(f, i * span, j * span, s); if (b.every(p => inside(p, q)) && (!hole || polyDist(b, hole) > 0.2) && !skip.some(k => inside(at(f, i * span, j * span), k))) out.push(b); } return out;
  }
  // ── 피난 ──────────────────────────────────────────────
  // 기준: 건축법 시행령 제34·35·40·46·90조, 피난·방화구조 규칙 제8·8조의2·9·14·25조, 설비기준 규칙 제9·10조(2027-01-02 현행 원문)
  /** 동에 필요한 것: sp 특별피난계단(부속실), em 비상용 승강기 대수 */
  function escOf(S, o, x) {
    const below = o.region === "on" && o.base ? o.base.floors : 0, n = x.floors + below, homes = x.groups.every(g => isApt(g.use)), lim = homes ? 16 : 11;
    const at = {}; for (const g of x.groups) { const q = at[g.f0] = at[g.f0] || { a: 0, n: g.n, z0: g.z0, fh: g.fh, f0: g.f0 }; q.a += wingArea(g.w); }
    let sp = !(o.park && o.park.shell) && (o.bFloors || 0) >= 3 && (S.basement.area || 0) >= 400, high = 0, big = 0;
    for (const q of Object.values(at)) { if (below + q.f0 + q.n >= lim && q.a >= 400) sp = true; const up = Math.min(q.n, Math.max(0, Math.ceil((q.z0 + q.n * q.fh - 31) / q.fh - 1e-6))); if (up > 0) { high += up * q.a; big = Math.max(big, q.a); } }
    const em = high > 500 ? 1 + Math.max(0, Math.ceil((big - 1500) / 3000)) : 0, old = x.esc; x.esc = { sp, em, n, wings: x.groups.filter(g => g.f0 === 0 && g.plan.cores.some(c => !c.st)).length || 1 }; if (old && old.sp === sp && old.em === em) return;
    for (const g of x.groups) { g.esc = x.esc; g.det = null; }
  }
  const isApt = use => USES[use].plan === "apt";
  /** 판을 작은 칸으로 나눠 계단 문까지 걸어가는 거리를 잰다. isFree(u, v) 는 바닥인 자리, walls·doors·goals 는 같은 좌표의 사각형과 점.
   *  문은 벽을 뚫는다. 돌려주는 값: 가장 먼 칸의 거리 far, 꺾은선 path, 계단에 못 가는 칸 수 lost */
  function walk(bb, c, isFree, walls, doors, goals, from) {
    const nu = Math.ceil((bb.u1 - bb.u0) / c), nv = Math.ceil((bb.v1 - bb.v0) / c), N = nu * nv, free = new Uint8Array(N), U = i => bb.u0 + (i + 0.5) * c, V = j => bb.v0 + (j + 0.5) * c;
    for (let j = 0; j < nv; j++) for (let i = 0; i < nu; i++) if (isFree(U(i), V(j))) free[j * nu + i] = 1;
    const paint = (r, val, pad) => { const i0 = Math.max(0, Math.ceil((r.u0 - pad - bb.u0) / c - 0.5)), i1 = Math.min(nu - 1, Math.floor((r.u1 + pad - bb.u0) / c - 0.5)), j0 = Math.max(0, Math.ceil((r.v0 - pad - bb.v0) / c - 0.5)), j1 = Math.min(nv - 1, Math.floor((r.v1 + pad - bb.v0) / c - 0.5)); for (let j = j0; j <= j1; j++) for (let i = i0; i <= i1; i++) free[j * nu + i] = val; };
    for (const r of walls) { const H = r.u1 - r.u0 > r.v1 - r.v0, q = Math.max(0, (c * 1.02 - Math.min(r.u1 - r.u0, r.v1 - r.v0)) / 2); paint(H ? { u0: r.u0, u1: r.u1, v0: r.v0 - q, v1: r.v1 + q } : { u0: r.u0 - q, u1: r.u1 + q, v0: r.v0, v1: r.v1 }, 0, 0); }
    for (const r of doors) { const H = r.u1 - r.u0 > r.v1 - r.v0; paint(H ? { u0: r.u0, u1: r.u1, v0: r.v0 - c, v1: r.v1 + c } : { u0: r.u0 - c, u1: r.u1 + c, v0: r.v0, v1: r.v1 }, 1, 0); }
    const dist = new Int32Array(N).fill(1e9), prev = new Int32Array(N).fill(-1), B = [[]], push = (k, d) => { (B[d] = B[d] || []).push(k); };
    for (const g of goals) { const i = Math.floor((g[0] - bb.u0) / c), j = Math.floor((g[1] - bb.v0) / c), k = j * nu + i; if (i < 0 || j < 0 || i >= nu || j >= nv) continue; free[k] = 1; dist[k] = 0; push(k, 0); }
    for (let d = 0; d < B.length; d++) for (const k of B[d] || []) { if (dist[k] !== d) continue; const i = k % nu, j = (k - i) / nu; for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) { if (!a && !b || i + a < 0 || i + a >= nu || j + b < 0 || j + b >= nv) continue; const q = k + b * nu + a; if (!free[q] || a && b && (!free[k + a] || !free[k + b * nu])) continue; const e = d + (a && b ? 7 : 5); if (e < dist[q]) { dist[q] = e; prev[q] = k; push(q, e); } } }
    let worst = -1, lost = 0, cells = 0; for (const r of from) { const i0 = Math.max(0, Math.ceil((r.u0 - bb.u0) / c - 0.5)), i1 = Math.min(nu - 1, Math.floor((r.u1 - bb.u0) / c - 0.5)), j0 = Math.max(0, Math.ceil((r.v0 - bb.v0) / c - 0.5)), j1 = Math.min(nv - 1, Math.floor((r.v1 - bb.v0) / c - 0.5)); for (let j = j0; j <= j1; j++) for (let i = i0; i <= i1; i++) { const k = j * nu + i; if (!free[k]) continue; cells++; if (dist[k] >= 1e9) { lost++; continue; } if (worst < 0 || dist[k] > dist[worst]) worst = k; } }
    if (worst < 0) return { far: 0, path: [], lost, cells };
    const ks = [worst]; while (prev[ks[ks.length - 1]] >= 0) ks.push(prev[ks[ks.length - 1]]); const pt = k => [U(k % nu), V(Math.floor(k / nu))];
    const see = (a, b) => { const n = Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / c * 3); for (let i = 1; i < n; i++) { const x = Math.floor((a[0] + (b[0] - a[0]) * i / n - bb.u0) / c), y = Math.floor((a[1] + (b[1] - a[1]) * i / n - bb.v0) / c); if (!free[y * nu + x]) return false; } return true; };
    const path = [pt(ks[0])]; for (let i = 0; i < ks.length - 1;) { let j = ks.length - 1, lo = i + 1; while (lo < j) { const m = (lo + j + 1) >> 1; if (see(pt(ks[i]), pt(ks[m]))) lo = m; else j = m - 1; } path.push(pt(ks[lo])); i = lo; } // 벽에 걸리지 않는 만큼 곧게 편다
    let far = c * 0.7; for (let i = 0; i + 1 < path.length; i++) far += Math.hypot(path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1]); return { far, path, lost, cells };
  }
  const bbOf = ps => ({ u0: Math.min(...ps.map(p => p[0])), u1: Math.max(...ps.map(p => p[0])), v0: Math.min(...ps.map(p => p[1])), v1: Math.max(...ps.map(p => p[1])) });
  const locOf = f => { const [U, V] = axes(f); return p => [(p[0] - f.x) * U[0] + (p[1] - f.y) * U[1], (p[0] - f.x) * V[0] + (p[1] - f.y) * V[1]]; };
  /** 문 사이가 가장 먼 두 계단의 직선거리 */
  const apart = ps => { let m = 0; ps.forEach((a, i) => ps.slice(i + 1).forEach(b => { m = Math.max(m, Math.hypot(a[0] - b[0], a[1] - b[1])); })); return m; };
  const diagOf = ps => apart(ps);
  /** 동의 한 층(같은 f0 의 날개들)을 잰다 */
  function floorEscape(gs, floorNo) {
    const f = gs[0].w, loc = locOf(f), rect = (g, r) => bbOf(localRect(g.w, r).map(loc)), ds = gs.map(detail), all = k => gs.flatMap((g, i) => ds[i][k].map(q => rect(g, q.r || q))), feet = gs.map(g => bbOf(corners(g.w).map(loc))), bb = bbOf(feet.flatMap(r => [[r.u0, r.v0], [r.u1, r.v1]])), A = gs.reduce((s, g) => s + wingArea(g.w), 0), c = A > 6000 ? 0.5 : A > 2500 ? 0.4 : 0.3;
    const wallsOf = k => gs.flatMap((g, i) => ds[i].walls.filter(q => k || q.k !== "in").map(q => rect(g, q))).concat(gs.flatMap((g, i) => ds[i].evs.map(q => rect(g, q)))), doors = gs.flatMap((g, i) => ds[i].opens.filter(q => q.t === "door" || q.t === "gap").map(q => rect(g, q.r))), P = (g, p) => loc(at(g.w, p[0], p[1]));
    const stairs = gs.flatMap((g, i) => ds[i].stairs.map(q => ({ goal: P(g, q.door), gate: P(g, q.gate), g, q }))), free = (u, v) => feet.some(r => u > r.u0 && u < r.u1 && v > r.v0 && v < r.v1), from = gs.flatMap(g => g.plan.units.map(r => rect(g, r)));
    let w = walk(bb, c, free, wallsOf(true), doors, stairs.map(q => q.goal), from); if (w.lost > w.cells * 0.02) { const z = walk(bb, c, free, wallsOf(false), doors, stairs.map(q => q.goal), from); if (z.lost < w.lost) w = z; } // 방 안 칸막이가 잘려 막힌 층은 칸막이 없이 잰다
    const use = gs[0].use, net = gs.reduce((s, g) => s + g.plan.units.reduce((m, r) => m + (r.u1 - r.u0) * (r.v1 - r.v0), 0) * g.plan.k, 0), perCore = isApt(use) ? Math.max(...gs.map(g => g.plan.units.length / Math.max(1, g.plan.cores.length))) : 0;
    const two = isApt(use) ? perCore > 4 && net >= 300 : net >= twoM2(use), dg = diagOf(gs.flatMap(g => corners(g.w))), gap = apart(stairs.map(q => q.gate)), W = p => at(f, p[0], p[1]), lim = isApt(use) && floorNo >= 16 ? 40 : 50;
    return { use, far: w.far, lim, path: w.path.map(W), lost: w.lost > w.cells * 0.02, stairs: stairs.length, two, net, gap, need: two ? dg / 3 : 0, gates: stairs.map(q => W(q.gate)), tight: stairs.some(q => q.q.tight), evs: ds.reduce((s, d) => s + d.evs.length, 0), lob: ds.reduce((s, d) => s + d.lob.reduce((m, r) => m + (r.u1 - r.u0) * (r.v1 - r.v0), 0), 0), vests: ds.reduce((s, d) => s + d.vests.length, 0), apt: isApt(use), plate: A, top: gs[0].f0 + gs[0].n };
  }
  /** 저층부 2층 이상: 동의 계단으로 모자라면 바깥벽을 따라 계단을 더 둔다. 주택은 상가와 계단을 나눈다(추정) */
  /** 점포 칸막이가 길을 막으면 짧게, 그래도 막히면 칸막이 없는 매장으로 바꿔 다시 잰다 */
  function baseEscape(S, o) {
    let best = null; for (const cut of [null, 6, 0]) { o.shopCut = cut; const r = baseTry(S, o); if (!r) return null; if (r.ok) return r; const n = r.parts.filter(q => q.lost).length; if (!best || n < best.n) best = { n, cut }; }
    o.shopCut = best.cut; return baseTry(S, o);
  }
  function baseTry(S, o) {
    const b = o.base; if (!b || b.existing || b.floors < 2) { if (b && !b.existing) o.baseStairs = []; return null; }
    const share = o.region === "on" && !isApt(S.tower.use), low = o.region === "on" ? o.towers.flatMap(x => x.groups.filter(g => g.f0 === 0)) : [], F = podiumGrid(S, o).f, f = { x: F.x, y: F.y, a: F.a, L: 1, D: 1 }, loc = locOf(f), out = { parts: [], far: 0, lim: 50, two: false }, shop = shopPlan(S, o, true); o.baseStairs = [];
    const need = 2.4 + 0.28 * (Math.ceil(Math.ceil(b.fh / 0.175 - 1e-6) / 2) - 1), SW = 3, SLn = Math.max(5, need) + 1.6;
    for (const part of partsOf(b)) { // walls: 코어. 코어와 외벽 사이 1.6m 안쪽의 틈은 바닥으로 보지 않는다
      const P = part.outer.map(loc), H = part.hole ? part.hole.map(loc) : null, bb = bbOf(P), A = part.area || area(part.outer) - (part.hole ? area(part.hole) : 0), c = A > 6000 ? 0.8 : A > 2000 ? 0.6 : 0.4, core = low.flatMap(g => g.plan.cores.map(r => ({ g, r, p: localRect(g.w, r) }))).filter(q => inside(centroid(q.p), part.outer));
      const gl = low.flatMap(g => detail(g).stairs.map(q => loc(at(g.w, ...q.gate)))), walls = core.map(q => { const r = bbOf(q.p.map(loc)), e = Object.assign({}, r), mu = (r.u0 + r.u1) / 2, mv = (r.v0 + r.v1) / 2, near = k => gl.some(z => Math.abs((k[0] === "u" ? z[0] : z[1]) - r[k]) < 0.3 && (k[0] === "u" ? z[1] > r.v0 && z[1] < r.v1 : z[0] > r.u0 && z[0] < r.u1)); for (const [k, x, z] of [["u0", [r.u0 - 1.6, mv], -1.6], ["u1", [r.u1 + 1.6, mv], 1.6], ["v0", [mu, r.v0 - 1.6], -1.6], ["v1", [mu, r.v1 + 1.6], 1.6]]) if (!inside(x, P) && !near(k)) e[k] = r[k] + z; return e; }), stairs = share ? low.flatMap(g => detail(g).stairs.map(q => at(g.w, ...q.gate))).filter(p => inside(p, part.outer)) : [], seg = shop.walls.filter(w => !w[2]).map(w => [loc(w[0]), loc(w[1])]).filter(w => inside(w[0], P) || inside(w[1], P) || true).map(([p, q]) => bbOf([p, q])).filter(r => Math.min(r.u1 - r.u0, r.v1 - r.v0) < 0.5).map(r => ({ u0: r.u0 - 0.05, u1: r.u1 + 0.05, v0: r.v0 - 0.05, v1: r.v1 + 0.05 }));
      const net = (A - core.reduce((s, q) => s + area(q.p), 0)) * 0.8, two = b.floors >= 3 && net >= twoM2(b.use || "retail"), dg = diagOf(part.outer), want = two ? dg / 3 : 0, free = (u, v) => inside([u, v], P) && !(H && inside([u, v], H)), cand = [], mine = [];
      const spot = (i, t, L0, a, d, n) => { const q = (x, y) => [a[0] + d[0] * (t + x) + n[0] * y, a[1] + d[1] * (t + x) + n[1] * y], r = [q(0, 0.05), q(SLn, 0.05), q(SLn, SW), q(0, SW)]; if (!r.every(p => inside(p, part.outer)) || part.hole && polyDist(r, part.hole) < 2 || core.some(k => polyDist(r, k.p) < 2)) return; cand.push({ poly: r, gate: q(0.8, SW), vest: [q(0, 0.05), q(1.6, 0.05), q(1.6, SW), q(0, SW)], run: [q(1.6, SW / 2), q(SLn, SW / 2)] }); };
      part.outer.forEach((a, i) => { const e = part.outer[(i + 1) % part.outer.length], L = Math.hypot(e[0] - a[0], e[1] - a[1]), d = [(e[0] - a[0]) / L, (e[1] - a[1]) / L], n = [-d[1], d[0]]; for (let t = 0.3; t + SLn < L; t += Math.max(3, (L - SLn - 0.6) / Math.max(1, Math.round(L / 8)))) spot(i, t, L, a, d, n); if (L > SLn + 0.6) spot(i, L - SLn - 0.3, L, a, d, n); });
      const goals = () => [...stairs, ...mine.map(q => q.gate)], D = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1]), run = () => walk(bb, c, free, [...walls, ...seg, ...mine.map(q => bbOf(q.poly.map(loc)))], [], goals().map(p => { const q = loc(p), m = loc(centroid(part.outer)), l = Math.hypot(m[0] - q[0], m[1] - q[1]) || 1; return q; }), [bb]);
      const take = score => { const ok = cand.filter(q => mine.every(k => polyDist(k.poly, q.poly) > 2)); if (!ok.length) return false; mine.push(ok.reduce((x, y) => score(y) > score(x) ? y : x)); return true; };
      if (!goals().length) { const m = centroid(part.outer); take(two ? q => D(q.gate, m) : q => -D(q.gate, m)); }
      if (goals().length && (two && goals().length < 2 || apart(goals()) < want)) take(q => Math.max(...goals().map(g => D(g, q.gate))));
      let w = run(); for (let k = 0; k < 12 && w.path.length && w.far > 50; k++) { const z = at(f, ...w.path[0]); if (!take(q => -D(q.gate, z))) break; w = run(); }
      const g = goals(), R = { far: g.length ? w.far : 999, path: w.path.map(p => at(f, ...p)), stairs: g.length, two, gap: apart(g), need: want, gates: g, own: mine.length, lost: w.lost > w.cells * 0.03 }; out.parts.push(R); o.baseStairs.push(...mine);
    }
    o.baseCols = null; const z = out.parts.reduce((m, q) => q.far > m.far ? q : m, out.parts[0]); return Object.assign(out, { far: z.far, two: out.parts.some(q => q.two), ok: out.parts.every(q => q.stairs && !q.lost && q.far <= 50 && (!q.two || q.stairs > 1 && q.gap >= q.need - 0.05)) });
  }
  /** 안 하나의 피난 검토: 동의 층마다, 저층부, 지하. o.escBad 면 기준을 못 채운 안 */
  function egress(S, o) {
    const E = o.esc = { floors: [], bad: [] }, below = o.region === "on" && o.base ? o.base.floors : 0;
    o.towers.forEach((x, i) => {
      escOf(S, o, x); const at = {}; for (const g of x.groups) (at[g.f0] = at[g.f0] || []).push(g);
      for (const gs of Object.values(at)) { const q = Object.assign(floorEscape(gs, below + gs[0].f0 + gs[0].n), { tower: i, from: below + gs[0].f0 + 1, to: below + gs[0].f0 + gs[0].n, sp: x.esc.sp, em: x.esc.em }); q.why = []; if (q.to < 2) { E.floors.push(q); continue; }
        if (q.lost) q.why.push("계단까지 이어지지 않는 자리가 있음"); if (q.far > q.lim) q.why.push(`보행거리 ${q.far.toFixed(1)}m(한도 ${q.lim}m)`); if (q.two && q.stairs < 2) q.why.push("계단이 한 곳뿐(2곳 필요)"); else if (q.two && q.gap < q.need - 0.05) q.why.push(`두 계단 문 사이 ${q.gap.toFixed(1)}m(기준 ${q.need.toFixed(1)}m)`);
        if (q.tight) q.why.push("계단실 길이가 모자람"); if (q.em && q.evs < q.em) q.why.push(`승강기 ${q.evs}대(비상용 ${q.em}대 필요)`); E.floors.push(q); }
    });
    E.base = baseEscape(S, o); if (E.base && !E.base.ok) E.bad.push("저층부 계단");
    if (o.park && !o.park.shell && o.stallPolys.length) { const gates = o.towers.flatMap(x => x.groups.filter(g => g.f0 === 0).flatMap(g => detail(g).stairs.map(q => at(g.w, ...q.gate)))); let m = 0, a = null, b = null; for (const s of o.stallPolys) { const c = centroid(s), g = gates.reduce((p, q) => Math.hypot(q[0] - c[0], q[1] - c[1]) < Math.hypot(p[0] - c[0], p[1] - c[1]) ? q : p, gates[0]); if (!g) break; const d = Math.hypot(g[0] - c[0], g[1] - c[1]); if (d > m) { m = d; a = c; b = g; } } E.park = { far: m, path: a ? [a, b] : [] }; }
    for (const q of E.floors) E.bad.push(...q.why); o.escBad = E.bad.length > 0; return E;
  }

  const withEscape = (S, o) => { parkPlan(S, o); egress(S, o); return o; };
  /** 안 하나의 기둥 모두: 동(층 묶음마다 g.st), 저층부 o.baseCols. 위에서 깎인 층은 아래 기둥 가운데 남는 것만 쓴다 */
  function frame(S, o) {
    const t = S.tower;
    for (const x of o.towers) {
      escOf(S, o, x); const low = x.groups.filter(g => g.f0 === 0); low.forEach(g => { const up = g.w.small && g.use !== t.use && USES[t.use].plan === "corridor"; g.st = structure(g.w, up ? floorPlan(g.w, t) : g.plan, up ? t : Object.assign({}, t, { use: g.use }), x.floors); }); // 소형 평면의 아래층 상가는 위층 방 경계에 맞춘 기둥을 그대로 받는다
      for (const g of x.groups) if (!g.st) {
        const b = low[x.groups.filter(q => q.f0 === g.f0).indexOf(g)] || low[0], [U, V] = axes(g.w), st = structure(g.w, g.plan, Object.assign({}, t, { use: g.use }), x.floors); if (b.st.walls.length || g.w.small && st.walls.length) { g.st = st; continue; }
        const dx = b.w.x - g.w.x, dy = b.w.y - g.w.y, du = dx * U[0] + dy * U[1], dv = dx * V[0] + dy * V[1], h = g.w.L / 2 + EPS, d = g.w.D / 2 + EPS;
        g.st = Object.assign(st, { size: b.st.size, us: b.st.us.map(u => u + du).filter(u => Math.abs(u) <= h), vs: b.st.vs.map(v => v + dv).filter(v => Math.abs(v) <= d), cols: b.st.cols.map(c => Object.assign({}, c, { u: c.u + du, v: c.v + dv })).filter(c => Math.abs(c.u) + c.sx / 2 <= h && Math.abs(c.v) + c.sy / 2 <= d && !g.plan.cores.some(r => c.u > r.u0 && c.u < r.u1 && c.v > r.v0 && c.v < r.v1)) });
      }
    }
    o.colSize = Math.max(0, ...o.towers.map(x => x.groups[0].st.size));
  }
  /** 저층부 기둥 열. 위에 동이 있으면 그 동의 기둥 열을 바깥으로 이어 쓰고, 없으면 저층부의 긴 변에 맞춘 격자를 쓴다. { f 기준틀, us, vs } */
  function podiumGrid(S, o) {
    const span = +S.tower.span || SPAN.open, pts = partsOf(o.base).flatMap(q => q.outer), g = o.region === "on" && o.towers[0].groups[0], f = g ? g.w : null, P = o.base.poly || partsOf(o.base)[0].outer, c = centroid(P), F = f || { x: c[0], y: c[1], a: longest(P), L: 1, D: 1 }, [U, V] = axes(F), loc = p => [(p[0] - F.x) * U[0] + (p[1] - F.y) * U[1], (p[0] - F.x) * V[0] + (p[1] - F.y) * V[1]], q = pts.map(loc);
    const grow = (own, lo, hi) => { let a = own.slice().sort((x, y) => x - y); if (a.length < 2) { const n = Math.max(1, Math.round((hi - lo - 1) / span)); return Array.from({ length: n + 1 }, (_, i) => lo + 0.5 + (hi - lo - 1) * i / n); } for (const [end, dir] of [[lo, -1], [hi, 1]]) { const from = dir > 0 ? a[a.length - 1] : a[0], L = Math.abs(end - from) - 0.5; if (L < 3) continue; const n = Math.max(1, Math.round(L / span)); for (let i = 1; i <= n; i++) a.push(from + dir * L * i / n); a.sort((x, y) => x - y); } return a; };
    const line = k => g && g.st.cols.length ? g.st[k] : g ? (k === "us" ? lines(-g.w.L / 2, g.w.L / 2, span) : lines(-g.w.D / 2, g.w.D / 2, span)) : []; return { f: F, us: grow(line("us"), Math.min(...q.map(x => x[0])), Math.max(...q.map(x => x[0]))), vs: grow(line("vs").filter((v, i, a) => i === 0 || i === a.length - 1 || a.length < 4), Math.min(...q.map(x => x[1])), Math.max(...q.map(x => x[1]))) };
  }
  /** 저층부 기둥. 기존 건물의 기둥은 알 수 없어 비운다 */
  function baseColumns(S, o) {
    if (!o.base || o.base.existing) return []; if (o.baseCols) return o.baseCols; const feet = o.region === "on" ? o.towers.flatMap(x => x.groups.filter(g => g.f0 === 0).map(g => corners(g.w))) : [], G = podiumGrid(S, o), out = [];
    for (const part of partsOf(o.base)) { const q = inset(part.outer, part.outer.map(() => 0.05)) || part.outer; for (const u of G.us) for (const v of G.vs) { const b = box(G.f, u, v, 0.7); if (b.every(p => inside(p, q)) && (!part.hole || polyDist(b, part.hole) > 0.2) && !feet.some(k => inside(at(G.f, u, v), k) || polyDist(b, k) < 0.3) && !(o.baseStairs || []).some(k => polyDist(b, k.poly) < 0.05)) out.push(b); } } return o.baseCols = out;
  }
  /** 저층부 점포 나누기: 칸막이는 기둥 열 위에, 가게 앞 통로 벽은 깊이 T 에. { walls: [[a, b]], fronts: [[a, b]] 유리, doors: [점, 안쪽 방향] } 대지좌표 */
  function shopPlan(S, o, upper) { // upper: 2층부터는 가게 문이 안쪽 통로로 나므로 폭 2.5m 통로를 비운다
    const PASS = 2.5;
    const G = podiumGrid(S, o), [U, V] = axes(G.f), out = { walls: [], fronts: [], doors: [] }, cores = o.region === "on" ? o.towers.flatMap(t => t.groups.filter(g => g.f0 === 0).flatMap(g => g.plan.cores.map(r => localRect(g.w, r)))) : [], add = (p, d, t) => [p[0] + d[0] * t, p[1] + d[1] * t];
    for (const { outer: p, hole } of partsOf(o.base)) {
      const T = 9, q = hole ? null : inset(p, p.map(() => T)), deep = q && q.length === p.length && inset(p, p.map(() => T + 3));
      p.forEach((a, i) => { const b = p[(i + 1) % p.length], L = Math.hypot(b[0] - a[0], b[1] - a[1]); if (L < 5) return; const d = [(b[0] - a[0]) / L, (b[1] - a[1]) / L], n = [-d[1], d[0]], slim = upper && !deep && L < 24, alongU = Math.abs(d[0] * U[0] + d[1] * U[1]) > 0.7, ax = alongU ? U : V, k = d[0] * ax[0] + d[1] * ax[1], a0 = (a[0] - G.f.x) * ax[0] + (a[1] - G.f.y) * ax[1], ts = (alongU ? G.us : G.vs).map(x => (x - a0) / k).filter(t => t > 0.2 && t < L - 0.2).sort((x, y) => x - y), lo = deep ? (q[i][0] - a[0]) * d[0] + (q[i][1] - a[1]) * d[1] : 0, hi = deep ? (q[(i + 1) % q.length][0] - a[0]) * d[0] + (q[(i + 1) % q.length][1] - a[1]) * d[1] : L;
        const cuts = [0, ...ts, L]; for (let j = 0; j + 1 < cuts.length; j++) { const x = cuts[j] + 0.5, y = cuts[j + 1] - 0.5; if (y - x < 1.5) continue; out.fronts.push([add(a, d, x), add(a, d, y)]); out.doors.push([add(a, d, (x + y) / 2), n]); }
        for (const t of ts) { if (slim) break; if (t < lo + 1.5 || t > hi - 1.5) continue; const z = add(a, d, t), hit = [p, hole].filter(Boolean).flatMap(l => cut(l, z, n).flat()).filter(x => x > 0.5), h0 = Math.min(...hit); let e = deep ? T : h0 < 16 ? (!upper ? h0 : n[0] * 0.37 + n[1] > 0 ? h0 - PASS : 0) : h0 < 24 ? (upper ? (h0 - PASS) / 2 : h0 / 2) : T; for (const c of cores) for (const [x] of cut(c, z, n)) if (x > 0 && x - 2 < e) e = x - 2; if (upper && o.shopCut != null) e = Math.min(e, o.shopCut); if (e > 3) out.walls.push([z, add(z, n, e)]); }
        if (deep && hi - lo > 3) out.walls.push([q[i], q[(i + 1) % q.length], 1]); });
    }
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
  const MOD = 8.4;
  /** 동의 기둥·벽이 내려와 못 쓰는 주차칸의 이름들 */
  function blocked(S, o) {
    const { f } = S.basement, bad = new Set(); if (!f) return bad; const [U, V] = axes(f);
    const hit = p => { const dx = p[0] - f.x, dy = p[1] - f.y, u = dx * U[0] + dy * U[1], v = dx * V[0] + dy * V[1], i = Math.floor(u / MOD), k = Math.floor(v / 16), a = u - i * MOD - 0.45, b = v - k * 16; if (a > 0 && a < 7.5 && (b < 5 || b > 11)) bad.add([i, k, b > 11 ? 1 : 0, Math.floor(a / 2.5)].join()); };
    for (const x of o.towers) for (const g of x.groups) if (g.f0 === 0) {
      for (const c of g.st.cols) colRect(g.w, c).forEach(hit);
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
    const [, along, s] = cand, r = Object.assign({}, w, { ref: w.ref || w }), n = along ? U : V;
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
    t.fh = t.fh || U.fh; t.unitArea = t.unitArea || U.unit; t.gapK = t.gapK == null ? U.gapK : t.gapK; t.minGap = U.gapK || area(S.site.poly) >= 3000 ? U.minGap : 6; /* 작은 대지의 비주거 동은 6m까지(추정 — 확인 필요) */ t.maxFloors = t.maxFloors || U.maxFloors || MAX_FLOORS; t.coreS = !!law.daylight; t.coreW = S.siteArea < 3000 ? 7 : CORE_W; /* 작은 대지는 계단 하나를 코어 밖 끝에 둔다고 보고 코어를 좁힌다 */
    // 탑의 아래쪽 층을 쓰는 복합자산. floors(층수)나 pct(탑 연면적 비율)로 받는다
    t.mix = (t.mix || []).filter(q => USES[q.use] && q.use !== t.use && (q.floors > 0 || q.pct > 0)).map(q => ({ use: q.use, pct: q.pct, floors: Math.round(q.floors || 0), fh: q.fh || USES[q.use].fh, unitArea: q.unitArea || USES[q.use].unit }));
    // 아주 작은 대지에서는 저층부를 따로 넓히지 못한다. 저층부 자산을 한 동의 아래층에 쌓는다
    if (S.mode !== "extend" && S.siteArea < TINY_SITE && S.podium && USES[t.use].plan !== "hall" && t.forms.includes("tower")) { const pm = (S.podium.mix || []).filter(q => USES[q.use] && q.floors > 0), L = pm.length ? pm : S.podium.floors > 0 ? [{ use: S.podium.use || "retail", floors: S.podium.floors }] : []; if (L.length && L.every(q => USES[q.use].plan === "open" && q.use !== t.use)) { const fh = S.podium.fh || USES.retail.fh, low = L.flatMap(q => Array.from({ length: Math.round(q.floors) }, () => q.use)).map((use, i) => ({ use, floors: 1, fh: i ? Math.min(fh, 3.5) : fh, unitArea: 0 })); t.mix = low.concat(t.mix); /* 2층부터는 층고 3.5m(추정): 작은 코어의 계단이 들어가는 높이 */ S.podium = Object.assign({}, S.podium, { floors: 0, mix: [] }); S.stacked = true; } }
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
    S.baseFar = S.base ? S.base.far : 0; S.basement = basementGrid(S.site, Math.min(2, Math.max(1, Math.min(...S.clear)))); // 지상 건물이 경계에 더 붙으면 지하 외벽도 따라가 코어가 벽 밖으로 나가지 않는다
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
    const p = ws.map(w => floorPlan(w, tt)); if (p.some(x => x.bad)) return false; if (!USES[tt.use].unitWord) return true;
    const u = p.flatMap(x => x.units);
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
          if (ws && (ws.some(w => w.D < minD || w.L < minD) || !roomy(ws, q ? { use: q.use, unitArea: q.unitArea, combo: t.combo, coreS: t.coreS, coreW: t.coreW, span: t.span } : t))) ws = null;
        }
        if (!ws) { x.stop = true; continue; }
      }
      const A = ws.reduce((s, w) => s + wingArea(w), 0);
      if (far + A > S.maxFar * 1.0001 || (resMax && !q && res + A > resMax * 1.0001)) { x.stop = true; continue; }
      if (cut || !x.groups.length || x.q !== q) {
        x.q = q; x.cur = ws; const tt = q ? { use: q.use, unitArea: q.unitArea, combo: t.combo, coreS: t.coreS, coreW: t.coreW, span: t.span } : t; x.plan = ws.map(w => floorPlan(w, tt));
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
      [isHousing(T.use) && L.aptSetback !== 0, "이격", `공동주택은 대지 경계에서 ${L.aptSetback == null ? 3 : L.aptSetback}m를 띄우는 것으로 계산해 이 대지에는 들어갈 폭이 남지 않습니다. 옆 필지를 함께 넣거나, 띄우는 거리가 짧은 연립·다세대(4층 이하)나 다른 자산으로 검토해 보세요.`, { law: Object.assign({}, L, { aptSetback: 0 }) }],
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
    const e = exposure(o, S.law.lat || 37.5, 12, 18, 1); o.sunAvg = e.sunAvg; o.sunPct = e.sunPct; o.viewPct = e.viewPct; o.edited = true; return { opt: withEscape(S, o) };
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
    const shp = shapes(t, S), step = S.siteArea < TINY_SITE ? 0.4 : S.siteArea < SMALL_SITE ? 2 : Math.max(3, Math.sqrt(S.siteArea) / 26), jobs = [];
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
        // 아주 작은 대지: 건축 가능선에 딱 붙인 자리를 25cm 씩 밀어 본다. 반대로 돌려 코어가 다른 끝에 오는 것도 본다
        if (rg === "ground" && S.siteArea < TINY_SITE && s.wings[0].small) host.forEach((A, i) => { const B = host[(i + 1) % host.length], L = edgeL(host, i); if (L < 4) return; const d = [(B[0] - A[0]) / L, (B[1] - A[1]) / L], n = [-d[1], d[0]], e = Math.atan2(d[1], d[0]), w = s.wings[0], turn = (((e / DEG - a) % 90) + 90) % 90; if (Math.min(turn, 90 - turn) > 1) return; for (const [along, dep, r] of [[w.L, w.D, 0], [w.D, w.L, Math.PI / 2]]) for (let u = along / 2; u <= L - along / 2; u += 0.25) for (const z of [0, Math.PI]) { const v = dep / 2 + S.clear[i] + 0.02; tryAt([A[0] + d[0] * u + n[0] * v, A[1] + d[1] * u + n[1] * v], e + r + z); } });
        // 저층부 외벽에 0.5m 안쪽으로 나란히 붙인 자리: 폭이 빠듯한 유형은 격자로는 놓이지 않는다
        if (rg === "on" && s.wings.length === 1) for (const q of partsOf(S.base)) q.outer.forEach((A, i) => { const B = q.outer[(i + 1) % q.outer.length], L = edgeL(q.outer, i), d = [(B[0] - A[0]) / L, (B[1] - A[1]) / L], n = [-d[1], d[0]], e = Math.atan2(d[1], d[0]), w = s.wings[0], turn = (((e / DEG - a) % 90) + 90) % 90; if (Math.min(turn, 90 - turn) > 1) return; for (const [along, dep, r] of w.L === w.D ? [[w.L, w.D, 0]] : [[w.L, w.D, 0], [w.D, w.L, Math.PI / 2]]) for (const k of [0, 0.25, 0.5, 0.75, 1]) { const u = along / 2 + 0.5 + (L - along - 1) * k, v = dep / 2 + 0.5; if (L >= along + 1) tryAt([A[0] + d[0] * u + n[0] * v, A[1] + d[1] * u + n[1] * v], e + r); } });
        for (const r of s.wings.length > 1 ? [0, 90, 180, 270] : s.wings[0].small && S.siteArea < TINY_SITE ? [0, 90, 180, 270] : s.form === "tower" && !s.wings[0].small ? [0] : [0, 90]) for (let u = -R; u <= R; u += step) {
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
    const options = rank(list, spec.priority, spec.target, t.use); for (const o of options) { if (late()) { yield prog(); mark = now(); } withEscape(S, o); }
    const late2 = o => (o.parkShort ? 2 : 0) + (o.escBad ? 1 : 0); if (new Set(options.map(late2)).size > 1) { options.sort((a, b) => late2(a) - late2(b)); options.forEach((o, i) => { o.rank = i + 1; }); } // 법정 주차를 그려 내지 못한 안은 뒤로
    return { S, tried, found: list.length, options };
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
  /** 피난 검토 줄들. 숫자는 도면에 그린 문과 복도에서 잰다 */
  function escapeChecks(S, o, add, nf) {
    const E = o.esc || egress(S, o), F = E.floors.filter(q => q.to >= 2), m1 = x => x.toFixed(1), fl = q => `${o.towers.length > 1 ? q.tower + 1 + "동 " : ""}${q.from === q.to ? q.to + "층" : q.from + "~" + q.to + "층"}`, max = (L, f) => L.reduce((a, b) => f(b) > f(a) ? b : a, L[0]);
    if (F.length) {
      const q = max(F, x => x.far / x.lim), lost = F.find(x => x.lost), dc = F.some(x => x.use === "datacenter"); add(lost || q.far > q.lim ? "bad" : "ok", "계단까지 보행거리", lost ? `${fl(lost)}에 계단까지 이어지지 않는 자리가 있음` : `방 안 가장 먼 곳에서 문과 복도를 따라 잰 거리 ${m1(q.far)}m(${fl(q)}), 한도 ${q.lim}m(내화구조)${q.far > q.lim ? ". 계단을 더 두어야 함" : ""}${dc ? ". 서버 랙을 돌아가는 거리는 빼고 잼" : ""}`);
      const T = F.filter(x => x.two), no = T.find(x => x.stairs < 2), sh = T.filter(x => x.stairs > 1), t = sh.length && sh.reduce((a, b) => b.gap / b.need < a.gap / a.need ? b : a);
      if (no) add("bad", "직통계단 2개소", `${fl(no)}은 거실 바닥이 ${nf(no.net)}㎡라 계단이 두 곳 필요한데 한 곳뿐임`); else if (t) add(t.gap < t.need - 0.05 ? "bad" : "ok", "직통계단 2개소", `가장 빠듯한 층(${fl(t)})에서 두 계단 문 사이 ${m1(t.gap)}m, 기준 ${m1(t.need)}m 이상(평면 대각선의 1/3, 스프링클러를 설치할 때)`); else add("ok", "직통계단", "이 규모에서는 계단 한 곳으로 됨");
      if (F.some(x => x.apt)) add("need", "세대 대피공간", "계단을 하나만 쓰는 4층 이상 세대는 발코니에 대피공간(세대별 2㎡, 이웃과 함께 쓰면 3㎡)이나 경량칸막이, 하향식 피난구를 둬야 함. 도면에는 그리지 않음");
      if (!F.some(x => x.tight) && E.floors.some(q => q.to < 2 && q.tight)) add("need", "1층 계단", "1층 층고가 높아 계단실 안에서 두 번 꺾는 것으로는 길이가 모자람. 첫 단을 코어 밖에서 시작하거나 한 번 더 꺾어야 함");
      if (F.some(x => x.tight)) add("bad", "계단실 크기", "층고에 비해 계단실 길이가 모자람. 코어를 키워야 함");
      const sp = F.filter(x => x.sp); if (sp.length) { const miss = sp.find(x => x.vests < x.stairs); add(miss ? "bad" : "ok", "특별피난계단", miss ? `${fl(miss)} 계단에 부속실 자리가 없음` : `계단마다 부속실(안치수 3㎡ 이상)을 그림${(o.bFloors || 0) >= 3 ? `. 지하 ${o.bFloors}층에서 올라오는 계단도 해당` : ""}. 배연설비나 밖으로 여는 창이 필요함`); }
      const em = F.filter(x => x.em); if (em.length) { const q = max(em, x => x.em), miss = em.find(x => x.evs < x.em || !x.apt && x.lob < 6 * x.em); add(miss ? "bad" : "ok", "비상용 승강기", miss ? `${fl(miss)}에 승강기 ${miss.evs}대, 승강장 ${m1(miss.lob)}㎡. ${miss.em}대와 승강장 ${6 * miss.em}㎡ 이상이 필요함` : `동마다 ${q.em}대 이상(높이 31m 초과). 승용 승강기를 비상용 구조로 쓰고 승강기홀을 방화문으로 막아 승강장(1대에 6㎡ 이상)으로 씀`); }
      else if (o.height > 31) add("ok", "비상용 승강기", "높이 31m를 넘는 층의 바닥 합계가 500㎡ 이하라 두지 않아도 됨(설비기준 규칙 제9조)");
    }
    const B = E.base; if (B) { const q = max(B.parts, x => x.far), g = B.parts.filter(x => x.two && x.stairs > 1).sort((a, b) => a.gap - a.need - b.gap + b.need)[0], own = B.parts.reduce((s, x) => s + x.own, 0); add(B.ok ? "ok" : "bad", "저층부 피난", `2층 이상에서 계단까지 가장 먼 곳 ${q.stairs ? m1(q.far) + "m, 한도 50m" : "계단 없음"}${B.parts.some(x => x.lost) ? ", 계단까지 이어지지 않는 자리가 있음" : ""}${g ? `, 두 계단 사이 ${m1(g.gap)}m(기준 ${m1(g.need)}m)` : ""}${own ? `. 저층부 전용 계단 ${own}곳을 더 그림` : ". 위층 동의 계단을 함께 씀"}${isApt(S.tower.use) && o.region === "on" ? ". 주택과 상가의 계단은 나눔" : ""}`); }
    if (E.park && S.mode !== "extend") add(E.park.far > 50 ? "need" : "ok", "지하주차장 피난", `가장 먼 주차칸에서 계단까지 직선으로 ${m1(E.park.far)}m. 주차장은 거실이 아니라 보행거리 한도가 바로 걸리지는 않으나 50m를 참고로 봄${E.park.far > 50 ? ". 계단을 더 두는 것이 좋음" : ""}`);
    const fire = []; for (const q of F) { const low = Math.ceil(q.plate / 3000 - 1e-9), up = Math.ceil(q.plate / 1500 - 1e-9); if (q.from <= 10 && low > 1) fire.push(`10층 이하 한 층 ${nf(q.plate)}㎡를 ${low}개 이상`); if (q.to >= 11 && up > 1) fire.push(`11층 이상 한 층 ${nf(q.plate)}㎡를 ${up}개 이상`); } if (o.base && !o.base.existing && o.base.area > 3000) fire.push(`저층부 한 층 ${nf(o.base.area)}㎡를 ${Math.ceil(o.base.area / 3000)}개 이상`);
    if (o.far > 1000) add("need", "방화구획", `층마다 구획하고${fire.length ? ` ${[...new Set(fire)].join(", ")}으로 나눠야 함` : " 한 층 안에서는 더 나누지 않아도 됨"}(스프링클러 설치, 11층 이상은 불연 마감 기준). 구획선은 도면에 그리지 않음`);
    if (o.floors >= 50 || o.height >= 200) add("need", "피난안전구역", "초고층이라 30개 층마다 한 층을 비워야 함. 이 안의 면적에서는 빼지 않음. 피난용 승강기도 필요함"); else if (o.floors >= 30 || o.height >= 120) add("need", "피난안전구역", "30층 또는 120m 이상이라 가운데 층 위아래 5개 층 안에 피난안전구역 한 층을 두거나 계단 폭을 넓혀야 함. 이 안의 면적에서는 빼지 않음. 피난용 승강기도 필요함");
    const below = o.region === "on" && o.base ? o.base.floors : 0, roof = o.towers.map((t, i) => { let a = 0; for (const g of t.groups) a += wingArea(g.w) * Math.max(0, below + g.f0 + g.n - Math.max(10, below + g.f0)); return [a, i, Math.max(...t.groups.filter(g => g.z1 >= t.z - 0.01).map(g => Math.min(g.w.L, g.w.D)))]; }).filter(x => x[0] >= 10000); if (roof.length) add("need", "옥상 구조공간", `11층 이상 바닥 합계가 10,000㎡ 이상인 동이 있어 옥상에 헬리포트나 지름 10m 구조공간이 필요함. 옥탑과 겹치지 않게 잡아야 함`);
  }
  function checks(S, o, e) {
    const u = S.tower.use, out = [], add = (level, name, text) => out.push({ level, name, text }), nf = v => Math.round(v).toLocaleString("ko-KR"), homes = ["housing"].includes(u), below = o.region === "on" && o.base ? o.base.floors : 0;
    const zr = zoneRules(S.law.zone, o.mix.map(q => q.use)), over = S.law.planFar && o.farPct > S.law.planFar * 1.001, zover = zr.farMax && o.farPct > zr.farMax * 1.001;
    if (zr.ban) add("bad", "용도 허용", zr.other ? `${zr.name}에는 공동주택만 지을 수 없음. 상업시설 같은 주거 아닌 용도를 연면적의 ${zr.other}% 이상 섞어야 함(준주택인 오피스텔·노인복지주택은 빼고 셈)` : `${zr.name}에는 ${USES[zr.ban].name}을 지을 수 없음`);
    else if (zr.other && homes) { const all = o.mix.reduce((s, q) => s + q.gfa, 0), pct = o.mix.filter(q => !LIVING.includes(q.use)).reduce((s, q) => s + q.gfa, 0) / all * 100; add(pct < zr.other ? "bad" : "ok", "주거 아닌 용도 비율", `지상 연면적의 ${pct.toFixed(1)}%, 기준 ${zr.other}% 이상(별표 16)`); }
    if (zr.resFar && homes) add("need", "주거 부분 용적률", `${(o.towerGfa / S.siteArea * 100).toFixed(0)}%, 한도 ${zr.resFar}%. ${zr.text}`);
    const high = S.law.planFloors && o.floors > S.law.planFloors;
    if (over || zover || high) add("need", "계획 변경 필요", [high ? `지구단위계획 층수 ${S.law.planFloors}층을 넘음` : "", over ? `지구단위계획 용적률 ${S.law.planFar}%를 넘음` : "", zover ? `${zr.name}: ${zr.text}` : ""].filter(Boolean).join(". "));
    escapeChecks(S, o, add, nf);
    const tot = grossOf(o), ret = shareOf(o, areaOf(o, "retail"));
    if (TRAFFIC[u] && tot >= TRAFFIC[u]) add("need", "교통영향평가", `${USES[u].name} 연면적 ${nf(tot)}㎡, 기준 ${nf(TRAFFIC[u])}㎡`); else if (ret >= TRAFFIC.retail) add("need", "교통영향평가", `상업시설 연면적 ${nf(ret)}㎡, 기준 ${nf(TRAFFIC.retail)}㎡`);
    if (o.far + (o.bArea || 0) >= 100000) add("need", "환경영향평가(서울)", `연면적 ${nf(o.far + (o.bArea || 0))}㎡, 기준 100,000㎡`);
    if (["office", "officetel"].includes(u) && tot >= 25000 || ret >= 15000) add("need", "과밀부담금(서울)", u === "officetel" && ret < 15000 ? "업무시설 25,000㎡ 이상. 오피스텔에 붙는지는 확인 필요" : "업무 25,000㎡ 또는 판매 15,000㎡ 이상");
    if (["office", "officetel", "hotel"].includes(u) || ret) if (o.far >= 5000) add("need", "공개공지", `업무·판매·숙박 5,000㎡ 이상이라 둬야 함. 서울은 대지의 10%, 폭 ${PLAZA_W}m 이상. ${o.openArea ? `이 안은 ${o.open.map(x => x.kind).join(", ")} ${nf(o.openArea)}㎡(대지의 ${o.openPct.toFixed(1)}%)${o.openPct < 10 ? "로 모자랄 수 있음" : ""}` : "이 안에는 따로 잡아 둔 자리가 없음"}`);
    if (u === "datacenter") { const q = powerOf(tot, Object.assign({}, ECON.datacenter, ((e || {}).by || {}).datacenter)); o.mw = q.mw; if (q.mw >= 10) add("need", "전력계통영향평가", `수전 약 ${nf(q.mw)}MW, 기준 10MW. ${q.cap && q.cap < q.area ? `면적으로는 약 ${nf(q.area)}MW까지 담지만 전력 한도 ${nf(q.cap)}MW에서 멈춤` : "면적보다 전력이 먼저 한도가 될 수 있음"}`); }
    if (u === "senior") { add(o.units >= 30 ? "ok" : "bad", "노인복지주택 세대수", `${nf(o.units)}세대, 기준 30세대 이상`); add(S.tower.unitArea >= 20 ? "need" : "bad", "노인복지주택 시설", "침실 20㎡ 이상, 식당·의료·체력단련실 등 공용시설을 갖춰야 함"); add("need", "주차 기준 확인", `면적 기준(200㎡당 1대)으로 ${nf(o.cars)}대. 세대당 ${S.tower.unitArea <= 60 ? 0.2 : 0.3}대를 적용하면 본 용도는 ${nf(Math.ceil(o.units * (S.tower.unitArea <= 60 ? 0.2 : 0.3)))}대. 구청 확인 필요`); }
    if (S.mode !== "extend" && o.parkShort) add("bad", "법정 주차", `법정 ${nf(o.cars)}대를 지하에 그려 넣지 못함. 경사로, 자동차용 승강기, 기계식을 모두 시험함. 규모를 줄이거나 저층부 모양을 바꾸거나 주차 완화를 검토해야 함`);
    else if (S.mode !== "extend" && o.park) {
      if (o.park.kind === "shaft") add("need", "주차 방식", `대지가 작아 차로를 낼 수 없어 지하 승강기식 기계주차 ${o.park.lifts}기로 그림(한 기가 지하 한 층 깊이에 4대, 기계 크기 7.2 × 6.6m는 추정). 방향전환장치는 기계 안에 두는 것으로 보고, 1층에 도로까지 이어지는 차로${o.cars > 20 ? `와 차가 기다릴 자리 ${Math.ceil((o.cars - 20) / 20)}대분` : ""}이 필요함(주차장법 시행규칙 제16조의2)${o.park.over ? `. 기계 자리 위에 ${isApt(u) ? "세대 벽" : `기둥 ${o.park.over}개`}이 걸려 전이보가 필요함` : ""}. 조례가 이 용도에 기계식을 허용하는지 확인 필요. 1층에서 기계가 차지하는 약 ${nf(47.5 * o.park.lifts)}㎡는 면적표에서 빼지 않음. 기계실·전기실 자리도 따로 잡아야 함`);
      else if (o.mech) add("need", "주차 방식", `대지가 작아 자주식으로는 지하 ${SELF_MAX}층 안에 법정 대수가 들어가지 않아 기계식으로 그림(한 칸 2.35 × 5.5m, 추정). 조례가 기계식 비율이나 용도를 제한하는지, 장치 규격이 맞는지 확인해야 함${o.bFloors > SELF_MAX ? `. 지하 ${o.bFloors}층이라 규모를 줄이거나 주차 완화를 검토해야 함` : ""}`);
      if (o.park.kind === "lift") add("need", "주차 방식", `경사로가 들어갈 자리가 없어 자동차용 승강기 ${o.park.lifts}대로 그림(30대마다 1대, 주차장법 시행규칙 제6조). 승강기 앞 대기 자리와 허가권자 협의가 필요함`);
      if ((o.park.moved || []).length) add("need", "지하 기둥", `위층 기둥 ${o.park.moved.length}개를 차로 밖으로 최대 ${o.park.shift.toFixed(1)}m 옮겨 그림. 1층 바닥에 전이보가 필요하니 구조 검토로 확인`);
      if (o.park.clash) add("need", "지하 기둥", `위층 기둥 ${o.park.clash}개가 지하 차로에 걸리고 옮길 자리가 없음. 기둥 배치를 바꿔야 함`);
    }
    if (o.base && o.base.existing) add("need", "구조 확인", "기존 기둥·기초의 여유와 내진 성능은 구조기술사 검토가 있어야 함");
    return out;
  }

  /** 입면: 바깥 법선 n 쪽에서 본 면들을 뒤에서 앞 순서로. x 는 화면 오른쪽 좌표 */
  function elevation(o, n) {
    const r = [-n[1], n[0]], X = p => p[0] * r[0] + p[1] * r[1], Z = p => p[0] * n[0] + p[1] * n[1], out = [];
    const add = (p, z0, z1, extra) => p.forEach((a, i) => { const b = p[(i + 1) % p.length], l = Math.hypot(b[0] - a[0], b[1] - a[1]), k = ((b[1] - a[1]) * n[0] - (b[0] - a[0]) * n[1]) / l; if (k > 0.05) out.push(Object.assign({ x0: Math.min(X(a), X(b)), x1: Math.max(X(a), X(b)), z0, z1, len: l, k, depth: (Z(a) + Z(b)) / 2 }, extra, extra.g ? { wins: detail(extra.g).opens.filter(q => q.t === "win" && q.ext && q.side === ["v0", "u1", "v1", "u0"][i]).map(q => { const c = localRect(extra.g.w, q.r).map(X); return { x0: Math.min(...c), x1: Math.max(...c), sill: q.sill, head: q.head, curtain: q.curtain }; }) } : null)); });
    if (o.base) partsOf(o.base).forEach(q => q.loops.forEach(l => add(l, 0, o.base.top, { base: true, floors: o.base.floors })));
    o.towers.forEach((t, i) => t.groups.forEach(g => add(corners(g.w), g.z0, g.z1, { tower: i, floors: g.n, g })));
    return out.sort((a, b) => a.depth - b.depth);
  }

  /** 직선(p, 방향 d)이 다각형을 지나는 구간들 */
  function cut(poly, p, d) {
    const ts = [];
    for (let i = 0; i < poly.length; i++) { const a = poly[i], b = poly[(i + 1) % poly.length], sa = d[0] * (a[1] - p[1]) - d[1] * (a[0] - p[0]), sb = d[0] * (b[1] - p[1]) - d[1] * (b[0] - p[0]); if ((sa > 0) === (sb > 0)) continue; const k = sa / (sa - sb), q = [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k]; ts.push((q[0] - p[0]) * d[0] + (q[1] - p[1]) * d[1]); }
    ts.sort((a, b) => a - b); const out = []; for (let i = 0; i + 1 < ts.length; i += 2) out.push([ts[i], ts[i + 1]]); return out;
  }

  // ── 지하주차장 배치: 경사로, 차로, 회차 자리, 기둥, 코어를 넣고 실제로 그린 칸을 센다 ───
  // 주차장법 시행규칙 제3조(일반형 2.5×5.0, 확장형 2.6×5.2, 장애인 3.3×5.0m), 제6조제1항(직각주차 차로 6m, 경사로 직선 3.3m·50대 이상 왕복 6m, 종단경사 17%, 도로 쪽 3m와 완화구간 8.5%, 자동차용 승강기 30대마다 1대), 제11조제4항(50대 이상은 확장형 30%)
  const LANE = 6, STALL_D = 5.2, B_FH = 3.6, RAMP_L = 6 + (B_FH - 6 * 0.085) / 0.17, LIFT = [3.6, 6.5], SHAFT = [7.2, 6.6], SHAFT_MAX = 2, MECH_W = 2.35, MECH_D = 5.5; // 승강기 칸과 기계식 한 칸은 추정(확인 필요)
  const minus = (L, a, b) => { // 수만 번 불리므로 배열을 덜 만든다
    const out = []; for (const q of L) { const x = q[0], y = q[1]; if (b <= x || a >= y) { out.push(q); continue; } const m = Math.min(y, a), n = Math.max(x, b); if (m - x > EPS) out.push([x, m]); if (y - n > EPS) out.push([n, y]); } return out;
  };
  const both = (A, B) => { const out = []; for (const p of A) for (const q of B) { const a = Math.max(p[0], q[0]), b = Math.min(p[1], q[1]); if (b - a > EPS) out.push([a, b]); } return out; };
  /** 가로 띠 v0~v1 전체가 다각형 안에 드는 u 구간 */
  function bandIn(p, v0, v1) {
    const vs = [v0 + 1e-4, v1 - 1e-4, ...p.map(q => q[1]).flatMap(v => v > v0 && v < v1 ? [v - 1e-4, v + 1e-4] : [])].filter(v => v > v0 && v < v1); let out = null;
    for (const v of vs) { const c = cut(p, [0, v], [1, 0]); out = out ? both(out, c) : c; if (!out.length) return out; } return out;
  }
  /** 볼록한 장애물이 띠와 겹치는 u 범위 */
  function shade(q, v0, v1, m) {
    let lo = Infinity, hi = -Infinity; for (const z of q) { if (z[1] < lo) lo = z[1]; if (z[1] > hi) hi = z[1]; } if (hi < v0 - m || lo > v1 + m) return null;
    let p = q.slice(); for (const [s, c] of [[1, v0 - m], [-1, v1 + m]]) { const r = []; for (let i = 0; i < p.length; i++) { const a = p[i], b = p[(i + 1) % p.length], da = s * (a[1] - c), db = s * (b[1] - c); if (da >= 0) r.push(a); if ((da < 0) !== (db < 0)) r.push([a[0] + (b[0] - a[0]) * da / (da - db), c]); } p = r; if (!p.length) return null; }
    const u = p.map(x => x[0]); return [Math.min(...u) - m, Math.max(...u) + m];
  }
  const rectP = (a, b, c, d) => [[a, c], [b, c], [b, d], [a, d]];
  /** 한 층 배치. G: 지하 윤곽·막는 것(코어 blocks, 기둥 cols, 동 발자국 feet)의 지역좌표. q: 칸 치수와 경사로 조건 */
  function parkFloor(G, v0, q, ramp) {
    const pitch = LANE + 2 * q.D, rows = [], ks = [], hard = G.blocks, ro = ramp ? [rectP(ramp.a, ramp.b, ramp.v0 + 0.25, ramp.v1 - 0.25)] : [], memo = G.memo || (G.memo = new Map()), // 코어와 기둥은 경사로를 어디에 두든 그대로라 띠마다 한 번만 잰다
      keep = (a, b, m, f) => { let L = memo.get(a); if (!L) memo.set(a, L = []); for (const x of L) if (x.b === b && x.m === m) return x.v; const v = f(); L.push({ b, m, v }); return v; },
      free = (a, b, m) => { let L = keep(a, b, m, () => { let L = bandIn(G.p, a, b); for (const o of hard) { const s = shade(o, a, b, m); if (s) L = minus(L, s[0], s[1]); } return L; }); for (const o of ro) { const s = shade(o, a, b, m); if (s) L = minus(L, s[0], s[1]); } return L; },
      posts = (a, b) => keep(a, b, -1, () => G.cols.map(c => shade(c, a, b, 0)).filter(Boolean));
    for (let k = Math.floor((G.v0 - v0) / pitch) - 1; v0 + k * pitch < G.v1; k++) { const a = v0 + k * pitch, segs = free(a, a + LANE, 0.2).filter(s => s[1] - s[0] >= 7.5); if (segs.length) ks.push({ k, a, b: a + LANE, segs: segs.map(s => ({ s, k, a, b: a + LANE, links: [] })) }); }
    const segs = ks.flatMap(x => x.segs), links = [];
    for (const x of ks) { const y = ks.find(z => z.k === x.k + 1); if (!y) continue; const mid = free(x.b, y.a, 0.2); for (const p of x.segs) for (const r of y.segs) for (const [a, b] of both(both(mid, [p.s]), [r.s])) { if (b - a < LANE) continue; const put = u => { const l = { u0: u, u1: u + LANE, v0: x.b, v1: y.a, p, r }; links.push(l); p.links.push(l); r.links.push(l); }; put(a); if (b - a > 24) put(b - LANE); } }
    const home = ramp ? segs.find(s => s.k === ramp.k && s.s[0] <= ramp.a + 0.5 && s.s[1] >= ramp.b - 0.5) : segs.slice().sort((a, b) => b.s[1] - b.s[0] - a.s[1] + a.s[0])[0]; if (!home) return null;
    const live = new Set([home]), todo = [home]; while (todo.length) { const s = todo.pop(); for (const l of s.links) for (const t of [l.p, l.r]) if (!live.has(t)) { live.add(t); todo.push(t); } }
    const use = links.filter(l => live.has(l.p)), turns = [];
    for (const s of live) for (const side of [1, -1]) {
      const a = side > 0 ? s.b : s.a - q.D, b = a + q.D; let L = both(free(a, b, 0.1), [s.s]); for (const h of posts(a, b)) L = minus(L, h[0] - 0.05, h[1] + 0.05); for (const l of use) if (l.v0 < b - EPS && l.v1 > a + EPS) L = minus(L, l.u0, l.u1);
      for (const x of L) if (x[1] - x[0] >= q.w) rows.push({ s, side, a, b, x });
    }
    // 막다른 끝에는 차를 돌릴 자리(칸 두 개 너비)를 비운다
    for (const s of live) for (const [end, dir] of [[s.s[0], 1], [s.s[1], -1]]) {
      if (s.s[1] - s.s[0] < 14 && dir < 0 && turns.some(t => t.s === s)) continue; if (s.links.some(l => use.includes(l) && Math.abs((dir > 0 ? l.u0 : l.u1) - end) < 2) || (ramp && ramp.k === s.k && Math.abs((dir > 0 ? ramp.a : ramp.b) - end) < 2)) continue;
      const r = rows.find(r => r.s === s && Math.abs((dir > 0 ? r.x[0] : r.x[1]) - end) < 1.5 && r.x[1] - r.x[0] >= 5); if (!r) continue; const t = dir > 0 ? [r.x[0], r.x[0] + 5] : [r.x[1] - 5, r.x[1]]; r.x = dir > 0 ? [t[1], r.x[1]] : [r.x[0], t[0]]; turns.push({ s, u0: t[0], u1: t[1], v0: r.a, v1: r.b });
    }
    const inFeet = (u, v) => G.feet.some(f => inside([u, v], f)), fit = (r, w) => { const [a, b] = r.x, own = !inFeet((a + b) / 2, r.side > 0 ? r.a + 1 : r.b - 1), g = own ? 0.9 : 0, t = 3 * w + g, n = Math.floor((b - a + g + 1e-6) / t); return { own, n: n * 3 + Math.max(0, Math.min(2, Math.floor((b - a - n * t + 1e-6) / w))) }; };
    let total = 0; for (const r of rows) { r.w = q.w; Object.assign(r, fit(r, r.w)); total += r.n; }
    if (q.wide) { let e = 0; for (const r of rows.slice().sort((a, b) => b.n - a.n)) { if (e >= total * 0.3) break; const f = fit(r, 2.6); total += f.n - r.n; r.n = f.n; r.w = 2.6; e += f.n; } }
    const hits = [], lanes = [...live].map(s => rectP(s.s[0], s.s[1], s.a, s.b)).concat(use.map(l => rectP(l.u0, l.u1, l.v0, l.v1))); for (const [c, x0, x1, y0, y1] of keep("box", 0, 0, () => G.cols.map(c => { const X = c.map(z => z[0]), Y = c.map(z => z[1]); return [c, Math.min(...X), Math.max(...X), Math.min(...Y), Math.max(...Y)]; }))) for (const l of lanes) if (x1 > l[0][0] - 1e-5 && x0 < l[1][0] + 1e-5 && y1 > l[0][1] - 1e-5 && y0 < l[2][1] + 1e-5 && (within(l, c, 1e-6) || inside(c[0], l))) { hits.push(c); break; } const clash = hits.length;
    return { rows, live: [...live], links: use, turns, n: total, clash, hits, lanes, ramp };
  }
  /** 그린 칸 만들기. 코어에서 가까운 줄부터 장애인 칸, 경사로에서 먼 줄 끝은 기계·전기실 */
  function parkStalls(G, F, q) {
    const out = [], cols = [], rooms = [], near = r => G.blocks.length ? Math.min(...G.blocks.map(b => polyDist(rectP(r.x[0], r.x[1], r.a, r.b), b))) : 99; let hc = q.mech ? 0 : Math.max(1, Math.ceil(F.n * 0.03)), ids = 0;
    for (const r of F.rows.filter(r => r.n).sort((a, b) => near(a) - near(b))) {
      const [a, b] = r.x; let u = a, run = 0; r.list = [];
      for (;;) { const h = hc > 0, w = h ? 3.3 : r.w; if (run === 3 && r.own) { if (u + 0.9 + w > b + 1e-6) break; cols.push(rectP(u + 0.1, u + 0.8, r.side > 0 ? r.a + 1 : r.b - 1.7, r.side > 0 ? r.a + 1.7 : r.b - 1)); u += 0.9; run = 0; } if (u + w > b + 1e-6) break; if (h) hc--; const d = q.mech ? q.D : !h && r.w > 2.55 ? 5.2 : 5, s = { p: r.side > 0 ? rectP(u, u + w, r.a, r.a + d) : rectP(u, u + w, r.b - d, r.b), type: h ? "hc" : r.w > 2.55 && !q.mech ? "wide" : "std", id: ids++ }; r.list.push(s); out.push(s); u += w; run = run === 3 ? 1 : run + 1; }
    }
    const want = Math.max(2, Math.round(out.length * 0.05)), far = r => F.ramp ? Math.abs((r.x[0] + r.x[1]) / 2 - F.ramp.b) + Math.abs(r.a - F.ramp.v0) : 0, r = q.mech ? null : F.rows.filter(r => r.list && r.list.filter(s => s.type !== "hc").length >= want + 1).sort((a, b) => far(b) - far(a))[0];
    if (r) { const l = r.list.slice(-want), us = l.flatMap(s => s.p.map(p => p[0])); rooms.push(rectP(Math.min(...us), Math.max(...us), r.a, r.b)); for (const s of l) out.splice(out.indexOf(s), 1); }
    return { stalls: out, cols: cols.filter(c => !rooms.some(m => inside(centroid(c), m))), rooms };
  }
  /** 안 하나의 지하주차장을 그린다. 자주식 경사로 → 자동차용 승강기 → 기계식 순서로 법정 대수를 채우는 방식을 찾는다. o.park 가 없으면 그리지 못한 것 */
  const SHIFT = 5; // 지하에서 기둥을 옮기는 거리의 한도(m). 추정
  /** 차로에 걸린 위층 기둥을 가장 가까운 차로 밖 자리로 옮긴다(실제로는 전이보가 필요). 못 옮긴 기둥만 hits 에 남는다 */
  function clearLanes(b) {
    const { G, F } = b, stop = [...F.lanes, ...G.blocks, ...(F.ramp ? [rectP(F.ramp.a, F.ramp.b, F.ramp.v0, F.ramp.v1)] : [])], cols = G.cols.slice(); b.moved = []; b.shift = 0;
    for (const c of F.hits) { const i = G.cols.indexOf(c); let to = null, far = 0; for (let d = 0.2; d <= SHIFT && !to; d += 0.2) for (const [x, y] of [[0, 1], [0, -1], [1, 0], [-1, 0], [0.7, 0.7], [0.7, -0.7], [-0.7, 0.7], [-0.7, -0.7]]) { const p = c.map(z => [z[0] + x * d, z[1] + y * d]); if (p.every(z => inside(z, G.p)) && !stop.some(s => within(s, p, 1e-6) || inside(p[0], s) || inside(centroid(s), p)) && !cols.some((z, j) => j !== i && within(z, p, 0.5))) { to = p; far = d; break; } }
      if (to) { cols[i] = to; b.moved.push([c, to]); b.shift = Math.max(b.shift, far); } }
    if (b.moved.length) { b.G = Object.assign({}, G, { cols, memo: null }); b.F = parkFloor(b.G, ...b.args) || Object.assign({}, F, { n: 0, rows: [] }); } // 옮긴 기둥 자리를 빼고 칸을 다시 나눈다
  }
  function parkPlan(S, o) {
    o.park = null; o.parkShort = false; if (S.mode === "extend" || !o.cars) return o; const P = S.basement.poly; if (!P) { o.parkShort = true; o.stallPolys = []; o.stalls = 0; return o; }
    const apt = USES[S.tower.use].plan === "apt", low = o.towers.flatMap(x => x.groups.filter(g => g.f0 === 0)), feetW = low.map(g => corners(g.w)), colsW = apt ? [] : towerColumns(o), a0 = longest(P), big = o.cars >= 50, T = [];
    for (const a of [a0, a0 + Math.PI / 2]) { const f = { x: P[0][0], y: P[0][1], a, L: 1, D: 1 }, [U, V] = axes(f), loc = p => p.map(q => { const x = q[0] - f.x, y = q[1] - f.y; return [x * U[0] + y * U[1], x * V[0] + y * V[1]]; }), p = loc(P), vs = p.map(q => q[1]), us = p.map(q => q[0]); T.push({ f, p, v0: Math.min(...vs), v1: Math.max(...vs), u0: Math.min(...us), u1: Math.max(...us), cores: (o.bCores || []).map(loc), blocks: (apt ? feetW : o.bCores || []).map(loc), base: o.base && !o.base.existing ? partsOf(o.base).map(q => loc(q.outer)) : [], pods: o.base && !o.base.existing ? baseColumns(S, o).map(loc) : [], cols: colsW.map(loc), feet: feetW.map(loc), roads: S.site.edges.map((e, i) => e.road && !e.noCar ? loc([S.site.poly[i], S.site.poly[(i + 1) % S.site.poly.length]]) : null).filter(Boolean), ban: S.site.edges.map((e, i) => e.noCar ? { m: e.setback || 0, s: loc([S.site.poly[i], S.site.poly[(i + 1) % S.site.poly.length]]) } : null).filter(Boolean) }); }
    const Rw = (big ? 6 : 3.3) + 0.4, span = (G, q) => { const out = [], pitch = LANE + 2 * q.D; for (let k = 0; k < 14; k++) out.push(G.v0 + k * pitch / 14); return out; };
    const tryKind = (q, kind) => {
      const pre = []; for (const G of T) for (const v of span(G, q)) { const F = parkFloor(G, v, q, null); if (F && F.n) pre.push({ G, v, s: F.n - 1.5 * F.clash }); } pre.sort((a, b) => b.s - a.s); let best = null;
      const lifts = kind === "ramp" ? 0 : Math.ceil(o.cars / 30), len = top => kind === "ramp" ? RAMP_L + (top ? 2 : 1) * LANE : lifts * LIFT[0], dep = kind === "ramp" ? Rw : LIFT[1];
      for (const top of kind === "ramp" ? [false, true] : [false]) {
        best = null; const top8 = []; for (const { G, v } of pre.slice(0, kind === "ramp" ? 7 : 4)) { const pitch = LANE + 2 * q.D, l = len(top);
          for (let k = Math.floor((G.v0 - v) / pitch) - 1; v + k * pitch < G.v1; k++) for (const side of [1, -1]) {
            const a = v + k * pitch, r0 = side > 0 ? a + LANE : a - dep, r1 = r0 + dep; let L = both(bandIn(G.p, r0, r1), bandIn(G.p, a, a + LANE)); if (!L.length) continue; for (const b of [...G.blocks, ...G.cols]) { const s = shade(b, r0, r1, 0.3); if (s) L = minus(L, s[0], s[1]); } for (const b of G.blocks) { const s = shade(b, a, a + LANE, 0.3); if (s) L = minus(L, s[0], s[1]); }
            for (const [x, y] of L) if (y - x >= l) for (const u of y - x - l > 12 ? [x, (x + y - l) / 2, y - l] : [x, y - l]) for (const dir of kind === "ramp" ? [1, -1] : [1]) { // dir: 내려가는 방향
              const F = parkFloor(G, v, q, { k, side, a: u, b: u + l, v0: r0, v1: r1, dir, top, kind }); if (!F) continue; const head = [dir > 0 ? u : u + l, (r0 + r1) / 2], road = G.roads.length ? Math.min(...G.roads.map(e => ptSeg(head, e[0], e[1]))) : 0, on = rectP(u, u + l, r0, r1), s = F.n - 2 * F.clash - 0.08 * road - (kind === "ramp" ? 0 : 12 * G.base.filter(b => { const c = on.filter(z => inside(z, b)).length; return c && c < on.length; }).length) - (G.ban.some(b => on.some(z => ptSeg(z, b.s[0], b.s[1]) < b.m - 0.05)) ? 25 : 0) - 4 * G.pods.filter(c => within(c, on, 0.1)).length; if (top8.length < 8 || s > top8[7].s) { top8.push({ s, F, G, top, road, args: [v, q, { k, side, a: u, b: u + l, v0: r0, v1: r1, dir, top, kind }] }); top8.sort((x, y) => y.s - x.s); top8.length = Math.min(8, top8.length); }
            }
          } }
        for (const c of top8) { const s = c.s + 2 * c.F.clash - c.F.n; clearLanes(c); c.s = s + c.F.n - 0.3 * c.moved.length - 6 * c.F.clash; if (!best || c.s > best.s) best = c; }
        if (!best) continue; const d = parkStalls(best.G, best.F, q); best.d = d; const fl = d.stalls.length ? Math.ceil(o.cars / d.stalls.length) : 99; if (fl <= (top || kind !== "ramp" ? (kind === "mech" ? 10 : SELF_MAX) : 1)) return Object.assign(best, { kind, floors: fl, lifts }); best = null;
      }
      return null;
    };
    /** 승강기식 기계주차: 가운데 승강로, 양옆에 차 한 대씩. 한 단이 1.8m 라 지하 한 층(3.6m)에 기둥통 하나가 4대. 방향전환장치는 기계 안에 둔다(주차장법 시행규칙 제16조의2제1항제2호가목). 칸 2.3 × 5.3m, 높이 1.6m(제16조의5). 기계 크기는 추정 */
    const shaftPlan = () => {
      for (let n = Math.ceil(o.cars / (4 * SELF_MAX)); n <= SHAFT_MAX; n++) { let best = null;
        for (const G of T) for (const turn of [0, 1]) { const w = turn ? SHAFT[1] : SHAFT[0] * n, h = turn ? SHAFT[0] * n : SHAFT[1];
          for (let u = G.u0; u <= G.u1 - w + 0.01; u += 0.3) for (let v = G.v0; v <= G.v1 - h + 0.01; v += 0.3) {
            const R = rectP(u, u + w, v, v + h); if (!R.every(z => inside(z, G.p) || ptIn(z, G.p)) || G.p.some(z => z[0] > u + 0.05 && z[0] < u + w - 0.05 && z[1] > v + 0.05 && z[1] < v + h - 0.05) || G.cores.some(b => polyDist(R, b) < 0.25)) continue;
            const hit = apt ? G.feet.filter(c => within(c, R, 0.1)).length : G.cols.filter(c => polyDist(R, c) < 0.1).length, road = G.roads.length ? Math.min(...G.roads.flatMap(e => R.map(z => ptSeg(z, e[0], e[1])))) : 0, s = -4 * hit - road; if (!best || s > best.s) best = { s, G, R, u, v, w, h, turn, n, hit };
          } }
        if (best) return best; }
      return null;
    };
    const ptIn = (z, p) => p.some((a, i) => ptSeg(z, a, p[(i + 1) % p.length]) < 0.02);
    const putShaft = q => {
      const W = p => p.map(z => at(q.G.f, z[0], z[1])), st = [], lf = [];
      for (let i = 0; i < q.n; i++) { const k = i * SHAFT[0], b = (a, c, e, g) => q.turn ? rectP(q.u + e, q.u + g, q.v + a, q.v + c) : rectP(q.u + a, q.u + c, q.v + e, q.v + g); lf.push(W(b(k + 2.45, k + 4.75, 0.3, 6.3))); for (const x of [0.1, 4.8]) st.push(W(b(k + x, k + x + 2.3, 0.65, 5.95))); }
      o.park = { kind: "shaft", floors: Math.ceil(o.cars / (4 * q.n)), lifts: q.n, clash: 0, hits: [], moved: [], shift: 0, tower: [], lanes: [], turns: [], rooms: [], cols: [], angle: q.G.f.a, big: false, shell: W(q.R), liftPolys: lf, over: q.hit };
      o.stallPolys = st.map((p, i) => Object.assign(p, { key: "m" + i, type: "std" })); o.stalls = 4 * q.n; o.bFloors = o.park.floors; o.mech = true; o.bArea = o.bFloors * Math.abs(area(o.park.shell)); return o;
    };
    const wide = big; let got = tryKind({ w: 2.5, D: STALL_D, wide }, "ramp") || (o.cars <= 60 && tryKind({ w: 2.5, D: STALL_D, wide }, "lift")) || tryKind({ w: MECH_W, D: MECH_D, mech: true }, "mech"); if (!got || got.kind === "mech" && got.floors > SELF_MAX) { const q = o.cars <= 4 * SELF_MAX * SHAFT_MAX && shaftPlan(); if (q) return putShaft(q); } if (!got) { o.parkShort = true; o.stallPolys = []; o.stalls = 0; o.mech = false; return o; } // 어림 대수를 채운 것처럼 보이지 않게 비운다
    const { F, G, d } = got, W = p => p.map(q => at(G.f, q[0], q[1])), R = F.ramp, box4 = (a, b, c, e) => W(rectP(a, b, c, e)), e0 = R.dir > 0 ? R.a : R.b - RAMP_L, rest = R.a + (R.dir > 0 && R.top ? LANE : R.dir > 0 ? 0 : LANE);
    const pk = o.park = { kind: got.kind, floors: got.floors, lifts: got.lifts, clash: F.clash, hits: F.hits.map(W), moved: got.moved.map(m => m.map(W)), shift: got.shift, tower: apt ? null : G.cols.map(W), lanes: F.lanes.map(W), turns: F.turns.map(t => box4(t.u0, t.u1, t.v0, t.v1)), rooms: d.rooms.map(W), cols: d.cols.map(W), angle: G.f.a, width: Rw, big };
    if (got.kind === "ramp") { const a = rest, b = a + RAMP_L; pk.ramp = box4(a, b, R.v0, R.v1); pk.down = [W([[R.dir > 0 ? a : b, (R.v0 + R.v1) / 2]])[0], W([[R.dir > 0 ? b : a, (R.v0 + R.v1) / 2]])[0]]; pk.lands = [...(R.top || R.dir < 0 ? [box4(R.a, a, R.v0, R.v1)] : []), ...(R.top || R.dir > 0 ? [box4(b, R.b, R.v0, R.v1)] : [])].filter(p => Math.abs(area(p)) > 0.1); pk.road = got.road; }
    else pk.liftPolys = Array.from({ length: got.lifts }, (_, i) => box4(R.a + i * LIFT[0], R.a + (i + 1) * LIFT[0], R.v0, R.v1));
    o.stallPolys = d.stalls.map(s => Object.assign(W(s.p), { key: String(s.id), type: s.type })); o.stalls = o.stallPolys.length; o.bFloors = got.floors; o.mech = got.kind === "mech"; o.bArea = o.bFloors * S.basement.area; return o;
  }

  /** 맨 아래층 동의 기둥(벽식이면 내력벽)의 윤곽 */
  const towerColumns = o => o.towers.flatMap(x => x.groups.filter(g => g.f0 === 0).flatMap(g => [...g.st.cols.map(c => colRect(g.w, c)), ...g.st.walls.map(r => localRect(g.w, r))]));
  /** 지하 기둥: 동 아래는 동의 기둥이 그대로 내려오고, 나머지는 주차 모듈에 맞춘 기둥 */
  const basePoly = (S, o) => o && o.park && o.park.shell || S.basement.poly; // 지하 외벽: 승강기식 기계주차면 기계 자리만 판다
  function basementColumns(S, o) {
    if (S.mode === "extend") return []; if (o.park) return [...o.park.cols, ...(o.park.tower || towerColumns(o))]; if (!S.basement.cols) return []; const feet = o.towers.flatMap(x => x.groups.filter(g => g.f0 === 0).map(g => corners(g.w)));
    return [...S.basement.cols.filter(c => !feet.some(q => inside(centroid(c), q)) && !(o.bCores || []).some(q => polyDist(c, q) < 0.1)), ...towerColumns(o)];
  }

  /** 한 층의 기둥과 내력벽(대지 좌표, m). floor: 1, 2, … 또는 "B1". 반환 { columns: [{ x, y, size, angle }], walls: [[[x, y] × 4]] } */
  function columnsAt(S, o, floor) {
    const out = { columns: [], walls: [] }, quad = q => { const c = centroid(q), l = Math.hypot(q[1][0] - q[0][0], q[1][1] - q[0][1]); out.columns.push({ x: c[0], y: c[1], size: l, sx: l, sy: Math.hypot(q[2][0] - q[1][0], q[2][1] - q[1][1]), angle: Math.atan2(q[1][1] - q[0][1], q[1][0] - q[0][0]) }); };
    const wing = g => { for (const c of g.st.cols) { const p = at(g.w, c.u, c.v); out.columns.push({ x: p[0], y: p[1], size: Math.max(c.sx, c.sy), sx: c.sx, sy: c.sy, angle: g.w.a }); } for (const r of g.st.walls) out.walls.push(localRect(g.w, r)); }, low = o.towers.flatMap(x => x.groups.filter(g => g.f0 === 0));
    if (String(floor)[0] === "B") { if (S.mode === "extend") return out; if (o.park && o.park.tower) { basementColumns(S, o).forEach(quad); return out; } const n = low.reduce((s, g) => s + g.st.cols.length + g.st.walls.length, 0), all = basementColumns(S, o); all.slice(0, all.length - n).forEach(quad); low.forEach(wing); return out; }
    const up = o.region === "on" && o.base ? o.base.floors : 0, f = +floor;
    if (o.base && f <= o.base.floors) { baseColumns(S, o).forEach(quad); if (up && !o.base.existing) low.forEach(wing); if (up) return out; }
    for (const x of o.towers) for (const g of x.groups) if (f > up + g.f0 && f <= up + g.f0 + g.n) wing(g);
    return out;
  }

  // ── DXF ───────────────────────────────────────────────
  const LAYERS = { SITE: 1, SETBACK: 2, PODIUM: 3, EXISTING: 8, SLAB: 9, UNIT: 4, CORE: 6, HALL: 253, COLUMN: 7, PARKING: 5, LANE: 251, RAMP: 30, BASEMENT: 252, WALL: 7, WINDOW: 140, DOOR: 30, STAIR: 8, ELEV: 6, FIXTURE: 253, MASS: 4 };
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
      for (let i = 0; i < q.n; i++) { for (const c of q.st.cols) poly("COLUMN", colRect(q.w, c), q.z0 + i * q.fh); for (const r of q.st.walls) poly("COLUMN", localRect(q.w, r), q.z0 + i * q.fh); }
      { const D = detail(q), p = r => localRect(q.w, r); for (const r of D.walls) poly("WALL", p(r), q.z0); for (const r of D.opens) poly(r.t === "win" ? "WINDOW" : "DOOR", p(r.r), q.z0); for (const r of D.stairs) poly("STAIR", p(r.r), q.z0); for (const r of D.evs) poly("ELEV", p(r), q.z0); for (const r of D.lines) poly("FIXTURE", p(r.rect), q.z0); } // 상세는 같은 평면이 시작되는 층에만
      for (const r of q.plan.cores) walls("CORE", localRect(q.w, r), 0, q.z1 + 3);
    }));
    if (o.bFloors && S.basement.poly && o.stallPolys) for (let i = 1; i <= o.bFloors; i++) { poly("BASEMENT", basePoly(S, o), -i * 3.6); for (const s of o.stallPolys) poly("PARKING", s, -i * 3.6); for (const c of basementColumns(S, o)) poly("COLUMN", c, -i * 3.6); if (o.park) { for (const l of o.park.lanes) poly("LANE", l, -i * 3.6); for (const l of [...(o.park.ramp ? [o.park.ramp] : []), ...(o.park.liftPolys || [])]) poly("RAMP", l, -i * 3.6); } }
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

  const api = { basePoly, egress, twoM2, shopPlan, podiumGrid, detail, sideFrame, colRect, parkPlan, RAMP_L, B_FH, OPEN_DUTY, tidy, PODS, partsOf, podiums, clip, onBase, whyNone, USES, ECON, COST, feas, checks, zoneRule, grossOf, shareOf, areaOf, baseParts, baseUse, zoneRules, powerOf, careGuess, CARE, structure, frame, baseColumns, basementColumns, towerColumns, columnsAt, colBox: box, SPAN, elevation, MAX_FLOORS, PARK_M2, perUnitCars, area, ccw, centroid, inside, inset, insetTo, fits, polyDist, corners, localRect, axes, at, cut, daylightSetback, northOk, daylightMaxH, windowMaxH, facing, pairGap, hitBox, replan, heightAt, envelope, floorPlan, shapes, sunDirs, exposure, prepare, evaluate, search, searchAll, rank, dxf, stl, triangles, readDxf, longest };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.Massing = api;
})(typeof self !== "undefined" ? self : this);
