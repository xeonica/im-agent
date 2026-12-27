"""핵심 원칙·수집·모델·출력·대조 테스트. 모든 입력은 합성(가짜) 데이터다 — 실제 딜 값이 아님.

실행: cd im-agent && python -m pytest -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent.deal import Deal  # noqa: E402
from imagent.facts import Fact, FactError, Source  # noqa: E402
from imagent.fmt import render_template, plain, BLANK, format_value  # noqa: E402
from imagent.collect import apis, notice  # noqa: E402
from imagent.collect.orchestrator import collect  # noqa: E402
from imagent.collect.http import CollectError  # noqa: E402
from imagent.model import run_model  # noqa: E402
from imagent.model.residential_sale import compute  # noqa: E402
from imagent import cli  # noqa: E402

SYN = dict(site_area_m2=10000, far_pct=800, below_ratio_pct=60, resi_share_pct=60, resi_sale_ratio_pct=130,
           comm_sale_ratio_pct=180, resi_price_ppy=6000, comm_price_ppy=3500, land_cost=3000, acq_tax_pct=4.6,
           construction_ppy=1100, design_pct=4, other_soft_pct=6, sales_cost_pct=3, equity=1000, pf_loan=5000,
           pf_rate_pct=6.5, pf_fee_pct=2, construction_months=48, sale_start_month=6, initial_sale_pct=60,
           deposit_pct=10, middle_pct=60, start_date=None)


# ------------------------------------------------------------- 원칙
def test_value_needs_source():
    with pytest.raises(FactError):
        Fact(value=100, unit="억원")
    f = Fact(value=None)
    assert f.is_blank and f.status == "missing"
    assert Fact.model(None, "억원", ["x"]).is_blank


def test_template_blank_and_value():
    d = Deal({"meta": {"deal_id": "t"}})
    d.add_source(Source(id="S1", title="합성 출처"))
    d.put("cost.tdc", 1234.5, "억원", "S1", method="document")
    segs = render_template(d, "총사업비 {cost.tdc}억원, 이익 {returns.profit}억원")
    assert plain(segs) == f"총사업비 1,234.5억원, 이익 {BLANK}억원"
    assert any(s.blank for s in segs)


def test_validate_catches_unknown_source():
    d = Deal({"meta": {"deal_id": "t"}})
    with pytest.raises(FactError):
        d.set_table("x", "x", [{"key": "a"}], [{"a": Fact(1, None, "NOPE", method="api")}])


def test_negative_zero_and_raw():
    assert format_value(-0.0, "억원") == "0"
    assert format_value(3, None, "raw") == "3.0"


# ------------------------------------------------------------- 수집(가짜 클라이언트)
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


class FakeClient:
    """URL 별로 미리 정한 응답을 돌려준다. 네트워크를 쓰지 않는다."""

    def __init__(self, fail=()):
        self.fail = fail
        self.calls = []

    def get(self, url, params, kind="json", retries=0, **kw):
        self.calls.append(url)
        ts = "2026-01-01T00:00:00+0900"
        for f in self.fail:
            if f in url:
                raise CollectError("가짜 실패")
        if "addrLinkApi" in url:
            return {"results": {"common": {"errorCode": "0"}, "juso": [{
                "roadAddr": "서울특별시 시험구 시험로 1", "jibunAddr": "서울특별시 시험구 시험동 1-1",
                "admCd": "1100000000", "mtYn": "0", "lnbrMnnm": "1", "lnbrSlno": "1",
                "siNm": "서울특별시", "sggNm": "시험구", "emdNm": "시험동"}]}}, ts
        if url.endswith("/req/address"):
            return {"response": {"status": "OK", "result": {"point": {"x": "127.0", "y": "37.5"}}}}, ts
        if url.endswith("/req/image"):
            return PNG, ts
        if "getLandCharacteristics" in url:
            return {"landCharacteristicss": {"field": [{"mnnmSlno": "1-1", "lndpclAr": "1000.5",
                    "lndcgrCodeNm": "대", "prposArea1Nm": "일반상업지역", "ladUseSittnNm": "상업용",
                    "pblntfPclnd": "10000000", "stdrYear": "2025"}]}}, ts
        if "getLandUseAttr" in url:
            return {"landUses": {"field": [{"prposAreaDstrcCodeNm": "일반상업지역", "cnflcAtNm": "포함"}]}}, ts
        if "getBrTitleInfo" in url:
            return {"response": {"header": {"resultCode": "00"}, "body": {"items": {"item": [
                {"bldNm": "시험빌딩", "mainPurpsCdNm": "업무시설", "totArea": "500.25", "grndFlrCnt": "5",
                 "ugrndFlrCnt": "1", "useAprDay": "19900101"}]}}}}, ts
        if "ArchPmsHubService" in url:                         # 인허가: 허가 없음
            return {"response": {"header": {"resultCode": "00"}, "body": {"items": "", "totalCount": "0"}}}, ts
        if "RTMSDataSvc" in url:
            items = "".join(
                f"<item><aptNm>시험아파트{i % 2}</aptNm><excluUseAr>84.9</excluUseAr><dealAmount>{150000 + i * 1000:,}</dealAmount>"
                f"<dealYear>2025</dealYear><dealMonth>{i + 1}</dealMonth><dealDay>1</dealDay><buildYear>2015</buildYear>"
                f"<cdealType>{'O' if i == 5 else ''}</cdealType></item>" for i in range(6))
            return f"<response><header><resultCode>000</resultCode></header><body><items>{items}</items></body></response>", ts
        raise AssertionError(f"예상 못한 URL {url}")


@pytest.fixture
def keys(monkeypatch):
    for k in ("DATA_GO_KR_KEY", "VWORLD_KEY", "JUSO_KEY"):
        monkeypatch.setenv(k, "dummy-test-key")


def test_pnu():
    assert apis.make_pnu("1114017100", False, 181, 22) == "1114017100101810022"


def test_collect_with_fake_client(tmp_path, keys):
    d = Deal({"meta": {"deal_id": "t", "sector": "residential_sale"}}, path=tmp_path / "deal.json")
    st = collect(d, "서울특별시 시험구 시험동 1-1", client=FakeClient(), rtms_months=1, log=None)
    assert st["juso"] == "ok" and st["land"] == "ok" and st["rtms"] == "ok"
    assert d.val("site.pnu") == "1100000000100010001"
    assert d.val("site.parcels_area_m2") == 1000.5
    assert len(d.table("comps")["rows"]) == 5            # 해제거래 1건 제외
    assert d.val("market.comps_count") == 5
    assert (tmp_path / "assets" / "location_map.png").exists()
    assert d.validate() == []


def test_collect_without_keys_leaves_blanks(tmp_path, monkeypatch):
    for k in ("DATA_GO_KR_KEY", "VWORLD_KEY", "JUSO_KEY"):
        monkeypatch.delenv(k, raising=False)
    d = Deal({"meta": {"deal_id": "t"}}, path=tmp_path / "deal.json")
    st = collect(d, "서울특별시 시험구 시험동 1-1", client=FakeClient(), rtms_months=1, log=None)
    assert "JUSO_KEY" in st["juso"]
    assert d.get("site.pnu").is_blank
    assert d.get("market.comps_ppy_median").is_blank
    assert any("JUSO_KEY" in r["reason"] for r in d.review)


def test_notice_extract():
    pages = ["서울특별시 고시 제2099-1호\n2099. 1. 2.\n구역면적 : 12,345.6㎡\n용적률 700% 이하, 최고높이 150m\n"
             "공동주택 500세대, 지상 연면적의 주거 비율 40% 이상"]
    c = notice.extract(pages)
    assert notice.pick("zone_area_m2", c["zone_area_m2"])["value"] == 12345.6
    assert notice.pick("far_max_pct", c["far_max_pct"])["value"] == 700
    assert notice.pick("height_max_m", c["height_max_m"])["value"] == 150
    assert notice.pick("units_planned", c["units_planned"])["value"] == 500
    assert c["notice_no"][0]["value"] == "2099-1호"
    d = Deal({"meta": {"deal_id": "t"}})
    notice.apply_to_deal(d, c, Source(id="DOC_T", title="합성 고시"))
    assert d.get("planning.far_max_pct").status == "review"


# ------------------------------------------------------------- 모델
def test_model_checks_zero():
    r = compute(dict(SYN))
    for k, v in r["checks"].items():
        assert abs(v) < 1e-4, k
    assert r["revenue"] > r["tdc"] > 0


def test_model_blank_when_input_missing():
    d = Deal({"meta": {"deal_id": "t", "sector": "residential_sale"}})
    d.add_source(Source(id="U", title="합성 가정", method="human"))
    for k, v in SYN.items():
        if v is not None and k != "resi_price_ppy":
            d.put(f"assumptions.{k}", v, None, "U", method="human")
    res = run_model(d)
    assert "resi_price_ppy" in res["missing"]
    assert d.get("cost.tdc").is_blank and d.get("returns.equity_irr_pct").is_blank
    assert d.validate() == []


# ------------------------------------------------------------- 전체 실행 + 대조
@pytest.fixture
def demo(tmp_path):
    f = tmp_path / "demo"
    f.mkdir()
    import yaml
    (f / "assumptions.yaml").write_text(yaml.safe_dump({"assumptions": {k: v for k, v in SYN.items()}},
                                                       allow_unicode=True), encoding="utf-8")
    out = cli.run(f, "서울특별시 시험구 시험동 1-1", "합성 시험 딜", "residential_sale",
                  collect_data=False, log=lambda *a: None)
    return f, out


def test_pipeline_pass(demo):
    f, out = demo
    assert out["check"]["pass"], out["check"]
    assert out["check"]["values_checked"] > 100
    from openpyxl import load_workbook
    wb = load_workbook(out["xlsx"])
    assert {"Values", "Assumptions", "Cashflow", "Sources", "Review"} <= set(wb.sheetnames)
    assert (f / "out" / "review.md").exists()


def test_checker_detects_hand_edit(demo, tmp_path):
    """사람이 PPT 숫자를 손으로 바꾸면 '사라짐'·'출처 없는 숫자'로 잡혀야 한다."""
    from pptx import Presentation
    from imagent.render.check import check
    f, out = demo
    d = Deal.load(f / "deal.json")
    tdc = format_value(d.val("cost.tdc"), "억원")
    prs = Presentation(str(out["pptx"]))
    done = False
    for s in prs.slides:
        for sh in s.shapes:
            if sh.has_text_frame:
                for p in sh.text_frame.paragraphs:
                    for r in p.runs:
                        if not done and tdc in r.text and len(r.text) < 40:   # 서술 문장이 아닌 숫자 칸
                            r.text = r.text.replace(tdc, "9,999.99")
                            done = True
    assert done
    bad = tmp_path / "edited.pptx"
    prs.save(bad)
    (tmp_path / "edited.trace.json").write_text(Path(out["pptx"]).with_suffix(".trace.json").read_text(encoding="utf-8"),
                                                encoding="utf-8")
    rep = check(bad, deal=d, xlsx_path=out["xlsx"])
    # 같은 장의 자동 서술 문장에 같은 값이 남아 있으면 '사라짐'은 안 잡힐 수 있다. 바꾼 숫자는 반드시 잡힌다.
    assert not rep["pass"] and rep["unexplained"]


def test_checker_detects_stale_slide(demo):
    """모델 값이 바뀌었는데 슬라이드를 다시 안 만들면 '불일치'로 잡혀야 한다."""
    from imagent.render.check import check
    f, out = demo
    d = Deal.load(f / "deal.json")
    old = d.get("cost.tdc")
    d.set("cost.tdc", Fact.model(old.value + 1, "억원", old.inputs))
    rep = check(out["pptx"], deal=d)
    assert any(m["path"] == "cost.tdc" for m in rep["mismatch"])


# ------------------------------------------------------------- 트랙·섹터 확장
from imagent import sectors  # noqa: E402
from imagent.model import operating_hold  # noqa: E402

OP = dict(purchase_price=1000, acq_cost_pct=5, nla_py=5000, rent_ppy=100000, mgmt_ppy=30000, deposit_ppy=1000000,
          occupancy_pct=90, rent_free_months=1, opex_ppy=30000, rent_growth_pct=3, opex_growth_pct=2, capex_pct=2,
          hold_years=5, exit_cap_pct=5, exit_cost_pct=1, ltv_pct=50, loan_rate_pct=5, loan_fee_pct=1,
          other_income=None, am_fee_pct=None)


def test_sector_registry_consistent():
    from imagent.model import MODELS
    from imagent.slide_types import load_outline
    tracks = {p.track for p in sectors.PROFILES.values()}
    assert tracks == {"development", "operating"}
    for p in sectors.PROFILES.values():
        assert p.model in MODELS and hasattr(MODELS[p.model], "SPEC")
        if p.outline:
            load_outline(ROOT / "imagent" / "outlines" / f"{p.outline}.yaml")
        if p.status == "ready":
            assert p.outline, p.id
    assert sectors.get("residential_sale").id == "dev_residential_simple"     # 예전 이름 호환


def test_operating_hand_calc():
    r = operating_hold.compute(OP)
    # 1년차 NOI 손계산: 임대료 5000×10만×12×0.9×(11/12)/1e8 + 관리비 5000×3만×12×0.9/1e8 − 운영비 5000×3만×12/1e8
    exp = 5000 * 100000 * 12 * 0.9 * (11 / 12) / 1e8 + 5000 * 30000 * 12 * 0.9 / 1e8 - 5000 * 30000 * 12 / 1e8
    assert abs(r["noi_y1"] - exp) < 1e-9
    assert abs(r["going_in_cap_pct"] - exp / 1000 * 100) < 1e-9
    assert abs(r["exit_value"] - r["noi_fwd"] / 0.05) < 1e-9
    assert all(abs(v) < 1e-6 for v in r["checks"].values())
    # 자기자본 IRR 은 현금흐름 NPV 를 0 으로 만들어야 한다
    from imagent.model.finance import npv
    assert abs(npv(r["levered_irr_pct"] / 100, r["levered_cf"])) < 1e-6


def test_operating_blank_on_missing(tmp_path):
    d = Deal({"meta": {"deal_id": "t", "sector": "op_office"}})
    d.add_source(Source(id="USER_ASSUMPTION", title="합성", method="human"))
    for k, v in OP.items():
        if v is not None and k != "exit_cap_pct":
            d.put(f"assumptions.{k}", v, None, "USER_ASSUMPTION", method="human")
    res = run_model(d)
    assert res["missing"] == ["exit_cap_pct"]
    assert d.get("returns.levered_irr_pct").is_blank
    assert d.get("returns.exit_value").is_blank
    from imagent.model.operating_hold import QUIET, SPEC
    assert set(d.meta["model"]["not_included"]) == {"other_income", "am_fee_pct", "amort_years", "io_years", "target_irr_pct",
                                                    "rent_step_years", *(QUIET & SPEC.keys())}


def test_operating_pipeline_with_rent_roll(tmp_path):
    f = tmp_path / "op"
    f.mkdir()
    a = {"assumptions": {k: v for k, v in OP.items() if v is not None}}
    (f / "assumptions.yaml").write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
    (f / "documents.yaml").write_text(json.dumps({
        "sources": [{"id": "DOC_SYN", "title": "합성 임차인 현황"}], "facts": {},
        "tables": {"rent_roll": {"title": "임차인", "source_id": "DOC_SYN",
                                 "columns": [{"key": "tenant", "label": "임차인"},
                                             {"key": "area", "label": "면적", "unit": "평", "fmt": ",.0f"}],
                                 "rows": [{"tenant": "가상 A", "area": 1200}]}}}, ensure_ascii=False), encoding="utf-8")
    out = cli.run(f, "서울특별시 중구 가상로 1", "합성 실물", "op_logistics", collect_data=False, log=lambda *_: None)
    assert out["check"]["pass"], out["check"]
    d = Deal.load(f / "deal.json")
    assert d.validate() == []
    assert d.tables["rent_roll"]["rows"][0]["area"].status == "review"
    from openpyxl import load_workbook
    names = load_workbook(out["xlsx"]).sheetnames
    assert {"Results", "Inputs", "CashFlow", "A&R", "Sensitivity"} <= set(names) and "RentRoll" not in names


def test_planned_sector_refuses():
    with pytest.raises(SystemExit):
        cli.run(Path("/tmp/none"), "서울", "x", "dev_office_simple", collect_data=False, log=lambda *_: None)


def test_front_and_grid_blocks(tmp_path):
    """참고 양식: 표지·면책 8항목·목차가 앞에, 연락처가 끝에 붙고 검토 메모는 1장으로 줄어든다."""
    from imagent.slide_types import load_outline
    from imagent.render.pptx_builder import Builder
    from imagent.deal import Deal
    ol = load_outline(ROOT / "imagent" / "outlines" / "development.yaml")
    ids = [s["id"] for s in ol["slides"]]
    assert ids[:3] == ["cover", "disclaimer", "toc"] and ids[-1] == "contact"
    assert len(next(s for s in ol["slides"] if s["id"] == "disclaimer")["items"]) == 8
    d = Deal({"meta": {"deal_id": "t"}}, path=tmp_path / "deal.json")
    out = Builder(d, ol).build(tmp_path / "IM.pptx")
    tr = __import__("json").loads(out.with_suffix(".trace.json").read_text(encoding="utf-8"))["slides"]
    kinds = [v["id"] for v in tr.values()]
    assert kinds.count("review") == 1 and kinds[-1] == "contact"


def test_base_theme_matches_template():
    """참고 빈템플릿 디자인: KoPub 돋움 · 머리띠 E3DFDC · 바닥 골드선 FFB718 · 표 머리 3E3A39."""
    from pptx import Presentation
    from imagent.render.pptx_builder import Theme
    t = Theme()
    assert (t.primary, t.accent, t.accent_text, t.band) == ("3E3A39", "FFB718", "D99500", "E3DFDC")
    assert t.font.startswith("KoPubWorldDotum")
    p = Path(__file__).resolve().parents[1] / "samples" / "IM양식_데모_오피스개발.pptx"
    if not p.exists():
        return
    prs = Presentation(str(p))      # 데모는 기본 출력(새 디자인)으로 만든 오피스 개발 IM
    assert "KoPubWorldDotum" in prs.slides[4]._element.xml
    text = " ".join(c.text for s in prs.slides for sh in s.shapes if sh.has_table
                    for r in sh.table.rows for c in r.cells)
    for label in ("매각수입", "운영 NOI(준공~청산)", "매각수입 + 운영 NOI"):    # 총수입 = 매각수입 + 운영 NOI 를 나눠 표시
        assert label in text


def test_deposit_roll_with_expiring_leases(tmp_path):
    """렌트롤 만기 → 계약 보증금 반환·시장 보증금 재수령. 기말 잔액 = 기초 + 받은 − 돌려준, 대조 통과."""
    f = tmp_path / "op"
    f.mkdir()
    a = {"assumptions": {**{k: v for k, v in OP.items() if v is not None}, "acq_date": "2026-12"}}
    (f / "assumptions.yaml").write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
    cols = [{"key": "tenant", "label": "임차인"}, {"key": "area", "label": "면적", "unit": "평", "fmt": ",.0f"},
            {"key": "rent_ppy", "label": "임대료", "unit": "원/평/월", "fmt": ",.0f"},
            {"key": "deposit_ppy", "label": "보증금", "unit": "원/평", "fmt": ",.0f"},
            {"key": "expiry", "label": "만기"}]
    rows = [{"tenant": "가상 A", "area": 2000, "rent_ppy": 90000, "deposit_ppy": 800000, "expiry": "2028-06"},
            {"tenant": "가상 B", "area": 2500, "rent_ppy": 110000, "deposit_ppy": 1100000, "expiry": "2031-12"}]
    (f / "documents.yaml").write_text(json.dumps({
        "sources": [{"id": "DOC_SYN", "title": "합성 임차인 현황", "as_of": "2026-12"}], "facts": {},
        "tables": {"rent_roll": {"title": "임차인", "source_id": "DOC_SYN", "columns": cols, "rows": rows}}},
        ensure_ascii=False), encoding="utf-8")
    out = cli.run(f, "서울특별시 중구 가상로 1", "합성 실물", "op_office", collect_data=False, log=lambda *_: None)
    assert out["check"]["pass"], out["check"]
    d = Deal.load(f / "deal.json")
    t = {r["item"]: r for r in d.tables["deposit_roll"]["rows"]}
    v = lambda x: x["value"] if isinstance(x, dict) else x.value   # noqa: E731
    ys = [k for k in t["기말 잔액"] if k.startswith("y")]
    for k in ys:
        s = v(t["기초 잔액"][k]) + v(t["받은 보증금(재임대·공실 임대)"][k]) + v(t["돌려준 보증금(만기)"][k])
        assert s == pytest.approx(v(t["기말 잔액"][k]), abs=0.02)
    assert v(t["돌려준 보증금(만기)"]["y2"]) < 0
