"""오피스 개발 PFV(준공 후 임대 → 매각) — 사용자 제공 '성수 오피스 개발' 엑셀의 계산 순서.
NOI = 임대료(렌트프리 반영)+관리비 수입 − 운영비, 매각가 = 향후 12개월 NOI ÷ 매각 Cap, 준공 시 선순위 대출로 본PF 차환(선택).
엔진은 pfv_dev, 딜 연결은 pfv_runner."""
from __future__ import annotations

from . import pfv_runner as R

NAME, KIND = "office_dev", "office"
SPEC = dict(R.COMMON)
SPEC.update(dict([
    R.A("nla_py", "평", "임대면적(전용 또는 임대 기준, 엑셀 면적표 합계)"),
    R.A("rent_ppy", "만원/평", "월 임대료(평당)"),
    R.A("mgmt_ppy", "만원/평", "월 관리비 수입(평당)"),
    R.A("occupancy_pct", "%", "임대율"),
    R.A("opex_ppy", "만원/평", "월 운영비(PM·FM·보험·제세공과 등, 평당)"),
    R.A("rent_free_months", "개월", "준공 후 렌트프리 개월 수"),
    R.A("leaseup_months", "개월", "준공 후 임대 안정화 기간(입주율 선형 증가)"),
    R.A("exit_cap_pct", "%", "매각 Cap Rate"),
    R.A("sale_cost_pct", "%", "매각 수수료 ÷ 매각가"),
    R.A("senior_ltv_pct", "%", "준공 후 선순위 대출 LTV(준공가치 기준)"),
    R.A("senior_rate_pct", "%", "선순위 대출 금리"),
]))
OPTIONAL = R.COMMON_OPTIONAL | {"mgmt_ppy", "rent_free_months", "leaseup_months", "sale_cost_pct", "senior_ltv_pct", "senior_rate_pct"}
EXTRA = [("sale_value", "revenue.sale_value", "억원", 2), ("noi_fwd", "revenue.noi_stabilized", "억원", 2),
         ("op_income", "revenue.operating_noi", "억원", 2)]


def run(deal):
    return R.run(deal, NAME, KIND, SPEC, OPTIONAL, EXTRA, [
        {"layer": "사업", "name": "오피스 개발·임대·매각", "detail": "매각가 {revenue.sale_value}억원"}])


def sensitivity(deal, base):
    R.sensitivity(deal, base, NAME, [
        ("기본안", {}), ("매각 Cap +0.5%p", {"exit_cap_pct": ("+", 0.5)}), ("매각 Cap -0.5%p", {"exit_cap_pct": ("+", -0.5)}),
        ("임대료 -10%", {"rent_ppy": 0.9}), ("공사비 +10%", {"construction_ppy": 1.10}),
        ("공기 +6개월", {"construction_months": ("+", 6)}), ("금리 +1%p", {"pf_rate_pct": ("+", 1.0), "bridge_rate_pct": ("+", 1.0)})],
        grid=(("임대료", ["rent_ppy"], [0.0, -0.05, -0.10, -0.15]), ("공사비", ["construction_ppy"], [0.0, 0.05, 0.10, 0.15])))
