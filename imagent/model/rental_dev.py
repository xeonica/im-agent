"""임대주택 개발 PFV(Build-to-Rent: 준공 후 임대 → 매각). 계산 엔진은 오피스 개발(pfv_dev 'office')과 같다:
NOI = 월세(전용평당 × 임대 전용면적) − 운영비, 매각가 = 향후 12개월 NOI ÷ 매각 Cap.
월세는 같은 시군구 아파트 월세 실거래 중앙값으로 추정, 공사비는 단가표 '아파트'. 보증금 운용수익·임대보증금 보증은 넣지 않음."""
from __future__ import annotations

from . import office_dev as OD
from . import pfv_runner as R

NAME, KIND, COST_KIND = "rental_dev", "office", "rental_housing"
SPEC = dict(OD.SPEC)
SPEC.update(dict([
    R.A("nla_py", "평", "임대 전용면적 합계(세대별 전용면적 표)"),
    R.A("rent_ppy", "만원/평", "월세(전용평당)"),
    R.A("mgmt_ppy", "만원/평", "월 관리비 수입(전용평당)"),
    R.A("occupancy_pct", "%", "임대율(안정화)"),
    R.A("opex_ppy", "만원/평", "월 운영비(관리·수선·임대관리 수수료, 전용평당)"),
]))
OPTIONAL = OD.OPTIONAL
EXTRA = OD.EXTRA


def run(deal):
    return R.run(deal, NAME, KIND, SPEC, OPTIONAL, EXTRA, [
        {"layer": "사업", "name": "임대주택 개발·임대·매각", "detail": "매각가 {revenue.sale_value}억원"}])


def sensitivity(deal, base):
    R.sensitivity(deal, base, NAME, [
        ("기본안", {}), ("매각 Cap +0.5%p", {"exit_cap_pct": ("+", 0.5)}), ("매각 Cap -0.5%p", {"exit_cap_pct": ("+", -0.5)}),
        ("월세 -10%", {"rent_ppy": 0.9}), ("임대율 -10%p", {"occupancy_pct": ("+", -10)}),
        ("공사비 +10%", {"construction_ppy": 1.10}), ("금리 +1%p", {"pf_rate_pct": ("+", 1.0), "bridge_rate_pct": ("+", 1.0)})],
        grid=(("월세", ["rent_ppy"], [0.0, -0.05, -0.10, -0.15]), ("공사비", ["construction_ppy"], [0.0, 0.05, 0.10, 0.15])))
