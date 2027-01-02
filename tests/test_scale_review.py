"""규모검토: 일조 사선·건폐율·높이로 층을 쌓는 계산, 추정 용적률 연결, 주차, PPT 까지. 모든 필지는 합성 데이터."""
import math

import pytest

from imagent import mcp_server
from imagent.collect import site_shape
from imagent.deal import Deal
from imagent.estimate import scale_review as sr
from imagent.estimate.estimator import Estimator
from imagent.facts import Fact, Source
from imagent.model import housing_pfv, office_dev

LON, LAT = 127.0, 37.5
KX, KY = 111320 * math.cos(math.radians(LAT)), 110540


def rect(x0, y0, x1, y1):
    return [(LON + x / KX, LAT + y / KY) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))]


def deal(zone, w, h, open_=(), sector="dev_office", address="서울특별시 강남구 역삼동 1", facts=None, shape=True):
    d = Deal({"meta": {"deal_id": "t", "sector": sector, "address": address}})
    d.add_source(Source(id="S", title="합성"))
    f = lambda v, u=None: Fact(v, u, "S", method="human")  # noqa: E731
    d.set_table("parcels", "필지", [{"key": "zoning"}, {"key": "area"}], [{"zoning": f(zone), "area": f(w * h, "㎡")}])
    d.set("site.parcels_area_m2", f(w * h, "㎡"))
    for k, v in (facts or {}).items():
        d.set(k, f(v))
    if shape:
        d.meta["site_shape"] = {"source_id": "S", "area_m2": w * h, "rings": [rect(0, 0, w, h)],
                                "open": [{"jimok": "도", "ring": r} for r in open_]}
    return d


def run(d, spec=office_dev.SPEC, kind="office"):
    e = Estimator(d, spec, kind)
    e.far_legal()
    sr.envelope(e)
    e.design_defaults()
    e.floors()
    sr.tables(e)
    return e


def test_daylight_steps_follow_2026_law():
    assert [sr.daylight_setback(z) for z in (9, 10, 10.1, 17, 17.1, 30)] == [1.5, 1.5, 5, 5, 17.1 / 2, 15]


def test_strip_area_and_road_opposite_side():
    st = sr.strips([rect(0, 0, 20, 30)], [rect(-50, 30, 80, 38)])
    assert sr.strip_area(st) == pytest.approx(600, rel=1e-3)
    assert st[0][3] - st[0][2] == pytest.approx(8, rel=1e-3)          # 북쪽 도로 8m 건너편이 기준선
    # 높이 20m → 10m 이격, 도로 8m 를 빼면 대지 안 2m 만 비움(남쪽 0.5m 이격)
    assert sr.floor_limit(st, 20, True, 0.5) == pytest.approx(20 * (30 - 2 - 0.5), rel=1e-3)
    no_road = sr.strips([rect(0, 0, 20, 30)])
    assert sr.floor_limit(no_road, 20, True, 0.5) == pytest.approx(20 * (30 - 10 - 0.5), rel=1e-3)
    assert sr.floor_limit(no_road, 20, False, 0.5) == pytest.approx(20 * 29, rel=1e-3)


def test_road_lot_holes_are_not_road():
    """블록을 둘러싼 도로 필지: 대지 북쪽 8m 만 도로이고 그 너머 블록(구멍)은 도로가 아니다."""
    def road(**k):
        _, _, north, line = sr.strips([rect(0, 0, 20, 30)], [rect(-50, -8, 70, 100)], **k)[0]
        return line - north
    holes = [[rect(-42, 0, 62, 30), rect(-42, 38, 62, 92)]]
    assert road() == pytest.approx(70, abs=0.05)                      # 구멍을 안 빼면 블록 전체가 도로가 된다
    assert road(open_rest=holes) == pytest.approx(8, abs=0.05)
    assert road(open_rest=holes, housing=True) == pytest.approx(4, abs=0.05)


def test_l_shape_and_adjoining_parcels():
    L = [(LON + x / KX, LAT + y / KY) for x, y in ((0, 0), (20, 0), (20, 10), (10, 10), (10, 30), (0, 30), (0, 0))]
    assert sr.strip_area(sr.strips([L])) == pytest.approx(400, rel=1e-3)
    two = sr.strips([rect(0, 0, 20, 10), rect(0, 10, 20, 30)])        # 붙은 두 필지는 한 대지: 가운데 경계는 사선 기준이 아님
    assert len(two) == sr.COLUMNS and sr.strip_area(two) == pytest.approx(600, rel=1e-3)


def test_commercial_site_fills_far_without_daylight():
    d = deal("일반상업지역", 40, 50, address="서울특별시 강남구 역삼동 1")
    run(d)
    assert d.val("scale.binding") == "용적률" and d.val("scale.far_pct") == pytest.approx(800)
    assert d.val("scale.floors") == math.ceil(800 / 60) and d.val("estimates.far_pct") == 800
    assert d.val("estimates.floors_above") == 14
    assert d.val("scale.parking_spaces") == 160                       # 16,000㎡ ÷ 100㎡
    lim = {r["item"]: r for r in d.table("scale_limits")["rows"]}
    assert lim["조경 면적(㎡)"]["limit"].value == 300 and lim["공개공지(㎡)"]["limit"].value == 200
    assert lim["높이(m)"]["verdict"] == "확인 필요" and lim["일조 사선(정북)"]["verdict"] == "해당 없음"
    assert not d.validate()


