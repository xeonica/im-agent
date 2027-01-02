"""공공 API 수집기. 각 함수는 (파싱 결과, Source) 를 돌려주고 숫자를 지어내지 않는다.

응답 필드명은 각 기관의 공개 명세 기준이다. 실제 키로 처음 돌릴 때 tests/fixtures 와
응답 모양이 다르면 여기의 필드명만 고치면 된다(파서는 없는 필드를 빈칸으로 둔다).
"""
from __future__ import annotations

import os
import re

from ..facts import Source
from .http import Client, key, xml_items, to_num, ApiError, CollectError

JUSO_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
VW_ADDR_URL = "https://api.vworld.kr/req/address"
VW_DATA = "https://api.vworld.kr/ned/data/"
VW_IMAGE_URL = "https://api.vworld.kr/req/image"
BLD_TITLE_URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
BLD_RECAP_URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrRecapTitleInfo"   # 총괄표제부(여러 동 단지)
BLD_FLOOR_URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrFlrOulnInfo"      # 층별개요(층마다 용도·면적)
ARCH_PMS_URL = "https://apis.data.go.kr/1613000/ArchPmsHubService/getApBasisOulnInfo"     # 건축인허가 기본개요
# 공공데이터포털 일시 장애 코드(서비스 지연·접속 초과·시스템 오류) — 잠깐 뒤 다시 부르면 되는 경우
TRANSIENT_CODES = ("01", "02", "04", "05", "22", "99")
RTMS = {
    "apt_trade": ("https://apis.data.go.kr/1613000/RTMSDataSvcAptTrade/getRTMSDataSvcAptTrade", "아파트 매매"),
    "apt_rent": ("https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent", "아파트 전월세"),
    "offi_trade": ("https://apis.data.go.kr/1613000/RTMSDataSvcOffiTrade/getRTMSDataSvcOffiTrade", "오피스텔 매매"),
    "nrg_trade": ("https://apis.data.go.kr/1613000/RTMSDataSvcNrgTrade/getRTMSDataSvcNrgTrade", "상업업무용 매매"),
    "land_trade": ("https://apis.data.go.kr/1613000/RTMSDataSvcLandTrade/getRTMSDataSvcLandTrade", "토지 매매"),
    "sh_trade": ("https://apis.data.go.kr/1613000/RTMSDataSvcSHTrade/getRTMSDataSvcSHTrade", "단독/다가구 매매"),
    "indu_trade": ("https://apis.data.go.kr/1613000/RTMSDataSvcInduTrade/getRTMSDataSvcInduTrade", "공장·창고 매매"),
    "silv_trade": ("https://apis.data.go.kr/1613000/RTMSDataSvcSilvTrade/getRTMSDataSvcSilvTrade", "아파트 분양권전매"),
}
REB_URL = "https://www.reb.or.kr/r-one/openapi/SttsApiTblData.do"

M2_PER_PY = 3.305785


# ------------------------------------------------------------------ 주소
_ROAD_RE = re.compile(r"^[0-9A-Za-z가-힣·]+?(대로|로|길)(\d+(번)?(가)?(길)?)?$")
_DONG_END = ("동", "가", "리", "읍", "면")
_ROAD_LIKE_DONGS = {"세종로"}          # '로'로 끝나는 법정동(도로명은 세종대로)


def is_road_address(address: str) -> bool:
    """'종로3길 17'·'테헤란로 152'처럼 도로명 + 건물번호 주소인지. 동·가·리로 끝나는 지번 주소는 아님."""
    a = " ".join((address or "").split())
    m = re.search(r"(\S+)\s+(지하\s*)?\d+(?:-\d+)?\s*$", a)
    if not m:
        return False
    tok = m.group(1)
    if tok in _ROAD_LIKE_DONGS:
        return False
    if tok.endswith(_DONG_END) and not tok.endswith("길") and not re.search(r"\d+가길$", tok):
        return False
    return bool(_ROAD_RE.match(tok))


