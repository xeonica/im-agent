"""OpenStreetMap 데이터로 그리는 판넬 지도(디자인 고도화 D1).

참고 템플릿의 위치도처럼 회색 판넬 위에 도로·철도·건물·녹지·수계를 단색으로 그리고,
대상지(앰버 윤곽)와 지하철역(◆ + 번호)을 얹는다. 역 이름·거리는 그림이 아니라 슬라이드의 표(tables.osm_stations)로 넣는다.
- 데이터: Overpass API(OpenStreetMap, ODbL). 인쇄물에는 '© OpenStreetMap contributors' 와 저작권 주소를 적는다.
- 실패(접속 차단·시간 초과)하면 호출 쪽에서 브이월드 배경지도를 그대로 쓴다.
- 같은 투영(웹 메르카토르, 같은 확대 단계·크기)으로 그려 주변 계획 지도·사례 지도의 바탕으로도 쓴다.
"""
from __future__ import annotations

import io
import json
import math

from ..facts import Source

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
COPYRIGHT_URL = "https://www.openstreetmap.org/copyright"
CREDIT = "© OpenStreetMap contributors · openstreetmap.org/copyright"
RADIUS_M = 1300                  # 1024×640, 16단계(가로 약 2.4km)를 덮는 반경
WIDE_M = 2600                    # 15단계(가로 약 4.8km) 주변 계획·사례 지도용 큰 도로·녹지
BUILDING_M = 700
PANEL_ZOOM = 16
PANEL_SIZE = (1024, 640)
MAX_STATIONS = 4

# 색(디자인 값): 회색 판넬, 단색 지물. 대상지는 앰버.
BG = (236, 236, 233)
PARK = (214, 223, 206)
WATER = (196, 214, 228)
BUILDING = (219, 218, 213)
BUILDING_LINE = (204, 203, 198)
ROAD = (255, 255, 255)
ROAD_LINE = (196, 196, 192)
RAIL = (110, 110, 112)
RAIL_UNDER = (128, 112, 160)
STATION = (46, 46, 50)
SITE = (232, 150, 30)
ROAD_W = {"motorway": 9, "trunk": 9, "primary": 8, "secondary": 6, "tertiary": 5,
          "residential": 3, "unclassified": 3, "service": 2, "living_street": 2}
MAJOR = ("motorway", "trunk", "primary", "secondary", "tertiary")


def query(lon: float, lat: float, radius_m: int = RADIUS_M, wide_m: int = WIDE_M) -> str:
    """판넬(16단계)은 반경 radius_m 의 모든 지물, 주변 계획·사례 지도(15단계)는 반경 wide_m 의 큰 도로·철도·녹지·수계."""
    def a(r):
        return f"(around:{r},{lat:.6f},{lon:.6f})"
    big = "|".join(MAJOR)
    small = "|".join(k for k in ROAD_W if k not in MAJOR)
    return ("[out:json][timeout:25];("
            f'way["highway"~"^({big})$"]{a(wide_m)};'
            f'way["highway"~"^({small})$"]{a(radius_m)};'
            f'way["railway"~"^(rail|subway|light_rail)$"]{a(wide_m)};'
            f'node["railway"="station"]{a(radius_m)};node["public_transport"="station"]{a(radius_m)};'
            f'way["leisure"~"^(park|garden)$"]{a(wide_m)};way["landuse"~"^(grass|forest|recreation_ground)$"]{a(wide_m)};'
            f'way["natural"="water"]{a(wide_m)};way["waterway"="riverbank"]{a(wide_m)};'
            f'way["building"]{a(BUILDING_M)};'
            ");out geom;")


def fetch(c, lon: float, lat: float, radius_m: int = RADIUS_M) -> tuple[dict, Source]:
    data, ts = c.get(OVERPASS_URL, {"data": query(lon, lat, radius_m)})
    if not isinstance(data, dict) or "elements" not in data:
        raise ValueError("Overpass 응답 형식이 다름")
    data["_retrieved_at"] = ts
    return data, source(ts)


