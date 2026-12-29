"""소형 근생·상가주택 매입가: 비슷한 규모 동 전체 실거래 대지 평당 중앙값 × 대지면적."""
from __future__ import annotations

from imagent.collect import small_bldg
from imagent.deal import Deal
from imagent.estimate import estimator
from imagent.facts import Fact, Source

NRG = Source(id="MOLIT_RTMS_NRG_TRADE", title="국토교통부 실거래가 — 상업업무용 매매", method="api", as_of="2026-12")
SH = Source(id="MOLIT_RTMS_SH_TRADE", title="국토교통부 실거래가 — 단독/다가구 매매", method="api", as_of="2026-12")


def _deal(gfa=329.3, use="제2종근린생활시설", sector="op_retail", site=200.0):
    d = Deal({"meta": {"deal_id": "t", "sector": sector}})
    d.add_source(NRG)
    d.set_table("existing_buildings", "기존", [{"key": "use", "label": "u"}],
                [{"name": "A", "use": use, "etc_use": "", "tot_area": Fact(gfa, "㎡", NRG.id, "2026-12", "api")}])
    d.set("site.parcels_area_m2", Fact(site, "㎡", NRG.id, "2026-12", "api"))
    d.set("site.dong", Fact("명서동", None, NRG.id, "2026-12", "api"))
    return d


def _c(area, plot, amt, btype="일반", share="", dong="명서동", zone="제2종일반주거", src=NRG, **k):
    return {"src": src, "btype": btype, "share": share, "area_m2": area, "plottage_m2": plot, "amount_10k": amt,
            "date": "2026-10-01", "dong": dong, "land_use": zone, "use": "제2종근린생활", "built": 1995, **k}


def test_applies_only_to_small_retail_office():
    assert small_bldg.applies(_deal())
    assert not small_bldg.applies(_deal(gfa=12000))
    assert not small_bldg.applies(_deal(sector="dev_office"))


def test_select_and_purchase_price(monkeypatch):
    d = _deal()
    monkeypatch.setattr("imagent.collect.orchestrator.site_zoning", lambda deal: ("제2종일반주거지역", "토지특성"))
    comps = [_c(300, 200, 40000 + i * 1000) for i in range(6)]          # 대지 200㎡(60.5평) 4~4.5억
    comps += [_c(5000, 1500, 900000), _c(300, 200, 50000, btype="집합"), _c(300, 200, 50000, share="지분")]
    small_bldg.collect(d, None, "48121", 12, comps, {})
    t = d.table("small_sale_comps")
    assert len(t["rows"]) == 6                                           # 집합·지분·큰 건물 빠짐
    med = d.val("market.small_land_ppy_median")
    assert 700 < med < 760                                               # 4.25억 ÷ 60.5평 ≈ 703만원/평
    est = estimator.Estimator(d, {"purchase_price": (["assumptions.purchase_price"], "억원", "매입가")}, "operating")
    assert est.small_purchase_price()
    got = d.val("estimates.purchase_price")
    assert abs(got - round(med * 200 / 3.305785 / 1e4, 1)) < 0.05
    assert any(r["kind"] == "매입가 대조" for r in d.review)


def test_too_few_comps_leaves_blank(monkeypatch):
    d = _deal()
    monkeypatch.setattr("imagent.collect.orchestrator.site_zoning", lambda deal: ("", ""))
    small_bldg.collect(d, None, "48121", 12, [_c(300, 200, 40000), _c(310, 210, 41000)], {})
    assert d.get("market.small_land_ppy_median").is_blank
    assert any(r["kind"] == "소형 건물 실거래 부족" for r in d.review)


def test_housing_detected():
    assert small_bldg.has_housing(_deal(use="단독주택"))
    assert not small_bldg.has_housing(_deal())


def test_rural_trades_dropped_for_town_target():
    rows = [_c(300, 200, 40000, dong="명서동") for _ in range(5)] + [_c(300, 200, 5000, dong="동읍") for _ in range(5)]
    diag = {}
    use, steps = small_bldg.select(rows, 329.3, "", "명서동", False, diag)
    assert len(use) == 5 and "읍·면 제외" in steps and diag["pool"] == 10


def test_mixed_without_sh_still_filters_zone(monkeypatch):
    d = _deal(use="단독주택", gfa=329.3)
    monkeypatch.setattr("imagent.collect.orchestrator.site_zoning", lambda deal: ("제1종일반주거지역", "토지특성"))
    monkeypatch.setattr("imagent.collect.apis.rtms", lambda *a: (_ for _ in ()).throw(small_bldg.CollectError("403")))
    comps = [_c(300, 200, 40000, zone="제1종일반주거") for _ in range(5)] + [_c(300, 200, 90000, zone="일반상업") for _ in range(5)]
    small_bldg.collect(d, None, "48121", 1, comps, {})
    assert d.meta["small_bldg"]["zone"] == 5 and d.meta["small_bldg"]["sh_count"] == 0


def test_given_price_compared_with_trade_estimate(monkeypatch):
    d = _deal()
    d.add_source(Source(id="USER_ASSUMPTION", title="사용자 가정", method="human"))
    d.set("assumptions.purchase_price", Fact(9.0, "억원", "USER_ASSUMPTION", "2026-12", "human"))
    monkeypatch.setattr("imagent.collect.orchestrator.site_zoning", lambda deal: ("", ""))
    small_bldg.collect(d, None, "48121", 12, [_c(300, 200, 40000 + i * 1000) for i in range(6)], {})
    est = estimator.Estimator(d, {"purchase_price": (["assumptions.purchase_price"], "억원", "매입가")}, "operating")
    assert est.small_purchase_price()
    assert d.get("estimates.purchase_price").is_blank                 # 넣은 값 그대로
    r = [x for x in d.review if "넣은 매입가 9.0억원" in x["reason"]]
    assert r and "% 높음" in r[0]["reason"] and "실거래 기준 추정" in r[0]["reason"]
