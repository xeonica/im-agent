"""주소 하나로 공개자료를 모아 딜 파일과 출처 장부를 채운다.

흐름: 주소 → (JUSO, 없으면 카카오) 법정동코드·지번·PNU → (VWorld, 없으면 카카오) 좌표 → 지도
      → (카카오) 주변 지하철역 → (SGIS) 행정동 인구·가구·사업체
      → (VWorld) 토지특성·토지이용계획 → (건축HUB) 기존 건축물 → (실거래가) 주변 거래
      → (고시문 PDF) 계획 지표 → (ECOS) 금리 → (DART) 시공사·시행사 재무
각 단계가 키 없음·연결 실패로 막히면 해당 값은 빈칸으로 두고 review 에 이유를 남긴 뒤 다음 단계로 간다.
"""
from __future__ import annotations

import json

import datetime as dt
import re
import statistics
import time
from pathlib import Path

from ..facts import Fact, Source
from . import apis, apis_ext, notice
from .http import Client, CollectError, MissingKey

M2_PER_PY = apis.M2_PER_PY

USER_SRC = Source(id="USER_INPUT", title="입력 가정(주소·가정값)", method="human")


def _note(deal, path, err: Exception | str, step: str):
    reason = f"{step}: {err}" if isinstance(err, str) else f"{step}: [{getattr(err, 'kind', '오류')}] {err}"
    deal.review.append({"path": path, "kind": "수집", "reason": reason})


def _blank(deal, path, unit=None, note=None):
    if deal.get(path).is_blank:
        deal.set(path, Fact.blank(unit=unit, note=note))


def _api(deal, path, value, src: Source, unit=None, note=None):
    if value is None or value == "":
        return _blank(deal, path, unit, note or f"{src.title} 응답에 값 없음")
    deal.add_source(src)
    deal.set(path, Fact(value=value, unit=unit, source_id=src.id, as_of=src.as_of, method="api", note=note))


def _building_titles(c, pn, status):
    """건축물대장 표제부(모델링7). 일시 장애는 apis 쪽에서 다시 부르고, 그래도 실패하면 최근 보관본을 쓴다."""
    from . import snapshot
    try:
        bl, src = apis.building_titles(c, pn)
    except CollectError as e:
        snap = None if isinstance(e, MissingKey) else snapshot.load("bld_title", pn)
        if not snap:
            raise
        day = snap.get("as_of") or (snap.get("retrieved_at") or "")[:10]
        status["building"] = f"보관본({day}) 사용: {e}"
        src = Source(id="API_BLD_TITLE_SNAPSHOT", title="건축HUB 건축물대장 표제부(보관본)", publisher="국토교통부",
                     url=apis.BLD_TITLE_URL, retrieved_at=snap.get("retrieved_at"), as_of=day, method="api",
                     note=f"건축HUB 응답 실패([{e.kind}])로 {day}에 받아 둔 보관본을 씀 — 최신 아님, 확인 필요")
        return snap["rows"], src
    if bl:
        snapshot.save("bld_title", pn, bl, src)
    return bl, src


def _permits_to_deal(deal, permits):
    """건축인허가 이력(구성2): 표 permits + 건수·가장 최근 허가일."""
    rows = []
    for p in sorted(permits, key=lambda r: r.get("permit") or "", reverse=True)[:20]:
        s = p["src"]
        f = lambda v, u=None: Fact(v, u, s.id, s.as_of, "api") if v not in (None, "") else Fact.blank(u, "인허가 개요에 기재 없음")
        rows.append({"jibun": p["pnu"][11:15].lstrip("0") + ("-" + p["pnu"][15:].lstrip("0") if p["pnu"][15:].strip("0") else ""),
                     "name": p["name"] or "-", "kind": p["kind"] or "-", "use": p["use"] or "-",
                     "tot_area": f(p["tot_area"], "㎡"), "permit": p["permit"] or "-",
                     "start": p["start"] or (p["start_sched"] and f"{p['start_sched']}(예정)") or "-",
                     "approved": p["approved"] or "-"})
    deal.set_table("permits", "건축인허가 이력(건축HUB)", [
        {"key": "jibun", "label": "지번"}, {"key": "name", "label": "건물명", "w": 2}, {"key": "kind", "label": "구분"},
        {"key": "use", "label": "주용도"}, {"key": "tot_area", "label": "연면적(㎡)", "fmt": ",.0f"},
        {"key": "permit", "label": "허가일"}, {"key": "start", "label": "착공일"}, {"key": "approved", "label": "사용승인"}],
        rows, unit="㎡")
    if rows:
        s = permits[0]["src"]
        deal.set("permit.count", Fact(len(permits), "건", s.id, s.as_of, "api"))
        latest = max((p["permit"] for p in permits if p.get("permit")), default="")
        deal.set("permit.latest_date", Fact(latest, None, s.id, s.as_of, "api") if latest
                 else Fact.blank(None, "허가일 기재 없음"))
        live = [p for p in permits if p.get("permit") and not p.get("approved")]
        deal.set("permit.open_count", Fact.model(len(live), "건", ["tables.permits"],
                                                 "허가는 났고 사용승인 전인 건(착공 전·공사 중)"))


