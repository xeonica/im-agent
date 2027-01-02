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
      inside: wings(o).every(([, g]) => o.region === "on" ? M.onBase(M.corners(g.w), o.base) : M.fits(M.corners(g.w), S.site.poly, S.clear)),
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
    bad = node("""const out = []; for (const use of ["officetel","housing","office","datacenter","hotel"]) { const u = M.USES[use], t = { use, unitArea: u.unit, combo: 4, forms: ["bar","ell","tower","box","u"] };
      for (const s of M.shapes(t, { siteArea: 16000, maxFoot: 11200 })) for (const w0 of s.wings) for (const a of [0, 2, 3.5]) { const w = Object.assign({ x: 0, y: 0, a }, w0), p = M.floorPlan(w, t), rs = [...p.units, ...p.cores, ...p.halls]; let A = 0;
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
    assert 'x.isInstancedMesh) x.dispatchEvent({ type: "dispose" })' in page[page.index("const wipe"):page.index("G.clear()")]
    assert "wipe(G);" in page[page.index("function draw3d"):] and "wipe(gl.g)" in page[page.index("function empty"):] and page.count(".clear()") == 1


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
      console.log(JSON.stringify({ f, sale: (o.excl / 3.305785 * 4000 / 1e4 + o.base.far / 3.305785 * 3000 / 1e4) / 1.05, be: at(f.be).profit, land0: M.feas(S, o, { land: f.landMax, other: 20, by }).profit, blank: M.feas(S, o, { land: 500 }), noLand: M.feas(S, o, { by }).cost }))""")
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
    ("datacenter", dict(capacity_mw=25, price_per_mw=150)), ("senior", dict(senior_units=400, unit_excl_py=14, deposit_ppy=4000, move_in_pct=95, mgmt_fee_month=200, meal_fee_month=80,
                    labor_pct=40, food_cost_pct=70, other_opex_pct=15, exit_cap_pct=5))])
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
    r = node("""const s = spec("housing"); Object.assign(s.law, { zone: "seoul-ind", planFar: 250, planFloors: 6, window: 0 }); s.tower.gapK = 0.5; const a = M.searchAll(s, 1200), S = a.S, o = a.options.find(q => q.farPct > 250) || a.options[0], c = M.checks(S, o).find(c => c.name === "계획 변경 필요");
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


# ── 업무 흐름: 매트릭스 → 1차안 → 사업수지 → 2차안·대조(web/massing_flow.js) ──
FLOW = ENGINE.with_name("massing_flow.js")
MATRIX = ENGINE.with_name("site_matrix.json")


def flow(js, *args):
    out = subprocess.run(["node", "-e", "const F = require(process.argv[1]), M = require(process.argv[2]), fs = require('fs'); const buf = p => { const b = fs.readFileSync(p); return b.buffer.slice(b.byteOffset, b.byteOffset + b.length); };\n(async () => {" + js + "})()",
                          str(FLOW), str(ENGINE), *map(str, args)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@needs_node
def test_matrix_is_three_state_and_incentives_never_cap():
    m = {"items": [
        {"id": "law", "kind": "law", "name_ko": "법", "when": [{"input": "zones", "op": "contains", "value": "준공업"}], "effect": {"far_max_pct": 250}, "auto": "yes"},
        {"id": "inc", "kind": "incentive", "name_ko": "완화", "when": [{"input": "station_dist_m", "op": "<=", "value": 250}], "effect": {"far_max_pct": 100}, "auto": "yes"},
        {"id": "blank", "kind": "law", "name_ko": "모름", "when": [{"input": "road_max_m", "op": ">=", "value": 20}], "effect": {"far_max_pct": 50}, "auto": "yes"},
        {"id": "human", "kind": "law", "name_ko": "사람", "when": [], "effect": {"far_max_pct": 60}, "auto": "no"},
        {"id": "either", "kind": "plan", "name_ko": "둘 중", "when": [], "any_of": [[{"input": "station_dist_m", "op": ">", "value": 900}], [{"input": "zones", "op": "contains", "value": "준공업"}]], "auto": "yes"},
        {"id": "strange", "kind": "law", "name_ko": "모르는 연산", "when": [{"input": "zones", "op": "~", "value": "x"}], "effect": {"far_max_pct": 10}, "auto": "yes"},
        {"id": "other", "kind": "law", "name_ko": "다른 자산", "assets": ["hotel"], "when": [], "auto": "yes"}]}
    r = flow(f"""const f = {{ zones: ["준공업지역"], station_dist_m: 100 }}, m = {json.dumps(m)}, r = F.judge(m, ["office"], f);
    console.log(JSON.stringify({{ st: Object.fromEntries(r.map(i => [i.id, i.status])), caps: F.caps(r), no: F.judge(m, ["office"], {{ ...f, "ok:human": true, zones: ["상업지역"] }}).map(i => [i.id, i.status]) }}))""")
    assert r["st"] == {"law": "yes", "inc": "yes", "blank": "ask", "human": "ask", "either": "yes", "strange": "ask"}
    assert r["caps"]["far"] == 250
    held = flow("""const m = { inputs: [{ key: "give", auto: "no" }], items: [{ id: "a", kind: "law", when: [{ input: "give", op: "!=", value: true }], effect: { far_max_pct: 250 }, auto: "partial" }] };
    console.log(JSON.stringify([{}, { give: true }, { give: false }].map(f => F.caps(F.judge(m, ["office"], f)).far || 0)))""")
    assert held == [250, 0, 250]      # 답하기 전에는 낮은 쪽
    assert dict(r["no"])["law"] == "no" and dict(r["no"])["human"] == "yes"


def test_matrix_file_is_well_formed():
    m = json.loads(MATRIX.read_text(encoding="utf-8"))
    keys = {i["key"] for i in m["inputs"]}
    ids = [i["id"] for i in m["items"]]
    assert len(ids) == len(set(ids))
    ops = {"==", "!=", "in", "not_in", ">=", ">", "<=", "<", "between", "contains", "not_contains"}
    for i in m["items"]:
        assert i["kind"] in {"law", "plan", "permit", "review", "incentive"} and i["name_ko"] and i["source"]["title"], i["id"]
        assert set(i["assets"]) <= {"housing", "officetel", "office", "datacenter", "senior", "retail", "hotel", "extension"}, i["id"]
        for c in i["when"] + [c for g in i.get("any_of") or [] for c in g]:
            assert c["op"] in ops and c["input"] in keys, (i["id"], c)


@needs_node
def test_reads_feasibility_workbook(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    a = wb.active
    a.title = "개요"
    for row in (["구분", "㎡", "평"], ["1. 대지 면적", 6000, 1815], ["지상 연면적", 15000, 4537.5], ["용적률", 2.5], ["세대수", "", 200]):
        a.append(row)
    b = wb.create_sheet("수지")
    for row in (["(단위: 백만원)"], ["토지비", 80000], ["평당 공사비", 900], ["공사비(만원/평)", 900], ["공사비", "도급", 90000], ["총사업비", 210000]):
        b.append(row)
    c = wb.create_sheet("메모")
    c.append(["매출액", 5000])
    wb.save(tmp_path / "a.xlsx")
    r = flow("console.log(JSON.stringify(F.extract(await F.readXlsx(buf(process.argv[3])))))", tmp_path / "a.xlsx")
    assert {k: r[k]["value"] for k in ("site", "gfaAbove", "far", "units", "land", "build", "cost")} == {
        "site": 6000, "gfaAbove": 15000, "far": 250, "units": 200, "land": 800, "build": 900, "cost": 2100}
    assert r["revenue"]["value"] is None and not r["revenue"]["sure"]       # 단위를 모르면 지어내지 않는다


@needs_node
def test_reads_program_workbook(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    a = wb.active
    a.title = "Values"
    for row in (["path", "value", "unit"], ["cost.land", 700, "억원"], ["cost.construction", 850, "억원"], ["revenue.total", 2100, "억원"]):
        a.append(row)
    i = wb.create_sheet("Assumptions")
    for row in (["입력", "설명", "값"], ["site_area_m2", "", 5000], ["far_pct", "", 300], ["units_small", "", 120], ["comm_area_py", "", 100]):
        i.append(row)
    t = wb.create_sheet("Tables")
    t.append(["공사비", 33, "억원"])
    wb.save(tmp_path / "m.xlsx")
    r = flow("console.log(JSON.stringify(F.extract(await F.readXlsx(buf(process.argv[3])))))", tmp_path / "m.xlsx")
    assert (r["land"]["value"], r["build"]["value"], r["revenue"]["value"], r["far"]["value"], r["units"]["value"]) == (700, 850, 2100, 300, 120)
    assert r["retail"]["value"] == pytest.approx(330.5785)


@needs_node
def test_compare_flags_what_the_site_cannot_hold():
    r = flow("""const a = { site: 5000, gfaAbove: 12400, far: 248, units: 200, cars: 150, build: 400 }, b = { site: 5000, gfaAbove: 15000, far: 300, units: 201, cars: 120, build: 410 };
    console.log(JSON.stringify({ r: Object.fromEntries(F.compare(a, b, { far: 250, bcr: 60 }).map(x => [x.key, x.level])), self: F.selfCheck({ site: 5000, far: 300, gfaAbove: 12000, revenue: 100, cost: 80, profit: 40 }).length }))""")
    assert r["r"] == {"site": "ok", "gfaAbove": "bad", "far": "bad", "units": "ok", "cars": "bad", "build": "ok"}
    assert r["self"] == 2


@needs_node
def test_second_draft_follows_feasibility_but_not_past_the_law():
    r = flow("""const sp = { site: { poly: [[-45,-35],[45,-35],[45,35],[-45,35]], edges: [{road:12,setback:3},{setback:2},{setback:2},{setback:2}] }, law: { bcr: 60, far: 250, height: 0, daylight: false, window: 0, lat: 37.5 }, mode: "new",
      podium: { use: "retail", floors: 2, fh: 4.5, cover: 60 }, existing: {}, tower: { use: "officetel", maxCount: 3 }, priority: "balance" };
    const d = F.develop(sp, { gfaAbove: 20000, floors: 18, retail: 2500, units: 150 }, { site: 6300 }), o = M.searchAll(d.spec, 300).options;
    console.log(JSON.stringify({ far: d.spec.law.far, held: d.held.length, pod: d.spec.podium.floors, src: sp.podium.floors, best: o[0] && { far: o[0].farPct, floors: o[0].floors, retail: o[0].base && o[0].base.far } }))""")
    assert r["far"] == 250 and r["held"] == 1 and r["pod"] == 1 and r["src"] == 2
    assert r["best"]["far"] <= 250.01 and r["best"]["floors"] <= 18 and r["best"]["retail"] == pytest.approx(2500, rel=0.03)


def test_massing_page_inlines_flow_and_matrix():
    from starlette.testclient import TestClient
    page = TestClient(mcp_server.server.streamable_http_app()).get("/massing").text
    assert "/*SITE*/" not in page and "root.MassingSite = api" in page and "/*FLOW*/" not in page and "/*MATRIX*/" not in page and "root.MassingFlow = api" in page


@needs_node
def test_incentive_far_and_reasons():
    r = flow("""const z = ["제3종일반주거지역"], up = { effect: { far_max_pct: null, far_options: [{ from: "제3종일반주거지역", to: "준주거지역", far_max_pct: 400, give_pct_of_site: 19 }, { from: "준주거지역", to: "근린상업지역", far_max_pct: 600 }] } };
    const m = { inputs: [{ key: "site_area_m2", label_ko: "대지면적", unit: "㎡" }], items: [{ id: "a", kind: "incentive", assets: [], when: [{ input: "site_area_m2", op: "<=", value: 10000 }], auto: "yes" }] };
    console.log(JSON.stringify([F.incentiveSteps(up, z, 250).map(o => o.far), F.incentiveSteps({ effect: { far_add_pct: 20 } }, z, 250)[0].far, F.incentiveSteps({ effect: { far_max_pct: null } }, z, 250).length, F.judge(m, ["office"], { site_area_m2: 12000 })[0].failed[0]]))""")
    assert r == [[400], 300, 0, "대지면적 10,000㎡ 이하이어야 하는데 12,000㎡"]


@needs_node
def test_parking_rate_can_be_set_for_other_regions():
    """서울 밖: 주 용도의 '㎡당 1대'를 넣으면 그 값으로 센다."""
    r = node("""const run = p => { const s = spec(use); s.parkM2 = p; const g = M.search(s, 60); let q = g.next(); while (!q.done) q = g.next(); const o = q.value.options[0]; return [o.towerGfa, o.cars]; };
console.log(JSON.stringify([run({}), run({ datacenter: 200 })]));""", "datacenter")
    assert [math.ceil(r[0][0] / 400 - 1e-9), math.ceil(r[1][0] / 200 - 1e-9)] == [r[0][1], r[1][1]]


def test_plan_names_skip_touching_and_map_school_zone():
    rows = [{"name": "일반산업단지", "relation": "포함"}, {"name": "학교", "relation": "접함"}, {"name": "상대보호구역", "relation": "저촉"}, {"name": None}]
    assert mcp_server._plan_names(rows) == ["교육환경보호구역", "상대보호구역", "일반산업단지"]


def test_page_supports_site_preset_and_history():
    """부지 전용 화면: 제목·확인된 기준·검토 이력을 미리 넣을 수 있고, 새 주소를 찾으면 비운다."""
    html = (ENGINE.parent / "massing.html").read_text(encoding="utf-8")
    assert "logBox()" in html and 'known("plan"' in html and "st.found = st.log = st.est = null" in html


@needs_node
def test_datacenter_power_cap_and_case_cost():
    """전력 한도가 있으면 매출은 그 MW 까지만. MW당 총사업비 사례에 토지비와 금융비를 다시 더하지 않는다."""
    r = node("""const s = spec(use), g = M.search(s, 60); let q = g.next(); while (!q.done) q = g.next(); const o = q.value.options[0], S = q.value.S;
const run = by => M.feas(S, o, { land: 100, by: { datacenter: by } }), a = run({ price: 100 }), b = run({ price: 100, capMw: 10 }), c = run({ price: 100, capMw: 10, costMw: 80, months: 36 }), z = M.feas(S, o, { land: c.landMax, landRef: 100, by: { datacenter: { price: 100, capMw: 10, costMw: 80, months: 36 } } });
console.log(JSON.stringify([a.rev[0].qty, M.grossOf(o) * M.ECON.datacenter.kw / 1000, b.rev[0].qty, c.cost, c.equip, z.profit, M.feas(S, o, { land: 200, landRef: 100, by: { datacenter: { price: 100, capMw: 10, costMw: 80, months: 36 } } }).cost]));""", "datacenter")
    assert r[0] == pytest.approx(r[1]) and r[2] == 10 and (r[4] == 0 or r[3] == pytest.approx(800)) and r[6] > r[3] + 100 and r[5] == pytest.approx(0, abs=1e-6)


@needs_node
def test_large_single_building_and_variety():
    """대지에 맞춘 큰 한 동이 나오고, 동수와 형식이 섞이며, 계단까지 거리가 한도 안이다."""
    r = node("""const s = spec(use, { poly: [[-65,-60],[65,-60],[65,60],[-65,60]] }); s.law.bcr = 70; s.law.far = 350; s.tower.maxFloors = 12; const q = M.searchAll(s, 300);
console.log(JSON.stringify(q.options.map(o => [o.count, o.form, Math.max(...o.towers.map(t => t.gfa / t.floors)), o.farPct, o.bcrPct, M.checks(q.S, o, {}).some(c => c.name === "계단까지 보행거리" && c.level === "bad")])));""", "datacenter")
    assert {x[0] for x in r} >= {1, 2, 3} and len({x[1] for x in r}) >= 4
    big = [x for x in r if x[0] == 1 and x[1] == "box"]
    assert big and max(x[2] for x in big) > 5000 and max(x[3] for x in big) > 330
    assert all(x[3] <= 350.1 and x[4] <= 70.1 for x in r) and not any(x[5] for x in big)


@needs_node
def test_small_office_site_has_options():
    assert node("""const s = spec(use, { poly: [[-15,-12],[15,-12],[15,12],[-15,12]] }); console.log(M.searchAll(s, 200).options.length);""", "office") > 0


@needs_node
@pytest.mark.parametrize("use", ["officetel", "hotel", "senior", "housing", "office", "datacenter"])
def test_columns_fit_the_plan(use):
    """기둥은 외벽 안, 코어·복도 밖에 있고 위층 기둥은 아래층 기둥 위에 선다. 공동주택은 내력벽만."""
    r = node("""const r = M.searchAll(spec(use, { podium: use === "officetel" ? 2 : 0 }), 200), S = r.S;
    console.log(JSON.stringify(r.options.slice(0, 8).map(o => ({ n: wings(o).map(([, g]) => g.st.cols.length), walls: wings(o).map(([, g]) => g.st.walls.length),
      ok: wings(o).every(([, g]) => { return g.st.cols.every(c => { const e = c.sx / 2 - 1e-6, f = c.sy / 2 - 1e-6; return Math.abs(c.u) + e <= g.w.L / 2 && Math.abs(c.v) + f <= g.w.D / 2 && ![...g.plan.cores, ...(M.USES[use].plan === "corridor" ? g.plan.halls.filter(q => !q.store) : [])].some(q => c.u + e > q.u0 + 1e-3 && c.u - e < q.u1 - 1e-3 && c.v + f > q.v0 + 1e-3 && c.v - f < q.v1 - 1e-3); }); }),
      span: Math.max(0, ...wings(o).flatMap(([, g]) => [g.st.us, g.st.vs].flatMap(a => { const s = [...a].sort((x, y) => x - y); return s.slice(1).map((x, i) => x - s[i]); }))),
      stacked: o.towers.every(t => { const low = t.groups.filter(g => g.f0 === 0).flatMap(g => g.st.cols.map(c => M.at(g.w, c.u, c.v))); return t.groups.every(g => g.st.cols.every(c => { const p = M.at(g.w, c.u, c.v); return low.some(q => Math.hypot(p[0] - q[0], p[1] - q[1]) < 1e-3); })); }),
      api: M.columnsAt(S, o, (o.region === "on" && o.base ? o.base.floors : 0) + 1).columns.length, b1: M.columnsAt(S, o, "B1").columns.length, dxf: M.dxf(S, o).includes("COLUMN") }))))""", use)
    assert r
    for o in r:
        assert o["ok"] and o["stacked"] and o["span"] <= 12 and o["b1"] and o["dxf"]
        assert (all(o["walls"]) and not o["api"]) if use == "housing" else (all(o["n"]) and o["api"])


@needs_node
def test_stalls_clear_of_columns_and_existing_columns_not_invented():
    r = node("""const r = M.searchAll(spec("office"), 200), o = r.options[0], cols = M.columnsAt(r.S, o, "B1").columns;
    const e = M.searchAll(spec("office", { mode: "extend" }), 200), x = e.options.find(q => q.base && q.region === "on") || e.options[0];
    console.log(JSON.stringify({ hit: o.stallPolys.filter(s => cols.some(c => M.polyDist(s, M.colBox({ x: c.x, y: c.y, a: c.angle, L: 1, D: 1 }, 0, 0, c.size)) === 0)).length, n: o.stallPolys.length, old: M.columnsAt(e.S, x, 1).columns.length, on: x.region }))""")
    assert r["n"] and r["hit"] == 0
    assert r["on"] != "on" or r["old"] == 0


@needs_node
@pytest.mark.parametrize("use", ["officetel", "hotel", "senior", "housing", "office", "datacenter"])
def test_drawn_parking_meets_the_legal_count(use):
    """그린 칸 × 지하 층수가 법정 대수 이상이고, 칸은 기둥·코어·차로·경사로와 겹치지 않는다. 못 채운 안은 parkShort."""
    r = node("""const r = M.searchAll(spec(use, { podium: use === "hotel" ? 2 : 0 }), 300), S = r.S;
    console.log(JSON.stringify(r.options.map(o => { const q = o.park, C = M.columnsAt(S, o, "B1"), cols = [...C.columns.map(c => M.colRect({ x: c.x, y: c.y, a: c.angle, L: 1, D: 1 }, { u: 0, v: 0, sx: c.sx || c.size, sy: c.sy || c.size })), ...C.walls], on = p => o.stallPolys.some(s => M.polyDist(s, p) === 0), mid = l => o.stallPolys.some(s => M.inside(M.centroid(s), l));
      return { short: o.parkShort, has: !!q, n: o.stalls * o.bFloors, need: o.cars, col: cols.some(on), core: o.bCores.some(on), lane: q ? q.lanes.some(mid) : false, ramp: !!(q && q.ramp && mid(q.ramp)), inLane: q && use !== "housing" ? cols.filter(c => q.lanes.some(l => M.inside(M.centroid(c), l))).length : 0, clash: q ? q.clash : 0, way: q && (q.ramp || q.liftPolys || []).length }; })))""", use)
    assert r and any(not o["short"] for o in r)
    for o in r:
        assert o["short"] != o["has"]
        if o["has"]:
            assert o["n"] >= o["need"] and o["way"] and not (o["col"] or o["core"] or o["lane"] or o["ramp"])
            assert o["inLane"] <= o["clash"]  # 차로에 남은 기둥은 빠짐없이 알린다


@needs_node
@pytest.mark.parametrize("use", ["officetel", "hotel", "senior", "housing"])
def test_plan_detail_lines_up(use):
    """모든 방에 복도나 홀로 나가는 문이 있고, 기둥은 방 경계 벽에 걸치며 문을 막지 않는다. 구획 면적의 합은 바닥과 같다."""
    r = node("""const r = M.searchAll(spec(use, { daylight: true }), 300), hit = (c, q) => Math.abs(c.u - (q.u0 + q.u1) / 2) < (c.sx + q.u1 - q.u0) / 2 - 0.02 && Math.abs(c.v - (q.v0 + q.v1) / 2) < (c.sy + q.v1 - q.v0) / 2 - 0.02;
    console.log(JSON.stringify(r.options.slice(0, 10).flatMap(o => wings(o).map(([, g]) => { const D = M.detail(g), P = g.plan, sum = [...P.units, ...P.cores, ...P.halls].reduce((s, q) => s + (q.u1 - q.u0) * (q.v1 - q.v0), 0);
      return { noDoor: D.noDoor || 0, doors: D.opens.filter(q => q.t === "door" && !q.in && g.st.cols.some(c => hit(c, q.r))).length, area: Math.abs(sum - g.w.L * g.w.D), ev: D.evs.length, stair: D.stairs.length, tail: !!g.w.tail,
        off: g.st.cols.filter(c => !P.units.some(q => [q.u0, q.u1].some(u => Math.abs(u - c.u) <= c.sx / 2 + 0.02) || [q.v0, q.v1].some(v => Math.abs(v - c.v) <= c.sy / 2 + 0.02))).length }; }))))""", use)
    assert r
    for g in r:
        assert g["noDoor"] == 0 and g["doors"] == 0 and g["off"] == 0 and g["area"] < 1.2
        assert g["tail"] or (g["ev"] and g["stair"])


# ── 자산 섞기와 주소로 시작하기(web/massing_site.js) ──
SITE = ENGINE.with_name("massing_site.js")


def site_js(js):
    out = subprocess.run(["node", "-e", "const X = require(process.argv[1]);\n" + js, str(SITE)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@needs_node
@pytest.mark.parametrize("mix", ['[{ use: "office", floors: 4 }]', '[{ use: "office", pct: 30 }]'])
def test_mixed_tower_and_podium_add_up(mix):
    r = node(f"""const s = spec("hotel"); s.podium = {{ fh: 4.5, mix: [{{ use: "retail", floors: 1 }}, {{ use: "community", floors: 1 }}] }}; s.tower.mix = {mix};
    const r = M.searchAll(s, 200); console.log(JSON.stringify(r.options.slice(0, 6).map(o => ({{ far: o.far, sum: o.mix.reduce((a, q) => a + q.gfa, 0), cars: o.cars, carsum: o.mix.reduce((a, q) => a + q.cars, 0), uses: o.mix.map(q => q.use), floors: o.mix[1].floors, share: o.mix[1].gfa / (o.mix[0].gfa + o.mix[1].gfa),
      top: o.towers.every(t => t.groups.every(g => g.use === "office" ? g.f0 === 0 && Math.abs(g.fh - 4.2) < 1e-9 : g.f0 > 0 && Math.abs(g.fh - 3.5) < 1e-9)), stack: o.towers.every(t => Math.abs(t.z - t.z0 - t.groups.filter((g, i, a) => a.findIndex(k => k.f0 === g.f0) === i).reduce((a, g) => a + g.n * g.fh, 0)) < 1e-6),
      rev: M.feas(r.S, o, {{ land: 100, by: {{ hotel: {{ price: 10 }}, retail: {{ price: 3000 }} }} }}).rev.map(q => [q.use, q.amount]), dxf: M.dxf(r.S, o).length }}))))""")
    assert r
    for o in r:
        assert o["sum"] == pytest.approx(o["far"]) and o["cars"] == math.ceil(o["carsum"] - 1e-9)
        assert o["uses"] == ["hotel", "office", "retail", "community"] and o["top"] and o["stack"] and o["dxf"]
        assert [q[0] for q in o["rev"]] == ["hotel", "office", "retail"] and all(q[1] > 0 for q in o["rev"])
        assert o["floors"] == 4 if "floors" in mix else 0.15 < o["share"] < 0.45


@needs_node
def test_mixed_zone_rule_and_small_site():
    r = node("""const small = u => M.searchAll(Object.assign(spec(u), { site: { poly: [[0,0],[33,0],[33,33],[0,33]], edges: [] } }), 150).options.length;
    console.log(JSON.stringify({ home: M.zoneRules("seoul-ind", ["office", "officetel"]).farMax, ban: M.zoneRules("seoul-ind", ["office", "hotel"]).ban, ok: M.zoneRules("seoul-ind", ["office"]), small: ["officetel", "hotel", "senior", "office"].map(small) }))""")
    assert r["home"] == 250 and r["ban"] == "hotel" and not r["ok"]["ban"] and not r["ok"]["farMax"] and all(r["small"])


@needs_node
def test_asset_codes():
    r = site_js("""const a = X.parse("hotel+retail:2+office:4"); console.log(JSON.stringify({ a, back: X.format(a), old: X.format(X.parse("officetel+retail")), no: X.parse("housing+hotel:3").subs, dc: X.parse("datacenter+office:2").subs[0].at, junk: X.parse("<b>+x").main,
      uses: X.uses(a, [{ use: "hotel", at: "tower", gfa: 750 }, { use: "office", at: "tower", gfa: 250 }]) }))""")
    assert [q["at"] for q in r["a"]["subs"]] == ["podium", "tower"] and r["back"] == "hotel+retail:2+office:4" and r["old"] == "officetel+retail:2"
    assert r["no"] == [] and r["dc"] == "podium" and r["junk"] == "officetel"
    assert r["uses"] == [{"asset": "hotel", "main": True}, {"asset": "retail", "floors": 2}, {"asset": "office", "floors": 4, "share_pct": 25}]


LOOKUP = """const P = (addr, zone, extra) => ({ site: { "site.jibun_address": { value: addr }, "site.pnu": { value: "1" }, "site.lat": { value: 36 } }, location: { "location.nearest_station": { value: "가상역" }, "location.nearest_station_m": { value: 300 } },
  tables: { parcels: { rows: [{ area: 600, zoning: zone, price: 1000000 }, { area: 400, zoning: zone, price: 2000000 }] }, land_use_plan: { rows: [{ name: "지구단위계획구역", relation: "포함" }, { name: "대로1류(폭 35m~40m)", relation: "접함" }, { name: "상대보호구역", relation: "포함" }] },
    existing_buildings: { rows: [{ tot_area: 100, floors: "2/B0", approved: "19990101" }, { tot_area: 900, floors: "5/B1", approved: "20050101" }] }, nearby_plans: { rows: [{ name: "가상 지구단위계획구역", kind: "지구단위계획", where: "대상지 포함", dist: 0 }] } } });"""


@needs_node
def test_lookup_to_site():
    r = site_js(LOOKUP + """const f = X.fromLookup(P("경기 가상시 나구 다동 1-2", "제2종일반주거지역"), ""), s = X.fromLookup(P("서울 가구 나동 1", "준공업지역"), "");
    console.log(JSON.stringify({ f, s, none: X.fromLookup({ site: {} }, "x"), t: [X.topicsOf(f), X.topicsOf(s)], q: X.ask("plan", f, X.parse("office"), "2026-12-29") }))""")
    f, s = r["f"], r["s"]
    assert f["area_m2"] == 1000 and f["land_price"] == 1400000 and (f["far_pct"], f["bcr_pct"]) == (250, 60) and f["region"]["key"] == "경기도 가상시"
    assert f["facts"]["existing_floors"] == 5 and f["facts"]["existing_year"] == 2005 and f["facts"]["road_max_m"] == 35 and "교육환경보호구역" in f["plans"]
    assert s["zone_rule"] == "seoul-ind" and s["far_pct"] == 400 and r["none"] is None and r["t"] == [["rule", "plan", "relief", "market"], ["plan", "market"]]
    assert "가상 지구단위계획구역" in r["q"] and "1-2" not in r["q"] and "1000" not in r["q"]      # 지번과 면적은 검색으로 내보내지 않는다


@needs_node
def test_zone_limits_match_estimator():
    from imagent.estimate import estimator
    src = Path(estimator.__file__).read_text(encoding="utf-8")
    import ast
    tab = {n.targets[0].id: dict(ast.literal_eval(n.value)) for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in ("FAR_LIMIT", "SEOUL_FAR", "SEOUL_BCR", "LAW_BCR")}
    for z, v in tab["FAR_LIMIT"].items():
        r = site_js(f'console.log(JSON.stringify([X.limits(["{z}지역"], false), X.limits(["{z}지역"], true)]))')
        g = "녹지" if "녹지" in z else z
        assert (r[0]["far"], r[0]["bcr"], r[1]["far"], r[1]["bcr"]) == (v, tab["LAW_BCR"][g], tab["SEOUL_FAR"][z], tab["SEOUL_BCR"][g]), z


@needs_node
def test_web_answers_are_checked_before_use():
    r = site_js(LOOKUP + """const F = require(process.argv[1].replace("massing_site", "massing_flow")), d = X.fromLookup(P("경기 가상시 다동 1", "제2종일반주거지역"), ""), T = "2026-12-29", u = "https://www.law.go.kr/a";
    const rule = X.read("rule", { items: [{ kind: "ordinance", name: "용적률", applies: "yes", far_max_pct: 220, bcr_max_pct: 60, source_url: u }, { kind: "ordinance", name: "너무 큼", applies: "yes", far_max_pct: 900, source_url: u }, { kind: "ordinance", name: "근거 없음", applies: "yes", far_max_pct: 100 }, { kind: "ordinance", name: "이상한 주소", applies: "yes", far_max_pct: 90, source_url: "javascript:alert(1)" }, { kind: "parking", name: "주차", applies: "yes", parking_m2_per_car: 150, source_url: u }, { kind: "building", name: "조경", applies: "yes", green_pct: 15, source_url: u }], missing: ["x"] }, d, T);
    const plan = X.read("plan", { items: [{ name: "낮은 한도", applies: "ask", far_max_pct: 180, source_url: u }, { name: "높은 한도", applies: "yes", far_max_pct: 400, source_url: u }, { name: "해당 없음", applies: "no", far_max_pct: 50, source_url: u }] }, d, T);
    const J = f => F.judge({ inputs: [], items: [...rule.items, ...plan.items] }, ["office"], f || {});
    console.log(JSON.stringify({ rule, kinds: plan.items.map(i => i.kind), st: J().map(i => i.status), cap: F.caps(J()).far, cap2: F.caps(J({ ["ok:" + plan.items[0].id]: true })).far, bad: X.read("plan", "글", d, T).items.length }))""")
    assert [i["effect"].get("far_max_pct") for i in r["rule"]["items"]] == [220, None] and r["rule"]["dropped"] == 3 and r["rule"]["set"] == {"green": 15, "parkM2": 150}
    assert r["kinds"] == ["plan", "incentive", "plan"] and r["st"] == ["yes", "yes", "ask", "yes", "no"]
    assert r["cap"] == 220 and r["cap2"] == 180 and r["bad"] == 0      # 확인 필요는 '해당함'을 누른 뒤에만, 조례보다 높은 계획 한도는 1차안에 넣지 않는다


# ── 필지 여러 개, 부지 모양, 시세 ──
@needs_node
def test_addresses_and_merge_parcels():
    r = site_js(LOOKUP + """const A = X.fromLookup(P("서울 가구 나동 1-1", "일반상업지역"), ""), B = X.fromLookup(P("서울 가구 나동 1-2", "제3종일반주거지역"), "");
    const m = X.merge([A, B], []), w = z => X.weigh(z, true); console.log(JSON.stringify({ a: X.addresses("서울 가구 나동 1-1, 1-2\\n다동 3\\n부산 라구 마동 4"), m, one: X.merge([A], []), w: w([{ area_m2: 100, zone: "일반상업지역", others: ["제3종일반주거지역"], share: 40 }]), none: w([{ area_m2: 100, zone: "일반상업지역", others: ["제3종일반주거지역"], share: null }]) }))""")
    assert r["a"] == ["서울 가구 나동 1-1", "서울 가구 나동 1-2", "서울 가구 다동 3", "부산 라구 마동 4"]
    m = r["m"]
    assert m["area_m2"] == 2000 and m["far_pct"] == 525 and m["bcr_pct"] == 55 and m["address"].endswith("외 1필지") and m["poly"] is None and len(m["existing"]) == 1   # 800%와 250%, 60%와 50%의 면적 가중 평균
    assert r["one"]["address"] == "서울 가구 나동 1-1" and r["one"]["far_pct"] == 800 and r["w"] == {"far": 470, "bcr": 54} and r["none"]["far"] == 800


@needs_node
def test_merge_outlines_and_trace():
    r = site_js("""const o = [127, 37.5], k = 111320 * Math.cos(37.5 * Math.PI / 180), at = x => [127 + x / k, 37.5], a = { poly: [[0,0],[20,0],[20,30],[0,30]], edges: [{ road: 12 }, {}, {}, {}], origin: o }, b = x => ({ poly: [[0,0],[15,0],[15,20],[0,20]], edges: [{ road: 12 }, { road: 6 }, {}, {}], origin: at(x) });
    const area = p => p.reduce((s, q, i) => s + q[0] * p[(i + 1) % p.length][1] - p[(i + 1) % p.length][0] * q[1], 0) / 2, ok = X.mergeShape([a, b(20.2)]);
    console.log(JSON.stringify({ ok, area: area(ok.poly), gap: X.mergeShape([a, b(26)]), miss: X.mergeShape([a, null]), tr: X.fromTrace([[0,0],[100,0],[100,50],[0,50]], 1250), cross: [X.crossed([[0,0],[1,1],[1,0],[0,1]]), X.crossed([[0,0],[1,0],[1,1],[0,1]])] }))""")
    assert len(r["ok"]["poly"]) == 6 and r["area"] == pytest.approx(900, rel=0.01) and sorted(e.get("road") or 0 for e in r["ok"]["edges"]) == [0, 0, 0, 0, 6, 12]
    assert r["gap"]["apart"] and "poly" not in r["gap"] and "poly" not in r["miss"]
    assert r["tr"] == [[-25, 12.5], [25, 12.5], [25, -12.5], [-25, -12.5]] and r["cross"] == [True, False]


@needs_node
def test_market_answers_are_checked():
    r = site_js("""const a = X.parse("office+retail:1"), u = "https://example.com/a"; console.log(JSON.stringify(X.readMarket({ land: [{ name: "가", unit_price: 5000, source_url: u }, { name: "나", unit_price: 5 , source_url: u }, { name: "다", unit_price: 6000 }],
      prices: [{ use: "office", unit_price: 9, source_url: u }, { use: "office", unit_price: 90000, source_url: u }, { use: "hotel", unit_price: 10, source_url: u }], missing: [] }, a, "2026-12-29")))""")
    assert [x["value"] for x in r["land"]] == [5000] and list(r["prices"]) == ["office"] and [x["value"] for x in r["prices"]["office"]] == [9] and r["dropped"] == 4 and r["n"] == 2


@needs_node
def test_small_lot_gives_many_layouts():
    r = node("""const box = a => { const s = Math.sqrt(a) / 2; return { site: { poly: [[-s,-s],[s,-s],[s,s],[-s,s]], edges: [{ road: 20, setback: 1 }, { setback: 1 }, { setback: 1 }, { setback: 1 }] } }; };
    const go = a => { const s = Object.assign(spec("hotel"), box(a)); s.law = { bcr: 60, far: 800, height: 0, window: 0, lat: 37.5 }; s.podium = { use: "retail", floors: 2, fh: 4.5 }; const r = M.searchAll(s, 500); return { S: r.S.basement.area, o: r.options.map(o => ({ n: o.count, form: o.form, cars: o.cars, short: o.parkShort, stalls: o.stalls, b: o.bFloors, mech: o.mech, kind: o.park && o.park.kind, area: o.bArea, far: o.farPct, one: o.towers.every(t => t.groups.every(g => !g.w.single || g.plan.units.every(q => q.v0 * g.plan.back < 6.6))) })) }; }; console.log(JSON.stringify([go(700), go(2000)]))""")
    small, mid = r
    assert len(small["o"]) >= 3 and len(mid["o"]) >= 8 and {1, 2} <= {o["n"] for o in mid["o"]} and {"bar", "tower", "slab"} <= {o["form"] for o in mid["o"]}
    for q in r:
        for o in q["o"]:
            assert o["far"] <= 800.1 and (o["short"] or o["b"] * o["stalls"] >= o["cars"]) and o["area"] == pytest.approx(o["b"] * (47.52 * o["stalls"] / 4 if o["kind"] == "shaft" else q["S"])) and o["one"]
            assert o["mech"] or o["short"] or o["b"] <= 6
        assert not q["o"][0]["short"]  # 법정 대수를 그려 낸 안이 앞에 온다


@needs_node
def test_small_or_blocked_site_says_why():
    """배치가 하나도 없으면 무엇이 막는지 말한다."""
    r = node("""const sq = a => { const s = Math.sqrt(a) / 2; return [[-s,-s],[s,-s],[s,s],[-s,s]]; }, none = p => [M.searchAll(p, 40).options.length, M.whyNone(p, 40).key];
const a = spec("datacenter", { poly: sq(1200) }), b = spec("officetel", { poly: sq(3000) }); b.law.height = 2;
console.log(JSON.stringify([none(a), none(b)]));""")
    assert r[0] == [0, "대지"] and r[1] == [0, "높이 한도"]


@needs_node
def test_sun_line_never_leaves_slivers_or_needles():
    """일조로 깎인 층의 방은 2.7m 보다 좁지 않고, 동 높이는 짧은 변의 7배를 넘지 않는다."""
    r = node("""const p = spec("hotel", { poly: [[-32,-32],[32,-32],[32,32],[-32,32]] }); p.law.far = 250; p.law.daylight = true; p.tower.mix = [{ use: "office", floors: 4 }];
const o = M.searchAll(p, 150).options; console.log(JSON.stringify([o.length, Math.min(...o.flatMap(x => x.towers.flatMap(t => t.groups.filter(g => g.use === "hotel").flatMap(g => g.plan.units.flatMap(u => [u.u1 - u.u0, u.v1 - u.v0]))))), Math.max(...o.flatMap(x => x.towers.map(t => (t.z - t.z0) / Math.min(t.groups[0].w.L, t.groups[0].w.D))))]));""")
    assert r[0] > 0 and r[1] >= 2.7 and r[2] <= 7.01


@needs_node
def test_dxf_picks_the_line_that_matches_the_register():
    """도면틀이 더 커도 토지대장 면적과 맞는 선을 고르고, mm 도면을 m 로 읽는다."""
    r = node("""const lw = p => "0\\nLWPOLYLINE\\n70\\n1\\n" + p.map(q => `10\\n${q[0]}\\n20\\n${q[1]}\\n`).join(""), box = (x, w, h) => [[x,x],[x+w,x],[x+w,x+h],[x,x+h]];
const d = "0\\nSECTION\\n2\\nENTITIES\\n" + lw(box(-90000, 290000, 200000)) + lw(box(5000, 20000, 15000)) + lw(box(0, 50000, 30000)) + "0\\nENDSEC\\n0\\nEOF\\n";
console.log(JSON.stringify([M.area(M.readDxf(d, 1500)), M.area(M.readDxf(d))]));""")
    assert r[0] == pytest.approx(1500) and r[1] == pytest.approx(58000)


@needs_node
def test_seoul_commercial_housing_follows_annex_16():
    """서울 상업지역 주거복합: 주거 부분은 400%까지, 주거 아닌 용도 10% 이상, 공동주택만은 불가."""
    r = node("""const p = f => { const s = spec("housing", { poly: [[-40,-40],[40,-40],[40,40],[-40,40]], podium: f }); s.law = { bcr: 60, far: 800, height: 0, daylight: false, window: 0, lat: 37.5, zone: "seoul-com" }; return M.searchAll(s, 150); };
const a = p(2), lv = (S, o, n) => (M.checks(S, o).find(c => c.name === n) || {}).level, area = Math.abs(M.area(a.S.site.poly)), b = p(0);
console.log(JSON.stringify([Math.max(...a.options.map(o => o.towerGfa / area * 100)), a.options.every(o => lv(a.S, o, "주거 아닌 용도 비율") === "ok"), lv(b.S, b.options[0], "용도 허용"), M.zoneRules("seoul-com", ["housing", "officetel"]).ban, M.zoneRules("seoul-com", ["housing", "retail"]).ban, M.zoneRules("seoul-com", ["hotel", "retail"]).ban]));""")
    assert 300 < r[0] <= 400.1 and r[1:] == [True, "bad", "housing", "", ""]


@needs_node
def test_podium_types_differ_and_fit():
    """저층부 유형: 대지에 맞는 것만, 비운 자리는 건물과 겹치지 않고 면적이 맞다."""
    out = node("""
const run=(w,d,types)=>M.searchAll({site:{poly:[[0,0],[w,0],[w,d],[0,d]],edges:[{road:20,setback:2},{setback:1},{setback:1},{setback:1}]},law:{bcr:60,far:600,window:0,lat:37.5},mode:'new',
 podium:{use:'retail',floors:2,fh:4.5,cover:60,types},tower:{use:'officetel',maxCount:2},priority:'balance'},120);
const A=p=>Math.abs(M.area(p)),r=run(80,55),kinds=[...new Set(r.options.map(o=>o.base.type))];
const ok=r.options.every(o=>Math.abs(M.partsOf(o.base).reduce((s,q)=>s+A(q.outer)-(q.hole?A(q.hole):0),0)-o.base.area)<.5&&o.farPct<=600.1&&o.bcrPct<=60.1&&(!o.openArea||((o.openPct>10.01?o.openFar>600:Math.abs(o.openFar-600)<.1)&&o.openFar<=720.01)));
const c=r.options.find(o=>o.base.type==='court'),small=run(28,24);
console.log(JSON.stringify({kinds,ok,hole:!!c&&Math.abs(A(M.partsOf(c.base)[0].hole)-c.base.open[0].area)<.5,only:[...new Set(run(80,55,['u']).options.map(o=>o.base.type))],small:[...new Set(small.options.map(o=>o.base.type))],skip:small.S.podSkip.every(x=>x.why)}));
""")
    assert len(out["kinds"]) >= 5 and out["ok"] and out["hole"]
    assert out["only"] == ["u"]
    assert "court" not in out["small"] and out["skip"]


@needs_node
def test_outline_from_land_map_is_checked_and_scaled():
    """지적도에서 읽은 윤곽: 토지대장 면적에 맞추고, 크게 다르거나 엇갈린 윤곽은 쓰지 않는다."""
    r = subprocess.run(["node", "-e", """const S = require(process.argv[1]), sq = [[0,0],[20,0],[20,30],[0,30]], q = S.fromParcel(JSON.stringify({ poly: sq, edges: [{ road: 12, guess: true }, {}, {}, {}] }), 606);
const A = p => Math.abs(p.reduce((s, a, i) => { const b = p[(i + 1) % p.length]; return s + a[0] * b[1] - b[0] * a[1]; }, 0) / 2);
console.log(JSON.stringify([A(q.poly), q.edges[0], q.edges[1], S.fromParcel({ poly: sq }, 900), S.fromParcel({ poly: [[0,0],[20,30],[20,0],[0,30]] }, 600), S.fromParcel("x", 1), S.parcelKey([{ pnu: "2" }, { pnu: "1" }]), S.parcelKey([{ pnu: null }])]))""",
                        str(ENGINE.with_name("massing_site.js"))], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    a, road, plain, off, cross, bad, key, none = json.loads(r.stdout)
    assert a == pytest.approx(606) and road == {"road": 12, "setback": 1, "guess": True} and plain == {"road": 0, "setback": 1}
    assert off is None and cross is None and bad is None and key == "1_2" and none == ""
    page = (ENGINE.with_name("massing.html")).read_text(encoding="utf-8")
    assert "/*PARCEL*/" in page and "토지이음" in page


# ── 안정화 ──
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
def test_inset_does_not_shrink_more_than_asked_at_an_inner_corner():
    """꺾인 대지의 안쪽 모서리는 두 변이 함께 쓴다. 먼 쪽 이격을 옆 변 전체에 요구해 건물이 줄면 안 된다."""
    r = node("""const P = [[0,0],[80,0],[80,40],[40,40],[40,80],[0,80]];
      console.log(JSON.stringify([M.inset(P, [0,0,1,0,1,1]), M.inset(P, [3,3,11,3,11,3])]))""")
    assert r[0] == [[1, 0], [80, 0], [80, 39], [40, 39], [40, 79], [1, 79]]
    assert r[1] == [[3, 3], [77, 3], [77, 29], [37, 29], [37, 69], [3, 69]]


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
    """화면의 주소 조회는 필지 자료와 가까운 역만 받는다. IM 용 지도·실거래·사진·뉴스까지 받아 30초 넘게 걸리던 문제."""
    from imagent.collect import apis, apis_ext, orchestrator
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
    monkeypatch.setattr(apis_ext, "kakao_nearby", lambda *a, **k: ([{"name": "가상역 2호선", "distance_m": 240, "address": ""}], src))
    r = mcp_server.massing_site("서울특별시 강남구 가상동 1")
    assert asked == [] and r["facts"]["station_name"] == "가상역 2호선" and r["facts"]["station_dist_m"] == 240      # 검토 매트릭스의 역세권 항목
    assert r["area_m2"] == 3000 and r["bcr_pct"] == 50 and r["far_pct"] == 250 and r["land_price"] == 1e7 and r["existing"][0]["far_area"] == 4000
    assert len(r["poly"]) == len(r["edges"]) == 4                                    # 겹친 꼭짓점은 빠진다


def test_senior_deposit_is_not_revenue():
    """시니어 보증금은 부채다. 매출 = 연 운영이익 ÷ 매각 Cap 이고, 빠진 값이 있으면 이익을 비우고 이름을 적는다. 식은 사업수지 모델과 같다."""
    from imagent.model.pfv_dev import senior_ebitda_month
    a = dict(mgmt_fee_month=200, meal_fee_month=80, labor_pct=45, food_cost_pct=60, other_opex_pct=10, exit_cap_pct=5, move_in_pct=90)
    r = node("""const r = M.searchAll(spec("senior"), 60), S = r.S, o = r.options[0], a = %s, f = by => M.feas(S, o, { land: 300, by: { senior: by } });
      const full = f(Object.assign({ price: 4000 }, a)), part = f(Object.assign({ price: 4000 }, a, { exit_cap_pct: null }));
      const so = spec("officetel"); so.tower.mix = [{ use: "senior", floors: 4 }]; const mix = M.searchAll(so, 60), q = mix.options[0], g = M.feas(mix.S, q, { land: 300, by: { officetel: { price: 4000 }, senior: a } });
      console.log(JSON.stringify({ units: o.units, full, none: f({ price: 4000 }), part, dearer: f(Object.assign({ price: 9000 }, a)).profit, zero: M.feas(S, o, { land: full.landMax, by: { senior: a } }).profit, sub: g.rev.find(x => x.use === "senior"), subUnits: (q.mix.find(x => x.use === "senior") || {}).units }))""" % json.dumps(a))
    want = senior_ebitda_month({**a, "senior_units": r["units"]}, 0) * 12 / 0.05
    assert r["full"]["total"] == pytest.approx(want) and r["full"]["profit"] == pytest.approx(want - r["full"]["cost"])
    assert r["dearer"] == pytest.approx(r["full"]["profit"]) and r["full"]["rev"][0]["deposit"] > 0 and r["zero"] == pytest.approx(0, abs=1e-6)
    assert r["none"].get("profit") is None and len(r["none"]["miss"]) == 4 and r["part"]["miss"] == ["시니어하우징 매각 Cap"] and r["part"].get("profit") is None
    assert r["subUnits"] > 0 and r["sub"]["amount"] == pytest.approx(want * r["subUnits"] / r["units"])


def test_senior_guess_shows_sources_and_leaves_unknown_blank():
    """관리비·식비·입소율은 출처 있는 공개 값의 가운데, 운영비 비율과 매각 Cap 은 비우고 까닭을 적는다. 사람이 넣은 값이 우선한다."""
    r = node("""const r = M.searchAll(spec("senior"), 60), S = r.S, o = r.options[0], rest = { labor_pct: 45, food_cost_pct: 60, other_opex_pct: 10, exit_cap_pct: 5 }, row = by => M.feas(S, o, { land: 300, by: { senior: by } }).rev[0];
      console.log(JSON.stringify({ g: M.careGuess(46), big: M.careGuess(150), guess: row(rest), own: row(Object.assign({ mgmt_fee_month: 999, move_in_pct: 50 }, rest)), none: M.feas(S, o, { land: 300 }).miss }))""")
    g = r["g"]
    for k in ("mgmt_fee_month", "meal_fee_month", "move_in_pct"):
        assert g[k]["low"] <= g[k]["value"] <= g[k]["high"] and g[k]["basis"] and all(b["url"].startswith("https://") and b["date"] for b in g[k]["basis"])
    assert all("value" not in g[k] and g[k]["why"] and g[k]["ask"] for k in ("labor_pct", "food_cost_pct", "other_opex_pct", "exit_cap_pct"))
    assert "value" not in r["big"]["mgmt_fee_month"]
    assert r["guess"]["amount"] > 0 and set(r["guess"]["used"]) == {"mgmt_fee_month", "meal_fee_month", "move_in_pct"}
    assert r["own"]["used"] == ["meal_fee_month"] and r["own"]["price"] > r["guess"]["price"]
    assert not any("관리비 " in m or "식비" == m[-2:] for m in r["none"]) and len([m for m in r["none"] if "시니어" in m]) == 4


def test_incentive_combos_never_offer_a_pair_that_cannot_stack():
    """인센티브 조합: 자료가 막은 짝은 만들지 않고, 모르는 짝은 '확인 필요'로 남기며, 상한에서 멈춘다."""
    r = node("""const F = require(%s), it = (id, effect, more) => Object.assign({ id, scheme: id, name_ko: id, full: id, status: "ask", kind: "incentive", effect, source: {}, conflicts: [] }, more);
      const rows = [it("a", { far_add_pct: 30 }), it("b", { far_add_pct: 20, height_add_pct: 15 }, { conflicts: ["a"] }), it("c", { far_add_pct: 10 }), it("d", { far_add_pct: 50 }, { status: "no", why: "해당 없음" })];
      const p = F.incentiveParts(rows, { zones: ["일반상업지역"], base: 800, openPct: 0 }), q = F.incentiveCombos(p.parts, { base: 800, height: 100, zoneMax: 1000 });
      const pick = F.spread([1,2,3,4,5,6,7,8].map(i => ({ id: i, count: i %% 3 + 1, form: i %% 2 ? "bar" : "ell", base: { type: i %% 2 ? "full" : "court" }, farPct: 700 + i, score: 9 - i })), 5);
      console.log(JSON.stringify({ parts: p.parts.map(x => x.id), left: p.left.map(x => x.id), ok: q.ok.map(c => [c.key, c.far, c.height, c.stack, !!c.capped]), no: q.no.map(x => [x.a.id, x.b.id, x.why]), pick: pick.map(o => o.id) }))""" % json.dumps(str(FLOW)))
    ok = {k: v for k, *v in r["ok"]}
    assert r["parts"] == ["a", "b", "c"] and r["left"] == ["d"]
    assert "a+b" not in ok and "a+b+c" not in ok and len(r["no"]) == 1 and r["no"][0][2]
    assert ok["a"] == [1000, 100, "one", False] or ok["a"] == [1000, 100, "one", True]
    assert ok["a+c"][0] == 1000 and ok["a+c"][3] and ok["a+c"][2] == "ask"
    assert ok["b+c"][:2] == [1000, 115]
    assert len(r["pick"]) == 5 == len(set(r["pick"])) and r["pick"][0] == 1


def test_incentive_rules_from_the_matrix():
    """자료의 합산 규칙: 등급은 기본 등급으로, 녹색 두 인증은 15%까지, 지구단위계획 밖은 시행령 상한의 120%까지, 상한을 정하는 사업 위에는 적힌 항목만."""
    r = node("""const F = require(%s), m = require(%s), at = id => Object.assign({}, m.items.find(i => i.id === id), { status: "ask" }), ids = ["inc-open-space", "inc-hotel", "inc-welfare-donation", "inc-green-zeb", "inc-green-gseed", "inc-intelligent", "inc-public-land", "inc-yeoksegwon-activation", "inc-safe-housing"];
      const run = (base, zone, max, grades, plans) => { const facts = { plans, sido: "서울" }, p = F.incentiveParts(ids.map(at), { zones: [zone], base, openPct: 18, duty: 10, grades }), over = m.combine.overall.filter(r => r.when.every(c => F.test(c, facts) === true));
        const q = F.incentiveCombos(p.parts, { base, height: 100, zoneMax: max, zoneMaxOf: () => 1300, overall: over, rules: m.combine }); return { parts: p.parts.map(x => [x.id, x.add || x.far, x.hAdd]), left: p.left.map(x => [x.id, x.why]), ok: Object.fromEntries(q.ok.map(c => [c.key, c])), no: q.no.map(x => [x.a.id, x.b.id, x.why]) }; };
      const slim = q => Object.assign(q, { ok: Object.fromEntries(Object.entries(q.ok).map(([k, c]) => [k.split("+").sort().join("+"), [c.far, c.height, c.stack, c.over, c.capped, c.review]])) });
      console.log(JSON.stringify({ com: slim(run(800, "일반상업지역", 1300, {}, ["상업지역"])), top: slim(run(800, "일반상업지역", 1300, { "inc-green-zeb": 15, "inc-green-gseed": 6 }, ["상업지역"])), low: slim(run(250, "제3종일반주거지역", 300, {}, ["주거지역"])), plan: slim(run(250, "제3종일반주거지역", 300, {}, ["지구단위계획구역"])) }))""" % (json.dumps(str(FLOW)), json.dumps(str(MATRIX))))
    com, parts = r["com"]["ok"], {k: (a, h) for k, a, h in r["com"]["parts"]}
    assert parts["inc-green-zeb"] == (11, 11) and parts["inc-green-gseed"] == (3, 3) and parts["inc-intelligent"] == (6, 0) and parts["inc-open-space"][0] == pytest.approx(8)
    assert any(i == "inc-public-land" and "줄어" in w for i, w in r["com"]["left"])
    assert com["inc-green-gseed+inc-green-zeb"][:3] == [912, 114, "yes"] and com["inc-hotel"][0] == 1040
    both = r["top"]["ok"]["inc-green-gseed+inc-green-zeb"]
    assert both[:2] == [920, 115] and "15%" in both[4]                                 # 15 + 6 이 아니라 15
    low = r["low"]["ok"]
    assert low["inc-hotel"][0] == 325 and low["inc-hotel"][3] and low["inc-welfare-donation"][0] == 300  # 기부 완화는 시행령 상한까지
    assert low["inc-green-gseed+inc-green-zeb+inc-hotel+inc-welfare-donation"][0] == 360 and max(v[0] for k, v in low.items() if "yeok" not in k and "safe" not in k) == 360
    assert max(v[0] for k, v in r["plan"]["ok"].items() if "hotel" in k and "yeok" not in k) == 300     # 계획의 합산 상한을 모르면 시행령 상한에서 멈춘다
    no = {frozenset(x[:2]) for x in r["com"]["no"] + r["low"]["no"]}
    assert not any("safe" in k and "+" in k for q in r.values() for k in q["ok"])
    assert any("yeok" in k and "hotel" in k for q in r.values() for k in q["ok"]) and any("yeok" in " ".join(p) for p in no)


def test_page_has_base_and_incentive_lists():
    page = ENGINE.with_name("massing.html").read_text(encoding="utf-8")
    for s in ('data-v="inc"', "incentiveCombos", "data-draw", "반영한 인센티브", "인센티브 반영(심의·조건 확인 전)"):
        assert s in page


# ── 고시문 원문에서 읽은 부지별 한도 ──
NOTICE = """const at = (id, effect, x) => Object.assign({ id, name_ko: id, assets: [], when: [], any_of: [], auto: "yes", kind: "plan", effect }, x);
const N = { items: [at("n-far", { far_max_pct: 350 }), at("n-bcr", { bcr_max_pct: 80, floors_max: 6 }), at("n-line", { building_line_m: [{ road_min_m: 20, m: 3 }, { road_min_m: 0, m: 2 }], open_space: { south_strip_m: 10 }, no_car_sides: ["W"], road_sides: { S: 20 } })] };
const low = { k: "height", assets: [], when: [], any_of: [], auto: "yes", kind: "incentive" }, C = { mode: "add", cap_group: "h", height_cap_m: 80, stack: "yes" };
const H = [Object.assign({ id: "h-a", name_ko: "가", effect: { height_add_pct: 15 }, combine: Object.assign({ bcr_max_pct: 40 }, C) }, low), Object.assign({ id: "h-b", name_ko: "나", effect: { height_add_pct: 25 }, combine: C }, low), Object.assign({ id: "h-top", name_ko: "다", effect: { height_max_m_by_road: [{ road_min_m: 35, m: 120 }] }, combine: { mode: "ceiling", height_max_m: 120, stack: "ask" } }, low)];
"""


@needs_node
def test_site_notice_limits_replace_looked_up_ones():
    """고시가 정한 용적률·건폐율이 웹·조례 값을 대신하고, 용도별 법 한도는 그대로 남는다. 건축한계선은 변에 붙는다."""
    r = flow(NOTICE + """const base = { inputs: [], items: [at("web-1", { bcr_max_pct: 70 }, { web: true }), at("law-x", { far_max_pct: 250 }, { kind: "law" })] };
    const c = F.caps(F.judge(F.withNotice(base, N), ["office"], {})), sq = [[0, 0], [50, 0], [50, 50], [0, 50]];
    console.log(JSON.stringify({ c, e: F.noticeEdges(sq, [{ road: 0, setback: 1 }, { road: 8, setback: 1 }, { road: 0, setback: 1 }, { road: 25, setback: 1 }], N.items), none: F.withNotice(base, null) === base }))""")
    assert (r["c"]["bcr"], r["c"]["far"], r["c"]["floors"]) == (80, 250, 6) and r["none"]
    s, e, n, w = r["e"]
    assert (s["road"], s["setback"]) == (20, 10) and e["setback"] == 2 and n["setback"] == 1 and w["setback"] == 3 and w["noCar"] and not e.get("noCar")


@needs_node
def test_height_only_incentives():
    """높이 완화는 용적률을 바꾸지 않고, 합계는 최고높이에서 멈추며, 상한을 새로 정하는 제도와는 더하지 않는다."""
    r = flow(NOTICE + """const o = { zones: [], base: 800, height: 60, heightCap: 80, road: 40 }, q = F.incentiveParts(F.judge({ inputs: [], items: H }, ["office"], {}), o), c = F.incentiveCombos(q.parts, Object.assign({ zoneMax: 1300, overall: [], rules: {} }, o));
    console.log(JSON.stringify({ ok: c.ok.map(x => [x.parts.map(p => p.id).sort().join("+"), x.far, x.height, x.bcr, x.stack]), no: c.no.length, far: F.incentiveParts(F.judge({ inputs: [], items: H }, ["office"], {}), Object.assign({}, o, { road: 20 })).left.length }))""")
    ok = {k: v for k, *v in r["ok"]}
    assert ok == {"h-a": [800, 69, 40, "one"], "h-b": [800, 75, 0, "one"], "h-top": [800, 120, 0, "one"], "h-a+h-b": [800, 80, 40, "yes"]} and r["no"] == 2 and r["far"] == 1


ESCAPE_JS = """
const M = require(process.argv[1]), out = [], S0 = { mode: "new", site: { poly: [[0,0],[62,0],[62,48],[0,48]], edges: [0,1,2,3].map(i => ({ road: i ? 0 : 15, setback: 1 })) }, law: { bcr: 60, far: 500, height: 0, lat: 37.5 } };
for (const [use, floors] of [["officetel", 2], ["hotel", 3], ["office", 2], ["senior", 2], ["housing", 2]]) {
  const r = M.searchAll(Object.assign({}, S0, { podium: { floors, use: "retail", fh: 4.5 }, tower: { use, maxCount: 2 } }), 120);
  for (const o of r.options) {
    const names = Object.fromEntries(M.checks(r.S, o, {}).map(c => [c.name, c.level]));
    for (const x of o.towers) for (const g of x.groups) {
      const D = M.detail(g), size = q => (q.u1 - q.u0) * (q.v1 - q.v0);
      if (g.esc.sp && D.vests.length !== D.stairs.length) out.push([use, "부속실 수", D.vests.length, D.stairs.length]);
      if (D.vests.some(q => size(q) < 3.9)) out.push([use, "부속실 크기", Math.min(...D.vests.map(size))]);
    }
    for (const q of o.esc.floors) if (q.to >= 2 && !o.escBad) {
      if (!(q.far > 3 && q.far <= q.lim) || q.path.length < 2) out.push([use, "거리", q.far]);
      if (q.two && (q.stairs < 2 || q.gap < q.need - 0.05)) out.push([use, "계단 사이", q.gap, q.need]);
      const line = q.path.slice(1).reduce((s, p, i) => s + Math.hypot(p[0] - q.path[i][0], p[1] - q.path[i][1]), 0), direct = Math.min(...q.gates.map(g => Math.hypot(g[0] - q.path[0][0], g[1] - q.path[0][1])));
      if (Math.abs(line - q.far) > 0.6 || q.far < direct - 0.6) out.push([use, "경로 길이", line, q.far, direct]);
    }
    if (o.escBad !== Object.entries(names).some(([k, v]) => v === "bad" && /계단|피난|비상용/.test(k))) out.push([use, "판정", o.escBad, names]);
    if (o.base && !o.esc.base) out.push([use, "저층부 없음"]);
  }
  const first = r.options.findIndex(o => o.escBad); if (first >= 0 && r.options.slice(first).some(o => !o.escBad && !o.parkShort)) out.push([use, "순서"]);
  out.push(["n", r.options.length]);
}
// 계단을 하나 없애거나 문을 막으면 기준 미달로 잡아야 한다
const r = M.searchAll(Object.assign({}, S0, { tower: { use: "hotel", maxCount: 1, forms: ["bar"] } }), 80), o = r.options[0], g = o.towers[0].groups[0], D = M.detail(g), keep = D.stairs.slice();
D.stairs = keep.slice(0, 1); const one = M.egress(r.S, o).bad.join(); D.stairs = keep; D.opens = D.opens.filter(q => !q.fire); const shut = M.egress(r.S, o).bad.join();
console.log(JSON.stringify({ out: out.filter(x => x[0] !== "n"), n: out.filter(x => x[0] === "n").map(x => x[1]), one, shut }));
"""


def test_escape_distances_and_stairs_are_measured_on_the_plan():
    """피난: 거리는 그린 문과 복도를 따라 재고, 계단 두 곳의 간격·부속실·저층부 계단을 그리며, 미달이면 표시한다."""
    r = json.loads(subprocess.run(["node", "-e", ESCAPE_JS, str(ENGINE)], capture_output=True, text=True, check=True).stdout)
    assert r["out"] == [] and min(r["n"]) > 0
    assert "한 곳뿐" in r["one"] and r["shut"]


def test_parcel_outline_with_rounding_kink_is_used():
    """반올림으로 점이 살짝 되돌아가 선이 꼬인 윤곽도 정사각형으로 바꾸지 않고 정리해 쓴다."""
    js = """
const S = require(process.argv[1]);
const poly = [[0,0],[10,20],[9.98,19.98],[30,20],[30,0]], edges = poly.map((_, i) => ({road: i}));
const q = S.fromParcel({poly, edges}, 500), bow = S.fromParcel({poly: [[0,0],[20,30],[20,0],[0,25]]}, null);
const one = S.mergeShape([{poly, edges}]);
const sq = (x, y, lon) => ({poly: [[x,y],[x+10,y],[x+10,y+10],[x,y+10]], edges: [{},{},{},{}], origin: [127, 37]});
const ring = []; for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) if (i !== 1 || j !== 1) ring.push(sq(i*10, j*10));
const hole = S.mergeShape(ring).why, apart = S.mergeShape([sq(0,0), sq(30,0)]).why, part = S.lotsShape([{address: 'A', shape: sq(0,0)}, {address: 'B', shape: null, shapeNote: '조회 안 됨'}]).why;
console.log(JSON.stringify({raw: S.crossed(poly), n: q.poly.length, now: S.crossed(q.poly), roads: q.edges.map(e => e.road), bow, one: one.poly.length, hole, apart, part}));
"""
    r = subprocess.run(["node", "-e", js, str(SITE)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    assert d["raw"] and not d["now"] and d["n"] == d["one"] == 4
    assert d["roads"] == [0, 2, 3, 4]
    assert d["bow"] is None
    assert "둘러싸고" in d["hole"] and "붙어 있지 않" in d["apart"] and d["part"].startswith("B의 윤곽") and "조회 안 됨" in d["part"]


def test_lookup_outline_without_road_widths_and_replaced_lot():
    """도로 폭을 믿을 수 없는 옛 형식의 답은 윤곽만 쓰고, 다른 필지로 대신한 답은 그 사실을 남긴다."""
    js = """
