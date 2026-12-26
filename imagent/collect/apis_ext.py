"""추가 공공 API — 카카오 로컬, 한국은행 ECOS, 통계지리정보(SGIS), OpenDART, KOSIS, 서울 열린데이터.

원칙은 apis.py 와 같다. 숫자를 지어내지 않고, 응답에 없는 값은 빈칸(None)으로 돌려준다.
요청 주소·필드명은 각 기관의 공개 명세 기준이다. 처음 실제 키로 돌릴 때 응답 모양이 다르면
여기 필드명만 고치면 된다. 항목 코드가 기대와 다른 응답이 오면(예: ECOS 항목명이 다름) 값을 쓰지 않고
ApiError 로 막아서 엉뚱한 숫자가 IM 에 들어가지 않게 한다.

키는 모두 환경변수(http.KEYS)에서 읽고, URL 경로에 들어가는 키는 secrets 로 넘겨 캐시·오류에서 가린다.
"""
from __future__ import annotations

import time

import datetime as dt
import io
import json
import zipfile
import xml.etree.ElementTree as ET

from ..facts import Source
from .http import Client, key, to_num, ApiError
from .apis import make_pnu

# ------------------------------------------------------------------ 카카오 로컬
KAKAO_ADDR_URL = "https://dapi.kakao.com/v2/local/search/address.json"
KAKAO_CAT_URL = "https://dapi.kakao.com/v2/local/search/category.json"


def _kakao(c: Client, url: str, params: dict):
    k = key("KAKAO_REST_KEY")
    return c.get(url, params, headers={"Authorization": f"KakaoAK {k}"}, secrets=(k,))


def kakao_address(c: Client, address: str) -> tuple[dict, Source]:
    """주소 → 법정동코드(b_code)·지번·좌표. JUSO_KEY 가 없을 때 주소→PNU 를 대신한다."""
    data, ts = _kakao(c, KAKAO_ADDR_URL, {"query": address, "analyze_type": "similar", "size": 10})
    docs = data.get("documents") or []
    if not docs:
        raise ApiError(f"카카오 주소 검색 결과 없음: {address}")
    d = docs[0]
    a = d.get("address") or {}
    r = d.get("road_address") or {}
    out = {"road_address": r.get("address_name"), "jibun_address": a.get("address_name"),
           "adm_cd": a.get("b_code") or None, "h_code": a.get("h_code") or None,
           "san": a.get("mountain_yn") == "Y", "bun": to_num(a.get("main_address_no")),
           "ji": to_num(a.get("sub_address_no")) or 0,
           "sido": a.get("region_1depth_name"), "sigungu": a.get("region_2depth_name"),
           "dong": a.get("region_3depth_name"),
           "lon": to_num(d.get("x")), "lat": to_num(d.get("y")), "candidates": len(docs)}
    out["pnu"] = (make_pnu(out["adm_cd"], out["san"], out["bun"], out["ji"])
                  if out["adm_cd"] and out["bun"] else None)
    src = Source(id="API_KAKAO_ADDR", title="카카오 로컬 주소 검색 API", publisher="카카오",
                 url=KAKAO_ADDR_URL, retrieved_at=ts, as_of=ts[:10], method="api")
    return out, src


def kakao_nearby(c: Client, lon: float, lat: float, category: str = "SW8", radius: int = 1500,
                 size: int = 5) -> tuple[list[dict], Source]:
    """좌표 반경 안 카테고리 장소(기본 SW8 지하철역)를 거리순으로. 거리 단위 m."""
    data, ts = _kakao(c, KAKAO_CAT_URL, {"category_group_code": category, "x": lon, "y": lat,
                                         "radius": radius, "sort": "distance", "size": size})
    out = [{"name": d.get("place_name"), "distance_m": to_num(d.get("distance")),
            "address": d.get("road_address_name") or d.get("address_name")}
           for d in (data.get("documents") or [])]
    src = Source(id=f"API_KAKAO_{category}", title=f"카카오 로컬 카테고리 검색({category})", publisher="카카오",
                 url=KAKAO_CAT_URL, retrieved_at=ts, as_of=ts[:10], method="api")
    return out, src


