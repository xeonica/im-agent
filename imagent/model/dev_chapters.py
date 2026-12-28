"""개발 IM 추가 장 — 층별 개발규모, 단계별 재원, 토지 취득세 시나리오, 토지비 평당가.

모두 월별 PFV 엔진(pfv_dev) 결과·입력에서 나온 값이다. 새 가정을 지어 넣지 않는다.
- 단계: ① 토지 취득 ~ 착공 전(0 ~ 착공월−1), ② 공사기간(착공월 ~ 준공월), ③ 준공 후 ~ 청산(준공월+1 ~ 청산월).
- 취득세 시나리오: 토지 취득세율만 바꿔 같은 엔진으로 다시 계산(사업이익·IRR 변화). 세율 4.6%(일반)·9.4%(과밀억제권역 중과)는
  지방세법 표준세율(농특세·지방교육세 포함)로, 딜별 적용 여부는 확인 필요.
"""
from __future__ import annotations

from ..facts import Fact
from . import pfv_dev
from .finance import irr, annualize_monthly

M2_PER_PY = 3.305785
ACQ_SCENARIOS = [("일반 세율(중과 배제)", 4.6), ("과밀억제권역 중과", 9.4)]


def _m(v, unit, src, nd=2, note=None):
    return Fact.model(None if v is None else round(v, nd), unit, src if isinstance(src, list) else [src], note)


def build(deal, p: dict, kind: str, res: dict | None, src: str) -> None:
    floor_program(deal, p, res, src)
    phase_funding(deal, res, src)
    acq_tax_scenarios(deal, p, kind, res, src)
    land_unit_price(deal, p, res, src)
    pref_waterfall(deal, res, src)
    pf_tranches(deal, p, res, src)


