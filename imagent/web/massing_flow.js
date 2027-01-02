/* 규모검토 업무 흐름: 검토 매트릭스 판정, 사업수지 파일 읽기, 1차안과 사업수지 대조. 화면(massing.html)과 테스트(node)가 같이 쓴다.
 * 배치와 법규 산식은 massing_engine.js 에 있다. */
(function (root) {
  "use strict";
  const PY = 3.305785;

  // ── 검토 매트릭스 ───────────────────────────────────────
  /** 조건 하나: true / false / null(자료 없음) */
  function test(c, facts) {
    const v = facts[c.input], w = c.value, has = (x, t) => String(x).replace(/\s/g, "").includes(String(t).replace(/\s/g, ""));
    if (v == null || v === "") return null;
    switch (c.op) {
      case "==": return Array.isArray(v) ? v.includes(w) : v === w;
      case "!=": return Array.isArray(v) ? !v.includes(w) : v !== w;
      case "in": return Array.isArray(v) ? v.some(x => w.includes(x)) : w.includes(v);
      case "not_in": return Array.isArray(v) ? !v.some(x => w.includes(x)) : !w.includes(v);
      case ">=": return +v >= +w; case ">": return +v > +w; case "<=": return +v <= +w; case "<": return +v < +w;
      case "between": return +v >= +w[0] && +v <= +w[1];
      case "contains": return [].concat(v).some(x => [].concat(w).some(t => has(x, t)));
      case "not_contains": return ![].concat(v).some(x => [].concat(w).some(t => has(x, t)));
      default: return null; // 모르는 연산은 맞다고 보지 않는다
    }
  }
  const all = r => r.includes(false) ? false : r.includes(null) ? null : true;
  const any = r => r.includes(true) ? true : r.includes(null) ? null : false;
  /** 조건을 우리말로. bare 면 조건만, 아니면 지금 값도 붙인다 */
  function say(matrix, c, facts, bare) {
    const d = (matrix.inputs || []).find(q => q.key === c.input) || {}, un = d.unit || "", num = v => typeof v === "number" ? v.toLocaleString("ko-KR", { maximumFractionDigits: 1 }) + un : v === true ? "예" : v === false ? "아니오" : v === "new" ? "신축" : v === "extend" ? "증축" : [].concat(v).join(", "), v = num(c.value);
    const t = { "==": v, "!=": `${v} 아님`, ">=": `${v} 이상`, ">": `${v} 초과`, "<=": `${v} 이하`, "<": `${v} 미만`, contains: v, in: v, not_in: `${v} 밖` }[c.op] || `${c.op} ${v}`;
    return `${d.label_ko || c.input} ${t}` + (bare ? "" : `이어야 하는데 ${num(facts[c.input])}`);
  }
  const person = (matrix, k) => (((matrix.inputs || []).find(q => q.key === k)) || {}).auto === "no";
  /** 항목마다 상태를 붙인다. yes 해당 / ask 확인 필요 / no 해당 없음. facts.$retail: 저층 상업시설만의 수치(상업에만 걸리는 항목은 이것으로 본다). assets: 이 안에 든 용도들(증축이면 extension 포함) */
  function judge(matrix, assets, all0) {
    return ((matrix || {}).items || []).filter(i => !(i.assets || []).length || i.assets.some(a => assets.includes(a))).map(i => {
      const facts = all0.$retail && !i.assets.includes(assets[0]) && i.assets.includes("retail") ? Object.assign({}, all0, all0.$retail) : all0;
      const groups = (i.any_of || []).map(g => all([].concat(g).map(c => test(c, facts)))), r = all([...(i.when || []).map(c => test(c, facts)), ...(groups.length ? [any(groups)] : [])]);
      const conds = [...(i.when || []), ...(i.any_of || []).flat()], blank = [...new Set(conds.filter(c => test(c, facts) == null).map(c => c.input))];
      const said = facts["ok:" + i.id]; // 사람이 직접 답한 항목
      const status = r === false || said === false || (i.not_here && said !== true) ? "no" : r === true && (i.auto !== "no" || said === true || conds.some(c => person(matrix, c.input))) ? "yes" : "ask";
      // 부지 조건은 모두 맞고 사람만 답할 수 있는 것이 남았으면, 답이 올 때까지 한도는 낮은 쪽으로 둔다
      const hold = status === "ask" && blank.length > 0 && blank.every(k => person(matrix, k));
      const failed = status !== "no" ? [] : i.not_here ? [i.not_here] : (i.when || []).filter(c => test(c, facts) === false).map(c => say(matrix, c, facts));
      if (status === "no" && groups.length && any(groups) === false) {
        const cs = [].concat(...i.any_of), one = cs.every(c => c.input === cs[0].input && c.op === "contains"); // 같은 자료의 이름만 늘어놓은 조건은 한 줄로
        failed.push(one ? say(matrix, { input: cs[0].input, op: "in", value: cs.map(c => c.value) }, facts).replace("이어야 하는데", " 중 하나여야 하는데") : cs.map(c => say(matrix, c, facts, true)).filter((t, k, a) => a.indexOf(t) === k).join(" 또는 ") + " 조건에 맞지 않음");
      }
      return Object.assign({}, i, { status, blank, hold, failed });
    });
  }
  /** 해당이 확실한(또는 사람 답만 남은) 법·계획 항목의 한도 가운데 가장 엄한 값. 인센티브는 넣지 않는다 */
  function caps(rows) {
    const out = { used: [] }, put = (k, v, i) => { if (typeof v === "number" && isFinite(v) && (out[k] == null || v < out[k])) { out[k] = v; out.used = out.used.filter(u => u.k !== k).concat({ k, v, id: i.id, name: i.name_ko, hold: !!i.hold }); } };
    for (const i of rows) if ((i.status === "yes" || i.hold) && i.kind !== "incentive" && i.effect) { put("far", i.effect.far_max_pct, i); put("bcr", i.effect.bcr_max_pct, i); put("height", i.effect.height_max_m, i); put("floors", i.effect.floors_max, i); }
    return out;
  }

  // ── 고시문 원문에서 읽은 부지별 한도 ────────────────────
  /** 부지의 고시 자료({ zone_name, documents, amendments, items, facts })를 매트릭스 앞에 넣는다.
   *  고시가 용적률·건폐율을 정했으면 웹에서 찾았거나 조례에서 읽은 같은 값은 쓰지 않는다(계획이 조례보다 높거나 낮게 정할 수 있다). 법규 자료의 용도별 한도는 그대로 둔다 */
  function withNotice(matrix, n) {
    if (!n || !(n.items || []).length) return matrix; const own = n.items.map(i => Object.assign({}, i, { notice: true })), has = k => own.some(i => i.kind !== "incentive" && i.effect && i.effect[k] != null), KEY = ["far_max_pct", "bcr_max_pct", "height_max_m", "floors_max"].filter(has);
    const rest = matrix.items.map(i => { if (i.kind === "incentive" || !(i.web || i.kind === "ordinance" || i.region) || !i.effect || !KEY.some(k => i.effect[k] != null)) return i; const e = Object.assign({}, i.effect); for (const k of KEY) delete e[k]; return Object.assign({}, i, { effect: Object.assign(e, { note: "고시문 원문의 값을 대신 씀" }) }); });
    return Object.assign({}, matrix, { items: own.concat(rest) });
  }
  const signed = p => p.reduce((s, a, i) => { const b = p[(i + 1) % p.length]; return s + a[0] * b[1] - b[0] * a[1]; }, 0);
  /** 고시의 건축한계선·공개공지 띠·차량 출입 금지를 대지의 변에 붙인다. 도로가 없는 변은 그대로 */
  function noticeEdges(poly, edges, items) {
    const E = (items || []).filter(i => i.kind !== "incentive").map(i => i.effect).filter(Boolean); if (!E.length) return edges; const g = signed(poly) > 0 ? 1 : -1, named = Object.assign({}, ...E.map(x => x.road_sides || {})), wide = Math.max(0, ...Object.values(named), ...edges.map(e => +e.road || 0));
    return edges.map((e, i) => {
      const p = poly[i], q = poly[(i + 1) % poly.length], l = Math.hypot(q[0] - p[0], q[1] - p[1]) || 1, n = [g * (q[1] - p[1]) / l, -g * (q[0] - p[0]) / l], side = { W: n[0] < -0.7, E: n[0] > 0.7, S: n[1] < -0.7, N: n[1] > 0.7 }; const road = Math.max(+e.road || 0, ...Object.keys(named).map(s => side[s] ? named[s] : 0)); let m = +e.setback || 0, noCar = false; if (!road) return e; // 고시가 방향과 폭을 적은 도로는 지적도 추정보다 먼저 쓴다
      for (const x of E) { const r = (x.building_line_m || []).filter(z => road >= z.road_min_m).sort((a, b) => b.road_min_m - a.road_min_m)[0], o = x.open_space || {}; if (r) m = Math.max(m, r.m); if (side.S) m = Math.max(m, o.south_strip_m || 0); if (side.W) m = Math.max(m, o.west_strip_m || 0); if (x.public_strip_m && road < wide) m = Math.max(m, x.public_strip_m); if ((x.no_car_sides || []).some(s => side[s])) noCar = true; }
      return Object.assign({}, e, { road, setback: m }, noCar ? { noCar } : {});
    });
  }

  /** 완화 제도를 쓸 때의 용적률 상한(%). far_add_pct 는 조례 용적률에 대한 비율(10 이면 1.1배). 상한을 모르면 null */
  function incentiveFar(i, base) {
    const e = i.effect || {}, add = (i.combine || {}).default_grade_pct ?? e.far_add_pct; if (typeof e.far_max_pct === "number") return e.far_max_pct; // 등급이 있는 인증은 기본 등급으로
    return e.far_max_pct === undefined && typeof add === "number" && base ? base * (1 + add / 100) : null;
  }

  /** 용도지역을 올리는 제도의 선택지 가운데 이 부지에 맞는 것. [{ far, label }] */
  function incentiveSteps(i, zones, base) {
    const o = ((i.effect || {}).far_options || []).filter(x => [].concat(zones || []).some(z => String(z).replace(/\s/g, "").includes(x.from)));
    if (o.length) return o.map(x => ({ far: x.far_max_pct, to: x.to, label: (x.from === x.to ? "" : x.to + "으로 올려 ") + `용적률 ${x.far_max_pct}%` + (x.give_pct_of_site ? `, 땅의 ${x.give_pct_of_site}% 제공` : "") }));
    const f = incentiveFar(i, base); return f ? [{ far: f, label: `용적률 ${Math.round(f)}%` }] : [];
  }

  // ── 인센티브 조합 ─────────────────────────────────────
  const SAME = [/공개\s*공지/, /제로\s*에너지/, /녹색\s*건축/, /장기\s*전세/, /역세권\s*활성화/, /안심\s*주택/, /관광\s*숙박/, /지하철/, /사회복지/, /지능형/, /장수명/]; // 웹에서 찾은 제도가 법규 자료의 제도와 같은지 이름으로 본다
  const KEEP = 10; // 한 번에 조합할 제도 수의 상한(1,023가지)
  /** 판정된 완화 제도 → 계산에 넣을 수 있는 요소. o: { zones, base 기본 용적률, openPct 비울 수 있는 대지 비율, duty 그중 의무 면적 비율, grades {제도: 고른 완화율} }.
   *  mode ceiling = 용적률 상한을 새로 정하는 제도, add = 기본 용적률에 비율을 더하는 제도. 계산하지 못하는 제도는 left 에 까닭과 함께 담는다.
   *  인증처럼 등급이 있는 제도는 가장 높은 등급이 아니라 default_grade_pct 로 계산한다 */
  function incentiveParts(rows, o) {
    const parts = [], left = [], inc = rows.filter(i => i.kind === "incentive"), own = inc.filter(i => !i.web), name = i => String(i.name_ko).replace(/\s*\([^)]*\)/g, "").trim(), r1 = v => Math.round(v * 10) / 10;
    for (const i of inc) {
      const c = i.combine || {}, e = i.effect || {}, skip = why => left.push({ id: i.id, name: i.name_ko, why, no: i.status === "no" });
      if (i.status === "no") { skip((i.failed || []).join(", ") || "해당 없음"); continue; }
      if (c.mode === "extend_only") { skip(c.note_ko || "증축에만 씀"); continue; }
      const twin = i.web && SAME.find(r => r.test(i.name_ko)), dup = twin && own.find(q => twin.test(q.name_ko)); if (dup) { skip(`'${name(dup)}'과 같은 제도라 법규 자료의 값으로 계산함`); continue; }
      const grades = c.grades || [], grade = grades.length ? grades.find(g => g.pct === (o.grades || {})[i.id]) || grades.find(g => g.pct === c.default_grade_pct) || grades[grades.length - 1] : null, hMax = c.split ? 0 : +(c.height_add_pct ?? e.height_add_pct) || 0;
      const put = x => parts.push(Object.assign({ id: i.id, scheme: i.id, name: name(i) + (x.mode === "height" && !x.hTop ? " 높이 완화" : ""), full: i.name_ko, status: i.status, gives: i.gives_ko || "", asks: i.asks_ko || "", ask: i.status === "ask" ? i.ask_person_ko || "" : "", note: [e.note, c.caution_ko, c.requires_ko].filter(Boolean).join(" "), source: c.source || i.source || null, confidence: i.confidence || "", conflicts: i.conflicts || [], combine: c, grades, grade, hAdd: grade ? Math.min(hMax, grade.pct) : hMax }, x));
      const mode = c.mode || (typeof e.far_max_pct === "number" || (e.far_options || []).length ? "ceiling" : "add"), add = grade ? grade.pct : c.far_add_pct ?? e.far_add_pct, f = c.formula || {}, ex = f.example_share_pct;
      const roads = e.height_max_m_by_road; if (roads || (c.cap_group && c.height_cap_m)) { // 높이만 바꾸는 제도(가로구역별 높이 지침)
        if (!o.height) { skip("기본 높이 한도가 없어 높이 완화가 필요하지 않음"); continue; }
        if (roads) { const r = roads.filter(x => (o.road || 0) >= x.road_min_m).sort((a, b) => b.m - a.m)[0], top = r && Math.min(r.m, c.height_max_m || r.m); if (!top) skip(`앞 도로 폭이 ${Math.min(...roads.map(x => x.road_min_m))}m 이상이어야 하는데 지금 넣은 가장 넓은 도로는 ${o.road || 0}m임`); else put({ mode: "height", hTop: top, hAdd: 0, label: `높이 상한 ${top}m(용적률은 그대로)` }); continue; }
        if (/open-space/.test(i.id)) { const v = o.openPct || 0; if (v > 0) put({ mode: "height", hAdd: v, needOpen: true, label: `대지의 ${r1(v)}%를 비우면 기준높이의 +${r1(v)}%` }); else skip("이 대지의 배치안에는 공개공지로 쓸 만한 자리가 나오지 않음"); continue; }
        if (hMax) put({ mode: "height", hAdd: hMax, bcr: c.bcr_max_pct || 0, label: `기준높이의 +${hMax}%${c.bcr_max_pct ? `, 건폐율 ${c.bcr_max_pct}% 이하` : ""}` }); else skip(`완화량이 내놓는 넓이로 정해짐(${c.formula || "산식"}). 넓이와 자리를 정해야 해서 조합에서 뺌`); continue;
      }
      if (mode === "ceiling") {
        const s = incentiveSteps(i, o.zones, o.base); if (!s.length) { skip("이 용도지역에서 받을 수 있는 용적률 값을 찾지 못함"); continue; }
        const up = s.filter(x => x.far > o.base * 1.005); if (!up.length) { skip(`상한 ${Math.round(Math.max(...s.map(x => x.far)))}%가 지금 한도 ${Math.round(o.base)}%보다 높지 않음`); continue; }
        up.forEach((x, k) => put({ id: i.id + (up.length > 1 ? "#" + k : ""), mode, far: x.far, to: x.to || "", label: x.label }));
      } else if (/open-space/.test(i.id)) {
        const duty = o.duty || 0, over = (o.openPct || 0) - duty; if (!(over > 0)) { skip(o.openPct > 0 ? `비울 수 있는 자리가 대지의 ${r1(o.openPct)}%로 의무 면적 ${duty}%를 넘지 않음` : "이 대지의 배치안에는 공개공지로 쓸 만한 자리(폭 9m, 90㎡ 이상)가 나오지 않음"); continue; }
        const a = Math.min(add || 20, over); put({ mode, add: a, open: a, hAdd: o.heightCap ? 0 : Math.min(hMax || a, a), label: `대지의 ${r1(o.openPct)}%를 비우면 ${duty ? `의무 ${duty}%를 넘는 만큼 ` : ""}+${r1(a)}%` });
      } else if (f.per === "site_share_after" && ex) {
        // 땅을 내놓으면 비율은 오르지만 대지가 줄어든다. 내놓을 자리를 정해야 배치를 계산할 수 있다
        const t = ex / 100, up = Math.min(f.max_pct || Infinity, f.factor * t / (1 - t) * 100); skip(`대지의 ${ex}%를 내놓는 예로 계산하면 용적률은 +${r1(up)}%지만 남은 대지가 줄어 연면적은 약 ${r1(((1 + up / 100) * (1 - t) - 1) * 100)}% 늘어남. 내놓을 땅의 자리를 정해야 배치를 계산할 수 있어 조합에서 뺌`);
      } else if (f.per === "entrance_area_share" && ex) skip(`대지의 ${ex}%를 출입구로 쓰는 예로 계산하면 용적률 +${r1(f.factor * ex)}%라 배치안이 거의 달라지지 않아 조합에서 뺌`);
      else if (c.add_points_pct) put({ mode, add: c.add_points_pct / o.base * 100, label: `기본 용적률에 +${c.add_points_pct}%포인트` });
      else if (typeof add === "number" && add > 0) put({ mode, add, label: f.per === "donated_gfa" ? `지상 연면적의 ${r1(add / f.factor)}%를 시설로 기부하면 +${add}%` : grade ? `${grade.ko} 기준 +${add}%` : `기본 용적률의 +${add}%` });
      else skip("완화량이 정해져 있지 않거나 내놓는 양에 따라 달라져 계산하지 못함");
    }
    for (let k = parts.length - 1; k >= 0; k--) { const q = (parts[k].combine.requires || []).filter(r => !parts.some(x => x.scheme === r)); if (q.length) { left.push({ id: parts[k].id, name: parts[k].name, why: `${parts[k].combine.requires_ko || "다른 제도와 함께만 씀"} 그 제도를 이 부지에서 계산하지 못해 뺌` }); parts.splice(k, 1); } }
    parts.sort((a, b) => (a.status === "yes" ? 0 : 1) - (b.status === "yes" ? 0 : 1) || (a.mode === "add" ? 0 : 1) - (b.mode === "add" ? 0 : 1) || (b.add || b.far || b.hTop || b.hAdd) - (a.add || a.far || a.hTop || a.hAdd));
    for (const p of parts.splice(KEEP)) left.push({ id: p.id, name: p.name, why: `한 번에 ${KEEP}개까지만 조합해 이번 조합에서는 뺌` });
    return { parts, left };
  }
  /** 두 제도를 함께 쓸 수 있나: yes 자료로 확인 / ask 확인 필요 / no 함께 계산하지 않음. rules: site_matrix.json 의 combine */
  function pairOf(a, b, rules) {
    if (a.scheme === b.scheme) return { v: "no", why: "같은 제도의 다른 단계", same: true };
    const key = [a.scheme, b.scheme].sort().join(" "), r = ((rules || {}).pairs || []).find(q => q.ids.includes(key)) || {}, why = r.why_ko || "";
    if (r.v === "no" || a.conflicts.includes(b.scheme) || b.conflicts.includes(a.scheme)) return { v: "no", why: why || "함께 쓸 수 없는 제도" };
    if (a.mode === "height" && b.mode === "height") return a.hTop || b.hTop ? { v: "no", why: why || "기준높이에 더하는 완화와 높이 상한을 새로 정하는 제도라 하나만 고름" } : { v: r.v || (a.combine.cap_group === b.combine.cap_group && a.combine.stack === "yes" ? "yes" : "ask"), why };
    if (a.mode === "height" || b.mode === "height") return { v: r.v || "ask", why };
    if (a.mode === "ceiling" && b.mode === "ceiling") return r.v === "yes" ? { v: "yes", why } : { v: "no", why: why || "둘 다 용적률 상한을 새로 정하는 사업 방식이라 하나만 고름" };
    if (a.mode !== b.mode) { const [top, add] = a.mode === "ceiling" ? [a, b] : [b, a]; if (!(top.combine.adds_on_top || []).includes(add.scheme)) return { v: "no", why: why || "이 사업의 상한 위에 다른 완화를 더할 수 있다는 조문을 찾지 못해 더하지 않음" }; }
    return { v: r.v || "ask", why };
  }
  /** 가능한 조합 모두. o: { base, height, zoneMax 용도지역의 시행령 상한, zoneMaxOf(올린 용도지역), overall 이 부지에 맞는 합산 상한 규칙, rules }.
   *  ok: [{ key, parts, n, far, height, stack, capped, over 시행령 상한을 넘음 }], no: 함께 계산하지 않는 두 제도 */
  function incentiveCombos(parts, o) {
    const ok = [], no = [], P = parts.map((a, i) => parts.map((b, j) => i < j ? pairOf(a, b, o.rules) : null));
    P.forEach((r, i) => r.forEach((q, j) => { if (q && q.v === "no" && !q.same) no.push({ a: parts[i], b: parts[j], why: q.why }); }));
    const size = ps => {
      const top = ps.filter(p => p.mode === "ceiling").sort((a, b) => b.far - a.far)[0], from = top ? top.far : o.base, zone = (top && top.to && o.zoneMaxOf ? o.zoneMaxOf(top.to) : o.zoneMax) || 0, adds = ps.filter(p => p.add).map(p => ({ p, v: p.add })), why = [];
      for (const g of new Set(adds.map(x => x.p.combine.cap_group).filter(Boolean))) { const l = adds.filter(x => x.p.combine.cap_group === g), cap = Math.min(...l.map(x => x.p.combine.cap_pct || Infinity)), all = l.reduce((s, x) => s + x.v, 0); if (all > cap) { for (const x of l) x.v *= cap / all; why.push(`${l.map(x => x.p.name).join(", ")}는 합해서 ${cap}%까지`); } }
      const sum = l => l.reduce((s, x) => s + x.v, 0) * o.base / 100, low = adds.filter(x => x.p.combine.cap_zone_max), cut = (far, cap, t) => { const c = Math.max(from, cap); if (far > c + 1e-6) { why.push(t); return c; } return far; };
      let far = from + sum(low); if (zone) far = cut(far, zone, `${low.map(x => x.p.name).join(", ")}는 시행령 상한 ${zone}%까지`); far += sum(adds.filter(x => !low.includes(x)));
      let known = !adds.length;
      for (const r of o.overall || []) {
        const cap = r.cap_far_pct || (r.cap_pct_of_zone_max ? zone * r.cap_pct_of_zone_max / 100 : o.base * r.cap_pct_of_ordinance / 100), every = r.applies_to === "all" || !r.applies_to, l = every ? adds : adds.filter(x => r.applies_to.includes(x.p.scheme)); if (!cap || !l.length) continue;
        if (every) { known = true; far = cut(far, cap, r.text_ko); } else { if (l.length === adds.length) known = true; const part = from + sum(l), c = Math.max(from, cap); if (part > c + 1e-6) { far -= part - c; why.push(r.text_ko); } }
      }
      if (!known && zone) far = cut(far, zone, `합산 상한을 정한 규칙을 확인하지 못해 시행령 상한 ${zone}%에서 멈춤`);
      const hs = {}; let h = 0; for (const p of ps) { const g = p.combine.cap_group; if (g && p.combine.cap_pct) hs[g] = { v: ((hs[g] || {}).v || 0) + p.hAdd, cap: p.combine.cap_pct }; else h += p.hAdd; } for (const g of Object.values(hs)) h += Math.min(g.v, g.cap);
      const open = ps.reduce((s, p) => s + (p.open || 0), 0), hTop = Math.max(0, ...ps.map(p => p.hTop || 0)), bcr = Math.min(Infinity, ...ps.map(p => p.bcr || Infinity));
      let height = o.height ? Math.floor(o.height * (100 + h) / 10 + 1e-6) / 10 : 0; if (height && hTop) height = Math.max(height, hTop); else if (height && o.heightCap && height > o.heightCap) { height = Math.max(o.height, o.heightCap); why.push(`높이는 최고높이 ${o.heightCap}m까지`); } const rest = adds.reduce((s, x) => s + (x.p.open ? 0 : x.v), 0), on = top ? adds.length : 0;
      return { far: Math.floor(far * 10 + 1e-6) / 10, height, hPct: h, bcr: isFinite(bcr) ? bcr : 0, needOpen: ps.some(p => p.needOpen), open, from, fixed: rest, ceiling: !!top, capped: why.join(" "), over: !!zone && far > zone + 1e-6, zone, review: top && on >= (top.combine.adds_need_review_from || Infinity) ? top.combine.adds_review_ko || "" : "" };
    };
    const go = (from, set) => {
      if (set.length) {
        const ps = set.map(i => parts[i]), qs = set.flatMap((i, a) => set.slice(a + 1).map(j => P[i][j].v));
        if (ps.every(p => (p.combine.requires || []).every(r => ps.some(x => x.scheme === r)))) ok.push(Object.assign({ key: ps.map(p => p.id).join("+"), parts: ps, n: ps.length, stack: !qs.length ? "one" : qs.every(v => v === "yes") ? "yes" : "ask", sure: ps.every(p => p.status === "yes") }, size(ps)));
      }
      for (let i = from; i < parts.length; i++) if (set.every(j => P[j][i].v !== "no")) go(i + 1, [...set, i]);
    };
    go(0, []); ok.sort((a, b) => a.n - b.n || (a.stack === "ask" ? 1 : 0) - (b.stack === "ask" ? 1 : 0) || (a.sure ? 0 : 1) - (b.sure ? 0 : 1) || b.far - a.far); return { ok, no };
  }
  /** 순위를 지키면서 저층부 모양·동수·형식·층수가 서로 다른 안을 n 개까지 고른다 */
  function spread(options, n) {
    const out = [], kinds = [o => [(o.base || {}).type, o.count, o.form].join(), o => [(o.base || {}).type, o.count, o.form, o.floors].join(), o => o];
    for (const k of kinds) for (const o of options) { if (out.length >= n) return out; if (!out.includes(o) && !out.some(x => k(x) === k(o))) out.push(o); }
    return out;
  }

  // ── 파일 읽기: xlsx(압축 풀기는 브라우저·node 기본 기능), csv ─────────
  async function inflate(bytes) { const s = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate-raw")); return new Uint8Array(await new Response(s).arrayBuffer()); }
  async function unzip(buf, want) {
    const b = new Uint8Array(buf), d = new DataView(b.buffer, b.byteOffset, b.byteLength), out = {}, td = new TextDecoder(); let e = b.length - 22;
    while (e >= 0 && d.getUint32(e, true) !== 0x06054b50) e--; if (e < 0) throw new Error("엑셀(.xlsx) 파일이 아닙니다");
    let p = d.getUint32(e + 16, true), total = 0;
    for (let i = d.getUint16(e + 10, true); i > 0; i--) {
      const m = d.getUint16(p + 10, true), cs = d.getUint32(p + 20, true), us = d.getUint32(p + 24, true), nl = d.getUint16(p + 28, true), at = d.getUint32(p + 42, true), name = td.decode(b.subarray(p + 46, p + 46 + nl));
      if (want(name)) { total += us; if (total > 80e6) throw new Error("엑셀 파일이 너무 큽니다"); const s = at + 30 + d.getUint16(at + 26, true) + d.getUint16(at + 28, true), raw = b.subarray(s, s + cs); out[name] = td.decode(m === 0 ? raw : await inflate(raw)); }
      p += 46 + nl + d.getUint16(p + 30, true) + d.getUint16(p + 32, true);
    }
    return out;
  }
  const unesc = s => s.replace(/&(#x?[0-9a-f]+|lt|gt|quot|apos|amp);/gi, (_, k) => k[0] === "#" ? String.fromCodePoint(k[1] === "x" ? parseInt(k.slice(2), 16) : +k.slice(1)) : { lt: "<", gt: ">", quot: '"', apos: "'", amp: "&" }[k.toLowerCase()]);
  const texts = s => [...s.replace(/<rPh[\s\S]*?<\/rPh>/g, "").matchAll(/<(?:\w+:)?t(?:\s[^>]*)?>([\s\S]*?)<\/(?:\w+:)?t>/g)].map(m => unesc(m[1])).join("");
  /** 엑셀 → [{ name, rows: [[값, …], …] }]. 수식은 저장된 계산값을 읽고, 계산값이 없으면 빈칸 */
  async function readXlsx(buf) {
    const z = await unzip(buf, n => /^xl\/(workbook\.xml|_rels\/workbook\.xml\.rels|sharedStrings\.xml|worksheets\/[^/]+\.xml)$/.test(n)), attr = (s, k) => (s.match(new RegExp("(?:^|\\s)" + k + '="([^"]*)"')) || [])[1];
    const shared = [...(z["xl/sharedStrings.xml"] || "").matchAll(/<(?:\w+:)?si>([\s\S]*?)<\/(?:\w+:)?si>/g)].map(m => texts(m[1])), rel = {};
    for (const m of (z["xl/_rels/workbook.xml.rels"] || "").matchAll(/<Relationship\s([^>]*)>/g)) rel[attr(m[1], "Id")] = attr(m[1], "Target").replace(/^\/?(xl\/)?/, "xl/");
    return [...(z["xl/workbook.xml"] || "").matchAll(/<(?:\w+:)?sheet\s([^>]*)>/g)].filter(m => !/hidden/i.test(attr(m[1], "state") || "")).map(m => {
      const rows = [], x = z[rel[attr(m[1], "r:id")]] || ""; let r = -1;
      for (const q of x.matchAll(/<(?:\w+:)?row(\s[^>]*?)?(?:\/>|>([\s\S]*?)<\/(?:\w+:)?row>)/g)) {
        r = attr(q[1] || "", "r") ? +attr(q[1], "r") - 1 : r + 1; if (r > 5000) break; const row = rows[r] = []; let k = -1;
        for (const c of (q[2] || "").matchAll(/<(?:\w+:)?c(\s[^>]*?)?(?:\/>|>([\s\S]*?)<\/(?:\w+:)?c>)/g)) {
          const a = c[1] || "", ref = attr(a, "r"), t = attr(a, "t"), body = c[2] || "", v = (body.match(/<(?:\w+:)?v>([\s\S]*?)<\/(?:\w+:)?v>/) || [])[1];
          k = ref ? [...ref.replace(/\d+/g, "")].reduce((s, h) => s * 26 + h.charCodeAt(0) - 64, 0) - 1 : k + 1; if (k > 200) continue;
          row[k] = t === "s" ? shared[+v] : t === "inlineStr" ? texts(body) : v == null ? undefined : t === "str" ? unesc(v) : t === "e" ? undefined : +v;
        }
      }
      return { name: unesc(attr(m[1], "name")), rows: Array.from(rows, x => Array.from(x || [])) };
    });
  }
  function readCsv(text) {
    const rows = [[]]; let q = false, cell = ""; const t = text.replace(/^\ufeff/, ""), sep = (t.split("\n")[0].match(/\t/) || [","])[0], end = () => { const s = cell.trim(), n = s.replace(/,/g, ""); rows[rows.length - 1].push(s !== "" && /^-?[\d.]+$/.test(n) ? +n : s || undefined); cell = ""; };
    for (let i = 0; i < t.length; i++) { const c = t[i]; if (q) { if (c === '"' && t[i + 1] === '"') { cell += c; i++; } else if (c === '"') q = false; else cell += c; } else if (c === '"') q = true; else if (c === sep) end(); else if (c === "\n") { end(); rows.push([]); } else if (c !== "\r") cell += c; }
    end(); return [{ name: "CSV", rows }];
  }

  // ── 견줄 항목 ─────────────────────────────────────────
  // kind: area ㎡ · pct · n(개수) · won 억원 · mw.  names: 엑셀에서 찾는 이름(빈칸·괄호를 뺀 글)
  const FIELDS = [
    { key: "site", label: "대지면적", kind: "area", tol: [0.5, 2], names: /^(대지|부지|사업부지|토지)면적$/ },
    { key: "gfaAbove", label: "지상 연면적", kind: "area", tol: [1, 5], names: /^(지상(층)?연면적|용적률산정(용)?연면적|지상(층)?(면적)?(소계|합계)|용적률연면적)$/ },
    { key: "gfaTotal", label: "전체 연면적", kind: "area", tol: [3, 10], names: /^(건축)?(총|전체)?연면적(합계)?$|^공사비산정연면적$/ },
    { key: "far", label: "용적률", kind: "pct", tol: [1, 3], names: /^(계획)?용적률$/ },
    { key: "bcr", label: "건폐율", kind: "pct", tol: [2, 5], names: /^(계획)?건폐율$/ },
    { key: "floors", label: "지상 층수", kind: "n", tol: [0, 10], names: /^지상(층수|층)$/ },
    { key: "below", label: "지하 층수", kind: "n", tol: [0, 0], names: /^지하(층수|층)$/ },
    { key: "units", label: "세대·호실 수", kind: "n", tol: [1, 5], names: /^(총)?(분양)?(세대|호실|객실|실)수?(합계)?$|^(총)?(오피스텔|아파트|공동주택)(세대|호실|실)수$/ },
    { key: "excl", label: "전용면적 합계", kind: "area", tol: [3, 8], names: /^(총전용면적|전용면적(합계|계|소계))$/ },
    { key: "lease", label: "임대면적", kind: "area", tol: [3, 8], names: /^(총)?임대면적(합계)?$/ },
    { key: "retail", label: "상업시설 면적", kind: "area", tol: [3, 10], names: /^(근린생활시설|근생|상업시설|상가|판매시설)(분양|계약|연)?면적$/ },
    { key: "cars", label: "주차 대수", kind: "n", tol: [0, 5], names: /^(총|계획|법정)?주차(장)?대수$/ },
    { key: "mw", label: "수전 용량", kind: "mw", tol: [3, 10], names: /^(수전|전력)용량$/ },
    { key: "land", label: "토지비", kind: "won", tol: [1, 5], names: /^(토지비|토지매입비|토지대|용지비|토지매매대금)(합계|계)?$/ },
    { key: "build", label: "공사비", kind: "won", tol: [5, 15], names: /^(총)?(직접)?(공사비|건축공사비|도급공사비)(합계|계)?$/ },
    { key: "revenue", label: "매출", kind: "won", tol: [5, 15], names: /^(총)?(매출액?|수입|분양수입|분양매출|분양총액|매각수입)(합계|계)?$/ },
    { key: "cost", label: "총사업비", kind: "won", tol: [5, 15], names: /^(총사업비|총투자비|사업비합계|총지출|총사업비tdc)(합계|계)?$/i },
    { key: "profit", label: "사업이익", kind: "won", tol: [10, 30], names: /^(세전)?(사업이익|사업수지|세전이익|개발이익)$/ },
  ];
  /** 이 프로그램 엑셀·사업수지 입력 이름 → 견줄 항목 */
  function fromInputs(a) {
    const n = k => typeof a[k] === "number" && isFinite(a[k]) ? a[k] : null, py = k => n(k) == null ? null : n(k) * PY, o = {}, set = (k, v) => { if (v != null) o[k] = v; };
    set("site", n("site_area_m2")); set("far", n("far_pct")); set("gfaAbove", n("gfa_above_m2")); set("gfaTotal", n("gfa_total_m2")); set("floors", n("floors_above")); set("below", n("floors_below")); set("land", n("land_cost")); set("mw", n("capacity_mw"));
    const u = [n("units_large"), n("units_small"), n("senior_units")].filter(v => v != null); if (u.length) o.units = u.reduce((s, v) => s + v, 0);
    set("retail", py("comm_area_py")); set("lease", py("nla_py")); if (n("construction_ppy") != null && n("gfa_total_m2") != null) o.build = n("construction_ppy") * n("gfa_total_m2") / PY / 1e4; return o;
  }
  const AREA_U = [[/평/, PY], [/㎡|m2|m²|제곱미터/i, 1]], WON_U = [[/억/, 1], [/백만/, 0.01], [/천원/, 1e-5], [/만원/, 1e-4], [/^\W*원|단위\W*원|\(원\)/, 1e-8]];
  const unitOf = (t, L) => { for (const [re, k] of L) if (re.test(t)) return k; return null; };
  // 이 프로그램 엑셀 결과 시트(Values)의 경로 → 견줄 항목
  const PATHS = { "cost.land": "land", "cost.construction": "build", "cost.tdc": "cost", "revenue.total": "revenue", "returns.profit": "profit" };
  /** 시트에서 항목을 찾는다 → { 항목: { value, raw, where, sure, alts } }. 단위를 모르는 금액은 sure=false 이고 value=null */
  function extract(sheets) {
    const out = {}, named = {}, results = {}, inputs = new Set(["Inputs", "Assumptions"]), col = c => { let s = ""; for (c++; c > 0; c = Math.floor((c - 1) / 26)) s = String.fromCharCode(65 + (c - 1) % 26) + s; return s; };
    const own = sheets.some(s => s.name === "Values" && (s.rows[0] || [])[0] === "path"); // 이 프로그램이 만든 엑셀이면 입력·결과 시트만 읽는다
    for (const sh of sheets) {
      if (inputs.has(sh.name)) for (const r of sh.rows) if (typeof r[0] === "string" && /^[a-z][a-z0-9_]+$/.test(r[0].trim()) && typeof r[2] === "number") named[r[0].trim()] = r[2];
      if (sh.name === "Values" && sh.rows[0] && sh.rows[0][0] === "path") { for (const r of sh.rows) if (PATHS[r[0]] && typeof r[1] === "number") results[PATHS[r[0]]] = r[1]; continue; }
      if (own || inputs.has(sh.name)) continue;
      const sheetUnit = sh.rows.slice(0, 12).flat().filter(x => typeof x === "string" && /단위/.test(x)).join(" ");
      sh.rows.forEach((row, y) => row.forEach((cell, x) => {
        if (typeof cell !== "string" || cell.length > 40) return; const name = cell.replace(/\([^)]*\)|\[[^\]]*\]|[\s·:：*.\-_]/g, "").replace(/^\d+/, ""), f = FIELDS.find(q => q.names.test(name)); if (!f) return;
        let vx = -1, vy = y; for (let k = x + 1; k <= x + 6 && k < row.length; k++) if (typeof row[k] === "number") { vx = k; break; } else if (typeof row[k] === "string" && FIELDS.some(q => q.names.test(row[k].replace(/\([^)]*\)|\s/g, "")))) break;
        if (vx < 0) for (let k = y + 1; k <= y + 2 && k < sh.rows.length; k++) if (typeof sh.rows[k][x] === "number") { vx = x; vy = k; break; }
        if (vx < 0) return; let v = sh.rows[vy][vx], k = 1, sure = true; const raw = v, near = [cell, ...[vx - 1, vx + 1, vx + 2].filter(i => i !== x).map(i => sh.rows[vy][i])].filter(q => typeof q === "string").join(" "), head = []; for (let i = vy - 1; i >= Math.max(0, vy - 15); i--) if (typeof sh.rows[i][vx] === "string") { head.push(sh.rows[i][vx]); break; }
        if (f.kind === "won" && /[/당](평|㎡|m2|m²|세대|호|실)|평당|세대당|%/.test(near + head.join(" "))) return; // 단가·비율은 금액이 아니다
        if (f.kind === "area" || f.kind === "won") { const L = f.kind === "area" ? AREA_U : WON_U, u = [near, head.join(" "), sheetUnit].map(t => unitOf(t, L)).find(q => q != null); if (u == null) { sure = false; k = f.kind === "area" ? 1 : null; } else k = u; }
        if (f.kind === "pct" && v > 0 && v <= 20 && f.key === "far") v *= 100; if (f.kind === "pct" && f.key === "bcr" && v > 0 && v <= 1) v *= 100;
        if (f.kind === "n" && (v < 0 || v > 20000)) return;
        const hit = { value: k == null ? null : v * k, raw, where: `${sh.name}!${col(vx)}${vy + 1}`, sure, alts: 0 }, old = out[f.key];
        if (!old) out[f.key] = hit; else { if (old.value != null && hit.value != null && Math.abs(old.value - hit.value) > Math.abs(old.value) * 0.005) old.alts++; if (!old.sure && sure) out[f.key] = Object.assign(hit, { alts: old.alts }); }
      }));
    }
    const a = Object.assign(fromInputs(named), results); for (const k in a) out[k] = { value: a[k], raw: a[k], where: k in results ? "Values 시트" : "입력 시트", sure: true, alts: 0 }; return out;
  }

  /** 배치안 하나를 견줄 값으로. f: Massing.feas 결과, gross: 본 용도 몫 연면적 */
  function valuesOf(S, o, f, gross) {
    const u = S.tower.use, ext = S.mode === "extend", v = { site: S.siteArea, gfaAbove: o.far, gfaTotal: ext ? null : o.far + (o.bArea || 0), far: o.farPct, bcr: o.bcrPct, floors: o.floors, below: ext ? null : o.bFloors, units: o.units || null, excl: o.excl, cars: o.cars, retail: o.base && o.base.use === "retail" ? o.base.far : null, land: f.land, build: f.build, revenue: f.total, cost: f.cost, profit: f.profit };
    if (u === "office" || u === "hotel") v.lease = gross; if (u === "datacenter") v.mw = (f.rev[0] || {}).qty; return v;
  }
  /** 규모검토 안(a)과 사업수지(b)를 견준다. lim: { far, bcr, floors } 법규 한도 */
  function compare(a, b, lim) {
    lim = lim || {}; return FIELDS.map(f => {
      const x = a[f.key], y = b[f.key], r = { key: f.key, label: f.label, kind: f.kind, a: x == null ? null : x, b: y == null ? null : y, diff: null, pct: null, level: "none", why: "" };
      if (y == null) { r.level = x == null ? "skip" : "none"; r.why = x == null ? "" : "사업수지에 없는 항목"; return r; }
      if (x == null) { r.why = ["revenue", "profit"].includes(f.key) ? "규모검토 쪽 매출 단가가 비어 있음" : ["land", "cost"].includes(f.key) ? "규모검토 쪽 토지비가 비어 있음" : "이 안에는 없는 항목"; return r; }
      r.diff = y - x; r.pct = x ? r.diff / Math.abs(x) * 100 : null; const p = f.kind === "pct" ? Math.abs(r.diff) : Math.abs(r.pct == null ? (r.diff ? 100 : 0) : r.pct), more = r.diff > 0;
      r.level = p <= f.tol[0] + 1e-9 || (f.kind === "n" && !Math.round(r.diff)) ? "ok" : p <= f.tol[1] ? "warn" : "bad";
      if (f.key === "far" && lim.far && y > lim.far * 1.001) { r.level = "bad"; r.why = `사업수지 용적률이 한도 ${lim.far}%를 넘음. 계획 변경이나 완화 제도가 있어야 함`; }
      else if (f.key === "bcr" && lim.bcr && y > lim.bcr * 1.001) { r.level = "bad"; r.why = `사업수지 건폐율이 한도 ${lim.bcr}%를 넘음`; }
      else if (f.key === "gfaAbove" && lim.far && a.site && y > a.site * lim.far / 100 * 1.005) { r.level = "bad"; r.why = `이 대지에서 용적률 ${lim.far}%로 지을 수 있는 최대 ${Math.round(a.site * lim.far / 100).toLocaleString("ko-KR")}㎡보다 큼`; }
      else if (f.key === "cars") { r.level = y < x ? "bad" : "ok"; r.why = y < x ? "사업수지 주차 대수가 법정 대수보다 적음" : more ? "법정 대수보다 여유 있게 잡음" : ""; }
      else if (r.level !== "ok") r.why = { site: "대지면적이 다르면 나머지 면적이 모두 어긋남. 토지대장 면적으로 맞출 것", gfaAbove: more ? "사업수지가 실제 들어가는 면적보다 크게 잡음" : "사업수지가 면적을 덜 씀. 더 지을 여지가 있음", gfaTotal: "지하 면적 차이일 수 있음. 지하 층수와 주차 대수를 함께 볼 것", far: more ? "사업수지 용적률이 배치안보다 높음" : "배치안보다 용적률을 덜 씀", bcr: "저층부 크기나 동 형식이 다름", floors: "층고나 한 층 면적을 다르게 잡음", below: more ? "사업수지가 지하를 더 깊게 잡아 공사비가 커짐" : "법정 주차를 넣기에 지하가 모자랄 수 있음", units: more ? "세대·호실이 평면에 들어가는 수보다 많음. 매출이 부풀 수 있음" : "평면에는 더 많이 들어감. 유닛 크기나 전용률을 확인할 것", excl: "전용률을 다르게 잡음", lease: "임대면적에 지하·공용을 넣었는지 확인할 것", retail: "저층부 층수나 면적이 다름", mw: "연면적당 전력 가정이 다름", land: "토지비 가정이 다름", build: "평당 공사비나 연면적 가정이 다름", revenue: "분양·임대 단가나 면적이 다름", cost: "토지비·공사비·금융비용 가운데 다른 항목이 있음", profit: "위의 매출과 사업비 차이가 쌓인 결과" }[f.key] || "";
      return r;
    }).filter(r => r.level !== "skip");
  }
  /** 사업수지 안에서 서로 안 맞는 값 */
  function selfCheck(b) {
    const out = [], near = (x, y, t) => Math.abs(x - y) <= Math.abs(y) * t, n = v => Math.round(v).toLocaleString("ko-KR");
    if (b.site && b.far && b.gfaAbove && !near(b.site * b.far / 100, b.gfaAbove, 0.02)) out.push(`대지면적 × 용적률은 ${n(b.site * b.far / 100)}㎡인데 지상 연면적은 ${n(b.gfaAbove)}㎡임`);
    if (b.gfaAbove && b.gfaTotal && b.gfaTotal < b.gfaAbove * 0.999) out.push("전체 연면적이 지상 연면적보다 작음");
    if (b.revenue != null && b.cost != null && b.profit != null && Math.abs(b.revenue - b.cost - b.profit) > Math.max(1, Math.abs(b.revenue) * 0.01)) out.push(`매출 - 총사업비는 ${n(b.revenue - b.cost)}억원인데 사업이익은 ${n(b.profit)}억원임(세금이나 빠진 비용 확인)`);
    if (b.cost && b.land != null && b.build != null && b.land + b.build > b.cost * 1.001) out.push("토지비와 공사비의 합이 총사업비보다 큼");
    if (b.excl && b.gfaTotal && b.excl > b.gfaTotal) out.push("전용면적이 연면적보다 큼");
    return out;
  }
  /** 사업수지에 맞춘 2차안의 배치 입력. 법규 한도는 넘기지 않고, 넘긴 요구는 held 로 알린다 */
  function develop(spec, b, base) {
    const s = JSON.parse(JSON.stringify(spec)), held = [], area = base.site, want = {}; const wantFar = b.gfaAbove ? b.gfaAbove / area * 100 : b.far;
    if (wantFar) { if (wantFar > spec.law.far * 1.001) held.push(`용적률 ${wantFar.toFixed(0)}% 요구는 한도 ${spec.law.far}%까지만 반영`); s.law.far = Math.min(spec.law.far, wantFar); want.far = area * s.law.far / 100; }
    if (b.floors && s.mode !== "extend") s.tower.maxFloors = want.floors = Math.max(1, Math.round(b.floors));
    if (b.retail != null && s.mode !== "extend" && s.podium.use === "retail") { // 상업 면적에 맞춰 저층부 층수와 바닥을 다시 정한다
      if (b.retail < 1) s.podium.floors = 0; else { const cap = area * spec.law.bcr / 100, n = Math.max(1, Math.ceil(b.retail / cap - 0.02)); s.podium.floors = n; s.podium.cover = Math.min(spec.law.bcr, b.retail / n / area * 100); }
    }
    if (b.units) { want.units = b.units; const ex = b.excl ? b.excl / b.units : null; if (ex && ex >= 14 && ex <= 200) s.tower.unitArea = +ex.toFixed(1); }
    if (b.bcr) { if (b.bcr > spec.law.bcr * 1.001) held.push(`건폐율 ${b.bcr.toFixed(0)}% 요구는 한도 ${spec.law.bcr}%까지만 반영`); }
    s.target = want; return { spec: s, held };
  }

  /** 배치안 하나를 사업 파일에 저장할 모양으로(면적·주차·층 묶음의 대지 좌표). 서버와 화면이 같은 것을 쓴다 */
  function pack(M, S, o) {
    const r2 = p => p.map(q => [+q[0].toFixed(2), +q[1].toFixed(2)]), base = o.base, on = o.region === "on" && base ? base.floors : 0;
    return {
      metrics: { use: S.tower.use, mode: S.mode, form: o.form, count: o.count, site: S.siteArea, far: o.farPct, bcr: o.bcrPct, floors: o.floors, height: o.height, gfa_above: o.far, gfa_total: o.far + (o.bArea || 0), basement: o.bArea || 0, floors_below: o.bFloors, tower_gfa: o.mix ? o.mix.reduce((s, x) => s + (x.at === "tower" ? x.gfa : 0), 0) : o.towerGfa,
        base_use: base ? base.use : null, base_gfa: base ? base.far : 0, base_floors: base ? base.floors : 0, existing: !!(base && base.existing), foot: o.foot, units: o.units, unit_m2: S.tower.unitArea, excl: o.excl, cars: o.cars, mix: o.mix || null, stalls: o.stalls, podium_type: (base && base.name) || null, open_space: o.openArea || 0, mech: !!o.mech, park_kind: o.park ? o.park.kind : null, park_short: !!o.parkShort, escape_short: !!o.escBad, escape_why: o.escBad ? [...new Set(o.esc.bad)].slice(0, 4).join(", ") : "", sun: o.sunAvg, view: o.viewPct, limit_far: S.law.far, limit_bcr: S.law.bcr, limit_height: S.law.height || null },
      parking: (o.parkRows || []).map(p => ({ use: p.use, qty: p.qty, unit: p.unit, rate: p.rate, cars: p.cars })),
      checks: M.checks(S, o, {}).map(c => ({ level: c.level, name: c.name, text: c.text })),
      wings: o.wings, forms: o.towers.map(t => t.form), region: o.region,
      geom: { poly: r2(S.site.poly), edges: S.site.edges, line: ((q) => q ? r2(q) : null)(M.inset(S.site.poly, S.clear)), below: on, floor_h: S.tower.fh, basement: S.basement && S.basement.poly ? r2(M.basePoly(S, o)) : null,
        base: base ? { poly: r2(base.poly), type: base.type || null, name: base.name || null, parts: M.partsOf(base).map(q => r2(q.poly)), open: (base.open || []).map(x => ({ kind: x.kind, area: x.area, poly: r2(x.poly) })), floors: base.floors, fh: base.fh, top: base.top, use: base.use, mix: base.mix || null, existing: !!base.existing } : null,
        towers: o.towers.map(t => ({ floors: t.floors, z0: t.z0, z: t.z, groups: t.groups.map(g => ({ use: g.use || S.tower.use, fh: g.fh || S.tower.fh, columns: (g.st ? g.st.cols : []).map(c => { const p = M.at(g.w, c.u, c.v); return { x: +p[0].toFixed(2), y: +p[1].toFixed(2), size: Math.max(c.sx, c.sy), sx: c.sx, sy: c.sy }; }), walls: (g.st ? g.st.walls : []).map(r => r2(M.localRect(g.w, r))), poly: r2(M.corners(g.w)), z0: g.z0, z1: g.z1, f0: g.f0, n: g.n, w: g.w, cores: g.plan.cores.map(c => r2(M.localRect(g.w, c))), halls: g.plan.halls.map(c => r2(M.localRect(g.w, c))), units: g.plan.units.map(c => r2(M.localRect(g.w, c))) })) })) },
    };
  }

  const api = { pack, test, judge, caps, withNotice, noticeEdges, incentiveFar, incentiveSteps, incentiveParts, incentiveCombos, pairOf, spread, readXlsx, readCsv, extract, fromInputs, FIELDS, valuesOf, compare, selfCheck, develop };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.MassingFlow = api;
})(typeof self !== "undefined" ? self : this);
