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
const wings = o => o.towers.flatMap(t => t.groups.map(g => [t, g]));
"""


def node(js):
    out = subprocess.run(["node", "-e", SETUP + js, str(ENGINE)], capture_output=True, text=True, timeout=60)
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
      gap: Math.min(1e9, ...o.towers.flatMap((a, i) => o.towers.slice(i + 1).map(b => Math.min(...a.groups.flatMap(p => b.groups.map(q => M.polyDist(M.corners(p.w), M.corners(q.w))))) - Math.max(10, S.tower.gapK * Math.max(a.z - a.z0, b.z - b.z0))))),
      sunOk: !S.law.daylight || wings(o).every(([, g]) => M.northOk(g.w, g.z1, S.site, true)),
      winOk: !S.law.window || o.towers.every(t => t.groups.filter(g => g.f0 === 0).every(g => t.z - t.z0 <= M.windowMaxH(g.w, S.site, 2) + 1e-6)) }}))))""")
    assert r
    for o in r:
        assert o["far"] <= 6300 * 4 * 1.001 and o["foot"] <= 6300 * 0.6 * 1.001
        assert o["gfa"] == pytest.approx(o["far"], rel=1e-6)                       # 층별 바닥 합 = 용적률 산정 연면적
        assert o["inside"] and o["sunOk"] and o["winOk"] and o["gap"] >= -1e-6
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
