"""예시 IM 전용 장: 업사이드(시장 대비 가치 영향), 호텔 운영 지표, 임차인 신용 신호. 합성 값."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent.deal import Deal  # noqa: E402
from imagent.facts import Fact, Source  # noqa: E402
from imagent.model import operating_hold as O, op_upside  # noqa: E402
from imagent.collect.orchestrator import _credit_signal  # noqa: E402
from imagent.slide_types import _apply_extras  # noqa: E402

from test_hold_model import OP  # noqa: E402


def _deal(tmp_path, **mk):
    d = Deal({"meta": {"deal_id": "t", "sector": "op_office"}}, path=tmp_path / "deal.json")
    d.add_source(Source(id="R", title="리서치", method="document"))
    for path, (v, u) in mk.items():
        d.set(path, Fact(value=v, unit=u, source_id="R", method="document"))
    return d


def test_upside_rent_occupancy_cap(tmp_path):
    res = O.compute(OP, solve=False)
    d = _deal(tmp_path, **{"market.lease_rent_median": (110000, "원/평/월"), "market.lease_vacancy_pct": (5.0, "%"),
                           "market.exit_cap_research_pct": (4.5, "%")})
    op_upside.upside(d, {"params": OP, "result": res, "kind": "lease"})
    rows = d.table("upside")["rows"]
    assert [r["item"] for r in rows] == ["임대료(평당 월)", "임대율", "매각 Cap rate"]
    rent_v = 10000 * 5000 * 12 * 0.9 / 1e8 / 0.05
    assert rows[0]["value"].value == pytest.approx(round(rent_v, 1))
    occ_v = 100000 * 5000 * 12 * 0.05 / 1e8 / 0.05
    assert rows[1]["value"].value == pytest.approx(round(occ_v, 1))
    cap_v = res["exit_value"] * 5 / 4.5 - res["exit_value"]
    assert rows[2]["value"].value == pytest.approx(round(cap_v, 1))
    assert d.val("returns.upside_value_total") == pytest.approx(round(rent_v + occ_v + cap_v, 1))
    assert d.val("returns.upside_item_count") == 3


def test_upside_skips_missing_or_mismatched_market(tmp_path):
    res = O.compute(OP, solve=False)
    d = _deal(tmp_path, **{"market.lease_rent_median": (11.0, "만원/평/월")})
    op_upside.upside(d, {"params": OP, "result": res, "kind": "lease"})
    assert d.table("upside")["rows"] == []
    assert d.val("returns.upside_value_total") is None


def test_negative_gap_not_counted(tmp_path):
    res = O.compute(OP, solve=False)
    d = _deal(tmp_path, **{"market.lease_rent_median": (90000, "원/평/월")})
    op_upside.upside(d, {"params": OP, "result": res, "kind": "lease"})
    assert d.table("upside")["rows"][0]["value"].value < 0
    assert d.val("returns.upside_value_total") == 0


def test_hotel_perf_and_kpis(tmp_path):
    from imagent.model import hotel_hold as H
    p = {**OP, "rooms": 300, "adr_won": 200000, "occupancy_pct": 75, "other_rev_pct": 30, "gop_margin_pct": 35,
         "mgmt_fee_pct": 3, "fixed_charges": 5}
    res = O.compute(p, H.revenue, None, None, False, solve=False)
    d = _deal(tmp_path, **{"market.hotel_occ_pct": (79.2, "%"), "market.hotel_adr_won": (261700, "원"),
                           "market.hotel_revpar_won": (207300, "원")})
    base = {"params": p, "result": res, "kind": "hotel_hold"}
    op_upside.hotel_perf(d, base)
    rows = d.table("hotel_perf")["rows"]
    assert len(rows) == p["hold_years"]
    assert rows[0]["revpar"].value == pytest.approx(round(200000 * 0.75))
    k = d.table("hotel_kpis")["rows"]
    assert k[0]["gap"].value == pytest.approx(round((75 / 79.2 - 1) * 100, 1))
    op_upside.upside(d, base)
    items = [r["item"] for r in d.table("upside")["rows"]]
    assert items == ["객실 점유율", "ADR"]


def test_credit_signal_rules():
    assert _credit_signal({"equity": 100, "liabilities": 150, "op_income": 10}) == "특이사항 없음"
    assert _credit_signal({"equity": 100, "liabilities": 250, "op_income": 10}).startswith("확인")
    assert _credit_signal({"equity": 100, "liabilities": 50, "op_income": -1}).startswith("주의")
    assert _credit_signal({"equity": -5, "liabilities": 50, "op_income": 1}).startswith("주의")


def test_extras_place_new_slides_after_strategy():
    import yaml
    for name in ("operating", "operating_hotel", "operating_dc"):
        data = yaml.safe_load((ROOT / "imagent" / "outlines" / f"{name}.yaml").read_text(encoding="utf-8"))
        ids = [s.get("id") for s in _apply_extras(data)["slides"]]
        i = ids.index("strategy")
        assert ids[i + 1] == "upside" and ids[i + 2] == "hotel_perf"
        assert "tenant_financials" in ids
