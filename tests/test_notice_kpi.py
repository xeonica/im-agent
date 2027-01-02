"""정비계획 고시 준용 + 고시 대조 KPI(고시 없이 돌린 모델 오차)."""
import shutil
from pathlib import Path

import pytest

from imagent import cli
from imagent.cost import costcalc
from imagent.deal import Deal
from imagent.facts import Fact
from imagent.collect import notice_registry
from imagent.model import notice_kpi, pfv_runner

ROOT = Path(__file__).resolve().parents[1]
SEUN = "서울특별시 중구 인현동2가 181-22"
Q = lambda *a, **k: None  # noqa: E731


def test_floor_factor_from_basic_build_cost():
    assert costcalc.floor_factor(20)["factor"] == 1.0
    assert costcalc.floor_factor(30)["factor"] == pytest.approx(2365 / 2328)
    f = costcalc.floor_factor(49)
    assert f["factor"] == pytest.approx(2549 / 2328) and "제2026-488호" in f["note"]
    assert "50층 이상" in costcalc.floor_factor(60)["note"]
    r1 = costcalc.rough(10000, 3000, "아파트", 36, above_factor=1.0)
    r2 = costcalc.rough(10000, 3000, "아파트", 36, above_factor=1.1)
    assert r2["unit_above"] == pytest.approx(r1["unit_above"] * 1.1) and r2["unit_below"] == pytest.approx(r1["unit_below"])


def test_derive_build_cost_and_gfa():
    d = Deal({"meta": {}})
    notice_registry.apply(d, SEUN)
    assert d.get("planning.notice_build_cost_100m").value == pytest.approx((122.17 - 86.35) / 100 * 3986.22 / 0.10, abs=0.1)
    assert d.get("planning.notice_gfa_total_m2").value == pytest.approx(14278.6 * 1e4 / 1300 * 3.305785, rel=1e-3)
    assert d.get("planning.notice_gfa_total_m2").status == "review"


def test_zero_cost_warning():
    d = Deal({"meta": {}})
    spec = {"ad_pct": ([], "%", "광고선전비 ÷ 분양수입"), "levies": ([], "억원", "각종 부담금(광역교통) 합계")}
    pfv_runner.zero_cost_check(d, {"ad_pct": None, "levies": 3.0}, spec, {"tdc": 1})
    assert "광고선전비" in d.get("cost.zero_items_warning").value and "부담금" not in d.get("cost.zero_items_warning").value
    assert d.review[0]["kind"] == "0원 계산 비용"
    d2 = Deal({"meta": {}})
    pfv_runner.zero_cost_check(d2, {"ad_pct": 1, "levies": 3.0}, spec, {"tdc": 1})
    assert d2.get("cost.zero_items_warning").is_blank and not d2.review


