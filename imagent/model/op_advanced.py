"""실물 모델 심화 표 — 복합 시나리오, 수익률 분포(확률 시뮬레이션), 운용사 성과보수 배분.

모두 operating_hold.compute 를 가정만 바꿔 다시 돌린 결과다(새 수입·비용 식 없음).
- 복합 시나리오: 임대료(수입 단가)·임대율·금리·매각 Cap 을 한꺼번에 움직인 기준·상방·하방안. 움직이는 폭은
  SCENARIOS(내부 기본값, 회사 기준 아님 — 확인 필요).
- 수익률 분포: 같은 네 가정을 삼각분포(MC_RANGES, 하방을 더 넓게)에서 MC_RUNS 번 뽑아 자기자본 IRR 분포를 만든다.
  난수 시드를 고정해 같은 입력이면 늘 같은 결과.
- 성과보수: 자기자본 현금흐름(연 단위)을 유럽식 워터폴로 나눈다. ① 출자금 + 기준수익률(복리) 먼저 투자자에게,
  ② 남는 이익의 carry_pct 를 운용사, 나머지를 투자자. 캐치업 없음. 기준수익률·성과보수율이 비면 미반영.
"""
from __future__ import annotations

import random

from ..facts import Fact
from .finance import irr
from . import operating_hold as O

# 수입 단가 가정 이름(모델별)
REV_KEY = {"lease": "rent_ppy", "operating_hold": "rent_ppy", "hotel_hold": "adr_won", "dc_hold": "rent_kw_won"}
REV_LABEL = {"rent_ppy": "임대료", "adr_won": "ADR", "rent_kw_won": "임대료(kW)"}
OCC_LABEL = {"adr_won": "객실 점유율"}
# (이름, 수입 단가 배율, 임대율 변화 %p, 금리 변화 %p, 매각 Cap 변화 %p)
SCENARIOS = [("하방", 0.95, -5.0, 1.0, 0.5), ("기준", 1.0, 0.0, 0.0, 0.0), ("상방", 1.05, 2.0, -0.5, -0.25)]
# 삼각분포 (최소, 최빈, 최대)
MC_RANGES = {"rev": (-7.5, 0.0, 5.0), "occ": (-7.0, 0.0, 3.0), "rate": (-0.75, 0.0, 1.0), "cap": (-0.5, 0.0, 0.5)}
MC_RUNS = 1000
MC_SEED = 641
BINS = [None, 0.0, 3.0, 6.0, 9.0, 12.0, None]        # 구간 경계(%), 양 끝은 열린 구간


def _m(v, unit, nd=2, inputs=("model.op_advanced",), note=None):
    return Fact.model(None if v is None else round(v, nd), unit, list(inputs), note)


def _run(base, rk, dr, docc, drate, dcap):
    p = dict(base["params"])
    if rk and p.get(rk) is not None:
        p[rk] = p[rk] * dr
    p["occupancy_pct"] = min(100.0, max(0.0, p["occupancy_pct"] + docc))
    p["loan_rate_pct"] = max(0.0, p["loan_rate_pct"] + drate)
    if p.get("refi_rate_pct") is not None:
        p["refi_rate_pct"] = max(0.0, p["refi_rate_pct"] + drate)
    p["exit_cap_pct"] = max(0.5, p["exit_cap_pct"] + dcap)
    return O.compute(p, base.get("rev", O.lease_revenue), base.get("deposits_fn", O.lease_deposits),
                     base.get("leases"), base.get("opex_fixed", True), solve=False)


