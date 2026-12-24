from imagent.collect import news
from imagent.deal import Deal
from imagent.facts import Fact

RSS = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
<item><title>세운6-4-1구역 착공 지연에 공사비 갈등 - 가나일보</title><pubDate>Mon, 02 Nov 2026 09:00:00 GMT</pubDate><source url="https://a.example">가나일보</source></item>
<item><title>세운 6-4-1구역 PFV, 본PF 조달 마무리 - 다라경제</title><pubDate>Tue, 15 Dec 2026 01:00:00 GMT</pubDate><source url="https://b.example">다라경제</source></item>
<item><title>을지로 일대 상권 회복 - 마바신문</title><pubDate>Tue, 15 Dec 2026 01:00:00 GMT</pubDate><source url="https://c.example">마바신문</source></item>
</channel></rss>"""


class FakeClient:
    def __init__(self, xml=RSS, fail=False):
        self.xml, self.fail, self.calls = xml, fail, []

    def get(self, url, params, kind="json"):
        self.calls.append(params["q"])
        if self.fail:
            raise RuntimeError("blocked")
        assert kind == "xml"
        return self.xml, "2026-12-25T00:00:00+0900"


def _deal():
    d = Deal()
    d.meta["name"] = "세운 6-4-1구역 PFV"
    return d


def test_terms_from_name_parties_tenants():
    d = _deal()
    d.add_source(__import__("imagent.facts", fromlist=["Source"]).Source(id="U", title="u", method="human"))
    d.set("parties.contractor", Fact("가나건설", None, "U", None, "human"))
    d.set_table("rent_roll", "렌트롤", [], [
        {"tenant": "작은회사", "area": Fact(100, "평", "U", None, "human")},
        {"tenant": "공실(3F)", "area": Fact(900, "평", "U", None, "human")},
        {"tenant": "큰회사", "area": Fact(500, "평", "U", None, "human")}])
    assert news.terms(d) == [("세운 6-4-1구역", "사업"), ("가나건설", "시공사"), ("큰회사", "임차인"), ("작은회사", "임차인")]
    d.meta["name"] = "합성 예시 (가상)"
    assert ("합성 예시 (가상)", "사업") not in news.terms(d)


def test_collect_filters_tags_and_reviews():
    d = _deal()
    c = FakeClient()
    st = {}
    news.collect(d, c, st)
    assert c.calls == ['"세운 6-4-1구역" when:1y']
    rows = d.table("news")["rows"]
    assert [r["title"].value for r in rows] == ["세운6-4-1구역 착공 지연에 공사비 갈등", "세운 6-4-1구역 PFV, 본PF 조달 마무리"]
    assert rows[0]["tag"] == "공사 차질" and rows[0]["date"].value == "2026-11-02" and rows[0]["outlet"] == "가나일보"
    assert rows[1]["tag"] == "-"
    assert d.val("news.count") == 2 and d.val("news.risk_count") == 1
    assert st["news"] == "ok(2건, 리스크 1건)"
    assert sum(1 for r in d.review if r["path"] == "tables.news") == 1


def test_collect_failure_no_table():
    d = _deal()
    st = {}
    news.collect(d, FakeClient(fail=True), st)
    assert d.table("news") is None and st["news"].startswith("뉴스 검색 실패")
