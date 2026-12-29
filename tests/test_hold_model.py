"""실물 임대형 모델(모델터식 지표)과 수식 엑셀(xlsx_hold) 검증."""
import shutil
import subprocess

import pytest
from openpyxl import Workbook, load_workbook

from imagent.model import operating_hold as O
from imagent.model.finance import npv
from imagent.render.xlsx_hold import add_hold_model

SOFFICE = shutil.which("soffice")
OP = dict(purchase_price=1000, acq_cost_pct=5, nla_py=5000, rent_ppy=100000, mgmt_ppy=30000, deposit_ppy=1000000,
          occupancy_pct=90, rent_free_months=1, opex_ppy=30000, rent_growth_pct=3, opex_growth_pct=2, capex_pct=2,
          hold_years=5, exit_cap_pct=5, exit_cost_pct=1, ltv_pct=50, loan_rate_pct=5, loan_fee_pct=1,
          other_income=2, am_fee_pct=0.3, amort_years=None, io_years=None, target_irr_pct=None)
LEASES = [{"tenant": "A", "area": 2000, "rent_ppy": 90000, "mgmt_ppy": None, "deposit_ppy": None,
           "rem_years": 2.5, "expiry": "2029-06"},
          {"tenant": "B", "area": 2000, "rent_ppy": 110000, "mgmt_ppy": 32000, "deposit_ppy": 1100000,
           "rem_years": 7.0, "expiry": "2033-12"}]


@pytest.mark.parametrize("extra", [{}, {"amort_years": 20, "io_years": 2}, {"ltv_pct": 0}])
def test_breakevens_are_exact(extra):
    p = {**OP, **extra}
    r = O.compute(p)
    assert all(abs(v) < 1e-6 for v in r["checks"].values())
    assert abs(npv(r["levered_irr_pct"] / 100, r["levered_cf"])) < 1e-6
    be = O.compute({**p, "exit_cap_pct": r["breakeven_exit_cap_pct"]}, solve=False)
    assert abs(sum(be["levered_cf"])) < 1e-6
    if p["ltv_pct"]:
        bv = O.compute({**p, "occupancy_pct": 100 - r["breakeven_vacancy_pct"]}, solve=False)
        assert bv["years"][0]["dscr"] == pytest.approx(1.0)
    # A&R 의 보유기간 = 기본 보유기간이면 본 계산과 같다
    h = next(x for x in r["hold_table"] if x["hold"] == p["hold_years"])
    assert h["levered_irr_pct"] == pytest.approx(r["levered_irr_pct"])


def test_amortization_schedule():
    r = O.compute({**OP, "amort_years": 10, "io_years": 2, "hold_years": 12})
    ys = r["years_all"]
    assert ys[0]["principal"] == 0 and ys[1]["principal"] == 0 and ys[2]["principal"] > 0
    assert sum(y["principal"] for y in ys[:12]) == pytest.approx(r["loan"])        # 거치 2년 + 10년이면 다 갚음
    ds = {round(y["debt_service"], 9) for y in ys[2:12]}
    assert len(ds) == 1                                                               # 원리금 균등


def test_max_price_hits_target():
    p = {**OP, "target_irr_pct": 9.0}
    r = O.compute(p)
    assert r["max_price"] is not None
    assert O.compute({**p, "purchase_price": r["max_price"]}, solve=False)["levered_irr_pct"] == pytest.approx(9.0, abs=1e-6)
    assert O.compute(OP)["max_price"] is None


def test_rent_roll_matches_aggregate_when_all_vacant():
    rr = O.compute(OP, leases=[{"tenant": "X", "area": 5000, "rent_ppy": 1, "mgmt_ppy": None, "deposit_ppy": None,
                                "rem_years": 0}])
    agg = O.compute(OP)
    assert rr["noi_y1"] == pytest.approx(agg["noi_y1"])
    r = O.compute(OP, leases=LEASES)
    y1 = r["years"][0]
    # 1년차: 두 임차인 모두 계약 중 + 공실 1,000평은 시장 임대료 × 90% × 11/12
    exp = (2000 * 90000 + 2000 * 110000) * 12 / 1e8 + 1000 * 100000 * 12 / 1e8 * 0.9 * 11 / 12
    assert y1["rent"] == pytest.approx(exp)


def test_flags():
    r = O.compute({**OP, "exit_cap_pct": 4.0})
    items = {f["item"]: f["level"] for f in r["flags"]}
    assert items.get("매각 Cap") == "주의"


def _recalc(tmp_path, wb):
    src = tmp_path / "m.xlsx"
    wb.save(src)
    out = tmp_path / "out"
    out.mkdir()
    subprocess.run([SOFFICE, "--headless", "--calc", "--convert-to", "xlsx", "--outdir", str(out), str(src)],
                   capture_output=True, timeout=300, check=True)
    return load_workbook(out / "m.xlsx", data_only=True)


