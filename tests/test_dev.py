"""개발 PFV 엔진(사용자 제공 개발 엑셀 3종의 계산 구조) 테스트. 입력은 모두 합성(가짜) 값."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli, sectors  # noqa: E402
from imagent.deal import Deal  # noqa: E402
from imagent.facts import Source  # noqa: E402
from imagent.model import run_model, krtax, scurve, pfv_dev, MODELS  # noqa: E402
from imagent.model.finance import irr  # noqa: E402


def demo(name):
    return yaml.safe_load((ROOT / "deals" / name / "assumptions.yaml").read_text(encoding="utf-8"))["assumptions"]


def test_scurve_table_sums_to_one():
    for n in range(10, 53):
        w, ok = scurve.curve(n)
        assert ok and len(w) == n and abs(sum(w) - 1) < 1e-9
    w, ok = scurve.curve(60)
    assert not ok and abs(sum(w) - 1) < 1e-9


def test_tax_and_fee_tables_hand_values():
    # 법인세: 과세표준 10억(1,000백만원) → 20 + 800×20% = 180, 지방소득세 10% 포함 198
    assert krtax.corporate_tax(1000) == pytest.approx(198.0)
    assert krtax.corporate_tax(150) == pytest.approx(16.5)
    # 법무사(부동산등기) 1,500백만원 → 0.884 + 500×0.05% = 1.134
    assert krtax.registry_fee(1500) == pytest.approx(1.134)
    # 감정평가 800백만원 → 0.695 + 300×0.09% = 0.965
    assert krtax.appraisal_fee(800) == pytest.approx(0.965)
    # PFV 설립: 자본금 400백만원 → 등록면허세 1.6 + 교육세 0.32 + 법인설립등기 0.6+100×0.08%
    assert krtax.pfv_setup_cost(400) == pytest.approx(1.6 + 0.32 + 0.68)


def test_irr_long_monthly_flow():
    cf = [-1000] + [0] * 30 + [-50] * 3 + [1300]
    r = irr(cf)
    assert r is not None and abs(sum(c / (1 + r) ** t for t, c in enumerate(cf))) < 1e-6


@pytest.mark.parametrize("deal,kind", [("demo_housing", "housing"), ("demo_dc", "datacenter"),
                                       ("demo_office_dev", "office")])
def test_engine_balances(deal, kind):
    r = pfv_dev.compute(demo(deal), kind)
    for k, v in r["checks"].items():
        if v is not None:
            assert abs(v) < 1e-4, (k, v)
    assert abs(sum(r["rows"]["공사비|공사비"]) - r["constr"]) < 1e-9
    assert r["tdc"] == pytest.approx(r["tic_ex_finance"] + r["finance"])


def test_housing_collection_matches_payment_terms():
    p = demo("demo_housing")
    r = pfv_dev.compute(p, "housing")
    rv = r["rv"]
    assert sum(rv["resi_inflow"]) == pytest.approx(rv["resi_rev"])
    dep = sum(rv["resi_rows"][0][3])
    assert dep == pytest.approx(rv["resi_rev"] * p["deposit_pct"] / 100)
    # 잔금은 준공월에 전액
    bal = rv["resi_rows"][-1]
    assert bal[0] == "잔금" and sum(bal[3]) == pytest.approx(bal[3][r["comp"]])


def test_more_price_more_profit_and_shortfall_reported():
    p = demo("demo_housing")
    base = pfv_dev.compute(p, "housing")["profit"]
    up = pfv_dev.compute({**p, "price_small_ppy": p["price_small_ppy"] * 1.1}, "housing")["profit"]
    assert up > base
    low = pfv_dev.compute({**p, "pf_a": 500, "pf_b_limit": 0}, "housing")
    assert low["shortfall_total"] > 0 and abs(low["checks"]["자금원천 = 자금사용(청산까지)"]) < 1e-4


@pytest.mark.parametrize("sector,deal,missing", [("dev_residential", "demo_housing", "price_small_ppy"),
                                                 ("dev_datacenter", "demo_dc", "price_per_mw"),
                                                 ("dev_office", "demo_office_dev", "exit_cap_pct")])
def test_blank_when_required_input_missing(sector, deal, missing):
    d = Deal({"meta": {"deal_id": "t", "sector": sector}})
    d.add_source(Source(id="U", title="합성 가정", method="human"))
    for k, v in demo(deal).items():
        if k != missing:
            d.put(f"assumptions.{k}", v, None, "U", method="human")
    res = run_model(d)
    assert missing in res["missing"]
    assert d.get("cost.tdc").is_blank and d.get("returns.equity_irr_pct").is_blank
    assert d.validate() == []


def test_new_profiles_registered():
    for pid in ("dev_residential", "dev_office", "dev_datacenter"):
        p = sectors.get(pid)
        assert p.status == "ready" and p.outline == "development" and p.model in MODELS
    assert sectors.get("housing").id == "dev_residential"
    assert sectors.get("office_lease").model == "office_lease"     # VELORA 재현용 간이 모델 유지


@pytest.mark.parametrize("deal,sector", [("demo_housing", "dev_residential"), ("demo_dc", "dev_datacenter")])
def test_dev_pipeline_pass(tmp_path, deal, sector):
    f = tmp_path / deal
    f.mkdir()
    shutil.copy(ROOT / "deals" / deal / "assumptions.yaml", f / "assumptions.yaml")
    out = cli.run(f, "서울특별시 시험구 시험동 1-1", "합성 딜", sector, collect_data=False, log=lambda *a: None)
    assert out["check"]["pass"], out["check"]
    from openpyxl import load_workbook
    names = set(load_workbook(out["xlsx"]).sheetnames)
    if deal == "demo_housing":
        assert {"Results", "Inputs", "Calc", "Monthly", "RefTables", "Values"} <= names
    else:
        assert {"Cashflow", "TIC_M"} <= names


def test_datacenter_impact_and_power_charge():
    """데이터센터 전용 비용: 영향평가 용역·한전 전기 시설부담금을 넣으면 그만큼 총사업비가 늘고, 비우면 0원 경고에 든다."""
    p = demo("demo_dc")
    base = pfv_dev.compute(p, "datacenter")
    more = pfv_dev.compute({**p, "impact_cost": 10.0, "power_charge": 50.0}, "datacenter")
    assert 60.0 - 1e-6 < more["tdc"] - base["tdc"] < 60.0 * 1.2     # 넣은 60억원 + 그만큼 늘어난 금융비
    from imagent.model import datacenter_dev, pfv_runner
    assert {"impact_cost", "power_charge"} <= datacenter_dev.OPTIONAL
    assert {"impact_cost", "power_charge"} <= set(pfv_runner.ZERO_COST_ITEMS)


def test_statutory_values_match_current_law():
    """2026-12-28 법령 대조: 학교용지부담금 0.4%·300세대, 종부세 토지분 공정시장가액비율 100%, 법인세 10/20/22/25%."""
    assert krtax.school_levy_applies(300) and not krtax.school_levy_applies(299)
    # 오피스텔: 전용 40㎡ 초과 120㎡ 이하만
    assert [krtax.school_levy_applies(300, True, a) for a in (40, 59, 120, 121)] == [False, True, True, False]
    p = demo("demo_housing")
    r = pfv_dev.compute(p, "housing")
    assert sum(r["rows"]["제세공과금|학교용지부담금"]) == pytest.approx(r["rv"]["resi_rev"] * 0.004)
    small = pfv_dev.compute({**p, "units_small": 240}, "housing")          # 290세대
    assert sum(small["rows"]["제세공과금|학교용지부담금"]) == 0
    # 공시가격 100억(10,000백만원): 과세표준 (100억 − 80억) × 100% = 20억 → 세액 10 − 재산세 공제 4.4 → ×1.2(농특세)
    base = 2000.0
    prop = 2.8 + (base * 0.7 - 1000) * 0.004
    assert krtax.land_comprehensive_tax(10000) == pytest.approx((base * 0.005 - prop) * 1.2)


def test_vat_is_taken_out_of_vat_inclusive_price():
    """포함가 = 공급가액 + 건물분 VAT. 건물 비율 100%면 포함가 ÷ 11, 비율이 있어도 되돌리면 맞아야 한다."""
    assert krtax.vat_in_price(110, 1.0) == pytest.approx(10)
    v = krtax.vat_in_price(1000, 0.4)
    assert v == pytest.approx(1000 * 0.4 * 10 / 110)
    assert krtax.vat_in_price(1000, 0.0) == 0


def test_only_housing_land_gets_separate_property_tax_after_permit():
    """분리과세(종부세 없음)는 주택건설사업 토지만. 오피스·오피스텔은 인허가 뒤에도 별도합산 + 종부세."""
    def crt_months(deal, kind, **over):
        p = {**demo(deal), "permit_done_month": 6, **over}
        r = pfv_dev.compute(p, kind)
        return sum(1 for x in r["rows"]["제세공과금|토지 종부세"] if x > 0)
    assert crt_months("demo_housing", "housing") == 1
    assert crt_months("demo_office_dev", "office") > 1
    assert crt_months("demo_housing", "housing", officetel=True) > 1


def test_building_acquisition_tax_base_includes_escalation():
    p = demo("demo_office_dev")
    a, b = (pfv_dev.compute({**p, "cost_escalation_pct": e}, "office") for e in (0, 3))
    esc = sum(b["rows"]["공사비|공사비 물가상승분"])
    rate = krtax.RATES["bldg_acq_nonhousing_overcrowded" if p.get("overcrowded_zone") else "bldg_acq_nonhousing"]
    tax = lambda r: sum(r["rows"]["제세공과금|보존등기 취득세"])   # noqa: E731
    assert esc > 0 and tax(b) - tax(a) == pytest.approx(esc * rate)


def test_pf_sweep_is_optional_and_repays_from_sales():
    """분양대금 중도 상환: 비우거나 0이면 기존과 같고, 넣으면 이자만 줄고 원금·자금 검산이 맞는다."""
    p = demo("demo_housing")
    base, off, on = (pfv_dev.compute({**p, "pf_sweep_pct": v}, "housing") for v in (None, 0, 60))
    assert off["led"] == base["led"] and base["pf_early_repaid"] == 0
    X = on["X"]
    assert sum(base["led"]["pf_out"][:X]) == 0 and on["pf_early_repaid"] > 0
    assert on["finance"] < base["finance"] and on["tic_ex_finance"] == pytest.approx(base["tic_ex_finance"])
    pre = lambda r: r["tax_detail"]["pre_tax"]                                  # 세전이익은 이자가 준 만큼만 늘고, 법인세는 그에 맞춰 는다
    assert pre(on) - pre(base) == pytest.approx(base["finance"] - on["finance"])
    assert 0 < on["profit"] - base["profit"] < base["finance"] - on["finance"]
    for m in range(X):                                   # 매월 상환 ≤ 분양불을 뺀 입금액 × 60%
        assert on["led"]["pf_out"][m] <= 0.6 * (on["led"]["inflow"][m] - on["led"]["deferred_pay"][m]) + 1e-9
    assert sum(on["led"]["pf_out"]) == pytest.approx(on["pf_a"] + on["pf_b_total"])
    tight = pfv_dev.compute({**p, "pf_sweep_pct": 100, "pf_a": 1200, "pf_b_limit": 400}, "housing")
    assert tight["pf_b_total"] <= 400 + 1e-9             # 갚은 한도를 다시 쓰지 않음
    for r in (on, tight):
        assert all(abs(v) < 1e-4 for v in r["checks"].values() if v is not None)
