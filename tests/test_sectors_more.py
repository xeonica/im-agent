"""빠진 섹터 보강: 호텔·리테일·임대주택 개발, 임차형 호텔·임대주택 실물."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli, sectors  # noqa: E402
from imagent.collect import orchestrator  # noqa: E402
from imagent.deal import Deal  # noqa: E402
from imagent.facts import Source  # noqa: E402

Q = lambda *a: None  # noqa: E731
NEW = ("dev_hotel", "dev_retail", "dev_rental_housing", "op_hotel_lease", "op_rental_housing")


def _copy(tmp_path, name, drop=(), tag=""):
    d = tmp_path / (name + tag)
    shutil.copytree(ROOT / "deals" / name, d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    if drop:
        a = yaml.safe_load((d / "assumptions.yaml").read_text(encoding="utf-8"))
        for k in drop:
            a["assumptions"][k] = None
        (d / "assumptions.yaml").write_text(yaml.safe_dump(a, allow_unicode=True), encoding="utf-8")
    return d


def test_new_profiles_ready():
    for pid in NEW:
        p = sectors.get(pid)
        assert p.status == "ready" and p.outline


@pytest.mark.parametrize("sector,base", [
    ("dev_hotel", "demo_dev_logistics"), ("dev_retail", "demo_dev_logistics"), ("dev_rental_housing", "demo_dev_logistics"),
    ("op_hotel_lease", "demo_op_office"), ("op_rental_housing", "demo_op_office"),
])
def test_new_sector_demo_runs_and_checks(tmp_path, sector, base):
    res = cli.run(_copy(tmp_path, base, tag=sector), "서울특별시 중구 가상로 9", None, sector, collect_data=False, log=Q)
    assert res["model"]["missing"] == [] and res["check"]["pass"]


@pytest.mark.parametrize("sector,base,cap", [
    ("dev_retail", "demo_dev_logistics", 5.5), ("op_retail", "demo_op_office", 5.5),
    ("dev_rental_housing", "demo_dev_logistics", 5.25), ("op_rental_housing", "demo_op_office", 5.25),
    ("dev_hotel", "demo_dev_logistics", 5.1), ("op_hotel_lease", "demo_op_office", 5.1),
])
def test_new_sector_exit_cap(tmp_path, sector, base, cap):
    d = _copy(tmp_path, base, drop=["exit_cap_pct"], tag=sector)
    cli.run(d, "서울특별시 중구 가상로 9", None, sector, collect_data=False, log=Q)
    f = Deal.load(d / "deal.json").get("estimates.exit_cap_pct")
    assert f.value == cap and f.status == "review"


def test_hotel_and_retail_cost_kind(tmp_path):
    for sector, typ in (("dev_hotel", "기숙사"), ("dev_retail", "근린생활시설"), ("dev_rental_housing", "아파트")):
        d = _copy(tmp_path, "demo_dev_logistics", drop=["construction_ppy"], tag=sector)
        cli.run(d, "서울특별시 중구 가상로 9", None, sector, collect_data=False, log=Q)
        deal = Deal.load(d / "deal.json")
        assert deal.meta["cost_estimate"]["type"] == typ
        assert deal.get("estimates.rent_ppy").is_blank      # 오피스 권역 임대료를 쓰지 않음


def test_rent_comps_medians():
    d = Deal({"meta": {"deal_id": "t"}})
    src = Source(id="API_RTMS_APT_RENT", title="아파트 전월세", method="api", as_of="2026-11")
    d.add_source(src)
    py = 84 / 3.3058
    items = [{"name": f"단지{i}", "date": f"2026-11-{i + 1:02d}", "area_m2": 84.0, "amount_10k": 10000 + i * 1000,
              "monthly_10k": 100 + i * 10, "src": src} for i in range(5)]
    items.append({"name": "전세", "date": "2026-11-20", "area_m2": 84.0, "amount_10k": 50000, "monthly_10k": 0, "src": src})
    orchestrator._rent_comps_to_deal(d, items)
    assert len(d.table("rent_comps")["rows"]) == 5             # 전세 제외
    assert d.get("market.res_rent_ppy_median").value == pytest.approx(120 * 1e4 / py, rel=1e-4)
    assert d.get("market.res_deposit_ppy_median").value == pytest.approx(12000 * 1e4 / py, rel=1e-4)
    d2 = Deal({"meta": {"deal_id": "t"}})
    d2.add_source(src)
    orchestrator._rent_comps_to_deal(d2, items[:2])
    assert d2.get("market.res_rent_ppy_median").is_blank


def test_rental_housing_acq_tax_left_blank(tmp_path):
    d = _copy(tmp_path, "demo_op_office", drop=["acq_cost_pct", "nla_py"], tag="rh")
    res = cli.run(d, "서울특별시 중구 가상로 9", None, "op_rental_housing", collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    assert deal.get("estimates.acq_cost_pct").is_blank
    assert {"acq_cost_pct", "nla_py"} <= set(res["model"]["missing"])


# ---- 세운641 고시 값(원문 대조한 공개 고시 등록부) ----
from imagent.collect import notice_registry  # noqa: E402

SEUN = "서울특별시 중구 인현동2가 181-22"


def test_registry_matches_only_exact_jibun():
    assert notice_registry.find(SEUN)["zone_name"] == "세운6-4-1구역"
    assert notice_registry.find("서울특별시 중구 인현동2가 181-23") is None
    assert notice_registry.find("서울특별시 강남구 삼성동 159-1") is None


def test_seun641_uses_notice_values(tmp_path):
    d = _copy(tmp_path, "seun641")
    land = {"sources": [{"id": "T_LAND", "title": "테스트 토지 시세", "method": "document"}],
            "facts": {"market.land_ppy_median": {"value": 30000, "unit": "만원/평", "source_id": "T_LAND"}}}
    (d / "documents.yaml").write_text(yaml.safe_dump(land, allow_unicode=True), encoding="utf-8")
    res = cli.run(d, SEUN, None, "dev_residential", collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    v = lambda p: deal.get(p).value  # noqa: E731
    assert v("model_inputs.site_area_m2") == 18423.7          # 구역면적 아닌 획지1
    assert v("model_inputs.far_pct") == 1086
    assert (v("model_inputs.units_small"), v("model_inputs.units_large")) == (714, 185)   # 임대 100세대 제외
    assert deal.get("model_inputs.units_small").source_id == "SEOUL_2026_531_SEUN641"
    assert deal.get("planning.notice_no").value.endswith("제2026-531호")
    assert len(deal.table("notice_units")["rows"]) == 4
    assert any(r.get("kind") == "토지비 확인(중요)" for r in deal.review)
    assert res["check"]["pass"]


def test_documents_override_registry(tmp_path):
    d = _copy(tmp_path, "seun641", tag="ov")
    doc = {"sources": [{"id": "T_DOC", "title": "테스트 문서", "method": "document"}],
           "facts": {"planning.lot_area_m2": {"value": 18000, "unit": "㎡", "source_id": "T_DOC"}}}
    (d / "documents.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
    cli.run(d, SEUN, None, "dev_residential", collect_data=False, log=Q)
    assert Deal.load(d / "deal.json").get("model_inputs.site_area_m2").value == 18000


def test_no_parcel_sum_warning_when_lot_area_known(tmp_path):
    d = _copy(tmp_path, "seun641", tag="w")
    cli.run(d, SEUN, None, "dev_residential", collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    assert not any(r.get("path") == "site.parcels_area_m2" for r in deal.review)


def test_rent_comps_exclude_semi_jeonse():
    """보증금이 월세 240개월치를 넘는 준전세는 월세·보증금 중앙값에서 빼고, 전체 중앙값은 참고로 남긴다."""
    assert orchestrator.rent_kind(1000, 100) == "월세"
    assert orchestrator.rent_kind(12000, 100) == "준월세"
    assert orchestrator.rent_kind(50000, 100) == "준전세"
    d = Deal({"meta": {"deal_id": "t"}})
    src = Source(id="API_RTMS_APT_RENT", title="아파트 전월세", method="api", as_of="2026-11")
    d.add_source(src)
    py = 84 / 3.3058
    items = [{"name": f"월세{i}", "date": f"2026-11-{i + 1:02d}", "area_m2": 84.0, "amount_10k": 5000,
              "monthly_10k": 200, "src": src} for i in range(5)]
    items += [{"name": f"준전세{i}", "date": f"2026-10-{i + 1:02d}", "area_m2": 84.0, "amount_10k": 60000,
               "monthly_10k": 50, "src": src} for i in range(4)]
    orchestrator._rent_comps_to_deal(d, items)
    mix = d.meta["rent_mix"]
    assert mix["counts"] == {"월세": 0, "준월세": 5, "준전세": 4}
    assert d.get("market.res_rent_count").value == 5
    assert d.get("market.res_rent_ppy_median").value == pytest.approx(200 * 1e4 / py, rel=1e-4)
    assert d.get("market.res_deposit_ppy_median").value == pytest.approx(5000 * 1e4 / py, rel=1e-4)
    assert mix["all"]["dep"] == pytest.approx(5000 * 1e4 / py, rel=1e-3)   # 9건 중앙값(5번째) — 따로 잡은 값
