"""토지가 3방식·자산별 가정 추정. 거래는 모두 지어낸 합성값이다."""
import pytest

from imagent.collect import land_trades
from imagent.collect import orchestrator as orc
from imagent.deal import Deal
from imagent.estimate import asset_inputs as ai, estimator, land_value as lv
from imagent.facts import Fact, Source
from imagent.model import datacenter_dev

SITE = {"dong": "가상동", "sigungu": "가상시", "zone": "일반공업지역", "jimok": "공장용지", "area_m2": 2000.0, "official_won_m2": 300_000,
        "lawd": "99999"}


def _t(date="2026-05-01", dong="가상동", area=1000.0, won=600_000, zone="일반공업", jimok="공장용지", kind="land", **k):
    return {"kind": kind, "date": date, "dong": dong, "jimok": jimok, "land_use": zone, "area_m2": area, "amount_10k": area * won / 1e4, **k}


THREE = [_t(area=900), _t(area=1000, won=700_000), _t(area=1100, won=800_000)]


def test_trades_never_mix_other_zones():
    cheap = [_t(area=5000 + i, won=10_000, zone="계획관리", jimok="임야") for i in range(50)]
    e = lv.by_trades(SITE, cheap + THREE)
    assert e["base"] == 700_000 and e["n"] == 3 and e["excluded"]["용도지역이 다름"] == 50
    few = lv.by_trades(SITE, cheap + THREE[:2])
    assert few["base"] is None and few["confidence"] == "none" and "2건" in few["missing"][0]


def test_trades_exclusions_and_repeat_sale():
    bad = [_t(area=20), _t(area=950, share="지분"), _t(area=960, jimok="구거"), _t(area=970, jimok="전"),
           _t(area=500, kind="factory", plottage_m2=980.0)]
    again = _t(date="2023-05-01", area=1000, won=100_000)          # 같은 땅의 옛 거래는 세지 않는다
    e = lv.by_trades(SITE, bad + THREE + [again])
    assert e["n"] == 3 and e["base"] == 700_000 and sum(e["excluded"].values()) == 6
    open_yard = {**_t(area=40, kind="factory", plottage_m2=1200.0), "amount_10k": 1200 * 90.0}
    assert lv.by_trades(SITE, THREE + [open_yard])["n"] == 4       # 건물이 거의 없는 공장·창고는 토지 거래로 본다


def test_trades_outlier_time_and_size():
    e = lv.by_trades({**SITE, "area_m2": 50_000}, THREE + [_t(area=1300, won=50_000)], {"202604": 5.0, "202606": 10.0})
    assert e["n"] == 3 and len(e["outliers"]) == 1
    assert e["base"] == 770_000                                    # 계약한 달 뒤의 변동률만 곱한다
    assert e["confidence"] == "low" and "가장 큰 사례" in e["missing"][0]


def test_tier_widens_but_keeps_rural_apart():
    town = [_t(dong="먼면 산리", area=3000 + i, won=200_000) for i in range(5)]
    e = lv.by_trades(SITE, [_t(area=900), _t(dong="옆동", area=1000, won=700_000), _t(dong="옆동", area=1100, won=800_000)] + town)
    assert e["base"] == 700_000 and "동 지역" in e["steps"][0]["value"]


def test_official_method_with_and_without_trades():
    t = lv.by_trades(SITE, THREE)
    o = lv.by_official(SITE, t, {"price": 280_000, "median": 280_000}, 1.02)
    assert o["base"] == pytest.approx(700_000 * 300 / 280, abs=1)
    ratio = lv.evidence()["land"]["realization_pct"]["value"] / 100
    assert o["check"] == pytest.approx(300_000 * 1.02 / ratio, abs=1)
    alone = lv.by_official(SITE, lv.by_trades(SITE, []), None, None)
    assert alone["base"] == pytest.approx(300_000 / ratio, abs=1) and alone["low"] == 300_000 and alone["missing"]


def test_residual_matches_massing_screen_formula():
    """규모검토 화면 landMax: (매출 − soft×(1+ks)) ÷ ((1+취득세)×(1+kl)). 목표 이익 0% 면 같은 값이어야 한다."""
    yr, soft, total = 3.0, 500.0, 900.0
    kl, ks = yr * .055 + .015, yr / 2 * .055 + .015
    assert lv.residual(total, soft, 36, 0) == pytest.approx((total - soft * (1 + ks)) / (1.046 * (1 + kl)))
    need = lv.needed_revenue(100, soft, 36, 10)
    assert lv.residual(need, soft, 36, 10) == pytest.approx(100)


def test_ceiling_is_not_averaged_into_price():
    case = {"base": {"revenue": 900.0, "cost": 500.0, "months": 36}}
    r = lv.land_estimate(SITE, THREE, ceiling=lv.by_residual(2000, case))
    assert r["summary"]["base"] == r["trades"]["base"] == 700_000
    assert r["summary"]["total_100m"]["base"] == 14.0 and r["summary"]["verdict"] == "시세에 사도 목표 이익이 남음"
    poor = lv.land_estimate(SITE, THREE, ceiling=lv.by_residual(2000, {"base": {"revenue": 500.0, "cost": 500.0, "months": 36}}))
    assert poor["summary"]["verdict"] == "시세에 사면 목표 이익이 안 남음" and poor["summary"]["needed_revenue_100m"] > 500


