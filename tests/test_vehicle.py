import json
import shutil
from pathlib import Path

from pptx import Presentation

from imagent import cli
from imagent.deal import Deal
from imagent.facts import Fact
from imagent.model import vehicle

DEALS = Path(__file__).resolve().parents[1] / "deals"


def _run(tmp_path, name, **kw):
    d = tmp_path / name
    shutil.copytree(DEALS / name, d, ignore=shutil.ignore_patterns("out"))
    m = json.loads((d / "deal.json").read_text(encoding="utf-8"))["meta"]
    r = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *a: None, **kw)
    return d, r


def test_operating_default_fund_chart(tmp_path):
    d, r = _run(tmp_path, "demo_op_office")
    assert r["check"]["pass"]
    deal = Deal.load(d / "deal.json")
    rows = deal.table("vehicle_chart")["rows"]
    roles = [x["role"] for x in rows]
    assert roles.count("vehicle") == 1 and "lender" in roles and "asset" in roles and roles.count("service") >= 4
    assert deal.val("structure.vehicle") == "부동산집합투자기구(펀드)"
    assert any(x["path"] == "structure.vehicle" for x in deal.review)
    txt = " ".join(sh.text_frame.text for s in Presentation(r["pptx"]).slides for sh in s.shapes if sh.has_text_frame)
    assert "신탁업자(수탁)" in txt and "출자 2,552.25억원" in txt.replace(" ", "").replace("출자", "출자 ")


def test_vehicle_choice_and_pref_split():
    d = Deal()
    d.set("assumptions.vehicle", Fact.model("리츠", None, ["x"]))
    d.set("structure.pref_equity_pct", Fact.model(50.0, "%", ["x"]))
    vehicle.build(d, "operating")
    rows = d.table("vehicle_chart")["rows"]
    assert d.val("structure.vehicle") == "위탁관리 부동산투자회사(리츠)"
    assert [x["name"] for x in rows if x["role"] == "investor"] == ["우선 주주", "보통 주주"]
    assert not any(x.get("path") == "structure.vehicle" for x in d.review)


def test_development_pfv_with_blank_lender(tmp_path):
    d, r = _run(tmp_path, "seun641")
    assert r["check"]["pass"]
    rows = Deal.load(d / "deal.json").table("vehicle_chart")["rows"]
    assert next(x for x in rows if x["role"] == "vehicle")["name"].startswith("PFV")
    assert any(x["role"] == "lender" for x in rows)


def test_vehicle_from_assumptions_yaml(tmp_path):
    import yaml
    d = tmp_path / "demo_op_office"
    shutil.copytree(DEALS / "demo_op_office", d, ignore=shutil.ignore_patterns("out"))
    a = yaml.safe_load((d / "assumptions.yaml").read_text(encoding="utf-8"))
    a["assumptions"]["vehicle"] = "리츠"
    (d / "assumptions.yaml").write_text(yaml.safe_dump(a, allow_unicode=True), encoding="utf-8")
    m = json.loads((d / "deal.json").read_text(encoding="utf-8"))["meta"]
    r = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *a: None)
    deal = Deal.load(d / "deal.json")
    assert r["check"]["pass"] and deal.val("structure.vehicle") == "위탁관리 부동산투자회사(리츠)"
    assert [x["name"] for x in deal.table("vehicle_chart")["rows"] if x["role"] == "investor"] == ["주주"]
