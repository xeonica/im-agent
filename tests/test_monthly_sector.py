"""월별 원장(op_monthly)·리테일 매출 연동 임대료·호텔 인센티브 보수 검산."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from imagent.model import hotel_hold as H, op_monthly as M, operating_hold as O  # noqa: E402

P = dict(purchase_price=5500, acq_cost_pct=5, nla_py=20000, rent_ppy=120000, mgmt_ppy=45000, deposit_ppy=1200000,
         occupancy_pct=95, rent_free_months=1, opex_ppy=40000, rent_growth_pct=3, opex_growth_pct=2.5, capex_pct=2,
         hold_years=5, exit_cap_pct=4.75, exit_cost_pct=1, ltv_pct=55, loan_rate_pct=5, loan_fee_pct=1,
         other_income=3, am_fee_pct=0.3)
LEASING = dict(ti_ppy=300000, lc_months=2, downtime_months=6, renewal_pct=50, lease_term_years=5)


def _year(rows, y, k):
    return sum(z[k] for z in rows if z["year"] == y)


def test_no_term_ledger_matches_annual_model():
    """만기 가정이 없으면 월별 합이 연 단위 임대료·관리비와 정확히 같다(렌트프리는 매년 앞쪽 달)."""
    rows = M.ledger(P, None, 60)["rows"]
    for y in range(1, 6):
        a = O.lease_revenue(P, y)
        assert _year(rows, y, "rent") == pytest.approx(a["rent"])
        assert _year(rows, y, "mgmt") == pytest.approx(a["mgmt"])
        assert _year(rows, y, "opex") == pytest.approx(a["opex"])


def test_overlapping_expiry_downtime_and_rent_free_by_hand():
    """만기·공실·렌트프리가 겹치는 합성 사례: 월별 금액을 손으로 계산한 값과 대조하고 연간 합 = 월 합."""
    p = {**P, "nla_py": 2000, "occupancy_pct": 100, "rent_free_months": 2, "rent_growth_pct": 0,
         "ti_ppy": 300000, "lc_months": 1, "downtime_months": 3, "renewal_pct": 0, "lease_term_years": 2}
    leases = [{"tenant": "A", "area": 1000, "rent_ppy": 100000, "rem_years": 1.0},
              {"tenant": "B", "area": 500, "rent_ppy": 100000, "rem_years": 0.5}]
    rows = M.ledger(p, leases, 24)["rows"]
    m = {z["month"]: z for z in rows}
    # 1~2월: A 1.0 + B 0.5 계약 임대료, 남는 500평은 렌트프리 2개월
    assert m[1]["rent"] == pytest.approx(1.5) and m[1]["free"] == pytest.approx(0.6)
    assert m[3]["rent"] == pytest.approx(2.1) and m[3]["free"] == 0
    # B 6월 만기 → 7~9월 공실(임대료 0, 공실 손실 0.6), 10월 새 임차 입주(TI 1.5·LC 0.6, 렌트프리 10·11월)
    for k in (7, 8, 9):
        assert m[k]["rent"] == pytest.approx(1.6) and m[k]["downtime"] == pytest.approx(0.6)
    assert m[10]["ti"] == pytest.approx(1.5) and m[10]["lc"] == pytest.approx(0.6)
    assert m[10]["free"] == pytest.approx(0.6) and m[11]["free"] == pytest.approx(0.6)
    assert m[12]["rent"] == pytest.approx(2.2)
    # A 12월 만기 → 13~15월 공실, 16월 입주
    assert m[13]["downtime"] == pytest.approx(1.2)
    assert m[16]["ti"] == pytest.approx(3.0 * 1.025)            # 2년차 TI 는 운영비 상승률만큼 오른다
    assert m[13]["occ_pct"] == pytest.approx(50.0)   # B(새 임차) 500 + 남는 500 / 2000
    # 연간 합 = 월 합(1년차: 임대료 12 + 6 + 3 + 0.6, 렌트프리 2.4, 공실 1.8)
    assert _year(rows, 1, "rent") == pytest.approx(21.6)
    assert _year(rows, 1, "free") == pytest.approx(2.4)
    assert _year(rows, 1, "downtime") == pytest.approx(1.8)


def test_monthly_cashflow_reconciles_with_annual():
    p = {**P, **LEASING}
    r = O.compute(p, solve=False)
    mo = M.compute(p, r, None)
    assert all(abs(v) < 1e-6 for v in mo["checks"].values())
    assert sum(b["noi"] for b in mo["by_year"]) == pytest.approx(sum(z["noi"] for z in mo["rows"]))
    # 같은 가정이면 월 기준 IRR 은 연 단위와 크게 다르지 않다(시점 차이만)
    assert abs(mo["levered_irr_pct"] - r["levered_irr_pct"]) < 1.5
    assert len(mo["rows"]) == 60 and mo["low"]["occ_pct"] <= 95


def test_retail_percentage_rent():
    p = {**P, "sales_ppy": 1300000, "pct_rent_pct": 10}
    assert O.overage_ppy(p, 1) == pytest.approx(10000)           # 130,000 − 120,000
    assert O.pct_rent(p, 1) == pytest.approx(20000 * 0.95 * 10000 * 12 / 1e8)
    base = O.lease_revenue(P, 1)["rent"]
    assert O.lease_revenue(p, 1)["rent"] == pytest.approx(base + O.pct_rent(p, 1))
    low = {**p, "sales_ppy": 1000000}                              # 매출 × 요율 < 기본 임대료 → 0
    assert O.pct_rent(low, 1) == 0
    assert O.pct_rent(P, 1) == 0                                   # 입력 없으면 미반영
    # 매출 상승률을 비우면 임대료 상승률(3%)로 오른다
    assert O.sales_ppy(p, 2) == pytest.approx(1300000 * 1.03)


HP = dict(purchase_price=1500, acq_cost_pct=4, rooms=300, adr_won=180000, occupancy_pct=78, other_rev_pct=25,
          gop_margin_pct=36, mgmt_fee_pct=3, fixed_charges=12, rent_growth_pct=3, opex_growth_pct=2.5, capex_pct=4,
          hold_years=5, exit_cap_pct=5.5, exit_cost_pct=1, ltv_pct=55, loan_rate_pct=5, loan_fee_pct=1, am_fee_pct=0.3)


def test_hotel_incentive_fee():
    base = H.revenue(HP, 1)
    assert base["incentive"] == 0                                  # 인센티브 입력 없으면 기존 결과 그대로
    total = base["rent"] + base["other"]
    assert base["opex"] == pytest.approx(total * 0.64 + total * 0.03 + 12)
    p = {**HP, "incentive_fee_pct": 10, "owner_priority_pct": 3}
    r = H.revenue(p, 1)
    agop = total * 0.36 - total * 0.03 - 12
    assert r["agop"] == pytest.approx(agop)
    assert r["incentive"] == pytest.approx(max(0, agop - 1500 * 0.03) * 0.10)
    assert r["opex"] == pytest.approx(base["opex"] + r["incentive"])
    hi = {**p, "owner_priority_pct": 50}                           # 우선수익이 조정 GOP 보다 크면 0
    assert H.revenue(hi, 1)["incentive"] == 0
