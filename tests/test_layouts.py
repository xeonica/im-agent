"""참고 템플릿 레이아웃 부품: ▌소제목, 지표 칸, 요약 띠(핵심 불릿 최상단), 자본 구조 막대, 간트, 합계 행 강조.
그리고 장 문구 개조식(문장 끝 '~니다·~다.' 금지) 검사."""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

import yaml
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli  # noqa: E402

SENTENCE_END = re.compile(r"(니다|습니다|[한된있없이였했]다)\.?\s*$")


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)


def test_outline_text_is_noun_style():
    """본문 장의 headline·footnote·불릿·카드 문구는 개조식(명사형 끝). 면책·법적 고지 장은 예외."""
    bad = []
    for f in sorted((ROOT / "imagent" / "outlines").glob("*.yaml")):
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        slides = data.get("slides") if isinstance(data, dict) else data
        for sp in slides or []:
            if not isinstance(sp, dict) or sp.get("type") in ("disclaimer", "cover", "contact"):
                continue
            for k in ("headline", "footnote", "rows", "bullets", "kv", "points"):
                for txt in _strings(sp.get(k)):
                    for part in re.split(r"(?<=[.!?])\s+", txt):
                        if SENTENCE_END.search(part):
                            bad.append(f"{f.name}:{sp.get('id')}: {part[-30:]}")
    assert not bad, bad


def _shapes_text(slide):
    return [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame]


def _find(prs, title):
    for s in prs.slides:
        if title in _shapes_text(s):
            return s
    raise AssertionError(title)


def test_template_layout_parts(tmp_path):
    d = tmp_path / "demo_office_dev"
    shutil.copytree(ROOT / "deals" / "demo_office_dev", d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    m = json.loads((ROOT / "deals" / "demo_office_dev" / "deal.json").read_text(encoding="utf-8"))["meta"]
    res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *_: None, design="classic")
    assert res["check"]["pass"], res["check"]["unexplained"][:3]
    prs = Presentation(str(d / "out" / "IM.pptx"))
    # 일정: 간트 단계 이름 + 비고 불릿이 요약 띠로 올라감(본문 영역 맨 위)
    sch = _find(prs, "사업 추진 일정")
    txt = _shapes_text(sch)
    assert "단계별 기간(간트)" in txt and "공사" in txt and "토지 취득 → 착공" in txt
    strip = [sh for sh in sch.shapes if sh.has_text_frame and sh.text_frame.text == "비고"]
    assert strip and strip[0].top < 2000000
    # 자금 조달: 자본 구조 막대 — 금액은 Fact 경로로 기록(숫자 대조 통과)
    fund = [s for s in prs.slides if "사업비·조달 구성(본PF 이후)" in _shapes_text(s)]
    assert fund
    assert any(t.startswith("본PF Tr.A") and "억원" in t for t in _shapes_text(fund[0]))
    assert any(t.startswith("총액") and "억원" in t for t in _shapes_text(fund[0]))
    # ▌소제목: 진회색 세로 막대(폭 45720)가 있음
    assert any(sh.width == 45720 for sh in fund[0].shapes)
    # 합계 행은 강조 바탕(FFF1CC)·굵게
    hits = [r for s in prs.slides for sh in s.shapes if getattr(sh, "has_table", False) and sh.has_table
            for r in sh.table.rows if r.cells[0].text == "합계"]
    assert hits and all("FFF1CC" in r.cells[1]._tc.xml and 'b="1"' in r.cells[1]._tc.xml for r in hits)


def test_operating_twin_and_combo_chart(tmp_path):
    """실물: 자금 조달 장에 용도·재원 쌍 막대(총액 두 쪽), 보유기간 비교 장에 막대+꺾은선(보조축) 혼합 차트."""
    d = tmp_path / "demo_op_office"
    shutil.copytree(ROOT / "deals" / "demo_op_office", d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    m = json.loads((ROOT / "deals" / "demo_op_office" / "deal.json").read_text(encoding="utf-8"))["meta"]
    res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *_: None)
    assert res["check"]["pass"]
    prs = Presentation(str(d / "out" / "IM.pptx"))
    fund = _find(prs, "용도·재원 구성")
    txt = _shapes_text(fund)
    assert sum(1 for t in txt if t.startswith("총액")) == 2
    assert any(t.startswith("매입가") and "억원" in t for t in txt)
    hold = _find(prs, "보유기간별 매각 비교")
    charts = [sh.chart for sh in hold.shapes if sh.has_chart]
    xml = charts[0]._chartSpace.xml
    assert "<c:lineChart>" in xml and xml.count("<c:valAx>") == 2 and 'val="max"' in xml