def _px(lon, lat, zoom):
    w = 256 * 2 ** zoom
    s = math.sin(math.radians(lat))
    return (lon + 180) / 360 * w, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * w


def _m(lon1, lat1, lon2, lat2):
    p = math.radians((lat1 + lat2) / 2)
    return math.hypot((lon2 - lon1) * 111320 * math.cos(p), (lat2 - lat1) * 110540)


def _inside(x, y, ring):
    n, ok, j = len(ring), False, len(ring) - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            ok = not ok
        j = i
    return ok


def _geom(e):
    return [(g["lon"], g["lat"]) for g in e.get("geometry") or [] if "lon" in g]


def stations(data: dict, lon: float, lat: float, n: int = MAX_STATIONS) -> list[dict]:
    """가까운 역(이름이 같은 노드는 한 번). 반환: name, lon, lat, dist_m."""
    seen, out = set(), []
    for e in data.get("elements", []):
        if e.get("type") != "node":
            continue
        tg = e.get("tags") or {}
        nm = tg.get("name:ko") or tg.get("name")
        if not nm:
            continue
        key = nm.split("(")[0].strip().removesuffix("역")
        if key in seen:
            continue
        seen.add(key)
        out.append({"name": nm, "lon": e["lon"], "lat": e["lat"], "dist_m": _m(lon, lat, e["lon"], e["lat"])})
    return sorted(out, key=lambda r: r["dist_m"])[:n]


def site_footprint(data: dict, lon: float, lat: float):
    """좌표가 들어 있는 건물 윤곽(없으면 None). 대상지 표시용 근사."""
    for e in data.get("elements", []):
        if e.get("type") == "way" and "building" in (e.get("tags") or {}):
            g = _geom(e)
            if len(g) >= 3 and _inside(lon, lat, g):
                return g
    return None


def _dashed(d, pts, fill, width, dash):
    on, left = True, dash
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        seg = math.hypot(x1 - x0, y1 - y0)
        t = 0.0
        while t < seg:
            step = min(left, seg - t)
            if on:
                a, b = t / seg, (t + step) / seg
                d.line([(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a), (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)],
                       fill=fill, width=width)
            t += step
            left -= step
            if left <= 1e-9:
                on, left = not on, dash
    return d


