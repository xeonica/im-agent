"""실물 모델 심화: 보유세·보험료, 매입 부가세, 세후·배당가능이익, 중순위·변동금리·약정 유보, DSRA·중도상환,
펀드 보수, 보증금 예치 이자, DCF 대조."""
import pytest

from imagent.model import krtax
from imagent.model import operating_hold as O
from imagent.model.finance import npv

from test_hold_model import OP


def ok(r):
    assert all(abs(v) < 1e-6 for v in r["checks"].values()), r["checks"]


def test_blank_inputs_keep_old_result():
    a = O.compute(OP, solve=False)
    assert a["vat"] == 0 and a["mezz"] == 0 and a["after_tax"] is None
    assert a["dcf"]["rate_pct"] == pytest.approx(OP["exit_cap_pct"] + OP["rent_growth_pct"])


def test_holding_cost_enters_opex_and_grows():
    a = O.compute(OP, solve=False)
    b = O.compute({**OP, "holding_tax": 3.0, "insurance": 1.0}, solve=False)
    ok(b)
    assert b["years"][0]["opex"] - a["years"][0]["opex"] == pytest.approx(4.0)
    assert b["years"][1]["opex"] - a["years"][1]["opex"] == pytest.approx(4.0 * 1.02)
    assert b["levered_irr_pct"] < a["levered_irr_pct"]


def test_vat_paid_then_refunded():
    b = O.compute({**OP, "bldg_ratio_pct": 40}, solve=False)
    ok(b)
    assert b["vat"] == pytest.approx(1000 * 0.4 * 0.1)
    a = O.compute(OP, solve=False)
    assert b["equity"] - a["equity"] == pytest.approx(40)
    assert b["levered_cf"][1] - a["levered_cf"][1] == pytest.approx(40)
    assert b["levered_irr_pct"] < a["levered_irr_pct"]          # 1년 묶이는 비용


def test_after_tax_and_distributable():
    b = O.compute({**OP, "bldg_ratio_pct": 40}, solve=False)
    at = b["after_tax"]
    assert at["depr"] == pytest.approx((1000 + 50) * 0.4 / 40)
    assert b["after_tax_irr_pct"] < b["levered_irr_pct"]
    r0 = at["rows"][0]
    assert r0["tax"] == pytest.approx(krtax.corporate_tax(max(r0["pre"], 0) * 100) / 100)
    assert at["rows"][-1]["gain"] > 0
    assert abs(npv(b["after_tax_irr_pct"] / 100, at["after_tax_cf"])) < 1e-6


def test_mezz_float_hedge():
    a = O.compute(OP, solve=False)
    m = O.compute({**OP, "mezz_ltv_pct": 10, "mezz_rate_pct": 8, "mezz_fee_pct": 1}, solve=False)
    ok(m)
    assert m["equity"] == pytest.approx(a["equity"] - 100 + 1)
    assert m["years"][0]["debt_service"] - a["years"][0]["debt_service"] == pytest.approx(8)
    f = O.compute({**OP, "rate_change_pct": 1.0, "hedge_ratio_pct": 50}, solve=False)
    ok(f)
    assert f["years"][0]["interest"] == pytest.approx(500 * 0.05)
    assert f["years"][1]["interest"] == pytest.approx(500 * 0.055)


def test_covenant_trap_released_at_exit():
    t = O.compute({**OP, "dscr_covenant": 99}, solve=False)     # 늘 위반
    ok(t)
    a = O.compute(OP, solve=False)
    assert t["trap_total"] > 0 and t["levered_cf"][1] == pytest.approx(0)
    assert sum(t["levered_cf"]) == pytest.approx(sum(a["levered_cf"]))
    assert t["levered_irr_pct"] < a["levered_irr_pct"]


def test_dsra_prepay_fees_reserve():
    p = {**OP, "dsra_months": 6, "prepay_fee_pct": 1, "acq_fee_pct": 1, "trustee_fee_pct": 0.05,
         "admin_fee_pct": 0.03, "sales_fee_pct": 0.1, "setup_fee": 2, "deposit_reserve_pct": 50, "deposit_yield_pct": 3}
    r = O.compute(p, solve=False)
    ok(r)
    a = O.compute(OP, solve=False)
    assert r["dsra"] == pytest.approx(0.5 * 500 * 0.05)
    assert r["years"][0]["fund_fee"] == pytest.approx(1000 * 0.0018)
    assert r["years"][0]["dep_income"] == pytest.approx(a["deposits"] * 0.5 * 0.03)
    assert r["levered_irr_pct"] < a["levered_irr_pct"]


def test_dcf_matches_direct_cap_when_flat():
    p = {**OP, "rent_growth_pct": 0, "opex_growth_pct": 0, "capex_pct": 0, "am_fee_pct": 0, "exit_cost_pct": 0,
         "rent_free_months": 0, "other_income": 0}
    r = O.compute({**p, "purchase_price": 1.0}, solve=False)
    noi = r["years"][0]["noi"]
    q = {**p, "purchase_price": noi / 0.05}
    d = O.compute(q, solve=False)["dcf"]
    assert d["gap_pct"] == pytest.approx(0, abs=1e-6)


