"""분양형(주거 중심 복합) 개발 사업수지 모델 — 세운641 같은 도시정비형 재개발 PFV 용.

월 단위 현금흐름(0월 = 착공·본PF 기표):
- 토지비·취득세: 0월
- 공사비: 공사기간 동안 균등(직선)
- 설계·감리: 0월 50%, 나머지 공사기간 균등 / 기타 제경비: 공사기간 균등
- 분양: 분양 시작 월에 초기 계약률만큼, 나머지는 준공 전월까지 균등 계약
  계약금은 계약 월, 중도금은 계약 다음 달~준공 전월 균등, 잔금은 준공 다음 달(입주)
- 분양경비: 분양대금 들어오는 비율대로
- 자금: 0월 자기자본 + 본PF 전액 인출, 수수료 0월. 매월 이자 = 대출잔액 × 금리/12
  매월 남는 현금은 본PF 상환 → 상환 끝나면 자기자본에 분배. 모자라면 추가 출자(부족액으로 기록)
금액 단위: 억원, 면적: ㎡·평, 단가: 만원/평
"""
from __future__ import annotations

from ..labels import source as _src_name

from ..facts import Fact
from .finance import irr, annualize_monthly
from .inputs import Inputs, RESIDENTIAL_SALE, RESIDENTIAL_SALE_OPTIONAL
from . import krtax

M2_PER_PY = 3.305785
SPEC = RESIDENTIAL_SALE


