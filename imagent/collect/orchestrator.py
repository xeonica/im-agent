"""주소 하나로 공개자료를 모아 딜 파일과 출처 장부를 채운다.

흐름: 주소 → (JUSO, 없으면 카카오) 법정동코드·지번·PNU → (VWorld, 없으면 카카오) 좌표 → 지도
      → (카카오) 주변 지하철역 → (SGIS) 행정동 인구·가구·사업체
      → (VWorld) 토지특성·토지이용계획 → (건축HUB) 기존 건축물 → (실거래가) 주변 거래
      → (고시문 PDF) 계획 지표 → (ECOS) 금리 → (DART) 시공사·시행사 재무
각 단계가 키 없음·연결 실패로 막히면 해당 값은 빈칸으로 두고 review 에 이유를 남긴 뒤 다음 단계로 간다.
"""
from __future__ import annotations

import datetime as dt
import statistics
from pathlib import Path

from ..facts import Fact, Source
from . import apis, apis_ext, notice
from .http import Client, CollectError, MissingKey

M2_PER_PY = apis.M2_PER_PY

USER_SRC = Source(id="USER_INPUT", title="사용자 입력(주소·가정값)", method="human")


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


def months_back(n: int, today: dt.date | None = None) -> list[str]:
    d = (today or dt.date.today()).replace(day=1)
    out = []
    for _ in range(n):
        d = (d - dt.timedelta(days=1)).replace(day=1)
        out.append(d.strftime("%Y%m"))
    return out


def collect(deal, address: str, client: Client | None = None, pnus: list[str] | None = None,
            notice_pdf: str | Path | None = None, notice_source: Source | None = None,
            rtms_kinds=("apt_trade",), rtms_months: int = 12, comps_filter: dict | None = None,
            land_comps: bool = False,
            log=print) -> dict:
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
    if pnus and not pnu:
        deal.set("site.pnu", Fact(value=pnus[0], source_id="USER_INPUT", method="human"))
    if j.get("dong"):
        deal.set("site.dong", Fact(value=j["dong"], source_id="USER_INPUT", method="human",
                                   note="입력 주소에서 읽음"))

    # 2) 좌표·지도 (VWorld → 카카오 좌표) --------------------------------------
    lon = lat = None
    try:
        g, src = apis.vworld_geocode(c, address)
        lon, lat = g["lon"], g["lat"]
        status["geocode"] = "ok"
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
    else:
        _blank(deal, "site.lon"), _blank(deal, "site.lat")
    _blank(deal, "images.location_map", note="VWORLD_KEY 로 위치도 자동 생성, 또는 사람이 이미지 지정")

    # 2-1) 주변 지하철역·배후 인구 ---------------------------------------------
    if lon is not None:
        _collect_access(deal, c, lon, lat, status)
        _collect_area_stats(deal, c, lon, lat, status)

    # 3) 필지별 토지특성·토지이용계획·건축물 ---------------------------------
    parcels, uses, blds = [], [], []
    for pn in pnus:
        row = {"pnu": pn}
        try:
            lc, src = apis.land_characteristics(c, pn)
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
            lu, src = apis.land_use_plan(c, pn)
            deal.add_source(src)
            for u in lu:
                uses.append({"pnu": pn[-8:], "name": Fact(u["name"], None, src.id, src.as_of, "api"),
                             "relation": u["relation"] or ""})
            status.setdefault("landuse", "ok")
        except CollectError as e:
            status["landuse"] = str(e)
            _note(deal, "tables.land_use_plan", e, "토지이용계획")
        try:
            bl, src = apis.building_titles(c, pn)
            deal.add_source(src)
            for b in bl:
                blds.append({"name": b["name"] or "-", "use": b["use"] or "",
                             "tot_area": Fact(b["tot_area"], "㎡", src.id, src.as_of, "api") if b["tot_area"] is not None else Fact.blank("㎡"),
                             "floors": Fact(f"{b['floors_above'] or '-'}/B{b['floors_below'] or 0}", None, src.id, src.as_of, "api"),
                             "approved": b["approved"] or ""})
            status.setdefault("building", "ok")
        except CollectError as e:
            status["building"] = str(e)
            _note(deal, "tables.existing_buildings", e, "건축물대장")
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
    deal.set_table("existing_buildings", "기존 건축물(건축물대장)", [
        {"key": "name", "label": "건물"}, {"key": "use", "label": "주용도"},
        {"key": "tot_area", "label": "연면적(㎡)", "fmt": ",.1f"}, {"key": "floors", "label": "층수"},
        {"key": "approved", "label": "사용승인"}], blds)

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
    _comps_to_deal(deal, comps, comps_filter or {})
    _sale_comps_to_deal(deal, comps)

    # 4-1) 토지 매입 사례(개발) -----------------------------------------------------
    if land_comps:
        lands = []
        if lawd:
            for ymd in months_back(rtms_months):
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
    if log:
        for k, v in status.items():
            ok = str(v).startswith("ok")
            log(f"  [{'OK' if ok else '빈칸'}] {k}: {v if not ok else ''}")
    return status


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
              "cd91": "market.rate_cd91_pct"}


