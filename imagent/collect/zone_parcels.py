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


def _other_rings(geom) -> list:
    """첫 바깥 테두리를 뺀 나머지(구멍과 떨어진 조각). 도로 필지는 블록을 둘러싼 그물이라 구멍을 빼야 블록 안이 도로가 되지 않는다."""
    out = []
    try:
        co = geom["coordinates"]
        for r in (co if geom["type"] == "Polygon" else [r for poly in co for r in poly] if geom["type"] == "MultiPolygon" else [])[1:]:
            pts = [(_num(q[0]), _num(q[1])) for q in r if len(q) >= 2]
            if len(pts) >= 3 and all(x is not None and y is not None for x, y in pts):
                out.append(pts)
    except (KeyError, IndexError, TypeError):           # 모양이 깨진 자료여도 필지 조회는 계속한다
        return []
    return out


def parcels_in(c, ring, by_center: bool = True) -> tuple[list[dict], Source]:
    """경계(ring)로 조회한 필지. by_center 면 중심점이 경계 안인 것만, 아니면 걸친 필지까지 모두(긴 도로 필지 등)."""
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
            if by_center and not _inside(cx, cy, ring):
                continue
            jb = str(pr.get("jibun") or "")
            out.append({"pnu": str(pr.get("pnu") or ""), "jibun": jb, "jimok": _jimok(jb),
                        "area_m2": ring_area_m2(pts), "price": _num(pr.get("jiga")), "ring": pts, "rest": _other_rings(f.get("geometry"))})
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


# ---------------------------------------------------------------- 필지 대조(토지이용계획 정비구역 표시 따라가기)
# 정비구역 경계 도면을 공개 API로 받을 수 없을 때, 필지마다 토지이용계획(브이월드 getLandUseAttr)에 적힌 정비구역 지정을
# 대상 필지에서부터 이웃 필지로 따라가 '정비구역 표시가 이어진 필지 묶음'을 만든다. 관계가 '포함'이면 구역 안,
# '저촉'이면 경계에 걸친 필지로 따로 센다. 고시 구역면적과 견주는 대조용이며 모델 입력(대지면적)은 바꾸지 않는다.
WALK_MAX = 500          # 분석 기본값(공개 출처 없음) — 따라갈 필지 수 상한(넘으면 경계 구분 불가로 보고)
WALK_SECONDS = 60       # 분석 기본값(공개 출처 없음) — 대조에 쓰는 시간 상한
WALK_WORKERS = 4
FLAG_ORDER = ("재정비촉진구역", "정비구역", "재개발구역", "재건축구역", "도시환경정비구역", "재정비촉진지구")


def site_flag_name(deal) -> str | None:
    """대상 필지 토지이용계획의 정비 지정 중 가장 좁은 이름(촉진지구보다 촉진구역·정비구역을 먼저)."""
    names = []
    for r in ((deal.table("land_use_plan") or {}).get("rows") or []):
        nm = r.get("name")
        names.append(str(nm.value if isinstance(nm, Fact) else nm or ""))
    for want in FLAG_ORDER:
        if any(n == want for n in names):
            return want
    return None


def _box(lon, lat, half_m):
    dx, dy = half_m / (111320 * math.cos(math.radians(lat))), half_m / 110540
    return [(lon - dx, lat - dy), (lon + dx, lat - dy), (lon + dx, lat + dy), (lon - dx, lat + dy)]


def _vkeys(ring):
    return {(round(x, 5), round(y, 5)) for x, y in ring}


def _retry(fn, tries=3, wait=1.5):
    import time
    for i in range(tries):
        try:
            return fn()
        except ApiError as e:
            if i == tries - 1 or not re.search(r"HTTP 5\d\d", str(e)):
                raise
            time.sleep(wait * (i + 1))


def _flag_of(c, pnu, name):
    from . import apis
    from .http import Client
    cc = Client(cache_dir=c.cache_dir, offline=c.offline, timeout=c.timeout)
    try:
        rows, _ = _retry(lambda: apis.land_use_plan(cc, pnu))
    except Exception:  # noqa: BLE001 — 한 필지 조회 실패는 '확인 못함'으로 셈
        return "?"
    rel = [str(r.get("relation") or "") for r in rows if str(r.get("name") or "") == name]
    if not rel:
        return None
    return "저촉" if all("저촉" in x for x in rel) else "포함"


