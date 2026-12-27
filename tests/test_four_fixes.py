"""회귀: 사용자 보고 네 가지 — 도로명 주소 위치, 월별 보유세(test_monthly_sector), 기존 건물 허가(test_pipeline),
층·호 거래와 음식·인물 사진."""
from __future__ import annotations

import datetime as dt

from imagent.collect import apis, orchestrator, photos
from imagent.deal import Deal
from imagent.facts import Fact, Source


# 1. 도로명 주소 --------------------------------------------------------------
def test_road_address_detection():
    for a in ("서울특별시 종로구 종로3길 17", "서울 강남구 테헤란로 152", "서울특별시 중구 세종대로 110",
              "서울 종로구 돈화문로11길 26", "서울 마포구 월드컵북로4길 5-10", "서울 중구 을지로 지하 106"):
        assert apis.is_road_address(a), a
        assert apis.parse_jibun(a).get("road") is True
        assert "dong" not in apis.parse_jibun(a)
    for a in ("서울특별시 중구 인현동2가 181-22", "서울특별시 강남구 역삼동 737", "서울 종로구 청진동 246",
              "서울 성동구 성수동2가 280", "서울 종로구 세종로 1-68"):
        assert not apis.is_road_address(a), a
        assert apis.parse_jibun(a).get("dong")


class _GeoC:
    def __init__(self): self.params = []
    def get(self, url, params, kind="json", **kw):
        self.params.append(params)
        return {"response": {"status": "OK", "result": {"point": {"x": "126.98", "y": "37.57"}}}}, "2026-12-28T08:00:00+0900"


def test_vworld_geocode_uses_road_type_for_road_address(monkeypatch):
    monkeypatch.setenv("VWORLD_KEY", "x" * 10)
    c = _GeoC()
    apis.vworld_geocode(c, "서울특별시 종로구 종로3길 17")
    apis.vworld_geocode(c, "서울특별시 종로구 청진동 246")
    assert [p["type"] for p in c.params] == ["road", "parcel"]


def test_distance_helper():
    assert abs(orchestrator._dist_m(127.0, 37.0, 127.0, 37.01) - 1112) < 5      # 위도 0.01° ≈ 1.11km


# 4. 층·호 거래·사진 ------------------------------------------------------------
def _it(btype, area, share="", floor=None, use="업무시설"):
    src = Source(id="API_RTMS_NRG_TRADE", title="t", publisher="p", as_of="2026-11", method="api")
    return {"name": use, "dong": "청진동", "area_m2": area, "amount_10k": area * 300, "date": "2026-11-01",
            "use": use, "btype": btype, "share": share, "floor": floor, "built": 2010, "src": src}


def test_office_comps_drop_unit_and_share_trades():
    d = Deal()
    d.add_source(_it("일반", 1)["src"])
    comps = [_it("일반", 5000), _it("집합", 80, floor=12), _it("집합", 120, floor=3), _it("일반", 3000, share="지분"),
             _it("", 60, floor=7), _it("일반", 1500)]
    orchestrator._comps_to_deal(d, comps, {"use_keywords": ["업무"], "area_label": "연면적"})
    rows = d.tables["comps"]["rows"]
    assert len(rows) == 2 and all(r["area"].value >= 1500 for r in rows)
    assert d.meta["comps_dropped_units"]["count"] == 4
    assert rows[0]["name"].endswith("동 전체")
    # 아파트·오피스텔 비교표(전용)는 그대로 — 호 단위가 원래 단위
    d2 = Deal()
    d2.add_source(_it("일반", 1)["src"])
    orchestrator._comps_to_deal(d2, [_it("집합", 80, floor=12)], {"area_label": "전용"})
    assert len(d2.tables["comps"]["rows"]) == 1


def test_photo_candidates_skip_generic_use_names_and_cafe_posts():
    d = Deal()
    d.meta["name"] = "역삼 오피스"
    d.set_table("comps", "c", [{"key": "name"}], [{"name": "업무(청진동) 동 전체"}, {"name": "제2종근린생활"},
                                                  {"name": "그랑서울"}])
    names = [c["name"] for c in photos.candidates(d)]
    assert "그랑서울" in names and not any("업무" in n or "근린" in n for n in names)
    assert not photos.usable_doc({"collection": "cafe", "display_sitename": "Daum카페", "doc_url": "https://cafe.daum.net/x"})
    assert not photos.usable_doc({"collection": "blog", "display_sitename": "다이닝코드", "doc_url": "https://x"})
    assert not photos.usable_doc({"collection": "blog", "display_sitename": "블로그", "doc_url": "https://cafe.naver.com/a"})
    assert photos.usable_doc({"collection": "news", "display_sitename": "뉴스", "doc_url": "https://news.example/1"})


