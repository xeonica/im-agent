"""추가 공공 API(카카오·ECOS·SGIS·DART·KOSIS·서울) — 가짜 응답으로 파서·흐름·키 가리기 확인."""
import datetime as dt
import json

import pytest

from imagent.collect import apis_ext, http
from imagent.collect.http import Client, CollectError, ApiError
from imagent.collect.orchestrator import collect
from imagent.deal import Deal
from imagent.render.pptx_builder import Builder

TS = "2026-12-01T00:00:00+0900"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def ecos_rows(name, start=202512, n=12, base=3.0):
    y, m = divmod(start, 100)
    rows = []
    for i in range(n):
        mm = m + i
        yy, mm = y + (mm - 1) // 12, (mm - 1) % 12 + 1
        rows.append({"STAT_NAME": "시장금리(월)", "ITEM_NAME1": name, "UNIT_NAME": "연%",
                     "TIME": f"{yy}{mm:02d}", "DATA_VALUE": f"{base + i * 0.01:.2f}"})
    return {"StatisticSearch": {"list_total_count": n, "row": rows}}


class Fake:
    """URL 조각 → 응답. 호출 기록(헤더 포함)을 남긴다."""

    def __init__(self, juso=False, vworld=False, wrong_ecos=False):
        self.juso, self.vworld, self.wrong_ecos = juso, vworld, wrong_ecos
        self.calls = []
        self.cache_dir = None
        self.offline = False
        self.timeout = 5

    def get(self, url, params, kind="json", retries=0, headers=None, secrets=()):
        self.calls.append({"url": url, "params": params, "headers": headers, "secrets": secrets})
        if "addrLinkApi" in url:
            if not self.juso:
                raise http.MissingKey("JUSO_KEY")
        if url.endswith("/req/address") and not self.vworld:
            raise http.MissingKey("VWORLD_KEY")
        if "search/address.json" in url:
            return {"documents": [{"x": "126.9910", "y": "37.5662", "address": {
                "address_name": "서울 중구 인현동2가 181-22", "b_code": "1114017100", "h_code": "1114055000",
                "mountain_yn": "N", "main_address_no": "181", "sub_address_no": "22",
                "region_1depth_name": "서울", "region_2depth_name": "중구", "region_3depth_name": "인현동2가"},
                "road_address": {"address_name": "서울 중구 창경궁로 1"}}]}, TS
        if "search/category.json" in url:
            return {"documents": [{"place_name": "을지로3가역 2호선", "distance": "210", "road_address_name": "서울 중구 을지로 지하 106"},
                                  {"place_name": "을지로4가역 2호선", "distance": "480", "address_name": "서울 중구 을지로4가"}]}, TS
        if "ecos.bok.or.kr" in url:
            item = url.rsplit("/", 1)[1]
            name = {"0101000": "한국은행 기준금리", "5020000": "국고채(3년)", "5050000": "국고채(10년)",
                    "7020000": "회사채(3년, AA-)", "2010000": "CD(91일)"}[item]
            if self.wrong_ecos and item == "7020000":
                name = "회사채(3년, BBB-)"
            return ecos_rows(name, base={"0101000": 2.5}.get(item, 3.0)), TS
        if "transcoord" in url:
            return {"errCd": 0, "result": {"posX": 953000.1, "posY": 1952000.2}}, TS
        if "rgeocode" in url:
            return {"errCd": 0, "result": [{"sido_cd": "11", "sgg_cd": "020", "emdong_cd": "65",
                                            "full_addr": "서울특별시 중구 을지로동"}]}, TS
        if "stats/population" in url:
            if params["year"] == dt.date.today().year - 2:
                return {"errCd": -100, "errMsg": "검색결과가 존재하지 않습니다"}, TS
            return {"errCd": 0, "result": [{"tot_ppltn": "6123", "tot_family": "3810", "tot_house": "2950",
                                            "avg_age": "48.2", "ppltn_dnsty": "4321.5", "corp_cnt": "9870",
                                            "tot_worker": "65432"}]}, TS
        if "fnlttSinglAcnt" in url:
            rows = [{"fs_div": "CFS", "account_nm": n, "thstrm_amount": v, "corp_name": "시험건설"} for n, v in
                    (("매출액", "1,234,500,000,000"), ("영업이익", "45,600,000,000"), ("당기순이익", "30,000,000,000"),
                     ("자산총계", "2,000,000,000,000"), ("부채총계", "1,200,000,000,000"), ("자본총계", "800,000,000,000"))]
            rows.append({"fs_div": "OFS", "account_nm": "매출액", "thstrm_amount": "1", "corp_name": "시험건설"})
            return {"status": "000", "list": rows}, TS
        if "kosis.kr" in url:
            return [{"C1_NM": "중구", "ITM_NM": "총인구수", "PRD_DE": "2025", "DT": "120000", "UNIT_NM": "명",
                     "TBL_NM": "주민등록인구"}], TS
        if "openapi.seoul.go.kr" in url:
            svc = url.split("/json/")[1].split("/")[0]
            return {svc: {"list_total_count": 1, "RESULT": {"CODE": "INFO-000"}, "row": [{"A": "1"}]}}, TS
        raise AssertionError(f"예상 못한 URL {url}")