def test_meters_block_bars(tmp_path):
    """지표 막대(p14): 만기 구조 장 오른쪽에 값·이름·막대, 막대 길이 = 값/기준."""
    d = tmp_path / "demo_op_office"
    shutil.copytree(ROOT / "deals" / "demo_op_office", d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    m = json.loads((ROOT / "deals" / "demo_op_office" / "deal.json").read_text(encoding="utf-8"))["meta"]
    res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *_: None, design="classic")
    assert res["check"]["pass"]
    prs = Presentation(str(d / "out" / "IM.pptx"))
    sl = _find(prs, "만기 집중도")
    txt = _shapes_text(sl)
    assert "한 해 최대 만기 비중" in txt and "최대 임차인 비중" in txt
    tracks = [sh for sh in sl.shapes if sh.height == 45720]
    widths = sorted({sh.width for sh in tracks})
    assert len(widths) >= 2 and widths[0] < widths[-1]       # 채운 막대가 바탕 막대보다 짧다


def test_round4_section_labels_arrows_barh(tmp_path):
    """템플릿 부품 4차: 층별 단면(p6), 진회색 라벨 행(p29), 가로 누적 막대(p23), 도넛+화살표 카드(p32)."""
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.oxml.ns import qn
    d = tmp_path / "demo_office_dev"
    shutil.copytree(ROOT / "deals" / "demo_office_dev", d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    a = d / "assumptions.yaml"
    a.write_text(a.read_text(encoding="utf-8").replace("  site_area_m2: 10000", "  site_area_m2: 10000\n  floors_above: 24\n  floors_below: 6", 1),
                 encoding="utf-8")
    m = json.loads((ROOT / "deals" / "demo_office_dev" / "deal.json").read_text(encoding="utf-8"))["meta"]
    res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=lambda *_: None)
    assert res["check"]["pass"]
    prs = Presentation(str(d / "out" / "IM.pptx"))
    # 단면: 지상 24층 + 지하 6층 = 층 막대 30개, GL 표시, 오른쪽 라벨
    txt = " ".join(_shapes_text(_find(prs, "개략 단면")))
    assert "GL" in txt and "지상 24층" in txt and "지하 6층" in txt
    # 라벨 행: 브릿지·본PF·청산 이름 상자
    fund = _shapes_text(_find(prs, "대출 조건(가정)"))
    assert all(k in fund for k in ("브릿지", "본PF", "청산"))
    # 가로 누적 막대: 행 = 단계(3), 계열 = 조달원, 0 조각은 빈칸
    ph = _find(prs, "단계별 조달 구성(억원)")
    chs = [sh.chart for sh in ph.shapes if sh.has_chart]
    assert chs and chs[0].chart_type == XL_CHART_TYPE.BAR_STACKED
    c = chs[0]
    assert len(list(c.plots[0].categories)) == 3 and len(c.plots[0].series) == 6
    assert all("[조달]" not in se.name for se in c.plots[0].series)
    assert c._chartSpace.find(".//" + qn("c:valAx")).find(qn("c:crosses")).get("val") == "max"
    # 도넛 + 화살표 카드: 비중 % 표시, 가운데 합계, 위 화살표 6개
    sr = _find(prs, "수익 지표")
    donut = [sh.chart for sh in sr.shapes if sh.has_chart][0]
    assert donut.chart_type == XL_CHART_TYPE.DOUGHNUT
    assert donut.plots[0].series[0].data_labels.show_percentage
    from pptx.enum.shapes import MSO_SHAPE
    def _is_up(sh):
        try:
            return sh.auto_shape_type == MSO_SHAPE.UP_ARROW
        except Exception:  # noqa: BLE001 — 자동 도형이 아닌 것
            return False
    assert len([sh for sh in sr.shapes if _is_up(sh)]) == 6
    t = " ".join(_shapes_text(sr))
    assert "자기자본 IRR" in t and "5,722.01억원" in t
