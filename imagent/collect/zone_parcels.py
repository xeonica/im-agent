"""정비구역 필지 묶음(모델링 고도화 M1).

주소 하나만 넣어도, 대상지가 정비구역(재개발·재정비촉진 등) 안이면 그 구역 경계 안의 필지를 모두 모아
구역 전체를 한 사업으로 보고 대지면적·공시지가 합을 계산한다.
- 구역 경계: 브이월드 지구단위계획구역 레이어(nearby_plans.plan_areas)에서 대상지를 포함하고, 면적이
  고시문의 구역면적(planning.zone_area_m2)과 ±50% 안에서 가장 가까운 정비사업 구역. 고시 구역면적이 없으면 쓰지 않는다
  (지구 전체를 구역으로 잘못 잡는 것을 막기 위해).
- 필지: 브이월드 연속지적도(LP_PA_CBND_BUBUN)를 구역 경계로 조회, 필지 중심점이 경계 안인 것만.
- 면적: 지적도 경계 좌표로 계산한 근사값(토지대장 면적 아님). 도로·하천·구거·공원 등은 순대지에서 뺀다.
"""
from __future__ import annotations

import math
import os
import re

from ..facts import Fact, Source
from .http import ApiError, key
from .nearby_plans import VW_FEATURE_URL, _first_ring, _inside, _num

LAYER = "LP_PA_CBND_BUBUN"
PUBLIC_JIMOK = {"도", "천", "구", "제", "유", "공", "철", "수"}   # 도로·하천·구거·제방·유지·공원·철도·수도
MATCH_LO, MATCH_HI = 0.5, 1.5
NO_NOTICE_MAX_M2 = 50_000      # 분석 기본값(공개 출처 없음) — 고시 구역면적이 없을 때 정비구역 하나로 볼 경계 면적 상한(촉진지구 전체를 잡지 않게)
FLAG_NAMES = ("재정비촉진구역", "재정비촉진지구", "정비구역", "재개발구역", "재건축구역", "도시환경정비구역")
MAX_PAGES = 5
MAX_VERTS = 120


def ring_area_m2(ring) -> float:
    """경위도 다각형 면적(국지 평면 근사, ㎡)."""
    if len(ring) < 3:
        return 0.0
    lat0 = sum(q[1] for q in ring) / len(ring)
    kx, ky = 111320 * math.cos(math.radians(lat0)), 110540
    s = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        s += (x1 * kx) * (y2 * ky) - (x2 * kx) * (y1 * ky)
    return abs(s) / 2


def pick_zone(plans: list[dict], zone_area_m2: float | None) -> dict | None:
    """대상지를 포함한 정비사업 구역 하나.
    고시 구역면적이 있으면 ±50% 안에서 가장 가까운 것, 없으면 NO_NOTICE_MAX_M2 이하 중 가장 작은 것(하위 구역)."""
    best, gap = None, None
    for p in plans:
        if not p.get("inside") or p.get("kind") != "정비사업" or len(p.get("ring") or []) < 3:
            continue
        a = ring_area_m2(p["ring"])
        if zone_area_m2:
            r = a / zone_area_m2
            if MATCH_LO <= r <= MATCH_HI and (gap is None or abs(r - 1) < gap):
                best, gap = {**p, "area_m2": a, "matched": "고시 구역면적 대조"}, abs(r - 1)
        elif a <= NO_NOTICE_MAX_M2 and (gap is None or a < gap):
            best, gap = {**p, "area_m2": a, "matched": "고시 구역면적 없음 — 대상지를 담은 가장 작은 정비 경계"}, a
    return best


def zone_flag(deal) -> str | None:
    """토지이용계획(용도지역·지구)에 정비구역·재정비촉진지구 지정이 있으면 그 이름."""
    for r in ((deal.table("land_use_plan") or {}).get("rows") or []):
        nm = r.get("name")
        nm = str(nm.value if isinstance(nm, Fact) else nm or "")
        if any(k in nm for k in FLAG_NAMES) and str(r.get("relation") or "포함").find("저촉") < 0:
            return nm
    return None


def _jimok(jibun: str) -> str:
    m = re.search(r"([가-힣])\s*$", jibun or "")
    return m.group(1) if m else ""


