import json
import shutil
from pathlib import Path

from imagent import cli
from imagent.deal import Deal
from imagent.facts import Fact
from imagent.model import rate_scen

DEALS = Path(__file__).resolve().parents[1] / "deals"


def _run(tmp, name):
    d = tmp / name
    shutil.copytree(DEALS / name, d, ignore=shutil.ignore_patterns("out"))
    m = json.loads((d / "deal.json").read_text(encoding="utf-8"))["meta"]
    res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *a: None)
    return res


def test_operating_rate_scenarios_match_model_grid(tmp_path):
    res = _run(tmp_path, "demo_op_office")
    deal = Deal.load(tmp_path / "demo_op_office" / "deal.json")
    rows = deal.table("rate_scenarios")["rows"]
    base = next(r for r in rows if r["case"] == "기본")
    assert base["delta"].value == 0
    assert base["irr"].value == deal.val("returns.levered_irr_pct")
    up = rows[-1]
    sens = next(r for r in deal.table("sensitivity")["rows"] if r["case"] == "금리 +1%p")
    assert up["irr"].value == sens["l_irr"].value and up["icr"].value == sens["dscr"].value
    assert up["delta"].value == deal.val("finance.rate_up1_interest_delta") > 0
    assert base["ktb3y"].is_blank                     # 수집 안 함 → 시장금리 빈칸


def test_market_rates_and_12m_change():
    d = Deal()
    d.set("model_inputs.loan_rate_pct", Fact.model(5.0, "%", ["x"]))
    d.set("finance.loan", Fact.model(100.0, "억원", ["x"]))
    d.set("market.rate_ktb3y_pct", Fact.model(2.6, "%", ["x"]))
    d.set_table("rates", "금리", [], [{"month": "2025-11", "ktb3y": Fact.model(2.9, "%", ["x"])},
                                      {"month": "2026-11", "ktb3y": Fact.model(2.6, "%", ["x"])}])
    rows = rate_scen.build(d, "operating")
    assert [r["ktb3y"].value for r in rows] == [1.6, 2.1, 2.6, 3.1, 3.6]
    assert rows[0]["interest"].value == 4.0 and rows[-1]["delta"].value == 1.0
    assert d.val("market.rate_ktb3y_chg12m_pp") == -0.3
    assert all(r["irr"].is_blank for r in rows)       # 모델이 계산 안 한 IRR 은 빈칸
