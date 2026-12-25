from imagent.deal import Deal
from imagent.model import tornado


def test_drivers_mirror_and_largest():
    cases = [("기본안", {}), ("분양가 -10%", {"p": 0.9}), ("분양가 -5%", {"p": 0.95}),
             ("공기 +6개월", {"m": ("+", 6)}), ("매각 Cap +0.25%p", {"c": ("+", 0.25)}), ("매각 Cap +0.50%p", {"c": ("+", 0.5)})]
    ds = {d[0]: d for d in tornado.drivers_from_cases(cases)}
    assert set(ds) == {"분양가", "공기", "매각 Cap"}
    assert ds["분양가"][1] == {"p": 0.9} and abs(ds["분양가"][2]["p"] - 1.1) < 1e-12
    assert ds["공기"][1] == {"m": ("+", -6)} and ds["매각 Cap"][2] == {"c": ("+", 0.5)}


def test_build_sorts_by_swing_and_caps():
    base = {"p": 100.0, "m": 10.0, "sale_rate_pct": 100.0}
    def run(chg):
        q = dict(base)
        for k, v in chg.items():
            q[k] = q[k] + v[1] if isinstance(v, tuple) else q[k] * v
        tornado._cap(q)
        assert q["sale_rate_pct"] <= 100
        return q["p"] * 2 - q["m"] + q["sale_rate_pct"]
    d = Deal()
    rows = tornado.build(d, run, [("분양가 -10%", {"p": 0.9}), ("공기 +6개월", {"m": ("+", 6)}),
                                  ("분양률 -10%p", {"sale_rate_pct": ("+", -10)})], "사업이익", "억원", "model.x")
    assert [r["driver"] for r in rows] == ["분양가", "공기", "분양률"]
    assert rows[2]["high"] == 0                       # 100%에서 더 못 올림
    assert d.val("sens.tornado_top") == "분양가" and d.val("sens.tornado_top_swing") == 40
