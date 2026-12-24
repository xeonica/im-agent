"""주변 지구단위계획·정비구역(브이월드 데이터 API) + 대상지에 걸린 교통 도시계획시설(토지이용계획).

브이월드 2D 데이터 API 의 지구단위계획구역 레이어(LT_C_UPISUQ161)를 대상지 좌표 반경으로 조회한다.
정비사업(재개발·재건축 등)도 지구단위계획구역으로 지정된 곳은 이 레이어에 이름으로 나온다.
철도망·도로 신설 계획 고시는 공공 API 가 없어 자동 수집하지 않는다(확인 필요).
"""
from __future__ import annotations

import math
import os
import re

from ..facts import Fact, Source
from .http import ApiError, key

VW_FEATURE_URL = "https://api.vworld.kr/req/data"
LAYER = "LT_C_UPISUQ161"
RADIUS_M = 1000
MAX_ROWS = 12
NAME_KEYS = ("dgm_nm", "uname", "dgmNm", "name", "zone_nm", "znNm")
DATE_KEYS = ("ntfc_de", "ntfdate", "ntfc_dt", "nt_date", "ntfcDe", "dgm_ntfc_de")
REDEV = re.compile(r"재개발|재건축|정비|재정비|촉진|주거환경|도시환경")
TRANSIT = re.compile(r"도로|[광대중소]로\d|철도|광장|주차장|궤도|교통")


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _first_ring(geom):
    if not isinstance(geom, dict):
        return []
    co = geom.get("coordinates") or []
    t = geom.get("type")
    try:
        if t == "Polygon":
            return co[0]
        if t == "MultiPolygon":
            return co[0][0]
    except (IndexError, TypeError):
        return []
    return []


def _inside(x, y, ring):
    inside = False
    for i in range(len(ring)):
        x1, y1 = ring[i][:2]
        x2, y2 = ring[i - 1][:2]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
            inside = not inside
    return inside


def _km(lon1, lat1, lon2, lat2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _date(props):
    for k in DATE_KEYS:
        v = str(props.get(k) or "").strip()
        m = re.fullmatch(r"(\d{4})[-./]?(\d{2})[-./]?(\d{2}).*", v)
        if m:
            return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def kind_of(name: str) -> str:
    if REDEV.search(name):
        return "정비사업"
    if "역세권" in name:
        return "역세권"
    return "지구단위계획"


def plan_areas(c, lon: float, lat: float, radius_m: int = RADIUS_M) -> tuple[list[dict], Source]:
    p = {"service": "data", "request": "GetFeature", "data": LAYER, "key": key("VWORLD_KEY"),
         "geomFilter": f"POINT({lon} {lat})", "buffer": radius_m, "geometry": "true", "attribute": "true",
         "crs": "EPSG:4326", "size": 100, "page": 1, "format": "json"}
    dom = os.environ.get("VWORLD_DOMAIN")
    if dom:
        p["domain"] = dom
    data, ts = c.get(VW_FEATURE_URL, p)
    r = (data or {}).get("response") or {}
    src = Source(id="API_VWORLD_PLAN", title="브이월드 데이터 API 지구단위계획구역(LT_C_UPISUQ161)", publisher="국토교통부",
                 url=VW_FEATURE_URL, retrieved_at=ts, as_of=ts[:10], method="api")
    if r.get("status") == "NOT_FOUND":
        return [], src
    if r.get("status") != "OK":
        err = r.get("error") or {}
        raise ApiError(f"브이월드 지구단위계획: {r.get('status')} {err.get('code', '')}".strip())
    feats = (((r.get("result") or {}).get("featureCollection") or {}).get("features")) or []
    out, seen = [], set()
    for f in feats:
        props = f.get("properties") or {}
        name = next((str(props[k]).strip() for k in NAME_KEYS if props.get(k)), "")
        if not name or name in seen:
            continue
        seen.add(name)
        ring = _first_ring(f.get("geometry"))
        pts = [(_num(q[0]), _num(q[1])) for q in ring if len(q) >= 2]
        pts = [q for q in pts if q[0] is not None and q[1] is not None]
        inside = bool(pts) and _inside(lon, lat, pts)
        if pts:
            cx, cy = sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts)
            dist = 0.0 if inside else min(_km(lon, lat, q[0], q[1]) for q in pts)
        else:
            dist = None
        out.append({"name": name, "kind": kind_of(name), "date": _date(props), "inside": inside, "dist_km": dist})
    out.sort(key=lambda d: (not d["inside"], d["dist_km"] if d["dist_km"] is not None else 99))
    return out, src