def pf_tranches(deal, p, res, src):
    """대출 트랜치 구조: 상환 순위·금액·금리·인출·상환 시점·누적 LTC/LTV. 엔진 원장에서 그대로 읽는다(새 가정 없음)."""
    if not res:
        return
    led, S, comp, X = res["led"], res["S"], res["comp"], res["X"]
    tdc, rev = res["tdc"], res["revenue"]
    first = lambda arr: next((m for m, v in enumerate(arr) if v > 1e-9), None)  # noqa: E731
    pf_end = comp + 1 if res["senior"] else X
    done = res.get("pf_repaid_month") or {}
    early = " · 분양대금으로 중도 상환" if res.get("pf_early_repaid") else ""
    rb = p.get("pf_b_rate_pct") if p.get("pf_b_rate_pct") is not None else p.get("pf_rate_pct")
    items = [("선순위", "브릿지론 선순위", res["bridge_senior"], p.get("bridge_rate_pct"), 0, S, "토지 취득 시 인출 → 착공 때 본PF로 차환"),
             ("후순위", "브릿지론 후순위", res["bridge_sub"], p.get("bridge_rate_pct"), 0, S, "착공 전 부족분, 착공 때 본PF로 차환"),
             ("선순위", "본PF Tr.A", res["pf_a"], p.get("pf_rate_pct"), first(led["pf_a_in"]), done.get("a", pf_end), "착공 일시 인출" + early),
             ("중순위", "본PF Tr.B", res["pf_b_total"], rb, first(led["pf_b_in"]), done.get("b", pf_end), "착공~청산 월별 부족분" + early),
             ("후순위", "본PF Tr.C", res.get("pf_c") or 0.0, p.get("pf_c_rate_pct"), first(led["pf_c_in"]), done.get("c", pf_end),
              "착공 인출, Tr.A·B 다음 상환" + early),
             ("선순위", "준공 후 선순위", res["senior"], p.get("senior_rate_pct") or p.get("pf_rate_pct"),
              first(led["senior_in"]), X, "준공 때 본PF 차환, 청산 때 상환")]
    # 준공 후 선순위는 준공 때 본PF를 갚고 새로 받는 대출 — 차환 뒤 본PF 잔액이 남으면(선순위보다 앞선 순위가 아니므로)
    # 그 잔액만 더한다. 이 엔진은 준공 때 본PF를 모두 갚으므로 보통 0.
    pf_left = 0.0
    if res["senior"]:
        t = min(comp + 1, len(led["pf_out"]) - 1)
        pf_left = max(sum(led[k][m] for k in ("pf_a_in", "pf_b_in", "pf_c_in") for m in range(t + 1))
                      - sum(led["pf_out"][m] for m in range(t + 1)), 0.0)
        if pf_left < 1e-6:
            pf_left = 0.0
    rows, cum = [], 0.0
    for rank, name, amt, rate, d, r, note in items:
        if not amt or amt < 1e-9:
            continue
        if name.startswith("본PF"):
            cum = cum_in = cum + amt
        elif name.startswith("준공"):
            cum_in = amt + pf_left
            if pf_left:
                note += f"(차환 뒤 남은 본PF {pf_left:,.1f}억원 포함)"
        else:
            cum_in = amt
        rows.append({"rank": rank, "name": name, "amount": _m(amt, "억원", src, 1), "rate": _m(rate, "%", src, 2),
                     "draw": _m(None if d is None else d + 1, "개월차", src, 0), "repay": _m(r + 1, "개월차", src, 0),
                     "ltc": _m(cum_in / tdc * 100 if tdc else None, "%", src, 1),
                     "ltv": _m(cum_in / rev * 100 if rev else None, "%", src, 1), "note": note})
    deal.set_table("pf_tranches", "대출 트랜치 구조(상환 순위·차환 시점)", [
        {"key": "rank", "label": "순위", "w": 0.6}, {"key": "name", "label": "트랜치", "w": 1.3},
        {"key": "amount", "label": "금액(억원)", "fmt": ",.1f"}, {"key": "rate", "label": "금리(%)", "fmt": ".2f"},
        {"key": "draw", "label": "인출(개월차)", "fmt": ",.0f"}, {"key": "repay", "label": "상환(개월차)", "fmt": ",.0f"},
        {"key": "ltc", "label": "누적 LTC(%)", "fmt": ".1f"}, {"key": "ltv", "label": "누적 LTV(%)", "fmt": ".1f"},
        {"key": "note", "label": "비고", "w": 1.8}], rows, unit="억원, %",
        note="누적 LTC = 같은 단계 안에서 상환 순위까지 더한 대출 ÷ 총사업비, 누적 LTV = 같은 값 ÷ 분양·매각수입(운영 NOI 제외). "
             "단계는 브릿지론(착공 전) → 본PF(공사기간) → 준공 후 선순위(준공~청산)로 나뉘고, 앞 단계 대출은 다음 단계 대출로 "
             "차환돼 겹치지 않음(준공 후 선순위는 자기 금액만, 차환 뒤 남은 본PF가 있으면 그 잔액만 더함)")
    deal.set("finance.refi_month", _m(S + 1, "개월차", src, 0, "브릿지론 → 본PF 차환(착공)"))
    deal.set("finance.pf_tranche_count", _m(sum(1 for r in rows if r["name"].startswith("본PF")), "개", src, 0))


