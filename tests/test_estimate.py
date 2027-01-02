"""공사비 템플릿 계산·추정값·임대안내문 파서·웹 수집기 테스트."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli  # noqa: E402
from imagent.cost import costcalc  # noqa: E402
from imagent.collect import leasing, leasing_web  # noqa: E402
from imagent.deal import Deal  # noqa: E402
from imagent.estimate import estimator  # noqa: E402


# ── 공사비: 사용자 템플릿 예시(29,000㎡ 대형청사, 공기 49개월, 착공까지 6개월, 별도공사 23억, 인허가 3억) 재현
def test_detailed_matches_template_example():
    r = costcalc.detailed(29000, "대형청사", 49, 6, extra_won=2.3e9, permit_won=3e8, escalation_pct=3.0)  # 템플릿 예시는 3%
    assert r["sub"] == pytest.approx(44_942_402_000, abs=1)
    assert r["gov"] == pytest.approx(26_604_513_000, abs=1)
    assert r["direct"] == pytest.approx(79_608_658_065.53, rel=1e-9)
    assert r["contract"] == pytest.approx(107_332_113_467.87, rel=1e-8)      # 도급공사비 1,073.32억
    assert r["total_ex_vat"] == pytest.approx(120_339_135_885.44, rel=1e-8)  # 총공사비 1,203.39억
    assert r["est_amount"] == pytest.approx(123_828_988_891.34, rel=1e-8)


def test_rough_matches_template_example(tmp_path, monkeypatch):
    # 템플릿 예시는 템플릿 지수 끝 달(2026.09) 기준 — 자동 갱신분(KOSIS 새 달)은 빼고 비교
    monkeypatch.setattr(costcalc, "INDEX_AUTO", tmp_path / "none.yaml")
    monkeypatch.setattr(costcalc, "_index_live", {})
    r = costcalc.rough(20000, 9000, "업무시설(오피스)", 49, 6, extra_won=2.3e9, permit_won=3e8, escalation_pct=3.0)  # 템플릿 예시는 3%
    assert r["unit_above"] == pytest.approx(2_030_438.998, rel=1e-6)
    assert r["direct"] == pytest.approx(67_926_352_486.88, rel=1e-8)
    assert r["total_ex_vat"] == pytest.approx(76_273_643_668.45, rel=1e-8)


def test_duration_formula_matches_template():
    d = costcalc.duration("other", 29000, 20, 5, 1148.66762477865)
    assert d["work_days"] == pytest.approx(1415.4182, abs=1e-3)
    assert d["months"] == 49


# ── 추정값: 사용자 값이 우선, 추정값은 출처·확인 필요 표시
def _office_deal(tmp_path, drop):
    src = ROOT / "deals" / "demo_office_dev"
    d = tmp_path / "deal"
    shutil.copytree(src, d, ignore=shutil.ignore_patterns("out", "cache"))
    a = yaml.safe_load((d / "assumptions.yaml").read_text(encoding="utf-8"))
    for k in drop:
        a["assumptions"][k] = None
    (d / "assumptions.yaml").write_text(yaml.safe_dump(a, allow_unicode=True), encoding="utf-8")
    return d


def test_estimator_fills_blanks_and_user_wins(tmp_path):
    d = _office_deal(tmp_path, ["construction_ppy", "design_ppy", "pf_rate_pct", "equity", "pf_a"])
    res = cli.run(d, "서울특별시 중구 세종대로 1", None, "dev_office", collect_data=False, log=lambda *a: None)
    deal = Deal.load(d / "deal.json")
    est = deal.meta["estimates"]["filled"]
    for k in ("construction_ppy", "design_ppy", "pf_rate_pct", "equity", "pf_a"):
        assert k in est
        f = deal.get(f"estimates.{k}")
        assert f.status == "review" and f.note.startswith("추정 — 확인 필요")
    # 사용자가 넣은 값은 추정하지 않음
    assert "occupancy_pct" not in est and "rent_ppy" not in est
    assert deal.get("model_inputs.construction_ppy").value == deal.get("estimates.construction_ppy").value
    assert res["model"]["missing"] == [] and res["check"]["pass"]


def test_no_estimate_flag_keeps_blanks(tmp_path):
    d = _office_deal(tmp_path, ["pf_rate_pct"])
    res = cli.run(d, "서울특별시 중구 세종대로 1", None, "dev_office", collect_data=False, estimate=False,
                  log=lambda *a: None)
    assert "pf_rate_pct" in res["model"]["missing"]


def test_office_rent_from_research_flyers(tmp_path):
    d = _office_deal(tmp_path, ["rent_ppy", "mgmt_ppy"])
    cli.run(d, "서울특별시 강남구 테헤란로 152", None, "dev_office", collect_data=False, log=lambda *a: None)
    deal = Deal.load(d / "deal.json")
    f = deal.get("estimates.rent_ppy")
    assert f.source_id == "LEASING_FLYERS_2026_12" and f.value == leasing.zone_stats("GBD")["rent_ppy"]


def test_leasing_dataset_is_december_without_contacts():
    import re
    assert leasing.SOURCE["as_of"] == "2026-12" and leasing.DATASET.name == "office_leasing_2026-12.csv"
    txt = leasing.DATASET.read_text(encoding="utf-8")
    assert not re.search(r"@|\b01[016789][-. ]?\d{3,4}[-. ]?\d{4}\b", txt)
    assert len(leasing.load()) > 150


def test_small_zone_sample_falls_back_to_previous_month():
    cur = leasing.zone_stats("BBD")
    stats, src = leasing.zone_stats_latest("BBD")
    if cur and cur["n"] < leasing.MIN_N:
        assert src is leasing.PREV_SOURCE and stats["n"] >= leasing.MIN_N
    stats, src = leasing.zone_stats_latest("CBD")
    assert src is leasing.SOURCE and stats["n"] >= leasing.MIN_N


def test_rent_only_flyer_uses_stated_deposit_rule():
    txt = ("• 보증금: 임대료 X 10개월\n-----\n**주소**\n서울특별시 중구 을지로5길 26\n연면적 27,302.60m²\n"
           "**임대료/3.3 m² 관리비/3.3 m²**\n181,000 64,000\n-----\n**주소**\n서울특별시 중구 세종대로9길 42\n"
           "**임대료/3.3 m² 관리비/3.3 m²**\n- 공실 없음 -\n연면적 27,302.60m²\n")
    recs = leasing.parse_rent_pages(txt, "t")
    assert [(r["address"], r["rent_won_py"], r["mgmt_won_py"], r["deposit_won_py"]) for r in recs] == \
        [("서울 중구 을지로5길 26", 181000, 64000, 1810000)]
    assert leasing.parse_rent_pages(txt.replace("• 보증금: 임대료 X 10개월", ""), "t") == []


def test_region():
    assert estimator.region_of("서울특별시 중구 을지로 1")["office"] == "CBD"
    assert estimator.region_of("경기도 성남시 분당구")["price_region"] == "수도권"


# ── 임대안내문 파서: 개인정보 제거, 세 숫자 관계, 위치 단서
FLYER = """
CBD 오피스
서울특별시 중구 세종대로 100   담당 홍길동 hong@example.com 010-1234-5678
층 임대면적 전용면적 보증금 임대료 관리비
12F 500.00 250.00 1,500,000 150,000 50,000 즉시
11F 500.00 250.00 1,400,000 140,000 50,000 협의
서울 강남구 테헤란로 200
5F 300 150 1,200,000 120,000 45,000
연락처 02-555-1234 지번 123,456 789,000 1,000
"""


def test_parse_flyer_scrubs_contacts_and_reads_triples():
    recs = leasing.parse_text(FLYER, "fixture")
    assert [(r["rent_won_py"], r["zone"]) for r in recs] == [(150000, "CBD"), (140000, "CBD"), (120000, "GBD")]
    assert "hong@example.com" not in leasing.scrub(FLYER) and "010-1234-5678" not in leasing.scrub(FLYER)
    b = leasing.by_building(recs)
    assert {x["address"] for x in b} == {"서울 중구 세종대로 100", "서울 강남구 테헤란로 200"}


# ── 웹 수집기: 가짜 fetcher 로 robots·링크 고르기·PDF 처리
class FakeFetcher:
    def __init__(self, pages, robots="User-agent: *\nDisallow: /private\n"):
        self.pages, self.robots, self.calls = pages, robots, []

    def get(self, url, use_robots=True):
        self.calls.append(url)
        if url.endswith("/robots.txt"):
            return self.robots.encode()
        if "/private" in url:
            raise PermissionError("robots")
        return self.pages[url]


def test_find_documents_filters_hosts_and_login():
    html = ('<a href="/r/office_q3.pdf">오피스 마켓 리포트</a><a href="https://evil.example/x.pdf">x</a>'
            '<a href="/login?next=/r/a.pdf">로그인</a><a href="mailto:a@b.c">메일</a>')
    docs = leasing_web.find_documents({"url": "https://research.example.com/list"}, html)
    assert [d["url"] for d in docs] == ["https://research.example.com/r/office_q3.pdf"]


def test_crawl_with_fake_fetcher(tmp_path):
    src = tmp_path / "sources.yaml"
    src.write_text(yaml.safe_dump({"sources": [
        {"id": "a", "name": "A리서치", "rank": 1, "url": "https://a.example/list"},
        {"id": "b", "name": "B", "rank": 2, "url": "https://b.example/list"}]}, allow_unicode=True), encoding="utf-8")
    f = FakeFetcher({"https://a.example/list": b'<a href="/f.pdf">Office</a>'})
    rep = leasing_web.crawl(tmp_path / "out", src, fetcher=f, log=lambda *a: None)
    ids = [s["id"] for s in rep["sources"]]
    assert ids == ["a", "b"]                      # rank 순서
    assert rep["sources"][1]["errors"]            # 목록 없는 출처는 기록 후 건너뜀
    assert (tmp_path / "out" / "crawl_report.json").exists()


def test_market_notes():
    t = "2026년 3분기 GBD 공실률은 1.2%로 하락. 문의 test@x.com"
    n = leasing_web.market_notes(t, "r")
    assert n and n[0]["zone"] == "GBD" and n[0]["value"] == "1.2"


def test_crawl_follows_nav_menu_and_download_links(tmp_path):
    """민성식 홈페이지처럼 첫 화면 메뉴('임대안내문 다운로드') 뒤에 안내문 목록이 있고, 링크에 .pdf 가 없는 경우."""
    src = tmp_path / "sources.yaml"
    src.write_text(yaml.safe_dump({"sources": [
        {"id": "m", "name": "M", "rank": 1, "url": "https://m.example/", "nav_text": "임대안내문 다운로드",
         "download_pattern": "download", "follow_detail": True}]}, allow_unicode=True), encoding="utf-8")
    f = FakeFetcher({
        "https://m.example/": '<a href="/login">로그인</a><a href="/board/lease">임대안내문 다운로드</a>'.encode(),
        "https://m.example/board/lease": b'<a href="/download?id=1">2026.12</a><a href="/download?id=2">x</a>',
        "https://m.example/download?id=1": b"%PDF-1.4 fake",
        "https://m.example/download?id=2": b"<html>not a pdf</html>",
    })
    rep = leasing_web.crawl(tmp_path / "out", src, fetcher=f, log=lambda *a: None)
    row = rep["sources"][0]
    assert "https://m.example/board/lease" in f.calls and "https://m.example/login" not in f.calls
    assert row["docs"] == 1 and any("PDF 아님" in e for e in row["errors"])


@pytest.mark.skipif(not leasing_web.ocr_available(), reason="tesseract 없음")
def test_image_pdf_is_read_by_ocr(tmp_path):
    from PIL import Image, ImageDraw, ImageFont
    import glob
    fonts = glob.glob("/usr/share/fonts/**/*Nanum*Gothic*.ttf", recursive=True) + \
        glob.glob("/usr/share/fonts/**/FreeSans.ttf", recursive=True) + glob.glob("/usr/share/fonts/**/DejaVuSans.ttf", recursive=True)
    if not fonts:
        pytest.skip("글꼴 없음")
    img = Image.new("RGB", (1600, 400), "white")
    ImageDraw.Draw(img).text((40, 120), "GBD rent 135,000 KRW", font=ImageFont.truetype(fonts[0], 72), fill="black")
    pdf = tmp_path / "img.pdf"
    img.save(pdf, "PDF", resolution=200)
    out = tmp_path / "img.txt"
    assert leasing_web.pdf_to_text(pdf, out)
    t = out.read_text(encoding="utf-8")
    assert t.startswith("[OCR]") and "135,000" in t


def test_vacancy_uses_newest_quarter_and_auto_update(tmp_path, monkeypatch):
    from imagent.estimate import estimator
    monkeypatch.setattr(estimator, "VACANCY_AUTO", tmp_path / "vac.yaml")
    v, sid, label, _ = estimator.vacancy_latest("GBD")
    assert sid == "NEWMARK_OFFICE_2026_Q3" and v == 2.7 and label == "2026년 3분기"   # 2분기 JLL보다 최신
    text = "2026년 4분기 서울 오피스 마켓\nCBD 권역 공실률은 6.1%로 하락, GBD 공실률 2.0%, 여의도권역 공실률 2.2%"
    assert leasing_web.report_period(text) == ("2026-12", "2026년 4분기")
    src = {"id": "x_research", "name": "X리서치", "url": "https://x.example"}
    assert leasing_web.update_vacancy(text, src, "q4.pdf", log=lambda *a: None)
    assert not leasing_web.update_vacancy(text, src, "q4.pdf", log=lambda *a: None)      # 같은 분기 중복 안 함
    v, sid, label, pub = estimator.vacancy_latest("GBD")
    assert (v, label, pub) == (2.0, "2026년 4분기", "X리서치") and sid.startswith("AUTO_X_RESEARCH")
    assert leasing_web.vacancy_from_text("CBD 공실률 7%") == {"CBD": 7.0}


def test_cost_index_auto_refresh(tmp_path, monkeypatch):
    from imagent.cost import costcalc
    from imagent.collect import apis_ext
    monkeypatch.setattr(costcalc, "INDEX_AUTO", tmp_path / "ix.yaml")
    monkeypatch.setattr(costcalc, "_index_live", {})
    last_ym, _ = costcalc.index_value()
    y, m = map(int, last_ym.split("."))
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    per = f"{ny}{nm:02d}"
    rows = [{"region": "비주거용건물", "item": "지수", "period": per, "value": 140.1},
            {"region": "주거용건물", "item": "지수", "period": per, "value": 138.2},
            {"region": "토목", "item": "지수", "period": per, "value": 150.0},
            {"region": "비주거용건물", "item": "지수", "period": last_ym.replace(".", ""), "value": 1.0}]
    monkeypatch.setattr(apis_ext, "kosis", lambda c, *a, **k: (rows, None))
    new = costcalc.refresh_index(None, save=True)
    assert new == [f"{ny}.{nm:02d}"]
    assert costcalc.index_value() == (f"{ny}.{nm:02d}", 140.1)
    assert costcalc.index_value(last_ym)[1] != 1.0                     # 템플릿 달은 덮어쓰지 않음
    assert (tmp_path / "ix.yaml").exists()
    r = costcalc.rough(1000, 200, next(iter(costcalc.data()["unit_prices"])), 24)
    assert r["index_ym"] == f"{ny}.{nm:02d}"


def test_sgis_workers_fallback_to_company_stats(monkeypatch):
    """총조사에 종사자가 비면 사업체조사에서 최신 연도부터 찾는다. 기준 날짜를 2026-12-25로 고정한다
    (연도 후보가 오늘 날짜에서 나오므로, 고정하지 않으면 해가 바뀔 때 기대 연도가 달라짐)."""
    import datetime as _dt
    import types
    from imagent.collect import apis_ext

    class _D(_dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 25)
    monkeypatch.setattr(apis_ext, "dt", types.SimpleNamespace(**{**vars(_dt), "date": _D}))

    class C:
        offline, timeout = False, 5
        def get(self, url, params, **k):
            if "transcoord" in url:
                return {"errCd": 0, "result": {"posX": 1, "posY": 2}}, "t"
            if "rgeocode" in url:
                return {"errCd": 0, "result": [{"sido_cd": "11", "sgg_cd": "230", "emdong_cd": "510", "full_addr": "역삼1동"}]}, "t"
            if "population" in url:
                return {"errCd": 0, "result": [{"tot_ppltn": "30000", "tot_worker": None, "corp_cnt": None}]}, "2026-12-25"
            if "company" in url:
                if params["year"] == 2024:
                    return {"errCd": "-100", "errMsg": "없음"}, "t"
                return {"errCd": 0, "result": [{"tot_worker": "210000", "corp_cnt": "9000"}]}, "t"
            raise AssertionError(url)
    out, src = apis_ext.sgis_area_stats(C(), 127.0, 37.5, years=[2024], token="tok")
    assert out["workers"] == 210000 and out["businesses"] == 9000 and out["company_year"] == 2023
    assert "전국사업체조사(2023" in src.note


def test_seoul_far_ordinance_and_design_defaults(tmp_path):
    """M2·M3: 서울은 조례 용적률(역사도심 상업 별도), 설계안이 없으면 지하비율·평형 분석 기본값으로 세대수·공사비까지."""
    from pathlib import Path as _P
    from imagent import cli as _cli
    from imagent.deal import Deal as _D
    from imagent.facts import Fact as _F, Source as _S
    d = tmp_path / "d"
    d.mkdir()
    deal = _D({"meta": {"deal_id": "t"}}, path=d / "deal.json")
    deal.add_source(_S(id="API_LAND", title="t", method="api"))
    deal.set_table("parcels", "필지", [{"key": "zoning", "label": "z"}, {"key": "area", "label": "a"}],
                   [{"zoning": _F("일반상업지역", None, "API_LAND", "2026", "api"),
                     "area": _F(5000.0, "㎡", "API_LAND", "2026", "api")}])
    deal.set("site.parcels_area_m2", _F.model(5000.0, "㎡", ["tables.parcels[0].area"], "t"))
    deal.set("market.land_ppy_median", _F.model(30000, "만원/평", [], "t"))
    deal.save(d / "deal.json")
    res = _cli.run(d, "서울특별시 중구 인현동2가 181-99", "t", "dev_residential", collect_data=False, log=lambda *a: None)
    deal = _D.load(d / "deal.json")
    e = lambda k: deal.get(f"estimates.{k}")  # noqa: E731
    assert e("far_pct").value == 600 and e("far_pct").source_id == "SEOUL_FAR_ORDINANCE"
    assert e("below_ratio_pct").source_id == "NOTICE_GFA_SAMPLES" and e("below_ratio_pct").value == 76.2
    assert e("area_small_m2").value == 112.0
    assert "기본 지하비율 30%" in e("floors_below").note
    assert e("units_small").value == int(5000 * 6 / 112.0)
    assert res["model"]["missing"] == [] and res["check"]["pass"]
    assert any(r["kind"] == "용적률 확인" for r in deal.review)


def test_far_outside_seoul_uses_national_cap():
    from imagent.deal import Deal as _D
    from imagent.facts import Fact as _F, Source as _S
    from imagent.estimate import estimator as _E
    from imagent.model import pfv_runner as _R
    deal = _D({"meta": {"deal_id": "t", "address": "경기도 성남시 분당구 정자동 1"}})
    deal.add_source(_S(id="API_LAND", title="t", method="api"))
    deal.set_table("parcels", "필지", [{"key": "zoning", "label": "z"}, {"key": "area", "label": "a"}],
                   [{"zoning": _F("일반상업지역", None, "API_LAND", "2026", "api"),
                     "area": _F(100.0, "㎡", "API_LAND", "2026", "api")}])
    est = _E.Estimator(deal, _R.COMMON, "office")
    est.far_legal()
    assert deal.get("estimates.far_pct").value == 1300 and deal.get("estimates.far_pct").source_id == "LAW_FAR_LIMIT"


def test_sale_downside_and_bep(tmp_path):
    """M4: HUG 지역별 초기분양률 하방 시나리오와 손익분기 분양률(사업이익 0)."""
    from imagent import cli as _cli
    from imagent.deal import Deal as _D
    from imagent.facts import Fact as _F, Source as _S
    from imagent.model import housing_pfv, pfv_dev
    d = tmp_path / "d"
    d.mkdir()
    deal = _D({"meta": {"deal_id": "t"}}, path=d / "deal.json")
    deal.add_source(_S(id="API_LAND", title="t", method="api"))
    deal.set_table("parcels", "필지", [{"key": "zoning", "label": "z"}, {"key": "area", "label": "a"}],
                   [{"zoning": _F("일반상업지역", None, "API_LAND", "2026", "api"),
                     "area": _F(5000.0, "㎡", "API_LAND", "2026", "api")}])
    deal.set("site.parcels_area_m2", _F.model(5000.0, "㎡", ["tables.parcels[0].area"], "t"))
    deal.set("market.land_ppy_median", _F.model(10000, "만원/평", [], "t"))
    deal.save(d / "deal.json")
    res = _cli.run(d, "서울특별시 중구 인현동2가 181-99", "t", "dev_residential", collect_data=False, log=lambda *a: None)
    deal = _D.load(d / "deal.json")
    t = deal.table("sale_downside")
    assert t and t["rows"][0]["case"].startswith("기준") and res["check"]["pass"]
    labels = [r["case"] for r in t["rows"]]
    assert any("최저 지역" in x for x in labels)
    bep = deal.get("returns.bep_sale_rate_pct")
    if not bep.is_blank:
        p = dict(deal.meta.get("model_params") or {})
        row = next(r for r in t["rows"] if r["case"] == "손익분기 분양률")
        assert abs(row["profit"].value) < 5        # 사업이익 ≈ 0
        assert deal.get("returns.bep_sale_margin_pp").value == round(
            deal.get("model_inputs.sale_rate_pct").value - bep.value, 1)


def test_floors_and_redev_far_warning():
    """층수 추정(조례 건폐율·지하 바닥 비율)과 정비·촉진구역 안 용적률 경고."""
    from imagent.deal import Deal as _D
    from imagent.facts import Fact as _F, Source as _S
    from imagent.estimate import estimator as _E
    from imagent.model import pfv_runner as _R
    deal = _D({"meta": {"deal_id": "t", "address": "서울특별시 강남구 역삼동 1"}})
    deal.add_source(_S(id="API_LAND", title="t", method="api"))
    deal.set_table("parcels", "필지", [{"key": "zoning", "label": "z"}, {"key": "area", "label": "a"}],
                   [{"zoning": _F("일반상업지역", None, "API_LAND", "2026", "api"),
                     "area": _F(1000.0, "㎡", "API_LAND", "2026", "api")}])
    deal.set_table("land_use_plan", "t", [{"key": "name", "label": "n"}],
                   [{"name": "재정비촉진지구", "relation": "포함"}], source_id="API_LAND")
    deal.set("site.parcels_area_m2", _F.model(1000.0, "㎡", ["tables.parcels[0].area"], "t"))
    est = _E.Estimator(deal, _R.COMMON, "office")
    est.far_legal()
    est.design_defaults()
    est.floors()
    assert deal.review[0]["kind"] == "용적률 확인(중요)" and "재정비촉진지구" in deal.get("estimates.far_warning").value
    far = deal.get("estimates.far_pct").value
    assert deal.get("estimates.floors_above").value == -(-1000 * far / 100 // (1000 * 0.6))
    assert deal.get("estimates.floors_below").value == -(-(1000 * far / 100 * 0.3) // 850)


def test_similar_size_sale_median():
    from imagent.deal import Deal as _D
    from imagent.facts import Fact as _F, Source as _S
    from imagent.estimate import estimator as _E
    from imagent.model import operating_hold as _O
    deal = _D({"meta": {"deal_id": "t"}})
    deal.add_source(_S(id="R", title="t", method="api"))
    rows = [{"gfa": _F(g, "㎡", "R", "2026", "api"), "ppy": _F(p, "만원/평", "R", "2026", "api")}
            for g, p in ((1200, 9000), (20000, 4000), (25000, 4200), (30000, 4400), (90000, 6000))]
    deal.set_table("sale_comps", "t", [{"key": "gfa", "label": "g"}, {"key": "ppy", "label": "p"}], rows)
    est = _E.Estimator(deal, _O.SPEC, "office")
    assert est.similar_sale_ppy(25000) == (4200, 3)
    assert est.similar_sale_ppy(1000) is None


def test_register_picks_named_building_on_multi_building_lot():
    from imagent.deal import Deal as _D
    from imagent.facts import Fact as _F, Source as _S
    from imagent.estimate import estimator as _E
    from imagent.model import operating_hold as _O
    deal = _D({"meta": {"deal_id": "t", "name": "트레이드타워"}})
    deal.add_source(_S(id="API_BLD_TITLE", title="t", method="api"))
    rows = [{"name": n, "tot_area": _F(a, "㎡", "API_BLD_TITLE", "2026", "api")}
            for n, a in (("코엑스", 400000.0), ("트레이드타워", 99000.0), ("아셈타워", 110000.0))]
    deal.set_table("existing_buildings", "t", [{"key": "name", "label": "n"}, {"key": "tot_area", "label": "a"}], rows)
    est = _E.Estimator(deal, _O.SPEC, "office")
    est.nla_from_register()
    f = deal.get("estimates.nla_py")
    assert f.value == round(99000 / 3.3058, 1) and "트레이드타워" in f.note
