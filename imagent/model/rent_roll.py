"""임차인 현황(렌트롤) 읽기와 지표 — WALE, 만기 집중도, 최대 임차인 비중.

deal.tables["rent_roll"] 의 행을 읽는다. 열 키(있는 것만 씀):
  tenant(임차인), area(임대면적, 평), excl_area(전용면적, 평), rent_ppy(임대료, 원/평/월),
  mgmt_ppy(관리비, 원/평/월), deposit_ppy(보증금, 원/평), expiry(만기, YYYY-MM 또는 YYYY-MM-DD)
기준일은 assumptions.acq_date(매입일) → 렌트롤 출처의 기준일(as_of) 순으로 본다.

- 면적은 임대면적을 쓰고, 임대면적이 없을 때만 전용면적을 쓴다.
- 잔여기간(년) = (만기 연·월 − 기준일 연·월) 개월 ÷ 12, 0 미만은 0. 일(日)은 보지 않는다.
- 모든 행에 임대료·만기가 있으면 임차인별 현금흐름(lease 단위)으로 계산한다(operating_hold 참고).
  만기 전에는 계약 임대료, 만기 뒤와 현재 공실 면적은 시장 임대료(rent_ppy 가정) × 안정화 임대율로 재임대한다.
"""
from __future__ import annotations

import re

from ..facts import Fact

_DATE = re.compile(r"^\s*(\d{4})[-./](\d{1,2})")


def _v(x):
    return x.value if isinstance(x, Fact) else x


def ym(s) -> tuple[int, int] | None:
    if s is None:
        return None
    m = _DATE.match(str(s))
    return (int(m.group(1)), int(m.group(2))) if m else None


def months_between(a: tuple[int, int], b: tuple[int, int]) -> int:
    return (b[0] - a[0]) * 12 + (b[1] - a[1])


def as_of(deal) -> tuple[str | None, str | None]:
    """(기준일 문자열, 어디서 왔는지)."""
    f = deal.get("assumptions.acq_date")
    if not f.is_blank and ym(f.value):
        return str(f.value), "assumptions.acq_date"
    t = deal.table("rent_roll")
    sid = (t or {}).get("source_id")
    if sid:
        for s in deal.ledger.to_list():
            if s.get("id") == sid and ym(s.get("as_of")):
                return str(s.get("as_of")), f"sources.{sid}.as_of"
    return None, None


def read(deal) -> dict | None:
    """렌트롤이 없으면 None. leases 는 면적이 있는 행만."""
    t = deal.table("rent_roll")
    if not t or not t.get("rows"):
        return None
    asof, asof_src = as_of(deal)
    a = ym(asof)
    leases = []
    for r in t["rows"]:
        area = _v(r.get("area"))
        if area in (None, ""):
            area = _v(r.get("excl_area"))
        try:
            area = float(area)
        except (TypeError, ValueError):
            continue
        if area <= 0:
            continue
        e = ym(_v(r.get("expiry")))
        rem = None if (a is None or e is None) else max(0, months_between(a, e)) / 12
        num = {}
        for k in ("rent_ppy", "mgmt_ppy", "deposit_ppy"):
            x = _v(r.get(k))
            try:
                num[k] = None if x in (None, "") else float(x)
            except (TypeError, ValueError):
                num[k] = None
        try:
            excl = float(_v(r.get("excl_area")))
        except (TypeError, ValueError):
            excl = None
        fl = _v(r.get("floor"))
        leases.append({"tenant": str(_v(r.get("tenant")) or f"임차인 {len(leases) + 1}"), "area": area,
                       "excl_area": excl, "floor": None if fl in (None, "") else str(fl),
                       "expiry": None if e is None else f"{e[0]:04d}-{e[1]:02d}", "rem_years": rem, **num})
    if not leases:
        return None
    cash_ready = bool(a) and all(L["rem_years"] is not None and L["rent_ppy"] is not None for L in leases)
    return {"as_of": asof, "as_of_src": asof_src, "leases": leases, "cash_ready": cash_ready,
            "source_id": t.get("source_id")}


