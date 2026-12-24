from imagent.collect import nearby_plans
from imagent.deal import Deal
from imagent.facts import Fact, Source

LON, LAT = 126.9950, 37.5650


def sq(cx, cy, h=0.002):
    return {"type": "MultiPolygon", "coordinates": [[[[cx - h, cy - h], [cx + h, cy - h], [cx + h, cy + h], [cx - h, cy + h], [cx - h, cy - h]]]]}


class FakeClient:
    def __init__(self, resp):
        self.resp, self.params = resp, None

    def get(self, url, params):
        self.params = params
        return self.resp, "2026-12-25T00:00:00"


def resp(feats):
    return {"response": {"status": "OK", "result": {"featureCollection": {"features": feats}}}}


def test_plan_areas_inside_distance_kind(monkeypatch):
    monkeypatch.setenv("VWORLD_KEY", "x")
    feats = [
        {"properties": {"dgm_nm": "세운재정비촉진지구", "ntfc_de": "20231012"}, "geometry": sq(LON, LAT)},
        {"properties": {"dgm_nm": "을지로 지구단위계획구역"}, "geometry": sq(LON + 0.008, LAT)},
        {"properties": {"dgm_nm": "을지로 지구단위계획구역"}, "geometry": sq(LON + 0.008, LAT)},
        {"properties": {}, "geometry": sq(LON, LAT + 0.005)},
    ]
    c = FakeClient(resp(feats))
    out, src = nearby_plans.plan_areas(c, LON, LAT)
    assert c.params["geomFilter"] == f"POINT({LON} {LAT})" and c.params["buffer"] == 1000
    assert [d["name"] for d in out] == ["세운재정비촉진지구", "을지로 지구단위계획구역"]
    a, b = out
    assert a["inside"] and a["dist_km"] == 0 and a["kind"] == "정비사업" and a["date"] == "2023-10-12"
    assert not b["inside"] and 0.4 < b["dist_km"] < 0.7 and b["kind"] == "지구단위계획" and b["date"] is None


def test_collect_table_with_transport_facility(monkeypatch):
    monkeypatch.setenv("VWORLD_KEY", "x")
    d = Deal()
    lu = Source(id="API_VWORLD_LANDUSE", title="토지이용계획", publisher="국토교통부", as_of="2026-12-25", method="api")
    d.add_source(lu)
    d.set("site.lon", Fact.model(LON, "°", ["x"]))
    d.set("site.lat", Fact.model(LAT, "°", ["x"]))
    d.set_table("land_use_plan", "토지이용계획", [{"key": "name", "label": "지역"}], [
        {"pnu": "1", "name": Fact("중로1류(폭 20m~25m)", None, lu.id, lu.as_of, "api"), "relation": "접합"},
        {"pnu": "1", "name": Fact("일반상업지역", None, lu.id, lu.as_of, "api"), "relation": "포함"}])
    status = {}
    nearby_plans.collect(d, FakeClient(resp([{"properties": {"dgm_nm": "세운재정비촉진지구"}, "geometry": sq(LON, LAT)}])), status)
    rows = d.table("nearby_plans")["rows"]
    assert status["nearby_plans"] == "ok(1곳)"
    assert [r["kind"] for r in rows] == ["도시계획시설(교통)", "정비사업"]
    assert rows[0]["where"] == "대상지 접합" and rows[1]["where"] == "대상지 포함"
    assert d.val("planning.nearby_plan_count") == 1 and d.val("planning.nearby_redev_count") == 1


def test_collect_api_error_goes_to_review(monkeypatch):
    monkeypatch.setenv("VWORLD_KEY", "x")
    d = Deal()
    d.set("site.lon", Fact.model(LON, "°", ["x"]))
    d.set("site.lat", Fact.model(LAT, "°", ["x"]))
    status = {}
    nearby_plans.collect(d, FakeClient({"response": {"status": "ERROR", "error": {"code": "INVALID_KEY"}}}), status)
    assert "INVALID_KEY" in status["nearby_plans"] and d.table("nearby_plans") is None
    assert any(r["path"] == "tables.nearby_plans" for r in d.review)
