"""실물 임대형 월별 원장 — 만기·공실(재임대 공실 기간)·렌트프리·재임대 비용(TI·LC)을 월 단위로 계산한다.

연 단위 모델(operating_hold)과 같은 가정을 쓰고, 시점만 월로 쪼갠다.
- 임차 단위: 렌트롤(임대료까지 있는 경우)이면 임차인별 계약(만기 월까지 계약 임대료) + 남는 면적(시장 임대료).
  렌트롤이 없으면 임대면적을 평균 임대 기간(개월) 수만큼의 묶음으로 나눠 매달 한 묶음씩 만기가 온다고 본다
  (연 단위 모델의 '임대면적 × 임대율 ÷ 평균 임대 기간' 과 같은 연간 만기 면적). 평균 임대 기간이 없으면 만기 없음.
- 만기 다음 달: 재계약 비율만큼은 바로 시장 임대료로 이어지고, 나머지는 공실 기간(임대료·관리비 0) 뒤 새 임차인이
  들어온다. 새 임차 시작 월에 TI(평당)와 LC(월 임대료 × 개월)를 낸다. 새 계약은 다시 평균 임대 기간 뒤 만기.
- 렌트프리: 시장 임대료로 임대한 면적은 임대 시작부터 매 12개월마다 앞쪽 '렌트프리(개월/년)' 만큼 임대료 0
  (연 단위 모델의 임대료 × (1 − 렌트프리/12) 와 연간 합이 같다). 계약 임차인(렌트롤)은 계약 임대료 그대로.
- 시장 임대료로 임대한 면적에는 안정화 임대율을 곱한다(연 단위 모델과 같음).
- 대출 이자는 연 이자 ÷ 12 를 매달, 원금 상환·리파이낸싱·보증금 증감은 그 해 마지막 달에 넣는다(연 단위 모델 값).
- 매각: 보유 마지막 달 말. 매각가 = 다음 12개월 NOI(재임대 공실 손실은 더해 안정화) ÷ 매각 Cap.
- IRR: 월 IRR 을 연으로 환산((1 + 월 IRR)^12 − 1).
"""
from __future__ import annotations

from ..facts import Fact
from .finance import irr
from . import operating_hold as O


def _m(v, unit, nd=2, note=None):
    return Fact.model(None if v is None else round(v, nd), unit, ["model.op_monthly"], note)


def _units(p: dict, leases: list[dict] | None) -> tuple[list[dict], str]:
    T = p.get("lease_term_years")
    L12 = int(round(T * 12)) if T else 0
    occ = p["occupancy_pct"] / 100
    units = []
    if leases is not None:
        for L in leases:
            units.append({"name": L["tenant"], "area": L["area"], "eff": L["area"], "kind": "contract",
                          "rent": L["rent_ppy"], "mg": L.get("mgmt_ppy"), "start": None,
                          "end": int(round(L["rem_years"] * 12)), "from": 1})
        vac = max(p["nla_py"] - sum(L["area"] for L in leases), 0.0)
        if vac > 0:
            units.append({"name": "공실 임대분", "area": vac, "eff": vac * occ, "kind": "market", "start": 1, "end": None,
                          "from": 1})
        basis = f"렌트롤 임차인 {len(leases)}곳 계약 만기 + 남는 면적 시장 임대"
    elif p.get("wale_yr"):
        n = int(round(24 * p["wale_yr"]))       # 첫 만기를 1~2×WALE 개월에 고르게(평균 ≈ WALE)
        n = max(n, 1)
        c = p["nla_py"] / n
        for i in range(n):
            units.append({"name": "임차 묶음", "area": c, "eff": c * occ, "kind": "market", "start": 1,
                          "end": i + 1, "from": 1})
        basis = (f"렌트롤 없이 WALE {p['wale_yr']}년 — 첫 만기를 {n}개월에 고르게 분산"
                 + (f", 이후 평균 임대 기간 {L12}개월 주기" if L12 else ", 재임대 뒤 만기 없음(평균 임대 기간 미입력)"))
    elif L12:
        c = p["nla_py"] / L12
        for i in range(L12):
            units.append({"name": "임차 묶음", "area": c, "eff": c * occ, "kind": "market", "start": i + 2 - L12,
                          "end": i + 1, "from": 1})
        basis = f"임대면적을 평균 임대 기간 {L12}개월로 나눈 월별 만기 묶음"
    else:
        units.append({"name": "전체 임대", "area": p["nla_py"], "eff": p["nla_py"] * occ, "kind": "market", "start": 1,
                      "end": None, "from": 1})
        basis = "평균 임대 기간이 없어 만기 없이 안정화 임대"
    return units, basis


