import math

from imagent.collect import comps_map, leasing
from imagent.deal import Deal
from imagent.facts import Fact, Source


def test_pixel_projection_center_and_direction():
    x, y = comps_map.to_pixel(127.03, 37.50, 127.03, 37.50)
    assert (x, y) == (512, 320)
    xe, _ = comps_map.to_pixel(127.04, 37.50, 127.03, 37.50)
    _, yn = comps_map.to_pixel(127.03, 37.51, 127.03, 37.50)
    assert xe > 512 and yn < 320                                  # 동쪽은 오른쪽, 북쪽은 위
    # 줌 15: 경도 0.01도 ≈ 256*2^15/360*0.01 ≈ 233px
    assert math.isclose(xe - 512, 256 * 2 ** 15 / 360 * 0.01, rel_tol=1e-9)
    assert math.isclose(comps_map.haversine_km(127.0, 37.5, 127.0, 37.6), 11.12, abs_tol=0.01)


def test_collect_with_fake_geocoder(tmp_path, monkeypatch):
    d = Deal(path=tmp_path / "deal.json")
    src = Source(id="API_X", title="테스트 좌표", method="api")
    d.add_source(src)
    d.set("site.lon", Fact(127.03, None, "API_X", None, "api"))
    d.set("site.lat", Fact(37.50, None, "API_X", None, "api"))
    d.set("site.road_address", Fact("서울특별시 강남구 테헤란로 152", None, "API_X", None, "api"))
    d.set_table("sale_comps", "매매", [], [{"dong": "역삼동"}, {"dong": "역삼동"}, {"dong": "삼성동"}])
    monkeypatch.setattr(leasing, "load", lambda path=None: [
        {"zone": "GBD", "gu": "강남구", "address": "강남구 테헤란로 1", "floors_listed": 3.0,
         "deposit_won_py": 1_000_000.0, "rent_won_py": 100_000.0, "mgmt_won_py": 40_000.0},
        {"zone": "GBD", "gu": "강남구", "address": "강남구 먼곳 9", "floors_listed": 1.0,
         "deposit_won_py": 1_000_000.0, "rent_won_py": 90_000.0, "mgmt_won_py": 0.0}])
    pts = {"서울특별시 강남구 테헤란로 1": (127.035, 37.501), "서울특별시 강남구 먼곳 9": (127.30, 37.70),
           "서울특별시 강남구 역삼동": (127.036, 37.499), "서울특별시 강남구 삼성동": (127.055, 37.51)}
    monkeypatch.setattr(comps_map, "geocode", lambda c, a: (*pts[a], src) if a in pts else None)
    monkeypatch.setattr(comps_map.apis, "vworld_map", lambda *a, **k: (_ for _ in ()).throw(comps_map.CollectError("no key")))
    st = {}
    comps_map.collect(d, None, st)
    lease = d.table("lease_comps_map")["rows"]
    assert [r["no"] for r in lease] == ["1"] and lease[0]["rent"].value == 10.0      # 먼 건물(2km 밖)은 뺌
    sale = d.table("sale_comps_map")["rows"]
    assert [r["no"] for r in sale] == ["A", "B"] and sale[0]["count"].value == 2
    assert (tmp_path / "assets" / "comps_map.png").read_bytes()[:4] == b"\x89PNG"
    assert d.get("images.comps_map").method == "model"                              # 배경지도 없이 그림
    assert st["comps_map"] == "ok(임대 1·매매 2)"
