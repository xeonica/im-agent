import io

from PIL import Image

from imagent.collect import photos
from imagent.deal import Deal
from imagent.facts import Fact, Source


def _jpeg(w=640, h=480, color=(120, 140, 160)):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "JPEG")
    return buf.getvalue()


class FakeClient:
    """이미지 검색은 이름마다 결과 2건(첫 건은 막힌 원본), 내려받기는 정해 둔 바이트."""

    def __init__(self):
        self.calls = []

    def get(self, url, params, kind="json", retries=2, headers=None, secrets=()):
        self.calls.append(url)
        if url == photos.KAKAO_IMG_URL:
            q = params["query"]
            if "없는" in q:
                return {"documents": []}, "2026-12-25T07:00:00+0900"
            return {"documents": [
                {"image_url": "https://blocked.example/a.jpg", "thumbnail_url": "https://t1/a.jpg",
                 "width": 800, "height": 600, "display_sitename": "블로그", "doc_url": "https://blog.example/1"},
                {"image_url": "https://ok.example/b.jpg", "thumbnail_url": "https://t1/b.jpg",
                 "width": 1200, "height": 900, "display_sitename": "뉴스", "doc_url": "https://news.example/2"},
                {"image_url": "https://x/c.jpg", "width": 900, "height": 900,
                 "display_sitename": "YouTube", "doc_url": "https://youtube.com/x"}]}, "2026-12-25T07:00:00+0900"
        if "blocked" in url:
            raise photos_err()
        return _jpeg(1600, 900), "2026-12-25T07:00:00+0900"


def photos_err():
    from imagent.collect.http import ApiError
    return ApiError("HTTP 403")


def _deal(tmp_path):
    d = Deal(path=tmp_path / "deal.json")
    d.meta["name"] = "테스트 오피스"
    d.add_source(Source(id="API_X", title="t", method="api"))
    d.set("site.road_address", Fact("서울특별시 강남구 테헤란로 152", None, "API_X", None, "api"))
    d.set_table("comps", "실거래", [], [{"name": "래미안 A"}, {"name": "래미안 A"}, {"name": "없는 단지"}])
    d.set_table("lease_comps_map", "임대", [], [{"no": "1", "address": "강남구 테헤란로 1"},
                                                {"no": "-", "address": "반경 안 없음"}])
    return d


def test_candidates_order_and_dedupe(tmp_path):
    c = photos.candidates(_deal(tmp_path))
    assert [x["kind"] for x in c] == ["대상지", "실거래 사례", "실거래 사례", "임대 사례"]
    assert [x["name"] for x in c][:2] == ["테스트 오피스", "래미안 A"]
    assert c[1]["query"] == "강남구 래미안 A"


def test_collect_saves_photos_with_sources(tmp_path, monkeypatch):
    monkeypatch.setenv("KAKAO_REST_KEY", "test")
    d = _deal(tmp_path)
    st = {}
    photos.collect(d, FakeClient(), st)
    assert st["photos"] == "ok(웹 3 + 항공 0 / 4장)"
    rows = d.table("photo_cards")["rows"]
    assert rows[0]["site"].value == "뉴스" and rows[2]["site"].is_blank          # 막힌 원본은 건너뛰고, 없는 단지는 빈칸
    f = d.get("images.photo_1")
    assert f.value == "assets/photo_1.jpg" and f.source_id == "WEB_PHOTO_1"
    im = Image.open(tmp_path / "assets" / "photo_1.jpg")
    assert im.width == photos.OUT_W                                               # 폭을 줄여 저장
    src = d.ledger.get("WEB_PHOTO_1") if hasattr(d.ledger, "get") else None
    assert src is None or src.url == "https://news.example/2"
    assert d.val("market.photo_count") == 3
    assert any(r.get("kind") == "사진" for r in d.review)


def test_collect_without_key_is_noop(tmp_path, monkeypatch):
    monkeypatch.delenv("KAKAO_REST_KEY", raising=False)
    d = _deal(tmp_path)
    st = {}
    photos.collect(d, FakeClient(), st)
    assert "KAKAO_REST_KEY" in st["photos"] and d.table("photo_cards") is None