def ledger(p: dict, leases: list[dict] | None, months: int) -> dict:
    """1~months 월 원장. 금액 억원."""
    T = p.get("lease_term_years")
    L12 = int(round(T * 12)) if T else 0
    occ = p["occupancy_pct"] / 100
    D = int(round(p.get("downtime_months") or 0)) if O.leasing_on(p) else 0
    RF = p.get("rent_free_months") or 0.0
    s = (p.get("renewal_pct") or 0.0) / 100 if O.leasing_on(p) else 1.0
    ti_ppy, lc_mo = (p.get("ti_ppy") or 0.0), (p.get("lc_months") or 0.0)
    units, basis = _units(p, leases)
    rows = []
    for m in range(1, months + 1):
        y = (m - 1) // 12 + 1
        gy = O.rent_factor(p, y)
        goy = (1 + p["opex_growth_pct"] / 100) ** (y - 1)
        mkt = p["rent_ppy"] * gy
        z = {"month": m, "year": y, "rent": 0.0, "free": 0.0, "downtime": 0.0, "mgmt": 0.0, "ti": 0.0, "lc": 0.0,
             "occ_py": 0.0, "expiry_py": 0.0, "new_py": 0.0, "pct": 0.0}
        # 만기 처리(만기 다음 달)
        nxt = []
        for u in units:
            if u["end"] is not None and m > u["end"]:
                z["expiry_py"] += u["eff"]
                base = {"name": u["name"], "area": u["area"], "kind": "market"}
                if s > 0:
                    nxt.append({**base, "area": u["area"] * s, "eff": u["area"] * s * occ, "start": m,
                                "end": m + L12 - 1 if L12 else None, "from": m})
                if s < 1:
                    st = m + D
                    nu = {**base, "area": u["area"] * (1 - s), "eff": u["area"] * (1 - s) * occ, "start": st,
                          "end": st + L12 - 1 if L12 else None, "from": m}
                    nu["new_at"] = st
                    nxt.append(nu)
            else:
                nxt.append(u)
        units = nxt
        for u in units:
            if u.get("new_at") == m:                                  # 새 임차 시작 월: TI·LC
                z["ti"] += u["eff"] * ti_ppy * goy / 1e8
                z["lc"] += u["eff"] * mkt * lc_mo / 1e8
                z["new_py"] += u["eff"]
            if u["kind"] == "contract":
                z["rent"] += u["area"] * u["rent"] * gy / 1e8
                z["mgmt"] += u["area"] * (p["mgmt_ppy"] if u.get("mg") is None else u["mg"]) * goy / 1e8
                z["occ_py"] += u["area"]
                continue
            if m < u["start"]:                                        # 재임대 공실 기간
                z["downtime"] += u["eff"] * mkt / 1e8
                continue
            k = (m - u["start"]) % 12
            fr = min(max(RF - k, 0.0), 1.0)
            full = u["eff"] * mkt / 1e8
            z["rent"] += full * (1 - fr)
            z["free"] += full * fr
            z["mgmt"] += u["eff"] * p["mgmt_ppy"] * goy / 1e8
            z["occ_py"] += u["eff"]
        if O.pct_rent_on(p):
            z["pct"] = z["occ_py"] * O.overage_ppy(p, y) / 1e8
            z["rent"] += z["pct"]
        z["other"] = (p.get("other_income") or 0.0) * (1 + p["rent_growth_pct"] / 100) ** (y - 1) / 12
        # 보유세·보험료(연)는 연 단위 모델처럼 운영비에 더한다(운영비 상승률로 증가) — 빠지면 IRR 이 부풀려짐
        z["hold_cost"] = ((p.get("holding_tax") or 0.0) + (p.get("insurance") or 0.0)) * goy / 12
        z["opex"] = p["nla_py"] * p["opex_ppy"] * goy / 1e8 + z["hold_cost"]
        z["egi"] = z["rent"] + z["mgmt"] + z["other"]
        z["noi"] = z["egi"] - z["opex"]
        z["capex"] = z["egi"] * p["capex_pct"] / 100
        z["occ_pct"] = z["occ_py"] / p["nla_py"] * 100 if p["nla_py"] else None
        rows.append(z)
    return {"rows": rows, "basis": basis}