def parcels_in(c, ring) -> tuple[list[dict], Source]:
    pts = list(ring)
    if len(pts) > MAX_VERTS:                                    # 주소 길이 제한: 꼭짓점을 솎아 조회(중심점 판정은 원래 경계로)
        k = math.ceil(len(pts) / MAX_VERTS)
        pts = pts[::k]
    poly = "POLYGON((" + ",".join(f"{x:.7f} {y:.7f}" for x, y in pts + [pts[0]]) + "))"
    out, page = [], 1
    ts = ""
    while page <= MAX_PAGES:
        p = {"service": "data", "request": "GetFeature", "data": LAYER, "key": key("VWORLD_KEY"),
             "geomFilter": poly, "geometry": "true", "attribute": "true", "crs": "EPSG:4326",
             "size": 1000, "page": page, "format": "json"}
        dom = os.environ.get("VWORLD_DOMAIN")
        if dom:
            p["domain"] = dom
        data, ts = c.get(VW_FEATURE_URL, p)
        r = (data or {}).get("response") or {}
        if r.get("status") == "NOT_FOUND":
            break
        if r.get("status") != "OK":
            err = r.get("error") or {}
            raise ApiError(f"브이월드 연속지적도: {r.get('status')} {err.get('code', '')}".strip())
        feats = (((r.get("result") or {}).get("featureCollection") or {}).get("features")) or []
        for f in feats:
            pr = f.get("properties") or {}
            pts = [(_num(q[0]), _num(q[1])) for q in _first_ring(f.get("geometry")) if len(q) >= 2]
            pts = [q for q in pts if q[0] is not None and q[1] is not None]
            if len(pts) < 3:
                continue
            cx, cy = sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts)
            if not _inside(cx, cy, ring):
                continue
            jb = str(pr.get("jibun") or "")
            out.append({"pnu": str(pr.get("pnu") or ""), "jibun": jb, "jimok": _jimok(jb),
                        "area_m2": ring_area_m2(pts), "price": _num(pr.get("jiga")), "ring": pts})
        total = _num(((r.get("page") or {}).get("total"))) or 1
        if page >= total:
            break
        page += 1
    seen, uniq = set(), []
    for q in out:
        if q["pnu"] and q["pnu"] in seen:
            continue
        seen.add(q["pnu"])
        uniq.append(q)
    src = Source(id="API_VWORLD_CBND", title="브이월드 데이터 API 연속지적도(LP_PA_CBND_BUBUN)", publisher="국토교통부",
                 url=VW_FEATURE_URL, retrieved_at=ts or None, as_of=(ts or "")[:10] or None, method="api")
    return uniq, src


def apply(deal, zone: dict, parcels: list[dict], src: Source, plan_src_id: str):
    """구역 필지 표와 순대지 합·공시지가 합을 deal 에 넣는다."""
    deal.add_source(src)
    net = [q for q in parcels if q["jimok"] not in PUBLIC_JIMOK]
    rows = []
    for q in sorted(parcels, key=lambda q: -q["area_m2"])[:14]:
        rows.append({"jibun": Fact(q["jibun"] or q["pnu"][-8:], None, src.id, src.as_of, "api"),
                     "jimok": q["jimok"] or "-",
                     "net": "순대지" if q["jimok"] not in PUBLIC_JIMOK else "제외(공공용지)",
                     "area": Fact.model(round(q["area_m2"], 1), "㎡", [f"tables.zone_parcels"], "지적도 경계로 계산(근사)"),
                     "price": Fact(q["price"], "원/㎡", src.id, src.as_of, "api") if q["price"] else Fact.blank("원/㎡")})
    deal.set_table("zone_parcels", "정비구역 안 필지(연속지적도)", [
        {"key": "jibun", "label": "지번", "w": 1.4}, {"key": "jimok", "label": "지목", "w": 0.5},
        {"key": "net", "label": "구분"}, {"key": "area", "label": "면적(㎡, 근사)", "fmt": ",.1f"},
        {"key": "price", "label": "공시지가(원/㎡)", "fmt": ",.0f"}], rows, source_id=src.id,
        note=f"구역 경계 안 필지 {len(parcels)}개 중 면적 큰 순 {len(rows)}개. 면적은 지적도 경계 좌표로 계산한 근사값(토지대장 면적 아님)")
    n_area = sum(q["area_m2"] for q in net)
    value = sum(q["area_m2"] * q["price"] for q in net if q["price"])
    deal.set("site.zone_name", Fact(zone["name"], None, plan_src_id, deal.get("site.lon").as_of, "api"))
    deal.set("site.zone_boundary_area_m2", Fact.model(round(zone["area_m2"], 0), "㎡", ["site.zone_name"],
                                                      "구역 경계 다각형 면적(근사)"))
    deal.set("site.zone_parcel_count", Fact.model(len(parcels), "필지", ["tables.zone_parcels"], "구역 경계 안 연속지적도 필지"))
    deal.set("site.zone_net_parcel_count", Fact.model(len(net), "필지", ["tables.zone_parcels"], "도로·하천·구거·공원 등 공공용지 지목 제외"))
    f = Fact.model(round(n_area, 1), "㎡", ["tables.zone_parcels"],
                   "추정 — 확인 필요: 구역 안 순대지 필지 면적 합(지적도 경계로 계산한 근사값, 공공용지 지목 제외)"
                   + (f" · 구역 선택: {zone['matched']}" if zone.get("matched") else ""))
    f.status = "review"
    deal.set("site.zone_net_area_m2", f)
    if value:
        deal.set("site.zone_official_land_value", Fact.model(round(value / 1e8, 1), "억원", ["tables.zone_parcels"],
                                                             "순대지 필지 면적 × 개별공시지가 합(근사)"))
    return n_area