def parse_jibun(address: str) -> dict:
    """'서울특별시 중구 인현동2가 181-22' → {sido, sigungu, dong, san, bun, ji}. 키 없이 동작.
    도로명 주소('종로3길 17')는 길 이름을 법정동으로 잘못 읽지 않게 {'raw', 'road': True} 만 돌려준다."""
    a = " ".join(address.split())
    if is_road_address(a):
        return {"raw": a, "road": True}
    m = re.search(r"(산\s*)?(\d+)(?:-(\d+))?(?:\s*번지)?\s*(?:일대|외.*)?$", a)
    if not m:
        return {"raw": a}
    head = a[:m.start()].split()
    out = {"raw": a, "san": bool(m.group(1)), "bun": int(m.group(2)), "ji": int(m.group(3) or 0)}
    if head:
        out["dong"] = head[-1]
    if len(head) >= 2:
        out["sigungu"] = head[-2]
    if len(head) >= 3:
        out["sido"] = head[0]
    return out


def make_pnu(adm_cd: str, san: bool, bun: int, ji: int) -> str:
    return f"{adm_cd}{'2' if san else '1'}{int(bun):04d}{int(ji):04d}"


def juso_lookup(c: Client, address: str) -> tuple[dict, Source]:
    data, ts = c.get(JUSO_URL, {"confmKey": key("JUSO_KEY"), "currentPage": 1, "countPerPage": 10,
                                "keyword": address, "resultType": "json"})
    common = data.get("results", {}).get("common", {})
    if common.get("errorCode") not in ("0", 0, None):
        raise ApiError(f"주소 API: {common.get('errorMessage')}")
    items = data["results"].get("juso") or []
    if not items:
        raise ApiError(f"주소 검색 결과 없음: {address}")
    j = items[0]
    out = {"road_address": j.get("roadAddr"), "jibun_address": j.get("jibunAddr"),
           "adm_cd": j.get("admCd"), "san": j.get("mtYn") == "1",
           "bun": to_num(j.get("lnbrMnnm")), "ji": to_num(j.get("lnbrSlno")) or 0,
           "sido": j.get("siNm"), "sigungu": j.get("sggNm"), "dong": j.get("emdNm"),
           "candidates": len(items)}
    out["pnu"] = make_pnu(out["adm_cd"], out["san"], out["bun"], out["ji"])
    src = Source(id="API_JUSO", title="도로명주소 검색 API", publisher="행정안전부",
                 url=JUSO_URL, retrieved_at=ts, as_of=ts[:10], method="api")
    return out, src


def vworld_geocode(c: Client, address: str, kind: str | None = None) -> tuple[dict, Source]:
    """주소 → 좌표. kind 를 비우면 도로명 주소는 'road', 지번 주소는 'parcel' 로 찾는다
    (도로명 주소를 지번으로 찾으면 길 이름 숫자를 번지로 읽어 엉뚱한 곳이 나옴)."""
    kind = kind or ("road" if is_road_address(address) else "parcel")
    data, ts = c.get(VW_ADDR_URL, {"service": "address", "request": "getcoord", "version": "2.0",
                                   "crs": "epsg:4326", "address": address, "refine": "true",
                                   "simple": "false", "format": "json", "type": kind,
                                   "key": key("VWORLD_KEY")})
    r = data.get("response", {})
    if r.get("status") != "OK":
        raise ApiError(f"지오코딩: {r.get('status')} {r.get('error')}")
    pt = r["result"]["point"]
    out = {"lon": to_num(pt["x"]), "lat": to_num(pt["y"]),
           "refined": (r.get("refined") or {}).get("text")}
    src = Source(id="API_VWORLD_GEO", title="브이월드 지오코딩 API", publisher="국토교통부 공간정보",
                 url=VW_ADDR_URL, retrieved_at=ts, as_of=ts[:10], method="api")
    return out, src


def _vw_fields(data: dict, root: str) -> list[dict]:
    blk = data.get(root) or {}
    if blk.get("resultCode") not in (None, "", "INFO-000") and not blk.get("field"):
        raise ApiError(f"브이월드 {root}: {blk.get('resultCode')} {blk.get('resultMsg')}")
    f = blk.get("field") or []
    return f if isinstance(f, list) else [f]


def _vw_params(pnu, **kw):
    p = {"key": key("VWORLD_KEY"), "pnu": pnu, "format": "json", "numOfRows": 100, "pageNo": 1}
    dom = __import__("os").environ.get("VWORLD_DOMAIN")
    if dom:
        p["domain"] = dom
    p.update(kw)
    return p


