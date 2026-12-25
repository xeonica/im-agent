"""섹터 보강 표 — 리테일 매출 연동 임대료, 호텔 운영사 인센티브 보수.

계산식은 operating_hold.overage_ppy / pct_rent(리테일), hotel_hold.revenue(호텔)에 있고 여기서는 연도별 표·요약만 만든다.
- 리테일: 초과 임대료 = 임대 중 면적 × max(0, 임차인 매출 × 요율 − 기본 임대료). 손익분기 매출 = 기본 임대료 ÷ 요율.
- 호텔: 조정 GOP = GOP − 기본보수 − 고정비, 인센티브 = max(0, 조정 GOP − 소유주 우선수익) × 보수율.
"""
from __future__ import annotations

from ..facts import Fact
from . import operating_hold as O


def _m(v, unit, nd=2, note=None):
    return Fact.model(None if v is None else round(v, nd), unit, ["model.op_detail"], note)


def retail(deal, base) -> None:
    p, res = base.get("params") or {}, base.get("result")
    on = bool(res) and O.pct_rent_on(p)
    note = None if on else "매출 연동 임대료 입력 없음(미반영)"
    rows = []
    for y in (res["years"] if on else []):
        yy = y["year"]
        sales, basep = O.sales_ppy(p, yy), p["rent_ppy"] * O.rent_factor(p, yy)
        rows.append({"year": f"{yy}년차", "sales": _m(sales, "원/평/월", 0), "pct": _m(sales * p["pct_rent_pct"] / 100, "원/평/월", 0),
                     "base": _m(basep, "원/평/월", 0), "over": _m(O.overage_ppy(p, yy), "원/평/월", 0),
                     "amt": _m(y["pct_rent"], "억원", 2),
                     "share": _m(y["pct_rent"] / y["rent"] * 100 if y["rent"] else None, "%", 1)})
    deal.set_table("pct_rent", "매출 연동 임대료(리테일)", [
        {"key": "year", "label": "연차"}, {"key": "sales", "label": "임차인 매출(원/평/월)", "fmt": ",.0f"},
        {"key": "pct", "label": "매출 × 요율", "fmt": ",.0f"}, {"key": "base", "label": "기본 임대료", "fmt": ",.0f"},
        {"key": "over", "label": "초과분(평당)", "fmt": ",.0f"}, {"key": "amt", "label": "초과 임대료(억원)", "fmt": ",.2f"},
        {"key": "share", "label": "임대료 중 비중(%)", "fmt": ".1f"}], rows, unit="원/평/월, 억원")
    y1 = res["years"][0] if on else None
    deal.set("revenue.pct_rent_y1", _m(y1 and y1["pct_rent"], "억원", 2, note))
    deal.set("revenue.pct_rent_total", _m(sum(y["pct_rent"] for y in res["years"]) if on else None, "억원", 1, note))
    deal.set("revenue.pct_rent_share_pct", _m(y1["pct_rent"] / y1["rent"] * 100 if on and y1["rent"] else None, "%", 1, note))
    deal.set("revenue.breakpoint_sales_ppy", _m(p["rent_ppy"] / (p["pct_rent_pct"] / 100) if on else None, "원/평/월", 0, note))
    first = None
    if on:
        first = next((y["year"] for y in res["years"] if y["pct_rent"] > 0), None)
    deal.set("revenue.pct_rent_first_year", Fact.model(None if first is None else f"{first}년차", None, ["model.op_detail"],
                                                        note if not on else (None if first else "보유기간 중 초과 없음")))


def hotel(deal, base) -> None:
    p, res = base.get("params") or {}, base.get("result")
    on = bool(res) and bool(p.get("incentive_fee_pct"))
    note = None if on else "인센티브 보수 입력 없음(미반영)"
    rows = []
    for y in (res["years"] if on else []):
        rows.append({"year": f"{y['year']}년차", "gop": _m(y["gop"], "억원", 1), "base": _m(y["base_fee"], "억원", 1),
                     "agop": _m(y["agop"], "억원", 1), "prio": _m(y["priority"], "억원", 1),
                     "inc": _m(y["incentive"], "억원", 1), "noi": _m(y["noi"], "억원", 1)})
    deal.set_table("hotel_fees", "운영사 보수(기본·인센티브)", [
        {"key": "year", "label": "연차"}, {"key": "gop", "label": "GOP", "fmt": ",.1f"},
        {"key": "base", "label": "기본보수", "fmt": ",.1f"}, {"key": "agop", "label": "조정 GOP", "fmt": ",.1f"},
        {"key": "prio", "label": "소유주 우선수익", "fmt": ",.1f"}, {"key": "inc", "label": "인센티브", "fmt": ",.1f"},
        {"key": "noi", "label": "NOI", "fmt": ",.1f"}], rows, unit="억원")
    y1 = res["years"][0] if on else None
    deal.set("hotel.incentive_y1", _m(y1 and y1["incentive"], "억원", 2, note))
    deal.set("hotel.incentive_total", _m(sum(y["incentive"] for y in res["years"]) if on else None, "억원", 1, note))
    deal.set("hotel.base_fee_y1", _m(y1 and y1["base_fee"], "억원", 2, note))
    deal.set("hotel.agop_y1", _m(y1 and y1["agop"], "억원", 1, note))
    deal.set("hotel.agop_margin_pct", _m(y1["agop"] / (y1["rent"] + y1["other"]) * 100 if on and (y1["rent"] + y1["other"]) else None,
                                         "%", 1, note))
    tot_fee = None
    if on:
        tot_fee = sum(y["base_fee"] + y["incentive"] for y in res["years"])
    deal.set("hotel.fee_total", _m(tot_fee, "억원", 1, note))
    if on:
        # 인센티브가 없었다면의 NOI·IRR 비교
        p0 = {**p, "incentive_fee_pct": None}
        r0 = O.compute(p0, base["rev"], base.get("deposits_fn"), base.get("leases"), base.get("opex_fixed", False), solve=False)
        deal.set("hotel.irr_without_incentive", _m(r0["levered_irr_pct"], "%", 2))
    else:
        deal.set("hotel.irr_without_incentive", _m(None, "%", 2, note))


def build(deal, base) -> None:
    if not isinstance(base, dict) or "params" not in base:
        return
    if base.get("kind") == "lease":
        retail(deal, base)
    elif base.get("kind") == "hotel_hold":
        hotel(deal, base)