const S = require(process.argv[1]);
const pay = (edges, note) => ({site: {"site.jibun_address": {value: "서울 가구 나동 7-1"}, "site.pnu": {value: "1".repeat(19), note}, "site.parcels_area_m2": {value: 100}},
  shape: {poly: [[0,0],[10,0],[10,10],[0,10]], edges, origin: [127, 37]}, tables: {parcels: {rows: [{area: 100, zoning: "준주거지역"}]}}});
const old = S.merge([S.fromLookup(pay([1,2,3,4].map(() => ({road: 59.5, open: "도"}))), "서울 가구 나동 1")]);
const now = S.merge([S.fromLookup(pay([8,0,0,0].map(w => ({road: w, open: "도", open_m: w})), "7-1로 대신"), "서울 가구 나동 7")]);
console.log(JSON.stringify([old.edges.map(e => e.road), old.noRoad, old.parcels[0].asked || null, now.edges.map(e => e.road), now.noRoad, now.parcels[0].asked, S.regionOf("전남광주통합특별시 가군 나읍 다리 1").sido, S.regionOf("전남광주통합특별시 가구 나동 1").sido]));
"""
    r = subprocess.run(["node", "-e", js, str(SITE)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [[0, 0, 0, 0], True, None, [8, 0, 0, 0], False, "서울 가구 나동 7", "전남", "광주"]


def test_small_lots_get_one_stair_plans_with_drawn_parking():
    """작은 대지: 계단 한 곳짜리 소형 평면이 나오고, 건폐율과 피난·주차 기준을 지키며, 위아래 층의 코어가 이어진다."""
    js = """