def test_photo_slide_renders_cards(tmp_path, monkeypatch):
    from pptx import Presentation
    from imagent.render.check import check
    from imagent.render.pptx_builder import build_pptx
    monkeypatch.setenv("KAKAO_REST_KEY", "test")
    d = _deal(tmp_path)
    photos.collect(d, FakeClient(), {})
    out = tmp_path / "o.pptx"
    outline = {"chapters": ["시장"], "slides": [{"id": "photo_compare_t", "type": "content", "chapter": "시장",
                                                "title": "사례 사진 비교",
                                                "rows": [[{"kind": "photos", "table": "photo_cards", "n": 4}]]}]}
    out = build_pptx(d, outline, out)
    rep = check(out, deal=d)
    assert rep["mismatch"] == [] and rep["lost"] == []
    prs = Presentation(out)
    s = prs.slides[0]
    s = next(sl for sl in prs.slides if any(sh.shape_type == 13 for sh in sl.shapes))
    pics = [sh for sh in s.shapes if sh.shape_type == 13]
    assert len(pics) == 3
    texts = " ".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame)
    assert "사진 자리" in texts and "래미안 A" in texts and "사진: 뉴스" in texts


class AerialClient(FakeClient):
    def get(self, url, params, kind="json", retries=2, headers=None, secrets=()):
        from imagent.collect.apis import VW_IMAGE_URL
        if url == VW_IMAGE_URL:
            self.basemap = params["basemap"]
            buf = io.BytesIO()
            Image.new("RGB", (90, 60), (30, 90, 30)).save(buf, "PNG")
            return buf.getvalue(), "2026-12-26T04:00:00+0900"
        return super().get(url, params, kind, retries, headers, secrets)


def test_site_card_uses_aerial_photo_first(tmp_path, monkeypatch):
    monkeypatch.setenv("VWORLD_KEY", "v")
    monkeypatch.delenv("KAKAO_REST_KEY", raising=False)
    d = _deal(tmp_path)
    d.set("site.lon", Fact(127.03, None, "API_X", None, "api"))
    d.set("site.lat", Fact(37.50, None, "API_X", None, "api"))
    c, st = AerialClient(), {}
    photos.collect(d, c, st)
    assert c.basemap == "PHOTO"
    f = d.get("images.photo_1")
    assert f.value == "assets/aerial_1.png" and f.source_id == "API_VWORLD_PHOTO"
    rows = d.table("photo_cards")["rows"]
    assert rows[0]["site"].value == "브이월드 항공사진" and rows[1]["site"].is_blank   # 카카오 키 없으면 사례는 사진 자리
    assert d.val("market.photo_count") == 1
    monkeypatch.setenv("KAKAO_REST_KEY", "k")                     # 키가 있으면 사례는 웹 사진, 대상지는 그대로 항공사진
    d2 = _deal(tmp_path)
    d2.set("site.lon", Fact(127.03, None, "API_X", None, "api"))
    d2.set("site.lat", Fact(37.50, None, "API_X", None, "api"))
    st2 = {}
    photos.collect(d2, AerialClient(), st2)
    assert d2.get("images.photo_1").source_id == "API_VWORLD_PHOTO" and d2.get("images.photo_2").source_id == "WEB_PHOTO_2"
    assert st2["photos"].startswith("ok(웹 2 + 항공 1")


def test_search_drops_tourism_and_food_sites(monkeypatch):
    from imagent.collect import photos as _p
    docs = [{"display_sitename": "서울시 공식 관광 웹사이트", "doc_url": "https://korean.visitseoul.net/x"},
            {"display_sitename": "다이닝코드", "doc_url": "https://www.diningcode.com/x"},
            {"display_sitename": "네이버블로그", "doc_url": "https://blog.naver.com/x"},     # 블로그도 뺌(음식·인물 사진)
            {"display_sitename": "한국경제", "doc_url": "https://www.hankyung.com/x", "collection": "news"}]
    monkeypatch.setattr(_p, "_kakao", lambda c, url, params: ({"documents": docs}, "2026-12-26"))
    got, _ = _p.search(None, "q")
    assert [d["display_sitename"] for d in got] == ["한국경제"]
