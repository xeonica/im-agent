import datetime as dt

from imagent.deal import Deal
from imagent.facts import Fact, Source
from imagent.model import cost_approach as ca


def _deal(approved):
    d = Deal()
    d.meta["sector"] = "op_office"
    d.add_source(Source(id="S", title="t"))
    d.set("market.land_ppy_median", Fact(10000, "만원/평", "S", None, "api"))
    d.set("site.parcels_area_m2", Fact(3305.785, "㎡", "S", None, "api"))
    d.set("model_inputs.purchase_price", Fact(3000, "억원", "S", None, "api"))
    d.set_table("existing_buildings", "t", [], [{"name": "본관", "tot_area": Fact(40000, "㎡", "S", None, "api"),
                                                "far_area": Fact(30000, "㎡", "S", None, "api"), "approved": approved}])
    return d


def test_cost_approach_value_and_ratio():
    y = dt.date.today().year - 10
    d = _deal(f"{y}0301")
    v = ca.build(d)
    assert d.val("valuation.cost_land") == 1000.0           # 1만원/평 × 1,000평 = 1,000억원
    assert d.val("valuation.cost_age") == 10 and d.val("valuation.cost_remain_pct") == 75.0
    assert abs(v - (1000 + d.get("valuation.cost_rcn").value * 0.75)) < 0.2
    assert d.val("valuation.cost_vs_price_pct") == round(v / 3000 * 100, 1)


def test_cost_approach_blank_and_old_building():
    d = _deal("19700101")
    ca.build(d)
    assert d.val("valuation.cost_remain_pct") == 0.0 and d.val("valuation.cost_value") == 1000.0
    d = _deal("20000101")
    d.set("market.land_ppy_median", Fact.blank("만원/평"))
    assert ca.build(d) is None and d.tables["cost_approach"]["rows"][0]["item"] == "계산 보류"
    d.meta["sector"] = "op_hotel"
    assert ca.build(d) is None
