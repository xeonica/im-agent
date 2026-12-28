"""매일 점검(2026-12-28)에서 나온 표 오류 회귀 시험. 합성 데모 값."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent.deal import Deal  # noqa: E402
from imagent.facts import Source  # noqa: E402
from imagent.model import run_model  # noqa: E402
from imagent import labels  # noqa: E402


def _deal(name, sector):
    a = yaml.safe_load((ROOT / "deals" / name / "assumptions.yaml").read_text(encoding="utf-8"))["assumptions"]
    d = Deal({"meta": {"deal_id": "t", "sector": sector}})
    d.add_source(Source(id="U", title="합성 가정", method="human"))
    for k, v in a.items():
        if isinstance(v, dict):
            v = v.get("value")
        if v is not None:
            d.put(f"assumptions.{k}", v, None, "U", method="human")
    res = run_model(d)
    return d, res


def _v(cell):
    return cell.value if hasattr(cell, "value") else (cell or {}).get("value")


def test_senior_tranche_uses_own_amount():
    d, res = _deal("demo_office_dev", "dev_office")
    assert not res["missing"], res["missing"]
    t = d.table("pf_tranches")
    rows = {r["name"]: r for r in t["rows"]}
    sen = [r for n, r in rows.items() if n.startswith("준공")]
    if not sen:
        pytest.skip("준공 후 선순위 없음")
    r = sen[0]
    ltv = _v(r.get("ltv"))
    assert ltv is not None and ltv <= 100, ltv          # 누적이 쌓이면 100%를 넘음(점검 전 145.8)
    assert ltv == pytest.approx(65.0, abs=0.1)
    assert "누적" not in (t.get("note") or "") or "브릿지" in (t.get("note") or "")


def test_peak_shortfall_label():
    assert "월 최대 자금 부족" in (ROOT / "imagent" / "labels.py").read_text(encoding="utf-8")
    src = (ROOT / "imagent").rglob("*")
    bad = [p for p in src if p.suffix in (".py", ".yaml") and "추가 출자(최대)" in p.read_text(encoding="utf-8")]
    assert bad == []


@pytest.mark.parametrize("name,sector", [("demo_op_office", "op_office"), ("demo_op_hotel", "op_hotel"),
                                         ("demo_op_dc", "op_datacenter")])
def test_annual_cf_columns_add_up(name, sector):
    d, res = _deal(name, sector)
    t = d.table("annual_cf")
    keys = [c["key"] for c in t["columns"]]
    assert "other" in keys and "capex" in keys
    for r in t["rows"]:
        s = sum(_v(r[k]) or 0 for k in ("noi", "capex", "interest", "other"))
        assert s == pytest.approx(_v(r["eq"]), abs=0.02), r["year"]
    ck = res["result"]["checks"]
    chk = [k for k in ck if k.startswith("연도별 표")]
    assert chk and all(abs(ck[k]) < 1e-6 for k in chk)


def test_avg_coc_excludes_refi_proceeds():
    """사용자 결정(2026-12-28): 평균 배당수익률은 리파이낸싱 순수령을 뺀다."""
    from imagent.model.operating_hold import coc_cf
    d, res = _deal("demo_op_office", "op_office")
    r = res["result"]
    hold = r["years"][: int(res["params"]["hold_years"])]
    eq = r["equity"]
    assert any(y.get("refi_net", 0) for y in hold)          # 데모는 3년차 리파이낸싱
    want = sum(coc_cf(y) for y in hold) / len(hold) / eq * 100
    assert r["avg_coc_pct"] == pytest.approx(want)
    assert r["avg_coc_pct"] < sum(y["equity_cf"] for y in hold) / len(hold) / eq * 100
