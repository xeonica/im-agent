import json
import shutil
from pathlib import Path

import openpyxl
import yaml

from imagent import cli
from imagent.deal import Deal
from imagent.render import xlsx_inputs

DEALS = Path(__file__).resolve().parents[1] / "deals"


def test_regen_from_edited_excel(tmp_path):
    d = tmp_path / "demo_op_office"
    shutil.copytree(DEALS / "demo_op_office", d, ignore=shutil.ignore_patterns("out"))
    m = json.loads((d / "deal.json").read_text(encoding="utf-8"))["meta"]
    r0 = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *a: None)
    irr0 = Deal.load(d / "deal.json").val("returns.levered_irr_pct")
    wb = openpyxl.load_workbook(r0["xlsx"])
    ws = wb["Inputs"]
    for row in ws.iter_rows(min_row=1):
        if row[0].value == "exit_cap_pct":
            row[2].value = 4.25
        if row[0].value == "purchase_price":
            row[2].value = 5500            # 같은 값 → 바뀐 것 아님
    edited = tmp_path / "edited.xlsx"
    wb.save(edited)
    r = cli.regen(d, edited, log=lambda *a: None)
    assert [c["name"] for c in r["changes"]] == ["exit_cap_pct"] and r["changes"][0]["new"] == 4.25
    a = yaml.safe_load((d / "assumptions.yaml").read_text(encoding="utf-8"))["assumptions"]["exit_cap_pct"]
    assert a["value"] == 4.25 and "엑셀 수정" in a["note"]
    deal = Deal.load(d / "deal.json")
    assert deal.val("model_inputs.exit_cap_pct") == 4.25 and deal.val("returns.levered_irr_pct") > irr0
    assert r["check"]["pass"]
    assert "exit_cap_pct: 4.75 → 4.25" in (d / "out" / "excel_changes.md").read_text(encoding="utf-8")


def test_read_inputs_skips_formulas_and_unknown(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inputs"
    ws.append(["이름", "항목", "값"])
    ws.append(["hold_years", "보유", 7])
    ws.append(["ltv_pct", "LTV", "=1+1"])
    ws.append(["evil", "모름", 1])
    ws.append(["loan_rate_pct", "금리", None])
    p = tmp_path / "x.xlsx"
    wb.save(p)
    assert xlsx_inputs.read_inputs(p, ["hold_years", "ltv_pct", "loan_rate_pct"]) == {"hold_years": 7}