def floor_program(deal, p, res, src):
    fa, fb = p.get("floors_above"), p.get("floors_below")
    rows = []
    if res:
        ga, gt = res["gfa_above_m2"], res["gfa_total_m2"]
        gb = gt - ga
        ins = [src, "model_inputs.floors_above", "model_inputs.floors_below"]
        for lab, fl, g in (("지상층", fa, ga), ("지하층", fb, gb)):
            rows.append({"zone": lab, "floors": _m(fl, "층", ins, 0, None if fl else "층수 입력 필요"),
                         "gfa": _m(g, "㎡", ins), "gfa_py": _m(g / M2_PER_PY, "평", ins, 1),
                         "per_floor": _m(g / fl if fl else None, "㎡", ins, 1, None if fl else "층수 입력 필요"),
                         "share": _m(g / gt * 100 if gt else None, "%", ins, 1)})
        rows.append({"zone": "합계", "floors": _m((fa or 0) + (fb or 0) if (fa or fb) else None, "층", ins, 0),
                     "gfa": _m(gt, "㎡", ins), "gfa_py": _m(gt / M2_PER_PY, "평", ins, 1),
                     "per_floor": Fact.blank(note="합계 행은 층당 평균 없음"), "share": _m(100.0, "%", ins, 1)})
    deal.set_table("floor_program", "층별 개발규모(지상·지하)", [
        {"key": "zone", "label": "구분"}, {"key": "floors", "label": "층수", "fmt": ",.0f"},
        {"key": "gfa", "label": "연면적(㎡)", "fmt": ",.1f"}, {"key": "gfa_py", "label": "연면적(평)", "fmt": ",.1f"},
        {"key": "per_floor", "label": "층당 평균(㎡)", "fmt": ",.1f"}, {"key": "share", "label": "비중(%)", "fmt": ".1f"}],
        rows, unit="㎡, 평")


def _phase_ranges(res):
    S, comp, X = res["S"], res["comp"], res["X"]
    return [("① 토지 취득~착공 전", 0, S), ("② 공사기간", S, comp + 1), ("③ 준공 후~청산", comp + 1, X + 1)]


def phase_funding(deal, res, src):
    cols = [{"key": "item", "label": "구분", "w": 2.2}]
    rows = []
    if res:
        led, rv, cost_m = res["led"], res["rv"], res["cost_m"]
        ph = _phase_ranges(res)
        for i, (lab, a, b) in enumerate(ph):
            cols.append({"key": f"p{i}", "label": f"{lab}({a + 1}~{b}개월)" if b > a else lab, "fmt": ",.1f"})
        cols.append({"key": "tot", "label": "합계", "fmt": ",.1f"})

        def sm(arrs, a, b):
            return sum(sum(x[a:b]) for x in arrs)
        lines = [
            ("[사용] 사업비(금융비 제외)", [cost_m]),
            ("[사용] 금융비(이자·수수료·신탁)", [led["trust"], led["bridge_int"], led["pf_fee"], led["int_a"], led["int_b"], led["int_c"], led["int_s"],
                                                      led.get("undrawn", [0.0] * len(led["int_a"]))]),
            ("[사용] 대출 상환", [led["bridge_out"], led["pf_out"], led["senior_out"]]),
            ("[사용] 법인세", [led["tax"]]),
            ("[사용] 출자자 원금 상환·배당", [led["eq_principal"], led["eq_profit"]]),
            ("[조달] 자기자본(추가 출자 포함)", [led["equity_in"]]),
            ("[조달] 브릿지론", [led["bridge_in"]]),
            ("[조달] 본PF Tr.A", [led["pf_a_in"]]),
            ("[조달] 본PF Tr.B", [led["pf_b_in"]]),
            ("[조달] 본PF Tr.C(후순위)", [led["pf_c_in"]]),
            ("[조달] 준공 후 선순위", [led["senior_in"]]),
            ("[조달] 분양·매각·운영 수입", [rv["inflow"], rv["op_income"]]),
        ]
        for lab, arrs in lines:
            vals = [sm(arrs, a, b) for _, a, b in ph]
            if all(abs(v) < 1e-9 for v in vals):
                continue
            r = {"item": lab, "tot": _m(sum(vals), "억원", src, 2)}
            for i, v in enumerate(vals):
                r[f"p{i}"] = _m(v, "억원", src, 2)
            rows.append(r)
    deal.set_table("phase_funding", "단계별 재원 조달·사용(억원)", cols, rows, unit="억원")