def render(data: dict, lon: float, lat: float, zoom: int = PANEL_ZOOM, size=PANEL_SIZE,
           marks: list[dict] | None = None, site: bool = True) -> bytes:
    """판넬 지도 PNG. marks: 역 표시 [{lon, lat, no}] — 없으면 stations() 상위 MAX_STATIONS 곳."""
    from PIL import Image, ImageDraw, ImageFont
    W, H = size
    sc = 2                                                 # 2배로 그린 뒤 줄여 선을 매끄럽게
    im = Image.new("RGB", (W * sc, H * sc), BG)
    d = ImageDraw.Draw(im)
    cx, cy = _px(lon, lat, zoom)

    def to(q):
        x, y = _px(q[0], q[1], zoom)
        return ((x - cx) * sc + W * sc / 2, (y - cy) * sc + H * sc / 2)

    els = data.get("elements", [])

    def tag(e, k):
        return (e.get("tags") or {}).get(k)

    def area(pred, fill, line=None):
        for e in els:
            if e.get("type") == "way" and pred(e):
                g = _geom(e)
                if len(g) >= 3:
                    d.polygon([to(q) for q in g], fill=fill, outline=line)

    area(lambda e: tag(e, "leisure") in ("park", "garden") or tag(e, "landuse") in ("grass", "forest", "recreation_ground"), PARK)
    area(lambda e: tag(e, "natural") == "water" or tag(e, "waterway") == "riverbank", WATER)
    area(lambda e: tag(e, "building") is not None, BUILDING, BUILDING_LINE)
    roads = [e for e in els if e.get("type") == "way" and tag(e, "highway") in ROAD_W]
    roads.sort(key=lambda e: ROAD_W[tag(e, "highway")])
    for casing in (True, False):                           # 테두리 먼저, 흰 선 나중
        for e in roads:
            w = ROAD_W[tag(e, "highway")] * sc
            pts = [to(q) for q in _geom(e)]
            if len(pts) >= 2:
                d.line(pts, fill=ROAD_LINE if casing else ROAD, width=w + 2 * sc if casing else w, joint="curve")
    for e in els:
        if e.get("type") == "way" and tag(e, "railway"):
            pts = [to(q) for q in _geom(e)]
            if len(pts) < 2:
                continue
            if tag(e, "tunnel") == "yes" or tag(e, "layer") in ("-1", "-2", "-3"):
                _dashed(d, pts, RAIL_UNDER, 2 * sc, 9 * sc)        # 지하 구간: 점선
            else:
                d.line(pts, fill=RAIL, width=3 * sc)
                d.line(pts, fill=BG, width=1 * sc)                 # 지상 철도: 가운데 흰 줄
    if site:
        fp = site_footprint(data, lon, lat)
        if fp:
            pts = [to(q) for q in fp]
            d.line(pts + [pts[0]], fill=SITE, width=5 * sc)
        r = 13 * sc
        x0, y0 = W * sc / 2, H * sc / 2
        d.ellipse((x0 - r * 2.2, y0 - r * 2.2, x0 + r * 2.2, y0 + r * 2.2), outline=SITE, width=4 * sc)
        d.ellipse((x0 - r * .55, y0 - r * .55, x0 + r * .55, y0 + r * .55), fill=SITE)
    if marks is None:
        marks = [{"lon": s["lon"], "lat": s["lat"], "no": i} for i, s in enumerate(stations(data, lon, lat), start=1)]
    try:
        font = ImageFont.load_default(size=13 * sc)
    except TypeError:                                      # 오래된 Pillow
        font = ImageFont.load_default()
    for m in marks:
        x, y = to((m["lon"], m["lat"]))
        if not (0 <= x <= W * sc and 0 <= y <= H * sc):
            continue
        r = 10 * sc
        d.polygon([(x, y - r), (x + r, y), (x, y + r), (x - r, y)], fill=STATION, outline=(255, 255, 255))
        if m.get("no") is not None:
            bx, by = x + r + 3 * sc, y - r - 2 * sc
            d.rectangle((bx, by, bx + 20 * sc, by + 20 * sc), fill=STATION)
            d.text((bx + 10 * sc, by + 10 * sc), str(m["no"]), fill=(255, 255, 255), font=font, anchor="mm")
    try:                                                   # 저작권 표시(ODbL)
        small = ImageFont.load_default(size=11 * sc)
    except TypeError:
        small = font
    txt = "(c) OpenStreetMap contributors"
    tw = d.textlength(txt, font=small)
    d.rectangle((W * sc - tw - 14 * sc, H * sc - 22 * sc, W * sc, H * sc), fill=(255, 255, 255))
    d.text((W * sc - 7 * sc, H * sc - 11 * sc), txt, fill=(90, 90, 90), font=small, anchor="rm")
    out = im.resize((W, H), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def load_cached(deal):
    """앞서 받아 둔 OSM 데이터(assets/osm.json). 주변 계획·사례 지도의 바탕으로 다시 쓴다."""
    if not deal.path:
        return None
    p = deal.path.parent / "assets" / "osm.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except (OSError, ValueError):
        return None


def base_png(deal, lon, lat, zoom, size) -> tuple[bytes, Source] | None:
    """OSM 데이터가 있으면 그 위에 다른 표시를 얹을 바탕 지도(대상지 표시는 뺌)."""
    data = load_cached(deal)
    if not data or not data.get("elements"):
        return None
    return render(data, lon, lat, zoom=zoom, size=size, marks=[], site=False), source(data.get("_retrieved_at"))


def source(ts: str | None) -> Source:
    ts = ts or ""
    return Source(id="OSM_OVERPASS", title="OpenStreetMap(Overpass API) 도로·철도·건물·녹지", publisher="OpenStreetMap contributors",
                  url=COPYRIGHT_URL, retrieved_at=ts or None, as_of=ts[:10] or None, method="api",
                  note="ODbL. 판넬 지도는 이 데이터를 단색으로 다시 그린 것")