def collect(deal, c, status):
    lon, lat = deal.val("site.lon"), deal.val("site.lat")
    rows = []
    # 대상지에 걸린 교통 관련 도시계획시설(토지이용계획에서)
    lu = (deal.table("land_use_plan") or {}).get("rows") or []
    seen = set()
    for i, r in enumerate(lu):
        nm = r["name"].value if isinstance(r.get("name"), Fact) else None
        if nm and TRANSIT.search(nm) and nm not in seen:
            seen.add(nm)
            rows.append({"name": r["name"], "kind": "도시계획시설(교통)",
                         "dist": Fact.model(0.0, "km", [f"tables.land_use_plan[{i}].name"], "대상지 필지에 지정"),
                         "where": "대상지 " + (r.get("relation") or "저촉"), "date": Fact.blank(note="토지이용계획에 고시일 없음")})
    n_plan = n_redev = 0
    if lon is None or lat is None:
        status["nearby_plans"] = "좌표 없음"
    else:
        try:
            plans, src = plan_areas(c, lon, lat)
            deal.add_source(src)
            for d in plans[:MAX_ROWS]:
                n_plan += 1
                n_redev += d["kind"] == "정비사업"
                rows.append({"name": Fact(d["name"], None, src.id, src.as_of, "api"), "kind": d["kind"],
                             "dist": (Fact.model(round(d["dist_km"], 2), "km", ["site.lon", "site.lat"],
                                                 "대상지에서 구역 경계까지 직선거리(대상지가 구역 안이면 0)")
                                      if d["dist_km"] is not None else Fact.blank("km", "경계 좌표 없음")),
                         "where": "대상지 포함" if d["inside"] else f"반경 {RADIUS_M / 1000:g}km",
                         "date": Fact(d["date"], None, src.id, src.as_of, "api") if d["date"] else Fact.blank(note="레이어에 고시일 없음")})
            status["nearby_plans"] = f"ok({n_plan}곳)" if plans else "반경 안 지구단위계획구역 없음"
        except ApiError as e:
            status["nearby_plans"] = str(e)
            deal.review.append({"path": "tables.nearby_plans", "kind": "수집",
                                "reason": f"주변 지구단위계획·정비구역: {e} — 서울도시공간포털·토지이음에서 확인 필요"})
        except Exception as e:  # noqa: BLE001 — 키 없음 등
            status["nearby_plans"] = f"{type(e).__name__}: {e}"
    if not rows:
        return
    deal.set_table("nearby_plans", "주변 지구단위계획·정비구역과 교통 도시계획시설", [
        {"key": "name", "label": "구역·시설", "w": 3}, {"key": "kind", "label": "구분"},
        {"key": "where", "label": "위치"}, {"key": "dist", "label": "거리(km)", "fmt": ".2f"},
        {"key": "date", "label": "고시일"}], rows,
        note="철도망·도로 신설 계획 고시는 자동 수집 항목 아님 — 확인 필요")
    deal.set("planning.nearby_plan_count", Fact.model(n_plan, "곳", ["tables.nearby_plans"], f"반경 {RADIUS_M / 1000:g}km 지구단위계획구역"))
    deal.set("planning.nearby_redev_count", Fact.model(n_redev, "곳", ["tables.nearby_plans"], "이름에 재개발·재건축·정비 등이 들어간 구역"))