def compute(p: dict, res: dict, leases: list[dict] | None) -> dict | None:
    """연 단위 결과(res)의 자금·대출 값을 받아 월별 현금흐름과 IRR 을 만든다."""
    if res is None:
        return None
    N = int(p["hold_years"])
    M = 12 * N
    led = ledger(p, leases, M + 12)
    rows = led["rows"]
    yrs = res["years_all"]
    am = res["price"] * (p.get("am_fee_pct") or 0.0) / 100 / 12
    ff = (res.get("fund_fee_y1") or 0.0) / 12            # 수탁·사무관리·판매 보수(연 단위 모델과 같은 값)
    for z in rows[:M]:
        y = yrs[z["year"] - 1]
        z["am"] = am
        z["fund_fee"] = ff
        z["leasing"] = z["ti"] + z["lc"]
        z["cfbd"] = z["noi"] - z["capex"] - am - ff - z["leasing"]
        end = z["month"] % 12 == 0
        z["interest"] = (y["interest"] + y.get("mezz_interest", 0.0)) / 12
        z["principal"] = y["principal"] if end else 0.0
        z["refi_net"] = y.get("refi_net", 0.0) if end else 0.0
        z["dep_in"] = y["dep_in"] if end else 0.0
        z["year_end_other"] = (y.get("dep_income", 0.0) + y.get("vat_in", 0.0) - y.get("trap_in", 0.0)) if end else 0.0
        z["equity_cf"] = (z["cfbd"] - z["interest"] - z["principal"] + z["refi_net"] + z["dep_in"]
                          + z["year_end_other"])
    fwd_rows = rows[M:M + 12]
    noi_fwd = sum(z["noi"] + z["downtime"] for z in fwd_rows)
    ev = noi_fwd / (O.cap_at(p, N + 1) / 100)
    net = ev * (1 - p["exit_cost_pct"] / 100)
    basis = (res["price"] + res["acq"] + (res.get("acq_fee") or 0.0) + (res.get("setup") or 0.0)
             + (res.get("vat") or 0.0))
    unlev = [-basis] + [z["cfbd"] + (yrs[z["year"] - 1].get("vat_in", 0.0) if z["month"] % 12 == 0 else 0.0)
                        for z in rows[:M]]
    unlev[-1] += net
    lev = [-res["equity"]] + [z["equity_cf"] for z in rows[:M]]
    debt = yrs[N - 1]["bal_end"] + (res.get("mezz") or 0.0)
    released = (sum(y.get("trap_in", 0.0) for y in yrs[:N]) + (res.get("dsra") or 0.0)
                + (res.get("reserve") or 0.0))
    prepay = (res.get("prepay") if res.get("prepay") is not None else (p.get("prepay_fee_pct") or 0.0) / 100)
    lev[-1] += net - debt - debt * prepay - yrs[N - 1]["dep_end"] + released
    ann = lambda r: None if r is None else ((1 + r) ** 12 - 1) * 100  # noqa: E731
    hold = rows[:M]
    low = min(hold, key=lambda z: z["occ_pct"] if z["occ_pct"] is not None else 1e9)
    by_year = []
    for yy in range(1, N + 1):
        g = [z for z in hold if z["year"] == yy]
        by_year.append({k: sum(z[k] for z in g) for k in ("rent", "free", "downtime", "mgmt", "noi", "ti", "lc", "pct",
                                                           "expiry_py", "new_py", "equity_cf")})
    checks = {
        "월별 NOI 합 = 연도별 합의 합": round(sum(z["noi"] for z in hold) - sum(b["noi"] for b in by_year), 9),
        "월별 NOI = 임대료 + 관리비 + 기타 − 운영비": round(sum(z["noi"] - (z["rent"] + z["mgmt"] + z["other"] - z["opex"])
                                                           for z in hold), 9),
        # 금융 항목(이자·원금·보증금·리파이낸싱·유보)이 빠짐없이 들어갔는지: 매각 전 자기자본 합의 차이 = 운영 현금 차이
        "자기자본 월별 합(매각 전) − 연 단위 합 = 대출 전 현금 차이": round(
            (sum(z["equity_cf"] for z in hold) - sum(O._eq_cf(y) for y in yrs[:N]))
            - (sum(z["cfbd"] for z in hold) - sum(y["cfbd"] for y in yrs[:N])), 6),
    }
    return {"rows": hold, "fwd": fwd_rows, "basis": led["basis"], "noi_fwd": noi_fwd, "exit_value": ev,
            "unlevered_cf": unlev, "levered_cf": lev, "unlevered_irr_pct": ann(irr(unlev)),
            "levered_irr_pct": ann(irr(lev)), "by_year": by_year, "low": low, "checks": checks}