# ------------------------------------------------------------------ 한국은행 ECOS
ECOS_URL = "https://ecos.bok.or.kr/api/StatisticSearch"
# 이름: (통계표 코드, 주기, 항목 코드, 표시 이름, 응답 항목명에 있어야 할 글자)
RATE_SERIES = {
    "base": ("722Y001", "M", "0101000", "한국은행 기준금리", "기준금리"),
    "ktb3y": ("721Y001", "M", "5020000", "국고채(3년)", "국고채(3년)"),
    "ktb10y": ("721Y001", "M", "5050000", "국고채(10년)", "국고채(10년)"),
    "corp_aa3y": ("721Y001", "M", "7020000", "회사채(3년, AA-)", "AA-"),
    "cd91": ("721Y001", "M", "2010000", "CD(91일)", "CD"),
    # 예금은행 대출금리(신규취급액 기준) 주택담보대출 — 항목명이 다르면 오류로 빠지고 나머지 금리는 그대로
    "mortgage": ("121Y006", "M", "BECBLA0302", "주택담보대출(예금은행 신규취급)", "주택담보"),
}
OPTIONAL_RATES = ("mortgage",)      # 못 받아도 검토 메모에 남기지 않는 금리(중도금 금리 추정용)


def ecos_series(c: Client, stat: str, cycle: str, item: str, start: str, end: str,
                expect: str | None = None) -> tuple[list[dict], Source]:
    k = key("BOK_ECOS_KEY")
    url = f"{ECOS_URL}/{k}/json/kr/1/1000/{stat}/{cycle}/{start}/{end}/{item}"
    data, ts = c.get(url, {}, secrets=(k,))
    if "RESULT" in data:
        raise ApiError(f"ECOS {stat}/{item}: {data['RESULT'].get('CODE')} {data['RESULT'].get('MESSAGE')}")
    rows = (data.get("StatisticSearch") or {}).get("row") or []
    if not rows:
        raise ApiError(f"ECOS {stat}/{item}: 자료 없음")
    if expect and not all(expect in (r.get("ITEM_NAME1") or "") for r in rows):
        raise ApiError(f"ECOS {stat}/{item}: 항목명 '{rows[0].get('ITEM_NAME1')}' 이 기대('{expect}')와 다름 — 항목 코드 확인 필요")
    out = [{"time": r.get("TIME"), "value": to_num(r.get("DATA_VALUE")), "unit": r.get("UNIT_NAME"),
            "item": r.get("ITEM_NAME1")} for r in rows]
    src = Source(id=f"API_ECOS_{stat}_{item}", title=f"한국은행 ECOS {rows[0].get('STAT_NAME', stat)}",
                 publisher="한국은행", url=f"{ECOS_URL}/{{KEY}}/json/kr/…/{stat}/{cycle}/{start}/{end}/{item}",
                 retrieved_at=ts, as_of=_ym(out[-1]["time"]), method="api")
    return out, src


def _ym(t: str | None) -> str | None:
    if not t:
        return None
    t = str(t)
    return f"{t[:4]}-{t[4:6]}" if len(t) >= 6 else t


def rates(c: Client, months: int = 13, today: dt.date | None = None) -> dict:
    """RATE_SERIES 를 월별로. {이름: (rows, src) 또는 Exception}."""
    today = today or dt.date.today()
    end = today.strftime("%Y%m")
    y, m = today.year, today.month - months
    while m <= 0:
        y, m = y - 1, m + 12
    start = f"{y}{m:02d}"
    res = {}
    for name, (stat, cyc, item, _label, expect) in RATE_SERIES.items():
        try:
            res[name] = ecos_series(c, stat, cyc, item, start, end, expect)
        except Exception as e:  # noqa: BLE001 — 계열별로 따로 실패 기록
            res[name] = e
    return res


# ------------------------------------------------------------------ 통계지리정보(SGIS)
SGIS = "https://sgisapi.kostat.go.kr/OpenAPI3"


def _sgis_check(data: dict, what: str):
    if str(data.get("errCd", "0")) not in ("0", ""):
        raise ApiError(f"SGIS {what}: {data.get('errCd')} {data.get('errMsg')}")
    return data.get("result")


def sgis_token(c: Client) -> str:
    """접근 토큰(4시간 내외 유효). 캐시하지 않는다."""
    ck, cs = key("SGIS_CONSUMER_KEY"), key("SGIS_CONSUMER_SECRET")
    plain = Client(cache_dir=None, offline=c.offline, timeout=c.timeout)
    data, _ = plain.get(f"{SGIS}/auth/authentication.json", {"consumer_key": ck, "consumer_secret": cs})
    r = _sgis_check(data, "인증") or {}
    tok = r.get("accessToken")
    if not tok:
        raise ApiError("SGIS 인증 토큰 없음")
    return tok


