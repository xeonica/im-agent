"""시니어하우징(노인복지주택 임대형) 개발 PFV — 사업수지 샘플 구조만 따름(숫자는 쓰지 않음).
수입 = 입주 보증금(세대수 × 전용평 × 평당 보증금 × 입소율) + 근생 분양, 준공 월 유입. 엔진은 pfv_dev, 딜 연결은 pfv_runner.
운영수지(관리비·식비 매출 − 운영비 비율) 5개년 EBITDA 표는 입력이 있을 때만 만든다. 보증금·관리비·식비·운영비 비율은
공개 기준이 없어 추정하지 않는다(빈칸 → 가정 입력 필요)."""
from __future__ import annotations

from ..facts import Fact
from . import pfv_runner as R

NAME, KIND, COST_KIND = "senior_dev", "senior", "senior_housing"
SPEC = dict(R.COMMON)
SPEC.update(dict([
    R.A("senior_units", "세대", "노인복지주택 세대수"),
    R.A("unit_excl_py", "평", "세대당 평균 전용면적"),
    R.A("deposit_ppy", "만원/평", "입주 보증금(전용평당)"),
    R.A("move_in_pct", "%", "입소율(보증금·운영 매출 기준)"),
    R.A("comm_area_py", "평", "근린생활시설 분양 계약면적"),
    R.A("comm_price_ppy", "만원/평", "근생 분양가(계약평당)"),
    R.A("residence_years", "년", "거주(보증금 반환) 기간"),
    R.A("mgmt_fee_month", "만원/세대/월", "월 관리비(1인 기준)"),
    R.A("meal_fee_month", "만원/세대/월", "월 식비(1인 기준)"),
    R.A("fee_growth_pct", "%", "관리비·식비 연 상승률"),
    R.A("labor_pct", "%", "인건비 ÷ 관리비 매출"),
    R.A("food_cost_pct", "%", "식당 부대비용 ÷ 식비 매출"),
    R.A("other_opex_pct", "%", "그 밖 운영비(수도광열·수선·보험·판관 등) ÷ 운영 매출"),
]))
OPS = ("residence_years", "mgmt_fee_month", "meal_fee_month", "fee_growth_pct", "labor_pct", "food_cost_pct", "other_opex_pct")
OPTIONAL = R.COMMON_OPTIONAL | {"comm_area_py", "comm_price_ppy", *OPS}
EXTRA = [("deposit_rev", "revenue.deposit_rev", "억원", 2), ("comm_rev", "revenue.comm", "억원", 2)]


def run(deal):
    base = R.run(deal, NAME, KIND, SPEC, OPTIONAL, EXTRA, [
        {"layer": "사업", "name": "시니어하우징 개발·입주", "detail": "입주 보증금 {revenue.deposit_rev}억원"}])
    ops_table(deal)
    return base


def ops_table(deal):
    """운영수지 5개년(샘플 '운영수지' 시트 구조): 세대수 × 입소율 × (관리비 + 식비) × 12, 연 상승률 적용."""
    g = lambda n: deal.get(f"model_inputs.{n}")
    need = ("senior_units", "move_in_pct", "mgmt_fee_month", "meal_fee_month")
    if any(g(n).is_blank or g(n).value is None for n in need):
        deal.review.append({"kind": "운영수지", "path": "tables.senior_ops",
                            "reason": "시니어하우징 5개년 운영수지: 월 관리비·식비(1인)와 운영비 비율이 공개 자료에 없어 표를 만들지 않음 — "
                                      "운영사 제안서·비교 단지 자료 필요"})
        return None
    v = lambda n, d=0.0: (d if g(n).is_blank or g(n).value is None else g(n).value)
    ins = [f"model_inputs.{n}" for n in need + ("fee_growth_pct", "labor_pct", "food_cost_pct", "other_opex_pct")
           if not g(n).is_blank]
    hh = v("senior_units") * v("move_in_pct") / 100
    gr = v("fee_growth_pct") / 100
    mf = lambda x, u="억원": Fact.model(round(x, 2), u, ins)
    cols = [{"key": "item", "label": "구분", "w": 1.8}] + [{"key": f"y{i}", "label": f"{i}년차", "fmt": ",.2f"} for i in range(1, 6)]
    rows = {k: {"item": lab} for k, lab in (("mgmt", "관리비 매출"), ("meal", "식비 매출"), ("rev", "운영 매출 계"),
                                             ("labor", "인건비"), ("food", "식당 부대비용"), ("other", "그 밖 운영비"),
                                             ("exp", "운영비 계"), ("ebitda", "EBITDA"), ("margin", "EBITDA 마진(%)"))}
    for i in range(1, 6):
        f = (1 + gr) ** (i - 1)
        mg = hh * v("mgmt_fee_month") * 12 * f / 1e4
        ml = hh * v("meal_fee_month") * 12 * f / 1e4
        rev = mg + ml
        lb, fd = mg * v("labor_pct") / 100, ml * v("food_cost_pct") / 100
        ot = rev * v("other_opex_pct") / 100
        exp = lb + fd + ot
        for k, x in (("mgmt", mg), ("meal", ml), ("rev", rev), ("labor", lb), ("food", fd), ("other", ot), ("exp", exp),
                     ("ebitda", rev - exp)):
            rows[k][f"y{i}"] = mf(x)
        rows["margin"][f"y{i}"] = mf((rev - exp) / rev * 100 if rev else 0.0, "%")
    rows["rev"]["_total"] = rows["exp"]["_total"] = rows["ebitda"]["_total"] = True
    deal.set_table("senior_ops", "시니어하우징 운영수지(5개년)", cols, list(rows.values()), unit="억원",
                   note="운영 매출 = 세대수 × 입소율 × (월 관리비 + 월 식비) × 12, 연 상승률 복리. 운영비는 매출 대비 비율 입력값. "
                        "보증금 운용수익·보증금 반환 재원은 넣지 않음")
    return rows


def sensitivity(deal, base):
    R.sensitivity(deal, base, NAME, [
        ("기본안", {}), ("평당 보증금 -10%", {"deposit_ppy": 0.9}), ("평당 보증금 +10%", {"deposit_ppy": 1.1}),
        ("입소율 -10%p", {"move_in_pct": ("+", -10)}), ("공사비 +10%", {"construction_ppy": 1.10}),
        ("금리 +1%p", {"pf_rate_pct": ("+", 1.0), "bridge_rate_pct": ("+", 1.0)})],
        grid=(("평당 보증금", ["deposit_ppy"], [0.0, -0.05, -0.10, -0.15]),
              ("공사비", ["construction_ppy"], [0.0, 0.05, 0.10, 0.15])))
