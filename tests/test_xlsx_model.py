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
@pytest.mark.parametrize("over", [{}, {"pf_a": 1000, "pf_b_limit": 300}, {"middle_count": 0, "comm_area_py": 0}, {"middle_months": None}])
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
