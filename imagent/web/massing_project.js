/* 규모검토 화면 → 사업 파일 → IM. 화면(아티팩트·서버)과 테스트(node)가 같이 쓴다. 서버를 부르는 방법은 call 로 받는다. */
(function (root) {
  "use strict";
  const wait = ms => new Promise(f => setTimeout(f, ms));
  const parse = p => typeof p === "string" ? JSON.parse(p) : p;
  // 서버에는 닿았을 수 있는데 답만 못 받은 경우. 이때는 다시 부르지 않고 사업 파일을 읽어 결과를 찾는다
  const lost = e => { const c = String(e && e.code || ""), m = String(e && e.message || e); return /timeout|timed out|server_unavailable|network|Failed to fetch|50[234]|524|aborted/i.test(c + " " + m); };

  /** 오래 걸리는 일 하나. 답을 못 받으면 ready(파일)이 참이 될 때까지 사업 파일을 읽는다 */
  async function long(call, tool, args, ready, opt) {
    const o = Object.assign({ every: 10000, limit: 300000 }, opt);
    try { const r = parse(await call(tool, args)); return r.project || r; } catch (e) { if (!lost(e)) throw e; }
    for (let t = 0; t < o.limit; t += o.every) {
      await wait(o.every); let p; try { p = parse(await call("project_get", { project_id: args.project_id })); } catch (e) { if (lost(e)) continue; throw e; }
      if (ready(p)) return p;
    }
    throw new Error("서버가 5분 안에 끝내지 못했습니다. 잠시 뒤 다시 눌러 주세요");
  }

  /** 화면 상태 → project_save_screen 인자. 이름과 면적만 고르고, 값이 없는 칸은 보내지 않는다 */
  function payload(q) {
    const d = q.look || {}, list = (d.addresses || []).filter(Boolean), f = d.facts || {}, site = { area_m2: d.area_m2, zones: d.zoning, plans: d.plans, lat: d.lat, official_won_m2: d.land_price, station_name: f.station_name, station_dist_m: f.station_dist_m, existing_gfa_m2: f.existing_gfa_m2, existing_floors: f.existing_floors, existing_year: f.existing_year };
    if (d.poly) { site.poly = d.poly; site.edges = (d.edges || []).map(e => ({ road: +e.road || 0, setback: +e.setback || 0 })); }
    for (const k of Object.keys(site)) if (site[k] == null || site[k] === "" || (Array.isArray(site[k]) && !site[k].length) || site[k] === 0) delete site[k];
    return { address: list[0] || d.address || q.address, extra_addresses: list.slice(1), uses: q.uses, scheme: q.scheme, site, limits: q.limits || {}, others: (q.others || []).slice(0, 6).map(o => ({ label: o.label, metrics: o.metrics })), prices: q.prices || {}, ...(q.land_100m > 0 ? { land_100m: q.land_100m } : {}), ...(q.name ? { name: q.name } : {}) };
  }

  /** 지금 안으로 IM 까지. 돌려주는 값: { id, files: [{name, url}], note, chosen, needs, project } */
  async function make(q) {
    const say = q.onStep || (() => {}), opt = q.poll;
    say("지금 안을 사업 파일에 담는 중입니다");
    let p = parse(await q.call("project_save_screen", payload(q))); const id = p.id;
    if (!p.research || !p.research.land || !p.research.land.ok) {
      const had = p.rev; say("실거래와 땅값을 조사하는 중입니다. 1~2분 걸립니다");
      p = await long(q.call, "project_research", { project_id: id }, x => x.rev > had, opt);
    }
    const before = p.rev; say("IM PPT와 엑셀을 만드는 중입니다. 1~3분 걸립니다");
    p = await long(q.call, "project_make_im", { project_id: id }, x => x.rev > before && !!(x.im && x.im.at), opt);
    const all = Object.entries((p.im || {}).files || {}), files = all.filter(([, u]) => /^https:\/\//.test(u)).map(([name, url]) => ({ name, url }));
    if (!files.length) throw new Error("IM은 만들었지만 서버의 파일 저장소에 올리지 못해 내려받을 수 없습니다. Vercel의 파일 저장소(Blob) 상태를 확인해 주세요");
    say("IM을 만들었습니다"); return { id, files, note: p.im.note || null, chosen: p.chosen, needs: p.needs || [], project: p };
  }

  /** 서버 화면(/massing)에서 쓰는 call. 도구 이름을 /massing/project 의 action 으로 바꾼다 */
  const ACTION = { project_save_screen: "save_screen", project_research: "research", project_make_im: "make", project_get: "open" };
  const httpCall = token => async (tool, args) => {
    const { project_id, ...rest } = args, r = await fetch("massing/project", { method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + token() }, body: JSON.stringify({ action: ACTION[tool], ...(project_id ? { id: project_id } : {}), ...rest }) });
    if (!r.ok) throw Object.assign(new Error((await r.text()).slice(0, 200) || "서버 오류 " + r.status), { code: r.status >= 502 || r.status === 429 && ACTION[tool] === "open" ? "server_unavailable" : "tool_error" }); return r.json();
  };

  const api = { make, payload, httpCall };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.MassingProject = api;
})(typeof self !== "undefined" ? self : this);