@pytest.fixture
def ext_keys(monkeypatch):
    for k in ("KAKAO_REST_KEY", "BOK_ECOS_KEY", "SGIS_CONSUMER_KEY", "SGIS_CONSUMER_SECRET", "DART_KEY",
              "KOSIS_KEY", "SEOUL_DATA_KEY"):
        monkeypatch.setenv(k, f"secret-{k.lower()}-123456")
    monkeypatch.setattr(apis_ext, "sgis_token", lambda c: "tok-abcdef")
    monkeypatch.setattr(apis_ext, "dart_corp_codes", lambda c: [
        {"code": "00000001", "name": "시험건설", "stock": "000001"},
        {"code": "00000002", "name": "시험건설산업", "stock": ""}])


def test_kakao_address_makes_pnu(ext_keys):
    f = Fake()
    out, src = apis_ext.kakao_address(f, "서울 중구 인현동2가 181-22")
    assert out["pnu"] == "1114017100101810022"
    assert out["lon"] == 126.991
    k = "secret-kakao_rest_key-123456"
    assert f.calls[0]["headers"] == {"Authorization": f"KakaoAK {k}"}
    assert k in f.calls[0]["secrets"] and "query" in f.calls[0]["params"]


def test_ecos_rejects_wrong_item(ext_keys):
    res = apis_ext.rates(Fake(wrong_ecos=True), today=dt.date(2026, 12, 1))
    assert isinstance(res["corp_aa3y"], ApiError)
    assert "확인 필요" in str(res["corp_aa3y"])
    rows, src = res["ktb3y"]
    assert rows[-1]["value"] == 3.11 and src.as_of == "2026-11"
    assert "secret" not in src.url


def test_collect_uses_kakao_and_new_sources(tmp_path, ext_keys):
    d = Deal({"meta": {"deal_id": "t", "sector": "dev_office"}}, path=tmp_path / "deal.json")
    from imagent.facts import Fact
    d.add_source(__import__("imagent.facts", fromlist=["Source"]).Source(id="USER_ASSUMPTION", title="가정"))
    d.set("parties.contractor", Fact(value="시험건설", source_id="USER_ASSUMPTION", method="human"))
    st = collect(d, "서울 중구 인현동2가 181-22", client=Fake(), rtms_months=1, log=None)
    assert st["kakao_addr"] == "ok" and st["geocode"] == "ok(카카오)"
    assert d.val("site.pnu") == "1114017100101810022"
    assert d.val("site.lon") == 126.991
    assert d.val("location.nearest_station") == "을지로3가역 2호선"
    assert d.val("location.nearest_station_m") == 210
    assert d.val("location.population") == 6123 and d.val("location.stats_year") == dt.date.today().year - 3
    assert d.val("market.rate_ktb3y_pct") == 3.11 and d.val("market.rate_base_pct") == 2.61
    assert len(d.table("rates")["rows"]) == 12
    pf = d.table("party_financials")["rows"][0]
    assert pf["revenue"].value == 12345.0 and pf["debt_ratio"].value == 150.0
    assert any("여럿" in r["reason"] for r in d.review)
    assert d.validate() == []
    # 키가 없는 단계(VWorld·건축물대장 등)만 빈칸, 새 단계는 성공
    assert st["stations"] == "ok" and st["area_stats"] == "ok" and st["rates"] == "ok" and st["dart_contractor"] == "ok"


