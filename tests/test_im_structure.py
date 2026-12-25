"""현업 IM 장 구성: Stacking Plan, Term Sheet 지표, 매각 Cap 민감도, 리스크 요인 표, 장 탭."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli  # noqa: E402
from imagent.deal import Deal  # noqa: E402
from imagent.facts import Fact, Source  # noqa: E402
from imagent.model import operating_hold as O, rent_roll as RR  # noqa: E402

Q = lambda *a: None  # noqa: E731


def _copy(tmp_path, name):
    d = tmp_path / name
    shutil.copytree(ROOT / "deals" / name, d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    return d


def _rr_deal(rows):
    deal = Deal({"meta": {"deal_id": "t"}})
    deal.add_source(Source(id="DOC_T", title="가상 렌트롤", method="document", as_of="2026-12-01"))
    cols = [{"key": k, "label": k} for k in rows[0]]
    deal.set_table("rent_roll", "가상", cols, rows, source_id="DOC_T")
    return deal


def test_stacking_sorted_by_floor_with_noc():
    deal = _rr_deal([
        {"floor": "B1", "tenant": "가", "area": 100, "excl_area": 50, "rent_ppy": 50000, "mgmt_ppy": 20000, "expiry": "2028-01"},
        {"floor": "12F", "tenant": "나", "area": 300, "excl_area": 150, "rent_ppy": 100000, "mgmt_ppy": 40000, "expiry": "2030-06"},
        {"floor": "3", "tenant": "가", "area": 100, "excl_area": None, "rent_ppy": 90000, "mgmt_ppy": 40000, "expiry": "2029-01"},
    ])
    rr = RR.read(deal)
    st = RR.stacking(rr)
    assert [r["floor"] for r in st] == ["12F", "3", "B1"]
    assert st[0]["noc"] == pytest.approx((100000 + 40000) * 300 / 150)
    assert st[1]["noc"] is None                       # 전용면적 없으면 빈칸
    assert sum(r["share_pct"] for r in st) == pytest.approx(100)
    mix = RR.tenant_mix(rr)
    assert mix[0] == {"tenant": "나", "area": 300, "share_pct": pytest.approx(60)}
    assert mix[1]["area"] == 200                      # 같은 임차인은 합산


def test_termsheet_metrics_by_hand():
    p = dict(purchase_price=1000, acq_cost_pct=5, nla_py=5000, rent_ppy=100000, mgmt_ppy=30000, deposit_ppy=1000000,
             occupancy_pct=90, rent_free_months=1, opex_ppy=30000, rent_growth_pct=3, opex_growth_pct=2, capex_pct=2,
             hold_years=5, exit_cap_pct=5, exit_cost_pct=1, ltv_pct=50, loan_rate_pct=5, loan_fee_pct=1,
             other_income=2, am_fee_pct=0.3, amort_years=None, io_years=None, target_irr_pct=None)
    r = O.compute(p)
    ds = [y["dscr"] for y in r["years"]]
    assert r["avg_dscr"] == pytest.approx(sum(ds) / len(ds))
    assert r["exit_ppy"] == pytest.approx(r["exit_value"] * 1e4 / 5000)
    assert (1 + r["price_cagr_pct"] / 100) ** 5 * 1000 == pytest.approx(r["exit_value"])


@pytest.mark.parametrize("name,sector,addr,occ", [
    ("demo_op_office", "op_office", "서울특별시 중구 가상로 1", "임대율"),
    ("demo_op_hotel", "op_hotel", "서울특별시 중구 가상로 2", "객실 점유율"),
])
def test_operating_im_sections(tmp_path, name, sector, addr, occ):
    d = _copy(tmp_path, name)
    res = cli.run(d, addr, None, sector, collect_data=False, log=Q)
    assert res["check"]["pass"]
    deal = Deal.load(d / "deal.json")
    g = deal.table("exit_grid")
    assert len(g["rows"]) == len(O.CAP_STEPS) and g["columns"][2]["label"].startswith(occ)
    mid = g["rows"][len(O.CAP_STEPS) // 2]["v0"]       # 매각 Cap·공실 변화 0 = 기본안
    assert mid.value == pytest.approx(round(deal.get("returns.levered_irr_pct").value, 2), abs=0.01)
    rm = deal.table("risk_matrix")
    assert [r["cat"] for r in rm["rows"]][:2] == ["거래 종결", "공실·임대료"]
    for r in rm["rows"]:                               # 위험·대응 문장에는 숫자를 쓰지 않는다
        assert not any(ch.isdigit() for ch in r["risk"] + r["plan"])
    text = " ".join(sh.text_frame.text for s in Presentation(d / "out" / "IM.pptx").slides
                    for sh in s.shapes if sh.has_text_frame)
    assert "투자 조건 요약(Term Sheet)" in text and "리스크 요인과 대응" in text and "민감도 II" in text
    if name == "demo_op_office":
        assert deal.table("stacking")["rows"] and "층별 임차 현황(Stacking Plan)" in text
        assert "운용 전략" in text
    else:                                               # 렌트롤 없는 호텔: Stacking 이 빠지고 운용 전략 장에는 운영 지표가 남음
        assert deal.table("stacking") is None and "Stacking Plan" not in text
        assert "호텔 운영 지표" in text and deal.table("hotel_perf")["rows"]


def test_development_risk_matrix(tmp_path):
    d = _copy(tmp_path, "demo_office_dev")
    res = cli.run(d, "서울특별시 성동구 가상로 5", None, "dev_office", collect_data=False, log=Q)
    assert res["check"]["pass"]
    deal = Deal.load(d / "deal.json")
    rows = deal.table("risk_matrix")["rows"]
    assert rows[0]["cat"] == "인허가" and not rows[0]["value"].is_blank
    assert rows[0]["metric"].endswith("(%)")


def test_operating_outlines_use_industry_chapters():
    for f in ("operating", "operating_hotel", "operating_dc"):
        o = yaml.safe_load((ROOT / "imagent" / "outlines" / f"{f}.yaml").read_text(encoding="utf-8"))
        assert o["chapters"] == ["투자 하이라이트", "투자 대상 부동산", "시장 분석", "운용 전략", "투자 구조·재원",
                                 "수익성 분석", "리스크 요인"]
        ids = [s["id"] for s in o["slides"]]
        assert ids.index("sources_uses") < ids.index("cashflow") and ids.index("comps") < ids.index("uses")
        chs = {s.get("chapter") for s in o["slides"]} - {None}
        assert chs <= set(o["chapters"]) | {"Appendix"}


def test_location_map_image_passes_check(tmp_path):
    """위치도가 실제로 들어가면 그림 경로를 글자로 대조해 '불일치'로 잡지 않는다(세운641에서 나던 1건)."""
    from PIL import Image
    from imagent.render.check import check
    from imagent.render.pptx_builder import build_pptx

    (tmp_path / "assets").mkdir()
    Image.new("RGB", (40, 30), "white").save(tmp_path / "assets" / "location_map.png")
    deal = Deal({"meta": {"deal_id": "t"}}, path=tmp_path / "deal.json")
    deal.add_source(Source(id="API_T", title="가상 지도", method="api"))
    deal.set("images.location_map", Fact(value="assets/location_map.png", source_id="API_T", method="api"))
    outline = {"chapters": ["입지"], "slides": [{"id": "location", "type": "image", "chapter": "입지", "title": "위치도",
                                                "image": {"kind": "위치도", "fact": "images.location_map"}}]}
    out = build_pptx(deal, outline, tmp_path / "IM.pptx")
    rep = check(out, deal=deal)
    assert rep["mismatch"] == [] and rep["lost"] == []
