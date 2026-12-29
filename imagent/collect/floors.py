"""복합건물(op_mixed): 건축물대장 층별개요로 용도별 면적을 나눈다.

- 층마다 주용도·기타용도로 오피스·근생·판매(리테일)·주거·숙박·기타·공용(주차·기계실 등)을 가른다.
- 공용 면적은 임대 용도 면적 비율로 나눠 더한다. 실물 모델의 임대면적이 연면적(공용 배분 계약면적) 기준이라서다
  (리서치사 임대안내문의 층별 임대면적 합계 ≈ 연면적, estimator.nla_from_register 와 같은 기준).
- 숫자를 지어내지 않는다: 층별개요를 못 받으면 빈칸, 용도를 못 가르면 '기타'.
"""
from __future__ import annotations

from ..facts import Fact
from . import apis
from .http import CollectError

M2_PER_PY = apis.M2_PER_PY
SEGS = {"office": "오피스", "retail": "근생·판매", "residential": "주거", "hotel": "숙박", "other": "기타 용도"}
ORDER = ("office", "retail", "residential", "hotel", "other")
COMMON_KW = ("주차", "기계", "전기실", "발전", "계단", "공용", "물탱크", "저수조", "펌프", "방재", "승강기", "엘리베이터",
             "피트", "덕트", "관리실", "관리사무", "경비", "옥탑", "코어", "복도", "로비", "화장실", "변전", "보일러", "공조",
             "창고", "통신실", "중앙감시", "쓰레기")
LEASE_KW = ("사무", "업무", "근린", "소매", "음식", "판매", "점포", "상가", "학원", "의원", "병원", "주택", "오피스텔",
            "아파트", "호텔", "객실", "숙박", "휴게음식", "일반음식", "체육", "운동", "금융", "은행")
RETAIL_USES = ("근린생활", "판매", "문화및집회", "운동", "위락")
RETAIL_KW_ETC = ("근린", "판매", "소매", "음식", "점포", "상가", "은행", "금융", "의원", "학원", "카페", "식당", "매장", "휴게")
RES_ETC = ("오피스텔", "아파트", "다세대", "다가구", "연립", "주택", "기숙사")
TOL = 0.05          # 층별 합계와 표제부 연면적 차이 경고(5%)


CATEGORY_WORDS = ("업무시설", "제1종", "제2종", "근린생활시설", "판매시설", "문화및집회시설", "운동시설")


def _is_common(text: str) -> bool:
    """주차·기계실 등 공용 — 대분류 이름(업무시설 등)은 빼고 세부 용도 글만 본다."""
    detail = text
    for w in CATEGORY_WORDS:
        detail = detail.replace(w, " ")
    return any(k in text for k in COMMON_KW) and not any(k in detail for k in LEASE_KW)


def classify(use: str, etc: str) -> str:
    """층 한 줄 → office·retail·residential·hotel·other·common.

    대장의 주용도 칸은 '업무시설'(대분류)일 때도, '사무소'·'일반음식점'(세부 용도)일 때도 있고
    기타용도 칸이 대분류를 적기도 한다 — 두 칸을 함께 본다."""
    u, e = (use or "").strip(), (etc or "").strip()
    t = f"{u} {e}"
    if "숙박" in t or "호텔" in t or "객실" in t:
        return "hotel"
    if "공동주택" in t or "단독주택" in t or any(k in t for k in RES_ETC) and not _is_common(e):
        return "residential"
    if "자동차관련" in t:
        return "common"
    if "업무" in t:
        return "common" if _is_common(t) else "office"
    if any(k in t for k in RETAIL_USES):
        return "common" if _is_common(t) else "retail"
    if _is_common(t):
        return "common"
    if "사무" in t or ("오피스" in t and "오피스텔" not in t):
        return "office"
    # 주용도 칸이 대분류(…시설)가 아니면 세부 용도 글(일반음식점·소매점 등)로 근생 여부를 가른다
    if not u.endswith("시설") and any(k in t for k in RETAIL_KW_ETC):
        return "retail"
    return "other"


