"""재무제표 3종: 대차·기말현금·손익 합계 검산이 0 이어야 한다."""
import json
import shutil
from pathlib import Path

import pytest

from imagent import cli
from imagent.deal import Deal

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", ["demo_housing", "demo_office_dev"])
def test_fin_statements_balance(tmp_path, name):
    d = tmp_path / name
    shutil.copytree(ROOT / "deals" / name, d, ignore=shutil.ignore_patterns("out"))
    m = json.load(open(d / "deal.json"))["meta"]
    res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *a: None)
    assert res["check"]["pass"]
    deal = Deal.load(d / "deal.json")
    for tid in ("fs_cf", "fs_is", "fs_bs", "fs_cap"):
        assert deal.tables[tid]["rows"], tid
    checks = {r["item"]: r for r in deal.tables["model_checks"]["rows"]}
    for k in ("재무상태표 대차 차이(최대 월)", "현금흐름표 기말현금 차이(최대 월)", "손익 합계 − 사업이익"):
        assert checks[k]["verdict"] == "PASS", k
    bs = {r["item"]: r for r in deal.tables["fs_bs"]["rows"]}
    last = [c["key"] for c in deal.tables["fs_bs"]["columns"]][-1]
    val = lambda r: r[last]["value"] if isinstance(r[last], dict) else r[last].value
    assert abs(val(bs["자산 합계"]) - val(bs["부채 합계"]) - val(bs["자본 합계"])) < 0.2


def test_fiscal_labels():
    from imagent.model.fin_statements import period_labels
    idx, names = period_labels(15, "2027-11")
    assert names == ["2027년", "2028년", "2029년"] and idx[0] == 0 and idx[2] == 1 and idx[14] == 2
    idx, names = period_labels(13, None)
    assert names == ["1년차", "2년차"]


def test_vat_schedule_refunds_everything(tmp_path):
    name = "demo_office_dev"
    d = tmp_path / name
    shutil.copytree(ROOT / "deals" / name, d, ignore=shutil.ignore_patterns("out"))
    m = json.load(open(d / "deal.json"))["meta"]
    res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *a: None)
    assert res["check"]["pass"]
    deal = Deal.load(d / "deal.json")
    paid, peak = deal.get("funding.vat_paid").value, deal.get("funding.vat_peak").value
    assert paid > 0 and 0 < peak < paid
    rows = deal.tables["vat_schedule"]["rows"]
    v = lambda x: x["value"] if isinstance(x, dict) else x.value
    assert abs(sum(v(r["paid"]) for r in rows) - sum(v(r["refund"]) for r in rows)) < 0.5
    assert abs(v(rows[-1]["end"])) < 0.05


def test_depreciation_and_tax_reference(tmp_path):
    out = {}
    for name in ("demo_office_dev", "demo_housing"):
        d = tmp_path / name
        shutil.copytree(ROOT / "deals" / name, d, ignore=shutil.ignore_patterns("out"))
        m = json.load(open(d / "deal.json"))["meta"]
        res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *a: None)
        assert res["check"]["pass"]
        out[name] = Deal.load(d / "deal.json")
    assert out["demo_office_dev"].get("returns.fs_depreciation").value > 0
    assert out["demo_housing"].get("returns.fs_depreciation").value == 0
    for deal in out.values():
        assert 0 <= deal.get("returns.tax_deducted").value <= deal.get("returns.tax_engine").value


SOFFICE = shutil.which("soffice") or shutil.which("libreoffice")


@pytest.mark.skipif(not SOFFICE, reason="LibreOffice 없음")
@pytest.mark.parametrize("name", ["demo_housing", "demo_office_dev"])
def test_fs_formula_sheets_match_engine(tmp_path, name):
    """엑셀 FS_M·FS_Y 수식을 다시 계산하면 검산 0, 연말 재무상태표·당기순이익이 엔진 표와 같다."""
    import subprocess
    from openpyxl import load_workbook
    d = tmp_path / name
    shutil.copytree(ROOT / "deals" / name, d, ignore=shutil.ignore_patterns("out"))
    m = json.load(open(d / "deal.json"))["meta"]
    res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *a: None)
    out = tmp_path / "re"
    out.mkdir()
    subprocess.run([SOFFICE, "--headless", "--calc", "--convert-to", "xlsx", "--outdir", str(out), str(res["xlsx"])],
                   capture_output=True, timeout=300, check=True)
    wy = load_workbook(out / Path(res["xlsx"]).name, data_only=True)["FS_Y"]
    lines = {wy.cell(r, 1).value: [wy.cell(r, c).value for c in range(2, wy.max_column + 1)]
             for r in range(3, wy.max_row + 1)}
    for k, vals in lines.items():
        if k and k.startswith("검산"):
            assert all(abs(v) < 1e-6 for v in vals if isinstance(v, (int, float))), k
    deal = Deal.load(d / "deal.json")
    v = lambda x: x["value"] if isinstance(x, dict) else x.value   # noqa: E731
    for row in deal.tables["fs_bs"]["rows"]:
        xl = lines[row["item"]][1:]
        eng = [v(row[f"p{i}"]) for i in range(len(xl))]
        assert xl == pytest.approx(eng, abs=0.06), row["item"]
    assert lines["당기순이익"][0] == pytest.approx(deal.get("returns.fs_net_income").value, abs=0.06)
