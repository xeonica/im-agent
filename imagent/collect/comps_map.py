"""비교 사례 위치도 — 임대 사례(리서치사 임대안내문 건물)와 매매 사례(실거래 법정동)를 대상지 지도 위에 번호로 찍는다.

- 임대 사례: 임대안내문 데이터셋에서 대상지와 같은 구(또는 같은 권역) 건물 주소를 지오코딩해 반경 RADIUS_KM 안의
  가까운 순 LEASE_MAX 건. 번호 1, 2, … 로 표시하고 표에 거리·임대 조건을 적는다.
- 매매 사례: 국토부 상업업무용 실거래는 지번이 가려져 있어 건물 위치를 알 수 없다 → 법정동 중심점에 A, B, … 로 표시
  (표에 '법정동 중심' 으로 적음).
- 지도: 브이월드 배경지도(대상지 중심, 줌 MAP_ZOOM)에 웹 메르카토르 좌표로 표시. 지도를 못 받으면 흰 바탕 격자 위에 그린다.
- 지도에는 글자 대신 번호만 찍는다(서버에 한글 글꼴이 없을 수 있음). 이름·주소는 표에.
"""
from __future__ import annotations

import io
import math

from ..facts import Fact, Source
from . import apis, apis_ext, leasing
from .http import CollectError

RADIUS_KM = 2.0
LEASE_MAX = 8
SALE_MAX = 5
GEO_MAX = 20            # 지오코딩 호출 상한(서버 시간 제한)
MAP_ZOOM = 15
SIZE = (1024, 640)


