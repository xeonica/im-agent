"""수식 모델(xlsx_model)이 파이썬 엔진(pfv_dev)과 같은 값을 내는지 — LibreOffice 로 다시 계산해 대조."""
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from openpyxl import Workbook, load_workbook

from imagent.model import pfv_dev
from imagent.render.xlsx_model import add_housing_model

ROOT = Path(__file__).resolve().parents[1]
SOFFICE = shutil.which("soffice")


def _params(**over):
    p = yaml.safe_load((ROOT / "deals" / "demo_housing" / "assumptions.yaml").read_text())["assumptions"]
    p.update(over)
    return p


def _recalc(tmp_path, wb):
    src = tmp_path / "m.xlsx"
    wb.save(src)
    out = tmp_path / "out"
    out.mkdir()
    subprocess.run([SOFFICE, "--headless", "--calc", "--convert-to", "xlsx", "--outdir", str(out), str(src)],
                   capture_output=True, timeout=300, check=True)
    return load_workbook(out / "m.xlsx", data_only=True)


def test_builds_without_soffice():
    p = _params()
    wb = Workbook()
    wb.remove(wb.active)
    names = add_housing_model(wb, p, pfv_dev.compute(p, "housing"), "합성")
    assert wb.sheetnames[:5] == ["Results", "Inputs", "Calc", "Monthly", "RefTables"] and set(names) == set(wb.sheetnames)
    assert "m_exit" in wb.defined_names and "construction_ppy" in wb.defined_names


@pytest.mark.skipif(not SOFFICE, reason="LibreOffice 없음")
@pytest.mark.parametrize("over", [
    {}, {"pf_a": 1000, "pf_b_limit": 300}, {"middle_count": 0, "comm_area_py": 0}, {"middle_months": None},
    # 모델링 2차: 토지 분할 지급·영향평가 5종·미인출수수료·우선배당·입주관리비·발코니
    {"land_balance_month": 4, "land_deposit_pct": 10, "land_middle_pct": 20, "land_middle_month": 2,
     "impact_env_cost": 3, "impact_traffic_cost": 2, "impact_underground_cost": 1.5, "move_in_cost": 4, "balcony_rev": 12,
     "pf_a": 1000, "pf_b_limit": 900, "pf_b_undrawn_fee_pct": 0.5, "pref_rate_a": 8},
    {"impact_disaster_cost": 1, "impact_edu_cost": 0.8, "impact_deposit_pct": 30, "land_balance_month": 3,
     "land_deposit_pct": 10, "dev_charge": 7, "water_levy": 2, "housing_bond_cost": 1.2, "cm_cost": 6},
    # 고시 준용 딜(세운 등): 분양수입 합계 직접 입력·비주거 분양·임대주택 매각·고시 총지출 차액/감액, 연면적만 입력
    {"resi_sale_rev": 3000, "other_sale_rev": 800, "rental_sale_rev": 150, "other_dev_cost": 120,
     "gfa_total_m2": 40000, "gfa_above_m2": None, "far_pct": 600},
    {"resi_sale_rev": 3000, "notice_adj_cost": -90, "comm_area_py": 0, "gfa_total_m2": 40000, "gfa_above_m2": None},
    # 오피스텔: 85㎡ 이하 칸 0, 과세 칸에 호실
    {"officetel": True, "units_small": 0, "area_small_m2": 0, "price_small_ppy": 0, "units_large": 300,
     "area_large_m2": 30, "price_large_ppy": 9000}])
def test_formulas_match_engine(tmp_path, over):
    p = _params(**over)
    res = pfv_dev.compute(p, "housing")
    wb = Workbook()
    wb.remove(wb.active)
    add_housing_model(wb, p, res, "합성")
    ws = _recalc(tmp_path, wb)["Results"]
    checked = 0
    for row in ws.iter_rows(min_row=4, max_col=4):
        label, got, _, eng = (c.value for c in row)
        if label == "연차":
            break
        if isinstance(eng, (int, float)):
            assert isinstance(got, (int, float)), (label, got)
            assert got == pytest.approx(eng, rel=1e-6, abs=1e-5), label
            checked += 1
    assert checked >= 30
