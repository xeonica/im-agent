import pytest

from imagent.slide_types import load_outline
from imagent.render import audience
from imagent.model import ic_pack
from imagent.deal import Deal
from imagent.facts import Fact
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "imagent" / "outlines"


def _ids(o):
    return [s["id"] for s in o["slides"]]


def test_extras_inserted_and_audience_orders():
    o = load_outline(ROOT / "development.yaml")
    ids = _ids(o)
    assert ids.index("lender_terms") == ids.index("sources_uses") + 1
    assert ids.index("risk_scores") == ids.index("risk_matrix") + 1
    assert ids.index("ic_qa") == ids.index("checks") - 1
    le = audience.apply(o, "lender")
    li = _ids(le)
    assert li.index("lender_terms") < li.index("site") and li.index("pref_waterfall") > li.index("ic_qa") - 2
    assert next(s for s in le["slides"] if s["id"] == "pref_waterfall")["chapter"] == "Appendix"
    eq = _ids(audience.apply(o, "equity"))
    assert eq.index("equity") < eq.index("site")
    ic = audience.apply(o, "ic")
    assert next(s for s in ic["slides"] if s["id"] == "ic_qa")["chapter"] == "성과·리스크"
    assert sorted(_ids(ic)) == sorted(ids)                      # 장은 그대로, 순서만
    with pytest.raises(ValueError):
        audience.apply(o, "x")


def test_summary_outline_is_short():
    for f in ("development.yaml", "operating.yaml"):
        s = audience.summary_outline(load_outline(ROOT / f))
        assert 5 <= len(s["slides"]) <= 7 and s["slides"][0]["type"] == "cover"


def test_risk_scores_and_qa():
    d = Deal()
    d.set("location.nearest_station_m", Fact.model(450, "m", []))
    d.set("returns.margin_pct", Fact.model(8.0, "%", []))
    d.set("returns.peak_shortfall", Fact.model(0.0, "억원", []))
    d.set("funding.equity", Fact.model(100.0, "억원", []))
    ic_pack.build(d, "development")
    rows = d.tables["risk_scores"]["rows"]
    sc = {r["cat"]: r["score"].value for r in rows}
    assert sc["입지"] == 2 and sc["매출"] == 3 and sc["금융"] == 1
    assert len(d.tables["ic_qa"]["rows"]) == 10
    assert d.val("risk.score_avg") is not None
