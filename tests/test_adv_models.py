"""모델링 심화: 재임대 비용·공실 기간, 보유 중 리파이낸싱, 성과보수 워터폴, 복합 시나리오·IRR 분포,
개발 토지비 역산, 중도금 회차별 납부 월. 입력은 모두 합성(가짜) 값."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli  # noqa: E402
from imagent.model import operating_hold as O, op_advanced as A, pfv_dev, pfv_runner  # noqa: E402
from imagent.model.finance import npv  # noqa: E402

P = dict(purchase_price=5500, acq_cost_pct=5, nla_py=20000, rent_ppy=120000, mgmt_ppy=45000, deposit_ppy=1200000,
         occupancy_pct=95, rent_free_months=1, opex_ppy=40000, rent_growth_pct=3, opex_growth_pct=2.5, capex_pct=2,
         hold_years=5, exit_cap_pct=4.75, exit_cost_pct=1, ltv_pct=55, loan_rate_pct=5, loan_fee_pct=1,
         other_income=3, am_fee_pct=0.3)
LEASING = dict(ti_ppy=300000, lc_months=2, downtime_months=6, renewal_pct=50, lease_term_years=5)
REFI = dict(refi_year=3, refi_ltv_pct=60, refi_rate_pct=4.5, refi_fee_pct=0.8)


def test_leasing_costs_lower_return_and_balance():
    b = O.compute(P, solve=False)
    r = O.compute({**P, **LEASING}, solve=False)
    assert all(abs(v) < 1e-6 for v in r["checks"].values())
    assert r["levered_irr_pct"] < b["levered_irr_pct"]
    y = r["years"][0]
    # 만기 면적 = NLA × 점유율 ÷ 임대기간 중 재계약하지 않는 몫(신규 임차)에 공실·TI·LC 가 붙는다
    assert y["turnover_py"] == pytest.approx(P["nla_py"] * 0.95 / 5 * 0.5)
    assert y["ti"] > 0 and y["lc"] > 0 and y["downtime"] > 0
    # 매각가는 공실 기간을 뺀 안정화 NOI 로 본다
    assert r["years"][-1]["noi_exit"] >= r["years"][-1]["noi"]


def test_refi_cash_out_flows_to_equity():
    r = O.compute({**P, **REFI}, solve=False)
    assert all(abs(v) < 1e-6 for v in r["checks"].values())
    assert abs(npv(r["levered_irr_pct"] / 100, r["levered_cf"])) < 1e-6
    ys = r["years"]
    assert ys[2]["refi_in"] > 0 and ys[2]["refi_fee"] > 0
    assert ys[2]["refi_net"] == pytest.approx(ys[2]["refi_in"] - ys[2]["refi_fee"])
    assert all(y["refi_net"] == 0 for i, y in enumerate(ys) if i != 2)
    # 차환 연도가 보유기간 밖이면 차환 없음과 같다
    out = O.compute({**P, **REFI, "refi_year": 9}, solve=False)
    assert out["levered_irr_pct"] == pytest.approx(O.compute(P, solve=False)["levered_irr_pct"])


def test_waterfall_splits_profit():
    cf = [-100.0, 5.0, 5.0, 130.0]
    w = A.waterfall(cf, 0.08, 0.2)
    assert [a + b for a, b in zip(w["lp"], w["gp"])] == pytest.approx(cf)
    assert 0 < sum(w["gp"]) < 0.2 * (sum(cf))                 # 우선 수익을 먼저 채우고 남는 몫의 20%
    low = A.waterfall([-100.0, 2.0, 2.0, 102.0], 0.08, 0.2)    # 우선 수익률에 못 미치면 성과보수 0
    assert sum(low["gp"]) == 0


def test_operating_demo_advanced_slides(tmp_path):
    d = tmp_path / "demo_op_office"
    shutil.copytree(ROOT / "deals" / "demo_op_office", d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    m = json.loads((ROOT / "deals" / "demo_op_office" / "deal.json").read_text(encoding="utf-8"))["meta"]
    res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *_: None)
    assert res["check"]["pass"]
    deal = json.loads((d / "deal.json").read_text(encoding="utf-8"))
    f = {k: v for sec, vals in deal["facts"].items() if isinstance(vals, dict)
         for k, v in ((f"{sec}.{kk}", vv) for kk, vv in vals.items())}
    lo, mid, hi = (f[f"returns.scen_{k}_irr_pct"]["value"] for k in ("down", "base", "up"))
    assert lo < mid < hi
    assert f["returns.irr_p10"]["value"] <= f["returns.irr_p50"]["value"] <= f["returns.irr_p90"]["value"]
    assert f["returns.net_irr_pct"]["value"] < f["returns.gross_irr_pct"]["value"]
    assert f["finance.refi_cash_out"]["value"] is not None
    assert f["leasing.rollover_cost_total"]["value"] > 0
    shares = [r["share"]["value"] for r in deal["tables"]["irr_distribution"]["rows"]]
    assert sum(shares) == pytest.approx(100, abs=0.2)


def test_middle_months_parser_and_schedule():
    assert pfv_dev.middle_months("3, 7,11") == [3, 7, 11]
    assert pfv_dev.middle_months([4, 8]) == [4, 8]
    assert pfv_dev.middle_months("x") == []
    p = yaml.safe_load((ROOT / "deals" / "demo_housing" / "assumptions.yaml").read_text(encoding="utf-8"))["assumptions"]
    r = pfv_dev.compute(p, "housing")
    rows = r["rv"]["resi_rows"]
    start = int(p["sale_start_month"])
    dues = [row[2] for row in rows if row[0].startswith("중도금")]
    want = [start + int(x) for x in p["middle_months"].split(",")]
    assert dues == want
    assert sum(r["rv"]["resi_inflow"]) == pytest.approx(r["rv"]["resi_rev"])


def test_land_bid_hits_targets():
    p = yaml.safe_load((ROOT / "deals" / "demo_office_dev" / "assumptions.yaml").read_text(encoding="utf-8"))["assumptions"]
    kind = "office"
    land, why = pfv_runner._solve_land(p, kind, "profit", 0.0, float(p["land_cost"]))
    assert why is None
    assert pfv_dev.compute({**p, "land_cost": land}, kind)["profit"] == pytest.approx(0, abs=1.0)
    hi = pfv_dev.compute({**p, "land_cost": land * 1.05}, kind)["profit"]
    assert hi < 0
    _, why2 = pfv_runner._solve_land(p, kind, "margin_pct", 999.0, float(p["land_cost"]))
    assert why2                                                   # 맞출 수 없는 목표는 이유를 남긴다
