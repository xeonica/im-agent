"""공공 API 수집기. 각 함수는 (파싱 결과, Source) 를 돌려주고 숫자를 지어내지 않는다.

응답 필드명은 각 기관의 공개 명세 기준이다. 실제 키로 처음 돌릴 때 tests/fixtures 와
응답 모양이 다르면 여기의 필드명만 고치면 된다(파서는 없는 필드를 빈칸으로 둔다).
"""
from __future__ import annotations

import re

from ..facts import Source
from .http import Client, key, xml_items, to_num, ApiError

JUSO_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
VW_ADDR_URL = "https://api.vworld.kr/req/address"
VW_DATA = "https://api.vworld.kr/ned/data/"
VW_IMAGE_URL = "https://api.vworld.kr/req/image"
BLD_TITLE_URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
BLD_RECAP_URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrRecapTitleInfo"   # 총괄표제부(여러 동 단지)
RTMS = {
    "apt_trade": ("https://apis.data.go.kr/1613000/RTMSDataSvcAptTrade/getRTMSDataSvcAptTrade", "아파트 매매"),
    "apt_rent": ("https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent", "아파트 전월세"),
    "offi_trade": ("https://apis.data.go.kr/1613000/RTMSDataSvcOffiTrade/getRTMSDataSvcOffiTrade", "오피스텔 매매"),
    "nrg_trade": ("https://apis.data.go.kr/1613000/RTMSDataSvcNrgTrade/getRTMSDataSvcNrgTrade", "상업업무용 매매"),
    "land_trade": ("https://apis.data.go.kr/1613000/RTMSDataSvcLandTrade/getRTMSDataSvcLandTrade", "토지 매매"),
}
REB_URL = "https://www.reb.or.kr/r-one/openapi/SttsApiTblData.do"

M2_PER_PY = 3.305785


# ------------------------------------------------------------------ 주소
def parse_jibun(address: str) -> dict:
    """'서울특별시 중구 인현동2가 181-22' → {sido, sigungu, dong, san, bun, ji}. 키 없이 동작."""
    a = " ".join(address.split())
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


def vworld_geocode(c: Client, address: str) -> tuple[dict, Source]:
    data, ts = c.get(VW_ADDR_URL, {"service": "address", "request": "getcoord", "version": "2.0",
                                   "crs": "epsg:4326", "address": address, "refine": "true",
                                   "simple": "false", "format": "json", "type": "parcel",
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


def building_titles(c: Client, pnu: str) -> tuple[list[dict], Source]:
    """표제부. 표제부가 비어 있으면(대형 단지 등) 총괄표제부로 한 번 더 찾는다."""
    out, src = _building_titles(c, pnu, BLD_TITLE_URL)
    if out:
        return out, src
    try:
        rec, rsrc = _building_titles(c, pnu, BLD_RECAP_URL)
    except ApiError:
        return out, src
    if rec:
        rsrc.id, rsrc.title = "API_BLD_RECAP", "건축HUB 건축물대장 총괄표제부"
        return rec, rsrc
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
            # 에너지·녹색건축 인증(표제부 기재값, 없으면 None)
            "energy_grade": _grade(i.get("engrGrade")), "energy_saving_pct": _pos(i.get("engrRat")),
            "epi": _pos(i.get("engrEpi")), "green_grade": _grade(i.get("gnBldGrade")),
            "green_score": _pos(i.get("gnBldCert")), "smart_grade": _grade(i.get("itgBldGrade")),
            "smart_score": _pos(i.get("itgBldCert"))} for i in items]
    src = Source(id="API_BLD_TITLE", title="건축HUB 건축물대장 표제부", publisher="국토교통부",
                 url=url, retrieved_at=ts, as_of=ts[:10], method="api")
    return out, src


def rtms(c: Client, kind: str, lawd_cd: str, ymd: str) -> tuple[list[dict], Source]:
    url, label = RTMS[kind]
    xml, ts = c.get(url, {"serviceKey": key("DATA_GO_KR_KEY"), "LAWD_CD": lawd_cd, "DEAL_YMD": ymd,
                          "numOfRows": 1000, "pageNo": 1}, kind="xml")
    items = xml_items(xml)
    out = []
    for i in items:
        if (i.get("cdealType") or "").strip() == "O":       # 해제된 거래 제외
            continue
        area = to_num(i.get("excluUseAr") or i.get("buildingAr") or i.get("dealArea"))
        amount = to_num(i.get("dealAmount"))                 # 만원
        out.append({"name": i.get("aptNm") or i.get("offiNm") or i.get("buildingUse") or "",
                    "dong": i.get("umdNm"), "jibun": i.get("jibun"),
                    "area_m2": area, "amount_10k": amount,
                    "date": f"{i.get('dealYear')}-{int(to_num(i.get('dealMonth')) or 0):02d}-{int(to_num(i.get('dealDay')) or 0):02d}",
                    "floor": to_num(i.get("floor")), "built": to_num(i.get("buildYear")),
                    "use": (i.get("buildingUse") or "").strip(),
                    "plottage_m2": to_num(i.get("plottageAr")), "land_use": (i.get("landUse") or "").strip(),
                    "btype": (i.get("buildingType") or "").strip(), "jimok": (i.get("jimok") or "").strip(),
                    "share": (i.get("shareDealingType") or "").strip()})
    src = Source(id=f"API_RTMS_{kind.upper()}", title=f"국토교통부 실거래가 ({label})", publisher="국토교통부",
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
