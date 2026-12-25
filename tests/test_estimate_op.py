"""주소만 넣은 실물·개발 딜의 빈 가정 추정 — 건축물대장 면적, 법정 세율·중개보수, 물가목표, 리서치사 대출금리, 직접환원 매입가."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli  # noqa: E402
from imagent.cost import costcalc  # noqa: E402
from imagent.deal import Deal  # noqa: E402
from imagent.estimate import estimator  # noqa: E402
from imagent.facts import Fact, Source  # noqa: E402
from imagent.model import pfv_runner  # noqa: E402

Q = lambda *a: None  # noqa: E731
ADDR = "서울특별시 강남구 삼성동 159-1"


def _addr_only(tmp_path, gfa=None, sector="op_office", extra=None):
    d = tmp_path / "deal"
    d.mkdir()
    deal = Deal({"meta": {"deal_id": "t"}}, path=d / "deal.json")
    if gfa:
        deal.add_source(Source(id="API_BLD_TITLE", title="건축물대장(테스트)", method="api"))
        deal.set_table("existing_buildings", "기존 건축물", [{"key": "name", "label": "건물"},
                                                       {"key": "tot_area", "label": "연면적"}],
                       [{"name": "A", "tot_area": Fact(gfa, "㎡", "API_BLD_TITLE", "2026-12", "api")}])
    if extra:
        extra(deal)
    deal.save(d / "deal.json")
    res = cli.run(d, ADDR, "t", sector, collect_data=False, log=Q)
    return res, Deal.load(d / "deal.json")


def test_op_office_address_only_runs_with_estimates(tmp_path):
    res, deal = _addr_only(tmp_path, gfa=10000.0)
    e = lambda k: deal.get(f"estimates.{k}")  # noqa: E731
    assert res["model"]["missing"] == [] and res["check"]["pass"]
    assert e("nla_py").value == round(10000 / costcalc.M2_PER_PY, 1)
    assert e("acq_cost_pct").value == 5.5 and e("exit_cost_pct").value == 0.9
    assert e("rent_growth_pct").value == 2.0 and e("rent_growth_pct").source_id == "BOK_INFLATION_TARGET"
    assert e("loan_rate_pct").value == 5.0 and e("loan_fee_pct").value == 0.0
    assert e("rent_free_months").value == 0.7 and e("rent_free_months").source_id == "CBRE_SEOUL_FIGURES_2026_Q2"
    assert e("lc_months").value > 0.9
    assert e("deposit_ppy").unit == "원/평" and e("deposit_ppy").value > e("rent_ppy").value
    assert e("opex_ppy").value == e("mgmt_ppy").value
    for k in ("hold_years", "ltv_pct", "capex_pct"):
        assert e(k).source_id == "ANALYSIS_DEFAULT"
    # 직접환원: NOI ÷ Cap
    v = {k: e(k).value for k in ("nla_py", "rent_ppy", "mgmt_ppy", "occupancy_pct", "opex_ppy", "exit_cap_pct")}
    rf = e("rent_free_months").value
    noi = v["nla_py"] * 12 * ((v["rent_ppy"] * (1 - rf / 12) + v["mgmt_ppy"]) * v["occupancy_pct"] / 100 - v["opex_ppy"]) / 1e8
    assert e("purchase_price").value == round(noi / (v["exit_cap_pct"] / 100), 0)
    for k in deal.meta["estimates"]["filled"]:
        assert e(k).status == "review" and e(k).note.startswith("추정 — 확인 필요")


def test_op_office_without_register_leaves_area_and_price_blank(tmp_path):
    res, deal = _addr_only(tmp_path)
    blank = deal.meta["estimates"]["blank"]
    assert "nla_py" in blank and "purchase_price" in blank
    assert set(res["model"]["missing"]) == {"nla_py", "purchase_price"}


def test_user_value_beats_estimate_and_price_crosscheck(tmp_path):
    def extra(deal):
        deal.set("market.sale_ppy_median", Fact.model(5000, "만원/평", [], "테스트"))
    d = tmp_path / "deal"
    d.mkdir()
    (d / "assumptions.yaml").write_text("assumptions:\n  hold_years: 7\n  ltv_pct: 50\n", encoding="utf-8")
    deal = Deal({"meta": {"deal_id": "t"}}, path=d / "deal.json")
    deal.add_source(Source(id="API_BLD_TITLE", title="건축물대장(테스트)", method="api"))
    deal.set_table("existing_buildings", "기존 건축물", [{"key": "tot_area", "label": "연면적"}],
                   [{"tot_area": Fact(3305.8, "㎡", "API_BLD_TITLE", "2026-12", "api")}])
    extra(deal)
    deal.save(d / "deal.json")
    cli.run(d, ADDR, "t", "op_office", collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    assert deal.get("estimates.hold_years").is_blank and deal.get("model_inputs.hold_years").value == 7
    assert deal.get("estimates.ltv_pct").is_blank
    assert any(r["kind"] == "매입가 대조" and "5,000만원 × 1,000평 = 500억원" in r["reason"] for r in deal.review)


def test_dev_land_cost_from_land_comps():
    deal = Deal({"meta": {"deal_id": "t", "sector": "dev_office", "address": "서울특별시 중구 세종대로 1"}})
    deal.set("market.land_ppy_median", Fact.model(20000, "만원/평", [], "테스트"))
    deal.set("site.parcels_area_m2", Fact.model(330.58, "㎡", [], "테스트"))
    est = estimator.Estimator(deal, pfv_runner.COMMON, "office")
    est.land_cost()
    f = deal.get("estimates.land_cost")
    assert f.value == 200.0 and f.status == "review" and "토지 실거래" in f.note


def test_op_office_holding_tax_and_building_ratio(tmp_path):
    from imagent.model import krtax

    def extra(deal):
        deal.add_source(Source(id="API_LAND", title="토지특성(테스트)", method="api"))
        deal.set_table("parcels", "대상 필지", [{"key": "price", "label": "공시지가"}, {"key": "area", "label": "면적"}],
                       [{"price": Fact(50_000_000, "원/㎡", "API_LAND", "2026-01", "api"),
                         "area": Fact(2000.0, "㎡", "API_LAND", "2026-01", "api")}])
        deal.set("site.parcels_area_m2", Fact.model(2000.0, "㎡", ["tables.parcels[0].area"], "필지 면적 합"))
        deal.set("market.land_ppy_median", Fact.model(10000, "만원/평", [], "테스트"))
    res, deal = _addr_only(tmp_path, gfa=30000.0, extra=extra)
    e = lambda k: deal.get(f"estimates.{k}")  # noqa: E731
    mil = 50_000_000 * 2000 / 1e6
    assert e("holding_tax").value == round((krtax.land_property_tax(mil, False) + krtax.land_comprehensive_tax(mil)) / 100, 2)
    land = 10000 * 2000 / costcalc.M2_PER_PY / 1e4
    assert e("bldg_ratio_pct").value == round((1 - land / e("purchase_price").value) * 100, 1)
    assert res["check"]["pass"] and res["model"]["missing"] == []
    r = res["model"]["result"]
    assert r["vat"] > 0 and r["after_tax_irr_pct"] is not None and r["dcf_value"] > 0
    assert deal.table("after_tax")["rows"] and deal.table("dcf_check")["rows"] and deal.table("opex_detail")["rows"]
    assert all(abs(v) < 1e-6 for v in r["checks"].values())


def _est_with_bld(rows):
    deal = Deal({"meta": {"deal_id": "t", "sector": "op_office", "address": ADDR}})
    deal.add_source(Source(id="API_BLD_TITLE", title="건축물대장(테스트)", method="api"))
    deal.set_table("existing_buildings", "기존 건축물", [{"key": "tot_area", "label": "연면적"},
                                                   {"key": "far_area", "label": "용적률산정"}], rows)
    from imagent.model import operating_hold
    return deal, estimator.Estimator(deal, operating_hold.SPEC, "office")


def test_nla_uses_total_gfa_as_contract_area():
    F = lambda v: Fact(v, "㎡", "API_BLD_TITLE", "2026-12", "api")  # noqa: E731
    deal, est = _est_with_bld([{"tot_area": F(10000.0), "far_area": F(6000.0)},
                               {"tot_area": F(5000.0), "far_area": F(3000.0)}])
    est.nla_from_register()
    f = deal.get("estimates.nla_py")
    assert f.value == round(15000 / costcalc.M2_PER_PY, 1) and "계약면적" in f.note and "60%" in f.note
    assert not any(r["path"] == "estimates.nla_py" for r in deal.review)


def test_nla_total_gfa_without_far_area():
    F = lambda v: Fact(v, "㎡", "API_BLD_TITLE", "2026-12", "api")  # noqa: E731
    deal, est = _est_with_bld([{"tot_area": F(10000.0), "far_area": F(6000.0)},
                               {"tot_area": F(5000.0), "far_area": Fact.blank("㎡", "대장에 기재 없음")}])
    est.nla_from_register()
    f = deal.get("estimates.nla_py")
    assert f.value == round(15000 / costcalc.M2_PER_PY, 1) and "용적률산정" not in f.note


def test_price_crosscheck_warns_when_far_apart():
    assert estimator.PRICE_CHECK_RATIO == 1.5
    deal = Deal({"meta": {"deal_id": "t", "sector": "op_office", "address": ADDR}})
    for k, v, u in (("nla_py", 1000, "평"), ("rent_ppy", 100000, "원/평"), ("mgmt_ppy", 0, "원/평"),
                    ("occupancy_pct", 100, "%"), ("opex_ppy", 0, "원/평"), ("exit_cap_pct", 4.0, "%")):
        deal.set(f"estimates.{k}", Fact.model(v, u, [], "테스트"))
    deal.set("market.sale_ppy_median", Fact.model(1000, "만원/평", [], "테스트"))
    from imagent.model import operating_hold
    est = estimator.Estimator(deal, operating_hold.SPEC, "office")
    est.value = lambda n: deal.get(f"estimates.{n}").value  # 테스트: 추정값만 본다
    est.purchase_price()
    assert any(r["kind"] == "주의" and "배 차이" in r["reason"] for r in deal.review)


def test_nla_from_leasing_notice_when_register_missing():
    from imagent.collect import leasing
    from imagent.model import operating_hold
    hit = leasing.gfa_for("서울특별시 강남구 역삼동 737")
    assert hit and hit["gfa_m2"] > 100000                               # 임대안내문 연면적 색인
    deal = Deal({"meta": {"deal_id": "t", "sector": "op_office", "address": "서울특별시 강남구 역삼동 737"}})
    est = estimator.Estimator(deal, operating_hold.SPEC, "office")
    est.nla_from_register()                                              # 대장 없음 → 그대로 빈칸
    assert deal.get("estimates.nla_py").is_blank
    est.nla_from_notice()
    f = deal.get("estimates.nla_py")
    assert f.value == round(hit["gfa_m2"] / costcalc.M2_PER_PY, 1) and "임대안내문" in f.note
    assert deal.get("site.notice_gfa_m2").source_id.startswith("DOC_LEASING_GFA")


def test_gfa_index_skips_ambiguous_and_parses_units():
    from imagent.collect import leasing
    t = ("주소 서울특별시 강남구 테헤란로 1\n연면적 1,000 평\n" + "x" * 50 +
         "주소 서울특별시 강남구 테헤란로 2\n연면적(GFA)** 5,000.5m²\n" + "y" * 800 + "연면적 2,000평\n")
    rs = leasing.parse_gfa(t, "s")
    assert [(r["address"], r["gfa_m2"]) for r in rs] == [("서울 강남구 테헤란로 1", 3305.8), ("서울 강남구 테헤란로 2", 5000.5)]
    assert leasing.norm_address("서울특별시 강남구 영동대로 511 (삼성동)") == "서울 강남구 영동대로 511"
