from imagent.deal import Deal
from imagent.facts import Fact, Source
from imagent.model import key_sources


def test_key_sources_rows_keep_original_fact_and_source():
    d = Deal()
    d.add_source(Source(id="API_ECOS_X", title="한국은행 ECOS 시장금리", as_of="2026-11", method="api"))
    d.set("market.rate_ktb3y_pct", Fact(2.6, "%", "API_ECOS_X", "2026-11", "api"))
    d.set("cost.purchase_price", Fact.model(5500, "억원", ["assumptions.purchase_price"]))
    rows = key_sources.build(d, "operating")
    assert [r["item"] for r in rows] == ["매입가 (억원)", "국고채 3년 (%)"]   # 빈 값은 뺌
    ktb = rows[1]
    assert ktb["value"] is d.get("market.rate_ktb3y_pct")
    assert ktb["source"] == "한국은행 ECOS 시장금리" and ktb["as_of"] == "2026-11" and ktb["how"] == "공공 API"
    assert rows[0]["how"] == "모델 계산" and rows[0]["as_of"].startswith("작성일")
    assert d.val("key_sources.count") == 2


def test_no_rows_no_table():
    d = Deal()
    assert key_sources.build(d, "development") is None and d.table("key_sources") is None
