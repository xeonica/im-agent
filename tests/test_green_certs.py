from imagent.collect import apis, orchestrator
from imagent.deal import Deal
from imagent.facts import Fact
from imagent.model import dd_check


class FakeClient:
    def __init__(self, items):
        self.items = items

    def get(self, url, params):
        return {"response": {"header": {"resultCode": "00"}, "body": {"items": {"item": self.items}}}}, "2026-12-25T00:00:00"


ITEMS = [
    {"bldNm": "A동", "mainPurpsCdNm": "업무시설", "totArea": "50000", "engrGrade": "1+", "engrRat": "0",
     "engrEpi": "74", "gnBldGrade": "우수", "gnBldCert": "62.5", "itgBldGrade": "", "itgBldCert": "0"},
    {"bldNm": "B동", "mainPurpsCdNm": "근린생활시설", "totArea": "800", "engrGrade": "0", "gnBldGrade": "", "itgBldGrade": "해당없음"},
]


def test_building_titles_reads_certs(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "x")
    out, src = apis.building_titles(FakeClient(ITEMS), "1114012600101810022")
    a, b = out
    assert (a["energy_grade"], a["epi"], a["green_grade"], a["green_score"]) == ("1+", 74, "우수", 62.5)
    assert a["energy_saving_pct"] is None and a["smart_grade"] is None and a["smart_score"] is None
    assert all(b[k] is None for k in orchestrator.GREEN_KEYS)


def _deal_with(green_rows, blds=1):
    d = Deal()
    d.add_source(apis.Source(id="API_BLD_TITLE", title="건축HUB 건축물대장 표제부", publisher="국토교통부",
                             url=apis.BLD_TITLE_URL, retrieved_at="2026-12-25T00:00:00", as_of="2026-12-25", method="api"))
    green = []
    for g in green_rows:
        green.append({"name": "A동", **{k: (Fact(g[k], orchestrator.GREEN_UNITS.get(k), "API_BLD_TITLE", "2026-12-25", "api")
                                             if g.get(k) is not None else Fact.blank(orchestrator.GREEN_UNITS.get(k)))
                                        for k in orchestrator.GREEN_KEYS}})
    orchestrator._green_to_deal(d, green, [{"name": "x"}] * blds)
    return d


def test_green_to_deal_and_dd_row():
    d = _deal_with([{"energy_grade": "1+", "green_grade": "우수"}])
    assert d.val("building.green_cert_count") == 1 and d.val("building.energy_grade") == "1+"
    assert d.get("building.energy_grade").source_id == "API_BLD_TITLE"
    dd_check.build(d, "operating")
    row = next(r for r in d.table("dd_checklist")["rows"] if r["item"] == "에너지효율·녹색건축 인증")
    assert row["status"] == dd_check.OK and "에너지 1+" in row["result"].value and "녹색 우수" in row["result"].value

    d2 = _deal_with([])
    assert d2.val("building.green_cert_count") == 0 and not d2.table("green_certs")["rows"]
    dd_check.build(d2, "operating")
    row = next(r for r in d2.table("dd_checklist")["rows"] if r["item"] == "에너지효율·녹색건축 인증")
    assert row["status"] == dd_check.NEED and row["result"].is_blank

    d3 = Deal()
    dd_check.build(d3, "development")
    assert not any(r["item"] == "에너지효율·녹색건축 인증" for r in d3.table("dd_checklist")["rows"])


class RecapClient:
    """표제부는 비고 총괄표제부에만 값이 있는 대형 단지."""
    def __init__(self):
        self.urls = []

    def get(self, url, params):
        self.urls.append(url)
        items = [{"bldNm": "단지", "mainPurpsCdNm": "업무시설", "totArea": "212000"}] if url == apis.BLD_RECAP_URL else []
        return {"response": {"header": {"resultCode": "00"}, "body": {"items": {"item": items} if items else ""}}}, "2026-12-25T00:00:00"


def test_building_titles_falls_back_to_recap(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "x")
    c = RecapClient()
    out, src = apis.building_titles(c, "1168010500101590001")
    assert c.urls == [apis.BLD_TITLE_URL, apis.BLD_RECAP_URL]
    assert out[0]["tot_area"] == 212000 and src.id == "API_BLD_RECAP" and src.url == apis.BLD_RECAP_URL