def test_collect_road_address_dong_and_coords(monkeypatch, tmp_path):
    """도로명 주소: 법정동은 길 이름이 아니라 찾은 지번의 동, 좌표는 지번 주소로 찾고, 카카오와 300m 넘게 다르면 카카오 좌표."""
    from imagent.collect import apis_ext
    from imagent.collect.http import CollectError

    class Down:
        def get(self, *a, **k):
            raise CollectError("오프라인")

    info = {"road_address": "서울 종로구 종로3길 17", "jibun_address": "서울 종로구 청진동 246", "adm_cd": "1111012200",
            "pnu": "1111012200102460000", "dong": "청진동", "lon": 126.9790, "lat": 37.5715}
    src = Source(id="API_KAKAO_ADDR", title="카카오", publisher="카카오", as_of="2026-12-28", method="api")
    asked = []
    monkeypatch.setattr(apis, "juso_lookup", lambda c, a: (_ for _ in ()).throw(CollectError("JUSO_KEY 없음")))
    monkeypatch.setattr(apis_ext, "kakao_address", lambda c, a: (dict(info), src))

    def geo(c, a, kind=None):
        asked.append(a)
        return {"lon": 126.9895, "lat": 37.5706}, Source(id="API_VWORLD_GEO", title="v", publisher="v", as_of="2026-12-28",
                                                         method="api")
    monkeypatch.setattr(apis, "vworld_geocode", geo)
    d = Deal(path=tmp_path / "deal.json") if "path" in Deal.__init__.__code__.co_varnames else Deal()
    d.meta["sector"] = "dev_office"
    try:
        orchestrator.collect(d, "서울특별시 종로구 종로3길 17", client=Down())
    except Exception:       # 뒤쪽 수집 단계가 오프라인이라 멈춰도 앞 단계 결과만 본다
        pass
    assert d.val("site.dong") == "청진동"
    assert asked and asked[0] == "서울 종로구 청진동 246"
    assert (d.val("site.lon"), d.val("site.lat")) == (126.9790, 37.5715)
    assert any("카카오 주소 검색 좌표와" in r["reason"] for r in d.review)


def test_lease_comp_without_web_photo_uses_aerial(monkeypatch, tmp_path):
    """카페·블로그 사진만 나오면(음식·인물 사진) 버리고 사례 좌표 항공사진을 쓴다."""
    from imagent.collect import apis as A
    monkeypatch.setenv("KAKAO_REST_KEY", "x" * 10)
    d = Deal(path=tmp_path / "deal.json") if "path" in Deal.__init__.__code__.co_varnames else Deal()
    d.meta["name"] = "대상"
    d.set_table("lease_comps_map", "l", [{"key": "no"}, {"key": "address"}], [{"no": "1", "address": "서울 종로구 종로 51"}])
    d.meta["lease_comp_points"] = {"서울 종로구 종로 51": [126.98, 37.57]}
    seen = []
    def vmap(c, lon, lat, **k):
        seen.append((lon, lat))
        return b"\x89PNG", Source(id="API_VWORLD_MAP", title="m", publisher="v", as_of="2026-12-28", method="api")
    monkeypatch.setattr(A, "vworld_map", vmap)

    class C:
        def get(self, url, params, **k):
            return {"documents": [{"collection": "blog", "display_sitename": "네이버블로그", "doc_url": "https://blog.naver.com/x",
                                   "image_url": "https://x/a.jpg", "width": 900, "height": 900}]}, "2026-12-28T08:00:00+0900"
    photos.collect(d, C(), {})
    rows = d.tables["photo_cards"]["rows"]
    comp = [r for r in rows if r["kind"] == "임대 사례"][0]
    assert comp["site"].value == "브이월드 항공사진" and (126.98, 37.57) in seen