def collect_rates(deal, c, status):
    res = apis_ext.rates(c)
    errs = {k: v for k, v in res.items() if isinstance(v, Exception)}
    if len(errs) == len(res):
        e = next(iter(errs.values()))
        status["rates"] = str(e)
        if not _missing(e):
            _note(deal, "tables.rates", e, "금리(ECOS)")
        return
    status["rates"] = "ok" if not errs else f"일부만: {', '.join(errs)}"
    months: dict[str, dict] = {}
    for name, v in res.items():
        path = RATE_PATHS[name]
        if isinstance(v, Exception):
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


LAND_MIN_M2 = 33.0      # 33㎡(10평) 미만 소규모 거래는 뺌(도로·자투리 땅)


def _land_comps_to_deal(deal, lands: list[dict]):
    """토지 실거래(국토부) → 토지 매입 사례 표 + 같은 용도지역 평당가 중앙값. 지분 거래·해제 거래·소규모 필지는 뺀다."""
    zs = [r.get("zoning").value for r in ((deal.table("parcels") or {}).get("rows") or [])
          if isinstance(r.get("zoning"), Fact) and r.get("zoning").value]
    site_use = zs[0] if zs else str(deal.val("site.zoning") or "")
    rows = []
    for it in lands:
        if it.get("area_m2") is None or it.get("amount_10k") is None or it["area_m2"] < LAND_MIN_M2:
            continue
        if "지분" in (it.get("share") or ""):
            continue
        src = it["src"]
        rows.append({"date": it["date"], "dong": it.get("dong") or "", "jibun": it.get("jibun") or "",
                     "jimok": it.get("jimok") or "", "zone": it.get("land_use") or "",
                     "area": Fact(it["area_m2"], "㎡", src.id, src.as_of, "api"),
                     "amount": Fact(it["amount_10k"], "만원", src.id, src.as_of, "api")})
    rows.sort(key=lambda r: r["date"], reverse=True)
    rows = rows[:60]
    for i, r in enumerate(rows):
        r["ppy"] = Fact.model(round(r["amount"].value / (r["area"].value / M2_PER_PY), 0), "만원/평",
                              [f"tables.land_comps[{i}].amount", f"tables.land_comps[{i}].area"], "거래금액 ÷ 토지면적(평)")
    deal.set_table("land_comps", "토지 매입 사례(국토부 토지 실거래, 지분 거래 제외)", [
        {"key": "date", "label": "계약일"}, {"key": "dong", "label": "법정동"}, {"key": "jibun", "label": "지번"},
        {"key": "jimok", "label": "지목"}, {"key": "zone", "label": "용도지역", "w": 1.3},
        {"key": "area", "label": "면적(㎡)", "fmt": ",.1f"}, {"key": "amount", "label": "거래금액(만원)", "fmt": ",.0f"},
        {"key": "ppy", "label": "평당(만원)", "fmt": ",.0f"}], rows)
    same = [(i, r) for i, r in enumerate(rows) if site_use and r["zone"] and (r["zone"] in site_use or site_use in r["zone"])]
    use = same if len(same) >= 3 else list(enumerate(rows))
    if use:
        deal.set("market.land_comps_count", Fact.model(len(rows), "건", ["tables.land_comps"]))
        deal.set("market.land_ppy_median", Fact.model(
            round(statistics.median([r["ppy"].value for _, r in use]), 0), "만원/평",
            [f"tables.land_comps[{i}].ppy" for i, _ in use],
            f"{'같은 용도지역 ' if use is same else ''}{len(use)}건 평당가 중앙값"))
        deal.set("market.land_basis", Fact.model(
            f"같은 용도지역({site_use}) {len(use)}건" if use is same else f"전체 {len(use)}건(같은 용도지역 3건 미만)",
            None, ["tables.land_comps"]))
    else:
        _blank(deal, "market.land_comps_count", "건", "토지 실거래 미수집")
        _blank(deal, "market.land_ppy_median", "만원/평", "토지 실거래 미수집(DATA_GO_KR_KEY 필요)")
        _blank(deal, "market.land_basis", None, "토지 실거래 미수집")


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


def _comps_to_deal(deal, comps: list[dict], flt: dict):
    """실거래 → 비교사례 표 + 요약값(중앙값 평당가). 계산값은 model Fact 로 입력 경로를 남긴다."""
    min_built = flt.get("min_built")
    area_rng = flt.get("area_m2", (0, 1e9))
    kws = flt.get("use_keywords") or []
    al = flt.get("area_label", "전용")
    rows = []
    for it in comps:
        if it.get("area_m2") is None or it.get("amount_10k") is None:
            continue
        if min_built and (it.get("built") or 0) < min_built:
            continue
        if not (area_rng[0] <= it["area_m2"] <= area_rng[1]):
            continue
        if kws and not any(k in (it.get("use") or "") for k in kws):
            continue
        src = it["src"]
        rows.append({"name": it["name"], "date": it["date"],
                     "area": Fact(it["area_m2"], "㎡", src.id, src.as_of, "api"),
                     "amount": Fact(it["amount_10k"], "만원", src.id, src.as_of, "api"),
                     "built": str(it.get("built") or "")})
    rows.sort(key=lambda r: r["date"], reverse=True)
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
