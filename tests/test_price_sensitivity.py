"""분양가 민감도: 수입을 단가 대신 합계(고시 사업수입표 준용)로 넣어도, 분양가를 바꾼 시나리오는 결과가 달라져야 한다.
분양가를 바꿨는데 사업이익이 같으면 실패."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from imagent.model import housing_pfv, officetel_pfv, pfv_dev, pfv_runner

ROOT = Path(__file__).resolve().parents[1]


def demo(name):
    return yaml.safe_load((ROOT / "deals" / name / "assumptions.yaml").read_text(encoding="utf-8"))["assumptions"]


class _Deal:
    def __init__(self):
        self.tables, self.facts, self.review = {}, {}, []

    def set_table(self, tid, title, cols, rows, unit=None, note=None):
        self.tables[tid] = rows

    def set(self, p, f):
        self.facts[p] = f

    def get(self, p):
        from imagent.facts import Fact
        return self.facts.get(p, Fact.blank())

    def val(self, p):
        return None


def _profit(rows, case):
    return next(r["profit"].value for r in rows if r["case"] == case)


@pytest.mark.parametrize("fixed", [{}, {"resi_sale_rev": 12000.0, "other_sale_rev": 3000.0, "comm_area_py": 0}])
def test_price_cases_move_profit_even_with_fixed_totals(fixed):
    p = {**demo("demo_housing"), **fixed}
    base = {"result": pfv_dev.compute(p, "housing"), "params": p, "kind": "housing"}
    d = _Deal()
    pfv_runner.sensitivity(d, base, "housing_pfv", [
        ("기본안", {}), ("분양가 -10%", {k: 0.9 for k in ("price_small_ppy", "price_large_ppy", "comm_price_ppy")}),
        ("분양가 -5%", {k: 0.95 for k in ("price_small_ppy", "price_large_ppy", "comm_price_ppy")})],
        grid=(("분양가", ["price_small_ppy", "price_large_ppy", "comm_price_ppy"], [0.0, -0.10]),
              ("분양률", ["sale_rate_pct"], [0.0])))
    rows = d.tables["sensitivity"]
    b, m10, m5 = _profit(rows, "기본안"), _profit(rows, "분양가 -10%"), _profit(rows, "분양가 -5%")
    assert m10 < m5 < b
    g = d.tables["sensitivity_grid"]
    assert g[1]["c0"].value < g[0]["c0"].value
    tor = {r["driver"]: r["swing"].value for r in d.tables["tornado"]}
    assert tor["분양가"] > 0


def test_base_case_keeps_fixed_total():
    p = {**demo("demo_housing"), "resi_sale_rev": 12000.0}
    q = pfv_runner.scale(p, {})
    assert q["resi_sale_rev"] == 12000.0
    q2 = pfv_runner.scale(p, {"construction_ppy": 1.1})
    assert q2["resi_sale_rev"] == 12000.0
    q3 = pfv_runner.scale(p, {"price_small_ppy": 0.9, "price_large_ppy": 0.9})
    assert q3["resi_sale_rev"] == pytest.approx(10800.0)


def test_housing_and_officetel_cases_use_price_keys():
    # 두 섹터의 분양가 시나리오가 합계 수입 키와 이어진 단가 키를 쓰는지(이름이 바뀌면 고정 수입이 안 움직임)
    for mod in (housing_pfv, officetel_pfv):
        import inspect
        src = inspect.getsource(mod.sensitivity)
        assert any(k in src for k in pfv_runner.PRICE_TOTALS["resi_sale_rev"] + pfv_runner.PRICE_TOTALS["other_sale_rev"])
