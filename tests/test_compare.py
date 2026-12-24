import json
import shutil
from pathlib import Path

import pytest

from imagent import cli
from imagent.render import compare

DEALS = Path(__file__).resolve().parents[1] / "deals"


def _run(tmp, name):
    d = tmp / name
    shutil.copytree(DEALS / name, d, ignore=shutil.ignore_patterns("out"))
    m = json.loads((d / "deal.json").read_text(encoding="utf-8"))["meta"]
    cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *a: None)
    return d


def test_compare_dev_and_op(tmp_path):
    a, b = _run(tmp_path, "demo_office_dev"), _run(tmp_path, "demo_op_office")
    r = compare.build([a, b], tmp_path / "c.pptx")
    assert r["check"]["pass"] and r["check"]["values_checked"] > 10
    rows = r["deal"].table("deal_compare")["rows"]
    dev, op = rows
    assert dev["kind"] == "개발" and op["kind"] == "실물"
    assert dev["cap_in"].is_blank and not op["cap_in"].is_blank          # 개발엔 매입 Cap 없음
    assert dev["ppy"].method == "model" and dev["ppy"].value > 0
    assert op["irr_eq"].value == r["deal"].val("compare.best_irr_pct") or dev["irr_eq"].value == r["deal"].val("compare.best_irr_pct")
    with pytest.raises(ValueError):
        compare.compare([r["deal"]])
