"""M5: 렌트롤이 없을 때 WALE 로 첫 만기를 분산."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from imagent.model import operating_hold as O, op_monthly as OM  # noqa: E402

P = {"nla_py": 1200.0, "occupancy_pct": 100.0, "rent_ppy": 100000, "mgmt_ppy": 0, "opex_ppy": 0,
     "rent_growth_pct": 0.0, "opex_growth_pct": 0.0, "capex_pct": 0.0, "downtime_months": 3, "ti_ppy": 0, "lc_months": 0}


def test_wale_spreads_first_expiry_and_recycles():
    p = dict(P, wale_yr=2.0, lease_term_years=5)
    assert O.wale_buckets(p) == 3                    # 1·2·3년차 말 → 평균 2년
    yrs = [O.turnover_area(p, y, None) for y in range(1, 9)]
    assert yrs[:3] == [400.0] * 3 and yrs[3:5] == [0.0, 0.0]
    assert yrs[5:8] == [400.0] * 3                   # 5년 주기로 다시 만기


def test_without_wale_uniform():
    p = dict(P, lease_term_years=4)
    assert O.turnover_area(p, 1, None) == 300.0


def test_monthly_units_use_wale():
    p = dict(P, wale_yr=1.0, lease_term_years=3)
    units, basis = OM._units(p, None)
    assert len(units) == 24 and units[-1]["end"] == 24 and "WALE 1.0년" in basis
