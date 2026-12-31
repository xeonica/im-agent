"""공사 중 물가상승률 = 건설공사비지수 최근 3년 연평균(2026-12-31 사용자 결정)."""
from imagent.cost import costcalc


def test_index_escalation_is_three_year_cagr():
    for kind in ("nonres", "res"):
        ie = costcalc.index_escalation(kind)
        assert ie and ie["years"] == 3
        y1, m1 = ie["ym1"].split(".")
        assert ie["ym0"] == f"{int(y1) - 3}.{m1}"
        want = ((ie["i1"] / ie["i0"]) ** (1 / 3) - 1) * 100
        assert abs(ie["pct"] - want) < 0.006
        assert 0 < ie["pct"] < 10


def test_rough_and_detailed_use_index_rate():
    use = list(costcalc.data()["unit_prices"])[0]
    r = costcalc.rough(10000, 2000, use, 36, 6, index_kind="res")
    assert r["esc_pct"] == costcalc.index_escalation("res")["pct"]
    assert abs(r["esc_factor"] - (1 + r["esc_pct"] / 100) ** 2) < 1e-9
    d = costcalc.detailed(10000, costcalc.db_types()[0], 36, 6)
    assert d["esc_pct"] == costcalc.index_escalation("nonres")["pct"]
    assert "건설공사비지수" in d["esc_basis"]


def test_input_rate_wins():
    use = list(costcalc.data()["unit_prices"])[0]
    r = costcalc.rough(10000, 0, use, 24, 0, escalation_pct=0)
    assert r["esc_pct"] == 0 and r["esc_factor"] == 1


def test_fallback_without_three_years(monkeypatch):
    monkeypatch.setattr(costcalc, "index_series", lambda: [{"ym": "2026.09", "nonres": 1.0, "res": 1.0}])
    assert costcalc.index_escalation() is None
    assert costcalc.esc_rate("nonres")[0] == costcalc.ASSUMED["escalation_pct"]
