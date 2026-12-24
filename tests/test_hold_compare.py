import json
import shutil
from pathlib import Path

from imagent import cli
from imagent.deal import Deal

DEALS = Path(__file__).resolve().parents[1] / "deals"


def test_hold_compare_3_5_7(tmp_path):
    d = tmp_path / "demo_op_office"
    shutil.copytree(DEALS / "demo_op_office", d, ignore=shutil.ignore_patterns("out"))
    m = json.loads((d / "deal.json").read_text(encoding="utf-8"))["meta"]
    r = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *a: None)
    assert r["check"]["pass"]
    deal = Deal.load(d / "deal.json")
    rows = deal.table("hold_compare")["rows"]
    assert [x["hold"] for x in rows] == ["3년", "5년 (기준)", "7년"]
    ar = {x["hold"]: x["l"].value for x in deal.table("hold_returns")["rows"]}
    eq = None
    for x in rows:
        n = x["hold"].split("년")[0] + "년"
        assert x["l"].value == ar[n]                               # A&R 표와 같은 IRR
        e = x["dist"].value + x["sale"].value - x["profit"].value  # 순이익 = 배당 + 매각 순수령 − 자기자본
        assert eq is None or abs(e - eq) < 0.05
        eq = e
    assert rows[1]["d"].value == 0
    best = max(rows, key=lambda x: x["l"].value)
    assert best["hold"].startswith(f"{deal.val('returns.best_compare_hold_years')}년")


def test_hold_compare_absent_for_development(tmp_path):
    d = tmp_path / "demo_office_dev"
    shutil.copytree(DEALS / "demo_office_dev", d, ignore=shutil.ignore_patterns("out"))
    m = json.loads((d / "deal.json").read_text(encoding="utf-8"))["meta"]
    cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *a: None)
    assert Deal.load(d / "deal.json").table("hold_compare") is None
