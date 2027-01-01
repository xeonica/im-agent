"""복합개발(분양 + 임대 후 매각) 테스트. 입력은 모두 합성(가짜) 값."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import sectors  # noqa: E402
from imagent.deal import Deal  # noqa: E402
from imagent.facts import Source  # noqa: E402
from imagent.model import run_model, pfv_dev, krtax, MODELS  # noqa: E402


def demo():
    return yaml.safe_load((ROOT / "deals" / "demo_office_dev" / "assumptions.yaml").read_text(encoding="utf-8"))["assumptions"]


SALE = {"sale_area_py": 1500.0, "sale_price_ppy": 4000.0, "sale_rate_pct": 90.0, "sale_deposit_pct": 10.0,
        "ad_pct": 1.0, "agency_pct": 2.0}


def test_office_without_sale_part_unchanged():
    p = demo()
    a = pfv_dev.compute(p, "office")
    b = pfv_dev.compute({**p, "sale_area_py": None, "sale_price_ppy": 3000.0}, "office")
    assert a["profit"] == b["profit"] and a["equity_irr_pct"] == b["equity_irr_pct"]
    assert "sale_rev" not in a["rv"]


def test_mixed_engine_balances_and_sale_schedule():
    p = {**demo(), **SALE}
    base = pfv_dev.compute(demo(), "office")
    r = pfv_dev.compute(p, "office")
    for k, v in r["checks"].items():
        if v is not None:
            assert abs(v) < 1e-4, (k, v)
    rv = r["rv"]
    br = r["bldg_ratio"] if r["bldg_ratio"] is not None else 1.0
    gross = 1500 * 4000 / 1e4
    assert rv["sale_rev"] == pytest.approx((gross - gross * br * krtax.RATES["vat"] / (1 + krtax.RATES["vat"])) * 0.9)   # 포함가 중 건물분 VAT = ×10/110
    assert rv["lease_value"] == pytest.approx(base["rv"]["sale_value"])
    assert r["revenue"] == pytest.approx(rv["lease_value"] + rv["sale_rev"])
    assert sum(rv["sale_inflow"]) == pytest.approx(rv["sale_rev"])
    # 착공 전 계약분: 계약금 10% 는 계약 월, 나머지는 준공 월
    comp = r["comp"]
    pre = sum(rv["contract"][:comp])
    assert rv["sale_inflow"][comp] == pytest.approx(pre * 0.9 + rv["contract"][comp])
    # 매각 수수료는 임대분 매각가에만, 분양 수수료는 분양수입에
    fee = dict(r["cats"]["판매비 및 관리비"])
    assert fee["매각 수수료"] == pytest.approx(rv["lease_value"] * (p.get("sale_cost_pct") or 0) / 100)
    assert fee["분양대행 수수료"] == pytest.approx(rv["sale_rev"] * 0.02)
    assert fee["광고선전비"] == pytest.approx(rv["sale_rev"] * 0.01)
    assert r["profit"] > base["profit"]


def _deal(skip=()):
    d = Deal({"meta": {"deal_id": "t", "sector": "dev_mixed"}})
    d.add_source(Source(id="U", title="합성 가정", method="human"))
    for k, v in {**demo(), **SALE}.items():
        if k not in skip:
            d.put(f"assumptions.{k}", v, None, "U", method="human")
    return d


def test_dev_mixed_sector_runs_and_tables():
    assert sectors.get("dev_mixed").model == "mixed_dev" and "mixed_dev" in MODELS
    d = _deal()
    res = run_model(d)
    assert res["missing"] == [] and res["result"] is not None
    assert d.val("revenue.presale") == pytest.approx(round(res["result"]["rv"]["sale_rev"], 2))
    items = [r["item"] for r in d.table("revenue_summary")["rows"]]
    assert "분양수입(VAT 차감, 억원)" in items and "임대분 매각가(억원)" in items
    assert d.validate() == []


def test_dev_mixed_blank_without_sale_rate():
    d = _deal(skip=("sale_rate_pct",))
    res = run_model(d)
    assert "sale_rate_pct" in res["missing"] and d.get("cost.tdc").is_blank


def test_dev_mixed_cli_builds_im(tmp_path):
    from imagent import cli
    d = tmp_path / "t"
    d.mkdir()
    a = {**demo(), **SALE}
    (d / "assumptions.yaml").write_text(yaml.safe_dump({"assumptions": a}, allow_unicode=True), encoding="utf-8")
    res = cli.run(d, "서울특별시 중구 테스트로 1", "t", "dev_mixed", collect_data=False, log=lambda *x, **k: None)
    assert res["model"]["missing"] == [] and res["check"]["pass"]
    assert list(d.rglob("*.pptx")) and list(d.rglob("*.xlsx"))
