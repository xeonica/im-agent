"""시니어하우징 섹터, 법령 요율 비용(미술작품·광역교통시설부담금), 재개발 방식 전용 비용."""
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
from imagent.facts import Fact, Source  # noqa: E402
from imagent.model import pfv_dev, redev_modes  # noqa: E402

Q = lambda *a: None  # noqa: E731
ADDR = "서울특별시 중구 가상로 9"
# 시험용 임의 값(실제 사례 숫자 아님)
SENIOR = {"senior_units": 100, "unit_excl_py": 20, "deposit_ppy": 5000, "move_in_pct": 90, "comm_area_py": 200,
          "comm_price_ppy": 3000, "mgmt_fee_month": 100, "meal_fee_month": 50, "fee_growth_pct": 2,
          "labor_pct": 40, "food_cost_pct": 60, "other_opex_pct": 20, "exit_cap_pct": 5}


def _v(c):
    return c["value"] if isinstance(c, dict) else c.value


def _copy(tmp_path, name, set_=None, drop=(), tag=""):
    d = tmp_path / (name + tag)
    shutil.copytree(ROOT / "deals" / name, d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    a = yaml.safe_load((d / "assumptions.yaml").read_text(encoding="utf-8"))
    for k in drop:
        a["assumptions"][k] = None
    a["assumptions"].update(set_ or {})
    (d / "assumptions.yaml").write_text(yaml.safe_dump(a, allow_unicode=True), encoding="utf-8")
    return d


def test_senior_revenue_formula():
    """보증금은 부채: 준공 월 유입, 청산 때 매각가(향후 12개월 EBITDA ÷ Cap)에서 차감 — 수입(이익)에 안 들어감."""
    p = dict(SENIOR)
    rv = pfv_dev._senior_revenue(p, 40, 2, 20, 32, {})
    assert rv["deposit_rev"] == pytest.approx(100 * 20 * 0.5 * 0.9)      # 900억원
    assert rv["comm_rev"] == pytest.approx(60.0)
    hh = 90
    y2 = (hh * 100 * 1.02 / 1e4 * 0.6 + hh * 50 * 1.02 / 1e4 * 0.4 - hh * 150 * 1.02 / 1e4 * 0.2) * 12   # 운영 2년차(13~24번째 달)
    assert rv["ebitda_fwd"] == pytest.approx(y2)
    assert rv["sale_value"] == pytest.approx(y2 / 0.05)
    assert rv["revenue"] == pytest.approx(y2 / 0.05 + 60.0)                # 보증금 빠짐
    assert rv["inflow"][20] == pytest.approx(960.0)
    assert rv["inflow"][32] == pytest.approx(y2 / 0.05 - 900.0)
    assert sum(rv["op_income"]) == pytest.approx(12 * (hh * 100 / 1e4 * 0.6 + hh * 50 / 1e4 * 0.4 - hh * 150 / 1e4 * 0.2))


def test_senior_deposit_period_does_not_change_profit():
    """반환 기간(거주 기간)을 바꿔도 같은 이익이 나오던 문제: 이제 보증금 크기를 바꾸면 이익은 그대로, 매각 대금만 바뀜."""
    base = dict(SENIOR)
    a = pfv_dev._senior_revenue(dict(base), 40, 2, 20, 32, {})
    b = pfv_dev._senior_revenue(dict(base, deposit_ppy=10000), 40, 2, 20, 32, {})
    assert a["revenue"] == pytest.approx(b["revenue"])
    assert b["sale_net"] == pytest.approx(a["sale_net"] - 900.0)


def test_senior_sector_runs_with_ops_table(tmp_path):
    assert sectors.get("dev_senior_housing").status == "ready"
    d = _copy(tmp_path, "demo_dev_logistics", SENIOR, tag="senior")
    res = cli.run(d, ADDR, None, "dev_senior_housing", collect_data=False, log=Q)
    assert res["model"]["missing"] == [] and res["check"]["pass"]
    deal = Deal.load(d / "deal.json")
    t = deal.table("senior_ops")
    y1 = {r["item"]: r["y1"] for r in t["rows"]}
    hh = 100 * 0.9
    rev = hh * 150 * 12 / 1e4
    exp = hh * 100 * 12 / 1e4 * 0.4 + hh * 50 * 12 / 1e4 * 0.6 + rev * 0.2
    assert _v(y1["운영 매출 계"]) == pytest.approx(round(rev, 2))
    assert _v(y1["EBITDA"]) == pytest.approx(round(rev - exp, 2), abs=0.02)
    assert deal.get("revenue.deposit_rev").value == pytest.approx(900.0)
    sv = deal.get("revenue.sale_value").value
    assert deal.get("revenue.sale").value == pytest.approx(round(sv + 60.0, 2), abs=0.02)   # 보증금은 수입 아님
    assert any(r.get("path") == "revenue.sale_net" for r in deal.review)                     # 매각가 < 보증금 경고
    assert not any(str(r.get("reason", "")).startswith("시니어하우징: 입주 보증금은 입주자에게") for r in deal.review)


def test_senior_blank_without_exit_cap(tmp_path):
    s = {k: v for k, v in SENIOR.items() if k != "exit_cap_pct"}
    d = _copy(tmp_path, "demo_dev_logistics", s, drop=("exit_cap_pct",), tag="senior_nocap")
    res = cli.run(d, ADDR, None, "dev_senior_housing", collect_data=False, log=Q)
    assert "exit_cap_pct" in res["model"]["missing"]
    deal = Deal.load(d / "deal.json")
    assert deal.get("returns.levered_irr_pct").is_blank


def test_senior_ops_blank_without_fees(tmp_path):
    s = {k: v for k, v in SENIOR.items() if k not in ("mgmt_fee_month", "meal_fee_month")}
    d = _copy(tmp_path, "demo_dev_logistics", s, tag="senior2")
    cli.run(d, ADDR, None, "dev_senior_housing", collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    assert deal.table("senior_ops") is None
    assert any(r.get("path") == "tables.senior_ops" for r in deal.review)


def test_statutory_art_and_transit_levy(tmp_path):
    d = _copy(tmp_path, "seun641", drop=["art_cost", "levies"], tag="stat")
    cli.run(d, "서울특별시 중구 인현동2가 181-22", "세운641", "dev_residential", collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    art, lev = deal.get("estimates.art_cost"), deal.get("estimates.levies")
    assert art.value and art.value > 0 and "문화예술진흥법" in art.note
    assert lev.value and lev.value > 0 and "광역교통" in lev.note and "4%" in lev.note


def test_redev_only_costs_blank_then_used():
    d = Deal({"meta": {"deal_id": "t"}})
    d.add_source(Source(id="X", title="시험", method="document", as_of="2026-12"))
    d.add_source(Source(id="USER", title="시험 입력", method="human", as_of="2026-12"))
    d.set("planning.prior_asset_100m", Fact(value=1000.0, unit="억원", source_id="X", method="document", status="filled"))
    res = {"revenue": 5000.0, "land": 1200.0, "tdc": 4200.0, "profit": 800.0}
    out = redev_modes.biz_modes(d, {}, res, "model.t")
    assert out["ratio"] == pytest.approx((5000 - 3000) / 1000 * 100)
    rows = {r["item"]: r for r in d.table("biz_modes")["rows"]}
    assert _v(rows["조합운영비(억원)"]["redev"]) is None
    d.set("assumptions.union_ops_cost", Fact(value=50.0, unit="억원", source_id="USER", method="human", status="filled"))
    out = redev_modes.biz_modes(d, {}, res, "model.t")
    assert out["ratio"] == pytest.approx((5000 - 3050) / 1000 * 100)


def test_range_note_explains_model_outside(monkeypatch):
    from imagent.model import notice_kpi
    d = Deal({"meta": {"deal_id": "t", "sector": "dev_residential"}})
    monkeypatch.setattr(notice_kpi, "server_errors", lambda: {"measured": "t", "notices": {
        "A": {"spend": -50.0, "revenue": 10.0}, "B": {"spend": -20.0, "revenue": -10.0}}})
    monkeypatch.setattr(notice_kpi, "measure", lambda deal: {"spend": 500.0, "revenue": 1000.0})
    monkeypatch.setattr(d, "val", lambda path: 1.0)
    out = notice_kpi.attach_range(d)
    assert len(out["outside"]) == 1 and "범위 밑" in out["outside"][0]
    assert "범위 밑" in d.table("notice_kpi_range")["note"]


def test_senior_ebitda_blank_when_opex_blank(tmp_path):
    """12-31 점검 P1: 운영비 비율이 비면 0으로 두어 EBITDA 마진 100%로 보였음 → 운영비·EBITDA·마진 빈칸."""
    s = {k: v for k, v in SENIOR.items() if k not in ("labor_pct", "food_cost_pct", "other_opex_pct")}
    d = _copy(tmp_path, "demo_dev_logistics", s, tag="senior3")
    res = cli.run(d, ADDR, None, "dev_senior_housing", collect_data=False, log=Q)
    deal = Deal.load(d / "deal.json")
    y1 = {r["item"]: r["y1"] for r in deal.table("senior_ops")["rows"]}
    assert _v(y1["운영 매출 계"]) > 0
    for k in ("운영비 계", "EBITDA", "EBITDA 마진(%)"):
        assert _v(y1[k]) is None, k
    assert any("운영비 계·EBITDA·마진을 빈칸" in r["reason"] for r in deal.review)
    assert {"labor_pct", "food_cost_pct", "other_opex_pct"} <= set(res["model"]["missing"])   # 매각가를 못 내니 수지도 빈칸
    assert deal.get("returns.levered_irr_pct").is_blank


def test_vat_in_price_is_ten_over_110():
    from imagent.model import krtax
    assert krtax.vat_in_price(110.0, 1.0) == pytest.approx(10.0)        # 12-31 점검 P1: 11억원으로 빼던 것
    assert krtax.vat_in_price(110.0, 0.5) == pytest.approx(5.0)


def test_senior_sensitivity_drops_deposit_and_guide_lists_periods():
    """보증금은 부채라 이익에 영향이 없으므로 민감도 변수에서 빠지고, 섹터 안내에 기간·자본 입력이 적혀 있어야 한다."""
    import inspect
    from imagent.model import senior_dev
    from imagent import sectors
    src = inspect.getsource(senior_dev.sensitivity)
    assert "deposit_ppy" not in src and "mgmt_fee_month" in senior_dev.FEES
    prof = sectors.PROFILES["dev_senior_housing"]
    text = " ".join(str(x) for x in vars(prof).values())
    assert "공사기간" in text and "준공→청산" in text and "자기자본" in text


def test_nonhousing_dev_blank_periods_get_sourced_defaults():
    """주거 외 개발·시니어: 공사기간·준공→청산이 비면 공개 근거가 있는 시장 기본값(추정)으로 채운다."""
    from imagent.estimate.estimator import bench
    c = bench()["constants"]
    src = bench()["sources"]
    for k, v in (("nonres_construction_months", 36), ("presale_close_months", 2), ("senior_lease_up_months", 12)):
        assert c[k]["value"] == v and c[k]["source"] in src
    import inspect
    from imagent.estimate import estimator
    s = inspect.getsource(estimator.Estimator.schedule)
    assert "presale_close_months" in s and "senior_lease_up_months" in s
