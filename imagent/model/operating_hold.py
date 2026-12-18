"""실물(운용 중인 자산) 매입·보유·매각 모델 — 오피스·물류·리테일 공통.

연 단위(0년 = 매입, 1..N년 보유, N년 말 매각). 금액 억원, 면적 평(임대면적), 단가 원/평/월.
- 임대료 수입 = 임대면적 × 임대료 × 12 × 임대율 × (1 − 렌트프리 개월/12), 매년 임대료 상승률로 증가
- 관리비 수입 = 임대면적 × 관리비 × 12 × 임대율, 매년 비용 상승률로 증가
- 운영비용 = 임대면적 × 운영비용 단가 × 12 (공실 면적 비용도 임대인 부담), 매년 비용 상승률로 증가
- NOI = 임대료 + 관리비 + 기타수입 − 운영비용
- 보유 중 현금흐름 = NOI − 자본적지출(수입의 %) − 운용보수(매입가의 %)
- 대출은 만기 일시상환(이자만 지급). 보증금은 매입 때 승계(자금원), 매각 때 매수자가 승계
- 매각가 = (N+1)년 NOI ÷ 매각 Cap rate, 매각비용 차감
프로젝트(무차입) IRR 은 대출·보증금을 빼고, 자기자본 IRR 은 넣는다.
"""
from __future__ import annotations

from ..facts import Fact
from .finance import irr
from .inputs import Inputs

SPEC = {
    "purchase_price": (["assumptions.purchase_price"], "억원", "매입가(부가세 제외)"),
    "acq_cost_pct": (["assumptions.acq_cost_pct"], "%", "취득부대비용 ÷ 매입가(취득세·중개·실사 등)"),
    "nla_py": (["assumptions.nla_py", "building.nla_py"], "평", "임대면적"),
    "rent_ppy": (["assumptions.rent_ppy"], "원/평/월", "임대료(계약 기준)"),
    "mgmt_ppy": (["assumptions.mgmt_ppy"], "원/평/월", "관리비(임차인 부담)"),
    "deposit_ppy": (["assumptions.deposit_ppy"], "원/평", "보증금"),
    "occupancy_pct": (["assumptions.occupancy_pct"], "%", "임대율(안정화)"),
    "rent_free_months": (["assumptions.rent_free_months"], "개월/년", "렌트프리(연간)"),
    "opex_ppy": (["assumptions.opex_ppy"], "원/평/월", "운영비용(관리·보험·재산세 등, 임대면적 기준)"),
    "rent_growth_pct": (["assumptions.rent_growth_pct"], "%", "임대료 상승률(연)"),
    "opex_growth_pct": (["assumptions.opex_growth_pct"], "%", "관리비·운영비 상승률(연)"),
    "capex_pct": (["assumptions.capex_pct"], "%", "자본적지출 ÷ 총수입"),
    "hold_years": (["assumptions.hold_years"], "년", "보유기간"),
    "exit_cap_pct": (["assumptions.exit_cap_pct"], "%", "매각 Cap rate"),
    "exit_cost_pct": (["assumptions.exit_cost_pct"], "%", "매각비용 ÷ 매각가"),
    "ltv_pct": (["assumptions.ltv_pct"], "%", "선순위 대출 ÷ 매입가"),
    "loan_rate_pct": (["assumptions.loan_rate_pct"], "%", "대출 금리(연, 이자만 지급)"),
    "loan_fee_pct": (["assumptions.loan_fee_pct"], "%", "대출 취급수수료 ÷ 대출액"),
    "other_income": (["assumptions.other_income"], "억원", "기타수입(연, 주차·광고 등, 없으면 빈칸)"),
    "am_fee_pct": (["assumptions.am_fee_pct"], "%", "운용보수 ÷ 매입가(연, 없으면 빈칸)"),
}
OPTIONAL = {"other_income", "am_fee_pct"}       # 빈칸이면 '미반영'으로 표시하고 계산에서 뺀다


def lease_revenue(p: dict, y: int) -> dict:
    """임대형(오피스·물류·리테일): 임대면적 × 단가 × 임대율."""
    occ = p["occupancy_pct"] / 100
    rf = p["rent_free_months"] / 12
    g, go = p["rent_growth_pct"] / 100, p["opex_growth_pct"] / 100
    area = p["nla_py"]
    return {"rent": area * p["rent_ppy"] * 12 / 1e8 * occ * (1 - rf) * (1 + g) ** (y - 1),
            "mgmt": area * p["mgmt_ppy"] * 12 / 1e8 * occ * (1 + go) ** (y - 1),
            "other": (p.get("other_income") or 0.0) * (1 + g) ** (y - 1),
            "opex": area * p["opex_ppy"] * 12 / 1e8 * (1 + go) ** (y - 1)}