def sgis_area_stats(c: Client, lon: float, lat: float, years: list[int] | None = None,
                    token: str | None = None) -> tuple[dict, Source]:
    """좌표가 속한 행정동의 총조사 주요지표(인구·가구·주택·사업체·종사자)."""
    tok = token or sgis_token(c)
    t, _ = c.get(f"{SGIS}/transformation/transcoord.json",
                 {"accessToken": tok, "src": 4326, "dst": 5179, "posX": lon, "posY": lat})
    if str(t.get("errCd")) == "-401":          # 인증 정보 없음 — 막 받은 토큰이 아직 안 먹을 때가 있어 새 토큰으로 한 번 더
        time.sleep(1.0)
        tok = sgis_token(c)
        t, _ = c.get(f"{SGIS}/transformation/transcoord.json",
                     {"accessToken": tok, "src": 4326, "dst": 5179, "posX": lon, "posY": lat})
    xy = _sgis_check(t, "좌표변환") or {}
    g, _ = c.get(f"{SGIS}/addr/rgeocode.json",
                 {"accessToken": tok, "x_coor": xy.get("posX"), "y_coor": xy.get("posY"), "addr_type": 20})
    rg = (_sgis_check(g, "행정동 찾기") or [{}])[0]
    adm = f"{rg.get('sido_cd', '')}{rg.get('sgg_cd', '')}{rg.get('emdong_cd', '')}"
    if len(adm) < 7:
        raise ApiError("SGIS 행정동 코드 없음")
    this = dt.date.today().year
    last = None
    for yr in (years or [this - 2, this - 3, this - 4]):
        p, ts = c.get(f"{SGIS}/stats/population.json", {"accessToken": tok, "year": yr, "adm_cd": adm,
                                                         "low_search": 0})
        try:
            rows = _sgis_check(p, "총조사 주요지표") or []
        except ApiError as e:
            last = e
            continue
        if rows:
            r = rows[0]
            out = {"adm_cd": adm, "adm_nm": rg.get("full_addr") or r.get("adm_nm"), "year": yr,
                   "population": to_num(r.get("tot_ppltn")), "households": to_num(r.get("tot_family")),
                   "houses": to_num(r.get("tot_house")), "avg_age": to_num(r.get("avg_age")),
                   "density": to_num(r.get("ppltn_dnsty")), "businesses": to_num(r.get("corp_cnt")),
                   "workers": to_num(r.get("tot_worker"))}
            src = Source(id=f"API_SGIS_POP_{yr}", title=f"통계지리정보서비스 총조사 주요지표({yr})",
                         publisher="통계청", url=f"{SGIS}/stats/population.json", retrieved_at=ts,
                         as_of=f"{yr}-11-01", method="api",
                         note="행정동 단위, 총조사 기준시점 11월 1일")
            if out["workers"] is None or out["businesses"] is None:
                comp = sgis_company(c, tok, adm, this)
                if comp:
                    out["company_year"] = comp["year"]
                    out["workers"] = out["workers"] if out["workers"] is not None else comp["workers"]
                    out["businesses"] = out["businesses"] if out["businesses"] is not None else comp["businesses"]
                    src.note += f"; 사업체·종사자 수는 전국사업체조사({comp['year']}, SGIS company.json)"
            return out, src
    raise ApiError(f"SGIS 총조사 주요지표 없음({adm}): {last or ''}")


def sgis_company(c: Client, tok: str, adm: str, this: int) -> dict | None:
    """총조사 주요지표에 종사자·사업체가 비면 전국사업체조사(SGIS stats/company.json)에서 채운다."""
    for yr in (this - 2, this - 3, this - 4, this - 5):
        try:
            p, _ = c.get(f"{SGIS}/stats/company.json", {"accessToken": tok, "year": yr, "adm_cd": adm, "low_search": 0})
            rows = _sgis_check(p, "사업체 통계") or []
        except Exception:  # noqa: BLE001 — 다음 연도로
            continue
        if rows and (to_num(rows[0].get("tot_worker")) is not None or to_num(rows[0].get("corp_cnt")) is not None):
            return {"year": yr, "workers": to_num(rows[0].get("tot_worker")), "businesses": to_num(rows[0].get("corp_cnt"))}
    return None


