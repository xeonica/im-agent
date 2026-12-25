"""실물(운용 중인 자산) 매입·보유·매각 모델 — 오피스·물류·리테일 공통(호텔·데이터센터는 수입 함수만 바꿔 씀).

연 단위(0년 = 매입, 1..N년 보유, N년 말 매각). 금액 억원, 면적 평(임대면적), 단가 원/평/월.
모델터(modelter.com) 화면이 보여 주는 지표 구성(세전 레버드 IRR·CoC·멀티플·최소 DSCR, 금리·공실 민감도,
손익분기 Exit Cap·공실률, 목표 IRR 최대 매입가, 보유기간 3~10년 A&R, 렌트롤 WALE·만기 집중·최대 임차인)을
참고해 직접 짰다(모델터 코드는 공개돼 있지 않고 쓰지 않음). 계산 관례 일부는 MIT 라이선스
Agentic-Assets/agent-skills 의 cre-excel-underwriting 참고 문서(매각가 = 다음 해 NOI ÷ Cap, NOI 는
자본적지출·대출 전, Debt yield 는 최초 대출액 기준)를 따랐다.

- 임대료 수입 = 임대면적 × 임대료 × 12 × 임대율 × (1 − 렌트프리 개월/12), 매년 임대료 상승률로 증가
- 관리비 수입 = 임대면적 × 관리비 × 12 × 임대율, 매년 비용 상승률로 증가
- 운영비용 = 임대면적 × 운영비용 단가 × 12 (공실 면적 비용도 임대인 부담), 매년 비용 상승률로 증가
- 렌트롤(임차인별 임대료·만기)이 있으면: 만기 전은 계약 임대료(매년 임대료 상승률), 만기 뒤와 현재 공실은
  시장 임대료(rent_ppy) × 안정화 임대율 × (1 − 렌트프리)로 재임대. 그 해 안에서 만기 전·후를 기간 비율로 나눈다.
- NOI = 임대료 + 관리비 + 기타수입 − 운영비용
- 보유 중 현금흐름 = NOI − 자본적지출(수입의 %) − 운용보수(매입가의 %)
- 대출: 원리금 분할상환 기간을 비우면 만기 일시상환(이자만). 넣으면 거치기간 뒤 연 단위 원리금 균등상환.
  보증금은 매입 때 승계(자금원), 매각 때 매수자가 승계
- 매각가 = (N+1)년 NOI ÷ 매각 Cap rate, 매각비용 차감. 매각 때 남은 대출 잔액 상환
프로젝트(무차입) IRR 은 대출·보증금을 빼고, 자기자본(세전 레버드) IRR 은 넣는다.
"""
from __future__ import annotations

from ..facts import Fact
from .finance import irr
from .inputs import Inputs

SPEC = {
    "purchase_price": (["assumptions.purchase_price"], "억원", "매입가(부가세 제외)"),
    "acq_cost_pct": (["assumptions.acq_cost_pct"], "%", "취득부대비용 ÷ 매입가(취득세·중개·실사 등)"),
    "nla_py": (["assumptions.nla_py", "building.nla_py"], "평", "임대면적"),
    "rent_ppy": (["assumptions.rent_ppy"], "원/평/월", "임대료(시장·계약 기준, 렌트롤이 있으면 재임대 시장 임대료)"),
    "mgmt_ppy": (["assumptions.mgmt_ppy"], "원/평/월", "관리비(임차인 부담)"),
    "deposit_ppy": (["assumptions.deposit_ppy"], "원/평", "보증금"),
    "occupancy_pct": (["assumptions.occupancy_pct"], "%", "임대율(안정화)"),
    "rent_free_months": (["assumptions.rent_free_months"], "개월/년", "렌트프리(연간)"),
    "opex_ppy": (["assumptions.opex_ppy"], "원/평/월", "운영비용(관리·보험·재산세 등, 임대면적 기준)"),
    "rent_growth_pct": (["assumptions.rent_growth_pct"], "%", "임대료 상승률(인상 시점마다, 주기를 비우면 매년)"),
    "rent_step_years": (["assumptions.rent_step_years"], "년", "임대료 인상 주기(비우면 매년 인상)"),
    "opex_growth_pct": (["assumptions.opex_growth_pct"], "%", "관리비·운영비 상승률(연)"),
    "capex_pct": (["assumptions.capex_pct"], "%", "자본적지출 ÷ 총수입"),
    "hold_years": (["assumptions.hold_years"], "년", "보유기간"),
    "exit_cap_pct": (["assumptions.exit_cap_pct"], "%", "매각 Cap rate"),
    "exit_cost_pct": (["assumptions.exit_cost_pct"], "%", "매각비용 ÷ 매각가"),
    "ltv_pct": (["assumptions.ltv_pct"], "%", "선순위 대출 ÷ 매입가"),
    "loan_rate_pct": (["assumptions.loan_rate_pct"], "%", "대출 금리(연)"),
    "loan_fee_pct": (["assumptions.loan_fee_pct"], "%", "대출 취급수수료 ÷ 대출액"),
    "other_income": (["assumptions.other_income"], "억원", "기타수입(연, 주차·광고 등, 없으면 빈칸)"),
    "am_fee_pct": (["assumptions.am_fee_pct"], "%", "운용보수 ÷ 매입가(연, 없으면 빈칸)"),
}
# 대출 상환방식·목표 수익률 — 다른 실물 모델(호텔·데이터센터)도 같이 쓴다. 비우면 일시상환·최대 매입가 생략.
DEBT_SPEC = {
    "amort_years": (["assumptions.amort_years"], "년", "원리금 분할상환 기간(빈칸이면 만기 일시상환)"),
    "io_years": (["assumptions.io_years"], "년", "거치기간(분할상환 전 이자만 내는 기간)"),
    "target_irr_pct": (["assumptions.target_irr_pct"], "%", "목표 자기자본 IRR(최대 매입가 계산용)"),
}
# 보유 중 리파이낸싱·운용사 성과보수 — 실물 모델 공통. 비우면 미반영(기존 결과 그대로).
REFI_SPEC = {
    "refi_year": (["assumptions.refi_year"], "년차", "보유 중 리파이낸싱 시점(그 해 말, 빈칸이면 미반영)"),
    "refi_ltv_pct": (["assumptions.refi_ltv_pct"], "%", "리파이낸싱 LTV(그때 평가액 = 다음 해 NOI ÷ 매각 Cap)"),
    "refi_rate_pct": (["assumptions.refi_rate_pct"], "%", "리파이낸싱 뒤 대출 금리(연, 만기 일시상환)"),
    "refi_fee_pct": (["assumptions.refi_fee_pct"], "%", "리파이낸싱 취급수수료 ÷ 새 대출액"),
}
FUND_SPEC = {
    "hurdle_pct": (["assumptions.hurdle_pct"], "%", "성과보수 기준수익률(연, 투자자 우선 수익)"),
    "carry_pct": (["assumptions.carry_pct"], "%", "성과보수율(기준수익률 초과 이익 중 운용사 몫)"),
}
DEBT_SPEC.update(REFI_SPEC)
DEBT_SPEC.update(FUND_SPEC)
# 재임대 비용 — 임대형만. 렌트롤이 있으면 임차인 만기 면적, 없으면 임대면적 ÷ 평균 임대 기간을 매년 재임대 면적으로 본다.
LEASING_SPEC = {
    "ti_ppy": (["assumptions.ti_ppy"], "원/평", "재임대 임차인 유치비(TI, 새 임차 면적당)"),
    "lc_months": (["assumptions.lc_months"], "개월", "재임대 중개수수료(LC, 월 임대료의 몇 개월분)"),
    "downtime_months": (["assumptions.downtime_months"], "개월", "재임대 공실 기간(만기 뒤 새 임차인 입주까지)"),
    "renewal_pct": (["assumptions.renewal_pct"], "%", "만기 임차인 재계약 비율(재계약분은 TI·LC·공실 없음)"),
    "lease_term_years": (["assumptions.lease_term_years"], "년", "평균 임대 기간(재임대 주기)"),
}
# 리테일 매출 연동 임대료 — 임차인 매출 × 요율이 기본 임대료보다 크면 그 차액(초과 임대료)을 더 받는다.
RETAIL_SPEC = {
    "sales_ppy": (["assumptions.sales_ppy"], "원/평/월", "(리테일) 임차인 매출(임대면적 평당, 월)"),
    "pct_rent_pct": (["assumptions.pct_rent_pct"], "%", "(리테일) 매출 연동 임대료율(매출 대비)"),
    "sales_growth_pct": (["assumptions.sales_growth_pct"], "%", "(리테일) 임차인 매출 상승률(연, 비우면 임대료 상승률)"),
}
# 호텔 운영사 인센티브 보수 — hotel_hold 가 쓴다(가정표 숨김 처리를 위해 여기 둔다).
HOTEL_FEE_SPEC = {
    "incentive_fee_pct": (["assumptions.incentive_fee_pct"], "%", "운영사 인센티브 보수율(조정 GOP 중 소유주 우선수익 초과분 대비)"),
    "owner_priority_pct": (["assumptions.owner_priority_pct"], "%", "소유주 우선수익 ÷ 매입가(연, 인센티브 산정 전 공제)"),
}
SPEC.update(DEBT_SPEC)
SPEC.update(LEASING_SPEC)
SPEC.update(RETAIL_SPEC)
OPTIONAL = {"other_income", "am_fee_pct", "rent_step_years", *DEBT_SPEC, *LEASING_SPEC, *RETAIL_SPEC}
# 입력이 없으면 가정표에 줄을 만들지 않는 선택 항목(가정표가 빈 줄로 길어지지 않게)
QUIET = {*REFI_SPEC, *FUND_SPEC, *LEASING_SPEC, *RETAIL_SPEC, *HOTEL_FEE_SPEC}   # 빈칸이면 '미반영', 계산에서 뺀다

