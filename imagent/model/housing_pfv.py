"""주택개발 PFV(공동주택 + 근생 분양) — 사용자 제공 '주택개발' 엑셀의 계산 순서.
분양률 일정 × 계약금·중도금·잔금, 85㎡ 초과·근생 건물분 VAT 차감, 시공사 분양불, 분양보증·중도금 이자, 학교용지부담금.
엔진은 pfv_dev, 딜 연결은 pfv_runner."""
from __future__ import annotations

from . import pfv_runner as R

NAME, KIND = "housing_pfv", "housing"
SPEC = dict(R.COMMON)
SPEC.update(dict([
    R.A("units_small", "세대", "85㎡ 이하 세대수"),
    R.A("area_small_m2", "㎡", "85㎡ 이하 세대당 공급면적"),
    R.A("price_small_ppy", "만원/평", "85㎡ 이하 분양가(공급평당)"),
    R.A("units_large", "세대", "85㎡ 초과 세대수"),
    R.A("area_large_m2", "㎡", "85㎡ 초과 세대당 공급면적"),
    R.A("price_large_ppy", "만원/평", "85㎡ 초과 분양가(공급평당, VAT 포함)"),
    R.A("comm_area_py", "평", "근린생활시설 분양(계약)면적"),
    R.A("comm_price_ppy", "만원/평", "근생 분양가(계약평당, VAT 포함)"),
    R.A("sale_start_month", "개월", "토지 취득 → 공동주택 분양 시작 개월 수"),
    R.A("sale_months", "개월", "공동주택 분양 기간"),
    R.A("sale_rate_pct", "%", "최종 분양률"),
    R.A("comm_sale_start_month", "개월", "토지 취득 → 근생 분양 시작(비우면 준공 3개월 전)"),
    R.A("comm_sale_months", "개월", "근생 분양 기간(비우면 4개월)"),
    R.A("deposit_pct", "%", "계약금 비율"),
    R.A("middle_pct", "%", "중도금 비율(합계)"),
    R.A("middle_count", "회", "중도금 회차 수"),
    R.A("middle_months", "개월", "중도금 회차별 납부 월(분양 시작 후 개월, 쉼표 구분 — 비우면 균등 간격)"),
    R.A("contractor_deferred_pct", "%", "공사비 중 시공사 분양불 비율"),
    R.A("ad_pct", "%", "광고선전비 ÷ 분양수입"),
    R.A("agency_pct", "%", "분양대행 수수료 ÷ 공동주택 분양수입"),
    R.A("mh_cost", "억원", "모델하우스 임차·건설·운영 합계"),
    R.A("mid_loan_rate_pct", "%", "중도금 대출 금리(이자후불제, 시행사 부담)"),
    R.A("unsold_discount_pct", "%", "미분양분 할인율(분양률 밖 몫을 청산월에 할인 매각, 비우면 매각 안 함)"),
]))
OPTIONAL = R.COMMON_OPTIONAL | {"units_large", "area_large_m2", "price_large_ppy", "comm_area_py", "comm_price_ppy",
                                "comm_sale_start_month", "comm_sale_months", "middle_count", "middle_months", "contractor_deferred_pct",
                                "ad_pct", "agency_pct", "mh_cost", "mid_loan_rate_pct", "unsold_discount_pct"}
EXTRA = [("resi_rev", "revenue.resi", "억원", 2), ("comm_rev", "revenue.comm", "억원", 2),
         ("vat_collected", "revenue.vat_deducted", "억원", 2), ("unsold_rev", "revenue.unsold_sale", "억원", 2)]


def run(deal):
    return R.run(deal, NAME, KIND, SPEC, OPTIONAL, EXTRA, [
        {"layer": "사업", "name": "공동주택 분양", "detail": "분양수입 {revenue.resi}억원"},
        {"layer": "사업", "name": "근린생활시설 분양", "detail": "분양수입 {revenue.comm}억원"}])


def sensitivity(deal, base):
    price = ["price_small_ppy", "price_large_ppy", "comm_price_ppy"]
    R.sensitivity(deal, base, NAME, [
        ("기본안", {}), ("분양가 -10%", {k: 0.9 for k in price}), ("분양가 -5%", {k: 0.95 for k in price}),
        ("분양률 -10%p", {"sale_rate_pct": ("+", -10)}), ("공사비 +5%", {"construction_ppy": 1.05}),
        ("공사비 +10%", {"construction_ppy": 1.10}), ("공기 +6개월", {"construction_months": ("+", 6)}),
        ("금리 +1%p", {"pf_rate_pct": ("+", 1.0), "bridge_rate_pct": ("+", 1.0)})],
        grid=(("분양가", price, [0.0, -0.05, -0.10, -0.15]), ("분양률", ["sale_rate_pct"], [0.0, -0.05, -0.10, -0.20])))