def haversine_km(lon1, lat1, lon2, lat2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def to_pixel(lon, lat, clon, clat, zoom=MAP_ZOOM, size=SIZE) -> tuple[float, float]:
    """웹 메르카토르(256px 타일) — 중심 좌표 기준 그림 위 픽셀."""
    scale = 256 * 2 ** zoom

    def wx(lo):
        return (lo + 180) / 360 * scale

    def wy(la):
        s = math.sin(math.radians(la))
        return (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * scale
    return size[0] / 2 + wx(lon) - wx(clon), size[1] / 2 + wy(lat) - wy(clat)


def site_gu(deal) -> str | None:
    for p in ("site.road_address", "site.jibun_address", "site.address_input"):
        v = str(deal.val(p) or "")
        for g in leasing.SEOUL_GU:
            if g in v:
                return g
    return None


def geocode(c, address: str):
    """카카오 → 브이월드(지번, 도로명) 순. (lon, lat, Source) 또는 None."""
    try:
        a, src = apis_ext.kakao_address(c, address)
        if a.get("lon") is not None:
            return a["lon"], a["lat"], src
    except CollectError:
        pass
    for typ in ("parcel", "road"):
        try:
            g, src = _vw(c, address, typ)
            return g["lon"], g["lat"], src
        except CollectError:
            continue
    return None


def _vw(c, address, typ):
    if typ == "parcel":
        return apis.vworld_geocode(c, address, "parcel")
    from .http import ApiError, key
    data, ts = c.get(apis.VW_ADDR_URL, {"service": "address", "request": "getcoord", "version": "2.0",
                                        "crs": "epsg:4326", "address": address, "refine": "true",
                                        "simple": "false", "format": "json", "type": "road",
                                        "key": key("VWORLD_KEY")})
    r = data.get("response", {})
    if r.get("status") != "OK":
        raise ApiError(f"지오코딩: {r.get('status')}")
    pt = r["result"]["point"]
    src = Source(id="API_VWORLD_GEO", title="브이월드 지오코딩 API", publisher="국토교통부 공간정보",
                 url=apis.VW_ADDR_URL, retrieved_at=ts, as_of=ts[:10], method="api")
    return {"lon": float(pt["x"]), "lat": float(pt["y"])}, src


def lease_candidates(gu: str) -> list[dict]:
    zone = leasing.ZONE_OF_GU.get(gu)
    rows = [r for r in leasing.load() if r.get("address") and (r.get("gu") == gu or (zone and r.get("zone") == zone))]
    rows.sort(key=lambda r: (r.get("gu") != gu, -r["floors_listed"]))
    return rows[:GEO_MAX]


def _full(addr: str, gu: str) -> str:
    a = addr.strip()
    return a if a.startswith(("서울", "경기", "인천")) or not any(g in a for g in leasing.SEOUL_GU) else "서울특별시 " + a


def draw(png: bytes | None, site, lease, sale, size=SIZE) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    if png:
        img = Image.open(io.BytesIO(png)).convert("RGB").resize(size)
    else:
        img = Image.new("RGB", size, (250, 250, 248))
        d0 = ImageDraw.Draw(img)
        for x in range(0, size[0], 64):
            d0.line([(x, 0), (x, size[1])], fill=(230, 230, 230))
        for y in range(0, size[1], 64):
            d0.line([(0, y), (size[0], y)], fill=(230, 230, 230))
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=18)
    except TypeError:
        font = ImageFont.load_default()
    clon, clat = site

    def label(x, y, text, fill, shape):
        r = 14
        box = [x - r, y - r, x + r, y + r]
        (d.ellipse if shape == "circle" else d.rectangle)(box, fill=fill, outline=(255, 255, 255), width=3)
        tw = d.textlength(text, font=font)
        d.text((x - tw / 2, y - 10), text, fill=(255, 255, 255), font=font)
    for (lon, lat), text in sale:
        x, y = to_pixel(lon, lat, clon, clat, size=size)
        if 0 <= x <= size[0] and 0 <= y <= size[1]:
            label(x, y, text, (214, 120, 30), "square")
    for (lon, lat), text in lease:
        x, y = to_pixel(lon, lat, clon, clat, size=size)
        if 0 <= x <= size[0] and 0 <= y <= size[1]:
            label(x, y, text, (30, 90, 170), "circle")
    x, y = size[0] / 2, size[1] / 2                     # 대상지: 빨간 이중 원
    d.ellipse([x - 20, y - 20, x + 20, y + 20], outline=(200, 30, 30), width=5)
    d.ellipse([x - 7, y - 7, x + 7, y + 7], fill=(200, 30, 30))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def collect(deal, c, status, log=None):
    lon, lat = deal.val("site.lon"), deal.val("site.lat")
    if lon is None or lat is None:
        status["comps_map"] = "좌표 없음"
        return
    gu = site_gu(deal)
    lease_rows, lease_pts = [], []
    if gu:
        lsrc = leasing.SOURCE
        lsid = leasing.source_id(lsrc)
        found = []
        for r in lease_candidates(gu):
            g = geocode(c, _full(r["address"], gu))
            if not g:
                continue
            dist = haversine_km(lon, lat, g[0], g[1])
            if dist <= RADIUS_KM:
                found.append((dist, r, g))
        found.sort(key=lambda t: t[0])
        if found:
            deal.add_source(Source(id=lsid, title=lsrc["title"], publisher=lsrc["publisher"], as_of=lsrc["as_of"],
                                   method="document"))
        for i, (dist, r, g) in enumerate(found[:LEASE_MAX]):
            deal.add_source(g[2])
            n = str(i + 1)
            lease_pts.append(((g[0], g[1]), n))
            deal.meta.setdefault("lease_comp_points", {})[r["address"]] = [g[0], g[1]]   # 사례 항공사진용
            won = lambda k, u="만원/평": Fact(round(r[k] / 1e4, 2), u, lsid, lsrc["as_of"], "document") if r[k] else Fact.blank(u)
            lease_rows.append({"no": n, "address": r["address"],
                               "dist": Fact.model(round(dist, 2), "km", ["site.lon", "site.lat"], "대상지와 직선거리(지오코딩 좌표)"),
                               "deposit": won("deposit_won_py"), "rent": won("rent_won_py"), "mgmt": won("mgmt_won_py")})
    sale_rows, sale_pts = [], []
    rows = (deal.table("sale_comps") or {}).get("rows") or []
    dongs = {}
    for r in rows:
        dn = r.get("dong")
        dn = dn.value if isinstance(dn, Fact) else dn
        if dn:
            dongs[str(dn)] = dongs.get(str(dn), 0) + 1
    for j, (dn, cnt) in enumerate(sorted(dongs.items(), key=lambda t: -t[1])[:SALE_MAX]):
        g = geocode(c, f"서울특별시 {gu} {dn}" if gu else dn)
        if not g:
            continue
        deal.add_source(g[2])
        t = chr(ord("A") + len(sale_rows))
        sale_pts.append(((g[0], g[1]), t))
        sale_rows.append({"no": t, "dong": f"{dn} (법정동 중심)",
                          "count": Fact.model(cnt, "건", ["tables.sale_comps"]),
                          "dist": Fact.model(round(haversine_km(lon, lat, g[0], g[1]), 2), "km", ["site.lon", "site.lat"],
                                             "대상지와 법정동 중심점 직선거리")})
    if not lease_rows and not sale_rows:
        status["comps_map"] = "표시할 사례 없음"
        return
    png, msrc = None, None
    from . import osm_map
    base = osm_map.base_png(deal, lon, lat, MAP_ZOOM, SIZE)                  # OSM 판넬 바탕이 있으면 그것을
    if base:
        png, msrc = base
        status["comps_map_base"] = "ok(OSM)"
    else:
        try:
            png, msrc = apis.vworld_map(c, lon, lat, zoom=MAP_ZOOM, size=SIZE)
        except CollectError as e:
            status["comps_map_base"] = str(e)
    img = draw(png, (lon, lat), lease_pts, sale_pts)
    if deal.path:
        p = deal.path.parent / "assets" / "comps_map.png"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(img)
        if msrc:
            deal.add_source(msrc)
        deal.set("images.comps_map", Fact("assets/comps_map.png", None, msrc.id, msrc.as_of, "api",
                                          note="배경지도 위에 사례 번호 표시") if msrc else
                 Fact.model("assets/comps_map.png", None, ["site.lon", "site.lat"], "배경지도 없이 상대 위치만"))
    if not lease_rows:
        lease_rows = [{"no": "-", "address": "반경 안 임대안내문 건물 없음", "dist": Fact.blank("km"),
                       "deposit": Fact.blank("만원/평"), "rent": Fact.blank("만원/평"), "mgmt": Fact.blank("만원/평")}]
    if not sale_rows:
        sale_rows = [{"no": "-", "dong": "건물 한 동 전체 매매 사례 없음(같은 구 상업업무용 실거래)", "count": Fact.blank("건"), "dist": Fact.blank("km")}]
    deal.set_table("lease_comps_map", "임대 사례(지도 번호)", [
        {"key": "no", "label": "번호", "w": 0.4}, {"key": "address", "label": "주소", "w": 2.4},
        {"key": "dist", "label": "거리(km)", "fmt": ".2f"}, {"key": "deposit", "label": "보증금(만원/평)", "fmt": ",.1f"},
        {"key": "rent", "label": "임대료(만원/평)", "fmt": ",.2f"}, {"key": "mgmt", "label": "관리비(만원/평)", "fmt": ",.2f"}],
        lease_rows)
    deal.set_table("sale_comps_map", "매매 사례(지도 기호, 법정동 중심)", [
        {"key": "no", "label": "기호", "w": 0.4}, {"key": "dong", "label": "법정동", "w": 2.0},
        {"key": "count", "label": "거래 건수", "fmt": ",d"}, {"key": "dist", "label": "거리(km)", "fmt": ".2f"}],
        sale_rows)
    deal.set("market.map_lease_count", Fact.model(len(lease_pts), "건", ["tables.lease_comps_map"]))
    deal.set("market.map_sale_dongs", Fact.model(len(sale_pts), "곳", ["tables.sale_comps_map"]))
    status["comps_map"] = f"ok(임대 {len(lease_pts)}·매매 {len(sale_pts)})"
