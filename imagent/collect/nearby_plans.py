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
REDEV = re.compile(r"재개발|재건축|정비|재정비|촉진|주거환경|도시환경|\d+-\d+(?:-\d+)?(?:,\d+)*구역")  # 세운6-4-1구역 같은 하위 구역 번호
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
        out.append({"name": name, "kind": kind_of(name), "date": _date(props), "inside": inside, "dist_km": dist,
                    "ring": pts})
    out.sort(key=lambda d: (not d["inside"], d["dist_km"] if d["dist_km"] is not None else 99))
    return out, src


MAP_ZOOM = 15                    # 반경 1km 구역이 한 장에 들어오는 확대 단계(가로 약 4.8km)
MAP_SIZE = (1024, 640)
KIND_COLOR = {"정비사업": (214, 69, 65), "역세권": (230, 145, 30), "지구단위계획": (40, 100, 190)}


def _px(lon, lat, zoom):
    """웹 메르카토르(256px 타일) 화소 좌표."""
    w = 256 * 2 ** zoom
    x = (lon + 180) / 360 * w
    s = math.sin(math.radians(lat))
    y = (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * w
    return x, y


def overlay(png: bytes, lon: float, lat: float, plans: list[dict], zoom: int = MAP_ZOOM) -> bytes:
    """배경지도 위에 주변 구역 경계와 번호, 대상지 표시를 그린다(디자인 D5). 번호 = 표의 '번호' 열."""
    import io
    from PIL import Image, ImageDraw, ImageFont
    im = Image.open(io.BytesIO(png)).convert("RGBA")
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    cx, cy = _px(lon, lat, zoom)
    W, H = im.size
    to = lambda q: (_px(q[0], q[1], zoom)[0] - cx + W / 2, _px(q[0], q[1], zoom)[1] - cy + H / 2)  # noqa: E731
    try:
        font = ImageFont.load_default(size=max(14, W // 60))
    except TypeError:                                     # 오래된 Pillow
        font = ImageFont.load_default()
    for k, pl in enumerate(plans, start=1):
        ring = pl.get("ring") or []
        if len(ring) < 3:
            continue
        col = KIND_COLOR.get(pl.get("kind"), KIND_COLOR["지구단위계획"])
        pts = [to(q) for q in ring]
        d.polygon(pts, fill=col + (40,), outline=col + (230,))
        d.line(pts + [pts[0]], fill=col + (230,), width=3)
        mx, my = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
        mx, my = min(max(mx, 14), W - 14), min(max(my, 14), H - 14)
        r = max(11, W // 80)
        d.ellipse((mx - r, my - r, mx + r, my + r), fill=col + (255,), outline=(255, 255, 255, 255), width=2)
        d.text((mx, my), str(k), fill=(255, 255, 255, 255), font=font, anchor="mm")
    r = max(9, W // 100)                                   # 대상지
    d.rectangle((W / 2 - r, H / 2 - r, W / 2 + r, H / 2 + r), fill=(20, 20, 20, 255), outline=(255, 255, 255, 255), width=3)
    out = Image.alpha_composite(im, lay).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


def _plan_map(deal, c, lon, lat, plans, status):
    if not deal.path or not any(len(p.get("ring") or []) >= 3 for p in plans):
        return
    try:
        from . import osm_map
        base = osm_map.base_png(deal, lon, lat, MAP_ZOOM, MAP_SIZE)          # OSM 판넬 바탕이 있으면 그것을
        if base:
            png, msrc = base
        else:
            from .apis import vworld_map
            png, msrc = vworld_map(c, lon, lat, zoom=MAP_ZOOM, size=MAP_SIZE)
        img = overlay(png, lon, lat, plans)
    except Exception as e:  # noqa: BLE001 — 지도 실패는 표만 남김
        status["nearby_plans_map"] = f"{type(e).__name__}: {e}"[:120]
        return
    p = deal.path.parent / "assets" / "plan_map.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(img)
    deal.add_source(msrc)
    deal.set("images.plan_map", Fact("assets/plan_map.png", None, msrc.id, msrc.as_of, "api",
                                     note=f"배경지도({'OpenStreetMap 판넬' if msrc.id == 'OSM_OVERPASS' else '브이월드'}) 위에 "
                                          "지구단위계획구역 경계(API_VWORLD_PLAN)를 좌표 환산해 그림 — 근사 위치"))
    status["nearby_plans_map"] = "ok"


def _zone_group(deal, c, plans, plan_src, status):
    """대상지가 정비구역 안이면 구역 안 필지를 묶어 순대지 면적을 계산(M1)."""
    from . import zone_parcels as zp
    notice_area = deal.val("planning.zone_area_m2")
    zone = zp.pick_zone(plans, notice_area)
    if not zone:
        flagged = zp.zone_flag(deal)
        inside = [p for p in plans if p.get("inside") and p.get("kind") == "정비사업"]
        if inside and notice_area:
            status["zone_parcels"] = "대상지 포함 정비구역 경계가 고시 구역면적과 안 맞음"
        elif inside:
            status["zone_parcels"] = f"대상지 포함 정비구역 경계가 너무 큼(고시 구역면적 없음, {zp.NO_NOTICE_MAX_M2:,}㎡ 초과)"
        elif flagged:
            status["zone_parcels"] = f"토지이용계획상 {flagged} 안이지만 구역 경계 자료 없음 — 고시 지번 목록 필요"
        else:
            status["zone_parcels"] = "대상지 포함 정비구역 없음"
        name = zp.site_flag_name(deal)
        if name and deal.val("site.pnu"):        # 필지 대조: 토지이용계획 정비 표시를 이웃 필지로 따라감(모델 입력은 안 바꿈)
            try:
                w = zp.flag_walk(c, deal.val("site.lon"), deal.val("site.lat"), str(deal.val("site.pnu")), name, notice_area)
                zp.apply_walk(deal, w, name)
                status["zone_flag_walk"] = (f"ok({len(w['inside'])}필지·경계 {len(w['edge'])}필지)"
                                            + (f" — {w['stop']}" if w.get("stop") else ""))
            except Exception as e:  # noqa: BLE001 — 대조 실패는 상태만 남김
                status["zone_flag_walk"] = f"{type(e).__name__}: {e}"[:120]
        if (flagged or inside) and not deal.val("planning.lot_area_m2"):     # 고시 획지면적이 있으면 대지면적은 그 값
            deal.review.append({"path": "site.zone_net_area_m2", "kind": "수집",
                                "reason": f"대상지가 {flagged or '정비구역'} 안인데 구역 필지를 자동으로 묶지 못함 — 대지면적이 "
                                          "입력 필지만의 합. 정비(촉진)계획 고시문의 지번 목록을 함께 넣는 주소(extra_addresses)로 "
                                          "넣거나 고시 구역면적(planning.zone_area_m2)을 넣으면 구역 전체로 계산"})
        return
    try:
        parcels, src = zp.parcels_in(c, zone["ring"])
    except Exception as e:  # noqa: BLE001
        status["zone_parcels"] = f"{type(e).__name__}: {e}"[:120]
        deal.review.append({"path": "site.zone_net_area_m2", "kind": "수집",
                            "reason": f"정비구역 필지 묶음 실패: {e} — 구역 안 필지 주소를 함께 넣으면 대지면적을 필지 합으로 계산"})
        return
    if not parcels:
        status["zone_parcels"] = "구역 안 필지 없음"
        return
    area = zp.apply(deal, zone, parcels, src, plan_src.id)
    status["zone_parcels"] = f"ok({len(parcels)}필지, 순대지 {area:,.0f}㎡)"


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
            rows.append({"no": "-", "name": r["name"], "kind": "도시계획시설(교통)",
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
                rows.append({"no": str(n_plan), "name": Fact(d["name"], None, src.id, src.as_of, "api"), "kind": d["kind"],
                             "dist": (Fact.model(round(d["dist_km"], 2), "km", ["site.lon", "site.lat"],
                                                 "대상지에서 구역 경계까지 직선거리(대상지가 구역 안이면 0)")
                                      if d["dist_km"] is not None else Fact.blank("km", "경계 좌표 없음")),
                         "where": "대상지 포함" if d["inside"] else f"반경 {RADIUS_M / 1000:g}km",
                         "date": Fact(d["date"], None, src.id, src.as_of, "api") if d["date"] else Fact.blank(note="레이어에 고시일 없음")})
            status["nearby_plans"] = f"ok({n_plan}곳)" if plans else "반경 안 지구단위계획구역 없음"
            _plan_map(deal, c, lon, lat, plans[:MAX_ROWS], status)
            _zone_group(deal, c, plans, src, status)
        except ApiError as e:
            status["nearby_plans"] = str(e)
            deal.review.append({"path": "tables.nearby_plans", "kind": "수집",
                                "reason": f"주변 지구단위계획·정비구역: {e} — 서울도시공간포털·토지이음에서 확인 필요"})
        except Exception as e:  # noqa: BLE001 — 키 없음 등
            status["nearby_plans"] = f"{type(e).__name__}: {e}"
    if not rows:
        return
    deal.set_table("nearby_plans", "주변 지구단위계획·정비구역과 교통 도시계획시설", [
        {"key": "no", "label": "지도", "w": 0.4}, {"key": "name", "label": "구역·시설", "w": 3}, {"key": "kind", "label": "구분"},
        {"key": "where", "label": "위치"}, {"key": "dist", "label": "거리(km)", "fmt": ".2f"},
        {"key": "date", "label": "고시일"}], rows,
        note="철도망·도로 신설 계획 고시는 자동 수집 항목 아님 — 확인 필요")
    deal.set("planning.nearby_plan_count", Fact.model(n_plan, "곳", ["tables.nearby_plans"], f"반경 {RADIUS_M / 1000:g}km 지구단위계획구역"))
    deal.set("planning.nearby_redev_count", Fact.model(n_redev, "곳", ["tables.nearby_plans"], "이름에 재개발·재건축·정비 등이 들어간 구역"))
