"""3차원 배치 엔진(web/massing_engine.js, massing_flow.js)을 서버에서 돌린다. 화면과 서버가 같은 계산을 쓰게 하려고 옮겨 쓰지 않고 그대로 부른다.

가벼운 함수(규정 판정·사업수지 대조·필지 합치기)는 QuickJS(약 2.5MB)로 0.1초 안에 돈다. 건물 배치 찾기(HEAVY)는 수 초가 걸려
IM 제작과 서버를 나눠 쓰지 않도록 브라우저(/massing 화면)에 맡긴다. 개발 PC 에 mini-racer 나 node 가 있을 때만 여기서도 돈다.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

WEB = Path(__file__).parent / "web"
TIMEOUT_S = 90
HEAVY = ("scaleSearch", "businessFit")
DRIVER = """
function scaleSearch(a) {
  const R = Massing.searchAll(a.spec, a.budget || 500), seen = new Set(); // 방향만 다르고 숫자가 같은 안은 하나만
  return { tried: R.tried, found: R.found, warn: R.S.warn, options: R.options.filter(o => { const k = [o.floors, o.count, o.form, Math.round(o.far), o.units].join("/"); return !seen.has(k) && seen.add(k); }).slice(0, a.keep || 5).map(o => MassingFlow.pack(Massing, R.S, o)) };
}
function rulesJudge(a) {
  const rows = MassingFlow.judge(a.matrix, a.assets, a.facts);
  return { caps: MassingFlow.caps(rows), rows: rows.filter(r => r.status !== "no").map(r => ({ id: r.id, kind: r.kind, status: r.status, name: r.name_ko, gives: r.gives_ko, asks: r.asks_ko, ask_person: r.ask_person_ko, blank: r.blank, source: r.source, effect: r.effect, confidence: r.confidence })) };
}
function businessRead(a) { const got = MassingFlow.extract(a.sheets); return { values: got, conflicts: MassingFlow.selfCheck(Object.fromEntries(Object.entries(got).filter(([, v]) => v.value != null).map(([k, v]) => [k, v.value]))) }; }
function businessCompare(a) { return MassingFlow.compare(a.scale, a.business, a.limits); }
function sitesMerge(a) { return MassingSite.mergeShape(a.shapes); }
function businessFit(a) { return MassingFlow.develop(a.spec, a.business, { site: a.site }); }
"""


class MassingUnavailable(RuntimeError):
    pass


def _source() -> str:
    return "var self=globalThis;\n" + "\n".join((WEB / n).read_text(encoding="utf-8") for n in ("massing_engine.js", "massing_flow.js", "massing_site.js")) + DRIVER


def call(fn: str, arg: dict) -> dict:
    """DRIVER 의 함수 하나를 부른다. arg 와 결과는 JSON."""
    if fn not in ("scaleSearch", "rulesJudge", "businessRead", "businessCompare", "businessFit", "sitesMerge"):
        raise ValueError(f"모르는 함수: {fn}")
    expr = f"JSON.stringify({fn}({json.dumps(arg, ensure_ascii=True)}))"
    if fn not in HEAVY and not os.environ.get("IMAGENT_JS"):
        try:
            import quickjs
        except ImportError:
            pass
        else:
            js = quickjs.Context()
            js.set_time_limit(20)
            js.eval(_source() + ";0")
            return json.loads(js.eval(expr))
    if os.environ.get("IMAGENT_JS") != "node":
        try:
            from py_mini_racer import MiniRacer
        except ImportError:
            pass
        else:
            ctx = MiniRacer()
            try:
                ctx.eval(_source() + ";0")
                return json.loads(ctx.eval(expr, timeout_sec=TIMEOUT_S))
            finally:
                ctx.close()
    node = shutil.which("node")
    if not node:
        raise MassingUnavailable("건물 배치는 서버에서 계산하지 않습니다. 규모검토 화면(/massing)에서 배치를 고른 뒤 사업 파일에 저장해 주세요" if fn in HEAVY else "서버에 자바스크립트 실행기(quickjs-ng)가 없습니다")
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "run.js"
        p.write_text(f"var module = undefined; // node 모듈로 내보내지 않고 전역에 둔다\n{_source()}\nprocess.stdout.write({expr});", encoding="utf-8")
        r = subprocess.run([node, str(p)], capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_S)
    if r.returncode:
        raise RuntimeError("배치 계산 오류: " + r.stderr.strip()[-300:])
    return json.loads(r.stdout)
