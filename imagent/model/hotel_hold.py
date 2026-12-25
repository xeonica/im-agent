"""실물 호텔(직영·위탁운영형) 매입·보유·매각 모델.

연 단위, 금액 억원. 임대형 모델(operating_hold)과 같은 매입·대출·매각 계산을 쓰고 수입만 다르다.
- 객실매출 = 객실 수 × ADR × 365 × 객실점유율, 매년 ADR 상승률로 증가
- 총매출 = 객실매출 × (1 + 부대매출 비율)   (식음·연회·부대시설)
- 운영비용 = 총매출 × (1 − GOP 마진) + 운영사 기본보수(총매출의 %) + 고정비(재산세·보험 등, 연 억원)
- NOI = 총매출 − 운영비용, FF&E 적립 = 총매출 × FF&E 비율(자본적지출 자리)
- 인센티브 보수(선택) = max(0, 조정 GOP − 소유주 우선수익) × 인센티브 보수율. 조정 GOP = GOP − 기본보수 − 고정비,
  소유주 우선수익 = 매입가 × 우선수익률. 보수율을 비우면 미반영
- 매각가 = (N+1)년 NOI ÷ 매각 Cap
- 임차형(선택): 고정 임대료를 넣으면 소유주 수입 = 고정 임대료(연 상승률) + max(0, 총매출 × 변동 임대료율 − 고정 임대료).
  운영비용·운영사 보수는 임차 운영사 몫이라 빼고, 소유주 비용은 고정비만. FF&E 적립은 호텔 총매출 기준(임차인 부담이면 0 입력)
"""
from __future__ import annotations

from . import operating_hold as O

NAME = "hotel_hold"
SPEC = {
    "purchase_price": (["assumptions.purchase_price"], "억원", "매입가(부가세 제외)"),
    "acq_cost_pct": (["assumptions.acq_cost_pct"], "%", "취득부대비용 ÷ 매입가"),
    "rooms": (["assumptions.rooms"], "실", "객실 수"),
    "adr_won": (["assumptions.adr_won"], "원", "객실 평균 판매가(ADR)"),
    "occupancy_pct": (["assumptions.occupancy_pct"], "%", "객실 점유율(안정화)"),
    "other_rev_pct": (["assumptions.other_rev_pct"], "%", "부대매출 ÷ 객실매출(식음·연회 등)"),
    "gop_margin_pct": (["assumptions.gop_margin_pct"], "%", "GOP 마진(영업총이익 ÷ 총매출)"),
    "mgmt_fee_pct": (["assumptions.mgmt_fee_pct"], "%", "운영사 기본보수 ÷ 총매출"),
    "fixed_charges": (["assumptions.fixed_charges"], "억원", "고정비(재산세·보험 등, 연)"),
    "rent_growth_pct": (["assumptions.rent_growth_pct"], "%", "ADR 상승률(연)"),
    "opex_growth_pct": (["assumptions.opex_growth_pct"], "%", "고정비 상승률(연)"),
    "capex_pct": (["assumptions.capex_pct"], "%", "FF&E 적립 ÷ 총매출"),
    "hold_years": (["assumptions.hold_years"], "년", "보유기간"),
    "exit_cap_pct": (["assumptions.exit_cap_pct"], "%", "매각 Cap rate"),
    "exit_cost_pct": (["assumptions.exit_cost_pct"], "%", "매각비용 ÷ 매각가"),
    "ltv_pct": (["assumptions.ltv_pct"], "%", "선순위 대출 ÷ 매입가"),
    "loan_rate_pct": (["assumptions.loan_rate_pct"], "%", "대출 금리(연, 이자만 지급)"),
    "loan_fee_pct": (["assumptions.loan_fee_pct"], "%", "대출 취급수수료 ÷ 대출액"),
    "am_fee_pct": (["assumptions.am_fee_pct"], "%", "운용보수 ÷ 매입가(연, 없으면 빈칸)"),
}
LEASE_SPEC = {
    "lease_fixed_rent": (["assumptions.lease_fixed_rent"], "억원", "(임차형) 고정 임대료(1년차, 연) — 넣으면 임차형으로 계산"),
    "lease_rent_growth_pct": (["assumptions.lease_rent_growth_pct"], "%", "(임차형) 고정 임대료 상승률(연, 비우면 ADR 상승률)"),
    "lease_variable_pct": (["assumptions.lease_variable_pct"], "%", "(임차형) 변동 임대료율 ÷ 호텔 총매출(고정 초과분만, 비우면 미반영)"),
}
SPEC.update(O.DEBT_SPEC)
SPEC.update(O.HOTEL_FEE_SPEC)
SPEC.update(LEASE_SPEC)
OPTIONAL = {"am_fee_pct", *O.DEBT_SPEC, *O.HOTEL_FEE_SPEC, *LEASE_SPEC}


def leased(p: dict) -> bool:
    return bool(p.get("lease_fixed_rent"))