def land_characteristics(c: Client, pnu: str, year: int | None = None) -> tuple[dict, Source]:
    params = _vw_params(pnu)
    if year:
        params["stdrYear"] = year
    data, ts = c.get(VW_DATA + "getLandCharacteristics", params)
    rows = _vw_fields(data, "landCharacteristicss")
    if not rows:
        raise ApiError(f"토지특성 없음: {pnu}")
    r = sorted(rows, key=lambda x: str(x.get("stdrYear", "")))[-1]
    out = {"pnu": pnu, "jibun": r.get("mnnmSlno"), "dong": r.get("ldCodeNm"),
           "area_m2": to_num(r.get("lndpclAr")), "land_category": r.get("lndcgrCodeNm"),
           "zoning": r.get("prposArea1Nm"), "zoning2": r.get("prposArea2Nm"),
           "land_use": r.get("ladUseSittnNm"), "road_side": r.get("roadSideCodeNm"),
           "terrain": r.get("tpgrphFrmCodeNm"), "official_price": to_num(r.get("pblntfPclnd")),
           "year": r.get("stdrYear")}
    src = Source(id="API_VWORLD_LAND", title="브이월드 토지특성정보", publisher="국토교통부",
                 url=VW_DATA + "getLandCharacteristics", retrieved_at=ts,
                 as_of=f"{out['year']}-01-01" if out.get("year") else ts[:10], method="api")
    return out, src


def land_use_plan(c: Client, pnu: str) -> tuple[list[dict], Source]:
    data, ts = c.get(VW_DATA + "getLandUseAttr", _vw_params(pnu))
    rows = _vw_fields(data, "landUses")
    out = [{"pnu": pnu, "name": r.get("prposAreaDstrcCodeNm"), "code": r.get("prposAreaDstrcCode"),
            "relation": r.get("cnflcAtNm"), "registered": r.get("registDt")} for r in rows]
    src = Source(id="API_VWORLD_LANDUSE", title="브이월드 토지이용계획정보", publisher="국토교통부",
                 url=VW_DATA + "getLandUseAttr", retrieved_at=ts, as_of=ts[:10], method="api")
    return out, src


def _grade(v):
    """표제부 등급 칸: 빈칸·'0'·'해당없음' 은 기재 없음(None)."""
    v = str(v or "").strip()
    return None if v in ("", "0", "0.0", "해당없음", "-", "없음") else v


def _pos(v):
    x = to_num(v)
    return x if x else None


def transient(e: Exception) -> bool:
    """HTTP 5xx·연결 실패·일시 장애 코드면 True(다시 부를 만함). 키 오류·잘못된 요청은 False."""
    from .http import NetworkError
    if isinstance(e, NetworkError):
        return True
    m = str(e)
    return bool(re.search(r"HTTP (5\d\d|429|408)", m)) or any(re.search(rf"(:|=)\s*{c}\b", m) for c in TRANSIENT_CODES)


def with_retry(fn, *args, tries: int = 3, wait: float = 2.0, sleep=None):
    """일시 장애면 tries 번까지 간격을 늘려 다시 부른다."""
    import time
    sleep = sleep or time.sleep
    for i in range(tries):
        try:
            return fn(*args)
        except CollectError as e:
            if i == tries - 1 or not transient(e):
                raise
            sleep(wait * (i + 1))


def building_titles(c: Client, pnu: str) -> tuple[list[dict], Source]:
    """표제부. 표제부가 비어 있으면(대형 단지 등) 총괄표제부로 한 번 더 찾는다. 일시 장애는 다시 부른다."""
    out, src = with_retry(_building_titles, c, pnu, BLD_TITLE_URL)
    if out:
        return out, src
    try:
        rec, rsrc = _building_titles(c, pnu, BLD_RECAP_URL)
    except ApiError:
        return out, src
    if rec:
        rsrc.id, rsrc.title = "API_BLD_RECAP", "건축HUB 건축물대장 총괄표제부"
        return rec, rsrc
    if pnu[15:19] != "0000":            # 부속지번이면 건물이 본번 대장에 올라 있는 경우가 많다(대형 단지)
        try:
            main, msrc = _building_titles(c, pnu[:15] + "0000", BLD_TITLE_URL)
        except ApiError:
            return out, src
        if main:
            msrc.id = "API_BLD_TITLE_MAIN"
            msrc.title = f"건축HUB 건축물대장 표제부(본번 {int(pnu[11:15])} — 입력 지번은 부속지번일 수 있음)"
            for r in main:
                r["main_lot"] = True
            return main, msrc
    return out, src


