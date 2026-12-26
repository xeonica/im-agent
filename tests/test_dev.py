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
