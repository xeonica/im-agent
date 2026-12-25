"""M7: 임차형 호텔(고정 + 변동 임대료)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from imagent.model import hotel_hold as H  # noqa: E402

P = {"rooms": 200, "adr_won": 200000, "occupancy_pct": 80.0, "other_rev_pct": 25.0, "gop_margin_pct": 35.0,
     "mgmt_fee_pct": 3.0, "fixed_charges": 5.0, "rent_growth_pct": 2.0, "opex_growth_pct": 2.0, "purchase_price": 1000.0}


def test_management_mode_unchanged():
    x = H.revenue(P, 1)
    assert x["rooms_rev"] == x["rent"] and abs(x["hotel_total"] - x["rent"] * 1.25) < 1e-9 and not H.leased(P)


def test_lease_fixed_plus_overage():
    p = dict(P, lease_fixed_rent=50.0, lease_rent_growth_pct=1.0)
    x1, x3 = H.revenue(p, 1), H.revenue(p, 3)
    assert H.leased(p) and x1["rent"] == 50.0 and x1["opex"] == 5.0 and x1["other"] == 0.0
    assert abs(x3["lease_fixed"] - 50 * 1.01 ** 2) < 1e-9 and x1["capex_base"] == x1["hotel_total"]
    tot = x1["hotel_total"]
    q = dict(p, lease_variable_pct=50.0)                    # 총매출 50% > 고정 50억 → 초과분 추가
    xv = H.revenue(q, 1)
    assert abs(xv["rent"] - max(50.0, tot * 0.5)) < 1e-9 and xv["lease_var"] == max(0.0, tot * 0.5 - 50.0)