def _label(r: dict) -> str:
    n = r.get("floor_no")
    n = int(n) if isinstance(n, (int, float)) else None
    if r.get("kind_cd") == "10" or "지하" in (r.get("kind") or ""):
        return f"B{n}" if n else (r.get("floor_name") or "지하")
    if r.get("kind_cd") == "30" or "옥탑" in (r.get("kind") or ""):
        return "PH"
    return f"{n}F" if n else (r.get("floor_name") or "-")


def _floor_key(lbl: str):
    if lbl.startswith("B") and lbl[1:].isdigit():
        return (0, -int(lbl[1:]))
    if lbl.endswith("F") and lbl[:-1].isdigit():
        return (1, int(lbl[:-1]))
    return (2, 0)


def compact(labels: list[str]) -> str:
    """['B2','B1','1F','2F','3F','5F'] → 'B2~B1, 1~3F, 5F'."""
    ks = sorted(set(labels), key=_floor_key)
    out, run = [], []

    def flush():
        if not run:
            return
        if len(run) == 1:
            out.append(run[0])
        elif run[0].startswith("B"):
            out.append(f"{run[0]}~{run[-1]}")
        else:
            out.append(f"{run[0][:-1]}~{run[-1]}")
        run.clear()
    prev = None
    for lb in ks:
        k = _floor_key(lb)
        if run and prev is not None and k[0] == prev[0] < 2 and k[1] == prev[1] + 1:
            run.append(lb)
        else:
            flush()
            run.append(lb)
        prev = k
    flush()
    return ", ".join(out)


def split(rows: list[dict]) -> dict:
    """층 행 → 용도별 면적(공용 배분 전·후)."""
    own: dict[str, float] = {}
    floors: dict[str, list[str]] = {}
    floor_m2: dict[str, dict[str, float]] = {}
    common, common_floors = 0.0, []
    other_uses: dict[str, float] = {}
    for r in rows:
        a = r.get("area")
        if not isinstance(a, (int, float)) or a <= 0:
            continue
        k = classify(r.get("use"), r.get("etc_use"))
        if k == "common":
            common += a
            common_floors.append(_label(r))
        else:
            own[k] = own.get(k, 0.0) + a
            floors.setdefault(k, []).append(_label(r))
            fm = floor_m2.setdefault(k, {})
            fm[_label(r)] = fm.get(_label(r), 0.0) + a
            if k == "other":
                t = " / ".join(x for x in ((r.get("use") or "").strip(), (r.get("etc_use") or "").strip()) if x) or "(용도 없음)"
                other_uses[t] = other_uses.get(t, 0.0) + a
    lease = sum(own.values())
    segs = []
    for k in ORDER:
        if own.get(k):
            alloc = common * own[k] / lease if lease else 0.0
            segs.append({"key": k, "label": SEGS[k], "own_m2": own[k], "common_m2": alloc, "m2": own[k] + alloc,
                         "share_pct": own[k] / lease * 100, "floors": compact(floors[k]),
                         "floor_m2": dict(sorted(floor_m2[k].items(), key=lambda kv: _floor_key(kv[0])))})
    return {"segments": segs, "common_m2": common, "common_floors": compact(common_floors),
            "total_m2": lease + common, "lease_m2": lease,
            "other_uses": sorted(other_uses.items(), key=lambda kv: -kv[1])}


