"""실물 데이터센터(임대형, 코로케이션·홀세일) 매입·보유·매각 모델.

연 단위, 금액 억원. 매입·대출·매각은 operating_hold 와 같고 수입만 다르다.
- 임대료 = IT 용량(MW) × 1,000 × kW당 월 임대료 × 12 × 임대율, 매년 임대료 상승률로 증가
- 전력비는 임차인에게 그대로 넘기는(pass-through) 것으로 보고 수입·비용 모두에서 뺀다
- 운영비용 = IT 용량 × 1,000 × kW당 월 운영비 × 12 (시설운영·보험·재산세 등, 공실분 포함)
- 매각가 = (N+1)년 NOI ÷ 매각 Cap
"""
from __future__ import annotations

from . import operating_hold as O

NAME = "dc_hold"
SPEC = {
    "purchase_price": (["assumptions.purchase_price"], "억원", "매입가(부가세 제외)"),
    "acq_cost_pct": (["assumptions.acq_cost_pct"], "%", "취득부대비용 ÷ 매입가"),
    "capacity_mw": (["assumptions.capacity_mw"], "MW", "임대 가능 IT 용량"),
    "rent_kw_won": (["assumptions.rent_kw_won"], "원/kW/월", "kW당 월 임대료(전력비 제외)"),
    "occupancy_pct": (["assumptions.occupancy_pct"], "%", "임대율(IT 용량 기준)"),
    "opex_kw_won": (["assumptions.opex_kw_won"], "원/kW/월", "kW당 월 운영비(전력비 제외)"),
    "rent_growth_pct": (["assumptions.rent_growth_pct"], "%", "임대료 상승률(연)"),
    "opex_growth_pct": (["assumptions.opex_growth_pct"], "%", "운영비 상승률(연)"),
    "capex_pct": (["assumptions.capex_pct"], "%", "자본적지출 ÷ 총수입(설비 교체 적립)"),
    "hold_years": (["assumptions.hold_years"], "년", "보유기간"),
    "exit_cap_pct": (["assumptions.exit_cap_pct"], "%", "매각 Cap rate"),
    "exit_cost_pct": (["assumptions.exit_cost_pct"], "%", "매각비용 ÷ 매각가"),
    "ltv_pct": (["assumptions.ltv_pct"], "%", "선순위 대출 ÷ 매입가"),
    "loan_rate_pct": (["assumptions.loan_rate_pct"], "%", "대출 금리(연, 이자만 지급)"),
    "loan_fee_pct": (["assumptions.loan_fee_pct"], "%", "대출 취급수수료 ÷ 대출액"),
    "other_income": (["assumptions.other_income"], "억원", "기타수입(연, 크로스커넥트 등, 없으면 빈칸)"),
    "am_fee_pct": (["assumptions.am_fee_pct"], "%", "운용보수 ÷ 매입가(연, 없으면 빈칸)"),
}
SPEC.update(O.DEBT_SPEC)
OPTIONAL = {"other_income", "am_fee_pct", *O.DEBT_SPEC}


def revenue(p: dict, y: int) -> dict:
    g, go = p["rent_growth_pct"] / 100, p["opex_growth_pct"] / 100
    kw = p["capacity_mw"] * 1000
    return {"rent": kw * p["rent_kw_won"] * 12 * p["occupancy_pct"] / 100 / 1e8 * (1 + g) ** (y - 1),
            "mgmt": 0.0, "other": (p.get("other_income") or 0.0) * (1 + g) ** (y - 1),
            "opex": kw * p["opex_kw_won"] * 12 / 1e8 * (1 + go) ** (y - 1)}


def post(res, p):
    res["price_per_mw"] = res["price"] / p["capacity_mw"] if p["capacity_mw"] else None


EXTRA = [("price_per_mw", "cost.price_per_mw", "억원/MW", 1)]
STRUCTURE = [
    {"layer": "조달", "name": "투자자(자기자본)", "detail": "출자 {finance.equity}억원"},
    {"layer": "조달", "name": "선순위 대주", "detail": "대출 {finance.loan}억원 · 금리 {model_inputs.loan_rate_pct}%"},
    {"layer": "투자기구", "name": "부동산펀드·리츠", "detail": "매입가 {cost.purchase_price}억원", "emphasis": True},
    {"layer": "자산", "name": "데이터센터", "detail": "IT 용량 {model_inputs.capacity_mw}MW · MW당 {cost.price_per_mw}억원"},
    {"layer": "자산", "name": "임차인", "detail": "임대율 {model_inputs.occupancy_pct}%"}]


def run(deal):
    return O.run(deal, NAME, SPEC, OPTIONAL, revenue, None, STRUCTURE, EXTRA, post, use_rent_roll=False)


def sensitivity(deal, base):
    O.sensitivity(deal, base, [
        ("기본안", {}), ("매각 Cap +0.5%p", {"exit_cap_pct": ("+", 0.5)}), ("매각 Cap −0.5%p", {"exit_cap_pct": ("+", -0.5)}),
        ("임대료 −10%", {"rent_kw_won": 0.90}), ("임대율 −10%p", {"occupancy_pct": ("+", -10)}),
        ("운영비 +10%", {"opex_kw_won": 1.10}), ("금리 +1%p", {"loan_rate_pct": ("+", 1.0)})])
