from imagent import labels
from imagent.deal import Deal
from imagent.facts import Source


def test_source_and_path_labels():
    d = Deal({"meta": {"deal_id": "t"}})
    d.add_source(Source(id="API_X", title="국토교통부 실거래가 — 상업업무용", method="api"))
    d.set_table("rent_roll", "렌트롤", [{"key": "area", "label": "면적(평)"}], [{"area": "x"}])
    assert labels.source(d, "USER_ASSUMPTION") == "사용자 가정"
    assert labels.source(d, "API_X") == "국토교통부 실거래가"
    assert labels.path(d, "tables.rent_roll[0].area") == "렌트롤 1행 면적(평)"
    assert labels.path(d, "market.cbre_rent_effective") == "시장 · CBRE 임대료 실질"


def test_model_check_values_are_readable():
    from imagent.facts import Fact
    from imagent.render import check
    d = Deal({"meta": {"deal_id": "t"}})
    d.set_table("model_checks", "모델 검산", [{"key": "item", "label": "i"}, {"key": "value", "label": "v"}],
                [{"item": "a", "value": Fact.model(1e-9, None, ["x"]), "verdict": "PASS"},
                 {"item": "b", "value": Fact.model(1.2345, "배", ["x"]), "verdict": "PASS"}])
    rep = {"lost": [], "mismatch": [], "unexplained": [], "values_checked": 0}
    got = {r["item"]: r["value"] for r in check.summary_items(rep, d)}
    assert got["a"] == "0" and got["b"] == "1.23"


def test_points_drop_blank_titles_and_key_inputs():
    from imagent.deal import Deal
    from imagent.facts import Fact
    from imagent.model import key_inputs, KEY_INPUT_ROWS
    from imagent.render.pptx_builder import Builder
    d = Deal({"meta": {"deal_id": "t"}})
    d.add_source(Source(id="S1", title="출처", method="api"))
    d.set("market.comps_count", Fact.blank(unit="건"))
    d.set("returns.irr", Fact(7.5, "%", "S1", "2026-12", "api"))
    b = Builder.__new__(Builder)
    b.deal = d
    b.tr = lambda x: x
    items = [{"title": "실거래 {market.comps_count}건", "alt": ["시세 참고"], "bullets": []},
             {"title": "수익률 {returns.irr}%", "bullets": ["{market.comps_count}건"]},
             {"title": "빈칸 {market.comps_count}", "bullets": []}]
    out = b._clean_points(items)
    assert [o["title"] for o in out] == ["시세 참고", "수익률 {returns.irr}%"]
    assert out[1]["bullets"] == []
    cols = [{"key": "desc", "label": "항목"}, {"key": "value", "label": "값"}, {"key": "src", "label": "출처"}]
    rows = [{"desc": f"가정{i}", "value": Fact(i, None, "S1", "2026-12", "api") if i % 2 else Fact.blank(),
             "src": "출처" if i % 2 else "빈칸"} for i in range(30)]
    d.set_table("inputs", "가정", cols, rows)
    key_inputs(d)
    key = d.table("inputs_key")["rows"]
    assert len(key) == KEY_INPUT_ROWS and all(not r["value"].is_blank for r in key)
