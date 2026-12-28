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


def test_terms_fall_back_to_plan_and_road():
    from imagent.collect import news as _n
    from imagent.deal import Deal as _D
    from imagent.facts import Fact as _F, Source as _S
    d = _D({"meta": {"deal_id": "t"}})
    d.add_source(_S(id="S", title="t", method="api"))
    d.set("site.road_address", _F("서울 강남구 영동대로 511", None, "S", "2026", "api"))
    d.set_table("nearby_plans", "t", [{"key": "name", "label": "n"}],
                [{"name": "국제교류복합지구 지구단위계획구역", "kind": "지구단위계획", "where": "대상지 포함"}], source_id="S")
    assert _n.terms(d) == [("국제교류복합지구", "구역"), ("영동대로 511", "주소")]


def _jongno_deal():
    from imagent.facts import Source as _S
    d = Deal({"meta": {"deal_id": "t", "name": "종로 오피스"}})
    d.add_source(_S(id="S", title="t", method="api"))
    d.set("site.dong", Fact("청진동", None, "S", "2026", "api"))
    d.set("site.jibun_address", Fact("서울 종로구 청진동 246", None, "S", "2026", "api"))
    d.set("site.road_address", Fact("서울 종로구 종로3길 17", None, "S", "2026", "api"))
    d.set_table("nearby_stations", "역", [{"key": "name"}], [{"name": "광화문역 5호선"}, {"name": "종각역 1호선"}], source_id="S")
    d.set_table("existing_buildings", "건물", [{"key": "name"}], [{"name": "D타워"}], source_id="S")
    return d


def test_building_news_drops_other_building_with_same_name_part():
    """'D타워'로 찾은 기사 중 'D타워 효제'(다른 건물) 기사는 빼고, 광화문 D타워 기사만 남긴다."""
    items = [("‘체비지냐 아니냐’…광화문 D타워 취득세 소송, 종로구청 최종 승소", "Wed, 22 Jul 2026 09:00:00 GMT", "가"),
             ("새 매각 전략 짠 홈플…D타워 효제는 매물로 등장 [M&amp;A복덕방]", "Sun, 04 Oct 2026 09:00:00 GMT", "나"),
             ("'D타워 효제' 매각 본궤도…DL그룹, 자문사에 CBRE코리아 선정", "Mon, 28 Sep 2026 09:00:00 GMT", "다"),
             ("DL그룹, 'D타워 효제' 매각 착수 \"사업계획 연장선\"", "Mon, 21 Sep 2026 09:00:00 GMT", "라"),
             ("D타워의 작지만 큰 변화, ‘올리브베러’의 상륙 [광화문 오피스 리테일의 변화 ①]", "Fri, 06 Feb 2026 09:00:00 GMT", "마")]
    xml = '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>' + "".join(
        f'<item><title>{t} - {o}</title><pubDate>{p}</pubDate><source url="https://x.example">{o}</source></item>'
        for t, p, o in items) + "</channel></rss>"
    d = _jongno_deal()
    st = {}
    news.collect(d, FakeClient(xml), st)
    titles = [r["title"].value for r in d.table("news")["rows"]]
    assert len(titles) == 2 and all("효제" not in t for t in titles)
    assert d.meta["news_dropped"]["count"] == 3 and "다른 건물 2건" not in st["news"] and "다른 건물 3건 제외" in st["news"]


def test_other_name_rules():
    assert news.other_name("'D타워 효제' 매각", "D타워")
    assert news.other_name("센터원2 공실 해소", "센터원")
    assert not news.other_name("광화문 D타워 매각", "D타워")
    assert not news.other_name("D타워의 변화", "D타워")
    assert not news.other_name("'D타워' 매각", "D타워")
    assert "광화문" in news.local_words(_jongno_deal()) and "종로" in news.local_words(_jongno_deal())


def test_building_term_drops_bracketed_english_name():
    d = _jongno_deal()
    d.set_table("existing_buildings", "건물", [{"key": "name"}], [{"name": "미래에셋 센터원(Mirae Asset CENTER1)"}], source_id="S")
    assert ("미래에셋 센터원", "건물") in news.terms(d)