# ------------------------------------------------------------------ OpenDART
DART = "https://opendart.fss.or.kr/api"
DART_ACCOUNTS = {"매출액": "revenue", "영업이익": "op_income", "당기순이익": "net_income",
                 "자산총계": "assets", "부채총계": "liabilities", "자본총계": "equity"}


def _dart_check(data: dict, what: str):
    st = str(data.get("status", ""))
    if st not in ("000", ""):
        raise ApiError(f"DART {what}: {st} {data.get('message')}")


def dart_corp_codes(c: Client) -> list[dict]:
    """전체 고유번호 목록(약 10만 개). 캐시 폴더에 이름·코드만 따로 보관한다."""
    cp = (c.cache_dir / "dart_corp_codes.json") if c.cache_dir else None
    if cp and cp.exists():
        return json.loads(cp.read_text(encoding="utf-8"))
    k = key("DART_KEY")
    plain = Client(cache_dir=None, offline=c.offline, timeout=60)
    raw, _ = plain.get(f"{DART}/corpCode.xml", {"crtfc_key": k}, kind="bytes")
    if raw[:2] != b"PK":
        raise ApiError("DART 고유번호 파일이 zip 이 아님(키 확인)")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        xml = z.read(z.namelist()[0])
    root = ET.fromstring(xml)
    out = [{"code": e.findtext("corp_code"), "name": (e.findtext("corp_name") or "").strip(),
            "stock": (e.findtext("stock_code") or "").strip()} for e in root.iter("list")]
    if cp:
        cp.parent.mkdir(parents=True, exist_ok=True)
        cp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def dart_find(c: Client, name: str, limit: int = 5) -> list[dict]:
    """회사 이름 → 후보. 정확히 같은 이름, 상장사 순으로."""
    n = name.replace("(주)", "").replace("주식회사", "").strip()
    rows = [r for r in dart_corp_codes(c) if n and n in r["name"]]
    rows.sort(key=lambda r: (r["name"] != n, not r["stock"], len(r["name"])))
    return rows[:limit]


def dart_financials(c: Client, corp_code: str, years: list[int] | None = None) -> tuple[dict, Source]:
    """사업보고서 주요계정(연결 우선, 없으면 별도). 금액 단위 원."""
    k = key("DART_KEY")
    this = dt.date.today().year
    last = None
    tried = []
    for yr in (years or [this - 1, this - 2, this - 3]):
        tried.append(yr)
        data, ts = c.get(f"{DART}/fnlttSinglAcnt.json", {"crtfc_key": k, "corp_code": corp_code,
                                                         "bsns_year": yr, "reprt_code": "11011"})
        try:
            _dart_check(data, f"재무 {yr}")
        except ApiError as e:
            last = e
            continue
        rows = data.get("list") or []
        basis = "CFS" if any(r.get("fs_div") == "CFS" for r in rows) else "OFS"
        out = {"year": yr, "basis": "연결" if basis == "CFS" else "별도", "corp_name": None}
        for r in rows:
            if r.get("fs_div") != basis:
                continue
            nm = (r.get("account_nm") or "").replace(" ", "")
            for label, field in DART_ACCOUNTS.items():
                if nm.startswith(label) and field not in out:
                    out[field] = to_num(r.get("thstrm_amount"))
            out["corp_name"] = out["corp_name"] or r.get("corp_name")
        src = Source(id=f"API_DART_{corp_code}_{yr}", title=f"OpenDART 단일회사 주요계정({yr} 사업보고서)",
                     publisher="금융감독원", url=f"{DART}/fnlttSinglAcnt.json", retrieved_at=ts,
                     as_of=f"{yr}-12-31", method="api")
        return out, src
    raise ApiError(f"DART 재무 없음({corp_code}, {'·'.join(str(y) for y in tried)}년 사업보고서): {last or ''}")


def dart_financials_by_name(c: Client, name: str, max_candidates: int = 5) -> tuple[dict, Source, dict]:
    """회사 이름 → 재무. 같은 이름의 법인(휴면·청산 법인 포함)이 여럿일 수 있어 후보를 차례로 시도한다."""
    cands = dart_find(c, name, limit=max_candidates)
    if not cands:
        raise ApiError(f"DART 에 '{name}' 회사가 없음")
    errs = []
    for corp in cands:
        try:
            fin, src = dart_financials(c, corp["code"])
            return fin, src, corp
        except ApiError as e:
            errs.append(f"{corp['name']}({corp['code']}): {e}")
    raise ApiError(f"DART 재무 없음 — 후보 {len(cands)}곳 모두 사업보고서 재무 없음: " + " / ".join(errs))


