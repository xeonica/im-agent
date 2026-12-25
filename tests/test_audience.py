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
    assert li.index("lender_terms") < li.index("site") and "pref_waterfall" not in li
    assert next(s for s in le["slides"] if s["id"] == "equity")["chapter"] == "Appendix"
    eq = _ids(audience.apply(o, "equity"))
    assert eq.index("site") < eq.index("equity") < eq.index("comps")      # 자산 → 투자구조 → 시장
    ic = audience.apply(o, "ic")
    assert next(s for s in ic["slides"] if s["id"] == "ic_qa")["chapter"] == "성과·리스크"
    assert set(_ids(ic)) < set(ids)                             # 투자심의 요약은 핵심 장만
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


def _body(o):
    return [s for s in o["slides"] if s.get("type") not in ("cover", "disclaimer", "toc", "contact")
            and s.get("chapter") != "Appendix"]


def test_purpose_composition_differs():
    for f in ("development.yaml", "operating.yaml"):
        o = load_outline(ROOT / f)
        full = _body(o)
        le, eq, fw, ic = (audience.apply(o, a) for a in ("lender", "equity", "forward", "ic"))
        assert len(_body(ic)) <= 14 < len(_body(le)) < len(full)
        assert len(_body(eq)) > len(_body(le))
        for x in (le, eq, fw):                                   # 외부 배포본에 내부 점검 장 없음
            assert not {"ic_qa", "checks", "review"} & set(_ids(x))
        assert not {"pref_waterfall", "promote", "upside", "irr_dist"} & set(_ids(le))
        assert "lender_terms" in _ids(le) and _ids(le).index("lender_terms") < _ids(le).index("site")
        dash = {a: next(s for s in x["slides"] if s["id"] == "dashboard")["headline"]
                for a, x in (("le", le), ("eq", eq), ("fw", fw))}
        assert len(set(dash.values())) == 3
        assert fw["slides"][0]["subtitle"].endswith("선매입용")
    d = load_outline(ROOT / "development.yaml")
    fi = _ids(audience.apply(d, "forward"))
    assert "land_bid" not in fi and fi.index("schedule") < fi.index("comps")