def lease_deposits(p: dict) -> float:
    return p["nla_py"] * p["occupancy_pct"] / 100 * p["deposit_ppy"] / 1e8


def compute(p: dict, rev=lease_revenue, deposits_fn=lease_deposits) -> dict:
    N = int(p["hold_years"])
    if N < 1:
        raise ValueError("보유기간은 1년 이상")
    area = p.get("nla_py")
    price = p["purchase_price"]
    acq = price * p["acq_cost_pct"] / 100
    loan = price * p["ltv_pct"] / 100
    fee = loan * p["loan_fee_pct"] / 100
    deposits = deposits_fn(p) if deposits_fn else 0.0
    am = price * (p.get("am_fee_pct") or 0.0) / 100
    equity = price + acq + fee - loan - deposits

    years = []
    for y in range(1, N + 2):
        r = rev(p, y)
        rent, mgmt, other, opex = r["rent"], r["mgmt"], r["other"], r["opex"]
        egi = rent + mgmt + other
        noi = egi - opex
        capex = egi * p["capex_pct"] / 100
        interest = loan * p["loan_rate_pct"] / 100
        years.append({"year": y, "rent": rent, "mgmt": mgmt, "other": other, "egi": egi, "opex": opex,
                      "noi": noi, "capex": capex, "am_fee": am, "cfbd": noi - capex - am,
                      "interest": interest, "dscr": noi / interest if interest else None})
    hold, fwd = years[:N], years[N]
    exit_value = fwd["noi"] / (p["exit_cap_pct"] / 100)
    exit_cost = exit_value * p["exit_cost_pct"] / 100
    exit_net = exit_value - exit_cost

    unlev = [-(price + acq)] + [y["cfbd"] for y in hold]
    unlev[-1] += exit_net
    lev = [-equity] + [y["cfbd"] - y["interest"] for y in hold]
    lev[-1] += exit_net - loan - deposits
    for i, y in enumerate(hold):
        y["equity_cf"] = lev[i + 1] - (exit_net - loan - deposits if i == N - 1 else 0)
    u_irr, l_irr = irr(unlev), irr(lev)
    eq_out = sum(c for c in lev[1:] if c > 0)
    coc = [(y["cfbd"] - y["interest"]) / equity * 100 for y in hold] if equity > 0 else []
    checks = {
        "조달 합계 = 사용 합계(매입 시점)": round((equity + loan + deposits) - (price + acq + fee), 9),
        "NOI = 총수입 − 운영비(보유기간 합)": round(sum(y["noi"] for y in hold) - sum(y["egi"] - y["opex"] for y in hold), 9),
        "자기자본 현금흐름 합 = 무차입 합 − 대출·보증금 효과": round(
            sum(lev) - (sum(unlev) - fee - N * hold[0]["interest"]), 6),
    }
    return {
        "price": price, "acq": acq, "loan": loan, "loan_fee": fee, "deposits": deposits, "equity": equity,
        "noi_y1": hold[0]["noi"], "egi_y1": hold[0]["egi"], "noi_fwd": fwd["noi"],
        "going_in_cap_pct": hold[0]["noi"] / price * 100,
        "exit_value": exit_value, "exit_cost": exit_cost,
        "unlevered_irr_pct": None if u_irr is None else u_irr * 100,
        "levered_irr_pct": None if l_irr is None else l_irr * 100,
        "equity_multiple": (eq_out / equity) if equity > 0 else None,
        "avg_coc_pct": sum(coc) / len(coc) if coc else None,
        "min_dscr": min((y["dscr"] for y in hold if y["dscr"] is not None), default=None),
        "price_ppy": price * 1e4 / area if area else None,      # 만원/평(임대형만)
        "years": hold, "unlevered_cf": unlev, "levered_cf": lev, "checks": checks,
    }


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