def test_builds_without_soffice():
    wb = Workbook()
    wb.remove(wb.active)
    names = add_hold_model(wb, OP, O.compute(OP), "합성", leases=LEASES, as_of="2026-12")
    assert wb.sheetnames == names == ["Results", "Inputs", "RentRoll", "CashFlow", "A&R", "Sensitivity"]
    assert "cf_lcf0" in wb.defined_names and "rr_asof" in wb.defined_names


@pytest.mark.skipif(not SOFFICE, reason="LibreOffice 없음")
@pytest.mark.parametrize("extra,rr", [({}, False), ({"amort_years": 20, "io_years": 2, "hold_years": 7}, False),
                                      ({"ltv_pct": 0, "other_income": None, "am_fee_pct": None}, False),
                                      ({"amort_years": 25, "io_years": 1}, True),
                                      ({"rent_step_years": 2}, False), ({"rent_step_years": 3}, True),
                                      # 부가세(건물분 비율은 자동 추정됨)·보수·재임대 비용 — PPT 와 엑셀이 갈라지던 항목
                                      ({"bldg_ratio_pct": 40, "acq_fee_pct": 0.5, "setup_fee": 1, "trustee_fee_pct": 0.05,
                                        "admin_fee_pct": 0.03, "sales_fee_pct": 0.02}, False),
                                      ({"lc_months": 1, "ti_ppy": 200000, "downtime_months": 3, "renewal_pct": 40,
                                        "lease_term_years": 3}, True),
                                      ({"lc_months": 1, "bldg_ratio_pct": 40}, True),
                                      ({"lc_months": 1, "downtime_months": 2, "wale_yr": 2.6, "lease_term_years": 4,
                                        "rent_step_years": 2}, False),
                                      ({"lc_months": 1, "ti_ppy": 100000, "wale_yr": 3}, False),
                                      ({"lc_months": 1, "lease_term_years": 5}, False)])
def test_formulas_match_engine(tmp_path, extra, rr):
    p = {**OP, **extra}
    leases = LEASES if rr else None
    res = O.compute(p, leases=leases)
    wb = Workbook()
    wb.remove(wb.active)
    add_hold_model(wb, p, res, "합성", leases=leases, as_of="2026-12")
    out = _recalc(tmp_path, wb)
    ws = out["Results"]
    n = 0
    for r in range(4, ws.max_row + 1):
        v, e = ws.cell(r, 2).value, ws.cell(r, 4).value
        if isinstance(e, (int, float)):
            assert isinstance(v, (int, float)), (ws.cell(r, 1).value, v)
            assert v == pytest.approx(e, rel=1e-6, abs=1e-6), ws.cell(r, 1).value
            n += 1
    assert n >= 24
    wa = out["A&R"]
    for r in range(4, 12):
        assert wa.cell(r, 4).value == pytest.approx(wa.cell(r, 6).value, abs=1e-6)


def test_rent_step_cycle():
    """임대료 인상 주기: 비우면 매년, 2년이면 1·2년차 같고 3년차에 한 번 오름."""
    from imagent.model.operating_hold import rent_factor
    assert rent_factor(OP, 3) == pytest.approx(1.03 ** 2)
    p = {**OP, "rent_step_years": 2}
    assert [round(rent_factor(p, y), 6) for y in (1, 2, 3, 4, 5)] == [1, 1, 1.03, 1.03, round(1.03 ** 2, 6)]
    assert O.compute(p)["noi_y1"] == pytest.approx(O.compute(OP)["noi_y1"])
    assert O.compute(p)["years"][1]["rent"] < O.compute(OP)["years"][1]["rent"]


def test_rollover_rows_sum_to_model_rent():
    from imagent.model.operating_hold import rr_rent_by_lease, rr_revenue
    for y in range(1, 7):
        per, vac = rr_rent_by_lease(OP, y, LEASES)
        assert sum(per) + vac == pytest.approx(rr_revenue(OP, y, LEASES)["rent"])


def test_every_hold_input_is_in_workbook_or_warned():
    """엔진 입력이 엑셀 수식에도 없고 경고 목록에도 없으면, 엑셀과 PPT 가 말없이 갈라진다."""
    from imagent.render.xlsx_hold import ENGINE_ONLY, INPUTS
    have = {nm for _, items in INPUTS for nm, _ in items}
    # 앞의 것이 켜져야만 쓰이는 보조 입력 · 수익률 표 밖의 성과보수
    tied = {"refi_rate_pct", "refi_fee_pct", "mezz_rate_pct", "mezz_fee_pct", "hedge_ratio_pct", "deposit_yield_pct",
            "sales_growth_pct", "hurdle_pct", "carry_pct"}
    assert set(O.SPEC) - have - set(ENGINE_ONLY) - tied == set()
    p = {**OP, "mezz_ltv_pct": 10, "mezz_rate_pct": 8}
    wb = Workbook()
    wb.remove(wb.active)
    add_hold_model(wb, p, O.compute(p), "합성")
    text = " ".join(str(c.value) for r in wb["Results"].iter_rows(max_row=8) for c in r if c.value)
    assert "엑셀 수식에 없는 입력" in text and "중순위 대출" in text