def _building_titles(c: Client, pnu: str, url: str) -> tuple[list[dict], Source]:
    sigungu, bjdong = pnu[:5], pnu[5:10]
    plat = "1" if pnu[10] == "2" else "0"
    data, ts = c.get(url, {"serviceKey": key("DATA_GO_KR_KEY"), "sigunguCd": sigungu,
                                      "bjdongCd": bjdong, "platGbCd": plat, "bun": pnu[11:15],
                                      "ji": pnu[15:19], "numOfRows": 100, "pageNo": 1, "_type": "json"})
    body = (data.get("response") or {}).get("body") or {}
    header = (data.get("response") or {}).get("header") or {}
    if header.get("resultCode") not in (None, "00"):
        raise ApiError(f"건축물대장: {header.get('resultCode')} {header.get('resultMsg')}")
    items = (body.get("items") or {}) or {}
    items = items.get("item") if isinstance(items, dict) else items
    items = items or []
    if isinstance(items, dict):
        items = [items]
    out = [{"pnu": pnu, "name": i.get("bldNm") or i.get("dongNm") or "", "use": i.get("mainPurpsCdNm"),
            "structure": i.get("strctCdNm"), "plat_area": to_num(i.get("platArea")),
            "arch_area": to_num(i.get("archArea")), "tot_area": to_num(i.get("totArea")),
            "far_area": to_num(i.get("vlRatEstmTotArea")),     # 용적률 산정용 연면적(지하·주차 등 제외)
            "bcr": to_num(i.get("bcRat")), "far": to_num(i.get("vlRat")),
            "floors_above": to_num(i.get("grndFlrCnt")), "floors_below": to_num(i.get("ugrndFlrCnt")),
            "height": to_num(i.get("heit")), "approved": i.get("useAprDay"),
            "units": to_num(i.get("hoCnt")), "etc_use": (i.get("etcPurps") or "").strip(),   # 호수·기타용도(오피스텔 호당 면적)
            # 에너지·녹색건축 인증(표제부 기재값, 없으면 None)
            "energy_grade": _grade(i.get("engrGrade")), "energy_saving_pct": _pos(i.get("engrRat")),
            "epi": _pos(i.get("engrEpi")), "green_grade": _grade(i.get("gnBldGrade")),
            "green_score": _pos(i.get("gnBldCert")), "smart_grade": _grade(i.get("itgBldGrade")),
            "smart_score": _pos(i.get("itgBldCert"))} for i in items]
    src = Source(id="API_BLD_TITLE", title="건축HUB 건축물대장 표제부", publisher="국토교통부",
                 url=url, retrieved_at=ts, as_of=ts[:10], method="api")
    return out, src


def _building_floors_page(c: Client, pnu: str, page: int):
    sigungu, bjdong = pnu[:5], pnu[5:10]
    plat = "1" if pnu[10] == "2" else "0"
    data, ts = c.get(BLD_FLOOR_URL, {"serviceKey": key("DATA_GO_KR_KEY"), "sigunguCd": sigungu, "bjdongCd": bjdong,
                                     "platGbCd": plat, "bun": pnu[11:15], "ji": pnu[15:19], "numOfRows": 100,
                                     "pageNo": page, "_type": "json"})
    header = (data.get("response") or {}).get("header") or {}
    if header.get("resultCode") not in (None, "00"):
        raise ApiError(f"건축물대장 층별개요: {header.get('resultCode')} {header.get('resultMsg')}")
    body = (data.get("response") or {}).get("body") or {}
    items = body.get("items") or {}
    items = items.get("item") if isinstance(items, dict) else items
    items = items or []
    if isinstance(items, dict):
        items = [items]
    return items, int(to_num(body.get("totalCount")) or len(items)), ts


