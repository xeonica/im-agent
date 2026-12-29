"""3차원 규모검토: 배치 엔진(web/massing_engine.js, node 로 실행)과 화면·대지 조회 경로. 모든 대지는 합성 데이터."""
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from imagent import mcp_server
from imagent.collect import site_shape
from imagent.estimate import scale_review as sr

ENGINE = Path(mcp_server.__file__).parent / "web" / "massing_engine.js"
LON, LAT = 127.0, 37.5
KX, KY = 111320 * math.cos(math.radians(LAT)), 110540
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node 없음")

SETUP = """
const M = require(process.argv[1]);
const spec = (use, o = {}) => ({ site: { poly: o.poly || [[-45,-35],[45,-35],[45,35],[-45,35]], edges: [{road:12,setback:3},{setback:2},{road:o.north||0,setback:2},{setback:2}] },
  law: { bcr: 60, far: 400, height: o.height || 0, daylight: !!o.daylight, window: use === "housing" ? 2 : 0, lat: 37.5 }, mode: o.mode || "new",
  podium: { use: "retail", floors: o.podium || 0, fh: 4.5 }, existing: { foot_m2: 2500, floors: 4, fh: 4.5, far_m2: 10000, how: "both", side: "N", maxAdd: 3 },
  tower: { use, maxCount: 3 }, priority: "balance" });
const use = process.argv[2];
// 창 있는 벽의 점마다 직각으로 0.25m 씩 나아가며 다른 동에 닿는 거리(엔진의 facing 과 따로 잰다)
const rays = (w, b) => { const out = [], [U, V] = M.axes(w), ps = b.groups.map(g => M.corners(g.w)), walls = [[V, U, w.D / 2, w.L / 2], [[-V[0], -V[1]], U, w.D / 2, w.L / 2]]; if (w.kind === "quad") walls.push([U, V, w.L / 2, w.D / 2], [[-U[0], -U[1]], V, w.L / 2, w.D / 2]);
  for (const [n, t, off, half] of walls) for (const k of [-0.98, -0.5, 0, 0.5, 0.98]) for (let d = 0.1; d < 60; d += 0.25) { const p = [w.x + n[0] * (off + d) + t[0] * half * k, w.y + n[1] * (off + d) + t[1] * half * k]; if (ps.some(q => M.inside(p, q))) { out.push(d + 0.1); break; } } return out; };
const wings = o => o.towers.flatMap(t => t.groups.map(g => [t, g]));
"""


