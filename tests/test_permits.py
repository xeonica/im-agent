from imagent.collect import apis, orchestrator, snapshot
from imagent.collect.http import ApiError, NetworkError
from imagent.deal import Deal
from imagent.facts import Source


class FakeC:
    def __init__(self, data): self.data = data
    def get(self, url, params, kind="json", **kw):
        return self.data, "2026-12-26T05:00:00+0900"


def test_permits_parse_and_table(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "x" * 10)
    data = {"response": {"header": {"resultCode": "00"}, "body": {"items": {"item": [
        {"bldNm": "가동", "archGbCdNm": "신축", "mainPurpsCdNm": "업무시설", "totArea": "12000.5",
         "archPmsDay": "20240315", "stcnsSchedDay": "20240601", "realStcnsDay": "", "useAprDay": ""},
        {"bldNm": "", "archGbCdNm": "증축", "mainPurpsCdNm": "근린생활시설", "totArea": "300",
         "archPmsDay": "20190110", "useAprDay": "20200105"}]}}}}
    rows, src = apis.building_permits(FakeC(data), "1114012700101810022")
    assert rows[0]["permit"] == "2024-03-15" and rows[0]["start_sched"] == "2024-06-01"
    d = Deal()
    for r in rows:
        r["src"] = src
    d.add_source(src)
    orchestrator._permits_to_deal(d, rows)
    t = d.tables["permits"]["rows"]
    assert t[0]["start"] == "2024-06-01(예정)" and t[1]["approved"] == "2020-01-05"
    assert d.val("permit.count") == 2 and d.val("permit.latest_date") == "2024-03-15"
    assert d.val("permit.open_count") == 1


def test_retry_only_transient():
    calls = []
    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise ApiError("건축물대장: 22 LIMITED NUMBER OF SERVICE REQUESTS")
        return "ok"
    assert apis.with_retry(flaky, sleep=lambda s: None) == "ok" and len(calls) == 3
    calls.clear()
    def bad():
        calls.append(1)
        raise ApiError("건축물대장: 30 SERVICE KEY IS NOT REGISTERED")
    try:
        apis.with_retry(bad, sleep=lambda s: None)
    except ApiError:
        pass
    assert len(calls) == 1


def test_building_snapshot_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("IMAGENT_SNAPSHOT_DIR", str(tmp_path))
    src = Source(id="API_BLD_TITLE", title="표제부", retrieved_at="2026-11-01T10:00:00+0900", as_of="2026-11-01")
    rows = [{"name": "본관", "tot_area": 1000.0}]
    monkeypatch.setattr(apis, "building_titles", lambda c, pn: (rows, src))
    st = {}
    orchestrator._building_titles(None, "1111", st)
    def down(c, pn):
        raise NetworkError("연결 실패")
    monkeypatch.setattr(apis, "building_titles", down)
    got, s2 = orchestrator._building_titles(None, "1111", st)
    assert got == rows and s2.id == "API_BLD_TITLE_SNAPSHOT" and s2.as_of == "2026-11-01"
    assert "보관본(2026-11-01)" in st["building"] and "최신 아님" in s2.note
    try:
        orchestrator._building_titles(None, "2222", {})
        assert False
    except NetworkError:
        pass
