"""모델링 모듈. 딜의 섹터 프로필(imagent.sectors)에 맞는 수지 모델을 고르고 결과를 model Fact 로 쓴다."""
from __future__ import annotations

from . import residential_sale, office_lease, operating_hold, housing_pfv, datacenter_dev, office_dev
from . import hotel_hold, dc_hold, logistics_dev, risks, narrative, ic_pack, dd_check, rate_scen, key_sources, vehicle, op_upside
from . import op_advanced, op_detail, op_monthly, cost_approach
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
}


def model_for(deal):
    return MODELS[sectors.get(deal.meta.get("sector")).model]


def spec_for(deal) -> dict:
    return model_for(deal).SPEC


def run_model(deal) -> dict:
    prof = sectors.get(deal.meta.get("sector"))
    mod = MODELS[prof.model]
    res = mod.run(deal)
    if hasattr(mod, "sensitivity"):
        mod.sensitivity(deal, res)
    kind = "operating" if prof.model in ("operating_hold", "hotel_hold", "dc_hold", "office_lease") else "development"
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
