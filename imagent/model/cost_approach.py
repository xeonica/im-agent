"""원가법 교차검증(실물) — 토지 가치 + 재조달원가 × (1 − 경과연수 ÷ 기준내용연수) 를 매입가와 견준다.

- 토지: 인근 같은 용도지역 토지 실거래 평당 중앙값 × 대지면적 (건물분 비율 추정과 같은 근거)
- 재조달원가: 사용자 공사비 템플릿 단가표(건물신축단가표 × 건설공사비지수, 현재 시점·물가상승 없음)의 총공사비(VAT 별도)
- 감가: 정액, 기준내용연수 40년(법인세법 시행규칙 별표5 철근콘크리트조 등) — 감정평가의 경제적 내용연수와 다를 수 있음
매입가의 근거가 아니라 대조값이다. 프라임 오피스는 입지 프리미엄 때문에 원가법 가치를 크게 웃도는 것이 보통이다.
"""
from __future__ import annotations

import datetime as dt

from ..facts import Fact, Source
from ..cost import costcalc

LIFE = Source(id="LAW_CIT_LIFE", title="법인세법 시행규칙 별표5 건축물 등의 기준내용연수 — 철골·철근콘크리트조 등 40년",
              publisher="법제처 국가법령정보센터", url="https://www.law.go.kr/법령/법인세법시행규칙", as_of="2025-03-21",
              retrieved_at="2026-12-26", method="document", note="기준내용연수 40년(하한 30·상한 50)")
LIFE_YEARS = 40
USE = {"op_office": "업무시설(오피스)", "op_logistics": "창고", "op_retail": "근린생활시설", "op_rental_housing": "아파트"}


def _year(s) -> int | None:
    t = "".join(ch for ch in str(s or "") if ch.isdigit())
    return int(t[:4]) if len(t) >= 4 and t[:4] != "0000" else None


def build(deal, res=None):
    use = USE.get(deal.meta.get("sector") or "")
    cols = [{"key": "item", "label": "항목", "w": 2.2}, {"key": "value", "label": "값", "fmt": ",.1f"},
            {"key": "basis", "label": "근거", "w": 3}]
    if not use:
        return None
    rows_b = (deal.table("existing_buildings") or {}).get("rows") or []
    blds = [r for r in rows_b if isinstance(r.get("tot_area"), Fact) and r["tot_area"].value]
    ppy, site = deal.get("market.land_ppy_median"), deal.get("site.parcels_area_m2")
    price = deal.get("model_inputs.purchase_price")
    miss = [n for n, ok in (("토지 실거래 평당가", not ppy.is_blank), ("대지면적", not site.is_blank),
                            ("건축물대장 연면적", bool(blds)), ("매입가", not price.is_blank)) if not ok]
    if miss:
        deal.set_table("cost_approach", "원가법 교차검증", cols,
                       [{"item": "계산 보류", "value": Fact.blank(None, "빈칸: " + ", ".join(miss)), "basis": "입력이 채워지면 자동 계산"}])
        return None
    deal.add_source(LIFE)
    tot = sum(r["tot_area"].value for r in blds)
    far = [r for r in blds if isinstance(r.get("far_area"), Fact) and r["far_area"].value]
    above = sum(r["far_area"].value for r in far) if len(far) == len(blds) else tot
    below = max(tot - above, 0.0)
    main = max(blds, key=lambda r: r["tot_area"].value)
    built = _year(main.get("approved"))
    age = None if built is None else max(dt.date.today().year - built, 0)
    rc = costcalc.rough(above, below, use, 0, 0, escalation_pct=0, index_kind="res" if use == "아파트" else "nonres")
    rcn = rc["total_ex_vat"] / 1e8
    land = ppy.value * site.value / costcalc.M2_PER_PY / 1e4
    remain = None if age is None else max(0.0, 1 - age / LIFE_YEARS)
    bldg = None if remain is None else rcn * remain
    value = None if bldg is None else land + bldg
    ratio = None if value is None else value / price.value * 100
    ins = ["market.land_ppy_median", "site.parcels_area_m2", "tables.existing_buildings", "model_inputs.purchase_price"]
    mf = lambda v, u="억원", nd=1: Fact.model(None if v is None else round(v, nd), u, ins)  # noqa: E731
    deal.set("valuation.cost_land", mf(land))
    deal.set("valuation.cost_rcn", mf(rcn))
    deal.set("valuation.cost_age", Fact.model(age, "년", ["tables.existing_buildings"], f"사용승인 {built}년 기준") if age is not None
             else Fact.blank("년", "사용승인일 없음"))
    deal.set("valuation.cost_remain_pct", mf(None if remain is None else remain * 100, "%"))
    deal.set("valuation.cost_value", mf(value))
    deal.set("valuation.cost_vs_price_pct", mf(ratio, "%"))
    rows = [
        {"item": "토지 가치", "value": deal.get("valuation.cost_land"),
         "basis": f"인근 토지 실거래 평당 {ppy.value:,.0f}만원 × 대지 {site.value / costcalc.M2_PER_PY:,.0f}평"},
        {"item": "재조달원가(신축 가정)", "value": deal.get("valuation.cost_rcn"),
         "basis": f"공사비 템플릿 단가표 '{use}' × 공사비지수({rc['index_ym']}), 연면적 {tot:,.0f}㎡(지하 {below:,.0f}㎡ 할증), 설계·감리·예비비 포함·VAT 별도"},
        {"item": "경과연수", "value": deal.get("valuation.cost_age"), "basis": "건축물대장 사용승인일(연면적이 가장 큰 동)"},
        {"item": "잔존 비율(%)", "value": deal.get("valuation.cost_remain_pct"),
         "basis": f"정액 감가, 기준내용연수 {LIFE_YEARS}년(법인세법 시행규칙 별표5)"},
        {"item": "원가법 가치", "value": deal.get("valuation.cost_value"), "basis": "토지 가치 + 재조달원가 × 잔존 비율"},
        {"item": "매입가", "value": price, "basis": "모델 입력"},
        {"item": "원가법 가치 ÷ 매입가(%)", "value": deal.get("valuation.cost_vs_price_pct"),
         "basis": "100% 미만이면 매입가에 입지·임대 수익 프리미엄이 그만큼 들어 있다는 뜻"},
    ]
    deal.set_table("cost_approach", "원가법 교차검증", cols, rows, unit="억원",
                   note="매입가 근거가 아닌 대조값. 토지는 실거래 중앙값, 건물은 단가표 재조달원가의 정액 감가 — 감정평가서로 확인 필요")
    return value