def scenarios(deal, base, rk):
    rows, out = [], {}
    ok = base.get("result") is not None
    lab = REV_LABEL.get(rk, "수입 단가")
    for name, dr, docc, drate, dcap in SCENARIOS:
        r = _run(base, rk, dr, docc, drate, dcap) if ok else None
        out[name] = r
        rows.append({"case": name,
                     "assume": f"{lab} {(dr - 1) * 100:+.0f}% · {OCC_LABEL.get(rk, '임대율')} {docc:+.0f}%p · 금리 {drate:+.2g}%p · Cap {dcap:+.2g}%p"
                     if name != "기준" else "기준 가정 그대로",
                     "noi": _m(None if r is None else r["noi_y1"], "억원", 1),
                     "exit": _m(None if r is None else r["exit_value"], "억원", 1),
                     "l_irr": _m(None if r is None else r["levered_irr_pct"], "%"),
                     "em": _m(None if r is None else r["equity_multiple"], "배"),
                     "dscr": _m(None if r is None else r["min_dscr"], "배")})
    deal.set_table("scenario_compare", "복합 시나리오(기준·상방·하방)", [
        {"key": "case", "label": "시나리오", "w": 0.7}, {"key": "assume", "label": "가정 변화", "w": 2.6},
        {"key": "noi", "label": "1년차 NOI", "fmt": ",.1f"}, {"key": "exit", "label": "매각가", "fmt": ",.1f"},
        {"key": "l_irr", "label": "자기자본 IRR(%)", "fmt": ".2f"}, {"key": "em", "label": "멀티플(배)", "fmt": ".2f"},
        {"key": "dscr", "label": "최소 DSCR(배)", "fmt": ".2f"}], rows, unit="억원, %",
        note="네 가정을 함께 움직임. 움직이는 폭은 내부 기본값(추정 — 확인 필요)")
    # 시나리오별 가정 값(기준 대비 바꾼 뒤 실제 값)
    bp = base.get("params") or {}
    unit_rev = {"rent_ppy": "원/평/월", "adr_won": "원", "rent_kw_won": "원/kW/월"}.get(rk, "")
    drv = [(lab, unit_rev, rk, lambda v, x: v * x[0], ",.0f"),
           (OCC_LABEL.get(rk, "임대율"), "%", "occupancy_pct", lambda v, x: min(100.0, max(0.0, v + x[1])), ".1f"),
           ("대출 금리", "%", "loan_rate_pct", lambda v, x: max(0.0, v + x[2]), ".2f"),
           ("매각 Cap", "%", "exit_cap_pct", lambda v, x: max(0.5, v + x[3]), ".2f")]
    drows = []
    for dl, du, k, fn, fmt in drv:
        v0 = bp.get(k) if (ok and k) else None
        row = {"driver": dl, "unit": du, "_fmt": fmt}
        for name, *chg in SCENARIOS:
            key = {"하방": "down", "기준": "base", "상방": "up"}[name]
            nd = 0 if fmt == ",.0f" else (1 if fmt == ".1f" else 2)
            row[key] = _m(None if v0 is None else fn(v0, chg), du, nd)
        drows.append(row)
    deal.set_table("scenario_drivers", "시나리오별 가정 값", [
        {"key": "driver", "label": "가정", "w": 1.1}, {"key": "unit", "label": "단위", "w": 0.8},
        {"key": "down", "label": "하방", "fmt": ",.2f"}, {"key": "base", "label": "기준", "fmt": ",.2f"},
        {"key": "up", "label": "상방", "fmt": ",.2f"}], drows, unit="가정별 단위")
    for name, key in (("하방", "down"), ("기준", "base"), ("상방", "up")):
        r = out.get(name)
        deal.set(f"returns.scen_{key}_exit", _m(None if r is None else r["exit_value"], "억원", 1))
        deal.set(f"returns.scen_{key}_irr_pct", _m(None if r is None else r["levered_irr_pct"], "%"))
        deal.set(f"returns.scen_{key}_dscr", _m(None if r is None else r["min_dscr"], "배"))
    d, u = out.get("하방"), out.get("상방")
    if d and u and d["levered_irr_pct"] is not None and u["levered_irr_pct"] is not None:
        deal.set("returns.scen_range_pp", _m(u["levered_irr_pct"] - d["levered_irr_pct"], "%p"))
    else:
        deal.set("returns.scen_range_pp", Fact.blank(unit="%p", note="시나리오 IRR 계산 불가"))


def _pctl(xs, q):
    if not xs:
        return None
    k = (len(xs) - 1) * q
    i = int(k)
    return xs[i] if i + 1 >= len(xs) else xs[i] + (xs[i + 1] - xs[i]) * (k - i)


