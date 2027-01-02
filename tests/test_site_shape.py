"""부지 조회(lookup_site)의 필지 윤곽. 모든 필지는 합성 데이터."""
import inspect
import math

import pytest

from imagent import mcp_server
from imagent.collect import orchestrator, site_shape
from imagent.deal import Deal
from imagent.facts import Fact, Source

LON, LAT = 127.0, 37.5
KX, KY = 111320 * math.cos(math.radians(LAT)), 110540


def ring(*pts):
    return [(LON + x / KX, LAT + y / KY) for x, y in pts + pts[:1]]


def rect(x0, y0, x1, y1):
    return ring((x0, y0), (x1, y0), (x1, y1), (x0, y1))


SHAPE = {"rings": [ring((0, 0), (0, 30), (20, 30), (40, 30), (40, 0))], "open": [{"jimok": "도", "ring": rect(-20, 30, 80, 38)}]}


class _C:
    def __init__(self, feats):
        self.feats = feats

    def get(self, url, params, **kw):
        fs = [{"properties": {"pnu": p, "jibun": j}, "geometry": {"type": "Polygon", "coordinates": [r]}} for p, j, r in self.feats]
        return {"response": {"status": "OK", "page": {"total": 1}, "result": {"featureCollection": {"features": fs}}}}, "2026-12-28T00:00:00"


def test_collect_keeps_only_complete_and_matching_shape(monkeypatch):
    monkeypatch.setenv("VWORLD_KEY", "x")
    d, st = Deal({"meta": {"deal_id": "t"}}), {}
    d.add_source(Source(id="S", title="합성"))
    d.set("site.parcels_area_m2", Fact(600, "㎡", "S", method="human"))
    c = _C([("A", "1대", rect(0, 0, 20, 30)), ("R", "2도", rect(-900, 30, 900, 38)), ("N", "3대", rect(0, 38, 20, 60))])
    site_shape.collect(d, c, ["A"], LON, LAT, st)
    s = d.meta["site_shape"]
    assert st["site_shape"].startswith("ok") and len(s["rings"]) == 1 and [o["jimok"] for o in s["open"]] == ["도"]
    site_shape.collect(d, c, ["A", "B"], LON, LAT, st)                  # 필지 하나를 못 찾으면 쓰지 않음
    assert "site_shape" not in d.meta and "1개만" in st["site_shape"]
    d.set("site.parcels_area_m2", Fact(900, "㎡", "S", method="human"))  # 토지대장 면적과 다르면 쓰지 않음
    site_shape.collect(d, c, ["A"], LON, LAT, st)
    assert "site_shape" not in d.meta and "넘게 달라" in st["site_shape"]


def test_local_outline_reads_roads_and_simplifies():
    o = site_shape.local_outline(SHAPE)
    p, n = o["poly"], len(o["poly"])
    assert n == 4                                                       # 직선 위의 꼭짓점은 버린다
    assert sum(p[i][0] * p[(i + 1) % n][1] - p[(i + 1) % n][0] * p[i][1] for i in range(n)) / 2 == pytest.approx(1200, rel=1e-3)
    assert sorted(e["road"] for e in o["edges"]) == [0, 0, 0, pytest.approx(8, abs=0.6)]
    with pytest.raises(ValueError):
        site_shape.local_outline({"rings": SHAPE["rings"] * 2, "open": []})


def test_road_width_ignores_blocks_inside_a_road_lot():
    """도로 필지는 블록을 둘러싼 그물이다. 구멍을 빼지 않으면 모든 변이 60m 도로에 접한 것으로 나온다."""
    net = rect(-106, -106, 146, 136)
    holes = [rect(0, 0, 40, 30), rect(0, 38, 40, 130), rect(-100, -100, -12, 130), rect(52, -100, 140, 130), rect(0, -100, 40, -6)]
    s = {"rings": [rect(0, 0, 20, 30)], "open": [{"jimok": "도", "ring": net, "rest": holes}]}
    o = site_shape.local_outline(s)
    side = {}
    for e, a, b in zip(o["edges"], o["poly"], o["poly"][1:] + o["poly"][:1]):
        side["S" if a[1] == b[1] < 0 else "N" if a[1] == b[1] else "W" if a[0] < 0 else "E"] = e["road"]
    assert side["E"] == 0 and side["N"] == pytest.approx(8, abs=0.6) and side["W"] == pytest.approx(12, abs=0.6) and side["S"] == pytest.approx(6, abs=0.6)


def test_pond_is_open_land_but_not_a_road():
    e = [x for x in site_shape.local_outline({**SHAPE, "open": [{"jimok": "유", "ring": rect(-20, 30, 80, 60)}]})["edges"] if x["open"]]
    assert len(e) == 1 and e[0]["road"] == 0 and e[0]["open"] == "유" and e[0]["open_m"] == pytest.approx(30, abs=0.6)


def test_rings_after_the_first_are_kept():
    from imagent.collect.zone_parcels import _other_rings
    a, b, c = (rect(i, 0, i + 1, 1) for i in range(3))
    assert _other_rings({"type": "Polygon", "coordinates": [a, b]}) == [b] and _other_rings({"type": "MultiPolygon", "coordinates": [[a, b], [c]]}) == [b, c]
    assert _other_rings(None) == [] and _other_rings({"type": "Point", "coordinates": [1, 2]}) == []
    assert _other_rings({"type": "Polygon", "coordinates": [a, [None, 3]]}) == [] and _other_rings({"type": "MultiPolygon"}) == []


def test_lookup_site_returns_shape_or_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)

    def ok(d, address, **kw):
        assert kw["shape"] is True
        d.meta["site_shape"] = SHAPE
        return {"site_shape": "ok(필지 1개)"}
    monkeypatch.setattr(orchestrator, "collect", ok)
    r = mcp_server.lookup_site("서울특별시 중구 가상로 1")
    assert len(r["shape"]["poly"]) == 4 and "shape_note" not in r
    monkeypatch.setattr(orchestrator, "collect", lambda d, a, **kw: {"site_shape": "브이월드 연속지적도: ERROR"})
    r = mcp_server.lookup_site("서울특별시 중구 가상로 1")
    assert r["shape"] is None and "ERROR" in r["shape_note"]


def test_broken_outline_does_not_stop_the_lookup(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)

    def broken(d, address, **kw):
        d.meta["site_shape"] = {"rings": [[(LON, LAT)] * 4], "open": []}
        return {"site_shape": "ok(필지 1개)"}
    monkeypatch.setattr(orchestrator, "collect", broken)
    r = mcp_server.lookup_site("서울특별시 중구 가상로 1")
    assert r["shape"] is None and r["shape_note"]


def test_shape_is_off_unless_asked():
    """개발 딜(land_comps)의 규모검토만 필지 윤곽을 부른다. 그 밖의 IM 제작은 부르지 않는다."""
    p = inspect.signature(orchestrator.collect).parameters
    assert p["shape"].default is None and p["land_comps"].default is False
