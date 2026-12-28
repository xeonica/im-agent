"""토지가 추정에 쓸 실거래와 지가변동률을 모은다(계산은 estimate/land_value.py).

토지 매매만으로는 산업단지·준공업지역 사례가 거의 없어 공장·창고 매매도 받는다. 최근 달부터 거꾸로 받다가
같은 동·같은 용도지역 사례가 ENOUGH 건 모이면 멈춘다. 다른 용도지역 거래로 채우지 않는다.
"""
from __future__ import annotations

import time

from ..estimate import land_value
from . import apis
from .http import CollectError, key
from .land_appraisal import REB_LAND_CHANGE, REB_URL, _num

ENOUGH = 8              # 분석 기본값(공개 출처 없음)
MAX_MONTHS = 60         # 분석 기본값(공개 출처 없음) — 5년보다 오래된 거래는 지가변동률로 고쳐도 비교하기 어려움


def gather(c, site: dict, months: int = MAX_MONTHS, budget_s: float = 60, clock=time.monotonic) -> tuple[list[dict], list[str]]:
    """site: {lawd(시군구 5자리), dong, zone, jimok}. 반환 (거래 목록, 못 받은 이유)."""
    from .orchestrator import months_back
    start, trades, notes, kinds = clock(), [], [], {"land_trade": "land", "indu_trade": "factory"}
    for n, ymd in enumerate(months_back(months), 1):
        for kind, name in list(kinds.items()):
            try:
                items, _ = apis.rtms(c, kind, site["lawd"], ymd)
            except CollectError as e:
                notes.append(f"{apis.RTMS[kind][1]} 실거래를 {ymd} 부터 받지 못함: {str(e)[:100]}")
                del kinds[kind]
                continue
            trades += [{**i, "kind": name} for i in items]
        near = [r for r in land_value.screen(site, trades)[0] if r["dong"] == site.get("dong")]
        if not kinds or (n >= 12 and len(near) >= ENOUGH):
            break
        if clock() - start > budget_s:
            notes.append(f"시간 한도로 최근 {n}개월만 조회함")
            break
    return trades, notes


def change_index(c, sido: str, sigungu: str, first: str, last: str) -> dict:
    """시군구 월별 지가변동률(%) {'YYYYMM': 값}. 전국 표라 쪽을 넘겨 가며 끝까지 받는다."""
    out, page, parts = {}, 1, sigungu.split()          # '성남시 분당구'처럼 두 단계인 곳은 둘 다 맞아야 함
    while page <= 60:
        data, _ = c.get(REB_URL, {"KEY": key("REB_KEY"), "Type": "json", "STATBL_ID": REB_LAND_CHANGE, "DTACYCLE_CD": "MM", "ITM_ID": "100001",
                                  "START_WRTTIME": first, "END_WRTTIME": last, "pIndex": page, "pSize": 1000})
        rows = [r for b in (data or {}).get("SttsApiTblData") or [] for r in b.get("row") or []]
        for r in rows:
            name, v, t = str(r.get("CLS_FULLNM") or r.get("CLS_NM") or ""), _num(r.get("DTA_VAL")), str(r.get("WRTTIME_IDTFR_ID") or "")
            if parts and all(p in name for p in parts) and sido[:2] in name and v is not None and t:
                if t not in out or len(name) < len(out[t][0]):          # 시 전체와 그 아래 구가 함께 오면 가장 넓은(이름이 짧은) 쪽
                    out[t] = (name, v)
        if len(rows) < 1000:
            break
        page += 1
    return {t: v for t, (_, v) in out.items()}