def revenue(p: dict, y: int) -> dict:
    g, go = p["rent_growth_pct"] / 100, p["opex_growth_pct"] / 100
    rooms_rev = p["rooms"] * p["adr_won"] * 365 * p["occupancy_pct"] / 100 / 1e8 * (1 + g) ** (y - 1)
    total = rooms_rev * (1 + p["other_rev_pct"] / 100)
    gop = total * p["gop_margin_pct"] / 100
    base = total * p["mgmt_fee_pct"] / 100
    fixed = p["fixed_charges"] * (1 + go) ** (y - 1)
    agop = gop - base - fixed
    prio = (p.get("purchase_price") or 0.0) * (p.get("owner_priority_pct") or 0.0) / 100
    inc = max(0.0, agop - prio) * (p.get("incentive_fee_pct") or 0.0) / 100
    if leased(p):
        lg = (p["lease_rent_growth_pct"] if p.get("lease_rent_growth_pct") is not None else p["rent_growth_pct"]) / 100
        fx = p["lease_fixed_rent"] * (1 + lg) ** (y - 1)
        var = max(0.0, total * (p.get("lease_variable_pct") or 0.0) / 100 - fx)
        return {"rent": fx + var, "mgmt": 0.0, "other": 0.0, "opex": fixed, "capex_base": total,
                "gop": gop, "base_fee": 0.0, "agop": None, "priority": 0.0, "incentive": 0.0,
                "lease_fixed": fx, "lease_var": var, "hotel_total": total, "rooms_rev": rooms_rev}
    opex = (total - gop) + base + fixed + inc
    return {"rent": rooms_rev, "mgmt": 0.0, "other": total - rooms_rev, "opex": opex,
            "rooms_rev": rooms_rev, "hotel_total": total,
            "gop": gop, "base_fee": base, "agop": agop, "priority": prio, "incentive": inc}


def post(res, p):
    res["price_per_key"] = res["price"] * 1e8 / p["rooms"] / 1e6 if p["rooms"] else None   # 백만원/실
    y1 = res["years"][0]
    rr = y1.get("rooms_rev") if y1.get("rooms_rev") is not None else y1["rent"]
    res["revpar"] = rr * 1e8 / (p["rooms"] * 365) if p["rooms"] else None         # 원
    res["rooms_rev_y1"] = rr
    if leased(p):
        res["lease_rent_y1"] = y1["rent"]
        res["lease_rent_share_pct"] = y1["rent"] / y1["hotel_total"] * 100 if y1.get("hotel_total") else None


EXTRA = [("price_per_key", "cost.price_per_key", "백만원/실", 1), ("revpar", "revenue.revpar", "원", 0),
         ("rooms_rev_y1", "revenue.rooms_rev_y1", "억원", 2), ("lease_rent_y1", "revenue.hotel_lease_rent_y1", "억원", 2),
         ("lease_rent_share_pct", "revenue.hotel_lease_share_pct", "%", 1)]
STRUCTURE = [
    {"layer": "조달", "name": "투자자(자기자본)", "detail": "출자 {finance.equity}억원"},
    {"layer": "조달", "name": "선순위 대주", "detail": "대출 {finance.loan}억원 · 금리 {model_inputs.loan_rate_pct}%"},
    {"layer": "투자기구", "name": "부동산펀드·리츠", "detail": "매입가 {cost.purchase_price}억원", "emphasis": True},
    {"layer": "자산", "name": "호텔", "detail": "객실 {model_inputs.rooms}실 · 실당 {cost.price_per_key}백만원"},
    {"layer": "운영", "name": "호텔 운영사(위탁)", "detail": "기본보수 총매출의 {model_inputs.mgmt_fee_pct}%"}]


LEASE_STRUCTURE = STRUCTURE[:4] + [
    {"layer": "운영", "name": "호텔 운영사(임차)", "detail": "고정 임대료 {model_inputs.lease_fixed_rent}억원/년"}]


def run(deal):
    lease = not deal.get("assumptions.lease_fixed_rent").is_blank
    return O.run(deal, NAME, SPEC, OPTIONAL, revenue, None, LEASE_STRUCTURE if lease else STRUCTURE, EXTRA, post,
                 opex_fixed=False, use_rent_roll=False)


def sensitivity(deal, base):
    O.sensitivity(deal, base, [
        ("기본안", {}), ("매각 Cap +0.5%p", {"exit_cap_pct": ("+", 0.5)}), ("매각 Cap −0.5%p", {"exit_cap_pct": ("+", -0.5)}),
        ("ADR −10%", {"adr_won": 0.90}), ("점유율 −5%p", {"occupancy_pct": ("+", -5)}),
        ("GOP 마진 −3%p", {"gop_margin_pct": ("+", -3)}), ("금리 +1%p", {"loan_rate_pct": ("+", 1.0)})], occ_label="객실 점유율")