def node(js, use=""):
    out = subprocess.run(["node", "-e", SETUP + js, str(ENGINE), use], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@needs_node
def test_daylight_rule_matches_python():
    zs = [3, 9, 10, 10.5, 17, 17.5, 30, 60]
    assert node(f"console.log(JSON.stringify({zs}.map(M.daylightSetback)))") == [sr.daylight_setback(z) for z in zs]


@needs_node
@pytest.mark.parametrize("use,opt", [("officetel", {"podium": 2}), ("housing", {"daylight": True}), ("office", {"height": 60}),
                                     ("datacenter", {}), ("hotel", {"podium": 1}), ("office", {"mode": "extend"})])
def test_options_obey_limits(use, opt):
    r = node(f"""const r = M.searchAll(spec("{use}", {json.dumps(opt)}), 200), S = r.S;
    console.log(JSON.stringify(r.options.map(o => ({{ far: o.far, foot: o.foot, h: o.height, floors: o.floors, units: o.units, cars: o.cars, stalls: o.stalls, b: o.bFloors, region: o.region,
      gfa: (o.base ? o.base.far : 0) + wings(o).reduce((s, [, g]) => s + g.w.L * g.w.D * g.n, 0), counted: wings(o).reduce((s, [, g]) => s + g.plan.units.length * g.n, 0),
      inside: wings(o).every(([, g]) => M.fits(M.corners(g.w), o.region === "on" ? S.base.poly : S.site.poly, o.region === "on" ? null : S.clear)),
      gap: Math.min(1e9, ...o.towers.flatMap((a, i) => o.towers.slice(i + 1).map(b => Math.min(...a.groups.flatMap(p => b.groups.map(q => M.polyDist(M.corners(p.w), M.corners(q.w))))) - (use === "housing" ? 4 : S.tower.minGap)))),
      face: use !== "housing" ? 0 : Math.min(1e9, ...o.towers.flatMap((a, i) => o.towers.flatMap((b, j) => i === j ? [] : a.groups.flatMap(g => rays(g.w, b)).map(d => d - Math.max(10, 0.5 * (a.z - a.z0)))))),
      sunOk: !S.law.daylight || wings(o).every(([, g]) => M.northOk(g.w, g.z1, S.site, true)),
      winOk: !S.law.window || o.towers.every(t => t.groups.filter(g => g.f0 === 0).every(g => t.z - t.z0 <= M.windowMaxH(g.w, S.site, 2) + 1e-6)) }}))))""", use)
    assert r
    for o in r:
        assert o["far"] <= 6300 * 4 * 1.001 and o["foot"] <= 6300 * 0.6 * 1.001
        assert o["gfa"] == pytest.approx(o["far"], rel=1e-6)                       # 층별 바닥 합 = 용적률 산정 연면적
        assert o["inside"] and o["sunOk"] and o["winOk"] and o["gap"] >= -1e-6 and o["face"] >= -0.2
        assert o["floors"] <= (12 if use == "datacenter" else 49)
        if opt.get("height"):
            assert o["h"] <= opt["height"] + 1e-6
        if use in ("officetel", "housing", "hotel"):
            assert o["units"] == o["counted"] > 0
        if opt.get("mode") != "extend":
            assert o["stalls"] * o["b"] >= o["cars"]
    if opt.get("mode") == "extend":
        assert {o["region"] for o in r} == {"on", "off"}


@needs_node
def test_floor_plan_rooms_do_not_overlap():
    bad = node("""const out = []; for (const use of ["officetel","housing","office","datacenter","hotel"]) { const u = M.USES[use], t = { use, unitArea: u.unit, combo: 4, forms: ["bar","ell","tower"] };
      for (const s of M.shapes(t)) for (const w0 of s.wings) for (const a of [0, 2, 3.5]) { const w = Object.assign({ x: 0, y: 0, a }, w0), p = M.floorPlan(w, t), rs = [...p.units, ...p.cores, ...p.halls]; let A = 0;
        rs.forEach((r, i) => { A += (r.u1 - r.u0) * (r.v1 - r.v0); if (r.u0 < -w.L/2 - .01 || r.u1 > w.L/2 + .01 || r.v0 < -w.D/2 - .01 || r.v1 > w.D/2 + .01) out.push([use, s.form, "밖"]);
          rs.slice(i + 1).forEach(q => { if (Math.min(r.u1, q.u1) - Math.max(r.u0, q.u0) > .01 && Math.min(r.v1, q.v1) - Math.max(r.v0, q.v0) > .01) out.push([use, s.form, "겹침"]); }); });
        if (A > w.L * w.D * 1.001 || A < w.L * w.D * 0.85 || p.excl > A) out.push([use, s.form, a, "면적", A / w.L / w.D]); } } console.log(JSON.stringify(out));""")
    assert bad == []


@needs_node
def test_sun_and_shadow():
    r = node("""const box = (x, y) => ({ groups: [{ w: { x, y, a: 0, L: 30, D: 12 }, z0: 0, z1: 60 }] });
      const south = o => { const f = M.exposure(o, 37.5, 10, 20, 0.5).faces.filter(f => f.ti === 0 && f.n[1] < -0.9); return f.reduce((s, x) => s + x.sun, 0) / f.length; };
      console.log(JSON.stringify([south({ towers: [box(0, 0)] }), south({ towers: [box(0, 0), box(0, -25)] })]))""")
    assert r[0] == pytest.approx(6) and r[1] < 3                                    # 앞을 막으면 해가 줄어든다


@needs_node
def test_dxf_round_trip():
    r = node("""const r = M.searchAll(spec("officetel", { podium: 2 }), 60), d = M.dxf(r.S, r.options[0]);
      const lw = ["0","SECTION","2","ENTITIES","0","LWPOLYLINE","90","4","70","1","10","0","20","0","10","50000","20","0","10","50000","20","30000","10","0","20","30000","0","ENDSEC","0","EOF"].join("\\n");
      console.log(JSON.stringify({ site: M.area(M.readDxf(d)), mm: M.area(M.readDxf(lw)), layers: ["SITE","UNIT","CORE","PODIUM","PARKING"].every(k => d.includes("\\r\\n" + k + "\\r\\n")), n: d.split("\\r\\n").length, junk: M.readDxf("x") }))""")
    assert r["site"] == pytest.approx(6300, rel=1e-3) and r["mm"] == pytest.approx(1500) and r["layers"] and r["n"] % 2 == 1 and r["junk"] is None


def ring(*pts):
    return [(LON + x / KX, LAT + y / KY) for x, y in pts + pts[:1]]


def test_local_outline_reads_roads_and_simplifies():
    shape = {"rings": [ring((0, 0), (0, 30), (20, 30), (40, 30), (40, 0))], "open": [{"jimok": "도", "ring": ring((-20, 30), (80, 30), (80, 38), (-20, 38))}]}
    o = site_shape.local_outline(shape)
    p, n = o["poly"], len(o["poly"])
    assert n == 4                                                                     # 직선 위의 꼭짓점은 버린다
    assert sum(p[i][0] * p[(i + 1) % n][1] - p[(i + 1) % n][0] * p[i][1] for i in range(n)) / 2 == pytest.approx(1200, rel=1e-3)
    assert sorted(e["road"] for e in o["edges"]) == [0, 0, 0, pytest.approx(8, abs=0.6)]
    with pytest.raises(ValueError):
        site_shape.local_outline({"rings": shape["rings"] * 2, "open": []})


def test_housing_north_line_is_middle_of_road():
    r, road = ring((0, 0), (20, 0), (20, 30), (0, 30)), ring((-50, 30), (80, 30), (80, 38), (-50, 38))
    _, _, b, far = sr.strips([r], [road], housing=True)[0]
    assert far - b == pytest.approx(4, rel=1e-3)                                      # 시행령 제86조 제6항


def test_page_has_engine_inlined():
    from starlette.testclient import TestClient
    page = TestClient(mcp_server.server.streamable_http_app()).get("/massing").text
    assert "function searchAll" in page and "/*ENGINE*/" not in page and "/massing" in mcp_server.OPEN_PATHS and "/massing/site" not in mcp_server.OPEN_PATHS


def test_redraw_frees_instanced_boxes():
    """three.js r128 의 InstancedMesh 는 geometry.dispose() 만으로 위치 버퍼가 비워지지 않는다. 끌 때마다 다시 그리므로 쌓인다."""
    page = (Path(mcp_server.__file__).parent / "web" / "massing.html").read_text(encoding="utf-8")
    wipe = page[page.index("function draw3d"):page.index("G.clear()")]
    assert 'x.isInstancedMesh) x.dispatchEvent({ type: "dispose" })' in wipe


@needs_node
def test_one_by_one_placement_beats_few_towers():
    r = node("""const s = spec("housing", { poly: [[-70,-60],[70,-60],[70,60],[-70,60]] }), best = m => { s.law.aptSetback = 0; s.tower.maxCount = m; return Math.max(...M.searchAll(s, 200).options.map(o => o.farPct)); };
      console.log(JSON.stringify([best(2), best(8)]))""")
    assert r[1] > r[0] * 1.1


@needs_node
def test_replan_and_envelope():
    r = node("""const s = spec("housing", { daylight: true }), r = M.searchAll(s, 200), o = r.options.find(o => o.count === 1), S = r.S, f = o.towers.map(t => t.form), mv = d => o.wings.map(q => q.map(w => Object.assign({}, w, { y: w.y + d })));
      const dirs = [0, Math.PI / 2], over = r.options.filter(o => o.towers.some(t => t.groups.some(g => [[0, 0], [.49, .49], [-.49, .49], [.49, -.49], [-.49, -.49]].some(([u, v]) => M.heightAt(S, M.at(g.w, u * g.w.L, v * g.w.D), dirs) < g.z1 - 0.01))));
      console.log(JSON.stringify({ same: M.replan(S, o.wings, f, o.region).opt.far === o.far, out: M.replan(S, mv(60), f, o.region).why, near: M.replan(S, [o.wings[0], o.wings[0].map(w => Object.assign({}, w, { x: w.x + 1 }))], [f[0], f[0]], o.region).why, over: over.length, top: M.envelope(S).top }))""")
    assert r["same"] and r["out"] == "건축 가능선을 벗어납니다" and r["near"] in ("동간거리가 모자랍니다", "건축 가능선을 벗어납니다")
    assert r["over"] == 0 and r["top"] > 30                                          # 만든 안은 모두 '지을 수 있는 덩어리' 안에 있다


@needs_node
def test_senior_and_large_homes_parking():
    r = node("""const r = M.searchAll(Object.assign(spec("senior"), { podium: { use: "community", floors: 1, fh: 4.5 } }), 60), o = r.options[0];
      console.log(JSON.stringify({ units: o.units, cars: o.cars, far: o.far, big: M.perUnitCars(130), base: o.base.use, names: M.checks(r.S, o).map(c => c.name) }))""")
    assert r["units"] > 30 and r["cars"] == math.ceil(r["far"] / 200 - 1e-9) and r["base"] == "community"
    assert r["big"] == pytest.approx(2) and "노인복지주택 세대수" in r["names"]


@needs_node
def test_extension_counts_only_added_parking():
    r = node("""const r = M.searchAll(spec("office", { mode: "extend" }), 100); console.log(JSON.stringify(r.options.map(o => [o.cars, o.towerGfa])))""")
    assert r and all(c == math.ceil(g / 100 - 1e-9) for c, g in r)


@needs_node
def test_quick_feasibility_adds_up():
    r = node("""const r = M.searchAll(spec("officetel", { podium: 2 }), 60), S = r.S, o = r.options[0], by = { officetel: { price: 4000 }, retail: { price: 3000 } }, f = M.feas(S, o, { land: 500, other: 20, by });
      const at = p => M.feas(S, o, { land: 500, other: 20, by: { officetel: { price: p }, retail: { price: 3000 } } });
      console.log(JSON.stringify({ f, sale: o.excl / 3.305785 * 4000 / 1e4 + o.base.far / 3.305785 * 3000 / 1e4, be: at(f.be).profit, land0: M.feas(S, o, { land: f.landMax, other: 20, by }).profit, blank: M.feas(S, o, { land: 500 }), noLand: M.feas(S, o, { by }).cost }))""")
    f = r["f"]
    assert f["total"] == pytest.approx(r["sale"]) and f["profit"] == pytest.approx(f["total"] - f["cost"])
    assert f["cost"] == pytest.approx(f["land"] + f["acq"] + f["build"] + f["design"] + f["spare"] + f["other"] + f["fin"])
    assert r["be"] == pytest.approx(0, abs=1e-6) and r["land0"] == pytest.approx(0, abs=1e-6)    # 손익분기 단가·토지비를 넣으면 이익 0
    assert r["blank"]["total"] is None and "오피스텔 단가" in r["blank"]["miss"] and r["blank"]["bePy"] > 0 and r["noLand"] is None


@needs_node
def test_elevation_stl_and_checks():
    r = node("""const r = M.searchAll(spec("office", { podium: 1 }), 60), S = r.S, o = r.options[0], f = M.elevation(o, [0, -1]), L = [[0,0],[4,0],[4,1],[1,1],[1,4],[0,4]];
      const st = M.stl(S, o), vol = (() => { let v = 0; const q = [...st.matchAll(/vertex (\\S+) (\\S+) (\\S+)/g)].map(m => m.slice(1).map(Number)); for (let i = 0; i < q.length; i += 3) { const [a, b, c] = [q[i], q[i + 1], q[i + 2]]; v += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6; } return v; })();
      let want = S.siteArea * 0.5 + o.base.far * o.base.fh + o.towerGfa * S.tower.fh; o.towers.forEach(t => t.groups.forEach(g => { if (g.z1 >= t.z) g.plan.cores.forEach(c => { want += (c.u1 - c.u0) * (c.v1 - c.v0) * 3; }); }));
      console.log(JSON.stringify({ top: Math.max(...f.map(x => x.z1)), h: o.height, sorted: f.every((x, i) => !i || f[i - 1].depth <= x.depth), tri: M.triangles(L).reduce((s, t) => s + M.area(t), 0), vol, want, names: M.checks(S, o).map(c => c.name) }))""")
    assert r["top"] == pytest.approx(r["h"]) and r["sorted"] and r["tri"] == pytest.approx(7)
    assert r["vol"] == pytest.approx(r["want"], rel=1e-3)                            # 닫힌 덩어리이고 면 방향이 바깥
    assert {"계단까지 보행거리", "비상용 승강기", "공개공지"} <= set(r["names"])


@needs_node
def test_cost_defaults_follow_estimator():
    econ = node("console.log(JSON.stringify([M.ECON, M.COST]))")
    from imagent.estimate.estimator import bench
    b = bench()
    c, v = b["constants"], b["values"]
    assert (econ[1]["acq"], econ[1]["rate"], econ[1]["fee"], econ[1]["supply"]) == tuple(c[k]["value"] for k in ("acq_tax_pct", "pf_rate_pct", "pf_fee_pct", "housing_excl_ratio_pct"))
    assert econ[0]["housing"]["price"] == pytest.approx(v["hug_price_won_m2"]["by_region"]["서울"] * 3.305785, abs=1)
    assert econ[0]["office"]["price"] == pytest.approx(v["office_eff_rent_won_py"]["by_region"]["서울"] / 1e4, abs=0.05)
    assert econ[0]["office"]["cap"] == v["exit_cap_pct"]["by_sector"]["office"]["by_region"]["CBD"] and econ[0]["hotel"]["cap"] == v["exit_cap_pct"]["by_sector"]["hotel"]["by_region"]["서울"]


BASE = dict(site_area_m2=10000, far_pct=390, gfa_above_m2=39000, gfa_total_m2=52000, floors_above=25, floors_below=2, land_cost=900, equity=560, pf_a=2240)


@pytest.mark.parametrize("use,extra", [
    ("officetel", dict(units_large=600, area_large_m2=29, price_large_ppy=4000, comm_area_py=2000, comm_price_ppy=3000)),
    ("housing", dict(units_small=420, area_small_m2=78.7, price_small_ppy=6000)),
    ("office", dict(nla_py=15000, rent_ppy=15, mgmt_ppy=0, opex_ppy=0, exit_cap_pct=4.2, occupancy_pct=95)),
    ("datacenter", dict(capacity_mw=25, price_per_mw=150)), ("senior", dict(senior_units=400, unit_excl_py=14, deposit_ppy=4000))])
def test_feasibility_runs_real_model(use, extra):
    r = mcp_server.massing_feasibility(use, "", {**BASE, **extra, "evil": 1, "note": "x"})
    assert r["missing"] == [] and r["tdc"] > 900 and r["profit"] is not None and "evil" not in r["inputs"]


def test_feasibility_names_missing_inputs_and_needs_token(monkeypatch):
    r = mcp_server.massing_feasibility("datacenter", "", {**BASE, "capacity_mw": 25})
    assert r["profit"] is None and any("MW당" in m for m in r["missing"])
    with pytest.raises(ValueError):
        mcp_server.massing_feasibility("retail", "", BASE)
    assert "/massing/feasibility" not in mcp_server.OPEN_PATHS


@needs_node
def test_short_corner_edge_keeps_podium_and_missing_podium_is_not_hidden():
    r = node("""const poly = [[-80,-60],[80,-60],[80,60],[-70,60],[-80,52]], s = spec("officetel", { poly, podium: 2 }); s.law.bcr = 40; s.site.edges = poly.map(() => ({ setback: 3 }));
      const S = M.prepare(s), t = spec("officetel", { podium: 2 }); t.site.edges = t.site.edges.map(() => ({ setback: 36 })); const q = M.searchAll(t, 60);
      console.log(JSON.stringify({ foot: S.base && S.base.area, site: S.siteArea, none: q.options.length, warn: q.S.warn }))""")
    assert r["foot"] == pytest.approx(r["site"] * 0.4, rel=0.01) and r["none"] == 0 and r["warn"]


@needs_node
def test_zone_and_plan_limits():
    r = node("""const s = spec("housing"); Object.assign(s.law, { zone: "seoul-ind", planFar: 250, planFloors: 6 }); const a = M.searchAll(s, 100), S = a.S, o = a.options[0], c = M.checks(S, o).find(c => c.name === "계획 변경 필요");
      console.log(JSON.stringify({ far: o.farPct, text: c && c.text, hotel: M.zoneRule("seoul-ind", "hotel").ban, office: M.zoneRule("seoul-ind", "office").farMax, set: Math.min(...S.clear), dc: M.PARK_M2.datacenter }))""")
    assert r["far"] > 250 and "250%" in r["text"] and "6층" in r["text"] and r["hotel"] and r["office"] is None and r["set"] == 3
    from imagent.estimate.estimator import bench
    assert r["dc"] == bench()["scale_review"]["parking_m2_per_space"]["datacenter"]["seoul"]


@pytest.mark.parametrize("sector,far", [("dev_residential", 250), ("dev_officetel", 250), ("dev_senior_housing", 250), ("dev_office", 400)])
def test_seoul_industrial_zone_far_depends_on_use(sector, far):
    from imagent.deal import Deal
    from imagent.estimate import estimator
    from imagent.facts import Fact, Source
    d = Deal({"meta": {"deal_id": "t", "sector": sector, "address": "서울특별시 성동구 성수동2가 1"}})
    d.add_source(Source(id="USER_INPUT", title="사용자 입력", method="human"))
    d.set_table("parcels", "필지", [{"key": "zoning", "label": "용도지역"}, {"key": "area", "label": "면적"}],
                [{"zoning": Fact(value="준공업지역", source_id="USER_INPUT", method="human"), "area": Fact(value=1000, unit="㎡", source_id="USER_INPUT", method="human")}])
    estimator.run(d)
    assert d.val("estimates.far_pct") == far


@needs_node
def test_inset_keeps_every_setback_on_concave_and_straight_sites():
    """오목하거나 한 직선이 둘로 나뉜 대지에서도 안쪽 선은 변마다 정한 이격을 지킨다. 예전에는 이웃 변의 이격이 다르면 어겼다."""
    r = node("""let sd = 5; const R = () => { sd = (sd * 1103515245 + 12345) & 0x7fffffff; return sd / 0x7fffffff; }; let made = 0, bad = 0;
      for (let k = 0; k < 3000; k++) { const n = 3 + Math.floor(R() * 8), r = 5 + R() * 60, p = []; for (let i = 0; i < n; i++) { const t = (i + R() * .7) / n * 6.28318, q = r * (R() < .5 ? 1 : .5 + R() * .5); p.push([q * Math.cos(t), q * Math.sin(t)]); }
        const P = M.ccw(p); if (R() < .3) P.splice(1, 0, [(P[0][0] + P[1][0]) / 2, (P[0][1] + P[1][1]) / 2]);
        const c = P.map(() => [1, 2, 3, 5][Math.floor(R() * 4)]), q = M.inset(P, c); if (!q) continue; made++;
        if (q.some(v => P.some((a, i) => { const b = P[(i + 1) % P.length], l = Math.hypot(b[0] - a[0], b[1] - a[1]), u = ((v[0] - a[0]) * (b[0] - a[0]) + (v[1] - a[1]) * (b[1] - a[1])) / l; return u >= 0 && u <= l && c[i] - Math.abs((b[0] - a[0]) * (v[1] - a[1]) - (b[1] - a[1]) * (v[0] - a[0])) / l > .05; }))) bad++; }
      console.log(JSON.stringify({ made, bad }))""")
    assert r["made"] > 2000 and r["bad"] == 0


@needs_node
def test_inset_never_returns_a_line_closer_than_asked():
    """변마다 이격이 다른 작은 오목한 대지: 못 지키면 어긴 윤곽 대신 '없음'이어야 한다(무작위 시험에서 나온 대지)."""
    r = node("""const P = [[8.2,4.2],[3,6.9],[-0.7,8.1],[-3.5,3.6],[-13.9,3.4],[-5.8,-2.4],[-0.9,-13.8],[5.7,-12.8],[6.3,-5.1]], c = [2,1,2,2,5,0,5,5,0];
      const gap = q => Math.min(...P.map((a, i) => { const b = P[(i + 1) % P.length], l = (b[0]-a[0]) ** 2 + (b[1]-a[1]) ** 2; return Math.min(...q.map(v => { const u = Math.max(0, Math.min(1, ((v[0]-a[0]) * (b[0]-a[0]) + (v[1]-a[1]) * (b[1]-a[1])) / l)); return Math.hypot(v[0]-a[0]-u*(b[0]-a[0]), v[1]-a[1]-u*(b[1]-a[1])) - c[i]; })); }));
      const q = M.inset(P, c); console.log(JSON.stringify({ gap: q ? gap(q) : 0 }))""")
    assert r["gap"] > -0.05


@needs_node
def test_broken_outlines_do_not_crash_or_give_false_plans():
    r = node("""const go = poly => { const s = spec("office", { poly }); s.site.edges = poly.map(() => ({ setback: 2 })); const r = M.searchAll(s, 100); return { n: r.options.length, far: r.options.map(o => +o.far.toFixed(3)), warn: r.S.warn }; }, B = [[-45,-35],[45,-35],[45,35],[-45,35]];
      console.log(JSON.stringify({ plain: go(B), dup: go([B[0], B[1], B[1], B[2], B[3], B[3]]), cross: go([B[0], B[2], B[1], B[3]]), line: go([[0,0],[50,0],[100,0]]), two: go([[0,0],[50,0]]) }))""")
    assert r["plain"]["n"] and r["dup"]["far"] == r["plain"]["far"]
    assert r["cross"]["n"] == r["line"]["n"] == r["two"]["n"] == 0
    assert "엇갈" in r["cross"]["warn"][0] and "닫힌" in r["two"]["warn"][0]


@needs_node
def test_tidy_keeps_road_of_unchanged_edges():
    r = node("""const old = { poly: [[0,0],[40,0],[40,30],[0,30]], edges: [{ road: 15, setback: 3 }, { road: 0, setback: 1 }, { road: 6, setback: 2 }, { road: 0, setback: 1 }] };
      const roads = t => t.poly.map((a, i) => [a, t.poly[(i + 1) % t.poly.length], t.edges[i].road]).filter(x => x[2]);
      console.log(JSON.stringify([roads(M.tidy([[0,0],[40,0],[40,0],[50,15],[40,30],[0,30]], old)), roads(M.tidy([[0,30],[40,30],[40,0],[0,0]], old)), M.tidy([[0,0],[40,30],[40,0],[0,30]], old).why, M.tidy([[0,0],[1,0],[1,1]], old).why, M.tidy([], old).why]))""")
    assert r[0] == [[[0, 0], [40, 0], 15], [[40, 30], [0, 30], 6]] and sorted(x[2] for x in r[1]) == [6, 15]
    assert all({tuple(x[0]), tuple(x[1])} == ({(0, 0), (40, 0)} if x[2] == 15 else {(40, 30), (0, 30)}) for x in r[1])
    assert "엇갈" in r[2] and "30㎡" in r[3] and "30㎡" in r[4]


@needs_node
def test_search_gives_the_screen_a_turn_often():
    """계산이 화면을 오래 붙잡지 않는다. 시계로 재지 않고, 짧은 조각을 달라고 하면 그만큼 자주 돌려주는지와 결과가 같은지를 본다."""
    r = node("""const s = spec("housing", { daylight: true, poly: [[-120,-90],[120,-90],[120,90],[-120,90]] }); s.tower.maxCount = 6;
      const go = slice => { const g = M.search(s, 300, slice); let n = 0, r = g.next(); while (!r.done) { n++; r = g.next(); } return [n, r.value.options.map(o => [o.far, o.units, o.score])]; }, a = go(0), b = go(1e9);
      console.log(JSON.stringify([a[0], b[0], JSON.stringify(a[1]) === JSON.stringify(b[1])]))""")
    assert r[0] >= 30 and r[0] > r[1] and r[2]


def test_page_does_not_wait_for_the_3d_library():
    page = (ENGINE.with_name("massing.html")).read_text(encoding="utf-8")
    tag = page[page.rindex("<script", 0, page.index("three.min.js")):page.index("three.min.js")]
    assert " async " in tag


def test_address_lookup_collects_only_the_site(monkeypatch):
    """화면의 주소 조회는 필지 자료만 받는다. IM 용 지도·역세권·실거래·사진·뉴스까지 받아 30초 넘게 걸리던 문제."""
    from imagent.collect import apis, orchestrator
    from imagent.collect.http import CollectError
    from imagent.facts import Source
    src, asked = Source(id="S", title="합성"), []

    class Net:
        def __init__(self, **k): pass

        def __getattr__(self, name):
            def ask(url="?", *a, **k):
                asked.append(url)
                raise CollectError("시험: 네트워크 없음")
            return ask
    info = {"road_address": "가상로 1", "jibun_address": "서울특별시 강남구 가상동 1", "adm_cd": "1168010100", "pnu": "1168010100100010000", "dong": "가상동"}
    monkeypatch.setattr(mcp_server, "Client", Net)
    monkeypatch.setattr(apis, "juso_lookup", lambda c, a: (info, src))
    monkeypatch.setattr(apis, "vworld_geocode", lambda c, a: ({"lon": LON, "lat": LAT}, src))
    monkeypatch.setattr(apis, "land_characteristics", lambda c, p: ({"jibun": "1", "area_m2": 3000.0, "land_category": "대", "zoning": "제3종일반주거지역", "land_use": "업무용", "official_price": 1e7}, src))
    monkeypatch.setattr(apis, "land_use_plan", lambda c, p: ([{"name": "제3종일반주거지역", "relation": "포함"}], src))
    monkeypatch.setattr(orchestrator, "_building_titles", lambda c, p, st: ([{"name": "가", "use": "업무시설", "tot_area": 5000.0, "far_area": 4000.0, "floors_above": 5, "floors_below": 1, "approved": "2001"}], src))
    pt = lambda x, y: (LON + x / KX, LAT + y / KY)  # noqa: E731
    shape = {"source_id": "S", "area_m2": 3000, "rings": [[pt(0, 0), pt(60, 0), pt(60, 0), pt(60, 50), pt(0, 50), pt(0, 0)]], "open": []}
    monkeypatch.setattr(site_shape, "collect", lambda d, c, *a: d.meta.update(site_shape=shape))
    r = mcp_server.massing_site("서울특별시 강남구 가상동 1")
    assert asked == []
    assert r["area_m2"] == 3000 and r["bcr_pct"] == 50 and r["far_pct"] == 250 and r["land_price"] == 1e7 and r["existing"][0]["far_area"] == 4000
    assert len(r["poly"]) == len(r["edges"]) == 4                                    # 겹친 꼭짓점은 빠진다
