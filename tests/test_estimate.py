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
    r = costcalc.detailed(29000, "대형청사", 49, 6, extra_won=2.3e9, permit_won=3e8)
    assert r["sub"] == pytest.approx(44_942_402_000, abs=1)
    assert r["gov"] == pytest.approx(26_604_513_000, abs=1)
    assert r["direct"] == pytest.approx(79_608_658_065.53, rel=1e-9)
    assert r["contract"] == pytest.approx(107_332_113_467.87, rel=1e-8)      # 도급공사비 1,073.32억
    assert r["total_ex_vat"] == pytest.approx(120_339_135_885.44, rel=1e-8)  # 총공사비 1,203.39억
    assert r["est_amount"] == pytest.approx(123_828_988_891.34, rel=1e-8)


def test_rough_matches_template_example():
    r = costcalc.rough(20000, 9000, "업무시설(오피스)", 49, 6, extra_won=2.3e9, permit_won=3e8)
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
    assert f.source_id == "LEASING_FLYERS_2026_11" and f.value == leasing.zone_stats("GBD")["rent_ppy"]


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