def dart_company(c: Client, corp_code: str) -> tuple[dict, Source]:
    data, ts = c.get(f"{DART}/company.json", {"crtfc_key": key("DART_KEY"), "corp_code": corp_code})
    _dart_check(data, "기업개황")
    out = {k: data.get(k) for k in ("corp_name", "ceo_nm", "corp_cls", "stock_code", "adres", "est_dt",
                                    "induty_code", "hm_url")}
    src = Source(id=f"API_DART_CO_{corp_code}", title="OpenDART 기업개황", publisher="금융감독원",
                 url=f"{DART}/company.json", retrieved_at=ts, as_of=ts[:10], method="api")
    return out, src


# ------------------------------------------------------------------ KOSIS·서울 열린데이터(범용)
KOSIS_URL = "https://kosis.kr/openapi/Param/statisticsParameterData.do"


def kosis_key() -> str:
    """KOSIS 인증키. 따옴표로 감싸 붙였거나 주소창에서 URL 인코딩된 채(%3D 등) 복사한 값도 원래 키로 되돌린다."""
    from urllib.parse import unquote
    k = key("KOSIS_KEY").strip().strip("'\"").strip()
    return unquote(k) if "%" in k else k


def _kosis_padded(k: str) -> str:
    """끝의 '='가 빠진 base64 키면 자리 채움을 붙인 값(아니면 그대로)."""
    import re as _re
    if _re.fullmatch(r"[A-Za-z0-9+/]+", k) and len(k) % 4:
        return k + "=" * (-len(k) % 4)
    return k


def kosis(c: Client, org_id: str, tbl_id: str, itm_id: str = "ALL", obj_l1: str = "ALL",
          prd_se: str = "Y", recent: int = 1, **more) -> tuple[list[dict], Source]:
    """KOSIS 통계표 조회. 통계표·항목·분류 코드는 KOSIS 화면의 'OpenAPI' 버튼에서 확인한다."""
    p = {"method": "getList", "apiKey": kosis_key(), "orgId": org_id, "tblId": tbl_id,
         "itmId": itm_id, "objL1": obj_l1, "prdSe": prd_se, "newEstPrdCnt": recent,
         "format": "json", "jsonVD": "Y", **more}
    data, ts = c.get(KOSIS_URL, p)
    if isinstance(data, dict) and str(data.get("err")) == "11" and _kosis_padded(p["apiKey"]) != p["apiKey"]:
        # 화면에서 더블클릭으로 복사하면 끝의 '='가 빠진다 — base64 자리 채움을 붙여 한 번 더
        data, ts = c.get(KOSIS_URL, {**p, "apiKey": _kosis_padded(p["apiKey"])})
    if isinstance(data, dict) and data.get("err"):
        hint = (" — Vercel KOSIS_KEY 값(앞뒤 공백·따옴표 없이, KOSIS 공유서비스 OpenAPI 인증키) 확인"
                if str(data.get("err")) == "11" else "")
        raise ApiError(f"KOSIS {tbl_id}: {data.get('err')} {data.get('errMsg')}{hint}")
    rows = data if isinstance(data, list) else []
    out = [{"region": r.get("C1_NM"), "item": r.get("ITM_NM"), "period": r.get("PRD_DE"),
            "value": to_num(r.get("DT")), "unit": r.get("UNIT_NM"), "table": r.get("TBL_NM")} for r in rows]
    src = Source(id=f"API_KOSIS_{tbl_id}", title=f"KOSIS {(rows[0].get('TBL_NM') if rows else tbl_id)}",
                 publisher="통계청 KOSIS", url=KOSIS_URL, retrieved_at=ts, as_of=ts[:10], method="api")
    return out, src


KOSIS_LIST_URL = "https://kosis.kr/openapi/statisticsList.do"