def distribution(deal, base, rk):
    vals = []
    if base.get("result") is not None:
        rnd = random.Random(MC_SEED)
        tri = lambda a: rnd.triangular(a[0], a[2], a[1])  # noqa: E731
        for _ in range(MC_RUNS):
            r = _run(base, rk, 1 + tri(MC_RANGES["rev"]) / 100, tri(MC_RANGES["occ"]), tri(MC_RANGES["rate"]),
                     tri(MC_RANGES["cap"]))
            if r["levered_irr_pct"] is not None:
                vals.append(r["levered_irr_pct"])
    vals.sort()
    n = len(vals)
    t = (base.get("params") or {}).get("target_irr_pct")
    facts = {"mc_runs": (n if n else None, "회", 0), "irr_p10": (_pctl(vals, 0.1), "%", 2),
             "irr_p50": (_pctl(vals, 0.5), "%", 2), "irr_p90": (_pctl(vals, 0.9), "%", 2),
             "irr_prob_loss_pct": (sum(v < 0 for v in vals) / n * 100 if n else None, "%", 1),
             "irr_prob_below_target_pct": (sum(v < t for v in vals) / n * 100 if n and t is not None else None, "%", 1)}
    for k, (v, u, nd) in facts.items():
        note = None
        if v is None:
            note = "목표 IRR 빈칸" if k == "irr_prob_below_target_pct" and n else "모델 결과 없음"
        deal.set(f"returns.{k}", _m(v, u, nd, note=note))
    rows = []
    if n:
        for lo, hi in zip(BINS[:-1], BINS[1:]):
            c = sum((lo is None or v >= lo) and (hi is None or v < hi) for v in vals)
            label = f"{hi:g}% 미만" if lo is None else (f"{lo:g}% 이상" if hi is None else f"{lo:g}~{hi:g}%")
            rows.append({"bin": label, "share": _m(c / n * 100, "%", 1), "count": _m(c, "회", 0)})
    deal.set_table("irr_distribution", "자기자본 IRR 분포(확률 시뮬레이션)", [
        {"key": "bin", "label": "IRR 구간"}, {"key": "share", "label": "비중(%)", "fmt": ".1f"},
        {"key": "count", "label": "횟수", "fmt": ",.0f"}], rows, unit="%",
        note=f"{REV_LABEL.get(rk, '수입 단가')}·{OCC_LABEL.get(rk, '임대율')}·금리·매각 Cap 을 삼각분포에서 {MC_RUNS:,}회 뽑아 다시 계산"
             "(범위는 내부 기본값, 추정 — 확인 필요)")
    rr = []
    for k, (lo, mode, hi) in MC_RANGES.items():
        lab = {"rev": f"{REV_LABEL.get(rk, '수입 단가')}(%)", "occ": f"{OCC_LABEL.get(rk, '임대율')}(%p)", "rate": "금리(%p)", "cap": "매각 Cap(%p)"}[k]
        rr.append({"item": lab, "lo": _m(lo, "%", 2), "mode": _m(mode, "%", 2), "hi": _m(hi, "%", 2)})
    deal.set_table("mc_ranges", "시뮬레이션 가정 범위(기준 대비 변화)", [
        {"key": "item", "label": "가정"}, {"key": "lo", "label": "최소", "fmt": "+.2f"},
        {"key": "mode", "label": "최빈", "fmt": "+.2f"}, {"key": "hi", "label": "최대", "fmt": "+.2f"}],
        rr if n else [], note="추정 — 확인 필요: 내부 기본값, 회사 기준 아님")


def waterfall(cf: list[float], hurdle: float, carry: float) -> dict:
    """유럽식 워터폴. cf[0] 은 출자(음수). 반환: 투자자·운용사 연도별 금액."""
    owed = 0.0
    lp, gp = [], []
    for t, c in enumerate(cf):
        if t:
            owed *= 1 + hurdle
        if c <= 0:
            owed += -c
            lp.append(c)
            gp.append(0.0)
            continue
        a = min(c, owed)
        owed -= a
        rest = c - a
        lp.append(a + rest * (1 - carry))
        gp.append(rest * carry)
    return {"lp": lp, "gp": gp}


