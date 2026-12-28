"""개발 PFV 재무제표 3종(손익·재무상태·현금흐름) — 월별 원장(pfv_dev 결과)에서 만든다.

현업 개발 모델(A&R → TIC → CF(M)/CF(Y) → IS(M) → BS(M))의 순서를 따른다.
  - 총투자비 항목은 토지 자산화 / 건물 자산화 / 비용화로 나눈다(CAP 표).
  - 금융비용은 준공 월까지 건설중인자산에 더하고(건설자금이자), 그 뒤는 이자비용으로 처리한다.
  - 분양·매각 수익은 청산 월에 한꺼번에 인식한다(인도기준 단순화). 그 전 분양대금은 분양선수금(부채).
  - 시공사 분양불 공사비는 지급 전까지 미지급공사비(부채).
  - 준공 뒤 매각(청산) 전까지 보유하면 건물(건물 자산화 + 건설자금이자)을 정액법 40년(철근콘크리트 기준내용연수)으로
    감가상각하고, 청산 때 장부가(취득원가 − 감가상각누계)를 매출원가로 넘긴다. 합계 이익은 그대로.
  - 법인세는 엔진 값(청산 월, 엑셀 관행)을 쓰고, PFV 배당소득공제(배당가능이익의 90% 이상 배당 시 배당액 공제)를
    적용했을 때의 과세표준을 참고로 함께 낸다.
검산: 매달 자산 = 부채 + 자본, 기초현금 + 현금 증감 = 기말현금, 손익 합계 = 사업이익.
금액 억원.
"""
from __future__ import annotations

import datetime as dt

from . import krtax

LAND = "토지"
BLDG = "건물"
EXP = "비용"
BLDG_LIFE_YEARS = 40          # 법인세법 시행규칙 별표5: 철근콘크리트·철골 건축물 기준내용연수

# 항목별 회계 처리 — 기본은 분류 단위, 예외만 항목으로 적는다
CAT_RULE = {"토지비 등": LAND, "공사비": BLDG, "용역비 및 부대비용": BLDG, "제세공과금": BLDG, "판매비 및 관리비": EXP}
ITEM_RULE = {"토지 재산세": EXP, "토지 종부세": EXP}


def treatment(key: str) -> str:
    cat, name = key.split("|", 1)
    return ITEM_RULE.get(name) or CAT_RULE.get(cat, BLDG)


def _cum(xs):
    out, s = [], 0.0
    for x in xs:
        s += x
        out.append(s)
    return out