def test_without_new_keys_no_noise(tmp_path):
    d = Deal({"meta": {"deal_id": "t", "sector": "dev_office"}}, path=tmp_path / "deal.json")
    collect(d, "서울 중구 인현동2가 181-22", client=Fake(), rtms_months=1, log=None)
    reasons = " ".join(r["reason"] for r in d.review)
    for k in ("BOK_ECOS_KEY", "SGIS", "nearby"):
        assert k not in reasons
    assert d.table("rates") is None and d.table("nearby_stations") is None


def test_only_if_drops_empty_slides(tmp_path, ext_keys):
    from imagent.slide_types import load_outline
    from imagent.cli import ROOT
    ol = load_outline(ROOT / "outlines" / "development.yaml")
    empty = Deal({"meta": {"deal_id": "t"}})
    ids = [s["id"] for s in Builder(empty, ol).outline["slides"]]
    assert "rates" not in ids and "access" not in ids and "parties" not in ids
    d = Deal({"meta": {"deal_id": "t", "sector": "dev_office"}}, path=tmp_path / "deal.json")
    collect(d, "서울 중구 인현동2가 181-22", client=Fake(), rtms_months=1, log=None)
    ids = [s["id"] for s in Builder(d, ol).outline["slides"]]
    assert "rates" in ids and "access" in ids and "parties" not in ids


def test_kosis_and_seoul(ext_keys):
    rows, src = apis_ext.kosis(Fake(), "101", "DT_1B040A3", "T20", "11140")
    assert rows[0]["value"] == 120000 and src.publisher == "통계청 KOSIS"
    rows, src = apis_ext.seoul(Fake(), "SomeService", 1, 5)
    assert rows == [{"A": "1"}] and "{KEY}" in src.url


def test_client_masks_keys_in_cache_and_errors(tmp_path, monkeypatch):
    secret = "path-secret-abcdef"

    class R:
        status_code = 500
        text = f"bad key {secret}"

    c = Client(cache_dir=tmp_path)
    monkeypatch.setattr(c.session, "get", lambda *a, **k: R())
    with pytest.raises(ApiError) as e:
        c.get(f"https://example.test/api/{secret}/json", {"serviceKey": "qs-secret-123456"}, secrets=(secret,))
    assert secret not in str(e.value)

    class OK:
        status_code = 200
        text = "{}"

        def json(self):
            return {"ok": 1}

    monkeypatch.setattr(c.session, "get", lambda *a, **k: OK())
    c.get(f"https://example.test/api/{secret}/json", {"serviceKey": "qs-secret-123456"}, secrets=(secret,))
    blob = "".join(p.read_text() for p in tmp_path.glob("*.json"))
    assert secret not in blob and "qs-secret-123456" not in blob and "***" in blob


def test_dotenv(tmp_path, monkeypatch):
    p = tmp_path / ".env"
    p.write_text("# 주석\nKAKAO_REST_KEY=abc123xyz\nexport DART_KEY='q'\n", encoding="utf-8")
    monkeypatch.delenv("IMAGENT_NO_DOTENV", raising=False)
    names = http.load_dotenv(p)
    assert names == ["KAKAO_REST_KEY", "DART_KEY"]
    assert http.key("KAKAO_REST_KEY") == "abc123xyz"
    monkeypatch.setenv("IMAGENT_NO_DOTENV", "1")


