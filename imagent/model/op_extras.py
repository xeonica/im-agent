"""실물(임대형) IM 보조 표 — 임대료 상승 경로, 임차인별 롤오버 현금흐름.

모두 operating_hold 모델과 같은 식에서 나온 값이다(새 가정 없음).
- rent_path: 시장 임대료가 인상 주기(rent_step_years, 비우면 매년)마다 rent_growth_pct 만큼 오르는 경로.
- rollover: 렌트롤 임차인별로 만기 전 계약 임대료 → 만기 뒤 시장 임대료×안정화 임대율 재임대 금액(억원/년).
"""
from __future__ import annotations

from ..facts import Fact
from .operating_hold import rent_factor, rent_step, rr_deposit_balance, rr_deposits, rr_rent_by_lease, rr_revenue

MAX_YEARS = 10


def _m(v, unit, inputs, nd=2, note=None):
    return Fact.model(None if v is None else round(v, nd), unit, inputs, note)


def rent_path(deal, p: dict, res: dict | None, used: list[str]) -> None:
    src = ["model_inputs.rent_ppy", "model_inputs.rent_growth_pct", "model_inputs.rent_step_years"]
    rows = []
    step = rent_step(p)
    n = min(int(p.get("hold_years") or 0), MAX_YEARS) if p.get("hold_years") else 0
    ok = res is not None and p.get("rent_ppy") is not None and p.get("rent_growth_pct") is not None
    if ok:
        for y in range(1, n + 2):
            up = y > 1 and (y - 1) % step == 0
            rows.append({"year": f"{y}년차" + (" (매각 기준)" if y == n + 1 else ""),
                         "step": "인상" if up else ("기준" if y == 1 else "유지"),
                         "rent": _m(p["rent_ppy"] * rent_factor(p, y), "원/평/월", src, 0),
                         "idx": _m(rent_factor(p, y) * 100, "%", src, 1)})
    deal.set("leasing.rent_step_label", Fact.model(
        None if not ok else ("매년" if step == 1 else f"{step}년마다"), None, src,
        None if ok else "임대료·상승률·보유기간 필요"))
    deal.set_table("rent_path", "임대료 상승 경로(시장 임대료 기준)", [
        {"key": "year", "label": "연차", "w": 1.4}, {"key": "step", "label": "인상"},
        {"key": "rent", "label": "임대료(원/평/월)", "fmt": ",.0f"}, {"key": "idx", "label": "1년차 대비(%)", "fmt": ".1f"}],
        rows, unit="원/평/월")


def rollover(deal, p: dict, res: dict | None, rr: dict | None, leases: list[dict] | None) -> None:
    """임차인별 연도별 임대료(억원). 렌트롤에 임대료·만기가 모두 있을 때만 만든다."""
    cols = [{"key": "tenant", "label": "임차인", "w": 1.8}, {"key": "expiry", "label": "만기"}]
    rows = []
    n = min(int(p.get("hold_years") or 0), MAX_YEARS) if p.get("hold_years") else 0
    if res is not None and leases and n:
        src = ["tables.rent_roll", "model.operating_hold"]
        for y in range(1, n + 1):
            cols.append({"key": f"y{y}", "label": f"{y}년차", "fmt": ",.1f"})
        per_year = [rr_rent_by_lease(p, y, leases) for y in range(1, n + 1)]
        for i, L in enumerate(leases):
            r = {"tenant": L.get("tenant") or f"임차인 {i + 1}", "expiry": L.get("expiry") or ""}
            for y in range(1, n + 1):
                r[f"y{y}"] = _m(per_year[y - 1][0][i], "억원", src, 2)
            rows.append(r)
        vac = {"tenant": "공실 재임대(시장 임대료)", "expiry": ""}
        tot = {"tenant": "임대료 합계", "expiry": ""}
        for y in range(1, n + 1):
            vac[f"y{y}"] = _m(per_year[y - 1][1], "억원", src, 2)
            tot[f"y{y}"] = _m(rr_revenue(p, y, leases)["rent"], "억원", src, 2)
        rows += [vac, tot]
    deal.set_table("rollover", "임차인별 롤오버 현금흐름(임대료, 억원/년)", cols, rows, unit="억원")
    # 임대보증금 증감(재무상태표 FS 시트의 기초·증가·감소·기말) — 만기 때 계약 보증금을 돌려주고 시장 보증금으로 재임대
    dcols = [{"key": "item", "label": "구분", "w": 1.8}]
    drows = []
    if res is not None and leases and n:
        src = ["tables.rent_roll", "model.operating_hold"]
        dcols += [{"key": f"y{y}", "label": f"{y}년차", "fmt": ",.1f"} for y in range(1, n + 1)]
        bal = [rr_deposits(p, leases)] + [rr_deposit_balance(p, y, leases) for y in range(1, n + 1)]
        occ = p["occupancy_pct"] / 100
        lines = {"기초 잔액": [], "받은 보증금(재임대·공실 임대)": [], "돌려준 보증금(만기)": [], "기말 잔액": []}
        for y in range(1, n + 1):
            back = sum(L["area"] * (p["deposit_ppy"] if L.get("deposit_ppy") is None else L["deposit_ppy"])
                       for L in leases if y - 1 < L["rem_years"] <= y or (y == 1 and L["rem_years"] <= 0)) / 1e8
            lines["기초 잔액"].append(bal[y - 1])
            lines["돌려준 보증금(만기)"].append(-back)
            lines["받은 보증금(재임대·공실 임대)"].append(bal[y] - bal[y - 1] + back)
            lines["기말 잔액"].append(bal[y])
        for k, vals in lines.items():
            r = {"item": k}
            for y, v in enumerate(vals, 1):
                r[f"y{y}"] = _m(v, "억원", src, 2)
            drows.append(r)
        deal.set("tenancy.deposit_exit", _m(bal[n], "억원", src, 2))
    deal.set_table("deposit_roll", "임대보증금 증감(억원)", dcols, drows, unit="억원")
