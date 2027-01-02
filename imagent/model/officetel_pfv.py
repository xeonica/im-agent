"""오피스텔 분양 개발 PFV — 주택개발 엔진(pfv_dev, kind=housing)에 오피스텔 규칙만 바꿔 쓴다.
샘플 '효제동 오피스텔 개발수지'·'홈플러스 유성 오피스텔' 구조(숫자는 쓰지 않음).

- 오피스텔은 주택이 아니라 분양가 중 건물분에 VAT(85㎡ 면세 없음) → 호실을 '85㎡ 초과' 칸(과세)에 넣는다.
- 학교용지부담금은 300실 이상이고 호실당 전용 40㎡ 초과 120㎡ 이하일 때만, 보존등기는 비주택 세율, 매입 VAT 전액 공제(면세 비율 0).
- 분양가는 전용평당(주변 오피스텔 매매 실거래 전용평당 중앙값을 추정값으로 씀), 면적은 호실당 전용면적.
- 호실 면적은 주변 오피스텔 매매 실거래 전용면적 중앙값, 호실 수는 지상 연면적 ÷ 같은 법정동 오피스텔
  건축물대장 표제부 호당 연면적 중앙값으로 추정(설계안·고시가 있으면 그 값)."""
from __future__ import annotations

from . import housing_pfv as H
from . import pfv_runner as R

NAME, KIND, COST_KIND = "officetel_pfv", "housing", "officetel"
SPEC = {k: v for k, v in H.SPEC.items() if k not in ("units_small", "area_small_m2", "price_small_ppy", "resi_sale_rev",
                                                     "rental_sale_rev", "balcony_rev")}
SPEC.update(dict([
    R.A("units_large", "실", "오피스텔 분양 호실 수", "planning.units_officetel"),
    R.A("area_large_m2", "㎡", "호실당 전용면적"),
    R.A("price_large_ppy", "만원/평", "오피스텔 분양가(전용평당, VAT 포함)"),
    R.A("sale_start_month", "개월", "토지 취득 → 오피스텔 분양 시작 개월 수"),
    R.A("sale_months", "개월", "오피스텔 분양 기간"),
]))
OPTIONAL = (H.OPTIONAL - {"units_large", "area_large_m2", "price_large_ppy"}) - {"resi_sale_rev", "rental_sale_rev", "balcony_rev"}
EXTRA = [x for x in H.EXTRA if x[0] not in ("rental_rev", "balcony_rev")]
FIXED = {"officetel": True, "units_small": 0, "area_small_m2": 0.0, "price_small_ppy": 0.0}


def run(deal):
    return R.run(deal, NAME, KIND, SPEC, OPTIONAL, EXTRA, [
        {"layer": "사업", "name": "오피스텔 분양", "detail": "분양수입 {revenue.resi}억원(건물분 VAT 차감)"},
        {"layer": "사업", "name": "근린생활시설 분양", "detail": "분양수입 {revenue.comm}억원"}], fixed=FIXED)


def sensitivity(deal, base):
    price = ["price_large_ppy", "comm_price_ppy"]
    R.sensitivity(deal, base, NAME, [
        ("기본안", {}), ("분양가 -10%", {k: 0.9 for k in price}), ("분양가 -5%", {k: 0.95 for k in price}),
        ("분양률 -10%p", {"sale_rate_pct": ("+", -10)}), ("공사비 +5%", {"construction_ppy": 1.05}),
        ("공사비 +10%", {"construction_ppy": 1.10}), ("공기 +6개월", {"construction_months": ("+", 6)}),
        ("금리 +1%p", {"pf_rate_pct": ("+", 1.0), "bridge_rate_pct": ("+", 1.0)})],
        grid=(("분양가", price, [0.0, -0.05, -0.10, -0.15]), ("분양률", ["sale_rate_pct"], [0.0, -0.05, -0.10, -0.20])))
    H.sale_downside(deal, base, NAME)