def test_daylight_lowers_estimated_far_and_feeds_model():
    d = deal("제3종일반주거지역", 40, 12)                                # 남북으로 얕은 대지: 위층이 깎임
    run(d)
    far = d.val("estimates.far_pct")
    assert far < 250 and far == pytest.approx(d.val("scale.far_pct"), abs=0.11)
    assert d.val("scale.binding") == "일조 사선"
    assert d.get("estimates.far_pct").status == "review" and "규모검토" in d.get("estimates.far_pct").note
    # 손계산: 층고 4.2m → 1·2층 40×min(12−1.5−0.5, 건폐율 6m) = 240, 3층(12.6m) 40×6 = 240, 4층(16.8m) 5m 이격 40×6=240, 5층(21m) 40×1 = 40 < 60
    assert [round(r["sum"].value) for r in d.table("scale_floors")["rows"]] == [960]
    assert d.val("scale.floors") == 4 and far == pytest.approx(200, abs=0.11)


def test_user_far_is_kept_and_flagged():
    d = deal("제3종일반주거지역", 40, 12, facts={"assumptions.far_pct": 250})
    run(d)
    assert d.get("estimates.far_pct").is_blank and d.val("scale.far_limit_pct") == 250
    assert any(r["kind"] == "규모검토" and "바꾸지 않음" in r["reason"] for r in d.review)


def test_without_outline_result_is_reference_only():
    d = deal("제3종일반주거지역", 40, 12, shape=False)
    run(d)
    assert "정사각형" in d.val("scale.basis") and d.val("estimates.far_pct") == 250


def test_redevelopment_zone_far_not_replaced():
    d = deal("제3종일반주거지역", 40, 12)
    d.set_table("land_use_plan", "계획", [{"key": "name"}], [{"name": "정비구역", "relation": "포함"}])
    run(d)
    assert d.val("estimates.far_pct") == 250


def test_height_limit_binds_and_nothing_when_zone_unknown():
    d = deal("일반상업지역", 40, 50, facts={"assumptions.height_limit_m": 30})
    run(d)
    assert d.val("scale.floors") == 7 and d.val("scale.binding") == "최고높이"      # 30 ÷ 4.2
    assert d.val("estimates.far_pct") == pytest.approx(420)
    d2 = deal("", 40, 50)
    run(d2)
    assert d2.table("scale_limits") is None


def test_national_bcr_outside_seoul_and_mixed_zones():
    d = deal("일반상업지역", 40, 50, address="경기도 성남시 분당구 정자동 1")
    run(d)
    assert d.val("scale.bcr_limit_pct") == 80 and d.val("scale.parking_spaces") == round(2000 * 13 / 150)
    assert "조경 면적(㎡)" not in {r["item"] for r in d.table("scale_limits")["rows"]}


def test_housing_parking_per_unit():
    assert sr.housing_rate(84, True) == pytest.approx(84 / 75) and sr.housing_rate(100, True) == pytest.approx(100 / 65)
    assert sr.housing_rate(25, True) == 0.5 and sr.housing_rate(59, True) == 0.8
    assert sr.housing_rate(59, False) == 0.7 and sr.housing_rate(84, False) == 1.0
    d = deal("제3종일반주거지역", 60, 60, sector="dev_residential")
    run(d, housing_pfv.SPEC, "housing")
    n = d.val("estimates.units_small")
    assert d.val("scale.parking_spaces") == math.floor(n * 84 / 75 + 0.5)


class _C:
    def __init__(self, feats):
        self.feats = feats

    def get(self, url, params, **kw):
        fs = [{"properties": {"pnu": p, "jibun": j}, "geometry": {"type": "Polygon", "coordinates": [r]}} for p, j, r in self.feats]
        return {"response": {"status": "OK", "page": {"total": 1},
                             "result": {"featureCollection": {"features": fs}}}}, "2026-12-28T00:00:00"


def test_site_shape_collect(monkeypatch):
    monkeypatch.setenv("VWORLD_KEY", "x")
    d = deal("제3종일반주거지역", 20, 30, shape=False)
    feats = [("A", "1대", rect(0, 0, 20, 30)), ("R", "2도", rect(-900, 30, 900, 38)), ("N", "3대", rect(0, 38, 20, 60))]
    st = {}
    site_shape.collect(d, _C(feats), ["A"], LON, LAT, st)
    s = d.meta["site_shape"]
    assert st["site_shape"].startswith("ok") and len(s["rings"]) == 1 and [o["jimok"] for o in s["open"]] == ["도"]
    site_shape.collect(d, _C(feats), ["A", "B"], LON, LAT, st)          # 필지 하나를 못 찾으면 쓰지 않음
    assert "site_shape" not in d.meta and "1개만" in st["site_shape"]