def acq_tax_scenarios(deal, p, kind, res, src):
    rows = []
    if res:
        cur = p["acq_tax_pct"]
        relief = p.get("acq_tax_relief_pct") or 0
        cases = [("현재 가정", cur, relief)] + [(lab, r, 0) for lab, r in ACQ_SCENARIOS if abs(r - cur) > 1e-9]
        if relief:
            cases.append((f"현재 세율 · 감면 없음", cur, 0))
        for lab, rate, rel in cases:
            q = {**p, "acq_tax_pct": rate, "acq_tax_relief_pct": rel}
            r = res if (rate == cur and rel == relief) else pfv_dev.compute(q, kind)
            land_tax = p["land_cost"] * rate / 100 * (1 - rel / 100)
            rows.append({"case": lab, "rate": _m(rate, "%", ["model_inputs.acq_tax_pct"], 2),
                         "relief": _m(rel, "%", ["model_inputs.acq_tax_relief_pct"], 1),
                         "tax": _m(land_tax, "억원", src), "profit": _m(r["profit"], "억원", src),
                         "eq_irr": _m(r["equity_irr_pct"], "%", src)})
    deal.set_table("acq_tax_scenarios", "토지 취득세 시나리오(세율 확인 필요)", [
        {"key": "case", "label": "시나리오", "w": 1.8}, {"key": "rate", "label": "세율(%)", "fmt": ".2f"},
        {"key": "relief", "label": "감면(%)", "fmt": ".1f"}, {"key": "tax", "label": "토지 취득세 등(억원)", "fmt": ",.2f"},
        {"key": "profit", "label": "사업이익(억원)", "fmt": ",.2f"}, {"key": "eq_irr", "label": "자기자본 IRR(%)", "fmt": ".2f"}],
        rows, unit="억원, %")


def land_unit_price(deal, p, res, src):
    """사업 토지비 ÷ 대지면적(평) — 토지 매입 사례 중앙값과 비교하는 값."""
    area = p.get("site_area_m2")
    land = p.get("land_cost")
    ok = bool(area) and land is not None
    v = land * 1e4 / (area / M2_PER_PY) if ok else None      # 억원 → 만원
    deal.set("cost.land_ppy", _m(v, "만원/평", ["model_inputs.land_cost", "model_inputs.site_area_m2"], 0,
                                 None if ok else "토지비·대지면적 필요"))
    med = deal.get("market.land_ppy_median")
    if ok and not med.is_blank and med.value:
        deal.set("market.land_premium_pct", _m((v / med.value - 1) * 100, "%",
                                               ["cost.land_ppy", "market.land_ppy_median"], 1))
    else:
        deal.set("market.land_premium_pct", Fact.blank(unit="%", note="토지 매입 사례 또는 토지비 없음"))


# 우선주·보통주 워터폴(오피스 개발 PFV 등). 비율·우선수익률을 넣지 않으면 아래 가정으로 '예시'를 보여 준다(확인 필요).
PREF_DEFAULTS = {"pref_equity_pct": 50.0, "pref_return_pct": 7.0, "pref_upside_pct": 0.0}
PREF_LABEL = {"pref_equity_pct": "우선주 비중(자기자본 대비)", "pref_return_pct": "우선주 우선수익률(연복리)",
              "pref_upside_pct": "잔여이익 중 우선주 참가 비율"}


def _assume(deal, name):
    f = deal.get(f"assumptions.{name}")
    if f.value is not None:
        return float(f.value), f"assumptions.{name}", False
    return PREF_DEFAULTS[name], None, True


def waterfall_split(e_in: list, dist: list, f: float, r_annual: float, upside: float) -> dict:
    """월별 출자(e_in)·분배(dist)를 우선수익 → 우선주 원금 → 보통주 원금 → 잔여(참가 비율) 순으로 나눈다."""
    rm = (1 + r_annual) ** (1 / 12) - 1
    bp = bc = acc = 0.0
    tiers = {"pref_ret": 0.0, "pref_cap": 0.0, "com_cap": 0.0, "res_pref": 0.0, "res_com": 0.0}
    cf_p, cf_c = [], []
    for m in range(len(e_in)):
        acc += (bp + acc) * rm
        bp += e_in[m] * f
        bc += e_in[m] * (1 - f)
        d = max(dist[m], 0.0)
        a = min(d, acc); acc -= a; d -= a
        b = min(d, bp); bp -= b; d -= b
        c = min(d, bc); bc -= c; d -= c
        tiers["pref_ret"] += a; tiers["pref_cap"] += b; tiers["com_cap"] += c
        tiers["res_pref"] += d * upside; tiers["res_com"] += d * (1 - upside)
        cf_p.append(-e_in[m] * f + a + b + d * upside)
        cf_c.append(-e_in[m] * (1 - f) + c + d * (1 - upside))
    def stats(cf):
        inn = -sum(x for x in cf if x < 0)
        r = annualize_monthly(irr(cf)) if inn else None
        return (None if r is None else r * 100), (sum(x for x in cf if x > 0) / inn if inn else None), inn
    tiers["unpaid_pref"] = acc
    tiers["pref"], tiers["com"] = stats(cf_p), stats(cf_c)
    return tiers


