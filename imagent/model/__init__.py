"""모델링 모듈. 딜의 섹터 프로필(imagent.sectors)에 맞는 수지 모델을 고르고 결과를 model Fact 로 쓴다."""
from __future__ import annotations

from . import residential_sale, office_lease, operating_hold, housing_pfv, datacenter_dev, office_dev
from . import hotel_hold, dc_hold, logistics_dev, risks, narrative, ic_pack, dd_check, rate_scen, key_sources, vehicle, op_upside
from . import op_advanced, op_detail, op_monthly, cost_approach, hotel_dev, retail_dev, rental_dev, senior_dev
from . import officetel_pfv, mixed_hold, mixed_dev
from .. import sectors

MODELS = {
    "residential_sale": residential_sale,
    "office_lease": office_lease,
    "operating_hold": operating_hold,
    "housing_pfv": housing_pfv,
    "datacenter_dev": datacenter_dev,
    "office_dev": office_dev,
    "hotel_hold": hotel_hold,
    "dc_hold": dc_hold,
    "logistics_dev": logistics_dev,
    "hotel_dev": hotel_dev,
    "retail_dev": retail_dev,
    "rental_dev": rental_dev,
    "senior_dev": senior_dev,
    "officetel_pfv": officetel_pfv,
    "mixed_hold": mixed_hold,
    "mixed_dev": mixed_dev,
}


def model_for(deal):
    return MODELS[sectors.get(deal.meta.get("sector")).model]


def spec_for(deal) -> dict:
    return model_for(deal).SPEC


KEY_INPUT_ROWS = 12     # 본문 '핵심 가정' 장에 싣는 가정 수(나머지는 부록 전체 가정 표)


def key_inputs(deal):
    """가정 표가 길면 값이 있는 앞쪽 가정만 본문용 표(inputs_key)로 — 전체는 부록(개선 13)."""
    t = deal.table("inputs") or {}
    rows = t.get("rows") or []
    if len(rows) <= KEY_INPUT_ROWS:
        return
    filled = [r for r in rows if not getattr(r.get("value"), "is_blank", True) and r.get("src") not in ("빈칸", "미반영")]
    deal.set_table("inputs_key", "핵심 가정", t["columns"], filled[:KEY_INPUT_ROWS],
                   note=f"전체 가정 {len(rows)}개는 부록 '전체 가정' 표")


def run_model(deal) -> dict:
    prof = sectors.get(deal.meta.get("sector"))
    mod = MODELS[prof.model]
    res = mod.run(deal)
    key_inputs(deal)
    if hasattr(mod, "sensitivity"):
        mod.sensitivity(deal, res)
    kind = "operating" if prof.model in ("operating_hold", "hotel_hold", "dc_hold", "office_lease", "mixed_hold") else "development"
    if kind == "operating":
        op_advanced.build(deal, res)
        op_monthly.build(deal, res)
        op_detail.build(deal, res)
        op_upside.build(deal, res)
        cost_approach.build(deal, res)
    risks.build(deal, kind)
    ic_pack.build(deal, kind)
    dd_check.build(deal, kind)
    rate_scen.build(deal, kind)
    key_sources.build(deal, kind)
    vehicle.build(deal, kind)
    narrative.build(deal, kind)
    return res