def test_no_official_no_trades_is_blank():
    r = lv.land_estimate({**SITE, "official_won_m2": None}, [])
    assert r["summary"]["base"] is None and r["summary"]["missing"]


def test_dc_capacity_binding_limit():
    big = ai.dc_capacity(60_000, "강원 가상시", today="2026-12-28")
    assert big["base"] == 40 and big["binding"] == "22.9kV 수전 한도" and big["missing"] and "면제 대상이 될 수 있음" in big["flags"][0]
    small = ai.dc_capacity(5_000, "강원 가상시")
    assert small["binding"] == "연면적" and small["base"] < 10 and not any("영향평가" in f for f in small["flags"])
    reply = ai.dc_capacity(60_000, "서울 가상구", grid_mw=15)
    assert reply["base"] == 15 == reply["high"] and not reply["missing"] and "면제" not in reply["flags"][0]
    assert ai.dc_capacity(None)["base"] is None
    for e in (big, small, reply):
        assert e["low"] <= e["base"] <= e["high"]


def test_dc_price_uses_one_mw_basis_and_region():
    out, metro = ai.dc_price("강원 가상시"), ai.dc_price("경기도 가상시")
    assert out["n"] == 1 and out["base"] < metro["low"] and out["high"] > out["base"]
    for d in lv.evidence()["datacenter"]["deals"]:
        assert d["url"].startswith("http") and (d.get("it_mw") or d.get("exclude"))


def test_inputs_for_every_asset_say_what_is_missing():
    for asset in lv.evidence()["needs"]:
        for e in ai.inputs_for(asset, "서울 가상구", 10_000):
            assert e["label"] and (e["base"] is not None or e["missing"]), (asset, e["key"])
    comps = [{"date": "2026-05-01", "dong": "가상동", "area_m2": 80.0 + i, "amount_10k": 80_000.0} for i in range(12)]
    assert ai.inputs_for("housing", trades=comps, dong="가상동")[0]["confidence"] == "medium"


def test_gather_stops_when_enough_and_survives_missing_api(monkeypatch):
    calls = []

    def fake(c, kind, lawd, ymd):
        calls.append(kind)
        if kind == "indu_trade":
            raise land_trades.CollectError("등록되지 않은 서비스")
        return [_t(date=f"{ymd[:4]}-{ymd[4:]}-01", area=1000.0 + len(calls))], None
    monkeypatch.setattr(land_trades.apis, "rtms", fake)
    trades, notes = land_trades.gather(None, SITE)
    assert calls.count("indu_trade") == 1 and calls.count("land_trade") == 12 and len(trades) == 12 and len(notes) == 1


def test_change_index_reads_all_pages(monkeypatch):
    monkeypatch.setenv("REB_KEY", "x")
    row = lambda n, t, v: {"CLS_FULLNM": n, "WRTTIME_IDTFR_ID": t, "DTA_VAL": v}
    pages = {1: [row("서울>다른구", "202601", "9")] * 1000, 2: [row("경기>가상시>을구", "202602", "0.9"), row("경기>가상시", "202602", "0.2")]}

    class C:
        def get(self, url, p):
            return {"SttsApiTblData": [{"row": pages[p["pIndex"]]}]}, "t"
    assert land_trades.change_index(C(), "경기도", "가상시", "202601", "202612") == {"202602": 0.2}


# ── 기존 사업수지 토지비: 다른 용도지역 거래로 채우던 문제
def _deal(n_same):
    d, s = Deal({"meta": {"sector": "dev_datacenter"}}), Source(id="S", title="t", method="api")
    d.add_source(s)
    d.set("site.zoning", Fact("일반공업지역", None, "S", None, "api"))
    d.set("site.parcels_area_m2", Fact(2000.0, "㎡", "S", None, "api"))
    d.set_table("parcels", "p", [{"key": "jibun", "label": "j"}], [{"jibun": "1", "area": Fact(2000.0, "㎡", "S", None, "api"),
                "price": Fact(300_000, "원/㎡", "S", None, "api"), "zoning": Fact("일반공업지역", None, "S", None, "api")}])
    lands = [{**_t(date=f"2026-11-{1 + i % 28:02d}", area=3000.0, won=10_000, zone="보전관리"), "src": s} for i in range(80)]
    lands += [{**_t(date="2026-01-05", area=1000.0 + i, won=600_000), "src": s} for i in range(n_same)]
    orc._land_comps_to_deal(d, lands)
    return d


def test_land_comps_keep_same_zone_before_cutting_table():
    d = _deal(3)
    assert d.val("market.land_comps_used") == 3 and d.val("market.land_ppy_median") == pytest.approx(198, abs=1)
    assert len(d.table("land_comps")["rows"]) == orc.LAND_ROWS