def building_floors(c: Client, pnu: str, max_pages: int = 10) -> tuple[list[dict], Source]:
    """건축물대장 층별개요: 동·층마다 주용도·기타용도·면적. 면적제외(areaExctYn=1) 행은 뺀다."""
    items, total, ts = with_retry(_building_floors_page, c, pnu, 1)
    page = 1
    while len(items) < total and page < max_pages:
        page += 1
        more, _, _ = with_retry(_building_floors_page, c, pnu, page)
        if not more:
            break
        items += more
    out, seen = [], set()
    for i in items:
        if str(i.get("areaExctYn") or "0").strip() in ("1", "Y"):
            continue
        k = (i.get("mgmBldrgstPk"), i.get("flrGbCd"), i.get("flrNo"), i.get("mainPurpsCd"), i.get("etcPurps"), i.get("area"))
        if k in seen:
            continue
        seen.add(k)
        out.append({"pnu": pnu, "bld_pk": i.get("mgmBldrgstPk") or "", "dong": (i.get("dongNm") or "").strip(),
                    "kind": (i.get("flrGbCdNm") or "").strip(), "kind_cd": str(i.get("flrGbCd") or "").strip(),
                    "floor_no": to_num(i.get("flrNo")), "floor_name": (i.get("flrNoNm") or "").strip(),
                    "use": (i.get("mainPurpsCdNm") or "").strip(), "etc_use": (i.get("etcPurps") or "").strip(),
                    "main_attached": (i.get("mainAtchGbCdNm") or "").strip(), "area": to_num(i.get("area"))})
    src = Source(id="API_BLD_FLOOR", title="건축HUB 건축물대장 층별개요", publisher="국토교통부",
                 url=BLD_FLOOR_URL, retrieved_at=ts, as_of=ts[:10], method="api")
    return out, src


def _ymd(v) -> str:
    t = re.sub(r"\D", "", str(v or ""))
    return f"{t[:4]}-{t[4:6]}-{t[6:8]}" if len(t) >= 8 and t[:4] != "0000" else ""


def _permit_rows(data, pnu_of):
    header = (data.get("response") or {}).get("header") or {}
    if header.get("resultCode") not in (None, "00"):
        raise ApiError(f"건축인허가: {header.get('resultCode')} {header.get('resultMsg')}")
    body = (data.get("response") or {}).get("body") or {}
    items = body.get("items") or {}
    items = items.get("item") if isinstance(items, dict) else items
    items = items or []
    if isinstance(items, dict):
        items = [items]
    out = [{"pnu": pnu_of(i), "name": i.get("bldNm") or "", "kind": i.get("archGbCdNm") or "",
            "use": i.get("mainPurpsCdNm") or "", "tot_area": to_num(i.get("totArea")),
            "plat_area": to_num(i.get("platArea")), "floors_above": to_num(i.get("grndFlrCnt")),
            "households": to_num(i.get("hhldCnt")), "permit": _ymd(i.get("archPmsDay")),
            "start_sched": _ymd(i.get("stcnsSchedDay")), "start": _ymd(i.get("realStcnsDay")),
            "approved": _ymd(i.get("useAprDay"))} for i in items]
    return out, int(to_num(body.get("totalCount")) or len(out))


def _arch_src(ts):
    return Source(id="API_ARCH_PMS", title="건축HUB 건축인허가 기본개요", publisher="국토교통부",
                  url=ARCH_PMS_URL, retrieved_at=ts, as_of=ts[:10], method="api")


def building_permits_dong(c: Client, sigungu: str, bjdong: str, page: int = 1):
    """법정동 전체 인허가 한 쪽(100건). 반환: (rows, src, 전체 건수)."""
    data, ts = with_retry(lambda: c.get(ARCH_PMS_URL, {"serviceKey": key("DATA_GO_KR_KEY"), "sigunguCd": sigungu,
                                                         "bjdongCd": bjdong, "numOfRows": 100, "pageNo": page,
                                                         "_type": "json"}))
    def pnu_of(i):
        plat = "2" if str(i.get("platGbCd") or "0") == "1" else "1"
        return f"{sigungu}{bjdong}{plat}{str(i.get('bun') or '0').zfill(4)}{str(i.get('ji') or '0').zfill(4)}"
    rows, total = _permit_rows(data, pnu_of)
    return rows, _arch_src(ts), total


