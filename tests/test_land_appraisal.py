import datetime as dt

from imagent.collect import land_appraisal as la
from imagent.deal import Deal
from imagent.facts import Fact, Source


class FakeClient:
    def __init__(self, refer, reb):
        self.refer, self.reb, self.calls = refer, reb, []

    def get(self, url, params):
        self.calls.append((url, params))
        if "getReferLandPriceAttr" in url:
            return self.refer(params), "2026-12-27T00:00:00"
        return self.reb(params), "2026-12-27T00:00:00"


def _deal():
    d = Deal({"meta": {"sector": "dev_residential"}})
    d.add_source(Source(id="T", title="t"))
    d.set("site.pnu", Fact("1147010100100720001", None, "T", None, "api"))
    d.set("site.jibun_address", Fact("서울특별시 양천구 신월동 72-1", None, "T", None, "api"))
    d.set("site.zoning", Fact("제2종일반주거지역", None, "T", None, "api"))
    d.set_table("parcels", "p", [{"key": "jibun", "label": "j"}],
                [{"jibun": "72-1", "area": Fact(1000.0, "㎡", "T", None, "api"), "price": Fact(3_000_000, "원/㎡", "T", None, "api"),
                  "zoning": Fact("제2종일반주거지역", None, "T", None, "api"), "land_use": Fact("단독", None, "T", None, "api")}])
    d.set("market.land_ppy_median", Fact.model(2000.0, "만원/평", [], "같은 용도지역 4건 평당가 중앙값"))
    d.set("planning.prior_asset_100m", Fact(150.0, "억원", "T", None, "api", note="추정액: 토지 = 2025 개별공시지가 × 면적 × 보정률 2.2, 건물 포함"))
    d.set("planning.lot_area_m2", Fact(800.0, "㎡", "T", None, "api"))
    return d


def test_appraisal_steps_and_compare(monkeypatch):
    monkeypatch.setenv("VWORLD_KEY", "x"); monkeypatch.setenv("REB_KEY", "x")
    refer = lambda p: {"referLandPrices": {"field": [
        {"pnu": "1", "pblntfPclnd": "2,800,000", "prposAreaNm1": "제2종일반주거지역", "ladUseSittnNm": "단독"},
        {"pnu": "2", "pblntfPclnd": "3,400,000", "prposAreaNm1": "제2종일반주거지역", "ladUseSittnNm": "연립"},
        {"pnu": "3", "pblntfPclnd": "9,000,000", "prposAreaNm1": "일반상업지역", "ladUseSittnNm": "상업용"}]}}
    reb = lambda p: {"SttsApiTblData": [{"head": []}, {"row": [
        {"CLS_FULLNM": "서울>양천구", "WRTTIME_IDTFR_ID": "202601", "DTA_VAL": "0.5"},
        {"CLS_FULLNM": "서울>양천구", "WRTTIME_IDTFR_ID": "202602", "DTA_VAL": "0.5"},
        {"CLS_FULLNM": "서울>강남구", "WRTTIME_IDTFR_ID": "202601", "DTA_VAL": "9"}]}]}
    d, st = _deal(), {}
    out = la.apply(d, FakeClient(refer, reb), st, today=dt.date(2026, 12, 27))
    assert out["std"] == 2_800_000 and out["n_std"] == 2           # 같은 용도지역·같은 이용상황
    assert abs(out["time"] - 1.005 ** 2) < 1e-9 and out["indiv"] == round(3_000_000 / 2_800_000, 3)
    trade_m2 = 2000 * 1e4 / la.M2_PER_PY
    assert out["other"] == round(trade_m2 / (3_100_000 * 1.005 ** 2), 3)
    cmp = d.meta["land_compare"]
    assert cmp["area_eff"] > 0 and cmp["prior_mult"] == 2.2 and "rest" in cmp
    assert any(r["kind"] == "토지비 비교(감정평가 방식 추정)" for r in d.review)
    assert d.table("land_appraisal")["rows"][0]["item"] == "비교표준지 공시지가"


def test_appraisal_without_change_rate_keeps_one(monkeypatch):
    monkeypatch.setenv("VWORLD_KEY", "x"); monkeypatch.setenv("REB_KEY", "x")
    refer = lambda p: {"referLandPrices": {"field": [{"pblntfPclnd": "2800000", "prposAreaNm1": "제2종일반주거지역"}]}}
    reb = lambda p: {"SttsApiTblData": [{"row": []}]}
    d, st = _deal(), {}
    out = la.apply(d, FakeClient(refer, reb), st, today=dt.date(2026, 12, 27))
    assert out["time"] == 1.0 and "land_change" in st
    assert "1.00(확인 필요)" in d.table("land_appraisal")["rows"][1]["basis"]


def test_purchase_area_uses_notice_zone_when_walk_overreaches():
    d = _deal()
    d.set("planning.zone_area_m2", Fact(1000.0, "㎡", "T", None, "api"))
    mk = lambda j, a, p: {"rel": "구역 안", "jimok": j, "area": Fact.model(a, "㎡", []), "price": Fact(p, "원/㎡", "T", None, "api")}
    d.set_table("zone_flag_parcels", "z", [{"key": "rel", "label": "r"}], [mk("대", 1500.0, 3e6), mk("도", 500.0, 1e6)])
    a, avg, why = la._purchase_area(d)
    assert a == 1000.0 * 0.75 and avg == 3e6 and "고시 구역면적" in why


def test_purchase_area_skips_single_parcel_when_lot_is_much_larger(monkeypatch):
    monkeypatch.setenv("VWORLD_KEY", "x"); monkeypatch.setenv("REB_KEY", "x")
    d = _deal()
    d.set("planning.lot_area_m2", Fact(37000.0, "㎡", "T", None, "api"))   # 구역 필지를 못 모아 대표 필지 1,000㎡만 남음
    a, avg, why = la._purchase_area(d)
    assert a is None and avg == 3_000_000 and "구하지 못함" in why
    refer = lambda p: {"referLandPrices": {"field": [{"pblntfPclnd": "2800000", "prposAreaNm1": "제2종일반주거지역"}]}}
    la.apply(d, FakeClient(refer, lambda p: {"SttsApiTblData": [{"row": []}]}), {}, today=dt.date(2026, 12, 27))
    cmp = d.meta["land_compare"]
    assert cmp["area_eff"] is None and cmp["appraisal"] > 1000 and "rest" in cmp