const M = require(process.argv[1]), out = [];
const box = (w, d) => [[0,0],[w,0],[w,d],[0,d]], L = [[0,0],[20,0],[20,16],[10.5,16],[10.5,6.5],[0,6.5]];
for (const [name, poly] of [['bar', box(15, 20)], ['ell', L], ['mid', box(20, 25)]]) for (const use of ['officetel', 'hotel', 'senior', 'office']) {
  const r = M.searchAll({mode: 'new', site: {poly, edges: poly.map((_, i) => ({road: i ? 0 : 12, setback: 0.5}))}, law: {bcr: 60, far: 600, window: 0, lat: 36}, podium: {use: 'retail', floors: 1, fh: 4.5}, tower: {use, maxCount: 1}}, 400);
  const o = r.options[0]; if (!o) { out.push({name, use, none: 1}); continue; }
  const cores = o.towers[0].groups.map(g => g.plan.cores.map(c => [c.u0, c.v0, c.u1, c.v1].map(x => x.toFixed(2)).join()).join('/'));
  out.push({name, use, small: !!o.wings[0][0].small, bcr: o.bcrPct, far: o.farPct, esc: !!o.escBad, stairs: Math.max(...o.esc.floors.map(f => f.stairs)), short: o.parkShort, drawn: o.stalls * o.bFloors, cars: o.cars, kind: o.park && o.park.kind,
    clear: !o.park || !o.park.shell || o.park.shell.every(p => M.inside(p, r.S.site.poly)) && o.bCores.every(c => M.polyDist(c, o.park.shell) > 0.2), retail: M.areaOf(o, 'retail') > 0, same: new Set(cores).size});
}
console.log(JSON.stringify(out));
"""
    r = subprocess.run(["node", "-e", js, str(ENGINE)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    rows = json.loads(r.stdout)
    assert not [d for d in rows if d.get("none")]
    for d in rows:
        assert d["bcr"] <= 60.1 and d["far"] <= 600.1 and not d["esc"] and d["clear"] and d["retail"], d
        assert d["short"] or d["drawn"] >= d["cars"], d
        if d["small"]:
            assert d["stairs"] == 1 and d["same"] == 1, d
    assert any(d["kind"] == "shaft" for d in rows)
    assert all(d["small"] for d in rows if d["name"] == "ell")
