"""오피스텔 개발: 호실당 전용면적(실거래 중앙값)·호실 수(표제부 호당 연면적) 추정. 숫자는 시험용 임의 값."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent.collect import offi_units  # noqa: E402
from imagent.deal import Deal  # noqa: E402
from imagent.facts import Fact, Source  # noqa: E402

SRC = Source(id="API_RTMS_OFFI_TRADE", title="t", method="api")
BSRC = Source(id="API_BLD_TITLE", title="b", method="api", as_of="2026-12-28")


def _comps():
    out = []
    for jib, nm, area, n in (("100", "A", 20.0, 4), ("101-2", "B", 30.0, 3), ("102", "C", 25.0, 2), ("900", "Z", 60.0, 5)):
        for _ in range(n):
            out.append({"src": SRC, "area_m2": area, "dong": "역삼동" if jib != "900" else "논현동", "jibun": jib, "name": nm})
    return out


TITLES = {"1168010100101000000": [{"units": 100, "far_area": 4000.0}, {"units": 0, "far_area": 500.0}],
          "1168010100101010002": [{"units": 50, "far_area": 2500.0}],
          "1168010100101020000": [{"units": 80, "far_area": 4400.0}]}


def _deal():
    d = Deal({"meta": {"deal_id": "t"}})
    d.add_source(Source(id="API_JUSO", title="j", method="api"))
    d.set("site.dong", Fact("역삼동", None, "API_JUSO", "2026", "api"))
    d.set("site.legal_dong_code", Fact("1168010100", None, "API_JUSO", "2026", "api"))
    return d


def test_pnu_of():
    assert offi_units.pnu_of("1168010100", "101-2") == "1168010100101010002"
    assert offi_units.pnu_of("1168010100", "산5") == "1168010100200050000"
    assert offi_units.pnu_of("1168010100", "") is None


def test_collect_gross_and_excl():
    d, st = _deal(), {}
    d.add_source(SRC)
    d.set_table("comps", "c", [{"key": "area", "label": "a"}],          # 분양가와 같은 비교표(최근 거래)
                [{"area": Fact(a, "㎡", "API_RTMS_OFFI_TRADE", "2026", "api")} for a in (20.0, 25.0, 30.0, 33.0, 60.0)])
    offi_units.collect(d, None, _comps(), st, lambda c, pn, s: (TITLES.get(pn, []), BSRC))
    assert d.val("market.offi_excl_median_m2") == pytest.approx(30.0)       # 비교표 5건 중앙값
    t = d.table("offi_unit_area")["rows"]
    assert [r["gross"].value for r in t] == [40.0, 50.0, 55.0]               # 호수 0인 동은 뺌, 다른 동 거래는 안 씀
    assert d.val("market.offi_gross_per_unit_m2") == pytest.approx(50.0) and st["offi_units"] == "ok"


def test_too_few_buildings_blank():
    d, st = _deal(), {}
    offi_units.collect(d, None, _comps(), st, lambda c, pn, s: (TITLES.get(pn, []) if pn.endswith("1000000") else [], BSRC))
    assert d.get("market.offi_gross_per_unit_m2").is_blank and "3개 미만" in d.get("market.offi_gross_per_unit_m2").note


def test_estimator_fills_units_and_area(tmp_path):
    from imagent import cli
    dd = tmp_path / "d"
    dd.mkdir()
    deal = Deal({"meta": {"deal_id": "t"}}, path=dd / "deal.json")
    deal.add_source(Source(id="API_LAND", title="t", method="api"))
    deal.set_table("parcels", "필지", [{"key": "zoning", "label": "z"}, {"key": "area", "label": "a"}],
                   [{"zoning": Fact("일반상업지역", None, "API_LAND", "2026", "api"),
                     "area": Fact(1000.0, "㎡", "API_LAND", "2026", "api")}])
    deal.set("site.parcels_area_m2", Fact.model(1000.0, "㎡", ["tables.parcels[0].area"], "t"))
    deal.set("market.land_ppy_median", Fact.model(10000, "만원/평", [], "t"))
    deal.set("market.comps_ppy_median", Fact.model(4000, "만원/평", [], "t"))
    deal.set("market.comps_count", Fact.model(50, "건", [], "t"))
    deal.set("market.offi_excl_median_m2", Fact.model(28.5, "㎡", [], "주변 오피스텔 매매 실거래 50건 전용면적 중앙값"))
    deal.set("market.offi_gross_per_unit_m2", Fact.model(50.0, "㎡", [], "같은 법정동 오피스텔 3개 건물 표제부 호당 연면적 중앙값"))
    deal.save(dd / "deal.json")
    res = cli.run(dd, "서울특별시 중구 인현동2가 181-99", "t", "dev_officetel", collect_data=False, log=lambda *a: None)
    deal = Deal.load(dd / "deal.json")
    assert deal.get("estimates.area_large_m2").value == pytest.approx(28.5)
    far = deal.get("estimates.far_pct").value
    assert deal.get("estimates.units_large").value == int(1000 * far / 100 / 50.0)
    assert res["check"]["pass"]


def test_dev_comps_slides_split_by_sector():
    """개발 IM 실거래 장은 섹터에 맞는 장 하나만 — 오피스·오피스텔 딜에 '아파트 실거래가'가 나가지 않게."""
    import yaml
    from imagent.render.pptx_builder import Builder
    outline = yaml.safe_load((Path(__file__).resolve().parents[1] / "imagent" / "outlines" / "development.yaml").read_text())
    want = {"dev_residential": "comps", "dev_officetel": "comps_offi", "dev_office": "comps_bldg",
            "dev_logistics": "comps_bldg", "dev_rental_housing": "comps_apt_ref", "": "comps"}
    ids = {"comps", "comps_offi", "comps_bldg", "comps_apt_ref"}
    for sec, exp in want.items():
        d = Deal({"meta": {"deal_id": "t", "sector": sec}})
        got = [s["id"] for s in outline["slides"] if s.get("id") in ids and Builder._wanted(d, s)]
        assert got == [exp], (sec, got)
        rev = [s["id"] for s in outline["slides"] if s.get("id") in ("revenue", "revenue_offi") and Builder._wanted(d, s)]
        assert rev == (["revenue_offi"] if sec == "dev_officetel" else ["revenue"]), (sec, rev)


def test_officetel_sale_rate_from_hug_initial_proxy():
    """오피스텔 분양률: 공개 통계가 없어 같은 지역 HUG 민간아파트 초기분양률을 대용(출처·분기 표시)."""
    from imagent.estimate import estimator as E
    from imagent.model import officetel_pfv as OP
    d = Deal({"meta": {"deal_id": "t", "sector": "dev_officetel", "address": "서울특별시 강남구 역삼동 737"}})
    est = E.Estimator(d, OP.SPEC, "housing")
    est.officetel_market(E.region_of("서울특별시 강남구 역삼동 737"))
    v, sid, lab = E.hug_initial()["서울"]
    f = d.get(est._path("sale_rate_pct"))
    assert f.value == v and lab == "2026년 3분기" and "대용" in f.note
    assert d.val("market.hug_initial_region") == "서울"
    d2 = Deal({"meta": {"deal_id": "t2", "sector": "dev_officetel"}})
    est2 = E.Estimator(d2, OP.SPEC, "housing")
    est2.officetel_market(E.region_of(None))
    assert d2.get(est2._path("sale_rate_pct")).is_blank