def collect(deal, c, pnus: list[str], status: dict) -> dict | None:
    rows, src = [], None
    for pn in pnus or []:
        try:
            got, src = apis.building_floors(c, pn)
            if not got and pn[15:19] != "0000":        # 부속지번이면 본번 대장에 오른 경우가 많다
                got, src = apis.building_floors(c, pn[:15] + "0000")
                if got:
                    src.title = f"건축HUB 건축물대장 층별개요(본번 {int(pn[11:15])})"
            rows += got
        except CollectError as e:
            status["floors"] = str(e)[:200]
            deal.review.append({"path": "tables.floor_uses", "kind": "수집",
                                "reason": f"건축물대장 층별개요를 못 받음({e}) — 용도별 면적을 넣어야 복합건물 계산이 됨"})
            return None
    if not rows:
        status["floors"] = "층별개요 없음"
        deal.review.append({"path": "tables.floor_uses", "kind": "수집",
                            "reason": "건축물대장 층별개요가 비어 있음 — 가정 입력에 용도별 임대면적(오피스·근생 등)을 넣어야 복합건물 계산이 됨"})
        return None
    deal.add_source(src)
    sp = split(rows)
    status["floors"] = "ok"
    seg_rows = []
    for s in sp["segments"]:
        py = round(s["m2"] / M2_PER_PY, 1)
        note = (f"층별개요 {s['label']} 층({s['floors']}) {s['own_m2']:,.1f}㎡ + 공용 {s['common_m2']:,.1f}㎡ 배분"
                f"(주차·기계실 등 공용 {sp['common_m2']:,.1f}㎡를 용도 면적 비율 {s['share_pct']:.1f}%로 나눔) ÷ 3.3058"
                " — 실제 임대면적은 면적표로 확인")
        deal.set(f"building.seg_{s['key']}_area_py", Fact.model(py, "평", ["tables.floor_uses"], note))
        seg_rows.append({"use": s["label"], "floors": s["floors"],
                         "own": Fact(round(s["own_m2"], 1), "㎡", src.id, src.as_of, "api"),
                         "common": Fact.model(round(s["common_m2"], 1), "㎡", ["tables.floor_uses"], "공용 면적 배분"),
                         "py": Fact.model(py, "평", ["tables.floor_uses"]),
                         "share": Fact.model(round(s["share_pct"], 1), "%", ["tables.floor_uses"], "공용 제외 용도 면적 비중")})
    if sp["common_m2"]:
        seg_rows.append({"use": "공용(배분 대상)", "floors": sp["common_floors"],
                         "own": Fact(round(sp["common_m2"], 1), "㎡", src.id, src.as_of, "api"),
                         "common": Fact.model(round(-sp["common_m2"], 1), "㎡", ["tables.floor_uses"], "용도별로 배분"),
                         "py": Fact.model(0.0, "평", ["tables.floor_uses"]), "share": Fact.model(None, "%", ["tables.floor_uses"])})
    deal.set_table("floor_uses", "층별 용도별 면적(건축물대장 층별개요)", [
        {"key": "use", "label": "용도"}, {"key": "floors", "label": "층", "w": 1.6},
        {"key": "own", "label": "층 면적(㎡)", "fmt": ",.1f"}, {"key": "common", "label": "공용 배분(㎡)", "fmt": ",.1f"},
        {"key": "py", "label": "임대면적(평)", "fmt": ",.1f"}, {"key": "share", "label": "비중(%)", "fmt": ".1f"}],
        seg_rows, unit="㎡, 평, %",
        note="공용(주차·기계실·계단 등)은 임대 용도 면적 비율로 나눠 더함 — 연면적 기준 계약면적과 같은 방식")
    deal.meta["floor_uses"] = {"segments": [s["key"] for s in sp["segments"]], "total_m2": round(sp["total_m2"], 1),
                               "common_m2": round(sp["common_m2"], 1), "rows": len(rows),
                               "floor_m2": {s["key"]: {lb: round(a, 1) for lb, a in s["floor_m2"].items()} for s in sp["segments"]}}
    if sp["other_uses"]:
        top = ", ".join(f"{t} {a:,.0f}㎡" for t, a in sp["other_uses"][:4])
        deal.review.append({"path": "tables.floor_uses", "kind": "검토",
                            "reason": f"'기타 용도'로 묶인 층의 대장 용도: {top} — 오피스·근생 등이면 가정 입력의 용도별 임대면적으로 고쳐 넣을 것"})
    tot = sum((r["tot_area"].value for r in (deal.table("existing_buildings") or {}).get("rows") or []
               if isinstance(r.get("tot_area"), Fact) and r["tot_area"].value), 0.0)
    if tot and abs(sp["total_m2"] / tot - 1) > TOL:
        deal.review.append({"path": "tables.floor_uses", "kind": "검토",
                            "reason": f"층별개요 면적 합 {sp['total_m2']:,.1f}㎡가 표제부 연면적 {tot:,.1f}㎡와 "
                                      f"{(sp['total_m2'] / tot - 1) * 100:+.1f}% 다름 — 동·층 누락 또는 면적제외 층 확인"})
    return sp