def pref_waterfall(deal, res, src):
    if not res:
        return
    led = res["led"]
    e_in = list(led["equity_in"])
    dist = [led["eq_principal"][m] + led["eq_profit"][m] for m in range(len(e_in))]
    if sum(e_in) <= 0:
        return
    vals = {n: _assume(deal, n) for n in PREF_DEFAULTS}
    ins = [src] + [v[1] for v in vals.values() if v[1]]
    for n, (v, path, dflt) in vals.items():
        deal.set(f"structure.{n}", Fact.model(v, "%", [src] if dflt else [path],
                 note=(f"가정 — 확인 필요({PREF_LABEL[n]} 기본값, 입력 assumptions.{n})" if dflt else PREF_LABEL[n])))
    t = waterfall_split(e_in, dist, vals["pref_equity_pct"][0] / 100, vals["pref_return_pct"][0] / 100,
                        vals["pref_upside_pct"][0] / 100)
    ins = ins + ["structure.pref_equity_pct", "structure.pref_return_pct", "structure.pref_upside_pct"]
    tot = sum(t[k] for k in ("pref_ret", "pref_cap", "com_cap", "res_pref", "res_com"))
    rows = []
    for lab, k, who in (("① 우선주 우선수익", "pref_ret", "우선주"), ("② 우선주 원금 상환", "pref_cap", "우선주"),
                        ("③ 보통주 원금 상환", "com_cap", "보통주"), ("④ 잔여이익 — 우선주 참가분", "res_pref", "우선주"),
                        ("④ 잔여이익 — 보통주", "res_com", "보통주")):
        if k == "res_pref" and not vals["pref_upside_pct"][0]:
            continue
        rows.append({"tier": lab, "who": who, "amount": _m(t[k], "억원", ins),
                     "share": _m(t[k] / tot * 100 if tot else None, "%", ins, 1)})
    rows.append({"tier": "분배 합계", "who": "", "amount": _m(tot, "억원", ins), "share": _m(100.0 if tot else None, "%", ins, 1)})
    deal.set_table("pref_waterfall", "우선주·보통주 분배 워터폴(억원)", [
        {"key": "tier", "label": "순서", "w": 2.6}, {"key": "who", "label": "받는 쪽"},
        {"key": "amount", "label": "금액(억원)", "fmt": ",.2f"}, {"key": "share", "label": "비중(%)", "fmt": ".1f"}],
        rows, unit="억원", note="자기자본 분배액을 우선수익 → 우선주 원금 → 보통주 원금 → 잔여이익 순서로 나눔. 비율·수익률 기본값은 확인 필요")
    for k, lab in (("pref", "우선주"), ("com", "보통주")):
        r, mult, inn = t[k]
        deal.set(f"returns.{k}_irr_pct", _m(r, "%", ins, 2, None if r is not None else "IRR 계산 불가(현금흐름 부호 확인)"))
        deal.set(f"returns.{k}_multiple", _m(mult, "배", ins, 3))
        deal.set(f"funding.{k}_equity", _m(inn, "억원", ins))
    deal.set("returns.pref_unpaid", _m(t["unpaid_pref"], "억원", ins, 2,
             "청산 시 못 받은 우선수익(0이면 우선수익 전액 지급)"))
