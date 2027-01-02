"""사업 파일 — 부지 하나에 하나. 규모검토, 사업수지, IM 이 모두 이 파일을 읽고 쓴다.

흐름
  open_project  주소 + 자산유형 → 파일 생성, 알고 있는 것과 빠진 것
  research      (사람이 '진행'이라고 한 뒤) 부지·조례·토지가 조사
  update        사람이 준 값 반영. 사람이 준 값은 조사값이 덮어쓰지 않는다
  scale         법규 한도 안에서 배치안을 만들고 안마다 사업수지를 돌려 견준다
  choose        안을 고르면 그 면적이 사업수지로 넘어간다
  business      사업수지 엑셀을 받아 고른 안과 차이를 낸다(→ scale(fit_business=True) 로 2차안)
  make          고른 안 그대로 IM PPT·엑셀을 만든다

실제 사업 자료이므로 공개 저장소에 두지 않는다. 서버에서는 비공개 Blob, 로컬에서는 IMAGENT_PROJECT_DIR(기본은 임시 폴더)에 판마다 새 파일로 남긴다.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from . import massing_js, storage
from .estimate import asset_inputs, asset_rules

ROOT = "projects"
WEB = Path(__file__).parent / "web"
SITE_KEYS = {      # 사람이 고칠 수 있는 부지 값: 이름 → (단위, 설명)
    "area_m2": ("㎡", "대지면적"), "poly": (None, "대지 윤곽 [[x, y], …] (m, x=동, y=북)"), "edges": (None, "변마다 {road: 도로 폭, setback: 이격}"),
    "zones": (None, "용도지역 이름 목록"), "plans": (None, "토지이용계획 이름 목록"), "lat": ("도", "위도"),
    "official_won_m2": ("원/㎡", "개별공시지가"), "station_name": (None, "가까운 역"), "station_dist_m": ("m", "역까지 거리"),
    "existing_gfa_m2": ("㎡", "기존 건물 연면적"), "existing_floors": ("층", "기존 건물 층수"), "existing_year": ("년", "기존 건물 사용승인 연도")}
LIMIT_KEYS = {"far": ("%", "용적률 한도"), "bcr": ("%", "건폐율 한도"), "height": ("m", "최고높이"), "floors": ("층", "층수 한도"), "grid_mw": ("MW", "한전에서 회신받은 공급 가능 용량"),
              "parking_m2_per_car": ("㎡", "본 용도 주차 1대당 면적")}
NEED = (("site", "area_m2"), ("site", "poly"), ("site", "zones"), ("limits", "far"), ("limits", "bcr"), ("limits", "height"))
FORMS = ("bar", "ell", "tower", "box", "u", "slab", "mix")
KEEP_ROUNDS = 3
FAR_STEPS = (1.0, 0.8, 0.6)


class ProjectError(ValueError):
    pass


def store() -> Path:
    return Path(os.environ.get("IMAGENT_PROJECT_DIR") or os.environ.get("IMAGENT_WORK_DIR") or Path(tempfile.gettempdir()) / "imagent")


def _now() -> str:
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).strftime("%Y-%m-%d %H:%M")


def project_id(address: str, name: str | None = None) -> str:
    """같은 주소·이름이면 같은 id. 주소가 저장 경로에 그대로 드러나지 않게 해시만 쓴다."""
    return "p" + hashlib.sha256(f"{re.sub(r'\s+', '', address)}|{(name or '').strip()}".encode()).hexdigest()[:12]


# ------------------------------------------------------------------ IM
def make(pid: str, collect: bool = True, **opts) -> dict:
    """고른 배치안으로 IM PPT·엑셀. 숫자는 사업 파일에서만 오므로 규모가 바뀌면 다시 부르면 된다. opts 는 cli.run 의 theme·audience·lang·color 등."""
    from .cli import run
    from .deal import Deal
    from .facts import Fact
    from .cli import SCALE_SRC
    from .render import massing_art
    import yaml
    rec = load(pid)
    base, (a, m) = rec["rev"], im_inputs(rec)
    folder = store() / "im" / f"{pid}-r{rec['rev']}-{dt.datetime.now():%Y%m%d%H%M%S}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "assumptions.yaml").write_text(yaml.safe_dump({"assumptions": a}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    d = Deal({"meta": {"deal_id": pid, "massing": m}}, path=folder / "deal.json")
    d.add_source(SCALE_SRC)
    try:
        art = massing_art.render(m, folder / "assets")
    except Exception as e:      # noqa: BLE001 — 그림이 안 그려져도 숫자로 IM 은 만든다
        art = {}
        d.review.append({"path": "images.massing_3d", "kind": "규모검토", "reason": f"배치 그림을 그리지 못해 뺌({type(e).__name__})"})
    for k, name in art.items():
        d.set(f"images.massing_{k}", Fact(value=f"assets/{name}", source_id="SCALE_REVIEW", method="human", status="review"))
    d.save(folder / "deal.json")
    res = run(folder, rec["address"], rec["name"], rec["plan"]["sector"], collect_data=collect, log=opts.pop("log", lambda *_: None), extra_addresses=rec["extra_addresses"] or None, **opts)
    files, err = storage.publish_safe([p for p in (res["pptx"], res["xlsx"], folder / "out" / "review.md", res.get("summary_pptx"), res.get("english_pptx")) if p], prefix="project-")
    rec["im"] = {"at": _now(), "scheme": m["id"], "print": fingerprint(rec), "files": files, "note": err, "pass": res["check"]["pass"]}
    save(rec, f"{m['id']}안으로 IM 생성", base)
    return {"rec": rec, "files": files, "files_note": err, "check": res["check"], "folder": folder, "layout": res.get("layout_check")}


# ------------------------------------------------------------------ 저장
def load(pid: str) -> dict:
    if not re.fullmatch(r"p[0-9a-f]{12}", str(pid or "")):
        raise ProjectError(f"사업 파일 번호가 맞지 않습니다: {pid}")
    rec = storage.get_latest(f"{ROOT}/{pid}", store())
    if not rec:
        raise ProjectError(f"사업 파일이 없습니다: {pid}")
    return rec


def save(rec: dict, what: str, base_rev: int | None = None) -> dict:
    if base_rev is not None and base_rev != rec["rev"]:
        raise storage.VersionConflict(rec["id"])
    rec["rev"] += 1
    rec["updated"] = _now()
    rec["history"] = (rec["history"] + [{"rev": rec["rev"], "at": rec["updated"], "what": what}])[-200:]
    storage.put_version(f"{ROOT}/{rec['id']}", rec["rev"], rec, store())
    return rec


def assets() -> list[dict]:
    """시작 화면의 자산 목록. place: tower 탑 | base 저층부. main_only 는 탑을 다른 자산과 나눌 수 없는 자산."""
    t = asset_rules.table()
    return [{"asset": k, "label": a["label"], "place": "base" if a.get("base") else "tower", "can_be_main": bool(a.get("sector")), "main_only": k in t["mixed"]["cannot"], "layout": bool(a.get("tower")) or bool(a.get("base")),
             "floors": a.get("floors")} for k, a in t["assets"].items()]


def listing() -> list[dict]:
    out = []
    for pid in storage.list_folders(ROOT, store()):
        r = storage.get_latest(f"{ROOT}/{pid}", store())
        if r:
            out.append({"id": pid, "name": r["name"], "address": r["address"], "uses": r["plan"]["label"], "updated": r["updated"], "chosen": r.get("chosen")})
    return sorted(out, key=lambda r: r["updated"], reverse=True)


# ------------------------------------------------------------------ 값
def _put(rec, group, key, value, source, status="estimate", as_of=None, note=None) -> bool:
    """status: confirmed 사람이 주거나 원문과 대조 | found 공공자료 조회 | estimate 추정. 사람이 준 값은 조사값으로 덮지 않는다."""
    old = rec[group].get(key)
    if value is None or value == [] or (old and old["status"] == "confirmed" and status != "confirmed"):
        return False
    rec[group][key] = {"value": value, "status": status, "source": source, "as_of": as_of or _now()[:10], **({"note": note} if note else {})}
    return True


def val(rec, group, key):
    return (rec[group].get(key) or {}).get("value")


def _number(key, v, lo=0.0, hi=1e13):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo < v <= hi:
        raise ProjectError(f"{key} 값이 맞지 않습니다: {v!r}")
    return v


def _check_site(key, v):
    if key == "poly":
        if not (isinstance(v, list) and 3 <= len(v) <= 400 and all(isinstance(p, (list, tuple)) and len(p) == 2 and all(isinstance(q, (int, float)) for q in p) for p in v)):
            raise ProjectError("대지 윤곽은 [x, y] 꼭짓점 3개 이상이어야 합니다")
        return [[float(a), float(b)] for a, b in v]
    if key == "edges":
        if not (isinstance(v, list) and all(isinstance(e, dict) for e in v)):
            raise ProjectError("edges 는 {road, setback} 목록이어야 합니다")
        return [{"road": float(e.get("road") or 0), "setback": float(e.get("setback") if e.get("setback") is not None else 1)} for e in v]
    if key in ("zones", "plans"):
        return [str(x) for x in ([v] if isinstance(v, str) else v)]
    if key == "station_name":
        return str(v)
    return _number(key, v)


def _parcels(address: str, extra) -> list[str]:
    """함께 개발하는 나머지 필지. 순서와 띄어쓰기가 달라도 같은 묶음으로 본다."""
    if isinstance(extra, str) or not all(isinstance(a, str) for a in extra):
        raise ProjectError("필지 주소는 목록으로 넣어 주세요")
    seen = {re.sub(r"\s+", "", address)}
    out = []
    for a in (" ".join(x.split()) for x in extra):
        key = re.sub(r"\s+", "", a)
        if a and key not in seen:
            seen.add(key)
            out.append(a)
    if len(out) > 30:
        raise ProjectError("필지는 한 번에 31개까지 넣을 수 있습니다")
    return sorted(out)


def open_project(address: str, uses, name: str | None = None, extra_addresses: list[str] | None = None) -> tuple[dict, bool]:
    """(사업 파일, 새로 만들었는가). 같은 주소·이름이 있으면 그 파일을 열고, 자산유형이 바뀌었으면 고친다."""
    address = " ".join(str(address or "").split())
    if len(address) < 4:
        raise ProjectError("주소를 넣어 주세요")
    plan, pid = asset_rules.compose(uses), project_id(address, name)
    extra = None if extra_addresses is None else _parcels(address, extra_addresses)
    old = storage.get_latest(f"{ROOT}/{pid}", store())
    if old:
        what = []
        if extra is not None and extra != old["extra_addresses"]:
            old["extra_addresses"], old["land"], old["research"] = extra, None, {}
            for k in ("area_m2", "poly", "edges", "zones", "plans", "official_won_m2"):      # 필지 구성이 달라지면 앞 대지의 값이다
                old["site"].pop(k, None)
            for k in ("far", "bcr"):
                if (old["limits"].get(k) or {}).get("status") != "confirmed":
                    old["limits"].pop(k, None)
            what.append(f"필지를 {len(extra) + 1}개로 바꿈")
        if old["plan"]["uses"] != plan["uses"]:
            old["plan"] = plan
            what.append(f"자산유형을 {plan['label']}(으)로 바꿈")
        if not what:
            return old, False
        old["rounds"], old["chosen"] = [], None
        return save(old, ", ".join(what) + ". 배치안은 다시 계산해야 함"), False
    rec = {"v": 1, "id": pid, "rev": 0, "name": name or address, "address": address, "extra_addresses": extra or [], "created": _now(), "updated": _now(), "plan": plan,
           "site": {}, "limits": {}, "inputs": {}, "answers": {}, "land": None, "evidence": [], "research": {}, "rules": [], "rounds": [], "chosen": None, "business": None, "im": None, "history": []}
    return save(rec, "사업 파일 생성"), True


def update(pid: str, site: dict | None = None, limits: dict | None = None, inputs: dict | None = None, answers: dict | None = None, note: str | None = None,
           source: str | None = None, base_rev: int | None = None) -> dict:
    """사람이 준 값. inputs 는 사업수지 가정 이름(assumption_fields), answers 는 검토 항목에 대한 답."""
    from .model import MODELS
    from . import sectors
    rec, src = load(pid), source or "사용자 입력"
    base = rec["rev"] if base_rev is None else base_rev
    done = []
    for k, v in (site or {}).items():
        if k not in SITE_KEYS:
            raise ProjectError(f"모르는 부지 항목: {k}. 쓸 수 있는 값: {', '.join(SITE_KEYS)}")
        _put(rec, "site", k, _check_site(k, v), src, "confirmed", note=note)
        done.append(SITE_KEYS[k][1])
    for k, v in (limits or {}).items():
        if k not in LIMIT_KEYS:
            raise ProjectError(f"모르는 한도 항목: {k}. 쓸 수 있는 값: {', '.join(LIMIT_KEYS)}")
        _put(rec, "limits", k, 0 if v == 0 and k in ("height", "floors") else _number(k, v), src, "confirmed", note=note)       # 높이·층수 0 = 제한 없음을 확인함
        done.append(LIMIT_KEYS[k][1])
    spec = MODELS[sectors.get(rec["plan"]["sector"]).model].SPEC
    for k, v in (inputs or {}).items():
        if k not in spec:
            raise ProjectError(f"{rec['plan']['label']} 사업수지에 없는 입력: {k}")
        if v is None:
            rec["inputs"].pop(k, None)
        else:
            _put(rec, "inputs", k, v, src, "confirmed", note=note)
        done.append(spec[k][2].split("(")[0])
    rec["answers"].update(answers or {})
    if answers:
        done.append("검토 항목 답")
    if not done:
        raise ProjectError("고칠 값이 없습니다")
    return save(rec, f"{', '.join(done)} 반영" + (f" ({note})" if note else ""), base)


# ------------------------------------------------------------------ 조사
def research(pid: str, fetch_site=None, fetch_region=None, fetch_land=None) -> dict:
    """부지·지역 조례·토지가를 모은다. 하나가 실패해도 나머지는 남기고 이유를 research 에 적는다."""
    from . import mcp_server as srv
    rec = load(pid)
    base, addr, log = rec["rev"], rec["address"], {}
    fetch_site, fetch_region, fetch_land = fetch_site or srv.massing_site, fetch_region or srv.massing_region, fetch_land or srv.land_value

    def step(key, fn):
        try:
            r = fn()
            log[key] = {"ok": True, "at": _now()}
            return r
        except (SystemExit, Exception) as e:      # noqa: BLE001 — 한 자료의 실패로 조사 전체를 멈추지 않는다
            log[key] = {"ok": False, "at": _now(), "why": str(e)[:200] or type(e).__name__}
            return None
    more = {"extra_addresses": rec["extra_addresses"]} if rec["extra_addresses"] else {}
    s = step("site", lambda: fetch_site(addr, **more))
    if s and s.get("missing_parcels"):                     # 일부 필지만 더한 면적과 용도지역을 대지 전체처럼 쓰지 않는다
        log["site"] = {"ok": False, "at": _now(), "why": f"필지 일부를 찾지 못함: {s['missing_parcels']}"[:200]}
        s = None
    if s:
        src, facts = "공공 API(토지특성·토지이용계획·건축물대장·지적도)", s.get("facts") or {}
        for k, v in (("area_m2", s.get("area_m2")), ("zones", s.get("zoning")), ("plans", s.get("plans")), ("lat", s.get("lat")), ("official_won_m2", s.get("land_price")), ("station_name", facts.get("station_name")),
                     ("station_dist_m", facts.get("station_dist_m")), ("existing_gfa_m2", facts.get("existing_gfa_m2")), ("existing_floors", facts.get("existing_floors")), ("existing_year", facts.get("existing_year"))):
            _put(rec, "site", k, v, src, "found")
        if s.get("poly") and _put(rec, "site", "poly", s["poly"], "연속지적도 윤곽", "found"):
            _put(rec, "site", "edges", [{"road": e.get("road") or 0, "setback": 1} for e in s["edges"]], "연속지적도에서 잰 도로 폭, 이격 1m 는 기본값", "estimate")
        for k, v in (("far", s.get("far_pct")), ("bcr", s.get("bcr_pct"))):
            if not _held(rec, k):
                _put(rec, "limits", k, v, "용도지역의 조례·시행령 상한", "estimate", note="지구단위계획 값이 있으면 그 값이 우선")
        if s.get("note"):
            log["site"]["why"] = s["note"]
        if not s.get("area_m2") and not s.get("zoning"):
            log["site"]["ok"] = False
            log["site"].setdefault("why", "토지 자료를 받지 못함(공공 API 키 또는 주소 확인)")
    zones = val(rec, "site", "zones") or []
    if "서울" not in addr.split()[0]:
        r = step("region", lambda: fetch_region(addr, zones, "research"))
        if r:
            rec["region"] = r
            for i in r.get("items") or []:
                e = i.get("effect") or {}
                for k, ek in (("far", "far_max_pct"), ("bcr", "bcr_max_pct")):
                    if e.get(ek) and not _held(rec, k):
                        _put(rec, "limits", k, e[ek], (i.get("source") or {}).get("title") or "시·군 도시계획 조례", "found", (i.get("source") or {}).get("effective"), "원문 대조 전. 지구단위계획 값이 있으면 그 값이 우선")
    main = rec["plan"]["main"]
    lv = step("land", lambda: fetch_land(addr, main, **more))
    if lv:
        rec["land"] = lv["land"]
        rec["evidence"] = lv["inputs"]
    judge(rec)
    if rec.get("chosen"):                                  # 땅값과 단가가 바뀌면 고른 안의 사업수지도 바뀐다
        for y in rec["rounds"][-1]["schemes"]:
            y["feas"] = feasibility(rec, y)
        x = scheme(rec)
        x["feas"] = feasibility(rec, x)                    # 앞 회차의 안을 골랐을 수도 있다
        _after_choice(rec, x)
    rec["research"] = log
    bad = [k for k, v in log.items() if not v["ok"]]
    return save(rec, "공개자료 조사" + (f"(실패: {', '.join(bad)})" if bad else ""), base)


def _held(rec, key) -> bool:
    """화면에서 근거와 함께 넣은 한도(지구단위계획 등)는 용도지역 조회값으로 바꾸지 않는다."""
    return bool((rec["limits"].get(key) or {}).get("screen"))


def _facts(rec, metrics: dict | None = None) -> dict:
    s = {k: v["value"] for k, v in rec["site"].items()}
    from .collect import region_rules
    sido = (region_rules.region_of(rec["address"]) or {}).get("sido") or rec["address"].split()[0][:2]
    f = {"sido": sido, "zones": s.get("zones"), "plans": s.get("plans"), "site_area_m2": s.get("area_m2"), "station_name": s.get("station_name"), "station_dist_m": s.get("station_dist_m"), "mode": "new",
         "existing_age_years": dt.date.today().year - int(s["existing_year"]) if s.get("existing_year") else None, "road_max_m": max([e.get("road") or 0 for e in s.get("edges") or []] or [0]) or None}
    if metrics:
        f.update(gfa_m2=metrics["gfa_total"], floors=metrics["floors"], height_m=metrics["height"], units=metrics["units"] or None, basement_floors=metrics["floors_below"], floors_total=metrics["floors"] + metrics["floors_below"])
        f["mw"] = metrics.get("mw")
    return {**f, **rec["answers"]}


def judge(rec, metrics: dict | None = None) -> dict:
    """검토 매트릭스 판정. 해당하는 항목과 확인이 필요한 항목을 rules 에, 법이 정한 한도를 돌려준다."""
    matrix = json.loads((WEB / "site_matrix.json").read_text(encoding="utf-8"))
    extra = ((rec.get("region") or {}).get("items")) or []
    matrix["items"] = matrix["items"] + [i for i in extra if i["id"] not in {x["id"] for x in matrix["items"]}]
    r = massing_js.call("rulesJudge", {"matrix": matrix, "assets": rec["plan"]["assets"], "facts": _facts(rec, metrics)})
    rec["rules"] = r["rows"]
    return r["caps"]


def limits(rec, caps: dict) -> dict:
    """배치에 쓸 한도. 용적률은 파일에 있는 값(계획·조례)과 자산에 걸리는 법정 한도 중 낮은 값, 건폐율·높이는 파일 값이 먼저다."""
    far, bcr, h, why = val(rec, "limits", "far"), val(rec, "limits", "bcr"), val(rec, "limits", "height"), []
    used = {u["k"]: u for u in caps.get("used", [])}
    if caps.get("far") and (not far or caps["far"] < far):
        if far:
            why.append(f"용적률은 파일의 {far:g}%보다 낮은 {caps['far']:g}%를 씀({used['far']['name']})")
        far = caps["far"]
    if not bcr:
        bcr = caps.get("bcr")
    elif caps.get("bcr") and caps["bcr"] < bcr:
        why.append(f"건폐율은 파일의 {bcr:g}%를 씀. 일반 기준은 {caps['bcr']:g}%라 계획 고시 확인 필요({used['bcr']['name']})")
    if h is None:
        h = caps.get("height")
    return {"far": far, "bcr": bcr, "height": h or 0, "floors": val(rec, "limits", "floors") or 0, "why": why}


def needs(rec) -> list[dict]:
    """아직 모르는 것과 확인이 필요한 것."""
    out = []
    names = {**{("site", k): v[1] for k, v in SITE_KEYS.items()}, **{("limits", k): v[1] for k, v in LIMIT_KEYS.items()}}
    for g, k in NEED:
        f = rec[g].get(k)
        if not f and k == "area_m2" and rec["site"].get("poly"):
            continue                                       # 윤곽에서 면적을 잴 수 있다
        if not f:
            out.append({"key": f"{g}.{k}", "label": names[g, k].split(" [")[0].split(" {")[0], "state": "없음", "why": "조사하거나 값을 받아야 함" + (". 없으면 높이 제한 없이 계산" if k == "height" else ". 없으면 면적만 맞춘 정사각형으로 계산" if k == "poly" else "")})
        elif f["status"] != "confirmed":
            out.append({"key": f"{g}.{k}", "label": names[g, k].split(" [")[0].split(" {")[0], "state": "확인 필요", "why": f"{f['source']}. " + (f.get("note") or "원문과 대조하기 전")})
    if rec.get("chosen"):
        out += [{"key": "chosen.incentive", "label": "인센티브 적용 여부", "state": "확인 필요", "why": n} for n in _incentive_note(rec, scheme(rec))]
        out += [{"key": "chosen.parking", "label": "법정 주차", "state": "확인 필요", "why": n} for n in _parking_note(scheme(rec))]
        out += [{"key": "chosen.escape", "label": "피난 기준", "state": "확인 필요", "why": n} for n in _escape_note(scheme(rec))]
    sm = (rec.get("land") or {}).get("summary") or {}
    if not rec["inputs"].get("land_cost") and not (sm.get("total_100m") or {}).get("base"):
        out.append({"key": "inputs.land_cost", "label": "토지비", "state": "없음", "why": "매매사례나 공시지가를 받지 못함"})
    for e in rec["evidence"]:
        if e.get("how") == "ask" or (e.get("base") is None and e.get("how") != "model"):
            out.append({"key": f"evidence.{e['key']}", "label": e["label"], "state": "없음", "why": "; ".join(e.get("missing") or [])})
    return out


# ------------------------------------------------------------------ 배치
def _site_poly(rec):
    """(윤곽, 변, 면적, 가정 문구)."""
    poly, edges, area = val(rec, "site", "poly"), val(rec, "site", "edges"), val(rec, "site", "area_m2")
    if poly:
        shape = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(poly, poly[1:] + poly[:1]))) / 2
        if not area or abs(shape / area - 1) <= 0.03:
            return poly, edges, area or shape, None
        return poly, edges, area, f"윤곽 면적 {shape:,.0f}㎡가 대지면적 {area:,.0f}㎡와 달라 확인 필요"
    if not area:
        raise ProjectError("대지면적이나 윤곽이 있어야 배치를 계산합니다")
    h = area ** 0.5 / 2
    return [[-h, -h], [h, -h], [h, h], [-h, h]], edges if edges and len(edges) == 4 else None, area, "실제 윤곽이 없어 면적만 맞춘 정사각형 대지로 계산"


def spec(rec, lim: dict, far: float | None = None) -> tuple[dict, str | None]:
    plan = rec["plan"]
    if not plan["tower"]:
        raise ProjectError(f"{plan['label']}은 아직 3차원 배치 계산이 없습니다. scale_review 도구로 규모를 보고 inputs 에 연면적을 넣어 주세요")
    if not (lim["far"] and lim["bcr"]):
        raise ProjectError("용적률과 건폐율 한도를 모릅니다. 조사를 진행하거나 limits 에 far, bcr 을 넣어 주세요")
    from .estimate.scale_review import seoul_zone_rule
    poly, edges, area, note = _site_poly(rec)
    zones = val(rec, "site", "zones") or []
    has = lambda *w: any(x in str(z) for z in zones for x in w)  # noqa: E731
    tower = {"use": plan["tower"], "maxCount": 8 if plan["tower"] == "housing" else 3}
    top = min([x for x in (lim["floors"], plan.get("max_floors")) if x] or [0])
    if top:
        tower["maxFloors"] = top
    if plan["split"]:
        tower["mix"] = [{"use": s["asset"], **({"floors": s["floors"]} if s.get("floors") else {"pct": s["share_pct"]})} for s in plan["split"] if s["asset"] != plan["main"]]
    car = val(rec, "limits", "parking_m2_per_car")
    pod = plan["podium"]
    s = {"site": {"poly": poly, "edges": edges or [], "area": area}, "mode": "new", "priority": "balance", "parkM2": {plan["tower"]: car} if car else {},
         "law": {"far": far or lim["far"], "bcr": lim["bcr"], "height": lim["height"], "daylight": has("전용주거", "일반주거"), "lat": val(rec, "site", "lat") or 37.5, "zone": seoul_zone_rule(rec["address"], zones),
                 "window": 0 if plan["tower"] != "housing" or has("일반상업", "중심상업") else 4 if has("준주거", "근린상업") else 2},
         "podium": {"use": pod["use"], "floors": pod["floors"], "fh": 4.5, "cover": lim["bcr"], "mix": pod["mix"]} if pod else {"floors": 0, "fh": 4.5}, "tower": tower}
    return s, note


def scale(pid: str, fit_business: bool = False, far_steps: list[float] | None = None, keep: int = 4, budget: int = 400) -> dict:
    """배치안 한 차수를 만들고 안마다 사업수지를 돌린다. 이익률이 가장 높은 안을 임시로 고르되, 사람이 고른 것은 아니라고 남긴다."""
    rec = load(pid)
    base, n = rec["rev"], (rec["rounds"][-1]["no"] if rec["rounds"] else 0) + 1
    lim = limits(rec, judge(rec))
    s0, note = spec(rec, lim)
    notes, jobs = [*lim["why"], *([note] if note else []), *rec["plan"]["notes"]], []
    if fit_business:
        b = {k: v["value"] for k, v in ((rec.get("business") or {}).get("values") or {}).items() if v.get("value") is not None}
        if not b:
            raise ProjectError("견줄 사업수지가 없습니다. 먼저 사업수지 엑셀을 넣어 주세요")
        d = massing_js.call("businessFit", {"spec": s0, "business": b, "site": s0["site"]["area"]})
        jobs, notes = [("사업수지에 맞춤", d["spec"])], notes + d["held"]
    else:
        steps = [min(f, lim["far"]) for f in far_steps] if far_steps else [round(lim["far"] * k, 1) for k in FAR_STEPS]
        jobs = [(f"용적률 {f:g}%", spec(rec, lim, f)[0]) for f in dict.fromkeys(steps)]
    out = []
    for j, (label, sp) in enumerate(jobs):
        r = massing_js.call("scaleSearch", {"spec": sp, "budget": budget, "keep": keep if j == 0 else 2})
        notes += [w for w in r["warn"] if w not in notes]
        for i, o in enumerate(r["options"], 1):
            if any(_same(o["metrics"], x["metrics"]) for x in out):      # 층수·이격이 먼저 걸리면 용적률을 낮춰도 같은 안이 나온다
                continue
            out.append({**o, "id": f"{n}-{len(out) + 1}", "label": label, "rank": i})
    if not out:
        raise ProjectError("조건에 맞는 배치가 없습니다. " + " ".join(notes) + " 이격, 건폐율, 층수 한도를 확인해 주세요")
    for x in out:
        x["feas"] = feasibility(rec, x)
    ok = [x for x in out if x["feas"].get("margin_pct") is not None]
    if len(ok) > 1 and max(x["feas"]["margin_pct"] for x in ok) - min(x["feas"]["margin_pct"] for x in ok) < 1:
        notes.append("안마다 이익률 차이가 1%p보다 작아 수지로는 우열이 갈리지 않음. 임시 선택은 참고용" + (". 데이터센터는 총사업비를 수전 1MW당 사례에 맞춰 건물이 작아져도 사업비가 줄지 않게 계산됨" if rec["plan"]["main"] == "datacenter" else ""))
    late = lambda x: (2 if x["metrics"].get("park_short") else 0) + (1 if x["metrics"].get("escape_short") else 0)  # noqa: E731  화면의 순서와 같다
    least = min(late(x) for x in out)
    fit = [x for x in out if late(x) == least]
    for k, why in (("park_short", "법정 주차를 도면에 그려 내지 못함"), ("escape_short", "피난 기준을 채우지 못함")):
        if ids := [x["id"] for x in out if x["metrics"].get(k)]:
            notes.append(f"{', '.join(ids)}안은 {why}. " + ("임시 선택에서 뺌" if not any(x["metrics"].get(k) for x in fit) else "계획을 다시 세워야 함"))
    ok = [x for x in ok if x in fit] or ([] if fit else ok)
    best = max(ok, key=lambda x: x["feas"]["margin_pct"]) if ok else (fit or out)[0]
    rec["rounds"] = (rec["rounds"] + [{"no": n, "at": _now(), "why": "사업수지에 맞춘 안" if fit_business else "법규 한도 안의 배치", "limits": {k: lim[k] for k in ("far", "bcr", "height", "floors")}, "notes": notes, "schemes": out}])[-KEEP_ROUNDS:]
    rec["chosen"] = {"id": best["id"], "by": "auto", "at": _now()}
    _after_choice(rec, best)
    return save(rec, f"{n}차 배치안 {len(out)}개 계산, {best['id']}안을 임시로 고름", base)


def _same(a: dict, b: dict) -> bool:
    return all(a[k] == b[k] for k in ("form", "count", "floors", "units", "cars")) and all(abs(a[k] - b[k]) < 1 for k in ("gfa_above", "gfa_total", "foot"))


def scheme(rec, sid: str | None = None) -> dict:
    sid = sid or (rec.get("chosen") or {}).get("id")
    for r in rec["rounds"]:
        for x in r["schemes"]:
            if x["id"] == sid:
                return x
    raise ProjectError(f"배치안이 없습니다: {sid}" if sid else "아직 고른 배치안이 없습니다. 먼저 배치안을 계산해 주세요")


def choose(pid: str, sid: str | None = None, drawn: dict | None = None, base_rev: int | None = None, prices: dict | None = None, limits_: dict | None = None) -> dict:
    """안을 고른다. drawn 은 화면에서 옮기거나 새로 계산한 안(MassingFlow.pack 모양)으로, 새 안으로 더해 고른다.
    prices 는 화면의 단가(save_screen 과 같은 모양). 숫자가 그대로인 자산은 전에 적은 출처를 지킨다.
    limits_ 에서는 그 안에만 걸리는 인센티브 한도만 받는다."""
    rec = load(pid)
    base = rec["rev"] if base_rev is None else base_rev
    old, new = rec.get("prices") or {}, _prices(prices)
    for a, r in new.items():
        if a in old and all(r.get(k) == old[a].get(k) for k in ("price", "cap", "occ", "build")):
            r.update({k: old[a][k] for k in ("by", "source", "url")})
    rec["prices"] = {**old, **new}
    if drawn is not None:
        x = {**_clean(drawn), **_incentive(limits_)}
        if x["metrics"]["use"] != rec["plan"]["tower"]:
            raise ProjectError("화면의 자산유형이 사업 파일과 다릅니다. 사업 파일의 자산유형을 먼저 바꿔 주세요")
        if not rec["rounds"]:
            rec["rounds"] = [{"no": 1, "at": _now(), "why": "화면에서 저장", "limits": {}, "notes": [], "schemes": []}]
        rd = rec["rounds"][-1]
        x.update(id=f"{rd['no']}-{max([int(s['id'].split('-')[1]) for s in rd['schemes']] or [0]) + 1}", label="화면에서 저장", rank=1)
        rd["schemes"].append(x)
        sid = x["id"]
    x = scheme(rec, sid)
    if not x.get("geom"):
        raise ProjectError(f"{x['id']}안은 견주기용이라 도면 자료가 없습니다. 화면에서 그 안을 고른 뒤 저장해 주세요")
    rec["chosen"] = {"id": x["id"], "by": "person", "at": _now()}
    x["feas"] = feasibility(rec, x)
    _after_choice(rec, x)
    return save(rec, f"{x['id']}안 선택, 사업수지 다시 계산", base)


INCENTIVE = "인센티브 반영"      # 화면(massing.html imArgs)이 인센티브안의 한도 출처에 붙이는 머리말


def _incentive(limits_) -> dict:
    """화면의 인센티브안이 쓴 한도. 심의 전 값이라 부지의 한도와 섞지 않는다."""
    out = {}
    for k in ("far", "bcr", "height"):
        f = (limits_ or {}).get(k)
        if isinstance(f, dict) and f.get("value") and str(f.get("source") or "").startswith(INCENTIVE):
            out[k] = {"value": _number(k, f["value"]), "source": str(f["source"])[:200], "status": "estimate"}
    return {"incentive": out} if out else {}


def _parking_note(x) -> list[str]:
    m = x["metrics"]
    return [f"{x['id']}안은 법정 주차 {m['cars']:g}대를 지하 도면에 그려 내지 못함. 주차를 충족한 안이 아니며 지하층과 주차 방식을 다시 잡아야 함"] if m.get("park_short") else []


def _mech_note(x) -> list[str]:
    kind = {"shaft": "지하 승강기식 기계주차", "mech": "기계식 주차"}.get(str(x["metrics"].get("park_kind")))
    return [f"{x['id']}안은 {kind}를 씀. 기계 설비비와 유지비는 사업수지에 넣지 않아 이익이 실제보다 높게 나올 수 있음"] if kind else []


def _escape_note(x) -> list[str]:
    m = x["metrics"]
    why = str(m.get("escape_why") or "")[:200]
    return [f"{x['id']}안은 피난 기준을 채우지 못함{f'({why})' if why else ''}. 허가를 받을 수 있는 안이 아니며 계단과 복도를 다시 잡아야 함"] if m.get("escape_short") else []


def _incentive_note(rec, x) -> list[str]:
    q = x.get("incentive")
    if not q:
        return []
    f = next(iter(q.values()))
    now = ", ".join(f"{n} {q[k]['value']:g}{u}" + (f"(기본 {val(rec, 'limits', k):g}{u})" if val(rec, "limits", k) else "") for k, n, u in (("far", "용적률", "%"), ("bcr", "건폐율", "%"), ("height", "높이", "m")) if k in q)
    return [f"{x['id']}안은 인센티브를 모두 받는 것으로 본 안임. {now}. {f['source']}. 공공에 내놓는 땅과 시설은 대지면적과 사업비에서 빼지 않아 이익이 실제보다 높게 나올 수 있음"]


def save_screen(address: str, uses, scheme_: dict, site: dict | None = None, limits_: dict | None = None, others: list[dict] | None = None, name: str | None = None, extra_addresses: list[str] | None = None,
                prices: dict | None = None, land_100m: float | None = None) -> dict:
    """규모검토 화면의 부지·한도·지금 안을 한 번에 담는다. 사업 파일이 없으면 만든다.
    화면 값은 조회·웹 조사로 찾은 것이라 '확인 필요'로 남고, 앞서 사람이 확인한 값은 덮지 않는다. others 는 견줄 안 [{label, metrics}].
    prices 는 {자산: {price, cap, occ, build, by: web|person, source, url}} 이고 senior 는 운영 입력(CARE)과 화면의 추정(guess)도 담는다, land_100m 은 사람이 화면에 넣은 토지비(억원)."""
    x = {**_clean(scheme_), **_incentive(limits_)}         # 잘못된 자료면 파일을 만들기 전에 멈춘다
    rest = [{"label": str(o.get("label") or "다른 안")[:40], "rank": i + 2, "metrics": _numbers(o.get("metrics"))} for i, o in enumerate((others or [])[:6])]
    rec, _ = open_project(address, uses, name, extra_addresses)
    base = rec["rev"]
    if prices is not None:
        rec["prices"] = _prices(prices)
    if land_100m:
        _put(rec, "inputs", "land_cost", _number("land_cost", land_100m), "규모검토 화면에서 넣은 토지비", "confirmed")
    if x["metrics"]["use"] != rec["plan"]["tower"]:
        raise ProjectError("화면의 자산유형과 배치안의 자산유형이 다릅니다. 배치를 다시 계산해 주세요")
    for k, v in (site or {}).items():
        if k in SITE_KEYS and v not in (None, "", []):
            _put(rec, "site", k, _check_site(k, v), "규모검토 화면(공공자료 조회)", "found")
    for k, f in (limits_ or {}).items():
        v = f.get("value") if isinstance(f, dict) else f
        if k not in LIMIT_KEYS or not v:
            continue
        if k in (x.get("incentive") or {}):                # 부지의 한도는 기본 한도로 둔다. 인센티브 한도는 그 안에만 붙는다
            if val(rec, "limits", k) is None and f.get("base"):
                _put(rec, "limits", k, _number(k, f["base"]), "규모검토 화면의 기본안 한도", note="화면에서 넣은 값. 원문 대조 전")
            continue
        src, url = (str(f.get("source") or "")[:120], str(f.get("url") or "")) if isinstance(f, dict) else ("", "")
        if _put(rec, "limits", k, _number(k, v), src or "규모검토 화면", "found" if src else "estimate", note="화면에서 넣은 값. 원문 대조 전" + (f" {url[:300]}" if url.startswith("https://") else "")) and src:
            rec["limits"][k]["screen"] = True
    n = (rec["rounds"][-1]["no"] if rec["rounds"] else 0) + 1
    rows = [{**x, "id": f"{n}-1", "label": "화면에서 고른 안", "rank": 1}] + [{**o, "id": f"{n}-{i}"} for i, o in enumerate(rest, 2)]
    for s in rows:
        s["feas"] = feasibility(rec, s)
    lim = {k: val(rec, "limits", k) or 0 for k in ("far", "bcr", "height", "floors")}
    rec["rounds"] = (rec["rounds"] + [{"no": n, "at": _now(), "why": "화면에서 저장", "limits": lim, "notes": list(rec["plan"]["notes"]), "schemes": rows}])[-KEEP_ROUNDS:]
    rec["chosen"] = {"id": rows[0]["id"], "by": "person", "at": _now()}
    _after_choice(rec, rows[0])
    return save(rec, f"화면에서 {rows[0]['id']}안 저장, 견줄 안 {len(rest)}개", base)


NUMBERS = ("site", "far", "bcr", "floors", "height", "gfa_above", "gfa_total", "basement", "tower_gfa", "base_gfa", "base_floors", "cars", "floors_below", "units", "unit_m2", "excl", "foot", "count", "limit_far", "limit_bcr")


def _numbers(m) -> dict:
    if not isinstance(m, dict):
        raise ProjectError("배치안 자료가 맞지 않습니다(metrics)")
    for k in NUMBERS:
        if isinstance(m.get(k), bool) or not isinstance(m.get(k), (int, float)) or not 0 <= m[k] < 1e8:
            raise ProjectError(f"배치안 자료가 맞지 않습니다({k})")
    known = asset_rules.table()["assets"]
    if m.get("use") not in known or (m.get("base_use") or "retail") not in known or m.get("form") not in FORMS:
        raise ProjectError("배치안 자료가 맞지 않습니다(용도 또는 형태)")
    for q in m.get("mix") or []:
        if not isinstance(q, dict) or q.get("use") not in known or q.get("at") not in ("tower", "podium") or not isinstance(q.get("gfa"), (int, float)):
            raise ProjectError("배치안 자료가 맞지 않습니다(mix)")
    return m


def _clean(d: dict) -> dict:
    """화면이 보낸 안에서 아는 항목만, 숫자는 숫자인지 보고 받는다."""
    try:
        m, g = _numbers(d["metrics"]), d["geom"]
        if m.get("existing"):
            raise ProjectError("기존 건물 증축안은 아직 사업수지 모델이 없어 저장하지 않습니다")
        if not g["towers"] or len(json.dumps(d)) > 3_000_000:
            raise ValueError("geom")
    except (KeyError, TypeError, ValueError) as e:
        if isinstance(e, ProjectError):
            raise
        raise ProjectError(f"배치안 자료가 맞지 않습니다({e})") from e
    return {k: d.get(k) for k in ("metrics", "parking", "checks", "wings", "forms", "region", "geom")}


# ------------------------------------------------------------------ 사업수지
PRICE = {"officetel": ("price_large_ppy", ("dev_officetel",)), "senior": ("deposit_ppy", None), "datacenter": ("price_per_mw", None), "office": ("rent_ppy", None), "hotel": ("rent_ppy", None),
         "housing": ("price", ("dev_residential",)), "retail": ("comm_price_ppy", ("dev_officetel", "dev_residential"))}      # 화면의 단가 → 모델 입력. 단위가 같은 모델에만 넣는다


NET_RENT = {"office": {"exit_cap_pct": 4.2, "occupancy_pct": 95.5}, "hotel": {"exit_cap_pct": 5.1, "occupancy_pct": 100}}      # 규모검토 화면(massing_engine.js ECON)과 같은 값


CARE = {"mgmt_fee_month": 1e5, "meal_fee_month": 1e5, "labor_pct": 100, "food_cost_pct": 100, "other_opex_pct": 100, "exit_cap_pct": 100, "move_in_pct": 100}      # 시니어 운영 입력과 상한. 공개 기준이 없어 화면에서 늘 사람이 넣는다


BUILD = {"officetel": 732, "housing": 726, "office": 1212, "hotel": 1257, "senior": 738, "retail": 740, "community": 738}      # 만원/평. 화면(massing_engine.js ECON.build)과 같은 값


def _mixed_build(plan: dict, m: dict) -> dict | None:
    """섞은 개발의 공사비 단가. 모델은 건물 전체를 오피스로 보아 비싸게 잡으므로 자산별 단가를 면적으로 가중한다(지하는 주자산 단가)."""
    rows = [(BUILD.get(q["use"]), q["gfa"]) for q in m.get("mix") or []] + ([(BUILD.get(plan["main"]), m["basement"])] if m["basement"] else [])
    if plan["sector"] != "dev_mixed" or len(rows) < 2 or any(r is None for r, _ in rows):
        return None
    return {"value": round(sum(r * a for r, a in rows) / sum(a for _, a in rows)), "note": "자산별 신축 공사비 단가(추정 — 확인 필요)를 면적으로 가중", "source": "default"}


def _mixed_sale_price(rec, m: dict) -> dict | None:
    """섞은 분양 자산의 단가를 계약면적 평당 하나로. 오피스텔은 전용평, 상업시설은 계약평 단가라 매출을 먼저 더한 뒤 면적으로 나눈다. 하나라도 모르면 None."""
    prices, sold, won, by = rec.get("prices") or {}, asset_rules.table()["assets"], 0.0, set()
    above = m["tower_gfa"] + m["base_gfa"]
    rows = [q for q in m.get("mix") or [] if sold[q["use"]].get("deal") == "sale" or (q["use"] == "retail" and q["at"] == "podium")]
    area = sum(q["gfa"] for q in rows) * (1 + m["basement"] / above) if above else 0
    for q in rows:
        p = prices.get(q["use"])
        if not p or not p.get("price") or q["use"] not in ("officetel", "retail"):
            return None
        won += p["price"] * (q["excl"] if q["use"] == "officetel" else q["gfa"] * (1 + m["basement"] / above))
        by.add(p["by"])
    return {"value": round(won / area, 1), "note": "자산별 단가로 낸 분양 매출 ÷ 분양 계약면적", "source": "person" if by == {"person"} else "evidence"} if area else None


def _screen_prices(rec, m: dict, by: str) -> dict:
    """화면에서 온 단가를 이 사업의 모델 입력으로. by: web 웹에서 찾은 시세 | person 사람이 넣은 값."""
    from . import sectors
    from .model import MODELS
    plan, out = rec["plan"], {}
    spec = MODELS[sectors.get(plan["sector"]).model].SPEC
    for a, q in (rec.get("prices") or {}).items():
        if a == "senior" == plan["main"] and by == "web":
            out.update({k: {"value": g["value"], "note": f"추정 — 확인 필요. {g['source']}, 범위 {g['low']:g}~{g['high']:g} {g['url']}".strip(), "source": "evidence"}
                        for k, g in (q.get("guess") or {}).items() if k in spec})
        if a == "senior" == plan["main"] and by == "person":       # 보증금이 웹 시세여도 운영 입력은 사람 값이다
            out.update({k: {"value": q[k], "note": "규모검토 화면에서 넣은 운영 가정", "source": "person"} for k in CARE if k in q and k in spec})
        if q["by"] != by:
            continue
        key, only = PRICE[a]
        if a == "housing":
            key = "price_large_ppy" if m["unit_m2"] > 85 else "price_small_ppy"
        rows = [(key, "price")] if only is None or plan["sector"] in only else []
        if a == plan["main"]:
            rows += [("exit_cap_pct", "cap"), ("occupancy_pct", "occ"), ("construction_ppy", "build")]
        for k, f in rows:
            if q.get(f) and k in spec:
                out[k] = {"value": q[f], "note": q["source"] + (f" {q['url']}" if q.get("url") else ""), "source": "person" if by == "person" else "evidence"}
        if a == plan["main"] and a in NET_RENT and q.get("price"):       # 화면의 임대료는 관리비와 운영비를 뺀 실질임대료다
            net = {**NET_RENT[a], "mgmt_ppy": 0, "opex_ppy": 0}
            for k, v in net.items():
                if k in spec and k not in out:
                    out[k] = {"value": v, "note": "규모검토 화면과 같은 기본값(서울 공개 통계). 다른 지역이면 바꿔야 함" if k in NET_RENT[a] else "실질임대료에 이미 반영한 것으로 봄", "source": "default"}
    if plan["sector"] == "dev_mixed":
        one = _mixed_sale_price(rec, m)
        if one and (one["source"] == "person") == (by == "person"):
            out["sale_price_ppy"] = one
    return out


def _guess(g) -> dict:
    """화면이 공개 자료로 추정한 시니어 운영 값. 운영비 비율과 매각 Cap 은 국내 공개 자료가 없어 받지 않는다."""
    out = {}
    for k in ("mgmt_fee_month", "meal_fee_month", "move_in_pct"):
        q = g.get(k) if isinstance(g, dict) else None
        if isinstance(q, dict) and q.get("value") is not None:
            v = _number(k, q["value"], 0, CARE[k])
            url = str(q.get("url") or "")
            out[k] = {"value": v, **{n: _number(k, q[n], 0, CARE[k]) if q.get(n) else v for n in ("low", "high")},
                      "source": str(q.get("source") or "공개 자료")[:200], "url": url[:300] if url.startswith("https://") else ""}
    return out


def _prices(p) -> dict:
    out = {}
    for a, q in (p or {}).items():
        if a not in PRICE or not isinstance(q, dict):
            continue
        row = {k: _number(k, q[k], 0, 1e6) for k in ("price", "cap", "occ", "build") if q.get(k)}
        if a == "senior":
            row.update({k: 0.0 if k != "exit_cap_pct" and q[k] in (0, "0") else _number(k, q[k], 0, top)      # 매각 Cap 말고는 0도 뜻이 있는 값
                        for k, top in CARE.items() if q.get(k) not in (None, "")})
            if _guess(q.get("guess")):
                row["guess"] = _guess(q["guess"])
        if row:
            url = str(q.get("url") or "")
            out[a] = {**row, "by": "person" if q.get("by") == "person" else "web", "source": str(q.get("source") or "규모검토 화면의 단가")[:200], "url": url[:300] if url.startswith("https://") else ""}
    return out


def assumptions(rec, x: dict) -> dict:
    """사업수지 가정 {이름: {value, note, source}}. 우선순위: 사람이 준 값 > 고른 배치안 > 근거 있는 추정 > 분석 기본값(나머지는 estimator 가 채움)."""
    plan, m = rec["plan"], x["metrics"]
    out = {k: {"value": v, "note": why, "source": "default"} for k, (v, _u, why) in plan["defaults"].items()}
    land = (rec.get("land") or {}).get("summary") or {}
    tot = land.get("total_100m") or {}
    if tot.get("base"):
        out["land_cost"] = {"value": round(tot["base"], 1), "note": f"토지 시세 추정 {tot['low']:,.0f}~{tot['high']:,.0f}억원의 가운데. {land.get('verdict') or ''}".strip(), "source": "evidence"}
    if val(rec, "site", "official_won_m2"):
        out["land_price_krw_m2"] = {"value": val(rec, "site", "official_won_m2"), "note": rec["site"]["official_won_m2"]["source"], "source": "evidence"}
    if _mixed_build(plan, m):
        out["construction_ppy"] = _mixed_build(plan, m)
    out.update(_screen_prices(rec, m, "web"))
    if plan["main"] == "datacenter":
        c, p = asset_inputs.dc_capacity(m["gfa_total"], rec["address"], val(rec, "limits", "grid_mw")), asset_inputs.dc_price(rec["address"])
        out["capacity_mw"] = {"value": c["base"], "note": f"수전용량 기준. {c['method']}: {c['binding']}에서 멈춤", "source": "evidence"}
        out["price_per_mw"] = {"value": p["base"], "note": f"수전 1MW당. {p['method']} {p['n']}건({p['low']:g}~{p['high']:g})", "source": "evidence"}
    for e in rec["evidence"]:
        if e.get("key") == "sale_price_ppy" and e.get("base"):
            v = {"value": e["base"], "note": f"{e['method']} {e['n']}건, 전용평당", "source": "evidence"}
            if plan["main"] == "officetel" and plan["sector"] == "dev_officetel":
                out["price_large_ppy"] = v
            elif plan["main"] == "housing" and plan["sector"] == "dev_residential":      # 이 모델의 단가는 공급면적 평당이다
                out["price_large_ppy" if m["unit_m2"] > 85 else "price_small_ppy"] = {**v, "value": round(e["base"] * 0.75), "note": v["note"] + " × 전용률 75%"}
    out.update(_screen_prices(rec, m, "person"))
    out.update({k: {"value": v, "note": f"규모검토 {x['id']}안: {why}", "source": "scale"} for k, (v, why) in asset_rules.model_inputs(plan, m).items()})
    out.update({k: {"value": f["value"], "note": f.get("note") or f["source"], "source": "person"} for k, f in rec["inputs"].items()})
    return out


def _run_model(rec, a: dict) -> tuple[dict, list[str]]:
    from . import cli, sectors
    from .deal import Deal
    from .estimate import estimator
    from .model import MODELS, run_model
    import yaml
    sector = rec["plan"]["sector"]
    spec_ = MODELS[sectors.get(sector).model].SPEC
    d = Deal({"meta": {"deal_id": rec["id"], "sector": sector, "address": rec["address"]}})
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "assumptions.yaml").write_text(yaml.safe_dump({"assumptions": {k: v for k, v in a.items() if k in spec_}}, allow_unicode=True), encoding="utf-8")
        cli.apply_inputs(d, Path(tmp), log=lambda *_: None)
    estimator.run(d)
    run_model(d)
    miss = (d.meta.get("model") or {}).get("missing_inputs") or []
    blank = lambda n: d.get(f"assumptions.{n}").is_blank and d.get(f"estimates.{n}").is_blank  # noqa: E731
    left = [f"{spec_[n][2].split('(')[0]}를 몰라 저층 상업시설 매출을 0원으로 계산함(실제보다 이익이 낮게 나옴)" for n in ("comm_price_ppy",)
            if n in spec_ and not blank("comm_area_py") and blank(n)]
    r = {k: d.val(p) for k, p in (("profit", "returns.profit"), ("margin_pct", "returns.margin_pct"), ("equity_irr_pct", "returns.equity_irr_pct"), ("project_irr_pct", "returns.project_irr_pct"),
                                  ("tdc", "cost.tdc"), ("land", "cost.land"), ("construction", "cost.construction"), ("revenue", "revenue.total"), ("land_breakeven", "cost.land_breakeven"))}
    if left:
        r["left_out"] = left
    return r, [spec_[n][2] if n in spec_ else n for n in miss]


def equipment_gap(rec, a: dict) -> dict | None:
    """데이터센터: 모델 공사비에는 전용설비·수전 공사가 없다. 공개 사례의 MW당 총사업비에 총사업비가 맞도록 차액을 기타 사업비로 넣는다."""
    if rec["plan"]["main"] != "datacenter" or "other_dev_cost" in rec["inputs"] or not a.get("land_cost"):
        return None
    c = asset_inputs.dc_cost(rec["address"])
    # 사례에 든 토지비는 시세 추정이나 공시지가로 본다. 사람이 다른 토지비를 넣으면 그만큼 이익이 달라져야 한다
    ref = (((rec.get("land") or {}).get("summary") or {}).get("total_100m") or {}).get("base") or ((val(rec, "site", "official_won_m2") or 0) * a["site_area_m2"]["value"] / 1e8)
    if ref:
        a = {**a, "land_cost": {**a["land_cost"], "value": round(ref, 1)}}
    goal, x = a["capacity_mw"]["value"] * c["base"], 0.0
    for _ in range(6):                    # 차액을 넣으면 금융비도 늘어 몇 번 맞춘다
        r, miss = _run_model(rec, {**a, "other_dev_cost": {"value": round(x, 1)}} if x else a)
        if miss or r["tdc"] is None:
            return None
        gap = goal - r["tdc"]
        if abs(gap) < 1:
            break
        x += gap * 0.9
        if x <= 0:
            return None
    return {"value": round(x, 1), "note": f"전용설비·수전 공사 몫. 공개 사례 {c['n']}건의 수전 1MW당 총사업비 {c['base']:g}억원에 총사업비를 맞춘 차액", "source": "evidence"}


def feasibility(rec, x: dict) -> dict:
    """안 하나의 사업수지 요약과 쓴 가정."""
    a = assumptions(rec, x)
    gap = equipment_gap(rec, a)
    if gap:
        a["other_dev_cost"] = gap
    try:
        r, miss = _run_model(rec, a)
    except (SystemExit, ValueError, ZeroDivisionError) as e:
        r, miss = {}, [str(e)[:200]]
    return {**r, "missing": miss, "inputs": a}


def business(pid: str, sheets: list[dict], name: str = "사업수지") -> dict:
    """사업수지 엑셀(시트별 값)에서 면적·금액을 찾아 고른 안과 견준다. 단위를 모르는 금액은 비운다."""
    rec = load(pid)
    base, got = rec["rev"], massing_js.call("businessRead", {"sheets": sheets})
    if not got["values"]:
        raise ProjectError("엑셀에서 아는 이름의 항목을 찾지 못했습니다(연면적, 용적률, 토지비, 공사비, 매출 등)")
    rec["business"] = {"name": name, "at": _now(), "values": got["values"], "conflicts": got["conflicts"]}
    if rec.get("chosen"):
        _after_choice(rec, scheme(rec))
    return save(rec, f"{name}에서 {len(got['values'])}개 항목을 읽음", base)


def read_xlsx(raw: bytes) -> list[dict]:
    import io
    from openpyxl import load_workbook
    if len(raw) > 10_000_000:
        raise ProjectError("엑셀 파일이 너무 큽니다(10MB 초과)")
    wb = load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
    plain = lambda v: v if v is None or isinstance(v, (int, float, str)) and not isinstance(v, bool) else str(v)  # noqa: E731
    return [{"name": ws.title, "rows": [[plain(c) for c in row[:120]] for row in ws.iter_rows(max_row=3000, values_only=True)]} for ws in wb if ws.sheet_state == "visible"]


def gaps(rec, x: dict) -> list[dict]:
    """고른 안과 받은 사업수지의 차이."""
    b = {k: v["value"] for k, v in ((rec.get("business") or {}).get("values") or {}).items() if v.get("value") is not None}
    if not b:
        return []
    m, f = x["metrics"], x.get("feas") or {}
    a = {"site": m["site"], "gfaAbove": m["gfa_above"], "gfaTotal": m["gfa_total"], "far": m["far"], "bcr": m["bcr"], "floors": m["floors"], "below": m["floors_below"], "units": m["units"] or None, "excl": m["excl"], "cars": m["cars"],
         "retail": m["base_gfa"] if m.get("base_use") == "retail" else None, "mw": ((f.get("inputs") or {}).get("capacity_mw") or {}).get("value"), "land": f.get("land"), "build": f.get("construction"), "revenue": f.get("revenue"), "cost": f.get("tdc"), "profit": f.get("profit")}
    lim = rec["rounds"][-1]["limits"]
    return massing_js.call("businessCompare", {"scale": a, "business": b, "limits": {k: lim[k] for k in ("far", "bcr", "floors") if lim.get(k)}})


def _after_choice(rec, x):
    m = dict(x["metrics"], mw=((x.get("feas") or {}).get("inputs", {}).get("capacity_mw") or {}).get("value"))
    judge(rec, m)                              # 규모를 알아야 정해지는 항목(영향평가 등)까지 다시 판정
    rec["gaps"] = gaps(rec, x)


def fingerprint(rec) -> str:
    """IM 숫자를 정하는 값들의 지문. 달라지면 예전 IM 은 낡은 것이다."""
    x = scheme(rec)
    return hashlib.sha256(json.dumps([x["id"], x["metrics"], assumptions(rec, x), rec["name"], rec["plan"]["sector"]], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def im_state(rec) -> str:
    if not rec.get("im"):
        return "아직 만들지 않음"
    return "최신" if rec.get("chosen") and rec["im"]["print"] == fingerprint(rec) else "다시 만들어야 함(IM 을 만든 뒤 배치안이나 가정이 바뀜)"


def im_inputs(rec) -> tuple[dict, dict]:
    """(make_im 에 넣을 가정, deal.meta['massing'] 에 넣을 배치안)."""
    x = scheme(rec)
    a = {k: v for k, v in assumptions(rec, x).items()}
    gap = equipment_gap(rec, a)
    if gap:
        a["other_dev_cost"] = gap
    rd = next(r for r in rec["rounds"] if x in r["schemes"])
    _p, _e, _a, guess = _site_poly(rec)
    others = sorted((s for s in rd["schemes"] if s is not x), key=lambda s: -((s["feas"] or {}).get("margin_pct") if (s["feas"] or {}).get("margin_pct") is not None else -1e9))[:4]
    row = lambda s: {"id": s["id"], "label": s["label"], "metrics": s["metrics"], "feas": {k: (s["feas"] or {}).get(k) for k in ("profit", "margin_pct", "equity_irr_pct")}}  # noqa: E731
    return a, {"id": x["id"], "by": rec["chosen"]["by"], "uses": rec["plan"]["label"], "metrics": x["metrics"], "parking": x["parking"], "checks": [_power(c, a) for c in x["checks"]], "geom": x["geom"], "options": [row(x)] + [row(s) for s in others],
               "limits": {k: {**(rec["limits"].get(k) or {}), "value": rd["limits"].get(k), **((x.get("incentive") or {}).get(k) or {})} for k in ("far", "bcr", "height", "floors")}, "notes": _parking_note(x) + _mech_note(x) + _escape_note(x) + _incentive_note(rec, x) + rd["notes"] + ((x.get("feas") or {}).get("left_out") or []), "guess": guess, "split": rec["plan"]["split"], "podium": rec["plan"]["podium"],
               "asks": [r["name"] for r in rec["rules"] if r["status"] == "ask" and r["kind"] != "incentive"]}


def _power(c: dict, a: dict) -> dict:
    """배치 엔진은 연면적으로만 전력을 어림한다. 사업수지에 쓴 수전용량이 있으면 그 값으로 적는다."""
    mw = (a.get("capacity_mw") or {}).get("value")
    if "전력계통" not in c["name"] or mw is None:
        return c
    return {**c, "text": f"사업수지에 쓴 수전 {mw:g}MW, 기준 10MW. 한전 공급 가능 용량 회신 필요"} if mw >= 10 else {**c, "level": "ask", "text": f"수전 {mw:g}MW, 기준 10MW 미만"}


def summary(rec) -> dict:
    """대화와 화면에 보여 줄 요약(좌표는 뺀다)."""
    head = lambda s: {"id": s["id"], "label": s["label"], **{k: (round(v, 1) if isinstance(v, float) else v) for k, v in s["metrics"].items() if k in ("form", "count", "floors", "floors_below", "height", "far", "bcr", "gfa_above", "gfa_total", "units", "cars") or k in ("park_short", "escape_short") and v},  # noqa: E731
                      **{k: (s.get("feas") or {}).get(k) for k in ("revenue", "tdc", "profit", "margin_pct", "equity_irr_pct", "missing", "left_out") if k != "left_out" or (s.get("feas") or {}).get(k)}}
    rd = rec["rounds"][-1] if rec["rounds"] else None
    x = scheme(rec) if rec.get("chosen") else None
    return {"id": rec["id"], "rev": rec["rev"], "name": rec["name"], "address": rec["address"], "extra_addresses": rec["extra_addresses"], "uses": rec["plan"]["label"], "plan": {k: rec["plan"][k] for k in ("main", "uses", "podium", "split")}, "sector": rec["plan"]["sector"],
            "site": {k: v for k, v in rec["site"].items() if k not in ("poly", "edges")} | ({"poly": {**rec["site"]["poly"], "value": f"꼭짓점 {len(rec['site']['poly']['value'])}개"}} if rec["site"].get("poly") else {}), "limits": rec["limits"],
            "inputs": rec["inputs"], "research": rec["research"], "needs": needs(rec), "rules": [{k: r[k] for k in ("id", "status", "name", "gives", "kind")} for r in rec["rules"]],
            "round": {"no": rd["no"], "limits": rd["limits"], "notes": rd["notes"], "schemes": [head(s) for s in rd["schemes"]]} if rd else None,
            "chosen": {**rec["chosen"], **head(x), "inputs": x["feas"]["inputs"]} if x else None, "gaps": rec.get("gaps") or [], "business": {k: rec["business"][k] for k in ("name", "at", "conflicts")} if rec.get("business") else None,
            "im": {**(rec["im"] or {}), "state": im_state(rec)}, "history": rec["history"][-15:]}