def test_seun641_follows_notice_and_kpi(tmp_path):
    d = tmp_path / "seun641"
    shutil.copytree(ROOT / "deals" / "seun641", d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    res = cli.run(d, SEUN, None, "dev_residential", collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    v = lambda p: deal.get(p).value  # noqa: E731
    # 고시 준용: 공사비 평균단가·역산 연면적·종전자산·공동주택 분양수입·총지출
    assert v("model_inputs.construction_ppy") == 1300
    assert v("model_inputs.land_cost") == 3986.22
    assert v("model_inputs.resi_sale_rev") == 16831.7
    assert v("revenue.total") == pytest.approx(26982.12, abs=0.05)
    # 분양률 100% 는 고시 분양수입(전량 분양) 준용 — 출처도 고시(12-30 점검: HUG 로 적혀 있던 것)
    sr, notice = deal.get("estimates.sale_rate_pct"), deal.get("planning.rev_resi_sale_100m")
    if not sr.is_blank:
        assert sr.value == 100.0 and sr.source_id == notice.source_id and "HUG" not in sr.source_id
    assert v("cost.tdc") - v("cost.land") == pytest.approx(22826.09, abs=pfv_runner.NOTICE_FIT_TOL + 0.05)
    assert v("cost.other_dev_notice") > 0
    assert v("building.gfa_above_m2") == pytest.approx(18423.7 * 10.86, abs=1)
    assert any(r["kind"] == "토지비 확인(중요)" and "종전자산" in r["reason"] for r in deal.review)
    # KPI: 준용 오차 0, 고시 없이 모델 오차는 기준선보다 나빠지지 않음
    k = deal.meta["notice_kpi"]
    base = notice_kpi.baseline()[k["notice"]]
    for key in ("construction", "spend", "revenue", "ratio"):
        it = k["items"][key]
        assert abs(it["err_fit"]) < 0.5, key
        assert abs(it["err_blind"]) <= abs(base[key]) + 0.5, (key, it["err_blind"], base[key])
    assert deal.table("notice_kpi")["rows"]
    assert any(r["kind"] == "고시 대조 KPI" for r in deal.review)
    assert res["check"]["pass"]
    assert k["fit_check"]["pass"] and set(k["fit_check"]["items"]) == {"spend", "revenue", "ratio"}
    # KPI 총지출은 재개발 방식(토지 매입 없음). 토지를 사는 PFV 방식 지출은 토지 매입 금융비만큼 큼(참고값)
    assert k["blind_pfv"]["spend"] > k["items"]["spend"]["blind"]
    assert any(r["kind"] == "고시 없이 모델 지출 구성" and "토지 매입 없음" in r["reason"] for r in deal.review)
    # 수입 구성: 세대수 × 공급면적 × 분양가와 고시 사업수입표를 나란히
    assert k["blind_rev"]["units"] == 899 and k["blind_rev"]["notice"]["units_sale"] == 899
    assert any(r["kind"] == "고시 없이 모델 수입 구성" and "세대당" in r["reason"] for r in deal.review)


def test_fit_check_flags_mismatch():
    out = {"items": {"spend": {"err_fit": 11.4}, "revenue": {"err_fit": 0.0}, "ratio": {"err_fit": -20.4}}}
    fc = notice_kpi.fit_check(out)
    assert not fc["pass"] and [b[0] for b in fc["bad"]] == ["총지출(토지 제외)", "비례율"]
    assert notice_kpi.fit_check({"items": {"spend": {"err_fit": 0.1}}})["pass"]


def test_notice_fit_cuts_visibly_when_model_exceeds_notice():
    """모델 지출이 고시 총지출보다 크면 초과분을 별도 감액 줄로 빼서 고시와 맞춘다(고시 준용)."""
    d = Deal({"meta": {}})
    d.set("planning.notice_cost_total_100m", Fact.model(100.0, "억원", ["x"]))
    calls = []
    import imagent.model.pfv_dev as pd
    orig = pd.compute
    pd.compute = lambda p, k: (calls.append((p.get("other_dev_cost"), p.get("notice_adj_cost")))
                               or {"tdc": 500.0 + (p.get("notice_adj_cost") or 0), "cats": {"공사비": [("공사비", 300.0)]}})
    try:
        out = pfv_runner.notice_fit(d, {"land_cost": 100.0}, {"tdc": 500.0, "cats": {"공사비": [("공사비", 300.0)]}}, "housing")
    finally:
        pd.compute = orig
    assert out["tdc"] - 100.0 == pytest.approx(100.0) and d.meta["notice_fit"]["other_dev_cost"] == pytest.approx(-300.0)
    assert calls[-1][0] is None and calls[-1][1] == pytest.approx(-300.0)
    assert any(r["kind"] == "고시 총지출 준용" and "감액" in r["reason"] and "공사비 300억원" in r["reason"] for r in d.review)


def test_notice_cut_line_shows_in_cost_table():
    from imagent.model import pfv_dev
    import inspect
    assert "고시 총지출 맞춤 감액(모델 추정 초과분)" in inspect.getsource(pfv_dev.compute)


def test_sensitivity_table_on_total_spend_is_not_inverted():
    d = Deal({"meta": {}})
    notice_registry.apply(d, "서울특별시 동대문구 신설동 91-1")
    assert d.get("planning.notice_cost_total_100m").value == 4434.12
    assert d.get("planning.notice_build_cost_100m").is_blank and d.get("planning.notice_gfa_total_m2").is_blank
    assert any(r.get("kind") == "고시 민감도표" for r in d.review)


def test_notice_total_revenue_used_when_no_breakdown():
    d = Deal({"meta": {}})
    notice_registry.apply(d, "서울특별시 양천구 신월동 72")
    f = d.get("planning.rev_resi_sale_100m")
    assert f.value == 4891.57 and f.status == "review"
    assert any(r.get("kind") == "고시 총수입 준용" for r in d.review)
    d2 = Deal({"meta": {}})                      # 내역이 있는 고시(세운)는 그대로
    notice_registry.apply(d2, SEUN)
    assert d2.get("planning.rev_resi_sale_100m").value == 16831.7


def test_local_comps_price_before_city_average():
    from imagent.estimate import estimator
    from imagent.model import housing_pfv
    d = Deal({"meta": {"sector": "dev_residential", "address": "서울특별시 동대문구 신설동 91-1"}})
    d.set("market.comps_ppy_median", Fact.model(5000, "만원/평", []))
    d.set("market.comps_count", Fact.model(30, "건", []))
    e = estimator.Estimator(d, housing_pfv.SPEC, "housing")
    e.housing_market(estimator.region_of("서울특별시 동대문구 신설동 91-1"))
    assert d.get("estimates.price_small_ppy").value == 3750.0          # 5,000 × 전용률 75%
    assert not d.get("market.hug_price_ppy").is_blank                  # HUG 평균은 참고로 남김
    d2 = Deal({"meta": {"sector": "dev_residential"}})
    d2.set("market.comps_ppy_median", Fact.model(5000, "만원/평", []))
    d2.set("market.comps_count", Fact.model(3, "건", []))                 # 거래가 적으면 HUG 평균
    e2 = estimator.Estimator(d2, housing_pfv.SPEC, "housing")
    e2.housing_market(estimator.region_of("서울특별시 동대문구 신설동 91-1"))
    assert d2.get("estimates.price_small_ppy").value == pytest.approx(6264.2, abs=1)


def test_raw_negative_zero_formats_as_zero():
    from imagent.fmt import format_value
    assert format_value(-0.0, "억원", "raw") == "0.0"


def _seun_blind_inputs(with_sales: bool):
    from imagent.estimate import estimator
    from imagent.model import housing_pfv
    d = Deal({"meta": {"sector": "dev_residential", "address": SEUN}})
    notice_registry.apply(d, SEUN)
    for p in notice_kpi.BLIND_BLANK:
        d.set(p, Fact.blank(note="blind"))
    if with_sales:
        d.set("market.sale_ppy_median", Fact.model(3500, "만원/평", []))
        d.set("market.sale_comps_count", Fact.model(12, "건", []))
    estimator.Estimator(d, housing_pfv.SPEC, "housing").run()
    return d


def test_nonres_area_priced_by_local_building_sales():
    d = _seun_blind_inputs(True)
    area, price = d.get("estimates.comm_area_py"), d.get("estimates.comm_price_ppy")
    assert area.value > 20000 and "지상 연면적" in area.note           # 세운: 분양·임대 세대 면적이 지상의 56%
    assert price.value == 3500 and "한 동 전체 실거래" in price.note
    d2 = _seun_blind_inputs(False)                                       # 값 근거가 없으면 면적도 넣지 않음
    assert d2.get("estimates.comm_area_py").is_blank and d2.get("estimates.comm_price_ppy").is_blank


def test_notice_unit_mix_sets_unit_area():
    from imagent.estimate import estimator
    from imagent.model import housing_pfv
    d = Deal({"meta": {"sector": "dev_residential", "address": "서울특별시 동대문구 신설동 91-1"}})
    notice_registry.apply(d, "서울특별시 동대문구 신설동 91-1")
    estimator.Estimator(d, housing_pfv.SPEC, "housing").run()
    assert d.get("estimates.area_small_m2").value == pytest.approx(72.55 / 0.75, abs=0.1)
    assert d.get("estimates.area_large_m2").value == pytest.approx(110.78 / 0.75, abs=0.1)


def test_ratio_not_counted_when_spend_and_revenue_offset():
    d = Deal({"meta": {"notice_registry": "X"}})
    for p, v in (("planning.notice_cost_total_100m", 100.0), ("planning.notice_rev_total_100m", 150.0),
                 ("planning.prior_asset_100m", 100.0), ("planning.est_ratio_pct", 50.0)):
        d.set(p, Fact.model(v, "억원", ["x"]))
    fake = {"construction": None, "build_ppy": None, "gfa": None, "spend": 50.0, "revenue": 102.0, "ratio": 52.0}
    orig_m, orig_b = notice_kpi.measure, notice_kpi.blind_run
    try:
        notice_kpi.measure = lambda deal: dict(fake)
        notice_kpi.blind_run = lambda deal, land_zero=False: deal
        d.set("cost.tdc", Fact.model(1.0, "억원", ["x"]))
        out = notice_kpi.attach(d)
    finally:
        notice_kpi.measure, notice_kpi.blind_run = orig_m, orig_b
    assert out["items"]["ratio"]["pass"] is False and out["passed"] == 0
    assert any("상쇄" in r["judge"] for r in d.table("notice_kpi")["rows"])


def _land_deal(with_comps):
    from imagent.estimate import estimator
    d = Deal({"meta": {"deal_id": "t", "sector": "dev_residential", "address": "서울특별시 중구 인현동2가 1"}})
    p = Fact.model(3986.22, "억원", [], "종전자산(테스트) — 공시지가 기반 추정액(감정평가 전): 보정률 미공개")
    d.set("planning.prior_asset_100m", p)
    d.set("planning.lot_area_m2", Fact.model(3305.785, "㎡", [], "테스트"))
    d.set("planning.zone_area_m2", Fact.model(4000.0, "㎡", [], "테스트"))
    if with_comps:
        d.set("market.land_ppy_median", Fact.model(10000, "만원/평", [], "같은 용도지역 5건 평당가 중앙값"))
        d.set("market.land_ppy_range", Fact.model("9,000~11,000만원/평(사분위)", None, []))
    est = estimator.Estimator(d, pfv_runner.COMMON, "housing")
    est.land_cost()
    return d


def test_land_cost_prefers_land_trades_over_notice_prior_asset():
    d = _land_deal(True)
    f = d.get("estimates.land_cost")
    assert f.value == 1000.0 and "토지 실거래 우선" in f.note
    r = d.review[0]
    assert r["kind"] == "토지비 확인(중요)" and "고시 종전자산 3,986.2억원(공시지가 기반 추정액(감정평가 전))" in r["reason"]
    assert "비례율은 고시 정의대로 종전자산 기준" in r["reason"] and "감정평가 추정치" not in r["reason"]
    assert d.get("planning.prior_asset_100m").value == 3986.22      # 참고값은 지우지 않음
    d2 = _land_deal(False)
    assert d2.get("estimates.land_cost").value == 3986.22 and "토지 실거래 사례가 없어" in d2.get("estimates.land_cost").note


def test_land_comps_prefer_same_dong():
    from imagent.collect import orchestrator as orc
    from imagent.facts import Source
    d = Deal({"meta": {}})
    s = Source(id="API_RTMS_LAND_TRADE", title="t", method="api")
    d.add_source(s)
    d.set("site.dong", Fact("인현동2가", None, s.id, method="api"))
    lands = [{"date": f"2026-0{m}-01", "dong": dong, "area_m2": 100.0, "amount_10k": amt, "land_use": "일반상업", "src": s}
             for m, dong, amt in [(1, "인현동2가", 30250), (2, "인현동2가", 33275), (3, "인현동2가", 36300),
                                  (4, "충무로4가", 90750), (5, "충무로4가", 90750)]]
    orc._land_comps_to_deal(d, lands)
    assert d.get("market.land_comps_used").value == 3 and "같은 법정동(인현동2가)" in d.get("market.land_basis").value
    assert d.get("market.land_ppy_median").value == pytest.approx(33275 / (100 / 3.305785), abs=1)
    assert "최고" in d.get("market.land_ppy_range").value and "계약 2026-01-01~2026-03-01" in d.get("market.land_area_range").value


def test_flag_walk_follows_zone_designation_and_counts_edge():
    from imagent.collect import zone_parcels as zp
    from imagent.facts import Source
    # 3×1 격자 + 바깥 1필지: A(시작)·B 포함, C 저촉, D 표시 없음
    def sq(x):
        return [(126.83 + x * 1e-4, 37.53), (126.83 + (x + 1) * 1e-4, 37.53),
                (126.83 + (x + 1) * 1e-4, 37.5301), (126.83 + x * 1e-4, 37.5301)]
    ps = [{"pnu": n, "jibun": f"{i}", "jimok": "대", "area_m2": 100.0, "price": 3_000_000, "ring": sq(i)}
          for i, n in enumerate("ABCD")]
    src = Source(id="API_VWORLD_CBND", title="t", method="api")
    flags = {"A": "포함", "B": "포함", "C": "저촉", "D": None}
    w = zp.flag_walk(None, 126.83005, 37.53005, "A", "정비구역", 300, flag_of=flags.get, fetch=lambda c, r: (ps, src))
    assert {q["pnu"] for q in w["inside"]} == {"A", "B"} and [q["pnu"] for q in w["edge"]] == ["C"] and w["checked"] == 4
    d = Deal({"meta": {}})
    d.set("planning.zone_area_m2", Fact.model(250.0, "㎡", [], "t"))
    msg = zp.apply_walk(d, w, "정비구역")
    assert d.get("site.flag_parcel_area_m2").value == 200.0 and d.get("site.flag_edge_count").value == 1
    assert "차이 -50㎡, -20.0%" in msg and d.get("site.flag_official_land_value").value == 6.0


def test_rough_mix_prices_above_ground_by_use():
    r0 = costcalc.rough(10000, 3000, "아파트", 36)
    same = costcalc.rough(10000, 3000, "아파트", 36, mix=[("아파트", 10000)])
    assert same["contract"] == pytest.approx(r0["contract"])
    mixed = costcalc.rough(10000, 3000, "아파트", 36, mix=[("아파트", 7000), ("오피스텔", 3000)])
    up = costcalc.data()["unit_prices"]
    adj = r0["unit_above"] / up["아파트"]["won_m2"]
    assert mixed["base_above"] == pytest.approx((7000 * up["아파트"]["won_m2"] + 3000 * up["오피스텔"]["won_m2"]) * adj)
    assert mixed["unit_below"] == pytest.approx(r0["unit_below"])          # 지하는 주 용도 단가 기준
    assert [x["use"] for x in mixed["mix"]] == ["아파트", "오피스텔"]


def test_biz_modes_keeps_redevelopment_and_purchase_apart():
    from imagent.model import redev_modes
    d = Deal({"meta": {}})
    d.set("planning.prior_asset_100m", Fact.model(1000.0, "억원", ["x"]))
    res = {"revenue": 5000.0, "land": 1500.0, "tdc": 5500.0, "profit": -500.0, "margin_pct": -10.0, "equity_irr_pct": None}
    out = redev_modes.biz_modes(d, {}, res, "model.t")
    assert out["ratio"] == pytest.approx((5000 - 4000) / 1000 * 100)
    rows = {r["item"]: r for r in d.table("biz_modes")["rows"]}
    assert rows["총사업비(억원)"]["redev"].value == 4000.0 and rows["총사업비(억원)"]["pfv"].value == 5500.0
    assert rows["비례율(%)"]["pfv"] == "해당 없음" and rows["사업이익(억원)"]["pfv"].value == -500.0
    assert redev_modes.biz_modes(Deal({"meta": {}}), {}, res, "model.t") is None        # 종전자산 없으면 표 없음


def test_range_for_deal_without_notice_uses_server_errors():
    d = Deal({"meta": {"sector": "dev_residential"}})
    for p, v in (("cost.tdc", 1200.0), ("cost.land", 200.0), ("revenue.total", 1500.0)):
        d.set(p, Fact.model(v, "억원", ["x"]))
    assert notice_kpi.attach(d) is None
    out = d.meta["notice_kpi_range"]
    notices = notice_kpi.server_errors()["notices"]
    # 고시 없는 딜의 모델 값은 토지를 사는 PFV 방식이라 범위는 같은 방식 오차(spend_pfv)로 잼
    errs = [s["spend_pfv"] for s in notices.values() if s.get("range", True)]
    assert all(isinstance(s.get("spend_pfv"), (int, float)) for s in notices.values())
    sp = out["items"]["spend"]
    assert sp["model"] == 1000.0 and sp["n"] == len(errs) >= 3
    assert sp["low"] == pytest.approx(min(1000 / (1 + e / 100) for e in errs))
    assert sp["high"] == pytest.approx(max(1000 / (1 + e / 100) for e in errs))
    assert any(r["kind"] == "모델 오차 범위" and "신뢰구간이 아님" in r["reason"] for r in d.review)
    o = Deal({"meta": {"sector": "op_office"}})
    o.set("cost.tdc", Fact.model(1.0, "억원", ["x"]))
    notice_kpi.attach(o)
    assert o.meta.get("notice_kpi_range") is None and o.table("notice_kpi_range") is None


def test_range_skips_samples_marked_range_false(monkeypatch):
    fake = {"measured": "t", "notices": {"A": {"spend_pfv": 10.0, "spend": 0.0}, "B": {"spend_pfv": -10.0, "spend": 0.0},
                                          "C": {"spend_pfv": 900.0, "spend": 0.0, "range": False}}}
    monkeypatch.setattr(notice_kpi, "server_errors", lambda: fake)
    d = Deal({"meta": {"sector": "dev_residential"}})
    for p, v in (("cost.tdc", 1200.0), ("cost.land", 200.0), ("revenue.total", 1500.0)):
        d.set(p, Fact.model(v, "억원", ["x"]))
    notice_kpi.attach(d)
    sp = d.meta["notice_kpi_range"]["items"]["spend"]
    assert sp["n"] == 2 and sp["low"] == pytest.approx(1000 / 1.1) and sp["high"] == pytest.approx(1000 / 0.9)


def test_completion_coverage_excludes_sale_linked_fees():
    from imagent.model import redev_modes
    d = Deal({"meta": {}})
    res = {"cats": {"토지비 등": [("토지비", 100.0)], "공사비": [("공사비", 300.0), ("철거공사비", 10.0)],
                    "판매비 및 관리비": [("분양대행 수수료", 20.0), ("광고선전비", 5.0)], "금융비용": [("PF 이자", 15.0)]},
           "equity": 50.0, "pf_a": 300.0, "pf_c": 0.0}
    out = redev_modes.completion_coverage(d, {}, res, "model.t")
    assert out["need"] == 330.0 and out["secured"] == 250.0
    assert d.get("funding.completion_coverage_pct").value == pytest.approx(250 / 330 * 100, abs=0.1)


def test_rental_units_left_out_of_sale_when_no_unit_mix():
    """고시에 분양 평형 구성이 없고 계획 세대수만 있으면(마천2·장안1) 임대 세대수를 빼고 분양 세대로 본다."""
    from imagent.estimate import estimator
    from imagent.model import housing_pfv
    d = Deal({"meta": {"sector": "dev_residential", "address": "서울특별시 송파구 마천동 183-1"}})
    notice_registry.apply(d, "서울특별시 송파구 마천동 183-1")
    estimator.Estimator(d, housing_pfv.SPEC, "housing").run()
    f = d.get("estimates.units_small")
    assert f.value == 1729 - 456 and "임대 456세대" in f.note


def test_land_comps_zone_falls_back_when_land_characteristics_fail():
    """토지특성 API 장애로 필지 용도지역이 비면 토지이용계획 → 고시 획지 용도지역으로 거래를 거른다."""
    from imagent.collect import orchestrator as orc
    from imagent.facts import Source
    s = Source(id="API_RTMS_LAND_TRADE", title="t", method="api")
    lands = [{"date": f"2026-0{m}-01", "dong": "갑동", "area_m2": 100.0, "amount_10k": amt, "land_use": use, "src": s}
             for m, amt, use in [(1, 30000, "제3종일반주거"), (2, 31000, "제3종일반주거"), (3, 32000, "제3종일반주거"),
                                 (4, 300, "자연녹지"), (5, 330, "자연녹지"), (6, 360, "자연녹지"), (7, 390, "자연녹지")]]
    d = Deal({"meta": {}})
    d.add_source(s)
    d.set_table("land_use_plan", "t", [{"key": "name"}], [{"pnu": "1", "name": Fact("제3종일반주거지역", None, s.id, method="api"),
                                                          "relation": "포함"}])
    orc._land_comps_to_deal(d, lands)
    assert d.get("market.land_comps_used").value == 3 and "토지이용계획" in d.get("market.land_basis").value
    d2 = Deal({"meta": {}})
    d2.add_source(s)
    d2.set("planning.zoning", Fact("제3종일반주거지역", None, s.id, method="document"))
    orc._land_comps_to_deal(d2, lands)
    assert d2.get("market.land_comps_used").value == 3 and "정비계획 고시 획지" in d2.get("market.land_basis").value
    d3 = Deal({"meta": {}})
    d3.add_source(s)
    orc._land_comps_to_deal(d3, lands)
    assert d3.get("market.land_comps_used").value == 7 and "용도지역을 못 읽음" in d3.get("market.land_basis").value


def test_comps_same_dong_median_kept_apart():
    """국토부 아파트 실거래는 구 단위라 대상지 법정동 거래 중앙값을 따로 남긴다(비교표는 그대로)."""
    from imagent.collect import orchestrator as orc
    from imagent.facts import Source
    s = Source(id="API_RTMS_APT_TRADE", title="t", method="api")
    d = Deal({"meta": {}})
    d.add_source(s)
    d.set("site.dong", Fact("마천동", None, s.id, method="api"))
    comps = [{"name": n, "dong": dong, "date": f"2026-0{m}-01", "area_m2": 84.0, "amount_10k": amt, "built": 2010, "src": s}
             for m, (n, dong, amt) in enumerate([("가", "마천동", 80000), ("나", "마천동", 90000), ("다", "마천동", 100000),
                                                 ("라", "잠실동", 300000), ("마", "잠실동", 310000)], start=1)]
    orc._comps_to_deal(d, comps, {})
    assert d.get("market.comps_dong_count").value == 3
    assert d.get("market.comps_dong_ppy_median").value == pytest.approx(90000 / (84 / 3.305785), abs=1)
    assert d.get("market.comps_count").value == 5
    assert all("_dong" not in r for r in d.table("comps")["rows"])


def test_range_exclude_drops_one_item_only(monkeypatch):
    fake = {"measured": "t", "notices": {"A": {"spend_pfv": 10.0, "spend": 0.0, "revenue": 10.0},
                                          "B": {"spend_pfv": -10.0, "spend": 0.0, "revenue": -10.0},
                                          "C": {"spend_pfv": 5.0, "spend": 0.0, "revenue": 90.0, "range_exclude": ["revenue"]}}}
    monkeypatch.setattr(notice_kpi, "server_errors", lambda: fake)
    d = Deal({"meta": {"sector": "dev_residential"}})
    for p, v in (("cost.tdc", 1200.0), ("cost.land", 200.0), ("revenue.total", 1500.0)):
        d.set(p, Fact.model(v, "억원", ["x"]))
    notice_kpi.attach(d)
    it = d.meta["notice_kpi_range"]["items"]
    assert it["spend"]["n"] == 3 and it["revenue"]["n"] == 2 and it["revenue"]["err_max"] == 10.0


def test_rental_sale_estimated_from_std_build_cost_when_rental_area_known():
    from imagent.estimate import estimator
    from imagent.model import housing_pfv
    d = Deal({"meta": {"sector": "dev_residential", "address": "서울특별시 동대문구 신설동 91-1"}})
    d.set("planning.units_rental", Fact.model(218, "세대", ["x"]))
    d.set("planning.excl_avg_rental_m2", Fact.model(62.86, "㎡", ["x"]))
    e = estimator.Estimator(d, housing_pfv.SPEC, "housing")
    e.rental_sale()
    f = d.get("estimates.rental_sale_rev")
    er = estimator.bench()["constants"]["housing_excl_ratio_pct"]["value"]
    assert f.value == round(1119000 * 218 * 62.86 / (er / 100) / 1e8, 1)
    assert "부속토지 몫은 공개 기준이 없어 빠짐" in f.note
    d2 = Deal({"meta": {"sector": "dev_residential", "address": "서울특별시 동대문구 신설동 91-1"}})
    d2.set("planning.units_rental", Fact.model(55, "세대", ["x"]))
    e2 = estimator.Estimator(d2, housing_pfv.SPEC, "housing")
    e2.rental_sale()
    assert d2.get("estimates.rental_sale_rev").is_blank and any(r["name"] == "rental_sale_rev" and r["src"] == "빈칸" for r in e2.rows)
    # 고시 총수입만 있는 딜(신월5): 임대 몫이 총수입 안에 있으므로 더하지 않음(더하면 고시 준용이 깨짐)
    d3 = Deal({"meta": {"sector": "dev_residential", "address": "서울특별시 양천구 신월동 72-1"}})
    d3.set("planning.units_rental", Fact.model(98, "세대", ["x"]))
    d3.set("planning.excl_avg_rental_m2", Fact.model(46.6, "㎡", ["x"]))
    d3.set("planning.notice_rev_total_100m", Fact.model(4892, "억원", ["x"]))
    estimator.Estimator(d3, housing_pfv.SPEC, "housing").rental_sale()
    assert d3.get("estimates.rental_sale_rev").is_blank


def test_presale_collects_same_gu_types(monkeypatch):
    import datetime as dt
    from imagent.collect import presale
    monkeypatch.setattr(presale, "key", lambda n: "k")
    calls = []

    class C:
        def get(self, url, params, **kw):
            calls.append((url.rsplit("/", 1)[1], params))
            if url.endswith("Detail"):
                return {"data": [{"HOUSE_MANAGE_NO": "1", "HOUSE_NM": "가단지", "HSSPLY_ADRES": "서울특별시 송파구 마천동 1",
                                  "RCRIT_PBLANC_DE": "2025-05-01"},
                                 {"HOUSE_MANAGE_NO": "2", "HOUSE_NM": "다른구", "HSSPLY_ADRES": "서울특별시 강동구 천호동 1",
                                  "RCRIT_PBLANC_DE": "2025-06-01"}]}, "2026-12-26T00:00:00"
            return {"data": [{"HOUSE_TY": "084.9", "SUPLY_AR": "112.4", "SUPLY_HSHLDCO": "100", "SPSPLY_HSHLDCO": "50",
                              "LTTOT_TOP_AMOUNT": "120000"},
                             {"HOUSE_TY": "059.9", "SUPLY_AR": "80", "SUPLY_HSHLDCO": "50", "SPSPLY_HSHLDCO": "0",
                              "LTTOT_TOP_AMOUNT": "90000"}]}, "2026-12-26T00:00:00"
    d = Deal({"meta": {}})
    d.set("site.jibun_address", Fact.model("서울 송파구 마천동 183-1", None, []))
    d.set("site.dong", Fact.model("마천동", None, []))
    d.set("planning.notice_date", Fact.model("2025. 5. 15.", None, []))
    st = {}
    presale.collect(d, C(), st, today=dt.date(2026, 12, 26))
    assert st["presale"] == "ok" and d.val("market.presale_count") == 2
    assert calls[0][1]["cond[RCRIT_PBLANC_DE::GTE]"] == "2023-12-27"
    assert d.val("market.presale_area_avg_m2") == round((112.4 * 150 + 80 * 50) / 200, 1)
    assert d.val("market.presale_ppy_median") == round((120000 / (112.4 / 3.3058) + 90000 / (80 / 3.3058)) / 2, 0)
    assert d.val("market.presale_latest_date") == "2025-05-01"
    assert [r["dong"] for r in d.table("presale_comps")["rows"]] == ["마천동", "마천동"]
    ps = d.meta["presale_stats"]
    assert ps["notice_date"] == "2025-05-15" and ps["pre"]["n"] == 2 and ps["dong"]["houses"] == 1
    assert ps["pre"]["wavg"] == round((120000 * 150 + 90000 * 50) / (112.4 / 3.3058 * 150 + 80 / 3.3058 * 50), 0)
    d.set("planning.notice_date", Fact.model("2025. 4. 1.", None, []))
    presale.collect(d, C(), {}, today=dt.date(2026, 12, 26))
    assert d.meta["presale_stats"]["pre"] is None and d.meta["presale_stats"]["all"]["n"] == 2
    st2 = {}

    class Bad:
        def get(self, *a, **k):
            from imagent.collect.http import ApiError
            raise ApiError("HTTP 401: 등록되지 않은 인증키")
    presale.collect(d, Bad(), st2)
    assert st2["presale"].startswith("HTTP 401") and "활용신청 필요" in st2["presale"]


@pytest.mark.parametrize("it", [n for n in notice_registry.entries() if n.get("addresses")], ids=lambda n: n["id"])
def test_every_registered_notice_keeps_notice_fit_offline(tmp_path, it):
    """고시가 있는 딜은 IM 결과의 총지출·총수입·비례율이 고시와 같아야 함(새 추정 규칙이 고시 총수입에 덧붙는 것을 막음)."""
    res = cli.run(tmp_path, "서울특별시 " + it["addresses"][0], None, "dev_residential", collect_data=False, log=Q)
    k = Deal.load(tmp_path / "deal.json").meta["notice_kpi"]
    assert res["check"]["pass"] and k["fit_check"]["pass"], k["fit_check"]


def test_resale_window_and_stats():
    """분양권전매: 고시 공고일이 있으면 공고 전달까지 12개월, 입주권은 빼고 5건 미만이면 중앙값 없음."""
    import datetime as dt
    from imagent.collect import presale
    d = Deal({"meta": {"deal_id": "t"}})
    d.set("planning.notice_date", Fact.model("2026. 3. 5.", None, []))
    months, window = presale.resale_months(d)
    assert months[0] == "202602" and months[-1] == "202503" and len(months) == 12 and "2026-03-05" in window
    m2, w2 = presale.resale_months(Deal({"meta": {"deal_id": "u"}}), today=dt.date(2026, 12, 26))
    assert m2[0] == "202611" and "최근" in w2
    py = 84 / 3.3058
    items = [{"own": "분", "area_m2": 84.0, "amount_10k": 100000 + i, "date": f"2026-0{i + 1}-01"} for i in range(5)]
    items.append({"own": "입", "area_m2": 84.0, "amount_10k": 10, "date": "2026-07-01"})
    st = presale.resale_stats(items)
    assert st["n"] == 5 and st["median"] == round(100002 / py, 0)
    assert presale.resale_stats(items[:3]) == {"n": 3}


def test_notice_sale_rate_traces_to_notice_when_lumped():
    """12-31 점검 P2: 총수입만 적힌 고시(신월동 72)는 분양수입이 모델 값이라, 분양률 100%가 입력 경로 없는 모델 값으로
    적혔음 → 고시 항목을 입력으로 추적."""
    from imagent.estimate import estimator
    from imagent.model import housing_pfv
    addr = "서울특별시 양천구 신월동 72"
    d = Deal({"meta": {"sector": "dev_residential", "address": addr}})
    notice_registry.apply(d, addr)
    assert d.get("planning.rev_resi_sale_100m").method == "model"
    e = estimator.Estimator(d, housing_pfv.SPEC, "housing")
    e.hug_sale_rate(estimator.region_of(addr))
    sr = d.get("estimates.sale_rate_pct")
    assert sr.value == 100.0 and sr.method == "model" and "planning.rev_resi_sale_100m" in (sr.inputs or [])
    assert not (sr.source_id or "").startswith("HUG")