def period_labels(T: int, start: str | None) -> tuple[list[int], list[str]]:
    """월 → 기간 번호와 기간 이름. 시작월이 있으면 회계연도(1~12월), 없으면 사업 연차."""
    if start:
        try:
            y, mo = (int(x) for x in str(start)[:7].split("-"))
            idx = [(y * 12 + mo - 1 + m) // 12 for m in range(T)]
            base = idx[0]
            names = [f"{v}년" for v in sorted(set(idx))]
            return [v - base for v in idx], names
        except ValueError:
            pass
    idx = [m // 12 for m in range(T)]
    return idx, [f"{k + 1}년차" for k in range(max(idx) + 1)]


def build(res: dict, start: str | None = None) -> dict:
    T, comp, X = res["months"], res["comp"], res["X"]
    led, rows = res["led"], res["rows"]
    fin = [led["bridge_int"][m] + led["trust"][m] + led["pf_fee"][m] + led["int_a"][m] + led["int_b"][m]
           + led["int_s"][m] + led["int_c"][m] + led.get("undrawn", [0.0] * T)[m] for m in range(T)]
    land_c = [sum(a[m] for k, a in rows.items() if treatment(k) == LAND) for m in range(T)]
    bldg_c = [sum(a[m] for k, a in rows.items() if treatment(k) == BLDG) for m in range(T)]
    exp_c = [sum(a[m] for k, a in rows.items() if treatment(k) == EXP) for m in range(T)]
    cap_fin = [fin[m] if m <= comp else 0.0 for m in range(T)]
    exp_fin = [fin[m] - cap_fin[m] for m in range(T)]
    inflow = led["inflow"]
    op = led["op_income"]

    # 손익(월)
    cip_cum = _cum([land_c[m] + bldg_c[m] + cap_fin[m] for m in range(T)])
    inflow_cum = _cum(inflow)
    revenue = [0.0] * T
    cogs = [0.0] * T
    # 감가상각: 준공 다음 달부터 청산 전 달까지(청산 달은 매각). 대상 = 건물 자산화 + 건설자금이자
    bldg_cost = sum(bldg_c) + sum(cap_fin)
    holds = res.get("kind") != "housing"          # 분양 주택은 재고자산이라 감가상각하지 않음
    dep = [bldg_cost / (BLDG_LIFE_YEARS * 12) if holds and comp < m < X else 0.0 for m in range(T)]
    dep_cum = _cum(dep)
    revenue[X] = inflow_cum[X]
    cogs[X] = cip_cum[X] - dep_cum[X]
    tax = led["tax"]
    ni = [revenue[m] - cogs[m] + op[m] - dep[m] - exp_c[m] - exp_fin[m] - tax[m] for m in range(T)]

    # 재무상태(월말)
    debt = _cum([led["bridge_in"][m] - led["bridge_out"][m] + led["pf_a_in"][m] + led["pf_b_in"][m] + led["pf_c_in"][m]
                 - led["pf_out"][m] + led["senior_in"][m] - led["senior_out"][m] for m in range(T)])
    advance = [inflow_cum[m] if m < X else 0.0 for m in range(T)]
    payable = _cum([led["own_constr_relief"][m] - led["deferred_pay"][m] for m in range(T)])
    cip = [cip_cum[m] if m <= comp and m < X else 0.0 for m in range(T)]
    ppe = [cip_cum[m] - dep_cum[m] if comp < m < X else 0.0 for m in range(T)]
    paid_in = _cum([led["equity_in"][m] - led["eq_principal"][m] for m in range(T)])
    retained = _cum([ni[m] - led["eq_profit"][m] for m in range(T)])
    cash = led["cash_end"]
    assets = [cash[m] + cip[m] + ppe[m] for m in range(T)]
    liab = [debt[m] + advance[m] + payable[m] for m in range(T)]
    equity = [paid_in[m] + retained[m] for m in range(T)]
    bs_gap = max(abs(assets[m] - liab[m] - equity[m]) for m in range(T))

    # 현금흐름(월) — 영업·투자·재무
    cf_sales = [inflow[m] + op[m] for m in range(T)]
    cf_cost = [-(led["cost"][m] - led["own_constr_relief"][m]) - led["deferred_pay"][m] for m in range(T)]
    cf_fin_cost = [-fin[m] for m in range(T)]
    cf_tax = [-tax[m] for m in range(T)]
    cf_borrow = [led["bridge_in"][m] + led["pf_a_in"][m] + led["pf_b_in"][m] + led["pf_c_in"][m] + led["senior_in"][m] for m in range(T)]
    cf_repay = [-(led["bridge_out"][m] + led["pf_out"][m] + led["senior_out"][m]) for m in range(T)]
    cf_eq_in = list(led["equity_in"])
    cf_dist = [-(led["eq_principal"][m] + led["eq_profit"][m]) for m in range(T)]
    net = [cf_sales[m] + cf_cost[m] + cf_fin_cost[m] + cf_tax[m] + cf_borrow[m] + cf_repay[m] + cf_eq_in[m]
           + cf_dist[m] for m in range(T)]
    cf_gap = max(abs((cash[m - 1] if m else 0.0) + net[m] - cash[m]) for m in range(T))
    pl_gap = abs(sum(ni) - (res["revenue"] + res["op_income"] - res["tdc"] - res["corp_tax"]))

    pidx, pnames = period_labels(T, start)

    def by_period(arr, how="sum"):
        out = [0.0] * len(pnames)
        for m in range(T):
            if how == "sum":
                out[pidx[m]] += arr[m]
            else:                       # 기말 잔액
                out[pidx[m]] = arr[m]
        return out

    beg = [0.0] + by_period(cash, "end")[:-1]
    cf_lines = [
        ("기초 현금", beg),
        ("분양·매각·운영 수입", by_period(cf_sales)),
        ("사업비 지급", by_period(cf_cost)),
        ("금융비용", by_period(cf_fin_cost)),
        ("법인세", by_period(cf_tax)),
        ("차입", by_period(cf_borrow)),
        ("차입 상환", by_period(cf_repay)),
        ("출자", by_period(cf_eq_in)),
        ("배당·원금 반환", by_period(cf_dist)),
        ("기말 현금", by_period(cash, "end")),
    ]
    is_lines = [
        ("매출(분양·매각)", by_period(revenue)),
        ("매출원가(자산 장부가)", by_period([-x for x in cogs])),
        ("운영손익", by_period(op)),
        ("감가상각비(보유 중)", by_period([-x for x in dep])),
        ("판매비·관리비·보유세", by_period([-x for x in exp_c])),
        ("이자비용(준공 후)", by_period([-x for x in exp_fin])),
        ("법인세", by_period([-x for x in tax])),
        ("당기순이익", by_period(ni)),
    ]
    bs_lines = [
        ("현금", by_period(cash, "end")),
        ("건설중인자산", by_period(cip, "end")),
        ("유형자산(감가상각 후)", by_period(ppe, "end")),
        ("자산 합계", by_period(assets, "end")),
        ("차입금", by_period(debt, "end")),
        ("분양선수금", by_period(advance, "end")),
        ("미지급공사비", by_period(payable, "end")),
        ("부채 합계", by_period(liab, "end")),
        ("출자금", by_period(paid_in, "end")),
        ("이익잉여금", by_period(retained, "end")),
        ("자본 합계", by_period(equity, "end")),
    ]
    cap = [("토지 자산화", sum(land_c)), ("건물 자산화", sum(bldg_c)), ("건설자금이자(자산화)", sum(cap_fin)),
           ("비용 처리", sum(exp_c)), ("이자비용(준공 후)", sum(exp_fin)), ("감가상각비(보유 중)", sum(dep))]
    # 법인세 참고: PFV 배당소득공제(조세특례제한법 제104조의31, 2028년 말까지 끝나는 사업연도) — 배당가능이익의 90% 이상 배당하면 배당액만큼 소득공제
    pre_tax = sum(ni) + sum(tax)
    # 세후이익 전부를 배당한다고 보고(배당 = 세전이익 − 법인세) 법인세와 배당을 함께 맞춘다(고정점)
    t_ded = 0.0
    for _ in range(60):
        div = max(pre_tax - t_ded, 0.0)
        base_ded = max(pre_tax - div, 0.0)
        t_new = krtax.corporate_tax(base_ded * 100) / 100
        if abs(t_new - t_ded) < 1e-9:
            break
        t_ded = t_new
    tax_ref = {"pre_tax": pre_tax, "dividend": div, "deduct": min(div, max(pre_tax, 0.0)), "base": base_ded,
               "tax_deducted": t_ded, "tax_engine": sum(tax)}
    return {
        "periods": pnames, "cf": cf_lines, "is": is_lines, "bs": bs_lines, "cap": cap, "tax_ref": tax_ref,
        "depreciation": sum(dep),
        "checks": {"bs_gap": bs_gap, "cf_gap": cf_gap, "pl_gap": pl_gap},
        "net_income": sum(ni), "monthly": {"ni": ni, "assets": assets, "liab": liab, "equity": equity},
    }


# ───────────────────────── 부가세 매입세액 납부 → 조기환급 시차
VAT_EXEMPT_ITEMS = {"토지비", "토지취득 부대비용", "취득세 등", "PFV 설립비", "각종 부담금", "학교용지부담금",
                    "토지 재산세", "토지 종부세", "보존등기 취득세", "매입 VAT 불공제", "중도금 이자", "분양보증 수수료"}
REFUND_LAG = 2          # 분기 마지막 달 → 신고(다음 달 25일) → 15일 안 환급: 분기말 + 2개월로 둠


def vat_schedule(res: dict, vat_rate: float = 0.10, rate_pct: float | None = None) -> dict:
    """과세 사업비의 매입세액을 지출 달에 내고, 공제분을 분기별 조기환급으로 돌려받는 일정.
    주택(85㎡ 이하 면세분)은 면세 비율만큼 공제받지 못하고(이미 사업비 '매입 VAT 불공제'), 국민주택 규모 공사비는 면세.
    결과: 미환급 잔액이 가장 큰 달의 금액 = 부가세 대출(또는 자금) 필요 한도."""
    T, rows = res["months"], res["rows"]
    housing = res["kind"] == "housing"
    ex = res.get("vat_exempt_share") or 0.0
    pay = [0.0] * T
    for key, arr in rows.items():
        cat, name = key.split("|", 1)
        if name in VAT_EXEMPT_ITEMS:
            continue
        # 주택: 국민주택 규모 공사 용역은 면세, 그 밖의 과세 매입은 면세 비율만큼 불공제(사업비에 이미 반영)
        share = (1 - ex) if housing else 1.0
        for m in range(T):
            pay[m] += arr[m] * vat_rate * share
    start = res.get("start_date")
    try:
        y, mo = (int(x) for x in str(start)[:7].split("-"))
        k0 = y * 12 + mo - 1
    except (TypeError, ValueError):
        k0 = 0
    refund = [0.0] * T
    for m in range(T):
        q_end = m + (2 - (k0 + m) % 12 % 3)            # 그 분기 마지막 달
        r = min(q_end + REFUND_LAG, T - 1)
        refund[r] += pay[m]
    bal = _cum([pay[m] - refund[m] for m in range(T)])
    peak = max(bal) if bal else 0.0
    peak_m = bal.index(peak) if bal else 0
    interest = sum(b * (rate_pct or 0) / 100 / 12 for b in bal) if rate_pct else None
    pidx, pnames = period_labels(T, start)
    yr = []
    for i, nm in enumerate(pnames):
        ms = [m for m in range(T) if pidx[m] == i]
        yr.append({"period": nm, "paid": sum(pay[m] for m in ms), "refund": sum(refund[m] for m in ms),
                   "end": bal[ms[-1]], "peak": max(bal[m] for m in ms)})
    return {"paid": sum(pay), "peak": peak, "peak_month": peak_m, "interest": interest, "years": yr,
            "monthly": {"pay": pay, "refund": refund, "bal": bal}}
