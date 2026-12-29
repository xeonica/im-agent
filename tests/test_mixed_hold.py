"""복합건물(op_mixed): 층별 용도로 면적 나누기, 용도별 NOI ÷ Cap 합 = 매입가·매각가, 엑셀 수식 = 엔진."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli  # noqa: E402
from imagent.collect import floors  # noqa: E402
from imagent.deal import Deal  # noqa: E402
from imagent.facts import Fact  # noqa: E402
from imagent.model import mixed_hold as MH  # noqa: E402
from imagent.model import operating_hold as O  # noqa: E402

Q = lambda *a: None  # noqa: E731
ADDR = "서울특별시 강남구 삼성동 159-1"
SOFFICE = shutil.which("soffice")

BASEP = dict(purchase_price=1000, acq_cost_pct=5, rent_free_months=1, rent_growth_pct=3, opex_growth_pct=2, capex_pct=2,
             hold_years=5, exit_cost_pct=1, ltv_pct=50, loan_rate_pct=5, loan_fee_pct=1, other_income=None,
             am_fee_pct=None, amort_years=None, io_years=None, target_irr_pct=None)
SEGP = {"office": dict(area_py=4000, rent_ppy=100000, mgmt_ppy=30000, deposit_ppy=1000000, occupancy_pct=95,
                       opex_ppy=30000, exit_cap_pct=4.2),
        "retail": dict(area_py=1000, rent_ppy=150000, mgmt_ppy=20000, deposit_ppy=1500000, occupancy_pct=85,
                       opex_ppy=25000, exit_cap_pct=5.5)}


def _params(segp=SEGP):
    p = dict(BASEP)
    for k, v in segp.items():
        for f, x in v.items():
            p[MH.seg_name(k, f)] = x
    m = MH.mix(p, list(segp))
    p.update(m["agg"])
    p["cap_mix"] = m["cap_mix"]
    p["segments"] = [{k: r[k] for k in ("key", "label", *MH.FIELDS, *MH.OPT_FIELDS)} for r in m["rows"]]
    return p, m


def _seg_noi(segp, y, p):
    """용도별로 따로 계산한 y년차 NOI 와 가치(엔진과 무관한 직접 계산)."""
    gr, go = O.rent_factor(p, y), (1 + p["opex_growth_pct"] / 100) ** (y - 1)
    noi = val = 0.0
    for v in segp.values():
        a, o = v["area_py"], v["occupancy_pct"] / 100
        n = (a * o * v["rent_ppy"] * 12 / 1e8 * (1 - p["rent_free_months"] / 12) * gr
             + a * (o * v["mgmt_ppy"] - v["opex_ppy"]) * 12 / 1e8 * go)
        noi += n
        val += n / (v["exit_cap_pct"] / 100)
    return noi, val


def test_classify_floor_uses():
    assert floors.classify("업무시설", "사무소") == "office"
    assert floors.classify("제1종근린생활시설", "소매점") == "retail"
    assert floors.classify("제2종근린생활시설", "일반음식점") == "retail"
    assert floors.classify("업무시설", "오피스텔") == "residential"
    assert floors.classify("공동주택", "아파트") == "residential"
    assert floors.classify("숙박시설", "관광호텔") == "hotel"
    assert floors.classify("업무시설", "주차장") == "common"
    assert floors.classify("자동차관련시설", "주차장") == "common"
    assert floors.classify("업무시설", "기계실,전기실") == "common"
    assert floors.classify("교육연구시설", "학원") == "other"
    assert floors.classify("", "사무실") == "office"          # 주용도 빈 층은 기타용도 글로
    assert floors.classify("기타", "근린생활시설(소매점)") == "retail"
    assert floors.classify("", "전시장") == "other"
    # 주용도 칸에 세부 용도, 기타용도 칸에 대분류가 적힌 대장(서린동 33 등)
    assert floors.classify("사무소", "업무시설") == "office"
    assert floors.classify("일반음식점", "제2종근린생활시설(일반음식점)") == "retail"
    assert floors.classify("기계실", "업무시설") == "common"
    assert floors.classify("일반음식점", "일반음식점") == "retail"


def test_split_allocates_common_area():
    rows = [{"kind_cd": "10", "floor_no": 2, "use": "자동차관련시설", "etc_use": "주차장", "area": 1000.0},
            {"kind_cd": "10", "floor_no": 1, "use": "업무시설", "etc_use": "기계실", "area": 500.0},
            {"kind_cd": "20", "floor_no": 1, "use": "제1종근린생활시설", "etc_use": "소매점", "area": 600.0},
            {"kind_cd": "20", "floor_no": 2, "use": "제2종근린생활시설", "etc_use": "일반음식점", "area": 400.0},
            {"kind_cd": "20", "floor_no": 3, "use": "업무시설", "etc_use": "사무소", "area": 2000.0},
            {"kind_cd": "20", "floor_no": 4, "use": "업무시설", "etc_use": "사무소", "area": 2000.0}]
    s = floors.split(rows)
    seg = {x["key"]: x for x in s["segments"]}
    assert set(seg) == {"office", "retail"}
    assert seg["office"]["own_m2"] == 4000 and seg["retail"]["own_m2"] == 1000
    assert seg["office"]["m2"] == pytest.approx(4000 + 1500 * 0.8) and seg["retail"]["m2"] == pytest.approx(1000 + 1500 * 0.2)
    assert sum(x["m2"] for x in s["segments"]) == pytest.approx(s["total_m2"]) == 6500
    assert seg["office"]["floors"] == "3~4F" and seg["retail"]["floors"] == "1~2F" and s["common_floors"] == "B2~B1"


def test_engine_equals_sum_of_parts():
    p, m = _params()
    r = O.compute(p)
    assert all(abs(v) < 1e-6 for v in r["checks"].values())
    for y in range(1, 8):
        noi, _ = _seg_noi(SEGP, y, p)
        assert r["years_all"][y - 1]["noi"] == pytest.approx(noi, rel=1e-12)
    # 매각가 = 매각 다음 해 용도별 NOI ÷ 용도별 Cap 의 합
    _, val = _seg_noi(SEGP, p["hold_years"] + 1, p)
    assert r["exit_value"] == pytest.approx(val, rel=1e-12)
    # 보증금 = 용도별 보증금 합
    dep = sum(v["area_py"] * v["occupancy_pct"] / 100 * v["deposit_ppy"] / 1e8 for v in SEGP.values())
    assert r["deposits"] == pytest.approx(dep, rel=1e-12)
    # 1년차 가치(용도별 합) = 직접환원 가치
    _, v1 = _seg_noi(SEGP, 1, p)
    assert MH.value_of(m, 0.0) == pytest.approx(v1, rel=1e-12)
    # 민감도: 매각 Cap +0.25%p 는 가중 Cap 을 평행 이동
    up = O.compute({**p, "exit_cap_pct": p["exit_cap_pct"] + 0.25}, solve=False)
    fwd = r["years_all"][p["hold_years"]]
    assert up["exit_value"] == pytest.approx(fwd["noi_exit"] / ((fwd["cap_pct"] + 0.25) / 100), rel=1e-12)


def test_single_segment_equals_single_use_model():
    one = {"office": SEGP["office"]}
    p, _ = _params(one)
    single = {k: v for k, v in p.items() if k not in ("cap_mix", "segments") and not k.startswith("seg_")}
    a, b = O.compute(p), O.compute(single)
    for k in ("exit_value", "levered_irr_pct", "unlevered_irr_pct", "noi_y1", "equity"):
        assert a[k] == pytest.approx(b[k], rel=1e-12)


def _mixed_deal(tmp_path, extra=None, yaml=None):
    d = tmp_path / "deal"
    d.mkdir()
    if yaml:
        (d / "assumptions.yaml").write_text(yaml, encoding="utf-8")
    deal = Deal({"meta": {"deal_id": "t"}}, path=d / "deal.json")
    deal.meta["floor_uses"] = {"segments": ["office", "retail"]}
    deal.set("building.seg_office_area_py", Fact.model(4000.0, "평", [], "테스트"))
    deal.set("building.seg_retail_area_py", Fact.model(1000.0, "평", [], "테스트"))
    if extra:
        extra(deal)
    deal.save(d / "deal.json")
    res = cli.run(d, ADDR, "t", "op_mixed", collect_data=False, log=Q)
    return res, Deal.load(d / "deal.json")


def test_op_mixed_retail_blank_without_source(tmp_path):
    res, deal = _mixed_deal(tmp_path)
    e = lambda k: deal.get(f"estimates.{k}")  # noqa: E731
    assert e("seg_office_rent_ppy").value and e("seg_office_exit_cap_pct").value == 4.2
    assert e("seg_retail_exit_cap_pct").value == 5.5
    assert e("seg_retail_rent_ppy").is_blank and "seg_retail_rent_ppy" in res["model"]["missing"]
    assert "purchase_price" in deal.meta["estimates"]["blank"]


def test_op_mixed_with_retail_inputs_prices_by_parts(tmp_path):
    y = ("assumptions:\n  seg_retail_rent_ppy: 150000\n  seg_retail_mgmt_ppy: 20000\n"
         "  seg_retail_deposit_ppy: 1500000\n  seg_retail_occupancy_pct: 85\n")
    res, deal = _mixed_deal(tmp_path, yaml=y)
    assert res["model"]["missing"] == [] and res["check"]["pass"]
    sp = MH.spec(deal)
    p = {n: deal.val(f"model_inputs.{n}") for n in sp if n.startswith("seg_")}
    p["rent_free_months"] = deal.val("estimates.rent_free_months") or 0.0      # 건물 전체 렌트프리(용도별 빈칸의 기본값)
    m = MH.mix(p, ["office", "retail"])
    # 렌트프리는 오피스 면적에만(CBRE 연 0.7개월), 근생은 0
    assert deal.val("model_inputs.seg_office_rent_free_months") == 0.7
    assert deal.get("model_inputs.seg_retail_rent_free_months").is_blank
    assert [r["rent_free_months"] for r in m["rows"]] == [0.7, 0.0]
    hold = (deal.val("model_inputs.holding_tax") or 0.0) + (deal.val("model_inputs.insurance") or 0.0)
    assert deal.val("estimates.purchase_price") == round(MH.value_of(m, hold), 0)
    assert deal.val("model_inputs.nla_py") == 5000.0
    assert deal.val("model_inputs.exit_cap_pct") == pytest.approx(m["cap_mix"]["base"], abs=0.006)
    t = deal.table("mixed_value")
    assert [r["use"] for r in t["rows"]][:2] == ["오피스", "근생·판매"]
    assert deal.val("returns.sotp_value") == pytest.approx(MH.value_of(m, hold), abs=0.06)


@pytest.mark.skipif(not SOFFICE, reason="LibreOffice 없음")
def test_mixed_excel_formulas_match_engine(tmp_path):
    from openpyxl import Workbook
    from tests.test_hold_model import _recalc
    from imagent.render.xlsx_hold import add_hold_model
    p, _ = _params()
    res = O.compute(p)
    wb = Workbook()
    wb.remove(wb.active)
    add_hold_model(wb, p, res, "복합 합성", as_of="2026-12")
    out = _recalc(tmp_path, wb)
    ws = out["Results"]
    n = 0
    for r in range(4, ws.max_row + 1):
        v, e = ws.cell(r, 2).value, ws.cell(r, 4).value
        if isinstance(e, (int, float)):
            assert isinstance(v, (int, float)), (ws.cell(r, 1).value, v)
            assert v == pytest.approx(e, rel=1e-6, abs=1e-6), ws.cell(r, 1).value
            n += 1
    assert n >= 24
    wa = out["A&R"]
    for r in range(4, 12):
        assert wa.cell(r, 4).value == pytest.approx(wa.cell(r, 6).value, abs=1e-6)
    sg = out["Segments"]
    assert sg is not None


def test_segment_rent_free_only_office():
    """용도별 렌트프리: 엔진 렌트프리(가중값)로 계산한 임대료 = 용도별 렌트프리로 따로 계산한 임대료 합."""
    p, _ = _params()
    p[MH.seg_name("office", "rent_free_months")] = 0.7
    p["rent_free_months"] = 0.0
    m = MH.mix(p, ["office", "retail"])
    p.update(m["agg"])
    want = sum(v["area_py"] * v["occupancy_pct"] / 100 * v["rent_ppy"] * 12 / 1e8 * (1 - (0.7 if k == "office" else 0) / 12)
               for k, v in SEGP.items())
    assert sum(r["A"] for r in m["rows"]) == pytest.approx(want, rel=1e-12)
    rev = O.lease_revenue(p, 1)
    assert rev["rent"] == pytest.approx(want, rel=1e-12)
    assert 0 < p["rent_free_months"] < 0.7


def test_op_mixed_retail_from_reb(tmp_path):
    """근생 임대료·공실률이 한국부동산원 임대동향으로 들어오면 매입가까지 계산(보증금·관리비·운영비는 0과 근거)."""
    from imagent.facts import Source

    def extra(deal):
        for sid in ("API_REB_T2", "API_REB_T3"):
            deal.add_source(Source(id=sid, title="한국부동산원 R-ONE 시험", publisher="한국부동산원", method="api"))
        deal.meta["reb_retail"] = {
            "rent": {"value": 52.3, "unit": "천원/㎡", "region": "서울>도심>종로", "level": "상권", "period": "2025년 3분기",
                     "as_of": "2025-09", "sid": "API_REB_T2", "table": "중대형상가 임대료", "item": "", "ppy": 172893.0},
            "vac": {"value": 9.8, "unit": "%", "region": "서울>도심>종로", "level": "상권", "period": "2025년 3분기",
                    "as_of": "2025-09", "sid": "API_REB_T3", "table": "중대형상가 공실률", "item": ""}}
    res, deal = _mixed_deal(tmp_path, extra=extra)
    e = lambda k: deal.get(f"estimates.{k}")  # noqa: E731
    assert e("seg_retail_rent_ppy").value == 172893.0 and e("seg_retail_rent_ppy").source_id == "API_REB_T2"
    assert e("seg_retail_occupancy_pct").value == 90.2
    assert e("seg_retail_deposit_ppy").value == 0.0 and e("seg_retail_mgmt_ppy").value == 0.0
    assert e("seg_retail_opex_ppy").value == 0.0
    assert res["model"]["missing"] == [] and res["check"]["pass"]
    assert deal.val("estimates.purchase_price")


def test_op_mixed_retail_rent_by_floor_utility(tmp_path):
    """1층 기준 부동산원 임대료 × 근생 층별 면적 가중 효용비율(1층 = 100)."""
    from imagent.facts import Source

    def extra(deal):
        for sid in ("API_REB_T2", "API_REB_T3", "API_REB_F"):
            deal.add_source(Source(id=sid, title="한국부동산원 R-ONE 시험", publisher="한국부동산원", method="api"))
        deal.meta["floor_uses"]["floor_m2"] = {"retail": {"B1": 1000.0, "1F": 1000.0, "2F": 2000.0}}
        deal.meta["reb_retail"] = {
            "rent": {"value": 52.3, "unit": "천원/㎡", "region": "서울>도심>종로", "level": "상권", "period": "2025년 3분기",
                     "as_of": "2025-09", "sid": "API_REB_T2", "table": "중대형상가 임대료", "item": "", "ppy": 172893.0},
            "flr": {"ratios": [{"kind": "B", "lo": 1, "hi": 99, "pct": 40.0}, {"kind": "F", "lo": 1, "hi": 1, "pct": 100.0},
                               {"kind": "F", "lo": 2, "hi": 2, "pct": 60.0}],
                    "region": "서울>도심>종로", "level": "상권", "period": "2025년 3분기", "as_of": "2025-09",
                    "sid": "API_REB_F", "table": "층별 효용비율", "ts": "2026-12-29"}}
    res, deal = _mixed_deal(tmp_path, extra=extra)
    f = deal.get("estimates.seg_retail_rent_ppy")
    assert f.value == round(172893.0 * 65.0 / 100, 0) and "65.0%" in f.note
    assert any("층별 보정 65.0%" in r["reason"] for r in deal.review)
    assert res["check"]["pass"]