@pytest.mark.parametrize("sector,extra", [("dev_office", {}), ("dev_residential", {})])
def test_make_im_has_scale_slide_and_numbers_match(tmp_path, monkeypatch, sector, extra):
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)
    a = {"site_area_m2": 2000, "far_pct": 400, "bcr_pct": 60, "height_limit_m": 40, "land_cost": 500, **extra}
    r = mcp_server.make_im("서울특별시 중구 가상로 1", sector, name="가상 개발", assumptions=a, collect=False, design="layout")
    assert r["check"]["pass"], r["check_detail"]
    from imagent.render.versions import slide_texts
    txt = " ".join(t for sl in slide_texts(r["files"]["IM.pptx"]) for t in sl["texts"])
    assert "규모검토" in txt and "배치 대안 비교" in txt


def test_scale_review_tool(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)
    r = mcp_server.scale_review("서울특별시 중구 가상로 1", "dev_office", collect=False,
                                assumptions={"site_area_m2": 2000, "far_pct": 400, "bcr_pct": 50})
    assert r["summary"]["scale.floors"]["value"] == 8 and len(r["scale_options"]) == 3 and r["limits_note"]
    assert "error" in mcp_server.scale_review("서울특별시 중구 가상로 1", "dev_office", collect=False)
    with pytest.raises(ValueError):
        mcp_server.scale_review("서울특별시 중구 가상로 1", "op_office", collect=False)
    assert "height_limit_m" in mcp_server.assumption_fields("dev_office")["assumptions"]


@pytest.mark.parametrize("step", ["envelope", "tables", "_floors_broken"])
def test_scale_failure_does_not_stop_the_im(tmp_path, monkeypatch, step):
    """규모검토가 무엇으로 실패하든 IM 은 만들어지고 검토 메모에 남는다."""
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)

    def boom(*_a, **_k):
        raise KeyError("고장")
    monkeypatch.setattr(sr, step if hasattr(sr, step) else "parking", boom)
    a = {"site_area_m2": 2000, "far_pct": 400, "bcr_pct": 60, "land_cost": 500}
    r = mcp_server.make_im("서울특별시 중구 가상로 1", "dev_office", name="가상 개발", assumptions=a, collect=False, design="layout")
    assert r["check"]["pass"], r["check_detail"]
    from imagent.render.versions import slide_texts
    assert "IM.pptx" in r["files"] and "배치 대안 비교" not in " ".join(t for s in slide_texts(r["files"]["IM.pptx"]) for t in s["texts"])


def test_failed_step_rolls_back_estimates():
    d = deal("제3종일반주거지역", 40, 50)
    e = Estimator(d, office_dev.SPEC, "office")
    e.far_legal()
    before, n = d.val("estimates.far_pct"), len(d.review)

    def half(est):
        est.put("far_pct", 1.0, "%", "MODEL", "반쯤 고친 값", ["deal.name"])
        d.tables["scale_limits"] = {}
        raise ZeroDivisionError
    assert not sr.guarded(e, half)
    assert d.val("estimates.far_pct") == before and "scale_limits" not in d.tables and len(d.review) == n + 1


def test_seoul_industrial_home_far_explains_exception():
    d = deal("준공업지역", 40, 50, sector="dev_officetel")
    Estimator(d, housing_pfv.SPEC, "housing").far_legal()
    assert d.val("estimates.far_pct") == 250 and any("400%" in r["reason"] for r in d.review)
    d = deal("준공업지역", 40, 50)
    Estimator(d, office_dev.SPEC, "office").far_legal()
    assert d.val("estimates.far_pct") == 400
    d = deal("준공업지역", 40, 50, sector="dev_mixed")
    Estimator(d, office_dev.SPEC, "office").far_legal()
    assert any("250%" in r["reason"] for r in d.review)


def test_seoul_commercial_housing_warns_residential_cap():
    d = deal("일반상업지역", 40, 50, sector="dev_mixed")
    Estimator(d, office_dev.SPEC, "office").far_legal()
    assert any("별표 16" in r["reason"] for r in d.review)
    d = deal("일반상업지역", 40, 50)
    Estimator(d, office_dev.SPEC, "office").far_legal()
    assert not any("별표 16" in r["reason"] for r in d.review)


def test_seoul_zone_rule():
    from imagent.estimate.scale_review import seoul_zone_rule as z
    assert z("서울 가구", ["일반상업지역"]) == "seoul-com" and z("서울 가구", ["준공업지역", "일반상업지역"]) == "seoul-ind"
    assert z("서울 가구", ["유통상업지역"]) == "" and z("부산 가구", ["일반상업지역"]) == ""


def test_absurd_far_still_ends():
    r = sr.stack(sr.square_strips(1000), 1000, 60, 1e9, 4, None, False, 0.5, 100)
    assert r["floors"] == sr.MAX_FLOORS and "층" in r["stop"]
