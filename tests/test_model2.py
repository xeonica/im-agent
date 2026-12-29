"""모델링 2차(PRIDE 샘플 구조): 토지 분할 지급·영향평가 5종·Tr.B 미인출수수료·우선배당·대출금 BEP·입주관리비·발코니·오피스텔.
모두 선택 입력 — 비우면 기존 결과와 같아야 한다. 숫자는 시험용 임의 값(실제 사례 아님)."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli, sectors  # noqa: E402
from imagent.deal import Deal  # noqa: E402
from imagent.model import krtax, pfv_dev  # noqa: E402

Q = lambda *a: None  # noqa: E731


def _p(**over):
    p = yaml.safe_load((ROOT / "deals" / "demo_housing" / "assumptions.yaml").read_text())["assumptions"]
    p.update(over)
    return p


def _row(res, key):
    return res["rows"].get(key)


def test_blank_new_inputs_change_nothing():
    base = pfv_dev.compute(_p(), "housing")
    blank = pfv_dev.compute(_p(land_deposit_pct=10, land_middle_pct=20, impact_deposit_pct=30, pf_b_undrawn_fee_pct=0.5,
                               pref_rate_a=None), "housing")
    # 잔금월·영향평가 금액·Tr.B 한도가 없으면 분할·미인출수수료는 일어나지 않음
    assert blank["profit"] == pytest.approx(base["profit"], abs=1e-9)
    assert blank["tdc"] == pytest.approx(base["tdc"], abs=1e-9)
    assert not any("영향평가" in k and k.endswith("평가") and k != "용역비 및 부대비용|인허가·영향평가" for k in blank["rows"])


def test_land_installments_and_acq_tax_at_balance():
    land = _p()["land_cost"]
    r = pfv_dev.compute(_p(land_balance_month=4, land_deposit_pct=10, land_middle_pct=20, land_middle_month=2), "housing")
    a = _row(r, "토지비 등|토지비")
    assert a[0] == pytest.approx(land * 0.1) and a[2] == pytest.approx(land * 0.2) and a[4] == pytest.approx(land * 0.7)
    assert sum(a) == pytest.approx(land)
    acq = _row(r, "토지비 등|취득세 등")
    assert acq[0] == 0 and acq[4] == pytest.approx(r["acq"])
    assert all(abs(v) < 1e-6 for v in r["checks"].values() if v is not None)
    with pytest.raises(ValueError):
        pfv_dev.compute(_p(land_balance_month=4, land_deposit_pct=60, land_middle_pct=50), "housing")


def test_impact_assessments_lines_vat_and_deposit():
    r0 = pfv_dev.compute(_p(), "housing")
    r = pfv_dev.compute(_p(impact_env_cost=3, impact_underground_cost=2), "housing")
    env, und = _row(r, "용역비 및 부대비용|환경영향평가"), _row(r, "용역비 및 부대비용|지하안전영향평가")
    assert sum(env) == pytest.approx(3) and sum(und) == pytest.approx(2)
    assert _row(r, "용역비 및 부대비용|교통영향평가") is None          # 넣지 않은 평가는 줄도 없음
    vat0, vat1 = sum(_row(r0, "제세공과금|매입 VAT 불공제")), sum(_row(r, "제세공과금|매입 VAT 불공제"))
    assert vat1 - vat0 == pytest.approx(5 * krtax.RATES["vat"] * r["vat_exempt_share"], rel=0.02)  # 불공제분(근사)
    d = pfv_dev.compute(_p(impact_env_cost=3, impact_deposit_pct=30), "housing")
    a = _row(d, "용역비 및 부대비용|환경영향평가")
    assert a[0] == pytest.approx(0.9) and a[d["P"]] == pytest.approx(2.1)


def test_optional_levies_and_cm():
    r0 = pfv_dev.compute(_p(), "housing")
    r = pfv_dev.compute(_p(dev_charge=7, water_levy=2, housing_bond_cost=1.2, cm_cost=6, land_balance_month=3), "housing")
    assert _row(r, "제세공과금|개발부담금")[r["comp"]] == pytest.approx(7)
    assert _row(r, "제세공과금|국민주택채권 매입 할인비용")[3] == pytest.approx(1.2)
    cm = _row(r, "용역비 및 부대비용|CM·사업관리 용역")
    assert sum(cm) == pytest.approx(6) and cm[r["S"]] > 0 and cm[r["S"] - 1] == 0
    assert _row(r0, "제세공과금|개발부담금") is None


def test_undrawn_fee_only_with_limit():
    r = pfv_dev.compute(_p(pf_a=1000, pf_b_limit=900, pf_b_undrawn_fee_pct=0.5), "housing")
    assert r["undrawn_fee"] > 0
    assert ("본PF Tr.B 미인출수수료", pytest.approx(r["undrawn_fee"])) in r["cats"]["금융비용"]
    assert r["checks"]["자금원천 = 자금사용(청산까지)"] == pytest.approx(0, abs=1e-6)
    # 첫 달 수수료 = 한도 전부 미인출 × 요율/12
    assert r["led"]["undrawn"][r["S"]] == pytest.approx(900 * 0.005 / 12)
    assert pfv_dev.compute(_p(pf_a=1000, pf_b_undrawn_fee_pct=0.5), "housing")["undrawn_fee"] == 0


def test_preferred_return_waterfall():
    r0 = pfv_dev.compute(_p(), "housing")
    r = pfv_dev.compute(_p(pref_rate_a=8), "housing")
    eq_a = _p()["equity"]
    a = next(e for e in r["eq_rows"] if e["name"] == "출자자 A")
    due = eq_a * 0.08 * r["X"] / 12
    profit = r["led"]["eq_profit"][r["X"]]
    assert a["pref_paid"] == pytest.approx(min(due, max(profit, 0)))
    assert sum(e["profit"] for e in r["eq_rows"]) == pytest.approx(profit)       # 배분 합계 = 시행이익
    a0 = next(e for e in r0["eq_rows"] if e["name"] == "출자자 A")
    if profit > due:
        assert a["profit"] > a0["profit"]


def test_loan_bep_and_balcony_and_move_in():
    r = pfv_dev.compute(_p(), "housing")
    loans = r["pf_a"] + r["pf_b_total"] + r["pf_c"]
    assert r["loan_bep_pct"] == pytest.approx(loans / r["rv"]["revenue_full"] * 100)
    b = pfv_dev.compute(_p(balcony_rev=12, move_in_cost=4), "housing")
    assert b["revenue"] - r["revenue"] == pytest.approx(12)
    assert b["rv"]["inflow"][b["comp"]] - r["rv"]["inflow"][r["comp"]] == pytest.approx(12)
    assert sum(_row(b, "판매비 및 관리비|입주관리비")) == pytest.approx(4)


def test_officetel_rules():
    p = _p(units_small=0, area_small_m2=0, price_small_ppy=0, units_large=300, area_large_m2=30, price_large_ppy=9000,
           officetel=True)
    r = pfv_dev.compute(p, "housing")
    assert sum(_row(r, "제세공과금|학교용지부담금")) == 0
    assert r["vat_exempt_share"] == 0
    assert sum(_row(r, "제세공과금|매입 VAT 불공제")) == 0
    base = r["constr"] + r["constr"] * (p.get("contingency_pct") or 0) / 100 + r["design"]
    nonres = krtax.RATES["bldg_acq_nonhousing_overcrowded"] if p.get("overcrowded_zone") else krtax.RATES["bldg_acq_nonhousing"]
    assert sum(_row(r, "제세공과금|보존등기 취득세")) == pytest.approx(base * nonres)
    assert r["rv"]["vat_collected"] > 0                     # 건물분 VAT 과세


def _copy(tmp_path, name, set_=None, tag=""):
    d = tmp_path / (name + tag)
    shutil.copytree(ROOT / "deals" / name, d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    a = yaml.safe_load((d / "assumptions.yaml").read_text(encoding="utf-8"))
    a["assumptions"].update(set_ or {})
    (d / "assumptions.yaml").write_text(yaml.safe_dump(a, allow_unicode=True), encoding="utf-8")
    return d


def test_officetel_sector_runs(tmp_path):
    prof = sectors.get("dev_officetel")
    assert prof.model == "officetel_pfv" and prof.status == "ready"
    d = _copy(tmp_path, "demo_housing", {"units_large": 300, "area_large_m2": 30, "price_large_ppy": 9000,
                                          "pref_rate_a": 6, "impact_traffic_cost": 2}, tag="offi")
    res = cli.run(d, "서울특별시 중구 가상로 9", None, "dev_officetel", collect_data=False, log=Q)
    assert res["model"]["missing"] == [] and res["check"]["pass"]
    deal = Deal.load(d / "deal.json")
    assert deal.val("revenue.resi") > 0
    rows = {r["item"]: r for r in deal.table("tic_detail")["rows"]}
    assert "교통영향평가" in rows
    assert not any(r["kind"].startswith("비주거 수입 미반영") for r in deal.review)   # 전용률 때문에 오탐하지 않음
    assert "우선배당(억원)" in [c["label"] for c in deal.table("equity_returns")["columns"]]
    out = list((d / "out").glob("*.xlsx"))
    assert out


@pytest.mark.parametrize("deal_dir,kind", [("demo_office_dev", "office"), ("demo_dc", "datacenter")])
def test_new_items_in_other_kinds(deal_dir, kind):
    p = yaml.safe_load((ROOT / "deals" / deal_dir / "assumptions.yaml").read_text())["assumptions"]
    base = pfv_dev.compute(dict(p), kind)
    q = dict(p, impact_env_cost=2, dev_charge=3, land_balance_month=2, land_deposit_pct=10, pref_rate_a=5,
             pf_b_limit=(p.get("pf_b_limit") or 300), pf_b_undrawn_fee_pct=0.5)
    r = pfv_dev.compute(q, kind)
    assert sum(_row(r, "용역비 및 부대비용|환경영향평가")) == pytest.approx(2)
    assert sum(_row(r, "제세공과금|개발부담금")) == pytest.approx(3)
    assert r["checks"]["자금원천 = 자금사용(청산까지)"] == pytest.approx(0, abs=1e-6)
    assert r["loan_bep_pct"] is None or kind == "housing"
    assert r["tic_ex_finance"] > base["tic_ex_finance"]      # 금융비는 Tr.B 한도를 넣으면 출자로 대체돼 줄 수 있어 뺀다
