"""토지이음 확인도면 그림에서 필지 경계를 뽑는 계산(web/parcel_image.js). 도면은 합성 그림."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
MOD = Path(__file__).resolve().parents[1] / "imagent" / "web" / "parcel_image.js"
# 지도 좌표(px)에 필지를 그려 놓고, 보는 가운데(cx, cy)를 바꿔 가며 600×500 도면을 만든다
DRAW = """
const P = require(%s), LINES = [[[0,0],[200,20]],[[200,20],[200,160]],[[200,160],[0,160]],[[0,160],[0,0]],[[200,20],[330,33]],[[330,33],[330,160]],[[330,160],[200,160]],
  [[-280,-54],[480,22]],[[-300,200],[600,200]],[[0,160],[-20,200]]];
function draw(cx, cy, opt = {}) {
  const w = 600, h = 500, data = new Uint8Array(w * h * 4), put = (x, y, c) => { x = Math.round(x - cx + w / 2); y = Math.round(y - cy + h / 2); if (x >= 0 && y >= 0 && x < w && y < h) data.set([...c, 255], (y * w + x) * 4); };
  for (let i = 0; i < w * h; i++) data.set([210, 155, 250, 255], i * 4);
  LINES.forEach(([a, b], n) => { const L = Math.max(Math.abs(b[0] - a[0]), Math.abs(b[1] - a[1])); for (let t = 0; t <= L; t++) { const x = a[0] + (b[0] - a[0]) * t / L, y = a[1] + (b[1] - a[1]) * t / L; put(x, y, n === 0 && t %% 20 < 9 ? [255, 0, 0] : [0, 0, 0]); } });
  for (let t = 0; t < 6.3; t += 0.01) put(cx + 15 * Math.cos(t), cy - 5 + 15 * Math.sin(t), [255, 0, 0]);
  for (let y = -50; y < 250; y++) { put(90, y, [180, 0, 250]); put(91, y, [180, 0, 250]); }        // 필지를 가로지르는 용도지역선
  if (opt.hole) for (let x = 90; x < 130; x++) put(x, 160, [210, 155, 250]);
  return { width: w, height: h, data };
}
const k = P.M_PER_PX(1200), A = 200 * 150 * k * k, B = 130 * 133.5 * k * k;
"""


def run(js):
    r = subprocess.run(["node", "-e", DRAW % json.dumps(str(MOD)) + f"console.log(JSON.stringify((() => {{{js}}})()))"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_outline_ignores_overlay_lines():
    r = run("const o = P.outline(draw(100, 85), 1200, A); delete o.region; return o")
    assert r["ok"] and abs(r["diff_pct"]) < 1 and len(r["poly"]) == 4
    k = 1200 * 0.0254 / 96
    want = [(-100 * k, 85 * k), (100 * k, 65 * k), (100 * k, -75 * k), (-100 * k, -75 * k)]
    assert all(min(abs(x - p[0]) + abs(y - p[1]) for p in r["poly"]) < 0.5 for x, y in want)


def test_two_parcels_become_one_site():
    r = run("return P.site([{ img: draw(100, 85), area_m2: A }, { img: draw(265, 95), area_m2: B }], 1200, [127, 37.5])")
    assert "why" not in r and abs(r["diff_pct"]) < 1 and len(r["poly"]) in (4, 5) and len(r["edges"]) == len(r["poly"])
    assert r["origin"] == [127, 37.5] and all(e["guess"] for e in r["edges"] if e["road"])


def test_far_lots_are_not_glued_together():
    """좌표로는 떨어져 있는 필지를 도면의 선이 비슷하다고 맞닿은 것으로 붙이지 않는다."""
    js = """const at = (x, y) => [127 + x * k / (111320 * Math.cos(37.5 * Math.PI / 180)), 37.5 - y * k / 110540];
    const go = (x, y) => P.site([{ img: draw(100, 85), area_m2: A, pt: at(100, 85) }, { img: draw(265, 95), area_m2: B, pt: at(x, y) }], 1200);
    const ok = go(262, 92), far = go(265, 200); return { ok: ok.poly && ok.poly.length, far: far.why || "", poly: !!far.poly }"""
    r = run(js)
    assert r["ok"] in (4, 5) and "맞닿지 않아" in r["far"] and not r["poly"]


def test_wrong_area_and_open_boundary_are_refused():
    assert "토지대장" in run("return P.site([{ img: draw(100, 85), area_m2: A * 1.5 }], 1200)")["why"]
    assert run("return P.site([{ img: draw(100, 230), area_m2: A }], 1200)")["open"]
    assert run("return [P.pick(300), P.pick(17000)]") == [500, 2400]
