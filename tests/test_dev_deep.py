"""개발 모델 보강(공사비 물가·관리형토지신탁·보상·명도·공공기여·미분양 할인·임대 안정화·용적률 추정·여러 필지). 합성 값."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent.deal import Deal  # noqa: E402
from imagent.facts import Fact, Source  # noqa: E402
from imagent.model import pfv_dev  # noqa: E402
from imagent.estimate.estimator import Estimator  # noqa: E402
from imagent.model import housing_pfv  # noqa: E402


def demo(name):
    return yaml.safe_load((ROOT / "deals" / name / "assumptions.yaml").read_text(encoding="utf-8"))["assumptions"]


def _ok(r):
    for k, v in r["checks"].items():
        if v is not None:
            assert abs(v) < 1e-4, (k, v)


def test_blank_new_inputs_change_nothing():
    p = demo("demo_housing")
    base = pfv_dev.compute(p, "housing")
    same = pfv_dev.compute({**p, "cost_escalation_pct": None, "mgmt_trust_fee_pct": None, "compensation_cost": None,
                            "eviction_cost": None, "public_contribution_cost": None, "unsold_discount_pct": None},
                           "housing")
    assert same["tdc"] == pytest.approx(base["tdc"]) and same["profit"] == pytest.approx(base["profit"])


def test_escalation_and_extra_cost_lines():
    p = demo("demo_housing")
    base = pfv_dev.compute(p, "housing")
    r = pfv_dev.compute({**p, "cost_escalation_pct": 3, "mgmt_trust_fee_pct": 1, "compensation_cost": 20,
                         "eviction_cost": 10, "public_contribution_cost": 30}, "housing")
    _ok(r)
    esc = sum(r["rows"]["공사비|공사비 물가상승분"])
    S = int(p["months_to_start"])
    assert esc > 0
    # 첫 기성월이 착공월이면 그 달 상승분은 (1.03)^(S/12)−1 만큼
    w0 = r["rows"]["공사비|공사비"][S]
    c0 = r["rows"]["공사비|공사 예비비"][S]
    assert r["rows"]["공사비|공사비 물가상승분"][S] == pytest.approx((w0 + c0) * (1.03 ** (S / 12) - 1))
    assert sum(r["rows"]["판매비 및 관리비|관리형토지신탁 수수료"]) == pytest.approx(r["revenue"] * 0.01)
    assert sum(r["rows"]["토지비 등|보상비"]) == pytest.approx(20)
    assert max(i for i, v in enumerate(r["rows"]["토지비 등|명도·이주비"]) if v) < S
    assert sum(r["rows"]["제세공과금|공공기여(기부채납) 비용"]) == pytest.approx(30)
    assert r["tic_ex_finance"] > base["tic_ex_finance"] + 60
    assert r["profit"] < base["profit"]


def test_unsold_discount_sale_adds_revenue_at_exit():
    p = {**demo("demo_housing"), "sale_rate_pct": 80}
    base = pfv_dev.compute(p, "housing")
    r = pfv_dev.compute({**p, "unsold_discount_pct": 20}, "housing")
    _ok(r)
    rv = r["rv"]
    assert rv["unsold_rev"] == pytest.approx(base["rv"]["resi_rev"] / 0.8 * 0.2 * 0.8, rel=1e-6)
    assert r["revenue"] == pytest.approx(base["revenue"] + rv["unsold_rev"])
    assert r["profit"] > base["profit"]


def test_office_leaseup_ramp_lowers_operating_noi_only():
    p = demo("demo_office_dev")
    base = pfv_dev.compute(p, "office")
    r = pfv_dev.compute({**p, "leaseup_months": 6}, "office")
    _ok(r)
    assert sum(r["rv"]["op_income"]) < sum(base["rv"]["op_income"])
    assert r["rv"]["noi_fwd"] == pytest.approx(base["rv"]["noi_fwd"])      # 매각가는 안정화 NOI 기준


def _deal(tmp_path, parcels, address="서울특별시 강남구 역삼동 1"):
    d = Deal({"meta": {"deal_id": "t", "address": address, "sector": "dev_residential"}}, path=tmp_path / "deal.json")
    d.add_source(Source(id="USER_INPUT", title="사용자 입력", method="human"))
    d.set("site.address_input", Fact(value=address, source_id="USER_INPUT", method="human"))
    cols = [{"key": "zoning", "label": "용도지역"}, {"key": "area", "label": "면적"}]
    d.set_table("parcels", "필지", cols, [{"zoning": Fact(value=z, source_id="USER_INPUT", method="human"),
                                          "area": Fact(value=a, unit="㎡", source_id="USER_INPUT", method="human")}
                                         for z, a in parcels])
    return d


def test_far_estimate_from_parcel_zoning_area_weighted(tmp_path):
    d = _deal(tmp_path, [("제3종일반주거지역", 600), ("준주거지역", 400)])
    e = Estimator(d, housing_pfv.SPEC, "housing")
    e.far_legal()
    f = d.get("estimates.far_pct")
    assert f.value == pytest.approx((600 * 250 + 400 * 400) / 1000)      # 서울: 시 조례 제55조
    assert "조례" in f.note and f.status == "review" and f.source_id == "SEOUL_FAR_ORDINANCE"
    d2 = _deal(tmp_path, [("제3종일반주거지역", 600), ("준주거지역", 400)], address="경기도 수원시 팔달구 인계동 1")
    Estimator(d2, housing_pfv.SPEC, "housing").far_legal()
    assert d2.get("estimates.far_pct").value == pytest.approx((600 * 300 + 400 * 500) / 1000)   # 그 밖: 법정 상한


def test_far_estimate_skips_when_notice_far_known(tmp_path):
    d = _deal(tmp_path, [("일반상업지역", 500)])
    d.set("planning.far_max_pct", Fact(value=800, unit="%", source_id="USER_INPUT", method="human"))
    Estimator(d, housing_pfv.SPEC, "housing").far_legal()
    assert d.get("estimates.far_pct").is_blank


def test_price_cap_flag_and_new_inputs_registered():
    from imagent.model import pfv_runner as R, office_dev
    for k in ("cost_escalation_pct", "mgmt_trust_fee_pct", "compensation_cost", "eviction_cost",
              "public_contribution_cost"):
        assert k in R.COMMON and k in R.COMMON_OPTIONAL
    assert "unsold_discount_pct" in housing_pfv.SPEC and "unsold_discount_pct" in housing_pfv.OPTIONAL
    assert "leaseup_months" in office_dev.SPEC and "leaseup_months" in office_dev.OPTIONAL
    assert "강남구" in R.PRICE_CAP_GU


def test_make_im_accepts_extra_addresses():
    import inspect
    from imagent import cli
    assert "extra_addresses" in inspect.signature(cli.run).parameters
    src = (ROOT / "imagent" / "mcp_server.py").read_text(encoding="utf-8")
    assert "extra_addresses" in src


def test_pf_tranche_c_and_tranche_table():
    """M6: 후순위 Tr.C(입력 시) — 착공 인출·청산 상환, 이자는 금융비. 트랜치 표는 원장에서."""
    from imagent.model import pfv_dev as _D, dev_chapters as _C
    from imagent.deal import Deal as _Deal
    import copy
    import yaml
    base = yaml.safe_load((ROOT / "deals" / "demo_housing" / "assumptions.yaml").read_text(encoding="utf-8"))["assumptions"]
    r0 = _D.compute(base, "housing")
    q = dict(base, pf_c=100.0, pf_c_rate_pct=9.0, pf_c_fee_pct=2.0)
    r1 = _D.compute(q, "housing")
    assert r1["checks"]["자금원천 = 자금사용(청산까지)"] == 0 and r1["checks"]["대출 잔액(청산 후)"] == 0
    assert r1["finance"] > r0["finance"] and r1["pf_c"] == 100.0
    assert abs(sum(r1["led"]["int_c"]) - 100 * 0.09 / 12 * (r1["X"] - r1["S"] + 1)) < 1e-6   # Tr.A 와 같이 착공월~청산월
    deal = _Deal({"meta": {"deal_id": "t"}})
    _C.pf_tranches(deal, q, r1, "model.test")
    names = [r["name"] for r in deal.table("pf_tranches")["rows"]]
    assert "본PF Tr.C" in names and names.index("본PF Tr.A") < names.index("본PF Tr.C")
    assert deal.get("finance.refi_month").value == r1["S"] + 1
