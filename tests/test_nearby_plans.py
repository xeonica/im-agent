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


class MapClient(FakeClient):
    """데이터 API 는 구역 응답, 지도 API 는 흰 배경 PNG."""

    def get(self, url, params, kind="json", **kw):
        if kind == "bytes":
            import io
            from PIL import Image
            buf = io.BytesIO()
            Image.new("RGB", (1024, 640), "white").save(buf, "PNG")
            self.map_zoom = params["zoom"]
            return buf.getvalue(), "2026-12-26T00:00:00"
        return super().get(url, params)


def test_plan_map_overlay_draws_numbered_areas(tmp_path, monkeypatch):
    import io
    from PIL import Image
    monkeypatch.setenv("VWORLD_KEY", "x")
    d = Deal(path=tmp_path / "deal.json")
    d.set("site.lon", Fact.model(LON, "°", ["x"]))
    d.set("site.lat", Fact.model(LAT, "°", ["x"]))
    feats = [{"properties": {"dgm_nm": "세운재정비촉진지구"}, "geometry": sq(LON, LAT)},
             {"properties": {"dgm_nm": "을지로 지구단위계획구역"}, "geometry": sq(LON + 0.008, LAT)}]
    c, st = MapClient(resp(feats)), {}
    nearby_plans.collect(d, c, st)
    assert st["nearby_plans_map"] == "ok" and c.map_zoom == nearby_plans.MAP_ZOOM
    f = d.get("images.plan_map")
    assert f.value == "assets/plan_map.png" and f.source_id == "API_VWORLD_MAP"
    im = Image.open(tmp_path / "assets" / "plan_map.png").convert("RGB")
    cx, cy = nearby_plans._px(LON, LAT, nearby_plans.MAP_ZOOM)
    ex, _ = nearby_plans._px(LON + 0.008, LAT, nearby_plans.MAP_ZOOM)
    east = im.getpixel((int(512 + ex - cx), 320))               # 동쪽 구역 번호 원(파랑)
    assert east[2] > east[0] and east != (255, 255, 255)
    assert im.getpixel((512, 320)) == (20, 20, 20)               # 대상지 표시
    assert [r["no"] for r in d.table("nearby_plans")["rows"]] == ["1", "2"]
    # 지구단위계획 구역이 지도 밖이라도 그림은 깨지지 않음
    png = nearby_plans.overlay(_png(), LON, LAT,
                               [{"kind": "정비사업", "ring": [(LON + 1, LAT), (LON + 1.1, LAT), (LON + 1, LAT + 0.1)]}])
    assert Image.open(io.BytesIO(png)).size == (200, 100)


def _png():
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (200, 100), "white").save(buf, "PNG")
    return buf.getvalue()


def test_parcel_at_point_for_missing_jibun(monkeypatch):
    """주소 검색에 없는 지번(합필·지번 변경)은 좌표가 놓인 지적도 필지로 대신한다."""
    from imagent.collect.zone_parcels import parcel_at
    monkeypatch.setenv("VWORLD_KEY", "x")
    c = FakeClient(resp([{"properties": {"pnu": "1171011400101830000", "jibun": "183대",
                                         "addr": "서울특별시 송파구 마천동 183"}}]))
    pq, src = parcel_at(c, LON, LAT)
    assert c.params["geomFilter"].startswith("POINT(") and pq["pnu"][:10] == "1171011400"
    assert pq["addr"].endswith("마천동 183") and src.id == "API_VWORLD_CBND"
    assert parcel_at(FakeClient({"response": {"status": "NOT_FOUND"}}), LON, LAT)[0] is None
