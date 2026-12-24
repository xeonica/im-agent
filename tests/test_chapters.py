"""IM 장 추가분: 폭포 차트, 개발 IM(층별 규모·단계별 재원·취득세 시나리오·토지 매입 사례), 실물 매매 사례."""
import json
import shutil
from pathlib import Path

import pytest
from pptx import Presentation

from imagent import cli
from imagent.collect import orchestrator
from imagent.deal import Deal
from imagent.facts import Source

ROOT = Path(__file__).resolve().parents[1]


def _run(tmp_path, name, **kw):
    d = tmp_path / name
    shutil.copytree(ROOT / "deals" / name, d, ignore=shutil.ignore_patterns("out"))
    m = json.loads((d / "deal.json").read_text(encoding="utf-8"))["meta"]
    res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *a: None, **kw)
    return res, Deal.load(d / "deal.json")


@pytest.fixture(scope="module")
def office_dev(tmp_path_factory):
    return _run(tmp_path_factory.mktemp("od"), "demo_office_dev")


def _titles(pptx):
    out = []
    for s in Presentation(pptx).slides:
        out.append(" ".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame))
    return out


def test_dev_chapters_present_and_check_passes(office_dev):
    res, deal = office_dev
    assert res["check"]["pass"], res["check"]
    text = "\n".join(_titles(res["pptx"]))
    for t in ["층별 개발규모", "단계별 재원 조달·사용", "토지 취득세 시나리오", "총투자비 누적(폭포)"]:
        assert t in text


def test_phase_funding_balances(office_dev):
    _, deal = office_dev
    rows = deal.table("phase_funding")["rows"]
    use = sum(r["tot"].value for r in rows if r["item"].startswith("[사용]"))
    src = sum(r["tot"].value for r in rows if r["item"].startswith("[조달]"))
    assert use > 0 and abs(use - src) < 0.05
    for r in rows:      # 단계 합 = 합계
        assert abs(r["p0"].value + r["p1"].value + r["p2"].value - r["tot"].value) < 0.05


def test_acq_tax_scenarios_ordered(office_dev):
    _, deal = office_dev
    rows = deal.table("acq_tax_scenarios")["rows"]
    cur = rows[0]
    assert cur["profit"].value == pytest.approx(deal.val("returns.profit"), abs=0.01)
    heavy = next(r for r in rows if r["rate"].value == 9.4)
    assert heavy["tax"].value > cur["tax"].value and heavy["profit"].value < cur["profit"].value


def test_floor_program_sums(office_dev):
    _, deal = office_dev
    rows = deal.table("floor_program")["rows"]
    assert rows[0]["gfa"].value + rows[1]["gfa"].value == pytest.approx(rows[2]["gfa"].value, abs=0.1)


def test_waterfall_chart_has_hidden_base(office_dev):
    res, _ = office_dev
    found = False
    for s in Presentation(res["pptx"]).slides:
        for sh in s.shapes:
            if sh.has_chart and [p.name for p in sh.chart.plots[0].series][:1] == ["_base"]:
                found = True
    assert found


def _src():
    return Source(id="RTMS_X", title="t", method="api", as_of="2026-12")


def test_land_comps_filters_share_and_small(tmp_path):
    deal = Deal()
    s = _src()
    deal.add_source(s)
    items = [
        {"date": "2026-11-02", "area_m2": 300.0, "amount_10k": 300000, "jimok": "대", "land_use": "일반상업", "share": "", "src": s},
        {"date": "2026-11-03", "area_m2": 300.0, "amount_10k": 100000, "jimok": "대", "land_use": "일반상업", "share": "지분", "src": s},
        {"date": "2026-11-04", "area_m2": 10.0, "amount_10k": 5000, "jimok": "대", "land_use": "일반상업", "share": "", "src": s},
    ]
    orchestrator._land_comps_to_deal(deal, items)
    rows = deal.table("land_comps")["rows"]
    assert len(rows) == 1
    assert rows[0]["ppy"].value == pytest.approx(300000 / (300 / 3.305785), abs=1)


def test_sale_comps_keep_whole_building_only(tmp_path):
    deal = Deal()
    s = _src()
    deal.add_source(s)
    items = [
        {"date": "2026-10-01", "area_m2": 5000.0, "amount_10k": 5000000, "btype": "일반", "use": "업무", "src": s},
        {"date": "2026-10-02", "area_m2": 50.0, "amount_10k": 50000, "btype": "집합", "use": "업무", "src": s},
        {"date": "2026-10-03", "area_m2": 500.0, "amount_10k": 300000, "btype": "일반", "use": "근생", "src": s},
    ]
    orchestrator._sale_comps_to_deal(deal, items)
    rows = deal.table("sale_comps")["rows"]
    assert len(rows) == 1 and rows[0]["amount"].value == 500.0


def test_pref_waterfall_split():
    from imagent.model import dev_chapters as dc
    e_in = [100.0] + [0.0] * 35
    dist = [0.0] * 35 + [160.0]
    t = dc.waterfall_split(e_in, dist, 0.5, 0.07, 0.0)
    assert abs(t["pref"][0] - 7.0) < 1e-6 and t["unpaid_pref"] < 1e-9
    assert abs(t["pref_cap"] - 50) < 1e-9 and abs(t["com_cap"] - 50) < 1e-9
    assert abs(sum(t[k] for k in ("pref_ret", "pref_cap", "com_cap", "res_pref", "res_com")) - 160) < 1e-9
    assert t["com"][0] > t["pref"][0]
    low = dc.waterfall_split(e_in, [0.0] * 35 + [60.0], 0.5, 0.07, 0.0)     # 손실: 우선주가 먼저 받음
    assert low["com_cap"] < 1e-9 and low["unpaid_pref"] == 0 or low["pref_cap"] <= 50
