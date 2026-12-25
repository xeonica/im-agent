from imagent.collect import zone_parcels as zp
from imagent.collect import nearby_plans
from imagent.deal import Deal
from imagent.facts import Fact, Source

LON, LAT = 126.9950, 37.5660


def sq(cx, cy, half_m):
    dx, dy = half_m / (111320 * 0.7915), half_m / 110540
    return [(cx - dx, cy - dy), (cx + dx, cy - dy), (cx + dx, cy + dy), (cx - dx, cy + dy)]


def test_ring_area():
    assert abs(zp.ring_area_m2(sq(LON, LAT, 50)) - 10000) < 150


def test_pick_zone_matches_notice_area():
    big = {"name": "세운재정비촉진지구", "kind": "정비사업", "inside": True, "ring": sq(LON, LAT, 400)}
    small = {"name": "6-4-1구역", "kind": "정비사업", "inside": True, "ring": sq(LON, LAT, 70)}
    other = {"name": "지구단위계획", "kind": "지구단위계획", "inside": True, "ring": sq(LON, LAT, 70)}
    assert zp.pick_zone([big, small, other], 19418)["name"] == "6-4-1구역"
    assert zp.pick_zone([big], 19418) is None                     # 지구 전체는 구역으로 잡지 않음
    z = zp.pick_zone([big, small], None)                          # 고시 면적 없으면 상한 이하 중 가장 작은 경계
    assert z["name"] == "6-4-1구역" and "고시 구역면적 없음" in z["matched"]
    assert zp.pick_zone([big], None) is None                      # 촉진지구 전체(64만㎡)는 상한 초과


def test_redev_name_and_zone_flag():
    assert nearby_plans.kind_of("6-3-4구역(세운푸르지오헤리시티)") == "정비사업"
    assert nearby_plans.kind_of("세운6-4-22,23구역") == "정비사업"
    assert nearby_plans.kind_of("퇴계로변 지구단위계획구역") == "지구단위계획"
    d = Deal()
    d.add_source(Source(id="S", title="t"))
    d.set_table("land_use_plan", "t", [{"key": "name", "label": "n"}, {"key": "relation", "label": "r"}],
                [{"name": "일반상업지역", "relation": "포함"}, {"name": "재정비촉진지구", "relation": "포함"}], source_id="S")
    assert zp.zone_flag(d) == "재정비촉진지구"


def _feat(pnu, jibun, ring, jiga):
    return {"properties": {"pnu": pnu, "jibun": jibun, "jiga": str(jiga)},
            "geometry": {"type": "Polygon", "coordinates": [[list(q) for q in ring + ring[:1]]]}}


class _C:
    def __init__(self):
        self.calls = []

    def get(self, url, params, **kw):
        self.calls.append(params)
        dx = 20 / (111320 * 0.7915)
        feats = [_feat("1114016400101810022", "181-22 대", sq(LON, LAT, 20), 30000000),
                 _feat("1114016400101810023", "181-23대", sq(LON + 2 * dx, LAT, 20), 28000000),
                 _feat("1114016400101810099", "181-99 도", sq(LON - 2 * dx, LAT, 20), 10000000),
                 _feat("1114016400109990001", "999-1 대", sq(LON + 50 * dx, LAT, 20), 1)]       # 구역 밖
        return {"response": {"status": "OK", "page": {"total": "1"},
                             "result": {"featureCollection": {"features": feats}}}}, "2026-12-26T05:00:00"


def test_parcels_and_apply(monkeypatch):
    monkeypatch.setenv("VWORLD_KEY", "x")
    zone = {"name": "6-4-1구역", "kind": "정비사업", "inside": True, "ring": sq(LON, LAT, 70)}
    c = _C()
    ps, src = zp.parcels_in(c, zone["ring"])
    assert len(ps) == 3 and c.calls[0]["geomFilter"].startswith("POLYGON((")
    d = Deal()
    d.add_source(Source(id="API_VWORLD_PLAN", title="plan"))
    d.set("site.lon", Fact(LON, None, "API_VWORLD_PLAN", "2026-12-26", "api"))
    area = zp.apply(d, {**zone, "area_m2": zp.ring_area_m2(zone["ring"])}, ps, src, "API_VWORLD_PLAN")
    assert abs(area - 3200) < 80                                    # 대 2필지만(도로 제외)
    assert d.val("site.zone_parcel_count") == 3 and d.val("site.zone_net_parcel_count") == 2
    assert d.get("site.zone_net_area_m2").status == "review"
    assert abs(d.val("site.zone_official_land_value") - (1600 * 3e7 + 1600 * 2.8e7) / 1e8) < 2
    assert len(d.tables["zone_parcels"]["rows"]) == 3


def test_site_area_prefers_zone_net():
    from imagent.model.pfv_runner import COMMON
    paths = COMMON["site_area_m2"][0]
    assert paths.index("site.zone_net_area_m2") < paths.index("site.parcels_area_m2")
    assert paths[0] == "assumptions.site_area_m2"                 # 사람이 넣은 값이 먼저


def test_zone_group_status_without_zone():
    d = Deal()
    st = {}
    nearby_plans._zone_group(d, _C(), [], Source(id="API_VWORLD_PLAN", title="p"), st)
    assert "없음" in st["zone_parcels"]
