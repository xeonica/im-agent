import datetime as dt

from imagent.collect import pipeline
from imagent.deal import Deal


class FakeC:
    def __init__(self, pages): self.pages = pages
    def get(self, url, params, kind="json", **kw):
        items = self.pages[params["pageNo"] - 1]
        return {"response": {"header": {"resultCode": "00"}, "body": {"totalCount": sum(len(p) for p in self.pages),
                                                                       "items": {"item": items}}}}, "2026-12-26T05:00:00+0900"


def _it(bun, use, permit, appr="", start="", area="10000"):
    return {"platGbCd": "0", "bun": bun, "ji": "0", "bldNm": f"B{bun}", "mainPurpsCdNm": use, "totArea": area,
            "archPmsDay": permit, "realStcnsDay": start, "useAprDay": appr}


def test_pipeline_filters(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "x" * 10)
    page1 = [_it("100", "업무시설", "20240101", start="20240601", area="50000"),
             _it("101", "업무시설", "20230101", appr="20250101"),            # 준공됨
             _it("102", "공동주택", "20240101"),                              # 다른 용도
             _it("103", "업무시설", "20150101"),                              # 조회 창 밖
             _it("737", "업무시설", "20240101")]                              # 대상지
    page2 = [_it("104", "업무시설", "20250301", area="20000")] + [_it(str(200 + i), "근린생활시설", "20240101") for i in range(95)]
    d = Deal()
    d.meta["sector"] = "op_office"
    st = {}
    pipe = pipeline.build(d, FakeC([page1 + [_it(str(300 + i), "근린생활시설", "20240101") for i in range(95)], page2]),
                          "1168010100107370000", st, today=dt.date(2026, 12, 26))
    assert [p["pnu"][11:15] for p in pipe] == ["0100", "0104"]
    assert d.val("market.pipeline_count") == 2 and d.val("market.pipeline_gfa_m2") == 70000
    assert d.val("market.pipeline_under_construction") == 1
    rows = d.tables["supply_pipeline"]["rows"]
    assert rows[0]["stage"] == "공사 중" and rows[1]["stage"] == "착공 전"
    assert st["pipeline"] == "ok(2건)" and d.get("market.net_absorption_m2").is_blank


def test_pipeline_skips_without_keywords():
    d = Deal()
    d.meta["sector"] = "op_hotel_unknown"
    assert pipeline.build(d, None, "1168010100107370000", {}) is None


def test_pipeline_drops_existing_building_permits(monkeypatch):
    """회귀: 그랑서울처럼 이미 사용승인 받은 대형 오피스의 대수선·용도변경 허가가 '공급 예정'으로 잡혔다."""
    monkeypatch.setenv("DATA_GO_KR_KEY", "x" * 10)
    def it(bun, kind, permit, appr="", area="10000"):
        return {**_it(bun, "업무시설", permit, appr=appr, area=area), "archGbCdNm": kind}
    page = [it("100", "신축", "20240101", area="50000"),
            it("33", "대수선", "20240301", area="171000"),                 # 기존 대형 오피스(그랑서울 같은) 대수선
            it("34", "용도변경", "20250101", area="90000"),
            it("35", "증축", "20230501", area="30000"),
            it("36", "", "20240101", area="40000"), it("36", "", "20100101", appr="20130101"),   # 구분 빈칸 + 기존 준공
            it("37", "개축", "20240101", area="20000")]
    d = Deal()
    d.meta["sector"] = "op_office"
    st = {}
    pipe = pipeline.build(d, FakeC([page]), "1111012200100010000", st, today=dt.date(2026, 12, 26))
    assert sorted(p["pnu"][11:15] for p in pipe) == ["0037", "0100"]
    assert d.val("market.pipeline_gfa_m2") == 70000
    assert st["pipeline"] == "ok(2건, 기존 건물 4건 제외)"
    assert {r["reason"] for r in d.meta["pipeline_dropped"]} >= {"기존 건물 대수선", "기존 건물 용도변경", "기존 건물 증축"}
    assert "4건은 공급에서 뺌" in d.tables["supply_pipeline"]["note"]
