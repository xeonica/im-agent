"""데이터센터 개발 PFV(준공 후 매각) — 사용자 제공 '데이터센터개발' 엑셀의 계산 순서.
매각가 = 수전용량(MW) × MW당 매각가, 청산월 일시 유입. 엔진은 pfv_dev, 딜 연결은 pfv_runner."""
from __future__ import annotations

from . import pfv_runner as R

NAME, KIND = "datacenter_dev", "datacenter"
SPEC = dict(R.COMMON)
SPEC.update(dict([
    R.A("capacity_mw", "MW", "수전용량(IT 부하 기준 등 매각가 산정 기준 MW)"),
    R.A("price_per_mw", "억원/MW", "MW당 매각가"),
    R.A("sale_cost_pct", "%", "매각 수수료 ÷ 매각가"),
    R.A("impact_cost", "억원", "영향평가 용역(전력계통·환경·교통 등) 합계 — 인허가 기간 균등"),
    R.A("power_charge", "억원", "전기 시설부담금(한전 공급방안 회신 금액) — 착공 월 지급"),
]))
OPTIONAL = R.COMMON_OPTIONAL | {"sale_cost_pct", "impact_cost", "power_charge"}
EXTRA = [("sale_value", "revenue.sale_value", "억원", 2)]


def run(deal):
    return R.run(deal, NAME, KIND, SPEC, OPTIONAL, EXTRA, [
        {"layer": "사업", "name": "데이터센터 개발·매각", "detail": "매각가 {revenue.total}억원"}])


def sensitivity(deal, base):
    R.sensitivity(deal, base, NAME, [
        ("기본안", {}), ("MW당 매각가 -10%", {"price_per_mw": 0.9}), ("MW당 매각가 +10%", {"price_per_mw": 1.1}),
        ("공사비 +10%", {"construction_ppy": 1.10}), ("공기 +6개월", {"construction_months": ("+", 6)}),
        ("금리 +1%p", {"pf_rate_pct": ("+", 1.0), "bridge_rate_pct": ("+", 1.0)})],
        grid=(("MW당 매각가", ["price_per_mw"], [0.0, -0.05, -0.10, -0.15]),
              ("공사비", ["construction_ppy"], [0.0, 0.05, 0.10, 0.15])))
