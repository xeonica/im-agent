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