def test_land_cost_falls_back_to_official_price_not_other_zones():
    d = _deal(1)
    assert d.get("market.land_ppy_median").is_blank and any("섞지 않음" in r["reason"] for r in d.review)
    est = estimator.Estimator(d, datacenter_dev.SPEC, "datacenter")
    est.land_cost()
    f = d.get("estimates.land_cost")
    assert f.value == pytest.approx(300_000 / 0.655 * 2000 / 1e8, abs=0.1) and "현실화율" in f.note


def test_land_value_tool(monkeypatch, tmp_path):
    """MCP 도구: 수집을 가짜로 바꿔 주소 → 세 방법·필요 가정까지 이어지는지."""
    from imagent import mcp_server
    from imagent.collect import land_appraisal
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)

    def fake_collect(d, address, **k):
        d.add_source(Source(id="S", title="t", method="api"))
        api = lambda v, u=None: Fact(v, u, "S", None, "api")
        for p, v in {"legal_dong_code": "9999910100", "jibun_address": "강원특별자치도 가상시 가상동 1-1", "pnu": "9999910100100010001",
                     "parcels_area_m2": 2000.0, "zoning": "일반공업지역"}.items():
            d.set(f"site.{p}", api(v))
        d.set_table("parcels", "p", [{"key": "jibun", "label": "j"}], [{"jibun": "1-1", "area": api(2000.0), "price": api(300_000),
                    "zoning": api("일반공업지역"), "category": api("공장용지"), "land_use": api("공업용")}])
    seen = {}

    def fake_index(c, sido, sigungu, a, b):
        seen.update(sido=sido, sigungu=sigungu)
        return {}
    monkeypatch.setattr(orc, "collect", fake_collect)
    monkeypatch.setattr(land_trades, "gather", lambda c, site, **k: (seen.update(dong=site["dong"]) or THREE, []))
    monkeypatch.setattr(land_trades, "change_index", fake_index)
    monkeypatch.setattr(land_appraisal, "standard_lands", lambda *a: ([{"price": 280_000.0, "zone": "일반공업지역", "land_use": "공업용"}], None))
    r = mcp_server.land_value("강원 가상시 가상동 1-1", "datacenter", gfa_m2=60_000)
    assert seen == {"sido": "강원특별자치도", "sigungu": "가상시", "dong": "가상동"} and not r["notes"]
    assert r["land"]["summary"]["base"] == 700_000 and r["land"]["residual"]["total_100m"]["base"] < 0
    assert r["inputs"][0]["key"] == "capacity_mw" and r["inputs"][0]["base"] == 40
    with pytest.raises(ValueError):
        mcp_server.land_value("가상동 1", "없는자산")

    # 필지 두 개, 용도지역이 다름: 용도지역마다 거래를 따로 찾고 합계를 낸다
    zones = []

    def two(d, address, **k):
        fake_collect(d, address)
        row = lambda zone, area: {"jibun": zone, "area": Fact(area, None, "S", None, "api"), "price": Fact(300_000, None, "S", None, "api"), "zoning": Fact(zone, None, "S", None, "api")}  # noqa: E731
        d.set_table("parcels", "p", [{"key": "jibun", "label": "j"}], [row("일반공업지역", 2000.0), row("자연녹지지역", 500.0)])
        return {"extra_parcels": k["extra_addresses"][0]}
    monkeypatch.setattr(orc, "collect", two)
    monkeypatch.setattr(land_trades, "gather", lambda c, site, **k: (zones.append((site["zone"], site["area_m2"])) or THREE, []))
    r = mcp_server.land_value("강원 가상시 가상동 1-1", "office", extra_addresses=["ok"])
    assert zones == [("일반공업지역", 2000.0), ("자연녹지지역", 500.0)] and r["parcels"] == 2 and len(r["land"]["parts"]) == 2
    with pytest.raises(ValueError, match="모두 찾지 못해"):
        mcp_server.land_value("강원 가상시 가상동 1-1", "office", extra_addresses=["일부 실패: 1-2"])


def test_joined_parcels_are_priced_by_zone():
    """용도지역이 다른 필지는 따로 추정해 더하고, 하나라도 모르면 합계를 내지 않는다."""
    est = lambda zone, area, won: ({"zone": zone, "area_m2": area, "official_won_m2": won}, lv.land_estimate({"zone": zone, "area_m2": area, "official_won_m2": won}, []))  # noqa: E731
    a, b = est("일반상업지역", 1000, 5_000_000), est("제2종일반주거지역", 3000, 1_000_000)
    r = lv.combine([a, b])
    tot = [x[1]["summary"]["total_100m"]["base"] for x in (a, b)]
    assert r["summary"]["total_100m"]["base"] == pytest.approx(sum(tot), abs=0.2) and len(r["parts"]) == 2
    assert lv.combine([a])["summary"] == a[1]["summary"]
    none = lv.combine([a, est("자연녹지지역", 500, None)])["summary"]
    assert none["base"] is None and "자연녹지지역" in none["missing"][0]
