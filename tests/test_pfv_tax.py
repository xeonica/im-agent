"""PFV 법인세: 세전이익 − 배당소득공제(법인세법 제51조의2) — 2026-12-31 사용자 결정."""
import pytest

from imagent.model import krtax


def _iterate(pre, pay):
    c = pay / 100 / 1.1 if pay >= 90 else 0.0
    t = 0.0
    for _ in range(300):
        t = krtax.corporate_tax(max(pre - c * (pre - t), 0.0))
    return t


@pytest.mark.parametrize("pre", [5.0, 100.0, 17_000.0, 40_000.0, 300_000.0])
@pytest.mark.parametrize("pay", [100.0, 95.0, 90.0])
def test_closed_form_matches_fixed_point(pre, pay):
    assert krtax.pfv_corporate_tax(pre, pay)["tax"] == pytest.approx(_iterate(pre, pay), rel=1e-9, abs=1e-9)


def test_no_deduction_below_90pct_and_no_tax_on_loss():
    d = krtax.pfv_corporate_tax(17_000.0, 89.0)
    assert not d["qualified"] and d["base"] == pytest.approx(17_000.0)
    assert krtax.pfv_corporate_tax(-50.0)["tax"] == 0.0


def test_full_payout_default_and_identity():
    d = krtax.pfv_corporate_tax(17_000.0)                   # 비우면 배당가능이익 100% 배당
    assert d["payout_pct"] == 100.0
    assert d["dividend"] == pytest.approx((d["pre_tax"] - d["tax"]) / 1.1)
    assert d["base"] == pytest.approx(d["pre_tax"] - d["dividend"])
    assert d["tax"] == pytest.approx(krtax.corporate_tax(d["base"]))