def run(deal, name="operating_hold", spec=None, optional=None, rev=lease_revenue, deposits_fn=lease_deposits,
        structure=None, extra=None, post=None) -> dict:
    """extra: [(키, 경로, 단위, 자리수)] 추가 출력, post(res, p): 결과에 섹터별 지표를 더하는 함수."""
    spec, optional = spec or SPEC, OPTIONAL if optional is None else optional
    p, ins = read_inputs_for(deal, spec, optional)
    res = None if ins.missing else compute(p, rev, deposits_fn)
    if res is not None and post:
        post(res, p)
    miss = ("입력 빈칸: " + ", ".join(ins.missing)) if ins.missing else None
    used = ins.paths(*spec.keys())
    for k, path, unit, nd in OUTPUTS + list(extra or []):
        v = None if res is None or res[k] is None else round(res[k], nd)
        deal.set(path, Fact.model(v, unit, used, miss if res is None else None))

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
                        "capex": _mf(-(y["capex"] + y["am_fee"])), "interest": _mf(-y["interest"]),
                        "eq": _mf(y["equity_cf"])})
    deal.set_table("annual_cf", "연도별 운용 현금흐름(매각 제외)", [
        {"key": "year", "label": "연차"}, {"key": "egi", "label": "총수입", "fmt": ",.1f"},
        {"key": "opex", "label": "운영비", "fmt": ",.1f"}, {"key": "noi", "label": "NOI", "fmt": ",.1f"},
        {"key": "capex", "label": "CapEx·보수", "fmt": ",.1f"}, {"key": "interest", "label": "이자", "fmt": ",.1f"},
        {"key": "eq", "label": "배당가능", "fmt": ",.1f"}], ann, unit="억원")

    chk = []
    if res:
        for k, v in res["checks"].items():
            chk.append({"item": k, "value": Fact.model(v, None, [f"model.{name}"]),
                        "verdict": "PASS" if abs(v) < 1e-4 else "FAIL", "basis": "연도별 원장 합산"})
        d = res["min_dscr"]
        chk.append({"item": "최저 DSCR(NOI ÷ 이자)", "value": _mf(d, "배"),
                    "verdict": "PASS" if d is None or d >= 1.2 else "REVIEW", "basis": "1.2배 미만이면 검토 표시(내부 점검 기준)"})
    deal.set_table("model_checks", "모델 검산", [
        {"key": "item", "label": "항목"}, {"key": "value", "label": "검산값"},
        {"key": "verdict", "label": "판정"}, {"key": "basis", "label": "근거"}], chk)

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
        in_rows.append({"desc": desc, "value": deal.get(f"model_inputs.{nm}"), "unit": unit or "", "src": src})
    deal.set_table("inputs", "매입·운용 가정", [
        {"key": "desc", "label": "항목", "w": 3}, {"key": "value", "label": "값", "w": 1.2},
        {"key": "unit", "label": "단위", "w": 0.8}, {"key": "src", "label": "출처", "w": 1.4}], in_rows)
    deal.set_table("structure", "투자구조", [
        {"key": "layer", "label": "구분"}, {"key": "name", "label": "주체"}, {"key": "detail", "label": "내용"}],
        structure or STRUCTURE)
    deal.meta["model"] = {"name": name, "missing_inputs": ins.missing, "inputs_used": ins.used,
                          "not_included": [n for n in optional if n not in ins.used]}
    return {"result": res, "params": p, "missing": ins.missing, "rev": rev, "deposits_fn": deposits_fn}


LEASE_CASES = [("기본안", {}), ("매각 Cap +0.25%p", {"exit_cap_pct": ("+", 0.25)}),
               ("매각 Cap +0.50%p", {"exit_cap_pct": ("+", 0.5)}), ("매각 Cap −0.25%p", {"exit_cap_pct": ("+", -0.25)}),
               ("임대료 −5%", {"rent_ppy": 0.95}), ("임대료 −10%", {"rent_ppy": 0.90}),
               ("임대율 −5%p", {"occupancy_pct": ("+", -5)}), ("금리 +1%p", {"loan_rate_pct": ("+", 1.0)})]


def sensitivity(deal, base: dict, cases=None) -> None:
    cases = cases or LEASE_CASES
    rows = []
    for label, chg in cases:
        r = None
        if base.get("result") is not None:
            p = dict(base["params"])
            for k, v in chg.items():
                p[k] = p[k] + v[1] if isinstance(v, tuple) else p[k] * v
            r = compute(p, base.get("rev", lease_revenue), base.get("deposits_fn", lease_deposits))
        rows.append({"case": label,
                     "exit": _mf(None if r is None else r["exit_value"]),
                     "u_irr": _mf(None if r is None else r["unlevered_irr_pct"], "%"),
                     "l_irr": _mf(None if r is None else r["levered_irr_pct"], "%")})
    deal.set_table("sensitivity", "민감도 분석", [
        {"key": "case", "label": "시나리오", "w": 1.6}, {"key": "exit", "label": "매각가(억원)", "fmt": ",.2f"},
        {"key": "u_irr", "label": "무차입 IRR(%)", "fmt": ".2f"}, {"key": "l_irr", "label": "자기자본 IRR(%)", "fmt": ".2f"}],
        rows, unit="억원, %")