def building_permits(c: Client, pnu: str) -> tuple[list[dict], Source]:
    """건축인허가 기본개요(건축HUB): 허가일·착공(예정)일·사용승인일·주용도·연면적. 일시 장애는 다시 부른다."""
    def call():
        data, ts = c.get(ARCH_PMS_URL, {"serviceKey": key("DATA_GO_KR_KEY"), "sigunguCd": pnu[:5],
                                        "bjdongCd": pnu[5:10], "platGbCd": "1" if pnu[10] == "2" else "0",
                                        "bun": pnu[11:15], "ji": pnu[15:19], "numOfRows": 100, "pageNo": 1,
                                        "_type": "json"})
        return data, ts
    data, ts = with_retry(call)
    out, _ = _permit_rows(data, lambda i: pnu)
    src = _arch_src(ts)
    return out, src


RTMS_SHARED_DAYS = 7      # 분석 기본값(공개 출처 없음) — 신고 기한(계약 후 30일)이 지난 달의 응답을 다시 쓰는 기간


def _rtms_shared_path(kind: str, lawd_cd: str, ymd: str):
    """딜끼리 같이 쓰는 실거래 응답 보관 위치(같은 지역·같은 달). IMAGENT_SHARED_CACHE=off 면 쓰지 않음."""
    import tempfile
    from pathlib import Path
    root = os.environ.get("IMAGENT_SHARED_CACHE") or str(Path(tempfile.gettempdir()) / "imagent_shared")
    if root.strip().lower() == "off":
        return None
    return Path(root) / "rtms" / f"{kind}_{lawd_cd}_{ymd}.json"


def _kst_today():
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=9))).date()


def _rtms_reusable(saved: dict, ymd: str, today) -> bool:
    """오늘(KST) 받은 응답은 그대로 쓰고(하루 조회 한도가 날짜 단위), 신고 기한이 지난 달(2달 전 이전)은 RTMS_SHARED_DAYS 일까지 쓴다."""
    import datetime as _dt
    try:
        got = _dt.date.fromisoformat(saved.get("day", ""))
    except ValueError:
        return False
    if got == today:
        return True
    closed = (today.year * 12 + today.month) - (int(ymd[:4]) * 12 + int(ymd[4:6])) >= 2
    return closed and 0 <= (today - got).days <= RTMS_SHARED_DAYS


