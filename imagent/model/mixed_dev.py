"""복합개발 PFV(분양 + 준공 후 임대 → 매각을 한 딜에). 계산 엔진은 오피스 개발(pfv_dev 'office')에 분양분을 더한 것:
  임대분: 임대면적 × (임대료 + 관리비 − 운영비) → 준공 후 운영, 청산 때 안정화 NOI ÷ 매각 Cap 으로 매각
  분양분: 분양 면적 × 분양가(VAT 포함) × 분양률 − 건물분 VAT, 분양기간 균등 계약 → 계약금은 계약 월, 잔금은 준공 월
공사비·대출·법인세·IRR 은 건물 전체로 한 번. 준공 후 선순위 차환은 임대분 준공가치 기준."""
from __future__ import annotations

from . import office_dev as OD
from . import pfv_runner as R

NAME, KIND, COST_KIND = "mixed_dev", "office", "office"
SALE = dict([
    R.A("sale_area_py", "평", "분양 면적(오피스텔·근생 등 분양하는 계약면적 합계)"),
    R.A("sale_price_ppy", "만원/평", "분양가(계약면적 평당, VAT 포함)"),
    R.A("sale_rate_pct", "%", "분양률(최종)"),
    R.A("sale_start_month", "개월", "토지 취득 → 분양 시작 개월 수(비우면 착공월)"),
    R.A("sale_months", "개월", "분양 기간(비우면 분양 시작 ~ 준공)"),
    R.A("sale_deposit_pct", "%", "계약금 ÷ 분양가(계약 월 납부, 나머지는 준공 월 잔금 — 비우면 전액 잔금)"),
    R.A("ad_pct", "%", "광고선전비 ÷ 분양수입"),
    R.A("agency_pct", "%", "분양대행 수수료 ÷ 분양수입"),
    R.A("unsold_discount_pct", "%", "미분양분 할인율(분양률 밖 몫을 청산월에 할인 매각, 비우면 매각 안 함)"),
])
SPEC = dict(OD.SPEC)
SPEC.update(dict([R.A("nla_py", "평", "임대 부분 임대면적(분양 면적 제외)")]))
SPEC.update(SALE)
OPTIONAL = OD.OPTIONAL | {"sale_start_month", "sale_months", "sale_deposit_pct", "ad_pct", "agency_pct", "unsold_discount_pct"}
EXTRA = OD.EXTRA + [("sale_rev", "revenue.presale", "억원", 2), ("lease_value", "revenue.lease_sale_value", "억원", 2)]


def run(deal):
    return R.run(deal, NAME, KIND, SPEC, OPTIONAL, EXTRA, [
        {"layer": "사업", "name": "복합개발(분양 + 임대 후 매각)",
         "detail": "분양수입 {revenue.presale}억원 · 임대분 매각가 {revenue.lease_sale_value}억원"}])


def sensitivity(deal, base):
    R.sensitivity(deal, base, NAME, [
        ("기본안", {}), ("분양률 -10%p", {"sale_rate_pct": ("+", -10)}), ("분양가 -10%", {"sale_price_ppy": 0.9}),
        ("매각 Cap +0.5%p", {"exit_cap_pct": ("+", 0.5)}), ("임대료 -10%", {"rent_ppy": 0.9}),
        ("공사비 +10%", {"construction_ppy": 1.10}), ("금리 +1%p", {"pf_rate_pct": ("+", 1.0), "bridge_rate_pct": ("+", 1.0)})],
        grid=(("분양가", ["sale_price_ppy"], [0.0, -0.05, -0.10, -0.15]), ("분양률", ["sale_rate_pct"], [0.0, -0.05, -0.10, -0.20])))