def metrics(rr: dict, nla_py: float | None, hold_years: int | None) -> dict:
    """WALE(면적·임대료 기준), 보유기간 중 연도별 만기 비중과 최대치, 최대 임차인 비중."""
    L = [x for x in rr["leases"]]
    area = sum(x["area"] for x in L)
    out = {"leased_area_py": area, "tenants": len(L), "wale_area_yr": None, "wale_rent_yr": None,
           "expiry_by_year": [], "max_expiry_share_pct": None, "max_expiry_year": None,
           "top_tenant": None, "top_tenant_share_pct": None, "top_tenant_basis": None,
           "occupancy_rr_pct": (area / nla_py * 100) if nla_py else None}
    dated = [x for x in L if x["rem_years"] is not None]
    if dated and len(dated) == len(L):
        out["wale_area_yr"] = sum(x["area"] * x["rem_years"] for x in L) / area
        if all(x["rent_ppy"] is not None for x in L):
            rent = sum(x["area"] * x["rent_ppy"] for x in L)
            out["wale_rent_yr"] = sum(x["area"] * x["rent_ppy"] * x["rem_years"] for x in L) / rent if rent else None
        H = int(hold_years or 0) or max(1, int(max(x["rem_years"] for x in L)) + 1)
        rows = []
        for y in range(1, H + 1):        # y년차 안에(잔여 y−1 초과 y 이하) 만기가 오는 면적
            a = sum(x["area"] for x in L if y - 1 < x["rem_years"] <= y or (y == 1 and x["rem_years"] == 0))
            rows.append({"year": y, "area": a, "share_pct": a / area * 100})
        out["expiry_by_year"] = rows
        top = max(rows, key=lambda r: r["share_pct"])
        out["max_expiry_share_pct"], out["max_expiry_year"] = top["share_pct"], top["year"]
    if all(x["rent_ppy"] is not None for x in L):
        w = {x["tenant"]: 0.0 for x in L}
        for x in L:
            w[x["tenant"]] += x["area"] * x["rent_ppy"]
        basis = "임대료"
    else:
        w = {x["tenant"]: 0.0 for x in L}
        for x in L:
            w[x["tenant"]] += x["area"]
        basis = "면적"
    tot = sum(w.values())
    if tot:
        k = max(w, key=w.get)
        out["top_tenant"], out["top_tenant_share_pct"], out["top_tenant_basis"] = k, w[k] / tot * 100, basis
    return out


_FLOOR = re.compile(r"^\s*(B|지하)?\s*(\d+)", re.I)


def floor_key(f) -> float:
    """층 정렬 키(높은 층이 먼저). B1·지하1 은 음수, 숫자 없는 층은 맨 뒤."""
    if f is None:
        return -1e9
    m = _FLOOR.match(str(f))
    if not m:
        return -1e9
    n = int(m.group(2))
    return -n if m.group(1) else n


def stacking(rr: dict) -> list[dict]:
    """층별 임차 현황(Stacking Plan) 행. 층이 있으면 높은 층부터, 없으면 렌트롤 순서.
    NOC(원/전용평/월) = (임대료 + 관리비) × 임대면적 ÷ 전용면적 — 임대료·관리비·전용면적이 모두 있을 때만."""
    L = list(rr["leases"])
    if any(x.get("floor") for x in L):
        L.sort(key=lambda x: floor_key(x.get("floor")), reverse=True)
    tot = sum(x["area"] for x in L)
    out = []
    for x in L:
        noc = None
        if x.get("excl_area") and x.get("rent_ppy") is not None and x.get("mgmt_ppy") is not None:
            noc = (x["rent_ppy"] + x["mgmt_ppy"]) * x["area"] / x["excl_area"]
        out.append({"floor": x.get("floor"), "tenant": x["tenant"], "area": x["area"], "excl_area": x.get("excl_area"),
                    "share_pct": x["area"] / tot * 100 if tot else None, "expiry": x.get("expiry"), "noc": noc})
    return out


def tenant_mix(rr: dict) -> list[dict]:
    """임차인별 면적 합과 비중(큰 순)."""
    w: dict[str, float] = {}
    for x in rr["leases"]:
        w[x["tenant"]] = w.get(x["tenant"], 0.0) + x["area"]
    tot = sum(w.values())
    return [{"tenant": k, "area": v, "share_pct": v / tot * 100 if tot else None}
            for k, v in sorted(w.items(), key=lambda kv: -kv[1])]