def test_new_slides_render_and_check(tmp_path, ext_keys, monkeypatch):
    """새 장(교통·배후 수요, 금리 환경, 참여사 재무)이 PPT 에 들어가고 숫자 대조를 통과한다."""
    import shutil
    import imagent.cli as cli
    from pptx import Presentation
    src = cli.ROOT.parent / "deals" / "demo_office_dev" / "assumptions.yaml"
    a = yaml_load(src)
    a["parties"] = {"contractor": "시험건설"}
    (tmp_path / "assumptions.yaml").write_text(__import__("yaml").safe_dump(a, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(cli, "Client", lambda **kw: Fake())
    res = cli.run(tmp_path, "서울 중구 인현동2가 181-22", "시험", "dev_office", rtms_months=1, log=lambda *_: None)
    assert res["check"]["pass"], {k: res["check"][k] for k in ("lost", "mismatch", "unexplained")}
    parts = []
    for s in Presentation(res["pptx"]).slides:
        for sh in s.shapes:
            if sh.has_text_frame:
                parts.append(sh.text_frame.text)
            if getattr(sh, "has_table", False) and sh.has_table:
                parts += [c.text for r in sh.table.rows for c in r.cells]
    text = " ".join(parts)
    for word in ("교통·배후 수요", "금리 환경", "참여사 재무", "을지로3가역", "6,123", "시험건설"):
        assert word in text, word


def yaml_load(p):
    import yaml
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def test_dart_tries_next_same_name_company(ext_keys, monkeypatch):
    """같은 이름의 휴면 법인이 먼저 잡혀도 다음 후보에서 재무를 찾는다(시공사 '재무 없음' 오류 재현)."""
    monkeypatch.setattr(apis_ext, "dart_corp_codes", lambda c: [
        {"code": "01229727", "name": "시험건설", "stock": ""},
        {"code": "00000009", "name": "시험건설", "stock": ""}])

    class OnlySecond(Fake):
        def get(self, url, params, **kw):
            if "fnlttSinglAcnt" in url and params["corp_code"] != "00000009":
                self.calls.append({"url": url, "params": params})
                return {"status": "013", "message": "조회된 데이타가 없습니다."}, TS
            return super().get(url, params, **kw)
    f = OnlySecond()
    fin, src, corp = apis_ext.dart_financials_by_name(f, "시험건설")
    assert corp["code"] == "00000009" and fin["revenue"] == 1234500000000
    tried = [c["params"]["bsns_year"] for c in f.calls if c["params"].get("corp_code") == "01229727"]
    this = dt.date.today().year
    assert tried == [this - 1, this - 2, this - 3]


def test_dart_error_lists_years(ext_keys, monkeypatch):
    class NoData(Fake):
        def get(self, url, params, **kw):
            if "fnlttSinglAcnt" in url:
                return {"status": "013", "message": "조회된 데이타가 없습니다."}, TS
            return super().get(url, params, **kw)
    with pytest.raises(ApiError) as e:
        apis_ext.dart_financials_by_name(NoData(), "시험건설")
    this = dt.date.today().year
    assert f"{this - 1}·{this - 2}·{this - 3}년" in str(e.value) and "후보" in str(e.value)


def test_kosis_key_tolerates_quotes_and_url_encoding(monkeypatch):
    from imagent.collect import apis_ext
    monkeypatch.setenv("KOSIS_KEY", ' "abcDEF123%3D" ')
    assert apis_ext.kosis_key() == "abcDEF123="
    monkeypatch.setenv("KOSIS_KEY", "plainKey=")
    assert apis_ext.kosis_key() == "plainKey="


def test_kosis_diag_hides_key(monkeypatch):
    secret = "Zm9vYmFyYmF6cXV4MTIzNDU2Nzg5MA=="
    monkeypatch.setenv("KOSIS_KEY", f" {secret}\n")

    class R:
        status_code = 200
        text = '{"err":"11"}'

        def json(self):
            return {"err": "11", "errMsg": "유효하지 않은 인증KEY입니다."}

    class S:
        def get(self, url, params=None, timeout=None):
            assert params["apiKey"] == secret
            return R()

    class C:
        session = S()
        timeout = 5

    out = apis_ext.kosis_diag(C())
    assert secret not in repr(out)
    sh = out["key_shape"]
    assert sh["length_after_clean"] == len(secret) and sh["edge_whitespace"] and not sh["inner_whitespace"]
    assert sh["looks_base64"] and "오류 11" in out["목록(statisticsList)"]


def test_kosis_retries_with_missing_padding(monkeypatch):
    monkeypatch.setenv("KOSIS_KEY", "Zm9vYmFyYmF6cXV4MTIzNDU2Nzg5MDEyMzQ1Njc4OTA")  # 43자, 끝 '=' 빠짐
    seen = []

    class C:
        def get(self, url, params, **kw):
            seen.append(params["apiKey"])
            if params["apiKey"].endswith("="):
                return [{"C1_NM": "전체", "ITM_NM": "지수", "PRD_DE": "202611", "DT": "130.1"}], "2026-12-25T07:00:00+0900"
            return {"err": "11", "errMsg": "유효하지 않은 인증KEY입니다."}, "t"

    rows, _ = apis_ext.kosis(C(), "397", "DT_39701_A003", prd_se="M")
    assert len(seen) == 2 and seen[1] == seen[0] + "=" and rows[0]["value"] == 130.1


def test_client_does_not_cache_error_json(tmp_path, monkeypatch):
    from imagent.collect.http import Client
    c = Client(cache_dir=tmp_path)
    answers = [{"err": "11"}, [{"DT": "1"}]]

    class R:
        status_code = 200

        def __init__(self, d):
            self.d = d

        def json(self):
            return self.d

    monkeypatch.setattr(c.session, "get", lambda *a, **k: R(answers.pop(0)))
    assert c.get("https://x", {"apiKey": "a"})[0] == {"err": "11"}
    assert c.get("https://x", {"apiKey": "b"})[0] == [{"DT": "1"}]


def test_rtms_shared_cache_reuses_same_region_month(tmp_path, monkeypatch):
    """같은 지역·같은 달 실거래 응답은 딜끼리 다시 쓰고, 한도 초과(429)면 지난 보관본을 쓴다."""
    import datetime as dt
    from imagent.collect import apis
    from imagent.collect.http import ApiError
    monkeypatch.setenv("IMAGENT_SHARED_CACHE", str(tmp_path))
    monkeypatch.setenv("DATA_GO_KR_KEY", "x" * 10)
    xml = ("<response><header><resultCode>000</resultCode></header><body><items><item>"
           "<dealAmount>10,000</dealAmount><dealArea>100</dealArea><dealYear>2026</dealYear>"
           "<dealMonth>1</dealMonth><dealDay>5</dealDay><landUse>제2종일반주거</landUse></item></items></body></response>")

    class C:
        offline = False
        calls = 0
        fail = False

        def get(self, url, params, kind="json", **kw):
            C.calls += 1
            if C.fail:
                raise ApiError("HTTP 429: LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR")
            return xml, "2026-12-27T05:00:00+0900"

    monkeypatch.setattr(apis, "_kst_today", lambda: dt.date(2026, 12, 27))
    a, _ = apis.rtms(C(), "land_trade", "11710", "202601")
    b, src = apis.rtms(C(), "land_trade", "11710", "202601")
    assert C.calls == 1 and a == b and "재사용" not in src.title
    # 열흘 뒤: 닫힌 달이라도 7일이 지나 다시 부르는데 한도 초과 → 보관본 재사용, 출처에 표시
    monkeypatch.setattr(apis, "_kst_today", lambda: dt.date(2027, 1, 6))
    C.fail = True
    c2, src2 = apis.rtms(C(), "land_trade", "11710", "202601")
    assert C.calls == 2 and c2 == a and "한도 초과로 2026-12-27 조회분 재사용" in src2.title
    # 보관본이 없는 달은 그대로 오류
    with pytest.raises(ApiError):
        apis.rtms(C(), "land_trade", "11710", "202602")