def kosis_key_shape(raw: str) -> dict:
    """키 값은 보이지 않고 모양만: 길이, 들어 있는 글자 종류, 가운데 공백·줄바꿈, 따옴표·% 여부."""
    import re as _re
    kinds = [n for n, pat in (("영문 대문자", "[A-Z]"), ("영문 소문자", "[a-z]"), ("숫자", "[0-9]"),
                              ("=", "="), ("+", "[+]"), ("/", "/"), ("%", "%"))
             if _re.search(pat, raw)]
    other = sorted({ch for ch in raw if not _re.match(r"[A-Za-z0-9=+/%]", ch)} - {" ", "\n", "\r", "\t", "'", '"'})
    return {"length": len(raw), "length_after_clean": len(kosis_key()), "chars": kinds,
            "other_char_count": len(other), "inner_whitespace": bool(_re.search(r"\s", raw.strip())),
            "edge_whitespace": raw != raw.strip(), "quotes": any(q in raw for q in "'\""),
            "looks_base64": bool(_re.fullmatch(r"[A-Za-z0-9+/]+=*", kosis_key()))}


def kosis_diag(c: Client) -> dict:
    """서버에서 같은 키로 가장 단순한 목록 호출과 공사비지수 호출을 해 보고 오류 코드만 돌려준다(키는 가림)."""
    import os
    raw = os.environ.get("KOSIS_KEY", "")
    out = {"key_set": bool(raw.strip()), "region": os.environ.get("VERCEL_REGION", "")}
    if not raw.strip():
        return out
    out["key_shape"] = kosis_key_shape(raw)
    k = kosis_key()
    tries = {
        "목록(statisticsList)": (KOSIS_LIST_URL, {"method": "getList", "apiKey": k, "vwCd": "MT_ZTITLE",
                                                "parentListId": "", "format": "json", "jsonVD": "Y"}),
        "공사비지수(statisticsParameterData)": (KOSIS_URL, {"method": "getList", "apiKey": k, "orgId": "397",
                                                "tblId": "DT_39701_A003", "itmId": "ALL", "objL1": "ALL",
                                                "prdSe": "M", "newEstPrdCnt": 1, "format": "json", "jsonVD": "Y"}),
    }
    if _kosis_padded(k) != k:
        pk = _kosis_padded(k)
        out["key_shape"]["padding_missing"] = True
        tries["목록(끝 '=' 붙여서)"] = (KOSIS_LIST_URL, {**tries["목록(statisticsList)"][1], "apiKey": pk})
    for name, (url, p) in tries.items():
        try:
            r = c.session.get(url, params=p, timeout=c.timeout)
            try:
                d = r.json()
            except ValueError:
                d = None
            if isinstance(d, dict) and d.get("err"):
                out[name] = f"HTTP {r.status_code}, 오류 {d.get('err')} {d.get('errMsg', '')}".strip()
            elif isinstance(d, list):
                out[name] = f"HTTP {r.status_code}, ok({len(d)}행)"
            else:
                body = r.text[:120].replace(k, "***")
                out[name] = f"HTTP {r.status_code}, 형식 다름: {body}"
        except Exception as e:  # noqa: BLE001 — 진단이라 그대로 보고
            out[name] = f"연결 실패: {str(e).replace(k, '***')[:160]}"
    return out


SEOUL_URL = "http://openapi.seoul.go.kr:8088"


def seoul(c: Client, service: str, start: int = 1, end: int = 1000, *args) -> tuple[list[dict], Source]:
    """서울 열린데이터광장 데이터셋. service 는 데이터셋 화면의 '서비스명'(예: 실거래가 데이터셋)."""
    k = key("SEOUL_DATA_KEY")
    tail = "/".join(str(a) for a in args)
    url = f"{SEOUL_URL}/{k}/json/{service}/{start}/{end}" + (f"/{tail}" if tail else "")
    data, ts = c.get(url, {}, secrets=(k,))
    if "RESULT" in data and service not in data:
        raise ApiError(f"서울 열린데이터 {service}: {data['RESULT'].get('CODE')} {data['RESULT'].get('MESSAGE')}")
    blk = data.get(service) or {}
    res = blk.get("RESULT") or {}
    if res.get("CODE") not in (None, "INFO-000"):
        raise ApiError(f"서울 열린데이터 {service}: {res.get('CODE')} {res.get('MESSAGE')}")
    src = Source(id=f"API_SEOUL_{service}", title=f"서울 열린데이터광장 {service}", publisher="서울특별시",
                 url=f"{SEOUL_URL}/{{KEY}}/json/{service}", retrieved_at=ts, as_of=ts[:10], method="api")
    return blk.get("row") or [], src
