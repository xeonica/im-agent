"""대상 필지와 북쪽 이웃의 윤곽(브이월드 연속지적도) — 규모검토(estimate/scale_review.py)의 일조 사선 계산용.

대상 필지 윤곽을 모두 찾았을 때만 deal.meta["site_shape"] 에 남긴다. 못 찾으면 규모검토는 정사각형 대지로 참고 계산만 한다.
"""
from __future__ import annotations

import math

from .zone_parcels import PUBLIC_JIMOK, _box, parcels_in, ring_area_m2

MARGIN_M = 60          # 분석 기본값(공개 출처 없음) — 대상지 밖으로 더 읽는 거리(북쪽 도로 폭 확인용)
AREA_TOL = 0.10        # 분석 기본값(공개 출처 없음) — 지적도 윤곽 면적과 토지대장 면적의 허용 차이


def collect(deal, c, pnus: list[str], lon: float, lat: float, status: dict):
    deal.meta.pop("site_shape", None)
    area = deal.val("site.parcels_area_m2")
    half = math.sqrt(area or 0) * 1.5 + MARGIN_M
    parcels, src = parcels_in(c, _box(lon, lat, half), by_center=False)
    mine = [q for q in parcels if q["pnu"] in set(pnus)]
    if len(mine) < len(set(pnus)):
        status["site_shape"] = f"대상 필지 {len(set(pnus))}개 중 {len(mine)}개만 지적도에서 찾음"
        return
    ring_area = sum(ring_area_m2(q["ring"]) for q in mine)
    if area and abs(ring_area / area - 1) > AREA_TOL:
        status["site_shape"] = f"지적도 윤곽 {ring_area:,.0f}㎡가 토지대장 면적 {area:,.0f}㎡와 {AREA_TOL:.0%} 넘게 달라 쓰지 않음"
        return
    deal.add_source(src)
    deal.meta["site_shape"] = {
        "source_id": src.id, "area_m2": round(ring_area, 1), "rings": [q["ring"] for q in mine],
        "open": [{"jimok": q["jimok"], "ring": q["ring"]} for q in parcels
                 if q["jimok"] in PUBLIC_JIMOK and q["pnu"] not in set(pnus)]}
    status["site_shape"] = f"ok(필지 {len(mine)}개)"


# ---------------------------------------------------------------- 3차원 규모검토 화면(web/massing.html)용 좌표
def _simplify(pts, tol):
    """더글라스-포이커: 지적도의 잔 꼭짓점을 줄인다(tol m 이내)."""
    def dist(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = math.hypot(dx, dy)
        return abs(dx * (p[1] - a[1]) - dy * (p[0] - a[0])) / n if n else math.hypot(p[0] - a[0], p[1] - a[1])

    def go(s):
        if len(s) < 3:
            return s
        i, d = max(((i, dist(s[i], s[0], s[-1])) for i in range(1, len(s) - 1)), key=lambda t: t[1])
        return go(s[:i + 1])[:-1] + go(s[i:]) if d > tol else [s[0], s[-1]]
    far = max(range(len(pts)), key=lambda i: math.dist(pts[0], pts[i]))
    return go(pts[:far + 1])[:-1] + go(pts[far:] + [pts[0]])[:-1]


def _road_width(mid, n, roads, reach=60.0, step=0.5):
    """변의 가운데에서 바깥(n)으로 공공용지가 이어지는 폭. 0.5m 안에서 시작하지 않으면 0."""
    def inside(p):
        return any(sum((a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]
                       for a, b in zip(r, r[1:] + r[:1])) % 2 for r in roads)
    t = step
    while t < reach and inside((mid[0] + n[0] * t, mid[1] + n[1] * t)):
        t += step
    return round(t - step, 1)


def joined_outline(shape) -> dict:
    """필지가 여럿이면 필지마다 윤곽을 만든 뒤 화면과 같은 함수(massing_site.js mergeShape)로 합친다. 떨어져 있으면 ValueError."""
    if len(shape["rings"]) == 1:
        return local_outline(shape)
    from .. import massing_js
    one = [local_outline({**shape, "rings": [r]}) for r in shape["rings"]]
    try:
        got = massing_js.call("sitesMerge", {"shapes": one})
    except massing_js.MassingUnavailable as e:
        raise ValueError(str(e)) from e
    if not got.get("poly"):
        raise ValueError(got.get("why") or "필지 윤곽을 합치지 못했습니다")
    return {"poly": got["poly"], "edges": got["edges"], "lat": one[0]["lat"]}


def local_outline(shape, tol: float = 0.3) -> dict:
    """meta["site_shape"] → {"poly": [[x, y]…](m, x=동·y=북, 반시계), "edges": [{"road": 폭, "open": 지목}…]}. 필지가 여럿이면 ValueError."""
    if len(shape["rings"]) != 1:
        raise ValueError("필지가 여러 개라 윤곽을 하나로 합치지 못합니다. 대지 경계 DXF 를 올려 주세요")
    ring = [tuple(p[:2]) for p in shape["rings"][0]]
    if ring[0] == ring[-1]:
        ring = ring[:-1]
    lon0, lat0 = sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)
    kx, ky = 111320 * math.cos(math.radians(lat0)), 110540
    loc = lambda r: [((p[0] - lon0) * kx, (p[1] - lat0) * ky) for p in r]  # noqa: E731
    pts = _simplify(loc(ring), tol)
    pts = [p for p, q in zip(pts, pts[1:] + pts[:1]) if math.dist(p, q) > 0.01]      # 겹친 꼭짓점은 길이 0 인 변이 된다
    if len(pts) < 3:
        raise ValueError("지적도 윤곽이 닫힌 모양이 아닙니다. 대지 경계 DXF 를 올려 주세요")
    if sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1])) < 0:
        pts.reverse()
    opens = [(o["jimok"], loc(o["ring"])) for o in shape["open"]]
    edges = []
    for a, b in zip(pts, pts[1:] + pts[:1]):
        ln = math.dist(a, b)
        n, mid = ((b[1] - a[1]) / ln, -(b[0] - a[0]) / ln), ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        w = _road_width(mid, n, [r for _, r in opens])
        kind = next((j for j, r in opens if w and _road_width(mid, n, [r])), None)
        edges.append({"road": w, "open": kind})
    return {"poly": [[round(x, 2), round(y, 2)] for x, y in pts], "edges": edges, "lat": round(lat0, 4), "origin": [round(lon0, 7), round(lat0, 7)]}