# 판정 기준 — 내부 점검용 참고선(회사 기준 아님, 바꿔 쓸 것)
THRESH = {"irr_ok": 8.0, "irr_low": 5.0, "dscr_min": 1.2, "exit_spread_warn": -0.5, "equity_min_pct": 5.0}
A_R_YEARS = range(3, 11)        # 보유기간별 수익률(A&R) 3~10년


def rent_step(p: dict) -> int:
    """임대료 인상 주기(년). 빈칸·1 미만이면 매년(1)."""
    try:
        return max(int(round(p.get("rent_step_years") or 1)), 1)
    except (TypeError, ValueError):
        return 1


def rent_factor(p: dict, y: int) -> float:
    """y년차 임대료 배수: 인상 주기마다 rent_growth_pct 만큼 올림. 주기 1년이면 (1+g)^(y-1) 과 같다."""
    return (1 + p["rent_growth_pct"] / 100) ** ((y - 1) // rent_step(p))


def pct_rent_on(p: dict) -> bool:
    return bool(p.get("sales_ppy")) and bool(p.get("pct_rent_pct"))


def sales_ppy(p: dict, y: int) -> float:
    g = p.get("sales_growth_pct")
    g = p["rent_growth_pct"] if g is None else g
    return p["sales_ppy"] * (1 + g / 100) ** (y - 1)


def overage_ppy(p: dict, y: int) -> float:
    """y년차 평당 월 초과 임대료(원): max(0, 매출 × 요율 − 기본 임대료). 입력이 없으면 0."""
    if not pct_rent_on(p) or p.get("rent_ppy") is None:
        return 0.0
    return max(0.0, sales_ppy(p, y) * p["pct_rent_pct"] / 100 - p["rent_ppy"] * rent_factor(p, y))


def pct_rent(p: dict, y: int) -> float:
    """y년차 매출 연동 초과 임대료(억원, 임대 중인 면적 = 임대면적 × 임대율 기준)."""
    return p["nla_py"] * p["occupancy_pct"] / 100 * overage_ppy(p, y) * 12 / 1e8 if pct_rent_on(p) else 0.0


def lease_revenue(p: dict, y: int) -> dict:
    """임대형(오피스·물류·리테일): 임대면적 × 단가 × 임대율 (+ 리테일 매출 연동 초과 임대료)."""
    occ = p["occupancy_pct"] / 100
    rf = p["rent_free_months"] / 12
    g, go = p["rent_growth_pct"] / 100, p["opex_growth_pct"] / 100
    area = p["nla_py"]
    pr = pct_rent(p, y)
    return {"pct": pr, "rent": pr + area * p["rent_ppy"] * 12 / 1e8 * occ * (1 - rf) * rent_factor(p, y),
            "mgmt": area * p["mgmt_ppy"] * 12 / 1e8 * occ * (1 + go) ** (y - 1),
            "other": (p.get("other_income") or 0.0) * (1 + g) ** (y - 1),
            "opex": area * p["opex_ppy"] * 12 / 1e8 * (1 + go) ** (y - 1)}


def lease_deposits(p: dict) -> float:
    return p["nla_py"] * p["occupancy_pct"] / 100 * p["deposit_ppy"] / 1e8


def rr_revenue(p: dict, y: int, leases: list[dict]) -> dict:
    """렌트롤 임차인별: 만기 전 계약 임대료, 만기 뒤·공실은 시장 임대료 × 안정화 임대율로 재임대."""
    occ = p["occupancy_pct"] / 100
    rf = p["rent_free_months"] / 12
    gy, goy = rent_factor(p, y), (1 + p["opex_growth_pct"] / 100) ** (y - 1)
    rent = mgmt = 0.0
    for L in leases:
        f = min(max(L["rem_years"] - (y - 1), 0.0), 1.0)       # 그 해 중 계약이 살아 있는 비율
        rent += L["area"] * 12 / 1e8 * gy * (L["rent_ppy"] * f + p["rent_ppy"] * (1 - f) * occ * (1 - rf))
        mg = p["mgmt_ppy"] if L.get("mgmt_ppy") is None else L["mgmt_ppy"]
        mgmt += L["area"] * 12 / 1e8 * goy * (mg * f + p["mgmt_ppy"] * (1 - f) * occ)
    vac = max(p["nla_py"] - sum(L["area"] for L in leases), 0.0)
    rent += vac * p["rent_ppy"] * 12 / 1e8 * gy * occ * (1 - rf)
    mgmt += vac * p["mgmt_ppy"] * 12 / 1e8 * goy * occ
    pr = pct_rent(p, y)
    return {"pct": pr, "rent": rent + pr, "mgmt": mgmt, "other": (p.get("other_income") or 0.0) * (1 + p["rent_growth_pct"] / 100) ** (y - 1),
            "opex": p["nla_py"] * p["opex_ppy"] * 12 / 1e8 * goy}


def rr_rent_by_lease(p: dict, y: int, leases: list[dict]) -> tuple[list[float], float]:
    """rr_revenue 의 임대료를 임차인별로 나눈 값(억원) — 롤오버 현금흐름 표용. 합계는 rr_revenue()["rent"] 와 같다."""
    occ = p["occupancy_pct"] / 100
    rf = p["rent_free_months"] / 12
    gy = rent_factor(p, y)
    per = []
    for L in leases:
        f = min(max(L["rem_years"] - (y - 1), 0.0), 1.0)
        per.append(L["area"] * 12 / 1e8 * gy * (L["rent_ppy"] * f + p["rent_ppy"] * (1 - f) * occ * (1 - rf)))
    vac = max(p["nla_py"] - sum(L["area"] for L in leases), 0.0)
    return per, vac * p["rent_ppy"] * 12 / 1e8 * gy * occ * (1 - rf)


def rr_deposits(p: dict, leases: list[dict]) -> float:
    return sum(L["area"] * (p["deposit_ppy"] if L.get("deposit_ppy") is None else L["deposit_ppy"]) for L in leases) / 1e8


def rr_deposit_balance(p: dict, y: int, leases: list[dict]) -> float:
    """y년 말 보증금 잔액(억원). 만기 전 임차인은 계약 보증금, 만기 뒤 재임대분과 공실 임대분은 시장 보증금 × 안정화 임대율."""
    occ = p["occupancy_pct"] / 100
    bal = 0.0
    for L in leases:
        dep = p["deposit_ppy"] if L.get("deposit_ppy") is None else L["deposit_ppy"]
        bal += L["area"] * (dep if L["rem_years"] > y else p["deposit_ppy"] * occ)
    vac = max(p["nla_py"] - sum(L["area"] for L in leases), 0.0)
    return (bal + vac * p["deposit_ppy"] * occ) / 1e8


def leasing_on(p: dict) -> bool:
    return any(p.get(k) for k in ("ti_ppy", "lc_months", "downtime_months"))


def turnover_area(p: dict, y: int, leases: list[dict] | None) -> float:
    """y년차에 새 임차인을 들여야 하는 면적(평, 재계약 전). 렌트롤: 만기 면적(평균 임대 기간을 넣으면 그 주기로 다시 만기).
    렌트롤이 없으면 임대면적 × 임대율 ÷ 평균 임대 기간."""
    T = p.get("lease_term_years")
    if leases is not None:
        a = 0.0
        for L in leases:
            r = L["rem_years"]
            if r is None or r <= 0:
                continue
            while r <= y:
                if y - 1 < r <= y:
                    a += L["area"]
                    break
                if not T:
                    break
                r += T
        return a
    if not T:
        return 0.0
    return p["nla_py"] * p["occupancy_pct"] / 100 / T


def leasing_costs(p: dict, y: int, leases: list[dict] | None) -> dict:
    """y년차 재임대 공실 손실(임대료)·TI·LC(억원). 입력이 없으면 0."""
    z = {"turnover_py": 0.0, "downtime": 0.0, "ti": 0.0, "lc": 0.0}
    if not leasing_on(p) or p.get("rent_ppy") is None:
        return z
    new = turnover_area(p, y, leases) * (1 - (p.get("renewal_pct") or 0.0) / 100)
    mkt = p["rent_ppy"] * rent_factor(p, y)                       # 그 해 시장 임대료(원/평/월)
    z["turnover_py"] = new
    z["downtime"] = new * mkt * min(p.get("downtime_months") or 0.0, 12) / 1e8
    z["ti"] = new * (p.get("ti_ppy") or 0.0) * (1 + p["opex_growth_pct"] / 100) ** (y - 1) / 1e8
    z["lc"] = new * mkt * (p.get("lc_months") or 0.0) / 1e8
    return z


def annuity(loan: float, r: float, n: int) -> float:
    if n <= 0:
        return 0.0
    return loan / n if r == 0 else loan * r / (1 - (1 + r) ** -n)


def _project(p, rev, deposits_fn, leases):
    """매입 시점 자금과 연도별 원장(보유기간 + A&R 용 여유 연도 + 매각 다음 해)."""
    N = int(p["hold_years"])
    if N < 1:
        raise ValueError("보유기간은 1년 이상")
    Y = max(N, max(A_R_YEARS)) + 1
    price = p["purchase_price"]
    acq = price * p["acq_cost_pct"] / 100
    loan = price * p["ltv_pct"] / 100
    fee = loan * p["loan_fee_pct"] / 100
    if leases is not None:
        deposits = rr_deposits(p, leases)
        rev_fn = lambda q, y: rr_revenue(q, y, leases)  # noqa: E731
    else:
        deposits = deposits_fn(p) if deposits_fn else 0.0
        rev_fn = rev
    am = price * (p.get("am_fee_pct") or 0.0) / 100
    equity = price + acq + fee - loan - deposits
    r = p["loan_rate_pct"] / 100
    A = int(p.get("amort_years") or 0)
    io = int(p.get("io_years") or 0) if A else 0
    pay = annuity(loan, r, A) if A else 0.0
    bal = loan
    lease_kind = leases is not None or rev is lease_revenue
    ry = int(p.get("refi_year") or 0)
    refi = None
    if ry and p.get("refi_ltv_pct") is not None and 1 <= ry < N:
        refi = {"year": ry, "ltv": p["refi_ltv_pct"] / 100, "rate": (p.get("refi_rate_pct") if p.get("refi_rate_pct") is not None
                                                                  else p["loan_rate_pct"]) / 100,
                "fee": (p.get("refi_fee_pct") or 0.0) / 100}
    years = []
    for y in range(1, Y + 1):
        x = rev_fn(p, y)
        lc = leasing_costs(p, y, leases) if lease_kind else leasing_costs({}, y, None)
        rent, mgmt, other, opex = x["rent"] - lc["downtime"], x["mgmt"], x["other"], x["opex"]
        egi = rent + mgmt + other
        noi = egi - opex
        capex = egi * p["capex_pct"] / 100
        leasing = lc["ti"] + lc["lc"]
        interest = bal * r
        principal = min(max(pay - interest, 0.0), bal) if (A and io < y <= io + A) else 0.0
        bal -= principal
        ds = interest + principal
        refi_in = refi_fee = 0.0
        refi_value = None
        if refi and y == refi["year"]:
            x2 = rev_fn(p, y + 1)
            refi_value = (x2["rent"] + x2["mgmt"] + x2["other"] - x2["opex"]) / (p["exit_cap_pct"] / 100)
            new_loan = refi_value * refi["ltv"]
            refi_in, refi_fee = new_loan - bal, new_loan * refi["fee"]
            bal, r, A, pay = new_loan, refi["rate"], 0, 0.0          # 차환 뒤는 새 금리·만기 일시상환
        dep_end = rr_deposit_balance(p, y, leases) if leases is not None else deposits
        dep_beg = years[-1]["dep_end"] if years else deposits
        years.append({"dep_beg": dep_beg, "dep_end": dep_end, "dep_in": dep_end - dep_beg, "year": y, "rent": rent, "mgmt": mgmt, "other": other, "egi": egi, "opex": opex,
                      "noi": noi, "noi_exit": noi + lc["downtime"], "capex": capex, "am_fee": am,
                      "pct_rent": x.get("pct", 0.0), "incentive": x.get("incentive", 0.0), "gop": x.get("gop"),
                      "base_fee": x.get("base_fee"), "agop": x.get("agop"), "priority": x.get("priority"),
                      "turnover_py": lc["turnover_py"], "downtime": lc["downtime"], "ti": lc["ti"], "lc": lc["lc"],
                      "leasing_cost": leasing, "cfbd": noi - capex - am - leasing,
                      "interest": interest, "principal": principal, "debt_service": ds, "bal_end": bal,
                      "refi_in": refi_in, "refi_fee": refi_fee, "refi_value": refi_value, "refi_net": refi_in - refi_fee,
                      "dscr": noi / ds if ds else None})
    return {"N": N, "price": price, "acq": acq, "loan": loan, "fee": fee, "deposits": deposits, "am": am,
            "equity": equity, "years": years, "rev_fn": rev_fn, "refi": refi}


def _eq_cf(y: dict) -> float:
    """연도별 자기자본 현금흐름(매각 제외): 대출 전 현금흐름 − 원리금 + 보증금 증감 + 리파이낸싱 순수령."""
    return y["cfbd"] - y["debt_service"] + y["dep_in"] + y.get("refi_net", 0.0)


COMPARE_HOLDS = (3, 5, 7)


def _exit(P, p, n):
    """n년 말 매각 시 (매각가, 매각비용, 무차입 CF, 자기자본 CF)."""
    yrs = P["years"]
    fwd = yrs[n].get("noi_exit", yrs[n]["noi"])          # 매수자는 재임대 공실 손실을 뺀 안정화 NOI 로 평가
    ev = fwd / (p["exit_cap_pct"] / 100)
    ec = ev * p["exit_cost_pct"] / 100
    net = ev - ec
    unlev = [-(P["price"] + P["acq"])] + [y["cfbd"] for y in yrs[:n]]
    unlev[-1] += net
    # 보증금: 보유 중 증감(재임대·임대율 변화)은 자기자본 현금흐름에, 매각 때 기말 잔액은 매수자가 승계
    lev = [-P["equity"]] + [_eq_cf(y) for y in yrs[:n]]
    lev[-1] += net - yrs[n - 1]["bal_end"] - yrs[n - 1]["dep_end"]
    return ev, ec, unlev, lev


def _multiple(lev, equity):
    return sum(c for c in lev[1:] if c > 0) / equity if equity > 0 else None


def _pct(x):
    return None if x is None else x * 100


def compute(p: dict, rev=lease_revenue, deposits_fn=lease_deposits, leases: list[dict] | None = None,
            opex_fixed: bool = True, solve: bool = True) -> dict:
    """opex_fixed: 운영비가 수입과 따로 움직이는 자산(임대형·데이터센터)만 손익분기 공실률을 계산한다.
    solve: 목표 IRR 최대 매입가(반복 계산)를 구할지."""
    P = _project(p, rev, deposits_fn, leases)
    N, price, acq, loan, fee, deposits, equity = (P[k] for k in ("N", "price", "acq", "loan", "fee", "deposits", "equity"))
    years = P["years"]
    hold, fwd = years[:N], years[N]
    exit_value, exit_cost, unlev, lev = _exit(P, p, N)
    exit_net = exit_value - exit_cost
    for i, y in enumerate(hold):
        y["equity_cf"] = _eq_cf(y)
    u_irr, l_irr = irr(unlev), irr(lev)
    coc = [y["equity_cf"] / equity * 100 for y in hold] if equity > 0 else []
    y1 = hold[0]
    going_in = y1["noi"] / price * 100
    checks = {
        "조달 합계 = 사용 합계(매입 시점)": round((equity + loan + deposits) - (price + acq + fee), 9),
        "NOI = 총수입 − 운영비(보유기간 합)": round(sum(y["noi"] for y in hold) - sum(y["egi"] - y["opex"] for y in hold), 9),
        "자기자본 현금흐름 합 = 무차입 합 − 대출 수수료 − 이자": round(
            sum(lev) - (sum(unlev) - fee - sum(y["interest"] + y["refi_fee"] for y in hold)), 6),
        "대출 원금 상환 + 매각 시 잔액 = 대출액": round(sum(y["principal"] for y in hold) + hold[-1]["bal_end"] - loan
                                                - sum(y["refi_in"] for y in hold), 9),
    }

    # 손익분기 매각 Cap — 자기자본 현금흐름 합이 0(IRR 0%)이 되는 Cap
    s0 = sum(lev) - exit_net
    be_cap = (fwd["noi_exit"] * (1 - p["exit_cost_pct"] / 100) / -s0 * 100) if s0 < 0 else None
    # 손익분기 공실률 — 1년차 NOI 가 1년차 원리금과 같아지는 공실률(잠재 임대료·관리비 기준)
    be_vac = None
    if opex_fixed:
        full = P["rev_fn"]({**p, "occupancy_pct": 100.0}, 1)
        pot = full["rent"] + full["mgmt"]
        if pot > 0:
            be_vac = (1 - (y1["debt_service"] + y1["opex"] - y1["other"]) / pot) * 100
    r = p["loan_rate_pct"] / 100
    A = int(p.get("amort_years") or 0)
    constant = (annuity(1.0, r, A) if A else r) * 100       # 대출 상수(연 원리금 ÷ 대출액)

    hold_tbl = []
    for n in A_R_YEARS:
        ev, _, u, lv = _exit(P, p, n)
        ui, li = irr(u), irr(lv)
        ops = [_eq_cf(y) for y in years[:n]]
        hold_tbl.append({"hold": n, "exit_value": ev, "unlevered_irr_pct": _pct(ui), "levered_irr_pct": _pct(li),
                         "equity_multiple": _multiple(lv, equity), "cum_dist": sum(ops),
                         "sale_net": lv[-1] - ops[-1], "profit": sum(lv)})

    res = {
        "price": price, "acq": acq, "loan": loan, "loan_fee": fee, "deposits": deposits, "equity": equity,
        "noi_y1": y1["noi"], "egi_y1": y1["egi"], "noi_fwd": fwd["noi_exit"], "going_in_cap_pct": going_in,
        "exit_value": exit_value, "exit_cost": exit_cost,
        "unlevered_irr_pct": _pct(u_irr), "levered_irr_pct": _pct(l_irr),
        "equity_multiple": _multiple(lev, equity),
        "coc_y1_pct": coc[0] if coc else None,
        "avg_coc_pct": sum(coc) / len(coc) if coc else None,
        "min_dscr": min((y["dscr"] for y in hold if y["dscr"] is not None), default=None),
        "avg_dscr": (lambda d: sum(d) / len(d) if d else None)([y["dscr"] for y in hold if y["dscr"] is not None]),
        "exit_ppy": exit_value * 1e4 / p["nla_py"] if p.get("nla_py") else None,      # 만원/평(임대형만)
        "price_cagr_pct": ((exit_value / price) ** (1 / N) - 1) * 100 if price > 0 and exit_value > 0 else None,
        "debt_yield_pct": y1["noi"] / loan * 100 if loan else None,
        "debt_constant_pct": constant if loan else None,
        "exit_spread_pct": p["exit_cap_pct"] - going_in,
        "breakeven_exit_cap_pct": be_cap, "breakeven_vacancy_pct": be_vac,
        "equity_share_pct": equity / price * 100 if price else None,
        "loan_balance_exit": hold[-1]["bal_end"],
        "price_ppy": price * 1e4 / p["nla_py"] if p.get("nla_py") else None,      # 만원/평(임대형만)
        "years": hold, "years_all": years, "unlevered_cf": unlev, "levered_cf": lev, "checks": checks,
        "hold_table": hold_tbl, "max_price": None, "max_price_note": None,
    }
    if solve:
        res["max_price"], res["max_price_note"] = max_price(p, rev, deposits_fn, leases, opex_fixed)
    res["flags"] = flags(res, p)
    return res


def max_price(p, rev=lease_revenue, deposits_fn=lease_deposits, leases=None, opex_fixed=True):
    """목표 자기자본 IRR 을 맞추는 최대 매입가(억원). 취득부대비용·LTV·운용보수 비율은 그대로 두고 매입가만 바꾼다."""
    t = p.get("target_irr_pct")
    if t is None:
        return None, "목표 IRR 빈칸"

    def lirr(px):
        q = {**p, "purchase_price": px}
        P = _project(q, rev, deposits_fn, leases)
        if P["equity"] <= 0 or P["equity"] / px * 100 < THRESH["equity_min_pct"]:
            return None
        lev = _exit(P, q, P["N"])[3]
        x = irr(lev)
        if x is None:                       # 부호가 안 바뀜: 전부 손실이면 −∞, 전부 이익이면 +∞ 로 본다
            return float("-inf") if sum(lev) < 0 else float("inf")
        return x * 100
    lo, hi = p["purchase_price"] * 0.2, p["purchase_price"] * 5
    a, b = lirr(lo), lirr(hi)
    if a is None or b is None:
        return None, f"자기자본 비중이 {THRESH['equity_min_pct']:.0f}% 미만이 되는 구간이 있어 생략"
    if not (b <= t <= a):
        return None, "탐색 범위(현 매입가의 0.2~5배) 안에서 목표 IRR 을 맞출 수 없음"
    for _ in range(80):
        m = (lo + hi) / 2
        v = lirr(m)
        if v is None:
            return None, f"자기자본 비중이 {THRESH['equity_min_pct']:.0f}% 미만이 되는 구간이 있어 생략"
        lo, hi = (m, hi) if v > t else (lo, m)
    return (lo + hi) / 2, None


def flags(res: dict, p: dict) -> list[dict]:
    """오류·주의 항목. level: 주의(바로 볼 것) / 검토(확인 권장)."""
    out = []
    li = res["levered_irr_pct"]
    if li is None:
        out.append({"level": "주의", "item": "자기자본 IRR", "msg": "현금흐름 부호가 바뀌지 않아 IRR 을 구할 수 없음"})
    elif li < THRESH["irr_low"]:
        out.append({"level": "주의", "item": "자기자본 IRR", "msg": f"{li:.2f}% — {THRESH['irr_low']:.0f}% 미만"})
    elif li < THRESH["irr_ok"]:
        out.append({"level": "검토", "item": "자기자본 IRR", "msg": f"{li:.2f}% — 참고선 {THRESH['irr_ok']:.0f}% 미만"})
    d = res["min_dscr"]
    if d is not None and d < THRESH["dscr_min"]:
        out.append({"level": "주의" if d < 1.0 else "검토", "item": "최소 DSCR",
                    "msg": f"{d:.2f}배 — {THRESH['dscr_min']}배 미만"})
    sp = res["exit_spread_pct"]
    if sp < THRESH["exit_spread_warn"]:
        out.append({"level": "주의", "item": "매각 Cap", "msg": f"매입 Cap 보다 {-sp:.2f}%p 낮음 — Cap 하락(가격 상승)에 기대는 가정"})
    elif sp < 0:
        out.append({"level": "검토", "item": "매각 Cap", "msg": f"매입 Cap 보다 {-sp:.2f}%p 낮음"})
    es = res["equity_share_pct"]
    if es is not None and es < THRESH["equity_min_pct"]:
        out.append({"level": "주의", "item": "자기자본 비중", "msg": f"매입가의 {es:.1f}% — 차입·보증금 비중이 지나치게 높음"})
    if res["loan"] and res["debt_constant_pct"] is not None and res["going_in_cap_pct"] < res["debt_constant_pct"]:
        out.append({"level": "검토", "item": "레버리지", "msg": f"매입 Cap {res['going_in_cap_pct']:.2f}% < 대출 상수 "
                    f"{res['debt_constant_pct']:.2f}% — 차입이 수익률을 낮추는 구조(역레버리지)"})
    bv = res["breakeven_vacancy_pct"]
    if bv is not None and bv < 0:
        out.append({"level": "주의", "item": "손익분기 공실률", "msg": "만실이어도 1년차 NOI 가 원리금보다 작음"})
    return out


OUTPUTS = [
    ("price", "cost.purchase_price", "억원", 2), ("acq", "cost.acq_cost", "억원", 2),
    ("loan", "finance.loan", "억원", 2), ("loan_fee", "finance.loan_fee", "억원", 2),
    ("deposits", "finance.deposits", "억원", 2), ("equity", "finance.equity", "억원", 2),
    ("egi_y1", "revenue.egi_y1", "억원", 2), ("noi_y1", "revenue.noi_y1", "억원", 2),
    ("noi_fwd", "revenue.noi_exit_fwd", "억원", 2), ("going_in_cap_pct", "returns.going_in_cap_pct", "%", 2),
    ("price_ppy", "cost.price_ppy", "만원/평", 0),
    ("exit_value", "returns.exit_value", "억원", 2),
    ("unlevered_irr_pct", "returns.unlevered_irr_pct", "%", 2),
    ("levered_irr_pct", "returns.levered_irr_pct", "%", 2),
    ("equity_multiple", "returns.equity_multiple", "배", 3),
    ("avg_coc_pct", "returns.avg_coc_pct", "%", 2), ("min_dscr", "returns.min_dscr", "배", 2),
    ("coc_y1_pct", "returns.coc_y1_pct", "%", 2), ("debt_yield_pct", "returns.debt_yield_pct", "%", 2),
    ("debt_constant_pct", "finance.debt_constant_pct", "%", 2), ("loan_balance_exit", "finance.loan_balance_exit", "억원", 2),
    ("exit_spread_pct", "returns.exit_spread_pct", "%p", 2),
    ("breakeven_exit_cap_pct", "returns.breakeven_exit_cap_pct", "%", 2),
    ("breakeven_vacancy_pct", "returns.breakeven_vacancy_pct", "%", 1),
    ("equity_share_pct", "finance.equity_share_pct", "%", 1),
    ("max_price", "returns.max_price_at_target", "억원", 1),
    ("avg_dscr", "returns.avg_dscr", "배", 2), ("exit_ppy", "returns.exit_ppy", "만원/평", 0),
    ("price_cagr_pct", "returns.price_cagr_pct", "%", 2),
]


def read_inputs(deal) -> tuple[dict, Inputs]:
    return read_inputs_for(deal, SPEC, OPTIONAL)


def _mf(v, unit="억원", nd=2, inputs=("model.operating_hold",)):
    return Fact.model(None if v is None else round(v, nd), unit, list(inputs))


STRUCTURE = [
    {"layer": "조달", "name": "투자자(자기자본)", "detail": "출자 {finance.equity}억원"},
    {"layer": "조달", "name": "선순위 대주", "detail": "대출 {finance.loan}억원 · 금리 {model_inputs.loan_rate_pct}%"},
    {"layer": "투자기구", "name": "부동산펀드·리츠", "detail": "매입가 {cost.purchase_price}억원", "emphasis": True},
    {"layer": "자산", "name": "대상 자산", "detail": "임대면적 {model_inputs.nla_py}평"},
    {"layer": "자산", "name": "임차인", "detail": "보증금 승계 {finance.deposits}억원"}]


def read_inputs_for(deal, spec, optional):
    ins = Inputs(deal)
    # 사용자·수집값이 없으면 추정값(estimates.*, 확인 필요)을 쓴다
    p = {n: ins.get(n, *paths, f"estimates.{n}", required=n not in optional) for n, (paths, _, _) in spec.items()}
    return p, ins


_OWN_REVIEW = {"model_flags", "tables.expiry_profile", "tenancy.top_tenant_share_pct"}


def run(deal, name="operating_hold", spec=None, optional=None, rev=lease_revenue, deposits_fn=lease_deposits,
        structure=None, extra=None, post=None, opex_fixed=True, use_rent_roll=True) -> dict:
    """extra: [(키, 경로, 단위, 자리수)] 추가 출력, post(res, p): 결과에 섹터별 지표를 더하는 함수.
    use_rent_roll: 임대형만 렌트롤(임차인별 임대료·만기)로 현금흐름을 짠다."""
    from . import rent_roll as RR
    spec, optional = spec or SPEC, OPTIONAL if optional is None else optional
    p, ins = read_inputs_for(deal, spec, optional)
    deal.review = [r for r in deal.review if not (isinstance(r, dict) and r.get("path") in _OWN_REVIEW)]
    rr = RR.read(deal) if use_rent_roll else None
    leases = rr["leases"] if rr and rr["cash_ready"] else None
    res = None if ins.missing else compute(p, rev, deposits_fn, leases, opex_fixed)
    if res is not None and post:
        post(res, p)
    miss = ("입력 빈칸: " + ", ".join(ins.missing)) if ins.missing else None
    used = ins.paths(*spec.keys()) + (["tables.rent_roll"] if leases else [])
    for k, path, unit, nd in OUTPUTS + list(extra or []):
        v = None if res is None or res.get(k) is None else round(res[k], nd)
        note = miss if res is None else None
        if res is not None and k == "max_price" and v is None:
            note = res.get("max_price_note")
        deal.set(path, Fact.model(v, unit, used, note))

    A_ = int(p.get("amort_years") or 0)
    rep = ("만기 일시상환(보유기간 동안 이자만)" if not A_ else
           (f"거치 {int(p.get('io_years') or 0)}년 뒤 " if p.get("io_years") else "") + f"{A_}년 원리금 균등상환(연 단위)")
    deal.set("finance.repayment", Fact.model(rep, None, ins.paths("amort_years", "io_years") or ["model.loan_terms"]))

    # 매입 시점 자금 사용·조달
    uses = [("매입가", "price"), ("취득부대비용", "acq"), ("대출 수수료", "loan_fee")]
    srcs = [("자기자본", "equity"), ("선순위 대출", "loan"), ("임대보증금 승계", "deposits")]
    tot_u = None if res is None else res["price"] + res["acq"] + res["loan_fee"]
    cols = [{"key": "item", "label": "항목", "w": 2}, {"key": "amount", "label": "금액(억원)", "fmt": ",.2f"},
            {"key": "share", "label": "비중(%)", "fmt": ".1f"}]

    def rows(lst):
        out = []
        for lab, k in lst:
            v = None if res is None else res[k]
            out.append({"item": lab, "amount": _mf(v), "share": _mf(None if v is None else v / tot_u * 100, "%")})
        return out
    u_rows, s_rows = rows(uses), rows(srcs)
    deal.set_table("uses_items", "자금 사용(합계 제외)", cols, u_rows, unit="억원")
    deal.set_table("uses", "자금 사용(Uses)", cols, u_rows + [{"item": "합계", "amount": _mf(tot_u), "share": _mf(100.0 if res else None, "%")}], unit="억원")
    deal.set_table("sources_uses", "자금 조달(Sources)", cols, s_rows + [{"item": "합계", "amount": _mf(tot_u), "share": _mf(100.0 if res else None, "%")}], unit="억원")

    ann = []
    if res:
        for y in res["years"]:
            ann.append({"year": f"{y['year']}년차", "egi": _mf(y["egi"]), "opex": _mf(-y["opex"]), "noi": _mf(y["noi"]),
                        "capex": _mf(-(y["capex"] + y["am_fee"])), "interest": _mf(-y["debt_service"]),
                        "eq": _mf(y["equity_cf"]), "coc": _mf(y["equity_cf"] / res["equity"] * 100 if res["equity"] > 0 else None, "%"),
                        "dscr": _mf(y["dscr"], "배")})
    deal.set_table("annual_cf", "연도별 운용 현금흐름(매각 제외)", [
        {"key": "year", "label": "연차"}, {"key": "egi", "label": "총수입", "fmt": ",.1f"},
        {"key": "opex", "label": "운영비", "fmt": ",.1f"}, {"key": "noi", "label": "NOI", "fmt": ",.1f"},
        {"key": "capex", "label": "CapEx·보수", "fmt": ",.1f"}, {"key": "interest", "label": "원리금", "fmt": ",.1f"},
        {"key": "eq", "label": "배당가능", "fmt": ",.1f"}, {"key": "coc", "label": "배당수익률(%)", "fmt": ".1f"},
        {"key": "dscr", "label": "DSCR(배)", "fmt": ".2f"}],
        ann, unit="억원")

    # 보유기간별 수익률(A&R)
    ar = []
    if res:
        for h in res["hold_table"]:
            ar.append({"hold": f"{h['hold']}년", "exit": _mf(h["exit_value"]), "u": _mf(h["unlevered_irr_pct"], "%"),
                       "l": _mf(h["levered_irr_pct"], "%"), "m": _mf(h["equity_multiple"], "배", 2)})
    deal.set_table("hold_returns", "보유기간별 수익률(A&R)", [
        {"key": "hold", "label": "보유기간"}, {"key": "exit", "label": "매각가(억원)", "fmt": ",.1f"},
        {"key": "u", "label": "무차입 IRR(%)", "fmt": ".2f"}, {"key": "l", "label": "자기자본 IRR(%)", "fmt": ".2f"},
        {"key": "m", "label": "멀티플(배)", "fmt": ".2f"}], ar, unit="억원, %")

    # 3·5·7년 매각 비교 — 보유기간을 바꿨을 때 수익이 어디서 나오는지(배당 vs 매각)
    hc = []
    if res:
        base_n = int(p.get("hold_years") or 0)
        base_l = next((h["levered_irr_pct"] for h in res["hold_table"] if h["hold"] == base_n), None)
        for h in res["hold_table"]:
            if h["hold"] not in COMPARE_HOLDS:
                continue
            hc.append({"hold": f"{h['hold']}년" + (" (기준)" if h["hold"] == base_n else ""),
                       "exit": _mf(h["exit_value"]), "gain": _mf(h["exit_value"] - res["price"]),
                       "dist": _mf(h["cum_dist"]), "sale": _mf(h["sale_net"]), "profit": _mf(h["profit"]),
                       "l": _mf(h["levered_irr_pct"], "%"), "m": _mf(h["equity_multiple"], "배", 2),
                       "d": _mf(h["levered_irr_pct"] - base_l if (h["levered_irr_pct"] is not None and base_l is not None) else None, "%p")})
        best = max((h for h in res["hold_table"] if h["hold"] in COMPARE_HOLDS and h["levered_irr_pct"] is not None),
                   key=lambda h: h["levered_irr_pct"], default=None)
        if best:
            deal.set("returns.best_compare_hold_years", Fact.model(best["hold"], "년", [f"model.{name}"], "3·5·7년 중 자기자본 IRR 최고"))
            deal.set("returns.best_compare_irr_pct", Fact.model(best["levered_irr_pct"], "%", [f"model.{name}"]))
    deal.set_table("hold_compare", "보유기간별 매각 비교(3·5·7년)", [
        {"key": "hold", "label": "보유기간"}, {"key": "exit", "label": "매각가", "fmt": ",.1f"},
        {"key": "gain", "label": "매각가−매입가", "fmt": ",.1f"}, {"key": "dist", "label": "누적 배당", "fmt": ",.1f"},
        {"key": "sale", "label": "매각 순수령", "fmt": ",.1f"}, {"key": "profit", "label": "순이익", "fmt": ",.1f"},
        {"key": "l", "label": "자기자본 IRR(%)", "fmt": ".2f"}, {"key": "m", "label": "멀티플(배)", "fmt": ".2f"},
        {"key": "d", "label": "기준 대비(%p)", "fmt": "+.2f"}], hc, unit="억원, %",
        note="같은 가정에서 매각 시점만 바꿈. 매각가 = 다음 해 NOI ÷ 매각 Cap. 매각 순수령 = 매각가 − 매각비용 − 대출 잔액 − 보증금.")

    chk = []
    if res:
        for k, v in res["checks"].items():
            chk.append({"item": k, "value": Fact.model(v, None, [f"model.{name}"]),
                        "verdict": "PASS" if abs(v) < 1e-4 else "FAIL", "basis": "연도별 원장 합산"})
        d = res["min_dscr"]
        chk.append({"item": "최저 DSCR(NOI ÷ 원리금)", "value": _mf(d, "배"),
                    "verdict": "PASS" if d is None or d >= THRESH["dscr_min"] else "REVIEW",
                    "basis": f"{THRESH['dscr_min']}배 미만이면 검토 표시(내부 점검 기준)"})
    deal.set_table("model_checks", "모델 검산", [
        {"key": "item", "label": "항목"}, {"key": "value", "label": "검산값"},
        {"key": "verdict", "label": "판정"}, {"key": "basis", "label": "근거"}], chk)
    deal.set_table("model_flags", "오류·주의 항목", [
        {"key": "level", "label": "구분"}, {"key": "item", "label": "항목"}, {"key": "msg", "label": "내용", "w": 3}],
        [dict(x) for x in (res or {}).get("flags", [])])
    for x in (res or {}).get("flags", []):
        deal.review.append({"kind": x["level"], "path": "model_flags", "reason": f"{x['item']}: {x['msg']}"})

    # 렌트롤 지표
    rrm = None
    if rr:
        rrm = RR.metrics(rr, p.get("nla_py"), p.get("hold_years"))
        src = ["tables.rent_roll"]
        deal.set("tenancy.wale_area_yr", Fact.model(None if rrm["wale_area_yr"] is None else round(rrm["wale_area_yr"], 2),
                                                    "년", src, None if rrm["wale_area_yr"] is not None else "만기·기준일 필요"))
        deal.set("tenancy.wale_rent_yr", Fact.model(None if rrm["wale_rent_yr"] is None else round(rrm["wale_rent_yr"], 2),
                                                    "년", src, None if rrm["wale_rent_yr"] is not None else "임차인별 임대료 필요"))
        deal.set("tenancy.max_expiry_share_pct", Fact.model(
            None if rrm["max_expiry_share_pct"] is None else round(rrm["max_expiry_share_pct"], 1), "%", src))
        deal.set("tenancy.top_tenant_share_pct", Fact.model(
            None if rrm["top_tenant_share_pct"] is None else round(rrm["top_tenant_share_pct"], 1), "%", src,
            f"{rrm['top_tenant_basis']} 기준" if rrm["top_tenant_basis"] else None))
        deal.set_table("expiry_profile", "보유기간 중 연도별 만기 면적", [
            {"key": "year", "label": "연차"}, {"key": "area", "label": "만기 면적(평)", "fmt": ",.0f"},
            {"key": "share", "label": "임대면적 대비(%)", "fmt": ".1f"}],
            [{"year": f"{e['year']}년차", "area": Fact.model(round(e["area"], 1), "평", src),
              "share": Fact.model(round(e["share_pct"], 1), "%", src)} for e in rrm["expiry_by_year"]], unit="평, %")
        deal.set("tenancy.max_expiry_year", Fact.model(rrm["max_expiry_year"], "년차", src))
        deal.set("tenancy.tenant_count", Fact.model(len({x["tenant"] for x in rr["leases"]}), "개", src))
        deal.set("tenancy.leased_area_py", Fact.model(round(rrm["leased_area_py"], 1), "평", src))
        stk = RR.stacking(rr)
        has_floor = any(r["floor"] for r in stk)
        has_noc = any(r["noc"] is not None for r in stk)
        scols = ([{"key": "floor", "label": "층"}] if has_floor else []) + [
            {"key": "tenant", "label": "임차인", "w": 2}, {"key": "area", "label": "임대면적(평)", "fmt": ",.1f"}]
        if any(r["excl_area"] for r in stk):
            scols.append({"key": "excl", "label": "전용면적(평)", "fmt": ",.1f"})
        scols += [{"key": "share", "label": "임차면적 중 비중(%)", "fmt": ".1f"}, {"key": "expiry", "label": "만기"}]
        if has_noc:
            scols.append({"key": "noc", "label": "NOC(원/전용평)", "fmt": ",.0f"})
        srows = []
        for r in stk:
            d = {"floor": r["floor"] or "", "tenant": r["tenant"], "area": Fact.model(round(r["area"], 1), "평", src),
                 "excl": Fact.model(None if r["excl_area"] is None else round(r["excl_area"], 1), "평", src),
                 "share": Fact.model(None if r["share_pct"] is None else round(r["share_pct"], 1), "%", src),
                 "expiry": r["expiry"] or "",
                 "noc": Fact.model(None if r["noc"] is None else round(r["noc"]), "원", src,
                                   None if r["noc"] is not None else "전용면적·임대료·관리비 필요")}
            srows.append(d)
        deal.set_table("stacking", "층별 임차 현황(Stacking Plan)", scols, srows, unit="평, %")
        deal.set_table("tenant_mix", "임차인별 면적 비중", [
            {"key": "tenant", "label": "임차인", "w": 2}, {"key": "area", "label": "임대면적(평)", "fmt": ",.1f"},
            {"key": "share", "label": "비중(%)", "fmt": ".1f"}],
            [{"tenant": t["tenant"], "area": Fact.model(round(t["area"], 1), "평", src),
              "share": Fact.model(None if t["share_pct"] is None else round(t["share_pct"], 1), "%", src)}
             for t in RR.tenant_mix(rr)], unit="평, %")
        if rrm["max_expiry_share_pct"] is not None and rrm["max_expiry_share_pct"] > 30:
            deal.review.append({"kind": "검토", "path": "tables.expiry_profile",
                                "reason": f"{rrm['max_expiry_year']}년차 만기 면적이 임대면적의 {rrm['max_expiry_share_pct']:.1f}% — 30% 초과 집중"})
        if rrm["top_tenant_share_pct"] is not None and rrm["top_tenant_share_pct"] > 25:
            deal.review.append({"kind": "검토", "path": "tenancy.top_tenant_share_pct",
                                "reason": f"최대 임차인 비중 {rrm['top_tenant_share_pct']:.1f}%({rrm['top_tenant_basis']} 기준) — 25% 초과"})

    _leasing_refi(deal, p, res, name, {"rev": rev, "deposits_fn": deposits_fn, "leases": leases, "opex_fixed": opex_fixed})

    if rev is lease_revenue:
        from .op_extras import rent_path, rollover
        rent_path(deal, p, res, used)
        rollover(deal, p, res, rr, leases)

    in_rows = []
    for nm, (paths, unit, desc) in spec.items():
        path = ins.used.get(nm)
        if path:
            f = deal.get(path)
        elif nm in optional:
            f = Fact.blank(unit=unit, note=f"미반영(빈칸): {desc}")
        else:
            f = Fact.blank(unit=unit, note=f"가정 입력 필요: {desc} ({paths[0]})")
        deal.set(f"model_inputs.{nm}", Fact(**{**f.__dict__, "inputs": list(f.inputs)}))
        src = f.source_id or ("미반영" if nm in optional else "빈칸")
        if path and path.startswith("estimates."):
            src = "추정·확인 필요"
        if nm in QUIET and not path:
            continue
        in_rows.append({"desc": desc, "value": deal.get(f"model_inputs.{nm}"), "unit": unit or "", "src": src})
    deal.set_table("inputs", "매입·운용 가정", [
        {"key": "desc", "label": "항목", "w": 3}, {"key": "value", "label": "값", "w": 1.2},
        {"key": "unit", "label": "단위", "w": 0.8}, {"key": "src", "label": "출처", "w": 1.4}], in_rows)
    deal.set_table("structure", "투자구조", [
        {"key": "layer", "label": "구분"}, {"key": "name", "label": "주체"}, {"key": "detail", "label": "내용"}],
        structure or STRUCTURE)
    deal.meta["model"] = {"name": name, "missing_inputs": ins.missing, "inputs_used": ins.used,
                          "not_included": [n for n in optional if n not in ins.used],
                          "rent_roll_cash": bool(leases)}
    return {"result": res, "params": p, "missing": ins.missing, "rev": rev, "deposits_fn": deposits_fn,
            "leases": leases, "rent_roll": rr, "rent_roll_metrics": rrm, "opex_fixed": opex_fixed,
            "kind": "lease" if (rev is lease_revenue and name == "operating_hold") else name}


def _leasing_refi(deal, p: dict, res: dict | None, name: str, args: dict) -> None:
    """재임대 비용 표(연도별)와 리파이낸싱 요약. 입력이 없으면 표는 비고 장은 빠진다(only_if)."""
    src = [f"model.{name}"]
    lrows = []
    if res and any(y["leasing_cost"] or y["downtime"] for y in res["years"]):
        for y in res["years"]:
            lrows.append({"year": f"{y['year']}년차", "area": _mf(y["turnover_py"], "평", 0, src),
                          "down": _mf(y["downtime"], "억원", 2, src), "ti": _mf(y["ti"], "억원", 2, src),
                          "lc": _mf(y["lc"], "억원", 2, src),
                          "tot": _mf((y["downtime"] + y["ti"] + y["lc"]), "억원", 2, src)})
        tot = sum(y["downtime"] + y["ti"] + y["lc"] for y in res["years"])
        deal.set("leasing.rollover_cost_total", _mf(tot, "억원", 2, src))
        deal.set("leasing.rollover_cost_noi_pct", _mf(tot / sum(y["noi_exit"] for y in res["years"]) * 100, "%", 1, src))
        mx = max(res["years"], key=lambda y: y["downtime"] + y["ti"] + y["lc"])
        deal.set("leasing.rollover_peak_year", Fact.model(mx["year"], "년차", src))
        deal.set("leasing.rollover_peak_cost", _mf(mx["downtime"] + mx["ti"] + mx["lc"], "억원", 2, src))
    deal.set_table("leasing_costs", "재임대 비용(공실 손실·TI·LC)", [
        {"key": "year", "label": "연차"}, {"key": "area", "label": "새 임차 면적(평)", "fmt": ",.0f"},
        {"key": "down", "label": "공실 손실", "fmt": ",.2f"}, {"key": "ti", "label": "TI", "fmt": ",.2f"},
        {"key": "lc", "label": "LC", "fmt": ",.2f"}, {"key": "tot", "label": "합계", "fmt": ",.2f"}], lrows, unit="억원",
        note="새 임차 면적 = 만기 면적 × (1 − 재계약 비율). 공실 손실은 시장 임대료 기준, TI 는 비용 상승률로 증가. "
             "매각가는 공실 손실을 뺀 안정화 NOI 로 평가")
    rf = None
    if res:
        rf = next((y for y in res["years"] if y["refi_value"] is not None), None)
    keys = ("refi_year", "refi_value", "refi_new_loan", "refi_old_bal", "refi_cash_out", "refi_fee", "irr_without_refi")
    if rf is None:
        for k in keys:
            deal.set(f"finance.{k}", Fact.blank(note="리파이낸싱 미반영(차환 연도·LTV 입력 시 계산)"))
        deal.set_table("refi_compare", "리파이낸싱 전후", [{"key": "item", "label": "항목"}], [])
        return
    base = compute({**p, "refi_year": None}, solve=False, **args)
    new_loan = rf["bal_end"]
    deal.set("finance.refi_year", Fact.model(rf["year"], "년차", src))
    deal.set("finance.refi_value", _mf(rf["refi_value"], "억원", 1, src))
    deal.set("finance.refi_new_loan", _mf(new_loan, "억원", 1, src))
    deal.set("finance.refi_old_bal", _mf(new_loan - rf["refi_in"], "억원", 1, src))
    deal.set("finance.refi_cash_out", _mf(rf["refi_net"], "억원", 1, src))
    deal.set("finance.refi_fee", _mf(rf["refi_fee"], "억원", 2, src))
    deal.set("finance.irr_without_refi", _mf(base["levered_irr_pct"], "%", 2, src))
    rows = []
    for lab, a, b, u, nd in [("자기자본 IRR(%)", base["levered_irr_pct"], res["levered_irr_pct"], "%", 2),
                             ("Equity Multiple(배)", base["equity_multiple"], res["equity_multiple"], "배", 2),
                             ("최소 DSCR(배)", base["min_dscr"], res["min_dscr"], "배", 2),
                             ("매각 시 대출 잔액(억원)", base["loan_balance_exit"], res["loan_balance_exit"], "억원", 1),
                             ("보유 중 누적 배당(억원)", sum(y["equity_cf"] for y in base["years"]),
                              sum(y["equity_cf"] for y in res["years"]), "억원", 1)]:
        rows.append({"item": lab, "a": _mf(a, u, nd, src), "b": _mf(b, u, nd, src),
                     "d": _mf(None if a is None or b is None else b - a, u, nd, src)})
    deal.set_table("refi_compare", "리파이낸싱 전후", [
        {"key": "item", "label": "항목", "w": 1.6}, {"key": "a", "label": "차환 없음", "fmt": ",.2f"},
        {"key": "b", "label": "차환 반영", "fmt": ",.2f"}, {"key": "d", "label": "차이", "fmt": ",.2f"}], rows,
        note="평가액 = 차환 다음 해 NOI ÷ 매각 Cap. 차환 뒤는 새 금리로 만기 일시상환")


def _rev_args(base: dict) -> dict:
    return {"rev": base.get("rev", lease_revenue), "deposits_fn": base.get("deposits_fn", lease_deposits),
            "leases": base.get("leases"), "opex_fixed": base.get("opex_fixed", True)}


LEASE_CASES = [("기본안", {}), ("매각 Cap +0.25%p", {"exit_cap_pct": ("+", 0.25)}),
               ("매각 Cap +0.50%p", {"exit_cap_pct": ("+", 0.5)}), ("매각 Cap −0.25%p", {"exit_cap_pct": ("+", -0.25)}),
               ("임대료 −5%", {"rent_ppy": 0.95}), ("임대료 −10%", {"rent_ppy": 0.90}),
               ("임대율 −5%p", {"occupancy_pct": ("+", -5)}), ("금리 +1%p", {"loan_rate_pct": ("+", 1.0)})]
RATE_STEPS = [-1.0, -0.5, 0.0, 0.5, 1.0]          # 금리 변화(%p)
CAP_STEPS = [-0.5, -0.25, 0.0, 0.25, 0.5]         # 매각 Cap 변화(%p)
VAC_STEPS = [0.0, 5.0, 10.0, 15.0]                # 임대율 하락(%p)


def _rerun(base, chg):
    p = dict(base["params"])
    for k, v in chg.items():
        p[k] = p[k] + v[1] if isinstance(v, tuple) else p[k] * v
    return compute(p, base.get("rev", lease_revenue), base.get("deposits_fn", lease_deposits),
                   base.get("leases"), base.get("opex_fixed", True), solve=False)


def sensitivity_grid(base: dict, occ_key: str = "occupancy_pct") -> list[list]:
    """금리 × 공실 격자(자기자본 IRR %). [[금리 변화, IRR, IRR, ...], ...]"""
    out = []
    for dr in RATE_STEPS:
        row = [dr]
        for dv in VAC_STEPS:
            r = _rerun(base, {"loan_rate_pct": ("+", dr), occ_key: ("+", -dv)})
            row.append(r["levered_irr_pct"])
        out.append(row)
    return out


def sensitivity(deal, base: dict, cases=None, occ_key: str = "occupancy_pct", occ_label: str = "임대율") -> None:
    cases = cases or LEASE_CASES
    rows = []
    for label, chg in cases:
        r = None if base.get("result") is None else _rerun(base, chg)
        rows.append({"case": label,
                     "exit": _mf(None if r is None else r["exit_value"]),
                     "u_irr": _mf(None if r is None else r["unlevered_irr_pct"], "%"),
                     "l_irr": _mf(None if r is None else r["levered_irr_pct"], "%"),
                     "dscr": _mf(None if r is None else r["min_dscr"], "배")})
    deal.set_table("sensitivity", "민감도 분석", [
        {"key": "case", "label": "시나리오", "w": 1.6}, {"key": "exit", "label": "매각가(억원)", "fmt": ",.2f"},
        {"key": "u_irr", "label": "무차입 IRR(%)", "fmt": ".2f"}, {"key": "l_irr", "label": "자기자본 IRR(%)", "fmt": ".2f"},
        {"key": "dscr", "label": "최소 DSCR(배)", "fmt": ".2f"}],
        rows, unit="억원, %")
    grid = sensitivity_grid(base, occ_key) if base.get("result") is not None else []
    base["grid"] = grid
    cols = [{"key": "rate", "label": "금리 변화"}] + [{"key": f"v{i}", "label": f"{occ_label} −{v:g}%p", "fmt": ".2f"}
                                                     for i, v in enumerate(VAC_STEPS)]
    grows = []
    for row in grid:
        d = {"rate": f"{row[0]:+.1f}%p"}
        for i, x in enumerate(row[1:]):
            d[f"v{i}"] = _mf(x, "%")
        grows.append(d)
    deal.set_table("sensitivity_grid", "금리·공실 민감도(자기자본 IRR, %)", cols, grows, unit="%")
    # 매각 Cap × 공실(자기자본 IRR) — 현업 IM 의 '민감도 II'
    xcols = [{"key": "cap", "label": "매각 Cap"}] + [{"key": f"v{i}", "label": "기준" if v == 0 else f"{occ_label} −{v:g}%p", "fmt": ".2f"}
                                                    for i, v in enumerate(VAC_STEPS)]
    xrows = []
    if base.get("result") is not None:
        cap0 = base["params"]["exit_cap_pct"]
        for dc in CAP_STEPS:
            d = {"cap": f"{cap0 + dc:.2f}%"}
            for i, dv in enumerate(VAC_STEPS):
                r = _rerun(base, {"exit_cap_pct": ("+", dc), occ_key: ("+", -dv)})
                d[f"v{i}"] = _mf(r["levered_irr_pct"], "%")
            xrows.append(d)
    deal.set_table("exit_grid", f"매각 Cap × {occ_label} 민감도(자기자본 IRR, %)", xcols, xrows, unit="%")