def _osm_panel(deal, c, lon, lat, status) -> bool:
    """OpenStreetMap 판넬 지도(디자인 D1). 받아지면 위치도를 바꾸고, 안 되면 브이월드 배경지도를 그대로 둔다."""
    from . import osm_map
    try:
        data, src = osm_map.fetch(c, lon, lat)
        if not deal.path:
            raise ValueError("딜 폴더 없음")
        st = osm_map.stations(data, lon, lat)
        png = osm_map.render(data, lon, lat)
    except Exception as e:  # noqa: BLE001 — 접속 차단·시간 초과·형식 오류 모두 대체 지도로
        status["map_panel"] = f"브이월드 대체({type(e).__name__}: {str(e)[:80]})"
        if not deal.get("images.location_map").is_blank:
            f = deal.get("images.location_map")
            deal.set("images.map_credit", Fact("배경지도: 브이월드(국토교통부)", None, f.source_id, f.as_of, "api"))
        return False
    a = deal.path.parent / "assets"
    a.mkdir(parents=True, exist_ok=True)
    (a / "osm.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (a / "location_panel.png").write_bytes(png)
    deal.add_source(src)
    deal.set("images.location_map", Fact("assets/location_panel.png", None, src.id, src.as_of, "api",
                                         note="OpenStreetMap 데이터를 판넬 지도로 다시 그림. 대상지 윤곽은 좌표가 든 건물 윤곽(근사)"))
    deal.set("images.map_credit", Fact(osm_map.CREDIT, None, src.id, src.as_of, "api"))
    rows = [{"no": str(i), "name": Fact(r["name"], None, src.id, src.as_of, "api"),
             "dist": Fact.model(round(r["dist_m"], -1), "m", ["site.lon", "site.lat"],
                                "대상지 좌표에서 역 좌표(OpenStreetMap)까지 직선거리")} for i, r in enumerate(st, start=1)]
    if rows:
        deal.set_table("osm_stations", "주변 역(지도 번호)", [
            {"key": "no", "label": "지도", "w": 0.4}, {"key": "name", "label": "역", "w": 2},
            {"key": "dist", "label": "직선거리(m)", "fmt": ",.0f"}], rows, source_id=src.id)
    status["map_panel"] = f"ok(OSM, 지물 {len(data.get('elements', []))}개)"
    return True


def months_back(n: int, today: dt.date | None = None) -> list[str]:
    d = (today or dt.date.today()).replace(day=1)
    out = []
    for _ in range(n):
        d = (d - dt.timedelta(days=1)).replace(day=1)
        out.append(d.strftime("%Y%m"))
    return out


def _dist_m(lon1, lat1, lon2, lat2) -> float:
    import math
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def collect(deal, address: str, client: Client | None = None, pnus: list[str] | None = None,
            notice_pdf: str | Path | None = None, notice_source: Source | None = None,
            rtms_kinds=("apt_trade",), rtms_months: int = 12, comps_filter: dict | None = None,
            land_comps: bool = False, extra_addresses: list[str] | None = None, shape: bool | None = None,
            site_only: bool = False, log=print) -> dict:
    """site_only: 필지(토지특성·토지이용계획·건축물대장·윤곽)와 가까운 역까지만. 지도·인구·실거래·금리·사진·뉴스 등 IM 용 자료는 받지 않는다."""
    c = client or Client(cache_dir=(deal.path.parent / "cache") if deal.path else None)
    status = {}
    deal.add_source(USER_SRC)
    deal.meta["address"] = address
    deal.set("site.address_input", Fact(value=address, source_id="USER_INPUT", method="human"))

    # 1) 주소 → PNU (JUSO → 카카오) ------------------------------------------
    j = apis.parse_jibun(address)
    pnu = None
    kakao = None
    try:
        info, src = apis.juso_lookup(c, address)
        status["juso"] = "ok"
    except CollectError as e:
        status["juso"] = str(e)
        info = None
        try:
            kakao, src = apis_ext.kakao_address(c, address)
            info = kakao
            status["kakao_addr"] = "ok"
        except CollectError as e2:
            status["kakao_addr"] = str(e2)
            if not isinstance(e, MissingKey):
                _note(deal, "site.pnu", e, "주소→지번코드(도로명주소 API)")
            _note(deal, "site.pnu", e2, "주소→지번코드(카카오)")
    if info:
        _api(deal, "site.road_address", info["road_address"], src)
        _api(deal, "site.jibun_address", info["jibun_address"], src)
        _api(deal, "site.legal_dong_code", info["adm_cd"], src)
        _api(deal, "site.pnu", info["pnu"], src)
        pnu = info["pnu"]
    else:
        for p in ("site.road_address", "site.jibun_address", "site.legal_dong_code", "site.pnu"):
            _blank(deal, p, note="KAKAO_REST_KEY 또는 JUSO_KEY 필요")
    pnus = list(pnus or ([pnu] if pnu else []))
    # 여러 필지(통합 개발): 추가 지번 주소를 PNU 로 바꿔 함께 수집
    bad = []
    for ad in extra_addresses or []:
        try:
            try:
                ex, _ = apis.juso_lookup(c, ad)
            except CollectError:
                ex, _ = apis_ext.kakao_address(c, ad)
            if ex and ex.get("pnu") and ex["pnu"] not in pnus:
                pnus.append(ex["pnu"])
        except CollectError as e:
            bad.append(f"{ad}({e})")
    if extra_addresses:
        status["extra_parcels"] = "ok" if not bad else "일부 실패: " + ", ".join(bad)
        if bad:
            _note(deal, "tables.parcels", "추가 필지 주소를 지번코드로 못 바꿈: " + ", ".join(bad), "필지")
    if pnus and not pnu:
        deal.set("site.pnu", Fact(value=pnus[0], source_id="USER_INPUT", method="human"))
    if j.get("dong"):
        deal.set("site.dong", Fact(value=j["dong"], source_id="USER_INPUT", method="human",
                                   note="입력 주소에서 읽음"))
    elif info and info.get("dong"):                     # 도로명 주소: 길 이름이 아니라 찾은 지번의 법정동
        _api(deal, "site.dong", info["dong"], src)

    # 2) 좌표·지도 (VWorld → 카카오 좌표) --------------------------------------
    lon = lat = None
    # 도로명 주소면 찾은 지번 주소로 좌표를 찾는다(지번 좌표가 필지 중심이라 가장 정확)
    geo_addr = address
    if j.get("road") and info and info.get("jibun_address"):
        geo_addr = info["jibun_address"]
    try:
        g, src = apis.vworld_geocode(c, geo_addr)
        lon, lat = g["lon"], g["lat"]
        status["geocode"] = "ok"
        k_lon, k_lat = (kakao or {}).get("lon"), (kakao or {}).get("lat")
        if k_lon is not None and k_lat is not None:
            gap = _dist_m(lon, lat, k_lon, k_lat)
            deal.meta["geocode_check"] = {"query": geo_addr, "vworld_vs_kakao_m": round(gap, 0)}
            if gap > 300:                               # 두 지오코더가 크게 다르면 주소 검색(카카오) 좌표를 씀
                deal.review.append({"path": "site.lon", "kind": "확인",
                                    "reason": f"브이월드 좌표가 카카오 주소 검색 좌표와 {gap:,.0f}m 달라 카카오 좌표를 씀"
                                              f"(입력 주소 '{address}') — 위치 확인 필요"})
                src = Source(id="API_KAKAO_ADDR", title="카카오 로컬 주소 검색 API", publisher="카카오",
                             url=apis_ext.KAKAO_ADDR_URL, method="api", as_of=dt.date.today().isoformat())
                lon, lat = k_lon, k_lat
                status["geocode"] = "ok(카카오, 브이월드와 차이)"
    except CollectError as e:
        status["geocode"] = str(e)
        if kakao is None and "kakao_addr" not in status:
            try:
                kakao, _ = apis_ext.kakao_address(c, address)
            except CollectError:
                kakao = None
        if kakao and kakao.get("lon") is not None:
            src = Source(id="API_KAKAO_ADDR", title="카카오 로컬 주소 검색 API", publisher="카카오",
                         url=apis_ext.KAKAO_ADDR_URL, method="api",
                         as_of=dt.date.today().isoformat())
            lon, lat = kakao["lon"], kakao["lat"]
            status["geocode"] = "ok(카카오)"
        else:
            _note(deal, "site.lon", e, "좌표")
    if lon is not None:
        _api(deal, "site.lon", lon, src)
        _api(deal, "site.lat", lat, src)
    if lon is not None and not site_only:
        try:
            png, msrc = apis.vworld_map(c, lon, lat)
            if deal.path:
                p = deal.path.parent / "assets" / "location_map.png"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(png)
                _api(deal, "images.location_map", "assets/location_map.png", msrc)
            status["map"] = "ok"
        except CollectError as e:
            status["map"] = str(e)
            _note(deal, "images.location_map", e, "위치도")
        _osm_panel(deal, c, lon, lat, status)
    elif lon is None:
        _blank(deal, "site.lon"), _blank(deal, "site.lat")
    _blank(deal, "images.location_map", note="VWORLD_KEY 로 위치도 자동 생성, 또는 사람이 이미지 지정")
    if not pnus and lon is not None:     # 주소 검색에 없는 지번(합필·지번 변경): 좌표가 놓인 지적도 필지로 대신
        try:
            from .zone_parcels import parcel_at
            pq, psrc = parcel_at(c, lon, lat)
            if pq:
                nt = (f"입력 지번이 주소 검색에 없어 좌표가 놓인 연속지적도 필지({pq['jibun'] or pq['pnu']})로 대신 — "
                      "합필·지번 변경 여부와 대상 필지가 맞는지 확인 필요")
                _api(deal, "site.pnu", pq["pnu"], psrc, note=nt)
                _api(deal, "site.legal_dong_code", pq["pnu"][:10], psrc, note=nt)
                if pq.get("addr"):
                    _api(deal, "site.jibun_address", pq["addr"], psrc, note=nt)
                pnu, pnus = pq["pnu"], [pq["pnu"]]
                status["parcel_at"] = "ok"
                _note(deal, "site.pnu", nt, "주소→지번코드(좌표 대체)")
            else:
                status["parcel_at"] = "좌표 위치에 지적도 필지 없음"
        except CollectError as e:
            status["parcel_at"] = str(e)

    # 2-1) 주변 지하철역·배후 인구 ---------------------------------------------
    if lon is not None:
        _collect_access(deal, c, lon, lat, status)
    if lon is not None and not site_only:
        _collect_area_stats(deal, c, lon, lat, status)

    # 3) 필지별 토지특성·토지이용계획·건축물 ---------------------------------
    parcels, uses, blds, green, permits = [], [], [], [], []
    for pn in pnus:
        row = {"pnu": pn}
        try:
            lc, src = apis.with_retry(apis.land_characteristics, c, pn)   # 브이월드 5xx 는 다시 부름
            deal.add_source(src)
            row.update(jibun=lc["jibun"] or pn[11:], area=Fact(lc["area_m2"], "㎡", src.id, src.as_of, "api") if lc["area_m2"] is not None else Fact.blank("㎡"),
                       category=Fact(lc["land_category"], None, src.id, src.as_of, "api") if lc["land_category"] else Fact.blank(),
                       zoning=Fact(lc["zoning"], None, src.id, src.as_of, "api") if lc["zoning"] else Fact.blank(),
                       land_use=Fact(lc["land_use"], None, src.id, src.as_of, "api") if lc["land_use"] else Fact.blank(),
                       price=Fact(lc["official_price"], "원/㎡", src.id, src.as_of, "api") if lc["official_price"] is not None else Fact.blank("원/㎡"))
            status.setdefault("land", "ok")
        except CollectError as e:
            status["land"] = str(e)
            _note(deal, f"tables.parcels[{pn}]", e, "토지특성")
            row.update(jibun=pn[11:15].lstrip("0") + ("-" + pn[15:].lstrip("0") if pn[15:].strip("0") else ""),
                       area=Fact.blank("㎡", "VWORLD_KEY 필요"), category=Fact.blank(), zoning=Fact.blank(),
                       land_use=Fact.blank(), price=Fact.blank("원/㎡"))
        parcels.append(row)
        try:
            lu, src = apis.with_retry(apis.land_use_plan, c, pn)
            deal.add_source(src)
            for u in lu:
                uses.append({"pnu": pn[-8:], "name": Fact(u["name"], None, src.id, src.as_of, "api"),
                             "relation": u["relation"] or ""})
            status.setdefault("landuse", "ok")
        except CollectError as e:
            status["landuse"] = str(e)
            _note(deal, "tables.land_use_plan", e, "토지이용계획")
        try:
            bl, src = _building_titles(c, pn, status)
            deal.add_source(src)
            for b in bl:
                blds.append({"name": (b["name"] or "-") + (" (본번 대장)" if b.get("main_lot") else ""), "use": b["use"] or "",
                             "tot_area": Fact(b["tot_area"], "㎡", src.id, src.as_of, "api") if b["tot_area"] is not None else Fact.blank("㎡"),
                             "far_area": (Fact(b["far_area"], "㎡", src.id, src.as_of, "api") if b.get("far_area")
                                          else Fact.blank("㎡", "대장에 기재 없음")),
                             "floors": Fact(f"{b['floors_above'] or '-'}/B{b['floors_below'] or 0}", None, src.id, src.as_of, "api"),
                             "approved": b["approved"] or "", "etc_use": b.get("etc_use") or ""})
                certs = {k: b.get(k) for k in GREEN_KEYS}
                if any(v is not None for v in certs.values()):
                    green.append({"name": b["name"] or "-", **{k: (Fact(v, GREEN_UNITS.get(k), src.id, src.as_of, "api") if v is not None
                                                                  else Fact.blank(GREEN_UNITS.get(k), "대장에 기재 없음"))
                                                              for k, v in certs.items()}})
            status.setdefault("building", "ok")
        except CollectError as e:
            status["building"] = str(e)
            _note(deal, "tables.existing_buildings", e, "건축물대장")
        if site_only:
            continue
        try:
            pm, psrc = apis.building_permits(c, pn)
            if pm:
                deal.add_source(psrc)
                for r in pm:
                    r["src"] = psrc
                permits.extend(pm)
            status.setdefault("permits", "ok" if pm else "인허가 이력 없음")
        except CollectError as e:
            status["permits"] = str(e)
    deal.set_table("parcels", "대상 필지", [
        {"key": "jibun", "label": "지번"}, {"key": "area", "label": "면적(㎡)", "fmt": ",.1f"},
        {"key": "category", "label": "지목"}, {"key": "zoning", "label": "용도지역"},
        {"key": "land_use", "label": "이용상황"}, {"key": "price", "label": "공시지가(원/㎡)"}],
        parcels, unit="㎡, 원/㎡")
    if not parcels:
        _note(deal, "tables.parcels", "필지 목록 없음 — JUSO_KEY 로 대표 필지를 찾거나 --pnu/필지 CSV 를 넣어야 함", "필지")
    areas = [r["area"].value for r in parcels if isinstance(r.get("area"), Fact) and r["area"].value is not None]
    if parcels and len(areas) == len(parcels):
        deal.set("site.parcels_area_m2", Fact.model(round(sum(areas), 2), "㎡",
                 [f"tables.parcels[{i}].area" for i in range(len(parcels))], "필지 면적 합"))
    else:
        _blank(deal, "site.parcels_area_m2", "㎡", "필지 면적 일부 빈칸")
    deal.set_table("land_use_plan", "토지이용계획(용도지역·지구)", [
        {"key": "pnu", "label": "필지"}, {"key": "name", "label": "지역·지구", "w": 3},
        {"key": "relation", "label": "저촉"}], uses)
    if (land_comps if shape is None else shape) and pnus and lon is not None:       # 개발: 규모검토(일조 사선)용 필지 윤곽
        try:
            from . import site_shape
            site_shape.collect(deal, c, pnus, lon, lat, status)
        except Exception as e:  # noqa: BLE001 — 부가 자료, 없으면 정사각형 대지로 참고 계산
            status["site_shape"] = str(e)
    _green_to_deal(deal, green, blds)
    _permits_to_deal(deal, permits)
    if not site_only:
        from . import pipeline
        pipeline.build(deal, c, pnus[0] if pnus else None, status)
    deal.set_table("existing_buildings", "기존 건축물(건축물대장)", [
        {"key": "name", "label": "건물"}, {"key": "use", "label": "주용도"},
        {"key": "tot_area", "label": "연면적(㎡)", "fmt": ",.1f"},
        {"key": "far_area", "label": "용적률산정 연면적(㎡)", "fmt": ",.1f"}, {"key": "floors", "label": "층수"},
        {"key": "approved", "label": "사용승인"}], blds)
    if site_only:
        flag_failures(deal, status)
        return status
    if deal.meta.get("sector") == "op_mixed":          # 복합건물: 층별 용도로 용도별 면적
        from . import floors
        floors.collect(deal, c, pnus, status)
        if "retail" in ((deal.meta.get("floor_uses") or {}).get("segments") or []):
            from . import reb_retail      # 근생·판매 부분: 한국부동산원 상업용부동산 임대동향(리서치사 공개 자료 없음)
            try:
                reb_retail.collect(deal, c, status)
            except Exception as e:      # noqa: BLE001 — 통계 수집 실패는 빈칸 사유로 남기고 계속
                status["reb_retail"] = f"실패: {type(e).__name__}: {str(e)[:160]}"

    # 4) 실거래 비교사례 ---------------------------------------------------------
    lawd = (deal.val("site.legal_dong_code") or (pnus[0] if pnus else "") or "")[:5]
    comps = []
    if lawd:
        for kind in rtms_kinds:
            for ymd in months_back(rtms_months):
                try:
                    items, src = apis.rtms(c, kind, lawd, ymd)
                    deal.add_source(src)
                    for it in items:
                        it["src"] = src
                        comps.append(it)
                    status.setdefault("rtms", "ok")
                except CollectError as e:
                    status["rtms"] = str(e)
                    _note(deal, "tables.comps", e, f"실거래가 {kind} {ymd}")
                    break
    else:
        _note(deal, "tables.comps", "법정동코드 없음 — 주소 API(JUSO_KEY) 필요", "실거래가")
    rents = [c for c in comps if c["src"].id.endswith("_RENT")]       # 전월세(임대주택 섹터) — 매매 비교사례와 따로
    comps = [c for c in comps if not c["src"].id.endswith("_RENT")]
    _comps_to_deal(deal, comps, comps_filter or {})
    _sale_comps_to_deal(deal, comps)
    try:                                              # 소형 근생·상가주택: 비슷한 규모 동 전체 거래로 매입가 근거
        from . import small_bldg
        small_bldg.collect(deal, c, lawd, rtms_months, comps, status)
    except Exception as e:  # noqa: BLE001 — 부가 자료
        status["small_bldg"] = f"{type(e).__name__}: {e}"[:160]
    if "offi_trade" in rtms_kinds and comps:          # 오피스텔 개발: 호실 면적·호당 연면적(호실 수 추정 근거)
        try:
            from . import offi_units
            offi_units.collect(deal, c, comps, status, _building_titles)
        except Exception as e:  # noqa: BLE001 — 부가 자료
            status["offi_units"] = str(e)
            _note(deal, "market.offi_gross_per_unit_m2", str(e), "오피스텔 호당 연면적")
    if any(k.endswith("_rent") for k in rtms_kinds):
        _rent_comps_to_deal(deal, rents)
    if "apt_trade" in rtms_kinds and lawd:          # 청약홈 실제 분양가(참고값, 분양가 추정에는 아직 안 씀)
        try:
            from . import presale
            presale.collect(deal, c, status)
        except Exception as e:  # noqa: BLE001 — 부가 자료
            status["presale"] = str(e)
        try:                                        # 분양권전매 실거래(참고값)
            from . import presale
            presale.collect_resale(deal, c, lawd, status)
        except Exception as e:  # noqa: BLE001 — 부가 자료
            status["resale"] = str(e)

    # 4-1) 토지 매입 사례(개발) -----------------------------------------------------
    if land_comps:
        lands = []
        if lawd:
            zone, started = site_zoning(deal)[0], time.monotonic()
            for n, ymd in enumerate(months_back(max(rtms_months, LAND_MAX_MONTHS if zone else 0))):
                # 기본 기간 안에 같은 용도지역 거래가 모자라면 더 옛날로 넓힌다(다른 용도지역으로 채우지 않으려고)
                if n >= rtms_months and (sum(_land_usable(i) and _same_zone(i.get("land_use"), zone) for i in lands) >= LAND_NEAR_MIN
                                         or time.monotonic() - started > LAND_EXTRA_S):
                    break
                try:
                    items, src = apis.rtms(c, "land_trade", lawd, ymd)
                    deal.add_source(src)
                    for it in items:
                        it["src"] = src
                        lands.append(it)
                    status.setdefault("land_trade", "ok")
                except CollectError as e:
                    status["land_trade"] = str(e)
                    _note(deal, "tables.land_comps", e, f"토지 실거래 {ymd}")
                    break
        _land_comps_to_deal(deal, lands)

    # 5) 고시문 ------------------------------------------------------------------
    if notice_pdf:
        try:
            pages = notice.pdf_pages(notice_pdf)
            src = notice_source or Source(id="DOC_NOTICE", title=f"도시계획 고시문 {Path(notice_pdf).name}",
                                          method="document")
            notice.apply_to_deal(deal, notice.extract(pages), src)
            status["notice"] = "ok"
        except Exception as e:  # noqa: BLE001 — PDF 형식 문제는 다양
            status["notice"] = str(e)
            _note(deal, "planning", str(e), "고시문 읽기")
    # 6) 금리·참여사 재무 -------------------------------------------------------------
    collect_rates(deal, c, status)
    try:                                  # 공사비지수 자동 갱신(KOSIS 건설공사비지수, 템플릿 이후 달)
        from ..cost import costcalc
        new = costcalc.refresh_index(c)
        status["cost_index"] = f"ok(새 달 {', '.join(new)})" if new else "ok(템플릿 최신)"
    except Exception as e:  # noqa: BLE001 — 없으면 템플릿 지수로 계산
        status["cost_index"] = str(e)
    collect_parties(deal, c, status)
    collect_tenants(deal, c, status)
    try:                                  # 비교 사례 위치도(임대안내문 건물·매매 법정동)
        from . import comps_map
        comps_map.collect(deal, c, status)
    except Exception as e:  # noqa: BLE001 — 지도는 부가 자료, 실패해도 IM 은 만든다
        status["comps_map"] = str(e)
    try:                                  # 사진 비교 카드(대상지·사례 건물 웹 사진, 출처 표기)
        from . import photos
        photos.collect(deal, c, status)
    except Exception as e:  # noqa: BLE001 — 부가 자료
        status["photos"] = str(e)
    try:                                  # 주변 지구단위계획·정비구역, 대상지 교통 도시계획시설
        from . import nearby_plans
        nearby_plans.collect(deal, c, status)
    except Exception as e:  # noqa: BLE001 — 부가 자료
        status["nearby_plans"] = str(e)
    if land_comps:                        # 토지비 감정평가 방식 추정(공시지가기준법) — 실거래 기준과 나란히, 모델 입력은 안 바꿈
        try:
            from . import land_appraisal
            land_appraisal.apply(deal, c, status)
        except Exception as e:  # noqa: BLE001 — 비교용 부가 자료
            status["land_appraisal"] = f"{type(e).__name__}: {e}"[:160]
    try:                                  # 최근 뉴스(공개 기사 제목)
        from . import news
        news.collect(deal, c, status)
    except Exception as e:  # noqa: BLE001 — 부가 자료
        status["news"] = str(e)
    flag_failures(deal, status)
    if log:
        for k, v in status.items():
            ok = str(v).startswith("ok")
            log(f"  [{'OK' if ok else '빈칸'}] {k}: {v if not ok else ''}")
    return status


FAIL_RE = re.compile(r"실패|Error|오류|HTTP \d{3}|연결|시간 초과|[Tt]imeout|Exception")
FALLBACK_RE = re.compile(r"^보관본|대체\(")   # 불러오기는 실패했지만 대체 자료를 씀
NOT_FAIL_RE = re.compile(r"^환경변수 \S+ 가 없습니다|^\S+_KEY 없음|키 없음")   # 키 미설정은 설정 문제 — collect_status 에만
STEP_NAMES = {
    "juso": "도로명주소", "kakao_addr": "카카오 주소", "geocode": "좌표", "map": "위치도", "map_panel": "판넬 지도",
    "parcel_at": "지적도 필지", "land": "토지특성·공시지가", "landuse": "토지이용계획", "building": "건축물대장",
    "permits": "인허가", "pipeline": "주변 공급 예정", "rtms": "실거래", "presale": "분양 정보", "resale": "전매 정보",
    "land_trade": "토지 실거래", "notice": "정비계획 고시", "cost_index": "건설공사비지수", "comps_map": "사례 지도",
    "photos": "사례 사진", "nearby_plans": "주변 정비계획", "nearby_plans_map": "주변 정비계획 지도",
    "land_appraisal": "토지 감정평가 방식 추정", "news": "최근 뉴스", "stations": "역세권", "area_stats": "지역 통계",
    "rates": "금리", "dart_tenants": "임차인 재무", "zone_parcels": "정비구역 필지", "zone_flag_walk": "정비구역 필지",
    "site_shape": "필지 윤곽",
}


def failed(v) -> bool:
    """수집 결과 문구가 '자료 없음'이 아니라 '불러오기 실패'인지."""
    v = str(v)
    return not v.startswith("ok") and not NOT_FAIL_RE.search(v) and bool(FAIL_RE.search(v) or FALLBACK_RE.search(v))


def flag_failures(deal, status: dict):
    """끝내 실패한 수집 항목을 검토 메모(deal.review)에 남긴다. 같은 항목 메모가 이미 있으면 건너뜀."""
    have = {r.get("path") for r in deal.review}
    texts = " ".join(str(r.get("reason", "")) for r in deal.review)
    for k, v in status.items():
        path = f"collect.{k}"
        if not failed(v) or path in have or str(v) in texts:
            continue
        name = STEP_NAMES.get(k) or (f"DART {k[5:]}" if k.startswith("dart_") else k)
        if FALLBACK_RE.search(str(v)):
            why = f"{name} 원래 자료를 불러오지 못해 대체 자료를 씀({str(v)[:120]}) — 최신이 아니거나 모양이 다를 수 있음"
        else:
            why = (f"{name} 자료를 불러오지 못함({str(v)[:120]}) — 관련 장이 빈칸이거나 빠졌을 수 있음, "
                   "다시 실행하면 채워질 수 있음")
        deal.review.append({"path": path, "kind": "수집", "reason": why})


def _missing(e) -> bool:
    return isinstance(e, MissingKey)


def _collect_access(deal, c, lon, lat, status):
    try:
        st, src = apis_ext.kakao_nearby(c, lon, lat, "SW8", radius=1500, size=5)
    except CollectError as e:
        status["stations"] = str(e)
        if not _missing(e):
            _note(deal, "tables.nearby_stations", e, "주변 지하철역")
        return
    status["stations"] = "ok"
    deal.add_source(src)
    rows = [{"name": s["name"] or "", "distance": Fact(s["distance_m"], "m", src.id, src.as_of, "api")
             if s["distance_m"] is not None else Fact.blank("m"), "address": s["address"] or ""} for s in st]
    deal.set_table("nearby_stations", "반경 1.5km 지하철역(직선거리)", [
        {"key": "name", "label": "역"}, {"key": "distance", "label": "직선거리(m)", "fmt": ",d"},
        {"key": "address", "label": "주소", "w": 2}], rows, unit="m", source_id=src.id)
    if st:
        _api(deal, "location.nearest_station", st[0]["name"], src)
        _api(deal, "location.nearest_station_m", st[0]["distance_m"], src, unit="m",
             note="직선거리(도보 거리 아님)")
    else:
        _blank(deal, "location.nearest_station", note="반경 1.5km 안에 지하철역 없음(카카오)")


def _collect_area_stats(deal, c, lon, lat, status):
    try:
        a, src = apis_ext.sgis_area_stats(c, lon, lat)
    except CollectError as e:
        status["area_stats"] = str(e)
        if not _missing(e):
            _note(deal, "location.population", e, "행정동 인구(SGIS)")
        return
    status["area_stats"] = "ok"
    _api(deal, "location.adm_name", a["adm_nm"], src)
    _api(deal, "location.stats_year", a["year"], src, unit="년")
    for k, path, unit in (("population", "location.population", "명"), ("households", "location.households", "가구"),
                          ("houses", "location.houses", "호"), ("businesses", "location.businesses", "개"),
                          ("workers", "location.workers", "명"), ("avg_age", "location.avg_age", "세")):
        _api(deal, path, a[k], src, unit=unit)


RATE_PATHS = {"base": "market.rate_base_pct", "ktb3y": "market.rate_ktb3y_pct",
              "ktb10y": "market.rate_ktb10y_pct", "corp_aa3y": "market.rate_corp_aa3y_pct",
              "cd91": "market.rate_cd91_pct", "mortgage": "market.rate_mortgage_pct"}


def collect_rates(deal, c, status):
    res = apis_ext.rates(c)
    errs = {k: v for k, v in res.items() if isinstance(v, Exception)}
    core = [k for k in res if k not in apis_ext.OPTIONAL_RATES]
    if all(k in errs for k in core):
        e = next(iter(errs.values()))
        status["rates"] = str(e)
        if not _missing(e):
            _note(deal, "tables.rates", e, "금리(ECOS)")
        return
    status["rates"] = "ok" if not any(k in errs for k in core) else f"일부만: {', '.join(k for k in errs if k in core)}"
    if "mortgage" in errs:
        status["rates_mortgage"] = str(errs["mortgage"])
    months: dict[str, dict] = {}
    for name, v in res.items():
        path = RATE_PATHS[name]
        if isinstance(v, Exception):
            if name not in apis_ext.OPTIONAL_RATES:
                _note(deal, path, v, "금리(ECOS)")
            _blank(deal, path, "%")
            continue
        rows, src = v
        deal.add_source(src)
        last = [r for r in rows if r["value"] is not None]
        if last:
            ym = apis_ext._ym(last[-1]["time"])
            deal.set(path, Fact(last[-1]["value"], "%", src.id, ym, "api", note=f"{ym} 월평균"))
        else:
            _blank(deal, path, "%")
        for r in rows[-12:]:
            m = apis_ext._ym(r["time"])
            months.setdefault(m, {"month": m})[name] = (Fact(r["value"], "%", src.id, m, "api")
                                                        if r["value"] is not None else Fact.blank("%"))
    cols = [{"key": "month", "label": "월"}] + [
        {"key": k, "label": apis_ext.RATE_SERIES[k][3], "fmt": ".2f"} for k in res if k not in errs]
    rows = [months[m] for m in sorted(months)][-12:]
    for r in rows:
        for k in res:
            if k not in errs:
                r.setdefault(k, Fact.blank("%"))
    deal.set_table("rates", "주요 금리(월평균, %)", cols, rows, unit="%")


PARTY_ROLES = {"contractor": "시공사", "developer": "시행사", "sponsor": "스폰서", "tenant": "주요 임차인"}


def collect_parties(deal, c, status):
    names = [(role, deal.val(f"parties.{role}")) for role in PARTY_ROLES]
    names = [(r, n) for r, n in names if n]
    if not names:
        return
    rows = []
    for role, name in names:
        try:
            cands = apis_ext.dart_find(c, str(name))
            fin, src, corp = apis_ext.dart_financials_by_name(c, str(name))
        except CollectError as e:
            status[f"dart_{role}"] = str(e)
            _note(deal, "tables.party_financials", e, f"{PARTY_ROLES[role]} 재무(DART)")
            continue
        status[f"dart_{role}"] = "ok"
        deal.add_source(src)

        def eok(v):
            return (Fact(round(v / 1e8, 1), "억원", src.id, src.as_of, "api", note="공시 원 단위 ÷ 1억")
                    if v is not None else Fact.blank("억원"))
        i = len(rows)
        d_ratio = (Fact.model(round(fin["liabilities"] / fin["equity"] * 100, 1), "%",
                              [f"tables.party_financials[{i}].liabilities", f"tables.party_financials[{i}].equity"],
                              "부채총계 ÷ 자본총계")
                   if fin.get("liabilities") is not None and fin.get("equity") else Fact.blank("%"))
        rows.append({"role": PARTY_ROLES[role], "name": fin.get("corp_name") or corp["name"],
                     "year": f"{fin['year']}({fin['basis']})", "revenue": eok(fin.get("revenue")),
                     "op_income": eok(fin.get("op_income")), "net_income": eok(fin.get("net_income")),
                     "assets": eok(fin.get("assets")), "liabilities": eok(fin.get("liabilities")),
                     "equity": eok(fin.get("equity")),
                     "debt_ratio": d_ratio})
        others = [x for x in cands if x["code"] != corp["code"]]
        if others:
            deal.review.append({"path": "tables.party_financials", "kind": "확인",
                                "reason": f"'{name}' 이름이 맞는 회사가 여럿 — {corp['name']}({corp['code']}) 로 골랐음, 맞는지 확인"})
    if rows:
        deal.set_table("party_financials", "참여사 재무(DART 사업보고서)", [
            {"key": "role", "label": "역할"}, {"key": "name", "label": "회사"}, {"key": "year", "label": "기준"},
            {"key": "revenue", "label": "매출액", "fmt": ",.0f"}, {"key": "op_income", "label": "영업이익", "fmt": ",.0f"},
            {"key": "net_income", "label": "순이익", "fmt": ",.0f"}, {"key": "assets", "label": "자산", "fmt": ",.0f"},
            {"key": "equity", "label": "자본", "fmt": ",.0f"}, {"key": "debt_ratio", "label": "부채비율(%)", "fmt": ",.1f"}],
            rows, unit="억원")


TENANT_MAX = 5          # 렌트롤 면적 상위 임차인만 DART 조회


def _norm_corp(n: str) -> str:
    return str(n).replace("(주)", "").replace("㈜", "").replace("주식회사", "").replace(" ", "").strip()


GREEN_KEYS = ("energy_grade", "energy_saving_pct", "epi", "green_grade", "green_score", "smart_grade", "smart_score")
GREEN_UNITS = {"energy_saving_pct": "%", "epi": "점", "green_score": "점", "smart_score": "점"}


def _green_to_deal(deal, green, blds):
    """건축물대장 표제부의 에너지효율등급·녹색건축(친환경)·지능형건축물 인증 기재값."""
    if not blds:
        return
    deal.set_table("green_certs", "에너지·녹색건축 인증(건축물대장 표제부)", [
        {"key": "name", "label": "건물"}, {"key": "energy_grade", "label": "에너지효율등급"},
        {"key": "energy_saving_pct", "label": "에너지절감률(%)", "fmt": ".1f"}, {"key": "epi", "label": "EPI(점)", "fmt": ".0f"},
        {"key": "green_grade", "label": "녹색건축 등급"}, {"key": "green_score", "label": "녹색건축 점수", "fmt": ".1f"},
        {"key": "smart_grade", "label": "지능형건축물 등급"}, {"key": "smart_score", "label": "지능형 점수", "fmt": ".1f"}],
        green, note="대장에 적힌 값만 표시. 인증 유효기간·본인증 여부는 녹색건축 인증 기관 확인 필요")
    rows = [f"tables.green_certs[{i}]" for i in range(len(green))]
    deal.set("building.green_cert_count", Fact.model(len(green), "동", rows or ["tables.existing_buildings"],
                                                     None if green else "표제부에 인증 기재 없음"))
    for k in ("energy_grade", "green_grade", "smart_grade"):
        f = next((g[k] for g in green if g[k].value is not None), None)
        if f is not None:
            deal.set(f"building.{k}", f)


CREDIT_DEBT_RATIO_WARN = 200     # 분석 기본값(공개 출처 없음) — 부채비율 확인 기준


def _credit_signal(fin) -> str:
    eq, oi, li = fin.get("equity"), fin.get("op_income"), fin.get("liabilities")
    if (eq is not None and eq <= 0) or (oi is not None and oi < 0):
        return "주의(영업손실·자본잠식)"
    if eq and li is not None and li / eq * 100 > CREDIT_DEBT_RATIO_WARN:
        return "확인(부채비율 높음)"
    return "특이사항 없음"


def collect_tenants(deal, c, status):
    """렌트롤 면적 상위 임차인 중 DART 상장사(이름 정확히 일치·종목코드 있음)만 재무 요약(매출·영업이익·부채비율).

    비상장·이름 불일치 임차인은 조회하지 않고 검토 메모에 남긴다. 임대면적 비중은 렌트롤 값으로 계산.
    """
    rr = (deal.table("rent_roll") or {}).get("rows") or []
    area = {}
    for r in rr:
        t = r.get("tenant")
        t = t.value if isinstance(t, Fact) else t
        a = r.get("area")
        a = a.value if isinstance(a, Fact) else a
        if not t or str(t).startswith("공실"):
            continue
        try:
            area[str(t)] = area.get(str(t), 0.0) + float(a or 0)
        except (TypeError, ValueError):
            continue
    if not area:
        # 렌트롤이 없으면 사용자가 넣은 주요 임차인(parties.tenant)만 조회한다(면적 비중은 빈칸).
        pt = deal.val("parties.tenant")
        if not pt:
            return
        area = {str(pt): None}
    tot = sum(v for v in area.values() if v) or None
    top = sorted(area, key=lambda k: -(area[k] or 0))[:TENANT_MAX]
    rows, skipped = [], []
    for name in top:
        try:
            cands = apis_ext.dart_find(c, name)
        except CollectError as e:
            status["dart_tenants"] = str(e)
            if not _missing(e):
                _note(deal, "tables.tenant_financials", e, "임차인 재무(DART)")
            return
        corp = next((x for x in cands if _norm_corp(x["name"]) == _norm_corp(name) and x.get("stock")), None)
        if corp is None:
            skipped.append(name)
            continue
        try:
            fin, src = apis_ext.dart_financials(c, corp["code"])
        except CollectError as e:
            _note(deal, "tables.tenant_financials", e, f"임차인 재무(DART) {name}")
            continue
        deal.add_source(src)
        i = len(rows)

        def eok(v):
            return (Fact(round(v / 1e8, 1), "억원", src.id, src.as_of, "api", note="공시 원 단위 ÷ 1억")
                    if v is not None else Fact.blank("억원"))
        dr = (Fact.model(round(fin["liabilities"] / fin["equity"] * 100, 1), "%",
                         [f"tables.tenant_financials[{i}].liabilities", f"tables.tenant_financials[{i}].equity"],
                         "부채총계 ÷ 자본총계")
              if fin.get("liabilities") is not None and fin.get("equity") else Fact.blank("%"))
        rows.append({"tenant": name, "corp": f"{fin.get('corp_name') or corp['name']} ({corp['stock']})",
                     "year": f"{fin['year']}({fin['basis']})",
                     "share": (Fact.model(round(area[name] / tot * 100, 1), "%", ["tables.rent_roll"], "임차인 면적 ÷ 렌트롤 면적 합")
                               if tot and area[name] else Fact.blank("%", "렌트롤 없음")),
                     "revenue": eok(fin.get("revenue")), "op_income": eok(fin.get("op_income")),
                     "op_margin": (Fact.model(round(fin["op_income"] / fin["revenue"] * 100, 1), "%",
                                              [f"tables.tenant_financials[{i}].op_income", f"tables.tenant_financials[{i}].revenue"],
                                              "영업이익 ÷ 매출액")
                                   if fin.get("op_income") is not None and fin.get("revenue") else Fact.blank("%")),
                     "liabilities": eok(fin.get("liabilities")), "equity": eok(fin.get("equity")), "debt_ratio": dr,
                     "signal": _credit_signal(fin)})
    status["dart_tenants"] = f"ok(상장 {len(rows)}곳)"
    if skipped:
        deal.review.append({"path": "tables.tenant_financials", "kind": "확인",
                            "reason": f"상장사로 찾지 못한 임차인 {len(skipped)}곳(비상장이거나 이름이 다름) — 신용도는 별도 확인 필요"})
    if rows:
        deal.set("tenancy.listed_tenants", Fact.model(len(rows), "곳", ["tables.tenant_financials"]))
        deal.set_table("tenant_financials", "상장 임차인 재무(DART 사업보고서)", [
            {"key": "tenant", "label": "임차인", "w": 1.4}, {"key": "corp", "label": "회사(종목코드)", "w": 1.6},
            {"key": "year", "label": "기준"}, {"key": "share", "label": "면적 비중(%)", "fmt": ".1f"},
            {"key": "revenue", "label": "매출액", "fmt": ",.0f"}, {"key": "op_income", "label": "영업이익", "fmt": ",.0f"},
            {"key": "op_margin", "label": "영업이익률(%)", "fmt": ".1f"},
            {"key": "debt_ratio", "label": "부채비율(%)", "fmt": ",.1f"}, {"key": "signal", "label": "신용 신호", "w": 1.4}],
            rows, unit="억원, %",
            note=f"신용 신호: 영업손실·자본잠식이면 '주의', 부채비율 {CREDIT_DEBT_RATIO_WARN}% 초과면 '확인', 그 밖은 '특이사항 없음' "
                 "— 분석 기본값(공개 출처 없음), 신용등급 대신 쓰지 말 것")
        n_warn = sum(1 for r in rows if r["signal"] != "특이사항 없음")
        deal.set("tenancy.credit_flag_count", Fact.model(n_warn, "곳", ["tables.tenant_financials"]))


LAND_MIN_M2 = 33.0      # 33㎡(10평) 미만 소규모 거래는 뺌(도로·자투리 땅)
LAND_NEAR_MIN = 3       # 분석 기본값(공개 출처 없음) — 같은 법정동 거래가 이만큼 있으면 그 거래만 씀


ZONE_RE = re.compile(r"(제[123]종(전용|일반)주거지역|(제[12]종)?전용주거지역|준주거지역|(중심|일반|근린|유통)상업지역|"
                     r"(전용|일반|준)공업지역|(보전|생산|자연)녹지지역|(보전|생산|계획)관리지역)")


def site_zoning(deal) -> tuple[str, str]:
    """대상지 용도지역과 그 출처. 토지특성(필지) → 토지이용계획(필지, '포함') → 정비계획 고시 획지 순.
    토지특성 API 가 일시 장애면 토지 실거래를 용도지역으로 거르지 못해 다른 용도지역 거래가 섞이므로 다른 출처로 채운다."""
    zs = [r.get("zoning").value for r in ((deal.table("parcels") or {}).get("rows") or [])
          if isinstance(r.get("zoning"), Fact) and r.get("zoning").value]
    if zs:
        return zs[0], "토지특성"
    if deal.val("site.zoning"):
        return str(deal.val("site.zoning")), "토지특성"
    for r in (deal.table("land_use_plan") or {}).get("rows") or []:
        nm = r.get("name")
        nm = nm.value if isinstance(nm, Fact) else nm
        m = ZONE_RE.search(str(nm or ""))
        if m and "포함" in str(r.get("relation") or "포함"):
            return m.group(0), "토지이용계획"
    z = deal.val("planning.zoning")
    if z:
        return str(z), "정비계획 고시 획지"
    return "", ""


LAND_MAX_MONTHS = 60     # 분석 기본값(공개 출처 없음) — 같은 용도지역 거래가 모자랄 때 거슬러 올라가는 한도
LAND_EXTRA_S = 40        # 분석 기본값(공개 출처 없음) — 위 추가 조회에 쓰는 시간 한도(초)
LAND_ROWS = 60           # 표에 남기는 거래 수


def _same_zone(a, b) -> bool:
    return bool(a and b and (a in b or b in a))


def _land_usable(it: dict) -> bool:
    return (it.get("area_m2") is not None and it.get("amount_10k") is not None and it["area_m2"] >= LAND_MIN_M2
            and "지분" not in (it.get("share") or ""))


def _land_comps_to_deal(deal, lands: list[dict]):
    """토지 실거래(국토부) → 토지 매입 사례 표 + 같은 용도지역 평당가 중앙값. 지분 거래·해제 거래·소규모 필지는 뺀다.
    대상지 용도지역을 아는데 같은 용도지역 거래가 3건이 안 되면 중앙값을 비운다(임야·농지가 섞여 몇 배씩 틀리는 것을 막음)."""
    site_use, zsrc = site_zoning(deal)
    rows = []
    for it in lands:
        if not _land_usable(it):
            continue
        src = it["src"]
        rows.append({"date": it["date"], "dong": it.get("dong") or "", "jibun": it.get("jibun") or "",
                     "jimok": it.get("jimok") or "", "zone": it.get("land_use") or "",
                     "area": Fact(it["area_m2"], "㎡", src.id, src.as_of, "api"),
                     "amount": Fact(it["amount_10k"], "만원", src.id, src.as_of, "api")})
    rows.sort(key=lambda r: r["date"], reverse=True)
    if site_use:                    # 자르기 전에 같은 용도지역을 앞에 둔다(거래가 많은 지역은 최근 며칠치만 남던 문제)
        rows.sort(key=lambda r: not _same_zone(r["zone"], site_use))
    rows = rows[:LAND_ROWS]
    for i, r in enumerate(rows):
        r["ppy"] = Fact.model(round(r["amount"].value / (r["area"].value / M2_PER_PY), 0), "만원/평",
                              [f"tables.land_comps[{i}].amount", f"tables.land_comps[{i}].area"], "거래금액 ÷ 토지면적(평)")
    deal.set_table("land_comps", "토지 매입 사례(국토부 토지 실거래, 지분 거래 제외)", [
        {"key": "date", "label": "계약일"}, {"key": "dong", "label": "법정동"}, {"key": "jibun", "label": "지번"},
        {"key": "jimok", "label": "지목"}, {"key": "zone", "label": "용도지역", "w": 1.3},
        {"key": "area", "label": "면적(㎡)", "fmt": ",.1f"}, {"key": "amount", "label": "거래금액(만원)", "fmt": ",.0f"},
        {"key": "ppy", "label": "평당(만원)", "fmt": ",.0f"}], rows)
    same = [(i, r) for i, r in enumerate(rows) if _same_zone(r["zone"], site_use)]
    use = same if site_use else list(enumerate(rows))
    if site_use and rows and len(same) < LAND_NEAR_MIN:
        why = f"대상 용도지역({site_use}) 토지 거래가 {len(same)}건뿐이라 중앙값을 내지 않음(다른 용도지역 거래는 섞지 않음)"
        deal.set("market.land_comps_count", Fact.model(len(rows), "건", ["tables.land_comps"]))
        _blank(deal, "market.land_ppy_median", "만원/평", why)
        _blank(deal, "market.land_basis", None, why)
        deal.review.append({"path": "market.land_ppy_median", "kind": "토지 실거래 표본",
                            "reason": why + " — 공장·창고 매매, 감정평가 사례를 함께 볼 것"})
        return
    basis = (f"같은 용도지역({site_use}{'' if zsrc == '토지특성' else ', ' + zsrc})" if use is same else
             "전체(대상지 용도지역을 못 읽음)")
    # 거리 대신 법정동: 국토부 토지 실거래에는 좌표가 없어 대상지와 같은 법정동 거래를 먼저 쓴다(3건 이상일 때)
    dong = str(deal.val("site.dong") or "")
    near = [(i, r) for i, r in use if dong and r["dong"] and (r["dong"] in dong or dong in r["dong"])]
    if len(near) >= LAND_NEAR_MIN:
        use, basis = near, basis + f"·같은 법정동({dong})"
    if use:
        vals = sorted(r["ppy"].value for _, r in use)
        areas = [r["area"].value for _, r in use]
        dates = sorted(r["date"] for _, r in use)
        q1, q3 = (statistics.quantiles(vals, n=4)[0], statistics.quantiles(vals, n=4)[2]) if len(vals) >= 4 else (vals[0], vals[-1])
        ins = [f"tables.land_comps[{i}].ppy" for i, _ in use]
        deal.set("market.land_comps_count", Fact.model(len(rows), "건", ["tables.land_comps"]))
        deal.set("market.land_comps_used", Fact.model(len(use), "건", ["tables.land_comps"], basis))
        deal.set("market.land_ppy_median", Fact.model(
            round(statistics.median(vals), 0), "만원/평", ins, f"{basis} {len(use)}건 평당가 중앙값"))
        deal.set("market.land_ppy_range", Fact.model(
            f"{q1:,.0f}~{q3:,.0f}만원/평(사분위) · 최저 {vals[0]:,.0f} · 최고 {vals[-1]:,.0f}", None, ins))
        deal.set("market.land_area_range", Fact.model(
            f"{min(areas):,.0f}~{max(areas):,.0f}㎡ · 계약 {dates[0]}~{dates[-1]}", None, ["tables.land_comps"]))
        deal.set("market.land_basis", Fact.model(f"{basis} {len(use)}건", None, ["tables.land_comps"]))
        if len(use) < LAND_SMALL_N:
            deal.review.append({"path": "market.land_ppy_median", "kind": "토지 실거래 표본",
                                "reason": f"토지비 근거 거래가 {len(use)}건({basis})으로 적음 — 중앙값이 한두 건에 좌우됨, "
                                          f"범위 {vals[0]:,.0f}~{vals[-1]:,.0f}만원/평"})
    else:
        _blank(deal, "market.land_comps_count", "건", "토지 실거래 미수집")
        _blank(deal, "market.land_ppy_median", "만원/평", "토지 실거래 미수집(DATA_GO_KR_KEY 필요)")
        _blank(deal, "market.land_basis", None, "토지 실거래 미수집")


LAND_SMALL_N = 5         # 분석 기본값(공개 출처 없음) — 이보다 적으면 토지 실거래 표본이 적다고 검토 메모
SALE_MIN_M2 = 1000.0    # 동 전체(일반) 거래 중 연면적 1,000㎡ 이상만


def _sale_comps_to_deal(deal, comps: list[dict]):
    """상업업무용 실거래 중 '일반'(건물 한 동 전체) 거래 → 실물 매매 사례 비교표.
    Cap rate 는 공개 실거래에 없으므로 넣지 않는다(리서치사 거래 사례로 보완)."""
    rows = []
    for it in comps:
        if it.get("btype") != "일반" or it.get("area_m2") is None or it.get("amount_10k") is None:
            continue
        if it["area_m2"] < SALE_MIN_M2:
            continue
        src = it["src"]
        rows.append({"date": it["date"], "dong": it.get("dong") or "", "use": it.get("use") or "",
                     "zone": it.get("land_use") or "",
                     "gfa": Fact(it["area_m2"], "㎡", src.id, src.as_of, "api"),
                     "plot": Fact(it.get("plottage_m2"), "㎡", src.id, src.as_of, "api"),
                     "amount": Fact(round(it["amount_10k"] / 1e4, 2), "억원", src.id, src.as_of, "api",
                                    note="거래금액(만원) ÷ 10,000"),
                     "built": str(int(it["built"])) if it.get("built") else ""})
    rows.sort(key=lambda r: r["date"], reverse=True)
    rows = rows[:30]
    for i, r in enumerate(rows):
        r["ppy"] = Fact.model(round(r["amount"].value * 1e4 / (r["gfa"].value / M2_PER_PY), 0), "만원/평",
                              [f"tables.sale_comps[{i}].amount", f"tables.sale_comps[{i}].gfa"], "거래금액 ÷ 연면적(평)")
    deal.set_table("sale_comps", "실물 매매 사례(상업업무용 실거래 중 건물 한 동 전체 거래)", [
        {"key": "date", "label": "계약일"}, {"key": "dong", "label": "법정동"}, {"key": "use", "label": "용도"},
        {"key": "zone", "label": "용도지역", "w": 1.2}, {"key": "gfa", "label": "연면적(㎡)", "fmt": ",.0f"},
        {"key": "plot", "label": "대지(㎡)", "fmt": ",.0f"}, {"key": "amount", "label": "거래금액(억원)", "fmt": ",.1f"},
        {"key": "ppy", "label": "연면적 평당(만원)", "fmt": ",.0f"}, {"key": "built", "label": "준공"}], rows)
    if rows:
        deal.set("market.sale_comps_count", Fact.model(len(rows), "건", ["tables.sale_comps"]))
        deal.set("market.sale_ppy_median", Fact.model(round(statistics.median([r["ppy"].value for r in rows]), 0),
                                                      "만원/평", [f"tables.sale_comps[{i}].ppy" for i in range(len(rows))], "연면적 평당가 중앙값"))
    else:
        _blank(deal, "market.sale_comps_count", "건", "동 전체 거래 없음 또는 미수집")
        _blank(deal, "market.sale_ppy_median", "만원/평", "동 전체 거래 없음 또는 미수집")


RENT_MIN_N = 5          # 월세 중앙값을 쓰는 최소 표본 수(분석 기본값)


def rent_kind(deposit_10k: float, monthly_10k: float) -> str:
    """한국부동산원 월세 유형 구분(월세가격동향조사): 보증금이 월세 12개월치 이하면 월세, 240개월치 이하면 준월세,
    그보다 많으면 준전세(전세에 가까운 반전세)."""
    months = deposit_10k / monthly_10k if monthly_10k else float("inf")
    return "월세" if months <= 12 else "준월세" if months <= 240 else "준전세"


def _rent_comps_to_deal(deal, rents: list[dict]):
    """아파트 전월세 실거래 → 월세 비교사례 표 + 전용평당 월세·보증금 중앙값(임대주택 섹터의 임대료 근거).
    월세와 보증금 중앙값을 따로 잡으면 보증금 많은 준전세(월세 낮음)와 월세 높은 계약이 엇갈려 둘 다 높게 나오므로,
    준전세를 뺀 월세·준월세 계약에서 월세·보증금 중앙값을 함께 잡는다(표본이 모자라면 전체)."""
    rows = []
    for it in rents:
        if not it.get("area_m2") or not it.get("monthly_10k") or it.get("amount_10k") is None:
            continue                                    # 전세(월세 0)는 월세 단가 계산에서 뺌
        src = it["src"]
        rows.append({"name": it["name"], "date": it["date"], "kind": rent_kind(it["amount_10k"], it["monthly_10k"]),
                     "area": Fact(it["area_m2"], "㎡", src.id, src.as_of, "api"),
                     "deposit": Fact(it["amount_10k"], "만원", src.id, src.as_of, "api"),
                     "monthly": Fact(it["monthly_10k"], "만원", src.id, src.as_of, "api")})
    rows.sort(key=lambda r: r["date"], reverse=True)
    rows = rows[:200]
    for i, r in enumerate(rows):
        py = r["area"].value / M2_PER_PY
        r["rent_ppy"] = Fact.model(round(r["monthly"].value * 1e4 / py, 0), "원/평/월",
                                   [f"tables.rent_comps[{i}].monthly", f"tables.rent_comps[{i}].area"], "월세 ÷ 전용평")
        r["dep_ppy"] = Fact.model(round(r["deposit"].value * 1e4 / py, 0), "원/평",
                                  [f"tables.rent_comps[{i}].deposit", f"tables.rent_comps[{i}].area"], "보증금 ÷ 전용평")
    counts = {k: sum(r["kind"] == k for r in rows) for k in ("월세", "준월세", "준전세")}
    deal.set_table("rent_comps", "주변 아파트 월세 실거래", [
        {"key": "name", "label": "단지", "w": 2}, {"key": "date", "label": "계약일"}, {"key": "kind", "label": "유형"},
        {"key": "area", "label": "전용(㎡)", "fmt": ",.2f"}, {"key": "deposit", "label": "보증금(만원)", "fmt": ",.0f"},
        {"key": "monthly", "label": "월세(만원)", "fmt": ",.0f"}, {"key": "rent_ppy", "label": "전용평당 월세(원)", "fmt": ",.0f"}],
        rows, note="국토부 아파트 전월세 실거래 중 월세 계약(보증금부 월세 포함), 전세는 제외. 유형은 한국부동산원 기준"
                   "(보증금이 월세 12개월치 이하 월세·240개월치 이하 준월세·초과 준전세)")
    used = [r for r in rows if r["kind"] != "준전세"]
    rule = "준전세 제외(한국부동산원 월세 유형 기준)"
    if len(used) < RENT_MIN_N:
        used, rule = rows, "전체 월세 계약(준전세 제외 시 표본 부족)"
    if len(rows) >= RENT_MIN_N:
        med = lambda rs, k: round(statistics.median([r[k].value for r in rs]), 0)  # noqa: E731
        deal.meta["rent_mix"] = {"counts": counts, "n": len(rows), "rule": rule, "n_used": len(used),
                                 "all": {"rent": med(rows, "rent_ppy"), "dep": med(rows, "dep_ppy")},
                                 "used": {"rent": med(used, "rent_ppy"), "dep": med(used, "dep_ppy")}}
        note = f"{rule}, {len(used)}건 — 월세 {counts['월세']}·준월세 {counts['준월세']}·준전세 {counts['준전세']}건 중"
        deal.set("market.res_rent_count", Fact.model(len(used), "건", ["tables.rent_comps"], note))
        deal.set("market.res_rent_ppy_median", Fact.model(med(used, "rent_ppy"), "원/평/월",
                                                          ["tables.rent_comps[*].rent_ppy"], "전용평당 월세 중앙값 — " + note))
        deal.set("market.res_deposit_ppy_median", Fact.model(med(used, "dep_ppy"), "원/평",
                                                             ["tables.rent_comps[*].dep_ppy"], "전용평당 보증금 중앙값 — " + note))
    else:
        _blank(deal, "market.res_rent_ppy_median", "원/평/월", f"월세 실거래 {len(rows)}건 — {RENT_MIN_N}건 미만이라 중앙값을 쓰지 않음")


def _comps_dong(deal, rows: list[dict], al: str):
    """같은 법정동 거래만의 평당가 중앙값(구 전체 12개월 거래 중). 국토부 실거래 API 는 시·군·구 단위라
    구 안의 먼 동(예: 송파구 마천동 대상지에 잠실동 거래)이 섞인다 — 대상지 동 거래가 충분하면 그 값을 따로 남긴다."""
    dong = str(deal.val("site.dong") or "").strip()
    sub = [r for r in rows if dong and str(r.get("_dong") or "").strip() == dong]
    if not sub:
        return
    vals = [r["amount"].value / (r["area"].value / M2_PER_PY) for r in sub if r["area"].value]
    deal.set("market.comps_dong_count", Fact.model(len(vals), "건", ["tables.comps"],
                                                   f"같은 법정동({dong}) 거래 수 — 구 전체 12개월 실거래 중"))
    deal.set("market.comps_dong_ppy_median", Fact.model(round(statistics.median(vals), 0), "만원/평", ["tables.comps"],
                                                        f"같은 법정동({dong}) 거래 {len(vals)}건 {al}평당가 중앙값"))


def is_whole_building(it: dict) -> bool:
    """상업업무용 실거래가 건물 한 동 전체 거래인지: 건축물 유형 '일반'이고 지분 거래가 아님.
    '집합'은 구분소유(층·호 단위) 거래라 건물 매매 사례가 아니다. 유형이 비었으면 층이 적힌 거래도 호 단위로 본다."""
    bt = (it.get("btype") or "").strip()
    if "지분" in (it.get("share") or ""):
        return False
    if bt:
        return bt == "일반"
    return not it.get("floor")


def _comps_to_deal(deal, comps: list[dict], flt: dict):
    """실거래 → 비교사례 표 + 요약값(중앙값 평당가). 계산값은 model Fact 로 입력 경로를 남긴다."""
    min_built = flt.get("min_built")
    area_rng = flt.get("area_m2", (0, 1e9))
    kws = flt.get("use_keywords") or []
    al = flt.get("area_label", "전용")
    kinds = {f"API_RTMS_{k.upper()}" for k in flt.get("kinds") or ()}
    rows, dropped = [], []
    for it in comps:
        if it.get("area_m2") is None or it.get("amount_10k") is None:
            continue
        if kinds and it["src"].id not in kinds:      # 주택개발: 아파트 비교표에 상업업무용 거래를 섞지 않음
            continue
        if min_built and (it.get("built") or 0) < min_built:
            continue
        if not (area_rng[0] <= it["area_m2"] <= area_rng[1]):
            continue
        if kws and not any(k in (it.get("use") or "") for k in kws):
            continue
        if al == "연면적" and not is_whole_building(it):     # 건물 비교표에 층·호(집합)·지분 거래를 섞지 않음
            dropped.append(it)
            continue
        src = it["src"]
        nm = it["name"]
        if src.id == "API_RTMS_NRG_TRADE":                   # 상업업무용 실거래에는 건물 이름이 없어 용도·법정동으로 표시
            nm = f"{it.get('use') or nm}({it.get('dong') or '-'}) 동 전체"
        rows.append({"name": nm, "date": it["date"],
                     "area": Fact(it["area_m2"], "㎡", src.id, src.as_of, "api"),
                     "amount": Fact(it["amount_10k"], "만원", src.id, src.as_of, "api"),
                     "built": str(it.get("built") or ""), "_dong": it.get("dong")})
    rows.sort(key=lambda r: r["date"], reverse=True)
    if dropped:
        deal.meta["comps_dropped_units"] = {"count": len(dropped),
                                            "kinds": sorted({(d.get("btype") or "구분 없음") + ("·지분" if "지분" in (d.get("share") or "") else "")
                                                             for d in dropped})}
    _comps_dong(deal, rows, al)
    for r in rows:
        r.pop("_dong", None)
    rows = rows[:200]
    for i, r in enumerate(rows):
        ppy = r["amount"].value / (r["area"].value / M2_PER_PY)
        r["ppy"] = Fact.model(round(ppy, 0), "만원/평", [f"tables.comps[{i}].amount", f"tables.comps[{i}].area"],
                              f"거래금액 ÷ {al}평")
    deal.set_table("comps", "주변 실거래 비교사례", [
        {"key": "name", "label": "단지·건물", "w": 2}, {"key": "date", "label": "계약일"},
        {"key": "area", "label": f"{al}(㎡)", "fmt": ",.2f"}, {"key": "amount", "label": "거래금액(만원)", "fmt": ",.0f"},
        {"key": "ppy", "label": f"{al}평당(만원)", "fmt": ",.0f"}, {"key": "built", "label": "준공"}], rows)
    if rows:
        vals = [r["ppy"].value for r in rows]
        deal.set("market.comps_count", Fact.model(len(rows), "건", ["tables.comps"]))
        deal.set("market.comps_ppy_median", Fact.model(round(statistics.median(vals), 0), "만원/평",
                                                       ["tables.comps[*].ppy"], f"{al}평당가 중앙값"))
        deal.set("market.comps_ppy_p75", Fact.model(round(statistics.quantiles(vals, n=4)[2], 0) if len(vals) >= 4 else None,
                                                    "만원/평", ["tables.comps[*].ppy"], f"{al}평당가 상위 25%"))
        # 단지별 요약(차트용)
        by = {}
        for i, r in enumerate(rows):
            by.setdefault(r["name"], []).append((i, r["ppy"].value))
        top = sorted(by.items(), key=lambda kv: -len(kv[1]))[:8]
        crow = []
        for name, lst in top:
            crow.append({"name": name, "ppy": Fact.model(round(statistics.median([v for _, v in lst]), 0), "만원/평",
                                                         [f"tables.comps[{i}].ppy" for i, _ in lst], f"{len(lst)}건 중앙값"),
                         "n": Fact.model(len(lst), "건", [f"tables.comps[{i}]" for i, _ in lst])})
        deal.set_table("comps_by_complex", f"단지·건물별 {al}평당가(중앙값)", [
            {"key": "name", "label": "단지·건물", "w": 2}, {"key": "ppy", "label": f"{al}평당(만원)", "fmt": ",.0f"},
            {"key": "n", "label": "거래 수"}], crow, unit=f"만원/{al}평")
    else:
        _blank(deal, "market.comps_count", "건", "실거래 미수집")
        _blank(deal, "market.comps_ppy_median", "만원/평", "실거래 미수집(DATA_GO_KR_KEY 필요)")
        _blank(deal, "market.comps_ppy_p75", "만원/평", "실거래 미수집")
        deal.set_table("comps_by_complex", f"단지·건물별 {al}평당가(중앙값)", [
            {"key": "name", "label": "단지·건물", "w": 2}, {"key": "ppy", "label": f"{al}평당(만원)"},
            {"key": "n", "label": "거래 수"}], [], unit=f"만원/{al}평")
