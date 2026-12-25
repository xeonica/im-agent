"""공급 예정(파이프라인) — 대상지 법정동의 건축인허가 중 같은 용도로 허가는 났고 사용승인 전인 건물.

출처: 건축HUB 건축인허가 기본개요(국토교통부). 한 법정동 안에서 최근 LOOKBACK_YEARS 년 허가분만 본다.
흡수(순흡수 면적)는 공개 API 가 없어 빈칸으로 두고 리서치사 분기 보고서 확인을 검토 메모로 남긴다.
"""
from __future__ import annotations

import datetime as dt

from ..facts import Fact
from . import apis
from .http import CollectError

LOOKBACK_YEARS = 6        # 허가 후 착공·공사 기간을 넉넉히 덮는 조회 창(분석 기본값, 공개 출처 없음)
MAX_PAGES = 5
USE_FOR_SECTOR = {"dev_residential": ["공동주택"], "dev_residential_simple": ["공동주택"], "op_datacenter": ["방송통신", "데이터"],
                  "dev_datacenter": ["방송통신", "데이터"]}


def keywords(deal) -> list[str]:
    from .. import sectors
    sec = deal.meta.get("sector") or ""
    if sec in USE_FOR_SECTOR:
        return USE_FOR_SECTOR[sec]
    try:
        return list(sectors.get(sec).comps.get("use_keywords") or [])
    except SystemExit:
        return []


def fetch_dong(c, pnu: str, max_pages: int = MAX_PAGES):
    """법정동 전체 인허가(번지 없이). 반환: (rows, src, 끝까지 읽었는지)."""
    rows, src, done = [], None, False
    for page in range(1, max_pages + 1):
        part, src, total = apis.building_permits_dong(c, pnu[:5], pnu[5:10], page)
        rows += part
        if page * 100 >= total or not part:
            done = True
            break
    return rows, src, done


def build(deal, c, pnu: str | None, status: dict, today: dt.date | None = None):
    kws = keywords(deal)
    if not pnu or not kws:
        return None
    try:
        rows, src, done = fetch_dong(c, pnu)
    except CollectError as e:
        status["pipeline"] = str(e)
        return None
    today = today or dt.date.today()
    since = f"{today.year - LOOKBACK_YEARS}-{today.month:02d}-01"
    own = pnu[11:19]
    pipe = [r for r in rows if any(k in (r.get("use") or "") for k in kws) and r.get("permit") and r["permit"] >= since
            and not r.get("approved") and (r["pnu"][11:19] != own)]
    pipe.sort(key=lambda r: -(r.get("tot_area") or 0))
    deal.add_source(src)
    f = lambda v, u=None: Fact(v, u, src.id, src.as_of, "api") if v not in (None, "") else Fact.blank(u, "기재 없음")  # noqa: E731
    out = [{"jibun": r["pnu"][11:15].lstrip("0") + ("-" + r["pnu"][15:].lstrip("0") if r["pnu"][15:].strip("0") else ""),
            "name": r.get("name") or "-", "use": r.get("use") or "-", "tot_area": f(r.get("tot_area"), "㎡"),
            "permit": r["permit"], "start": r.get("start") or (r.get("start_sched") and f"{r['start_sched']}(예정)") or "-",
            "stage": "공사 중" if r.get("start") else "착공 전"} for r in pipe[:15]]
    dong = deal.val("site.dong") or "대상지 법정동"
    deal.set_table("supply_pipeline", "공급 예정(같은 법정동, 허가 후 사용승인 전)", [
        {"key": "jibun", "label": "지번"}, {"key": "name", "label": "건물명", "w": 2}, {"key": "use", "label": "주용도"},
        {"key": "tot_area", "label": "연면적(㎡)", "fmt": ",.0f"}, {"key": "permit", "label": "허가일"},
        {"key": "start", "label": "착공일"}, {"key": "stage", "label": "단계"}], out, source_id=src.id, unit="㎡",
        note=(f"건축HUB 인허가 개요에서 주용도 '{'·'.join(kws)}', 최근 {LOOKBACK_YEARS}년 허가, 사용승인 전 건(대상지 제외). "
              + ("" if done else f"법정동 인허가가 많아 앞 {MAX_PAGES * 100}건만 확인. ") + "철회·장기 미착공 건이 섞일 수 있음"))
    gfa = sum(r.get("tot_area") or 0 for r in pipe)
    deal.set("market.pipeline_count", Fact.model(len(pipe), "건", ["tables.supply_pipeline"], f"{dong} 같은 용도 공급 예정"))
    deal.set("market.pipeline_gfa_m2", Fact.model(round(gfa, 0), "㎡", ["tables.supply_pipeline"], "공급 예정 연면적 합"))
    deal.set("market.pipeline_under_construction", Fact.model(sum(1 for r in pipe if r.get("start")), "건",
                                                              ["tables.supply_pipeline"], "착공한 건"))
    if deal.get("market.net_absorption_m2").is_blank:
        deal.set("market.net_absorption_m2", Fact.blank("㎡", "순흡수 면적: 공개 API 없음 — 리서치사 분기 보고서의 권역 순흡수로 채우면 흡수 기간 계산"))
    status["pipeline"] = f"ok({len(pipe)}건)"
    return pipe
