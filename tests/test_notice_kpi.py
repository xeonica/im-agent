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


def test_notice_fit_never_cuts():
    """모델 지출이 고시 총지출보다 크면 줄이지 않는다."""
    d = Deal({"meta": {}})
    d.set("planning.notice_cost_total_100m", Fact.model(100.0, "억원", ["x"]))
    calls = []
    import imagent.model.pfv_dev as pd
    orig = pd.compute
    pd.compute = lambda p, k: calls.append(p.get("other_dev_cost")) or {"tdc": 500.0}
    try:
        out = pfv_runner.notice_fit(d, {"land_cost": 100.0}, {"tdc": 500.0}, "housing")
    finally:
        pd.compute = orig
    assert out["tdc"] == 500.0 and d.meta["notice_fit"]["other_dev_cost"] == 0
    assert any(r["kind"] == "고시 총지출 준용" and "맞춤 조정 안 함" in r["reason"] for r in d.review)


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
