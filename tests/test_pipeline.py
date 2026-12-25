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