def _rtms_xml(c: Client, url: str, kind: str, lawd_cd: str, ymd: str):
    """(xml, 조회 시각, 재사용 설명). 같은 지역·같은 달 응답을 딜끼리 다시 써서 하루 조회 한도를 아낀다.
    한도 초과(429)면 날짜가 지난 보관본이라도 쓰고 그 사실을 출처 이름에 남긴다."""
    import json as _json
    sp = _rtms_shared_path(kind, lawd_cd, ymd)
    saved = None
    if sp and sp.exists() and not getattr(c, "offline", False):
        try:
            saved = _json.loads(sp.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            saved = None
    today = _kst_today()
    if saved and _rtms_reusable(saved, ymd, today):
        return saved["xml"], saved["retrieved_at"], None
    try:
        xml, ts = c.get(url, {"serviceKey": key("DATA_GO_KR_KEY"), "LAWD_CD": lawd_cd, "DEAL_YMD": ymd,
                              "numOfRows": 1000, "pageNo": 1}, kind="xml")
        xml_items(xml)                  # 오류 응답은 보관하지 않음
    except ApiError as e:
        limited = "429" in str(e) or "LIMITED_NUMBER" in str(e)
        if limited and saved:
            return saved["xml"], saved["retrieved_at"], f"하루 조회 한도 초과로 {saved.get('day')} 조회분 재사용"
        raise
    if sp and not getattr(c, "offline", False):
        try:
            sp.parent.mkdir(parents=True, exist_ok=True)
            sp.write_text(_json.dumps({"day": today.isoformat(), "retrieved_at": ts, "xml": xml},
                                      ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return xml, ts, None


def rtms(c: Client, kind: str, lawd_cd: str, ymd: str) -> tuple[list[dict], Source]:
    url, label = RTMS[kind]
    xml, ts, reused = _rtms_xml(c, url, kind, lawd_cd, ymd)
    items = xml_items(xml)
    out = []
    for i in items:
        if (i.get("cdealType") or "").strip() == "O":       # 해제된 거래 제외
            continue
        area = to_num(i.get("excluUseAr") or i.get("buildingAr") or i.get("dealArea") or i.get("totalFloorAr"))
        amount = to_num(i.get("dealAmount") or i.get("deposit"))   # 만원(전월세는 보증금)
        out.append({"name": i.get("aptNm") or i.get("offiNm") or i.get("buildingUse") or i.get("houseType") or "",
                    "dong": i.get("umdNm"), "jibun": i.get("jibun"),
                    "area_m2": area, "amount_10k": amount,
                    "date": f"{i.get('dealYear')}-{int(to_num(i.get('dealMonth')) or 0):02d}-{int(to_num(i.get('dealDay')) or 0):02d}",
                    "floor": to_num(i.get("floor")), "built": to_num(i.get("buildYear")),
                    "use": (i.get("buildingUse") or "").strip(),
                    "plottage_m2": to_num(i.get("plottageAr")), "land_use": (i.get("landUse") or "").strip(),
                    "btype": (i.get("buildingType") or "").strip(), "jimok": (i.get("jimok") or "").strip(),
                    "house_type": (i.get("houseType") or "").strip(),                 # 단독/다가구 매매: 단독·다가구
                    "share": (i.get("shareDealingType") or "").strip(),
                    "own": (i.get("ownershipGbn") or "").strip(),          # 분양권전매: 분(분양권)·입(입주권)
                    "monthly_10k": to_num(i.get("monthlyRent")) if kind.endswith("_rent") else None})
    src = Source(id=f"API_RTMS_{kind.upper()}", title=f"국토교통부 실거래가 ({label})" + (f" — {reused}" if reused else ""),
                 publisher="국토교통부",
                 url=url, retrieved_at=ts, as_of=f"{ymd[:4]}-{ymd[4:]}", method="api")
    return out, src


def vworld_map(c: Client, lon: float, lat: float, zoom: int = 17, size=(1024, 640),
               basemap: str = "GRAPHIC") -> tuple[bytes, Source]:
    """브이월드 정적 지도. basemap: GRAPHIC(배경지도) 또는 PHOTO(항공사진)."""
    data, ts = c.get(VW_IMAGE_URL, {"service": "image", "request": "getmap", "key": key("VWORLD_KEY"),
                                    "format": "png", "basemap": basemap, "center": f"{lon},{lat}",
                                    "crs": "epsg:4326", "zoom": zoom, "size": f"{size[0]},{size[1]}",
                                    "marker": "on"}, kind="bytes")
    if not data[:4] == b"\x89PNG":
        raise ApiError("지도 이미지가 PNG 가 아님(키·도메인 확인)")
    photo = basemap.startswith("PHOTO")
    src = Source(id="API_VWORLD_PHOTO" if photo else "API_VWORLD_MAP",
                 title="브이월드 항공사진" if photo else "브이월드 배경지도", publisher="국토교통부",
                 url=VW_IMAGE_URL, retrieved_at=ts, as_of=ts[:10], method="api")
    return data, src


def reb_stat(c: Client, statbl_id: str, cycle: str = "QY", period: str | None = None) -> tuple[list[dict], Source]:
    """R-ONE 통계표. statbl_id(통계표 ID)는 R-ONE 사이트에서 확인해 config 에 넣는다."""
    p = {"KEY": key("REB_KEY"), "Type": "json", "STATBL_ID": statbl_id, "DTACYCLE_CD": cycle,
         "pIndex": 1, "pSize": 1000}
    if period:
        p["WRTTIME_IDTFR_ID"] = period
    data, ts = c.get(REB_URL, p)
    blocks = data.get("SttsApiTblData") or []
    rows = []
    for b in blocks:
        rows.extend(b.get("row") or [])
    if not rows:
        raise ApiError(f"R-ONE 통계 없음: {statbl_id}")
    out = [{"region": r.get("CLS_NM"), "item": r.get("ITM_NM"), "period": r.get("WRTTIME_DESC"),
            "value": to_num(r.get("DTA_VAL")), "unit": r.get("UI_NM")} for r in rows]
    src = Source(id=f"API_REB_{statbl_id}", title=f"한국부동산원 R-ONE 통계 {statbl_id}", publisher="한국부동산원",
                 url=REB_URL, retrieved_at=ts, as_of=ts[:10], method="api")
    return out, src