def build(deal, base) -> None:
    """월별 원장 표·사실을 deal 에 넣는다(임대형만)."""
    if not isinstance(base, dict) or base.get("kind") != "lease":
        return
    p, res = base.get("params") or {}, base.get("result")
    mo = None
    if res is not None:
        try:
            mo = compute(p, res, base.get("leases"))
        except (KeyError, TypeError, ZeroDivisionError):
            mo = None
    note = None if mo else "입력 빈칸으로 월별 원장 계산 안 함"
    yrs = res["years"] if res else []
    deal.set("monthly.basis", Fact.model(mo["basis"] if mo else None, None, ["model.op_monthly"], note))
    deal.set("monthly.levered_irr_pct", _m(mo and mo["levered_irr_pct"], "%", 2, note))
    deal.set("monthly.unlevered_irr_pct", _m(mo and mo["unlevered_irr_pct"], "%", 2, note))
    gap = None
    if mo and mo["levered_irr_pct"] is not None and res.get("levered_irr_pct") is not None:
        gap = mo["levered_irr_pct"] - res["levered_irr_pct"]
    deal.set("monthly.irr_gap_pp", _m(gap, "%p", 2, note))
    deal.set("monthly.exit_value", _m(mo and mo["exit_value"], "억원", 1, note))
    deal.set("monthly.free_total", _m(mo and sum(b["free"] for b in mo["by_year"]), "억원", 1, note))
    deal.set("monthly.downtime_total", _m(mo and sum(b["downtime"] for b in mo["by_year"]), "억원", 1, note))
    deal.set("monthly.leasing_total", _m(mo and sum(b["ti"] + b["lc"] for b in mo["by_year"]), "억원", 1, note))
    deal.set("monthly.low_occ_pct", _m(mo and mo["low"]["occ_pct"], "%", 1, note))
    deal.set("monthly.low_occ_month", Fact.model(None if not mo else f"{mo['low']['month']}개월차", None,
                                                  ["model.op_monthly"], note))
    # 연도별 대조: 월별 합 vs 연 단위 모델
    rec = []
    for i, y in enumerate(yrs):
        b = mo["by_year"][i] if mo else None
        rec.append({"year": f"{y['year']}년차",
                    "m_noi": _m(b and b["noi"], "억원", 1), "a_noi": _m(y["noi"], "억원", 1),
                    "gap": _m(None if b is None else b["noi"] - y["noi"], "억원", 1),
                    "free": _m(b and b["free"], "억원", 1), "down": _m(b and b["downtime"], "억원", 1),
                    "tilc": _m(None if b is None else b["ti"] + b["lc"], "억원", 1)})
    deal.set_table("monthly_recon", "월별 원장 연 합계와 연 단위 모델 대조", [
        {"key": "year", "label": "연차"}, {"key": "m_noi", "label": "NOI(월별 합)", "fmt": ",.1f"},
        {"key": "a_noi", "label": "NOI(연 단위)", "fmt": ",.1f"}, {"key": "gap", "label": "차이", "fmt": ",.1f"},
        {"key": "free", "label": "렌트프리", "fmt": ",.1f"}, {"key": "down", "label": "공실 손실", "fmt": ",.1f"},
        {"key": "tilc", "label": "TI·LC", "fmt": ",.1f"}], rec, unit="억원")
    # 분기 NOI·점유율(차트용)
    q = []
    if mo:
        for i in range(0, len(mo["rows"]), 3):
            g = mo["rows"][i:i + 3]
            yy, qq = g[0]["year"], (g[0]["month"] - 1) % 12 // 3 + 1
            q.append({"q": f"{yy}-{qq}Q", "noi": _m(sum(z["noi"] for z in g), "억원", 1),
                      "occ": _m(sum(z["occ_pct"] or 0 for z in g) / len(g), "%", 1)})
    deal.set_table("monthly_quarters", "분기별 NOI(월별 원장)", [
        {"key": "q", "label": "분기"}, {"key": "noi", "label": "NOI", "fmt": ",.1f"},
        {"key": "occ", "label": "평균 점유율(%)", "fmt": ".1f"}], q, unit="억원")
    # 전체 월별 원장(엑셀 Tables 시트용)
    full = []
    if mo:
        for z in mo["rows"]:
            full.append({"m": f"{z['month']}", "y": f"{z['year']}", "rent": _m(z["rent"], "억원", 3),
                         "free": _m(z["free"], "억원", 3), "down": _m(z["downtime"], "억원", 3),
                         "mgmt": _m(z["mgmt"], "억원", 3), "opex": _m(z["opex"], "억원", 3), "noi": _m(z["noi"], "억원", 3),
                         "tilc": _m(z["ti"] + z["lc"], "억원", 3), "eq": _m(z["equity_cf"], "억원", 3),
                         "occ": _m(z["occ_pct"], "%", 1)})
    deal.set_table("monthly_ledger", "월별 원장(보유기간)", [
        {"key": "m", "label": "월"}, {"key": "y", "label": "연차"}, {"key": "rent", "label": "임대료", "fmt": ",.3f"},
        {"key": "free", "label": "렌트프리", "fmt": ",.3f"}, {"key": "down", "label": "공실 손실", "fmt": ",.3f"},
        {"key": "mgmt", "label": "관리비", "fmt": ",.3f"}, {"key": "opex", "label": "운영비", "fmt": ",.3f"},
        {"key": "noi", "label": "NOI", "fmt": ",.3f"}, {"key": "tilc", "label": "TI·LC", "fmt": ",.3f"},
        {"key": "eq", "label": "자기자본 CF", "fmt": ",.3f"}, {"key": "occ", "label": "점유율(%)", "fmt": ".1f"}],
        full, unit="억원")
    if mo and deal.tables.get("model_checks"):
        t = deal.tables["model_checks"]
        for k, v in mo["checks"].items():
            t["rows"].append({"item": f"월별 원장: {k}", "value": Fact.model(v, None, ["model.op_monthly"]),
                              "verdict": "PASS" if abs(v) < 1e-4 else "FAIL", "basis": "월별 원장 합산"})