def compute(p: dict) -> dict:
    C = int(p["construction_months"])
    s0 = int(p["sale_start_month"])
    T = C + 2                                         # 0..C+1 (C+1 = 입주·잔금)
    gfa_above = p["site_area_m2"] * p["far_pct"] / 100
    gfa_below = gfa_above * p["below_ratio_pct"] / 100
    gfa_total = gfa_above + gfa_below
    resi_gfa = gfa_above * p["resi_share_pct"] / 100
    comm_gfa = gfa_above - resi_gfa
    resi_sale_py = resi_gfa * p["resi_sale_ratio_pct"] / 100 / M2_PER_PY
    comm_sale_py = comm_gfa * p["comm_sale_ratio_pct"] / 100 / M2_PER_PY
    gross_resi = resi_sale_py * p["resi_price_ppy"] / 1e4          # 만원 → 억원(분양가, 과세분은 VAT 포함)
    gross_comm = comm_sale_py * p["comm_price_ppy"] / 1e4
    # 분양 부가세: 85㎡ 초과 주거·비주거 분양가 중 건물분에 VAT 10% 포함 → 공급가액 = 포함가 ÷ 1.1
    bldg = (p.get("bldg_ratio_pct") or 0) / 100
    large = (p.get("resi_large_share_pct") or 0) / 100
    vat = krtax.RATES["vat"]
    vat_resi = gross_resi * large * bldg * vat / (1 + vat)
    vat_comm = gross_comm * bldg * vat / (1 + vat)
    rev_resi = gross_resi - vat_resi
    rev_comm = gross_comm - vat_comm
    revenue = rev_resi + rev_comm

    land = p["land_cost"]
    acq = land * p["acq_tax_pct"] / 100
    constr = gfa_total / M2_PER_PY * p["construction_ppy"] / 1e4
    design = constr * p["design_pct"] / 100
    other = constr * p["other_soft_pct"] / 100
    sales_cost = revenue * p["sales_cost_pct"] / 100

    dep, mid = p["deposit_pct"] / 100, p["middle_pct"] / 100
    bal = 1 - dep - mid
    if bal < -1e-9:
        raise ValueError("계약금+중도금이 100%를 넘음")

    # --- 계약 일정 → 수금
    contract = [0.0] * T
    s0 = min(max(s0, 0), C - 1)
    first = p["initial_sale_pct"] / 100
    contract[s0] += first
    rest_months = list(range(s0 + 1, C))
    if rest_months:
        for m in rest_months:
            contract[m] += (1 - first) / len(rest_months)
    else:
        contract[s0] += 1 - first
    coll = [0.0] * T
    for m, share in enumerate(contract):
        if share == 0:
            continue
        coll[m] += share * dep
        mids = list(range(m + 1, C))
        if mids:
            for k in mids:
                coll[k] += share * mid / len(mids)
        else:
            coll[C] += share * mid
        coll[C + 1] += share * bal
    inflow = [revenue * c for c in coll]

    # --- 비용 일정
    out = {k: [0.0] * T for k in ("land", "acq", "constr", "design", "other", "sales")}
    out["land"][0] = land
    out["acq"][0] = acq
    for m in range(C):
        out["constr"][m] += constr / C
        out["design"][m] += design * 0.5 / C
        out["other"][m] += other / C
    out["design"][0] += design * 0.5
    for m in range(T):
        out["sales"][m] = sales_cost * coll[m]
    cost_m = [sum(out[k][m] for k in out) for m in range(T)]

    # --- 자금 흐름
    E, L = p["equity"], p["pf_loan"]
    r = p["pf_rate_pct"] / 100 / 12
    fee = L * p["pf_fee_pct"] / 100
    bal_loan = L
    cash = E + L - fee
    interest_m = [0.0] * T
    repay_m = [0.0] * T
    equity_cf = [0.0] * T
    equity_cf[0] = -E
    shortfall_total, peak_short = 0.0, 0.0
    min_cash = None
    for m in range(T):
        interest = bal_loan * r
        interest_m[m] = interest
        cash += inflow[m] - cost_m[m] - interest
        if cash < 0:
            shortfall_total += -cash
            peak_short = max(peak_short, -cash)
            equity_cf[m] += cash            # 추가 출자
            cash = 0.0
        if m >= 1 or C == 0:
            pay = min(bal_loan, cash)
            bal_loan -= pay
            repay_m[m] = pay
            cash -= pay
            if bal_loan <= 1e-9 and cash > 0:
                equity_cf[m] += cash
                cash = 0.0
        min_cash = cash if min_cash is None else min(min_cash, cash)
    if cash > 0:
        equity_cf[-1] += cash
        cash = 0.0
    finance = fee + sum(interest_m)
    tdc = land + acq + constr + design + other + sales_cost + finance
    profit = revenue - tdc
    project_cf = [inflow[m] - cost_m[m] for m in range(T)]
    proj_irr = annualize_monthly(irr(project_cf))
    eq_irr = annualize_monthly(irr(equity_cf))
    eq_in = -sum(c for c in equity_cf if c < 0)
    eq_out = sum(c for c in equity_cf if c > 0)

    checks = {
        "수금 합계 = 분양수입": round(sum(inflow) - revenue, 9),
        "월별 비용 합계 = 사업비(금융비 제외)": round(sum(cost_m) - (tdc - finance), 9),
        "본PF 잔액(최종)": round(bal_loan, 9),
        "자금 균형(출자+대출+수입 = 사용+상환+분배)": round(
            (eq_in + L + sum(inflow)) - (sum(cost_m) + fee + sum(interest_m) + sum(repay_m) + eq_out), 6),
    }
    annual = []
    for y in range((T + 11) // 12):
        sl = slice(y * 12, min((y + 1) * 12, T))
        annual.append({"year": y + 1, "inflow": sum(inflow[sl]), "cost": sum(cost_m[sl]),
                       "finance": sum(interest_m[sl]) + (fee if y == 0 else 0),
                       "net": sum(project_cf[sl]) - sum(interest_m[sl]) - (fee if y == 0 else 0)})
    return {
        "gfa_above_m2": gfa_above, "gfa_below_m2": gfa_below, "gfa_total_m2": gfa_total,
        "resi_gfa_m2": resi_gfa, "comm_gfa_m2": comm_gfa,
        "resi_sale_py": resi_sale_py, "comm_sale_py": comm_sale_py,
        "rev_resi": rev_resi, "rev_comm": rev_comm, "revenue": revenue,
        "gross_sale": gross_resi + gross_comm, "vat_deducted": vat_resi + vat_comm,
        "land": land, "acq": acq, "constr": constr, "design": design, "other": other,
        "sales_cost": sales_cost, "pf_fee": fee, "interest": sum(interest_m), "finance": finance,
        "tdc": tdc, "profit": profit, "margin_pct": profit / revenue * 100 if revenue else None,
        "project_irr_pct": None if proj_irr is None else proj_irr * 100,
        "equity_irr_pct": None if eq_irr is None else eq_irr * 100,
        "equity_multiple": eq_out / eq_in if eq_in else None,
        "shortfall_total": shortfall_total, "peak_shortfall": peak_short,
        "months": T, "inflow_m": inflow, "cost_m": cost_m, "interest_m": interest_m,
        "repay_m": repay_m, "equity_cf": equity_cf, "project_cf": project_cf,
        "annual": annual, "checks": checks,
    }


OUTPUTS = [
    # (결과 키, deal 경로, 단위, 반올림, 입력 이름들)
    ("gfa_above_m2", "building.gfa_above_m2", "㎡", 2, ["site_area_m2", "far_pct"]),
    ("gfa_below_m2", "building.gfa_below_m2", "㎡", 2, ["site_area_m2", "far_pct", "below_ratio_pct"]),
    ("gfa_total_m2", "building.gfa_total_m2", "㎡", 2, ["site_area_m2", "far_pct", "below_ratio_pct"]),
    ("resi_sale_py", "building.resi_sale_py", "평", 1, ["site_area_m2", "far_pct", "resi_share_pct", "resi_sale_ratio_pct"]),
    ("comm_sale_py", "building.comm_sale_py", "평", 1, ["site_area_m2", "far_pct", "resi_share_pct", "comm_sale_ratio_pct"]),
    ("rev_resi", "revenue.resi", "억원", 2, ["resi_price_ppy"]),
    ("rev_comm", "revenue.comm", "억원", 2, ["comm_price_ppy"]),
    ("revenue", "revenue.total", "억원", 2, ["resi_price_ppy", "comm_price_ppy"]),
    ("gross_sale", "revenue.gross_sale", "억원", 2, ["resi_price_ppy", "comm_price_ppy"]),
    ("vat_deducted", "revenue.vat_deducted", "억원", 2, ["bldg_ratio_pct", "resi_large_share_pct"]),
    ("land", "cost.land", "억원", 2, ["land_cost"]),
    ("acq", "cost.acq_tax", "억원", 2, ["land_cost", "acq_tax_pct"]),
    ("constr", "cost.construction", "억원", 2, ["construction_ppy"]),
    ("design", "cost.design", "억원", 2, ["construction_ppy", "design_pct"]),
    ("other", "cost.other_soft", "억원", 2, ["construction_ppy", "other_soft_pct"]),
    ("sales_cost", "cost.sales", "억원", 2, ["sales_cost_pct"]),
    ("finance", "cost.finance", "억원", 2, ["pf_loan", "pf_rate_pct", "pf_fee_pct"]),
    ("tdc", "cost.tdc", "억원", 2, []),
    ("profit", "returns.profit", "억원", 2, []),
    ("margin_pct", "returns.margin_pct", "%", 2, []),
    ("project_irr_pct", "returns.project_irr_pct", "%", 2, []),
    ("equity_irr_pct", "returns.equity_irr_pct", "%", 2, ["equity", "pf_loan"]),
    ("equity_multiple", "returns.equity_multiple", "배", 3, ["equity"]),
    ("peak_shortfall", "returns.peak_shortfall", "억원", 2, ["equity", "pf_loan"]),
]


def read_inputs(deal) -> tuple[dict, Inputs]:
    ins = Inputs(deal)
    p = {}
    for name, (paths, unit, desc) in RESIDENTIAL_SALE.items():
        p[name] = ins.get(name, *paths, required=name not in RESIDENTIAL_SALE_OPTIONAL)
    return p, ins


def run(deal) -> dict:
    p, ins = read_inputs(deal)
    all_inputs = ins.paths(*RESIDENTIAL_SALE.keys())
    res = None
    if not ins.missing:
        res = compute(p)
    miss_note = ("입력 빈칸: " + ", ".join(ins.missing)) if ins.missing else None
    for key_, path, unit, nd, _ in OUTPUTS:
        v = None if res is None else res[key_]
        v = None if v is None else round(v, nd)
        deal.set(path, Fact.model(v, unit, all_inputs if res else ins.paths(*_ or []),
                                  miss_note if res is None else None))
    # 표: 사업비 구성, 자금조달, 연도별 현금흐름, 모델 검산
    def mf(v, unit="억원", nd=2, inputs=None):
        return Fact.model(None if v is None else round(v, nd), unit, inputs or ["cost.tdc"])
    tdc = res["tdc"] if res else None
    items = [("토지비", "land"), ("취득세 등", "acq"), ("공사비", "constr"), ("설계·감리", "design"),
             ("기타 제경비", "other"), ("분양경비", "sales_cost"), ("금융비용", "finance")]
    rows = []
    for label, k in items:
        v = res[k] if res else None
        rows.append({"item": label, "amount": mf(v), "share": mf(None if v is None or not tdc else v / tdc * 100, "%")})
    rows.append({"item": "합계", "amount": mf(tdc), "share": mf(100.0 if tdc else None, "%")})
    deal.set_table("cost_breakdown", "총사업비 구성", [
        {"key": "item", "label": "항목", "w": 2}, {"key": "amount", "label": "금액(억원)", "fmt": ",.2f"},
        {"key": "share", "label": "비중(%)", "fmt": ".1f"}], rows, unit="억원")
    if res:
        sale_fund = res["tdc"] - p["equity"] - p["pf_loan"] + res["shortfall_total"]
        src_rows = [("자기자본(출자)", p["equity"]), ("본PF 대출", p["pf_loan"]),
                    ("추가 출자(부족분)", res["shortfall_total"]), ("분양대금 재투입", sale_fund)]
    else:
        src_rows = [("자기자본(출자)", None), ("본PF 대출", None), ("추가 출자(부족분)", None), ("분양대금 재투입", None)]
    deal.set_table("sources_uses", "자금 조달(Sources)", [
        {"key": "item", "label": "조달원", "w": 2}, {"key": "amount", "label": "금액(억원)", "fmt": ",.2f"},
        {"key": "share", "label": "비중(%)", "fmt": ".1f"}],
        [{"item": a, "amount": mf(b), "share": mf(None if b is None or not tdc else b / tdc * 100, "%")} for a, b in src_rows],
        unit="억원")
    ann = []
    if res:
        for a in res["annual"]:
            ann.append({"year": f"{a['year']}년차", "inflow": mf(a["inflow"]), "cost": mf(-a["cost"]),
                        "finance": mf(-a["finance"]), "net": mf(a["net"])})
    deal.set_table("annual_cf", "연도별 현금흐름", [
        {"key": "year", "label": "연차"}, {"key": "inflow", "label": "분양수입", "fmt": ",.1f"},
        {"key": "cost", "label": "사업비", "fmt": ",.1f"}, {"key": "finance", "label": "금융비용", "fmt": ",.1f"},
        {"key": "net", "label": "순현금흐름", "fmt": ",.1f"}], ann, unit="억원")
    chk = []
    if res:
        for k, v in res["checks"].items():
            ok = abs(v) < 1e-4
            chk.append({"item": k, "value": Fact.model(v, None, ["model.residential_sale"]),
                        "verdict": "PASS" if ok else "FAIL", "basis": "월별 원장 합산"})
        chk.append({"item": "월 최대 자금 부족(추가 출자 필요)", "value": Fact.model(round(res["peak_shortfall"], 2), "억원", ["model.residential_sale"]),
                    "verdict": "PASS" if res["peak_shortfall"] < 1e-6 else "REVIEW", "basis": "자기자본+PF로 부족한 달의 최대액"})
    deal.set_table("model_checks", "모델 검산", [
        {"key": "item", "label": "항목"}, {"key": "value", "label": "검산값"},
        {"key": "verdict", "label": "판정"}, {"key": "basis", "label": "근거"}], chk)
    # 파이 차트용(합계 행 제외)
    t = deal.tables["cost_breakdown"]
    deal.set_table("cost_breakdown_items", "총사업비 구성(합계 제외)", t["columns"], t["rows"][:-1], unit="억원")
    # 실제 쓴 입력값: model_inputs.<이름> 에 원래 Fact(출처 포함)를 그대로 복사
    in_rows = []
    for name, (paths, unit, desc) in RESIDENTIAL_SALE.items():
        path = ins.used.get(name)
        f = deal.get(path) if path else Fact.blank(unit=unit, note=f"가정 입력 필요: {desc} ({paths[0]})")
        deal.set(f"model_inputs.{name}", Fact(**{**f.__dict__, "inputs": list(f.inputs)}))
        in_rows.append({"desc": desc, "value": deal.get(f"model_inputs.{name}"),
                        "unit": unit or "", "src": _src_name(deal, f.source_id) or "빈칸"})
    deal.set_table("inputs", "사업수지 가정", [
        {"key": "desc", "label": "항목", "w": 3}, {"key": "value", "label": "값", "w": 1.2},
        {"key": "unit", "label": "단위", "w": 0.8}, {"key": "src", "label": "출처", "w": 1.4}], in_rows)
    # 투자구조(조달 → PFV → 사업)
    deal.set_table("structure", "투자구조", [
        {"key": "layer", "label": "구분"}, {"key": "name", "label": "주체"}, {"key": "detail", "label": "내용"}], [
        {"layer": "조달", "name": "자기자본(출자)", "detail": deal.get("model_inputs.equity")},
        {"layer": "조달", "name": "본PF 대주", "detail": deal.get("model_inputs.pf_loan")},
        {"layer": "사업주체", "name": "PFV(프로젝트금융투자회사)", "detail": "총사업비 {cost.tdc}억원", "emphasis": True},
        {"layer": "사업", "name": "주거 분양", "detail": "분양수입 {revenue.resi}억원"},
        {"layer": "사업", "name": "비주거 분양", "detail": "분양수입 {revenue.comm}억원"}])
    deal.meta["model"] = {"name": "residential_sale", "missing_inputs": ins.missing, "inputs_used": ins.used}
    if res and p.get("bldg_ratio_pct") is None and (p["comm_price_ppy"] or p.get("resi_large_share_pct")):
        deal.review.append({"path": "revenue.vat_deducted", "kind": "검토",
                            "reason": "분양 부가세 미반영: 건물분 비율(bldg_ratio_pct)이 빈칸이라 비주거·85㎡ 초과 분양가의 "
                                      "건물분 VAT를 빼지 않았음 — 분양가 토지·건물 배분(감정평가) 필요"})
    from . import recon_charge
    recon_charge.apply(deal)
    return {"result": res, "params": p, "missing": ins.missing}


def sensitivity(deal, base: dict) -> None:
    """분양가·공사비·공기 변화에 따른 사업이익·이익률·자기자본 IRR."""
    cases = [("기본안", {}), ("분양가 -10%", {"resi_price_ppy": 0.9, "comm_price_ppy": 0.9}),
             ("분양가 -5%", {"resi_price_ppy": 0.95, "comm_price_ppy": 0.95}),
             ("분양가 +5%", {"resi_price_ppy": 1.05, "comm_price_ppy": 1.05}),
             ("공사비 +5%", {"construction_ppy": 1.05}), ("공사비 +10%", {"construction_ppy": 1.10}),
             ("공기 +6개월", {"construction_months": ("+", 6)}),
             ("금리 +1%p", {"pf_rate_pct": ("+", 1.0)})]
    rows = []
    ok = base.get("result") is not None
    for label, chg in cases:
        if ok:
            p = dict(base["params"])
            for k, v in chg.items():
                p[k] = p[k] + v[1] if isinstance(v, tuple) else p[k] * v
            r = compute(p)
            vals = (r["profit"], r["margin_pct"], r["equity_irr_pct"])
        else:
            vals = (None, None, None)
        rows.append({"case": label,
                     "profit": Fact.model(None if vals[0] is None else round(vals[0], 2), "억원", ["model.residential_sale"]),
                     "margin": Fact.model(None if vals[1] is None else round(vals[1], 2), "%", ["model.residential_sale"]),
                     "eq_irr": Fact.model(None if vals[2] is None else round(vals[2], 2), "%", ["model.residential_sale"])})
    deal.set_table("sensitivity", "민감도 분석", [
        {"key": "case", "label": "시나리오", "w": 1.6}, {"key": "profit", "label": "사업이익(억원)", "fmt": ",.2f"},
        {"key": "margin", "label": "이익률(%)", "fmt": ".2f"}, {"key": "eq_irr", "label": "자기자본 IRR(%)", "fmt": ".2f"}],
        rows, unit="억원, %")
