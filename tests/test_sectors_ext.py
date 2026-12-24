"""섹터 확장: 실물 호텔·데이터센터, 개발 물류, 실물 오피스 임대료 추정."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli, sectors  # noqa: E402
from imagent.collect import leasing  # noqa: E402
from imagent.deal import Deal  # noqa: E402
from imagent.model import hotel_hold, dc_hold, operating_hold  # noqa: E402

Q = lambda *a: None  # noqa: E731


def _copy(tmp_path, name, drop=()):
    d = tmp_path / name
    shutil.copytree(ROOT / "deals" / name, d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    if drop:
        a = yaml.safe_load((d / "assumptions.yaml").read_text(encoding="utf-8"))
        for k in drop:
            a["assumptions"][k] = None
        (d / "assumptions.yaml").write_text(yaml.safe_dump(a, allow_unicode=True), encoding="utf-8")
    return d


def test_new_profiles_ready():
    for pid in ("op_hotel", "op_datacenter", "dev_logistics"):
        assert sectors.get(pid).status == "ready" and sectors.get(pid).outline


def test_hotel_revenue_by_hand():
    p = {"rooms": 100, "adr_won": 200000, "occupancy_pct": 80, "other_rev_pct": 25, "gop_margin_pct": 40,
         "mgmt_fee_pct": 3, "fixed_charges": 5, "rent_growth_pct": 0, "opex_growth_pct": 0}
    r = hotel_hold.revenue(p, 1)
    rooms = 100 * 200000 * 365 * 0.8 / 1e8                  # 58.4억
    total = rooms * 1.25
    assert r["rent"] == pytest.approx(rooms)
    assert r["rent"] + r["other"] == pytest.approx(total)
    assert total - r["opex"] == pytest.approx(total * 0.40 - total * 0.03 - 5)     # NOI = GOP − 기본보수 − 고정비


def test_dc_revenue_by_hand():
    p = {"capacity_mw": 10, "rent_kw_won": 200000, "occupancy_pct": 90, "opex_kw_won": 30000,
         "rent_growth_pct": 0, "opex_growth_pct": 0}
    r = dc_hold.revenue(p, 1)
    assert r["rent"] == pytest.approx(10000 * 200000 * 12 * 0.9 / 1e8)
    assert r["opex"] == pytest.approx(10000 * 30000 * 12 / 1e8)


@pytest.mark.parametrize("name,sector,addr", [
    ("demo_op_hotel", "op_hotel", "서울특별시 중구 가상로 2"),
    ("demo_op_dc", "op_datacenter", "경기도 안양시 동안구 가상로 3"),
    ("demo_dev_logistics", "dev_logistics", "경기도 이천시 마장면 가상로 4"),
])
def test_demo_runs_and_checks(tmp_path, name, sector, addr):
    res = cli.run(_copy(tmp_path, name), addr, None, sector, collect_data=False, log=Q)
    assert res["model"]["missing"] == [] and res["check"]["pass"]


def test_logistics_cost_from_warehouse_template(tmp_path):
    d = _copy(tmp_path, "demo_dev_logistics")
    cli.run(d, "경기도 이천시 마장면 가상로 4", None, "dev_logistics", collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    f = deal.get("estimates.construction_ppy")
    assert f.status == "review" and "창고" in f.note
    assert deal.meta["cost_estimate"]["type"] == "창고"
    assert deal.get("estimates.rent_ppy").is_blank          # 물류에는 오피스 권역 임대료를 쓰지 않음


def test_op_office_rent_from_flyers_in_won(tmp_path):
    d = _copy(tmp_path, "demo_op_office", drop=["rent_ppy", "mgmt_ppy", "occupancy_pct"])
    res = cli.run(d, "서울특별시 중구 가상로 1", None, "op_office", collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    st = leasing.zone_stats("CBD")
    assert deal.get("model_inputs.rent_ppy").value == pytest.approx(st["rent_ppy"] * 1e4)
    from imagent.estimate import estimator
    assert deal.get("model_inputs.occupancy_pct").value == pytest.approx(100 - estimator.vacancy_latest("CBD")[0])
    assert res["model"]["missing"] == [] and res["check"]["pass"]


def test_lease_model_unchanged_by_refactor():
    p = {"purchase_price": 1000, "acq_cost_pct": 5, "nla_py": 10000, "rent_ppy": 100000, "mgmt_ppy": 30000,
         "deposit_ppy": 1000000, "occupancy_pct": 100, "rent_free_months": 0, "opex_ppy": 30000,
         "rent_growth_pct": 0, "opex_growth_pct": 0, "capex_pct": 0, "hold_years": 3, "exit_cap_pct": 5,
         "exit_cost_pct": 0, "ltv_pct": 0, "loan_rate_pct": 0, "loan_fee_pct": 0}
    r = operating_hold.compute(p)
    assert r["noi_y1"] == pytest.approx(10000 * 100000 * 12 / 1e8)      # 120억
    assert r["deposits"] == pytest.approx(100.0)
    assert r["exit_value"] == pytest.approx(2400.0)


@pytest.mark.parametrize("name,sector,addr,cap,sid", [
    ("demo_op_office", "op_office", "서울특별시 중구 가상로 1", 4.2, "NEWMARK_OFFICE_2026_12"),
    ("demo_op_hotel", "op_hotel", "서울특별시 중구 가상로 2", 5.1, "CBRE_HOTEL_2026_11"),
    ("demo_op_dc", "op_datacenter", "경기도 안양시 동안구 가상로 3", 6.0, "CBRE_DC_2026_05"),
    ("demo_op_logistics", "op_logistics", "경기도 이천시 마장면 가상로 5", 5.0, "SAVILLS_LOGI_2026_03"),
    ("demo_dev_logistics", "dev_logistics", "경기도 이천시 마장면 가상로 4", 5.0, "SAVILLS_LOGI_2026_03"),
])
def test_exit_cap_from_research(tmp_path, name, sector, addr, cap, sid):
    d = _copy(tmp_path, name, drop=["exit_cap_pct"])
    res = cli.run(d, addr, None, sector, collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    f = deal.get("estimates.exit_cap_pct")
    assert f.value == cap and f.source_id == sid and f.status == "review"
    assert deal.get("model_inputs.exit_cap_pct").value == cap
    assert res["model"]["missing"] == [] and res["check"]["pass"]


def test_exit_cap_left_blank_without_research_value(tmp_path):
    d = _copy(tmp_path, "demo_op_office", drop=["exit_cap_pct"])
    res = cli.run(d, "부산광역시 해운대구 가상로 1", None, "op_office", collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    assert deal.get("estimates.exit_cap_pct").is_blank
    assert "exit_cap_pct" in res["model"]["missing"]
