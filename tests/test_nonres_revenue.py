"""주택개발 비주거(오피스텔·판매)·임대주택 매각 수입, 공개 층수로 공기 산정, 비주거 누락 경고."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli  # noqa: E402
from imagent.deal import Deal  # noqa: E402
from imagent.facts import Fact  # noqa: E402
from imagent.model import pfv_dev, pfv_runner  # noqa: E402

Q = lambda *a: None  # noqa: E731
SEUN = "서울특별시 중구 인현동2가 181-22"


def demo(name):
    return yaml.safe_load((ROOT / "deals" / name / "assumptions.yaml").read_text(encoding="utf-8"))["assumptions"]


def test_other_and_rental_revenue_enter_engine():
    p = demo("demo_housing")
    base = pfv_dev.compute(p, "housing")
    r = pfv_dev.compute({**p, "other_sale_rev": 1000.0, "rental_sale_rev": 200.0}, "housing")
    rv = r["rv"]
    assert rv["revenue"] == pytest.approx(base["rv"]["revenue"] + 1200.0)
    assert sum(rv["other_inflow"]) == pytest.approx(1000.0)
    assert sum(rv["inflow"]) == pytest.approx(sum(base["rv"]["inflow"]) + 1200.0)
    assert rv["inflow"][r["X"]] >= 200.0 - 1e-9
    for k, v in r["checks"].items():
        if v is not None:
            assert abs(v) < 1e-4, (k, v)
    assert r["profit"] > base["profit"]


class _D:
    def __init__(self, gfa):
        self.review, self.facts = [], {}
        self.g = {"building.gfa_above_m2": gfa}

    def val(self, p):
        return self.g.get(p)

    def set(self, p, f):
        self.facts[p] = f


def test_nonres_warning_when_sale_area_small():
    p = {"units_small": 100, "area_small_m2": 100.0, "units_large": 0, "area_large_m2": 0, "comm_area_py": 0}
    d = _D(50000.0)
    pfv_runner.nonres_check(d, p, {"rv": {"other_rev": 0}, "revenue": 1, "tdc": 1}, "model.x")
    assert d.review[0]["kind"] == "비주거 수입 미반영(중요)"
    assert "20%" in d.facts["revenue.nonres_warning"].value
    d2 = _D(50000.0)
    pfv_runner.nonres_check(d2, p, {"rv": {"other_rev": 500.0}, "revenue": 1, "tdc": 1}, "model.x")
    assert not d2.review and d2.facts["revenue.nonres_warning"].is_blank
    d3 = _D(11000.0)       # 분양 면적이 지상 연면적의 80% 이상이면 경고 없음
    pfv_runner.nonres_check(d3, p, {"rv": {"other_rev": 0}, "revenue": 1, "tdc": 1}, "model.x")
    assert not d3.review


def test_seun641_notice_revenue_and_floors(tmp_path):
    d = tmp_path / "seun641"
    shutil.copytree(ROOT / "deals" / "seun641", d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    land = {"sources": [{"id": "T_LAND", "title": "테스트 토지 시세", "method": "document"}],
            "facts": {"market.land_ppy_median": {"value": 30000, "unit": "만원/평", "source_id": "T_LAND"}}}
    (d / "documents.yaml").write_text(yaml.safe_dump(land, allow_unicode=True), encoding="utf-8")
    res = cli.run(d, SEUN, None, "dev_residential", collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    v = lambda p: deal.get(p).value  # noqa: E731
    assert v("model_inputs.other_sale_rev") == 9507.57
    assert v("model_inputs.rental_sale_rev") == 642.85
    assert v("model_inputs.floors_above") == 49
    assert deal.get("model_inputs.floors_above").source_id == "HANKYUNG_2026_07_01_SEUN"
    assert "지상 49층" in (deal.get("model_inputs.construction_months").note or "")
    assert v("revenue.nonres") == pytest.approx(9507.57)
    assert v("revenue.nonres_all") == pytest.approx(v("revenue.comm") + 9507.57 + 642.85, abs=0.02)
    assert deal.get("revenue.nonres_warning").is_blank
    cmp_ = next(r for r in deal.review if r.get("kind") == "고시 대조")
    ex = v("cost.tdc") - v("model_inputs.land_cost")
    assert f"토지비 제외 {ex:,.0f}억원" in cmp_["reason"] and "토지·종전자산 제외" in cmp_["reason"]
    assert any("종전자산" in r.get("reason", "") for r in deal.review if r.get("kind") == "토지비 확인(중요)")
    assert len(deal.table("notice_revenue")["rows"]) == 8
    assert res["check"]["pass"]
