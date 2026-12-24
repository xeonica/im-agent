"""실사(DD) 체크리스트 — 공공 API 로 이미 수집한 값만 '확인됨'으로 적고, 나머지는 '확인 필요'.

- 자동으로 잡는 것: 용도지역(토지특성), 토지이용계획 지역·지구와 저촉 여부, 규제성 지역·지구(문화재·군사·비행·교육환경 등),
  기존 건축물(건축물대장 표제부), 위반건축물 표시(값이 들어온 경우), 정비계획·지구단위 고시, 공시지가.
- 유료·로그인·개인정보 자료(등기부등본, 토지대장 소유자, 임대차계약서 등)는 조회하지 않고 '확인 필요'로 남긴다.
"""
from __future__ import annotations

from ..facts import Fact

OK, NEED, NA = "확인됨", "확인 필요", "해당 없음"
# 토지이용계획 지역·지구 이름에 이 말이 들어가면 개발·매입에 제약이 되는 규제로 본다.
REG_WORDS = ("문화재", "문화유산", "군사", "비행", "고도", "교육환경", "상대보호", "절대보호", "개발제한",
             "경관", "소음", "하천", "도로구역", "철도보호", "상수원", "자연환경보전")


def _rows(deal, name):
    return (deal.table(name) or {}).get("rows") or []


def _val(cell):
    return cell.value if isinstance(cell, Fact) else cell


def _model(v, inputs, unit=None):
    return Fact.model(v, unit, inputs)


def build(deal, kind):
    rows = []

    def add(area, item, result, basis, status):
        rows.append({"area": area, "item": item, "result": result, "basis": basis, "status": status})

    # 1) 용도지역
    parcels = _rows(deal, "parcels")
    zones = sorted({str(_val(r.get("zoning"))) for r in parcels if _val(r.get("zoning"))})
    if zones:
        add("토지", "용도지역", _model(" · ".join(zones), [f"tables.parcels[{i}].zoning" for i in range(len(parcels))]),
            "브이월드 토지특성", OK)
    else:
        add("토지", "용도지역", Fact.blank(note="토지특성 미수집"), "브이월드 토지특성", NEED)

    # 2) 공시지가
    prices = [_val(r.get("price")) for r in parcels if _val(r.get("price")) is not None]
    if parcels and len(prices) == len(parcels):
        add("토지", "공시지가 조회 필지 수", _model(len(prices), ["tables.parcels"], "필지"), "브이월드 토지특성", OK)
    else:
        add("토지", "공시지가 조회 필지 수", Fact.blank(unit="필지", note="일부 필지 빈칸"), "브이월드 토지특성", NEED)

    # 3) 토지이용계획 · 규제성 지역·지구
    uses = _rows(deal, "land_use_plan")
    names = [str(_val(u.get("name")) or "") for u in uses]
    conflict = sorted({n for n, u in zip(names, uses) if "저촉" in str(u.get("relation") or "")})
    regs = sorted({n for n in names if any(w in n for w in REG_WORDS)})
    if uses:
        add("도시계획", "저촉 지역·지구", _model(" · ".join(conflict) if conflict else "저촉 표시 없음", ["tables.land_use_plan"]),
            "브이월드 토지이용계획", OK)
        add("도시계획", "규제성 지역·지구(문화재·군사·비행·교육환경 등)",
            _model(" · ".join(regs) if regs else "목록에 없음", ["tables.land_use_plan"]), "브이월드 토지이용계획", OK)
    else:
        add("도시계획", "저촉 지역·지구", Fact.blank(note="토지이용계획 미수집"), "브이월드 토지이용계획", NEED)
        add("도시계획", "규제성 지역·지구(문화재·군사·비행·교육환경 등)", Fact.blank(note="토지이용계획 미수집"),
            "브이월드 토지이용계획", NEED)

    # 4) 정비계획·지구단위 고시 (개발)
    if kind == "development":
        f = deal.get("planning.notice_no")
        if not f.is_blank:
            add("도시계획", "정비계획·지구단위 고시", _model(f.value, ["planning.notice_no"]), "고시문", OK)
        else:
            add("도시계획", "정비계획·지구단위 고시", Fact.blank(note="고시 미확인"), "지자체 고시", NEED)

    # 5) 건축물
    blds = _rows(deal, "existing_buildings")
    if blds:
        add("건축물", "건축물대장 표제부 동 수", _model(len(blds), ["tables.existing_buildings"], "동"), "건축HUB 건축물대장", OK)
    else:
        add("건축물", "건축물대장 표제부 동 수", Fact.blank(unit="동", note="건축물대장 미수집 또는 나대지"),
            "건축HUB 건축물대장", NEED)
    viol = deal.get("building.violation")
    if not viol.is_blank:
        add("건축물", "위반건축물 표시", _model("있음" if viol.value else "없음", ["building.violation"]), "건축물대장", OK)
    else:
        add("건축물", "위반건축물 표시", Fact.blank(note="자동 조회 항목 아님"), "세움터 건축물대장 열람", NEED)
    if kind == "operating":
        gc = deal.get("building.green_cert_count")
        if gc.value is None:
            add("건축물", "에너지효율·녹색건축 인증", Fact.blank(note="건축물대장 미수집"), "건축물대장 표제부", NEED)
        elif gc.value:
            g = [deal.val(f"building.{k}") for k in ("energy_grade", "green_grade", "smart_grade")]
            txt = " / ".join(f"{lab} {v}" for lab, v in zip(("에너지", "녹색", "지능형"), g) if v)
            add("건축물", "에너지효율·녹색건축 인증", _model(txt or "기재 있음", ["building.green_cert_count"]), "건축물대장 표제부", OK)
        else:
            add("건축물", "에너지효율·녹색건축 인증", Fact.blank(note="표제부 기재 없음"), "녹색건축 인증 기관·매도인 확인", NEED)

    # 6) 유료·로그인·개인정보 자료 — 조회하지 않음
    add("권리", "소유·권리관계(근저당·가압류 등)", Fact.blank(note="유료 열람"), "등기부등본(인터넷등기소, 유료)", NEED)
    add("권리", "토지대장 소유자", Fact.blank(note="개인정보"), "토지대장(정부24 로그인)", NEED)
    if kind == "operating":
        add("임대차", "임대차계약서·렌트롤 대조", Fact.blank(note="매도인 자료"), "매도인 제공 자료", NEED)
    add("환경", "토양·석면 조사", Fact.blank(note="현장 조사"), "환경 실사 보고서", NEED)

    ok = sum(1 for r in rows if r["status"] == OK)
    deal.set("dd.checked_count", Fact.model(ok, "개", ["tables.dd_checklist"]))
    deal.set("dd.open_count", Fact.model(len(rows) - ok, "개", ["tables.dd_checklist"]))
    deal.set_table("dd_checklist", "실사 체크리스트(공공 API 자동 확인분)", [
        {"key": "area", "label": "구분", "w": 0.8}, {"key": "item", "label": "항목", "w": 2.4},
        {"key": "result", "label": "결과", "w": 2.6}, {"key": "basis", "label": "근거", "w": 2.0},
        {"key": "status", "label": "상태", "w": 0.8}], rows,
        note="유료·로그인·개인정보 자료는 자동 조회하지 않음 — 확인 필요")
    return rows