def promote(deal, base):
    res, p = base.get("result"), base.get("params") or {}
    h, c = p.get("hurdle_pct"), p.get("carry_pct")
    src = ["model.op_advanced", "model_inputs.hurdle_pct", "model_inputs.carry_pct"]
    keys = ("net_irr_pct", "gross_irr_pct", "gp_carry", "lp_profit", "carry_drag_pp", "net_multiple")
    if res is None or h is None or c is None or res["equity"] <= 0:
        for k in keys:
            deal.set(f"returns.{k}", Fact.blank(note="성과보수 미반영(기준수익률·성과보수율 입력 시 계산)"))
        deal.set_table("promote", "성과보수 배분(유럽식 워터폴)", [{"key": "item", "label": "구분"}], [])
        return
    cf = res["levered_cf"]
    w = waterfall(cf, h / 100, c / 100)
    g, n = irr(cf), irr(w["lp"])
    gpc, eq = sum(w["gp"]), res["equity"]
    lp_profit = sum(w["lp"])
    vals = {"gross_irr_pct": (None if g is None else g * 100, "%", 2), "net_irr_pct": (None if n is None else n * 100, "%", 2),
            "gp_carry": (gpc, "억원", 1), "lp_profit": (lp_profit, "억원", 1),
            "carry_drag_pp": (None if g is None or n is None else (g - n) * 100, "%p", 2),
            "net_multiple": (sum(x for x in w["lp"][1:] if x > 0) / eq, "배", 2)}
    for k, (v, u, nd) in vals.items():
        deal.set(f"returns.{k}", _m(v, u, nd, src))
    tot_dist = sum(x for x in cf[1:] if x > 0)
    rows = [
        {"item": "총 분배액(출자 이후)", "lp": _m(sum(x for x in w["lp"][1:] if x > 0), "억원", 1, src),
         "gp": _m(gpc, "억원", 1, src), "tot": _m(tot_dist, "억원", 1, src)},
        {"item": "순이익(분배 − 출자)", "lp": _m(lp_profit, "억원", 1, src), "gp": _m(gpc, "억원", 1, src),
         "tot": _m(sum(cf), "억원", 1, src)},
        {"item": "IRR(%)", "lp": _m(vals["net_irr_pct"][0], "%", 2, src), "gp": "해당 없음(출자 없음)",
         "tot": _m(vals["gross_irr_pct"][0], "%", 2, src)},
    ]
    deal.set_table("promote", "성과보수 배분(유럽식 워터폴)", [
        {"key": "item", "label": "구분", "w": 1.6}, {"key": "lp", "label": "투자자", "fmt": ",.1f"},
        {"key": "gp", "label": "운용사 성과보수", "fmt": ",.1f"}, {"key": "tot", "label": "합계(보수 전)", "fmt": ",.1f"}],
        rows, unit="억원, %",
        note=f"기준수익률 연 {h:g}%(복리)까지 투자자 우선, 초과 이익의 {c:g}% 운용사. 캐치업 없음, 연 단위")
    yrows = []
    for t in range(1, len(cf)):
        yrows.append({"year": f"{t}년차", "cf": _m(cf[t], "억원", 1, src), "lp": _m(w["lp"][t], "억원", 1, src),
                      "gp": _m(w["gp"][t], "억원", 1, src)})
    deal.set_table("promote_years", "연도별 분배(억원)", [
        {"key": "year", "label": "연차"}, {"key": "cf", "label": "보수 전", "fmt": ",.1f"},
        {"key": "lp", "label": "투자자", "fmt": ",.1f"}, {"key": "gp", "label": "운용사", "fmt": ",.1f"}], yrows, unit="억원")


def build(deal, base) -> None:
    if not isinstance(base, dict) or "params" not in base:
        return
    rk = REV_KEY.get(base.get("kind"))
    scenarios(deal, base, rk)
    distribution(deal, base, rk)
    promote(deal, base)
