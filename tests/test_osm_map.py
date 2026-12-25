import io
import json

from PIL import Image

from imagent.collect import osm_map
from imagent.deal import Deal
from imagent.facts import Fact

LON, LAT = 126.9950, 37.5660


def fake_overpass():
    def way(i, tags, pts):
        return {"type": "way", "id": i, "tags": tags, "geometry": [{"lon": x, "lat": y} for x, y in pts]}
    d = 0.0004
    return {"elements": [
        way(1, {"highway": "primary"}, [(LON - 0.01, LAT + 0.001), (LON + 0.01, LAT + 0.001)]),
        way(2, {"highway": "residential"}, [(LON + 0.002, LAT - 0.01), (LON + 0.002, LAT + 0.01)]),
        way(3, {"railway": "subway", "tunnel": "yes"}, [(LON - 0.01, LAT - 0.003), (LON + 0.01, LAT - 0.002)]),
        way(4, {"railway": "rail"}, [(LON - 0.01, LAT + 0.004), (LON + 0.01, LAT + 0.005)]),
        way(5, {"leisure": "park"}, [(LON - 0.006, LAT - 0.006), (LON - 0.003, LAT - 0.006), (LON - 0.003, LAT - 0.004)]),
        way(6, {"building": "yes"}, [(LON - d, LAT - d), (LON + d, LAT - d), (LON + d, LAT + d), (LON - d, LAT + d)]),
        way(7, {"natural": "water"}, [(LON + 0.004, LAT + 0.006), (LON + 0.008, LAT + 0.006), (LON + 0.006, LAT + 0.008)]),
        {"type": "node", "id": 10, "lon": LON + 0.003, "lat": LAT - 0.002, "tags": {"railway": "station", "name": "을지로3가역"}},
        {"type": "node", "id": 11, "lon": LON + 0.0031, "lat": LAT - 0.0021, "tags": {"public_transport": "station", "name": "을지로3가"}},
        {"type": "node", "id": 12, "lon": LON - 0.006, "lat": LAT + 0.003, "tags": {"railway": "station", "name": "종로3가역"}},
        {"type": "node", "id": 13, "lon": LON, "lat": LAT, "tags": {"railway": "station"}},          # 이름 없음
    ]}


def test_query_has_layers_and_radius():
    q = osm_map.query(LON, LAT)
    assert "out geom" in q and "railway" in q and "building" in q and f"around:{osm_map.WIDE_M}" in q


def test_stations_dedupe_and_order():
    st = osm_map.stations(fake_overpass(), LON, LAT)
    assert [s["name"] for s in st] == ["을지로3가역", "종로3가역"]
    assert 250 < st[0]["dist_m"] < 400


def test_site_footprint_and_render():
    data = fake_overpass()
    assert osm_map.site_footprint(data, LON, LAT) is not None
    assert osm_map.site_footprint(data, LON + 0.01, LAT) is None
    png = osm_map.render(data, LON, LAT)
    im = Image.open(io.BytesIO(png)).convert("RGB")
    assert im.size == osm_map.PANEL_SIZE
    assert im.getpixel((5, 5)) == osm_map.BG                         # 회색 판넬
    cols = {im.getpixel((x, y)) for x in range(0, im.size[0], 2) for y in range(0, im.size[1], 2)}
    assert any(abs(c[0] - osm_map.SITE[0]) < 12 and abs(c[1] - osm_map.SITE[1]) < 12 and abs(c[2] - osm_map.SITE[2]) < 12
               for c in cols)                                           # 대상지 앰버


class _C:
    def __init__(self, data=None, err=None):
        self.data, self.err, self.calls = data, err, []

    def get(self, url, params, **kw):
        self.calls.append((url, params))
        if self.err:
            raise self.err
        return self.data, "2026-12-26T05:00:00"


def test_panel_collect_ok(tmp_path):
    from imagent.collect import orchestrator
    d = Deal(path=tmp_path / "deal.json")
    st = {}
    ok = orchestrator._osm_panel(d, _C(fake_overpass()), LON, LAT, st)
    assert ok and st["map_panel"].startswith("ok")
    assert d.val("images.location_map") == "assets/location_panel.png"
    assert (tmp_path / "assets" / "location_panel.png").exists()
    assert json.loads((tmp_path / "assets" / "osm.json").read_text())["elements"]
    assert "OpenStreetMap" in d.val("images.map_credit")
    rows = d.tables["osm_stations"]["rows"]
    assert rows[0]["name"].value == "을지로3가역" and rows[0]["dist"].method == "model"
    base = osm_map.base_png(d, LON, LAT, 15, (1024, 640))
    assert base and base[1].id == "OSM_OVERPASS"


def test_panel_collect_fallback_keeps_vworld(tmp_path):
    from imagent.collect import orchestrator
    from imagent.facts import Source
    d = Deal(path=tmp_path / "deal.json")
    d.add_source(Source(id="API_VWORLD_MAP", title="브이월드 배경지도"))
    d.set("images.location_map", Fact("assets/location_map.png", None, "API_VWORLD_MAP", "2026-12-26", "api"))
    st = {}
    ok = orchestrator._osm_panel(d, _C(err=OSError("403")), LON, LAT, st)
    assert not ok and "브이월드" in st["map_panel"]
    assert d.val("images.location_map") == "assets/location_map.png"
    assert "브이월드" in d.val("images.map_credit")