def flag_walk(c, lon, lat, start_pnu, name, notice_area_m2=None, flag_of=None, fetch=None) -> dict:
    """대상 필지에서 시작해 같은 정비 지정이 적힌 이웃 필지를 따라간다. 반환: {inside, edge, stop, checked, src}."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    flag_of = flag_of or (lambda pnu: _flag_of(c, pnu, name))
    half = max(150.0, math.sqrt(notice_area_m2 or 0) * 1.2)
    try:
        parcels, src = _retry(lambda: (fetch or parcels_in)(c, _box(lon, lat, half)), tries=2)
    except ApiError:
        half *= 0.6                                         # 넓은 범위 조회가 실패하면 좁혀 한 번 더
        try:
            parcels, src = _retry(lambda: (fetch or parcels_in)(c, _box(lon, lat, half)), tries=2)
        except ApiError as e:
            raise ApiError(f"연속지적도 범위 조회 실패: {e}") from e
    by = {q["pnu"]: q for q in parcels if q.get("pnu")}
    if start_pnu not in by:
        hit = [q for q in parcels if _inside(lon, lat, q["ring"])]
        if not hit:
            return {"inside": [], "edge": [], "stop": "대상 필지를 연속지적도에서 찾지 못함", "checked": 0, "src": src}
        start_pnu = hit[0]["pnu"]
    vert = {}
    for p, q in by.items():
        for k in _vkeys(q["ring"]):
            vert.setdefault(k, set()).add(p)
    nbr = lambda p: {o for k in _vkeys(by[p]["ring"]) for o in vert.get(k, ()) if o != p}   # noqa: E731
    seen, status, frontier, stop, t0 = {start_pnu}, {}, [start_pnu], None, time.time()
    with ThreadPoolExecutor(WALK_WORKERS) as ex:
        while frontier:
            if len(status) + len(frontier) > WALK_MAX:
                stop = f"정비 표시가 이어진 필지가 {WALK_MAX}개를 넘어 구역 경계를 구분할 수 없음(촉진지구 전체로 이어진 것으로 보임)"
                break
            if time.time() - t0 > WALK_SECONDS:
                stop = f"{WALK_SECONDS}초 안에 끝나지 않아 멈춤(확인한 필지 {len(status)}개)"
                break
            res = list(ex.map(lambda p: (p, flag_of(p)), frontier))
            nxt = []
            for p, s in res:
                status[p] = s
                if s and s != "?":
                    for o in nbr(p):
                        if o not in seen:
                            seen.add(o)
                            nxt.append(o)
            frontier = nxt
    if not stop and any(s and s != "?" for p, s in status.items() if _touches_box(by[p]["ring"], lon, lat, half)):
        stop = "정비 표시 필지가 조회 범위 끝까지 이어져 구역이 더 넓을 수 있음"
    inside = [by[p] for p, s in status.items() if s == "포함"]
    edge = [by[p] for p, s in status.items() if s == "저촉"]
    fail = sum(1 for s in status.values() if s == "?")
    if fail:
        stop = (stop + ". " if stop else "") + f"토지이용계획 조회 실패 {fail}필지 — 그 너머는 확인 못함"
    return {"inside": inside, "edge": edge, "stop": stop, "checked": len(status), "src": src, "failed": fail}


def _touches_box(ring, lon, lat, half):
    b = _box(lon, lat, half)
    x0, y0, x1, y1 = b[0][0], b[0][1], b[2][0], b[2][1]
    ex, ey = (x1 - x0) * 0.01, (y1 - y0) * 0.01
    return any(x < x0 + ex or x > x1 - ex or y < y0 + ey or y > y1 - ey for x, y in ring)


def apply_walk(deal, w: dict, name: str):
    """필지 대조 결과를 표·값·검토 메모로. 모델 입력은 바꾸지 않는다."""
    src = w["src"]
    deal.add_source(src)
    ins, edge = w["inside"], w["edge"]
    a_in = sum(q["area_m2"] for q in ins)
    a_edge = sum(q["area_m2"] for q in edge)
    val = sum(q["area_m2"] * q["price"] for q in ins if q["price"])
    rows = []
    for tag, qs in (("구역 안", ins), ("경계 걸침", edge)):
        for q in sorted(qs, key=lambda q: q["jibun"]):
            rows.append({"jibun": Fact(q["jibun"] or q["pnu"][-8:], None, src.id, src.as_of, "api"), "rel": tag,
                         "jimok": q["jimok"] or "-",
                         "area": Fact.model(round(q["area_m2"], 1), "㎡", ["tables.zone_flag_parcels"], "지적도 경계로 계산(근사)"),
                         "price": Fact(q["price"], "원/㎡", src.id, src.as_of, "api") if q["price"] else Fact.blank("원/㎡")})
    deal.set_table("zone_flag_parcels", f"토지이용계획에 '{name}' 표시가 이어진 필지(연속지적도·토지이용계획)", [
        {"key": "jibun", "label": "지번", "w": 1.4}, {"key": "rel", "label": "구분"}, {"key": "jimok", "label": "지목", "w": 0.5},
        {"key": "area", "label": "면적(㎡, 근사)", "fmt": ",.1f"}, {"key": "price", "label": "공시지가(원/㎡)", "fmt": ",.0f"}],
        rows, source_id=src.id,
        note="대상 필지에서 이웃 필지로 토지이용계획의 정비 지정을 따라감. '포함'은 구역 안, '저촉'은 경계에 걸친 필지. 면적은 지적도 근사값")
    ins_ = ["tables.zone_flag_parcels"]
    deal.set("site.flag_parcel_count", Fact.model(len(ins), "필지", ins_, f"토지이용계획에 '{name}' 포함 표시가 이어진 필지"))
    deal.set("site.flag_edge_count", Fact.model(len(edge), "필지", ins_, "경계에 걸친(저촉) 필지"))
    deal.set("site.flag_parcel_area_m2", Fact.model(round(a_in, 1), "㎡", ins_, "구역 안 필지 면적 합(지적도 근사, 도로 등 공공용지 포함)"))
    deal.set("site.flag_edge_area_m2", Fact.model(round(a_edge, 1), "㎡", ins_, "경계 걸침 필지 면적 합(구역에 일부만 들어감)"))
    if val:
        deal.set("site.flag_official_land_value", Fact.model(round(val / 1e8, 1), "억원", ins_,
                                                             "구역 안 필지 면적 × 개별공시지가 합(근사, 공공용지 포함)"))
    zone = deal.val("planning.zone_area_m2")
    prior = deal.val("planning.prior_asset_100m")
    msg = f"필지 대조: '{name}' 표시가 이어진 필지 {len(ins)}개 {a_in:,.0f}㎡, 경계 걸침 {len(edge)}개 {a_edge:,.0f}㎡"
    if zone:
        diff = a_in - zone
        msg += f" vs 고시 구역면적 {zone:,.0f}㎡(차이 {diff:+,.0f}㎡, {diff / zone * 100:+.1f}%)"
    if val:
        msg += f". 구역 안 필지 공시지가 합 {val / 1e8:,.0f}억원" + (f" · 고시 종전자산 {prior:,.0f}억원(산정 기준이 달라 맞추지 않음)" if prior else "")
    if w.get("stop"):
        msg += f". 한계: {w['stop']}"
    deal.review.append({"path": "tables.zone_flag_parcels", "kind": "필지 대조", "reason": msg})
    return msg


def parcel_at(c, lon: float, lat: float) -> tuple[dict | None, Source]:
    """좌표가 놓인 연속지적도 필지 하나(주소 검색에 없는 지번 — 합필·지번 변경 — 의 대체 조회)."""
    p = {"service": "data", "request": "GetFeature", "data": LAYER, "key": key("VWORLD_KEY"),
         "geomFilter": f"POINT({lon:.7f} {lat:.7f})", "geometry": "false", "attribute": "true",
         "crs": "EPSG:4326", "size": 10, "page": 1, "format": "json"}
    dom = os.environ.get("VWORLD_DOMAIN")
    if dom:
        p["domain"] = dom
    data, ts = c.get(VW_FEATURE_URL, p)
    r = (data or {}).get("response") or {}
    src = Source(id="API_VWORLD_CBND", title="브이월드 데이터 API 연속지적도(LP_PA_CBND_BUBUN)", publisher="국토교통부",
                 url=VW_FEATURE_URL, retrieved_at=ts or None, as_of=(ts or "")[:10] or None, method="api")
    if r.get("status") == "NOT_FOUND":
        return None, src
    if r.get("status") != "OK":
        err = r.get("error") or {}
        raise ApiError(f"브이월드 연속지적도: {r.get('status')} {err.get('code', '')}".strip())
    feats = (((r.get("result") or {}).get("featureCollection") or {}).get("features")) or []
    for f in feats:
        pr = f.get("properties") or {}
        pnu = str(pr.get("pnu") or "")
        if len(pnu) == 19:
            return {"pnu": pnu, "jibun": str(pr.get("jibun") or ""), "addr": str(pr.get("addr") or "")}, src
    return None, src
