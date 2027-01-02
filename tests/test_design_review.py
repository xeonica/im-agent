"""디자인 검수에서 찾은 문제의 재발 방지: 칸 글 잘림, 숫자 열 맞춤, 우연히 굵어진 열, 0 아래로 내려가는 폭포 차트."""
from pptx import Presentation
from pptx.oxml.ns import qn

from imagent.deal import Deal
from imagent.facts import Fact, Source
from imagent.render import layout_deck as ld
from imagent.render import tpl_fill as tf
from imagent.render.check import check
from imagent.render.pptx_builder import build_pptx


def _table(no, value):
    prs = Presentation(str(ld.layout_path()))
    gf = tf._tables(prs.slides[no - 1])[0]
    tf.fill_table(gf, value, [], "t")
    return gf


def _align(tc):
    ppr = tc._tc.find(".//" + qn("a:pPr"))
    return ppr.get("algn") if ppr is not None else None


def test_number_columns_centered_long_text_left():
    long_ = "인허가 지연 시 브릿지 금융비가 늘어나므로 착공 조건을 먼저 확인"
    tbl = _table(ld.TABLE, {"header": ["항목", "금액(억원)", "비중(%)", "설명"],
                            "rows": [["토지비", "1,500.00", "26.2", long_], ["취득세", "69.00", "−1.2", "짧은 글"]]}).table
    for r in (1, 2):
        assert _align(tbl.cell(r, 1)) == "ctr" and _align(tbl.cell(r, 2)) == "ctr"
        assert _align(tbl.cell(r, 3)) == "l"


def test_accent_column_not_bold_by_accident():
    tbl = _table(ld.CHART, {"header": ["연차", "수입", "사업비", "금융비", "순현금"],
                            "rows": [["1년차", "0.0", "−1,829.7", "−269.5", "−2,099.2"]]}).table
    faces = [{el.get("typeface") for el in tbl.cell(1, j)._tc.iter(qn("a:latin"), qn("a:ea"))} for j in range(1, 5)]
    assert all("KoPubWorldDotum Bold" not in f for f in faces)


def test_two_line_cell_gets_full_font_height():
    """KoPubWorld돋움체 줄 높이는 글자 크기의 1.54배. 두 줄 칸의 행이 이보다 낮으면 둘째 줄이 잘린다."""
    gf = _table(ld.CHART, {"header": ["구분", "기준"], "rows": [["입지", "역 300m 이내 1점 · 500m 2점 · 800m 3점 · " * 3]]})
    tf._sync_heights(gf.table, shrink=False)
    row = gf.table.rows[1]
    pt = row.cells[1].text_frame.paragraphs[0].runs[0].font.size
    assert row.height + 1 >= 2 * 1.54 * pt


def _bridge(tmp_path, amounts, total):
    d = Deal(path=tmp_path / "deal.json")
    d.add_source(Source(id="DOC", title="t", method="document"))
    d.set_table("br", "분해", [{"key": "item", "label": "항목"}, {"key": "amount", "label": "기여", "fmt": ",.1f"}],
                [{"item": f"항목{'가나다라'[i]}", "amount": Fact(v, "%p", "DOC", None, "document")}
                 for i, v in enumerate(amounts)], unit="%p", source_id="DOC")
    d.set("a.irr", Fact(total, "%", "DOC", None, "document"))
    ch = {"kind": "chart", "panel": "분해", "table": "br", "x": "item", "series": ["amount"], "kind_": "waterfall",
          "number_format": "0.0", "total": {"label": "합계", "fact": "a.irr"}}
    out = build_pptx(d, {"chapters": ["본문"], "slides": [{"id": "t", "type": "content", "chapter": "본문",
                                                         "title": "분해", "rows": [[ch]]}]}, tmp_path / "o.pptx")
    c = next(sh for s in Presentation(out).slides for sh in s.shapes if getattr(sh, "has_chart", False) and sh.has_chart)
    return [list(s.values) for s in c.chart.plots[0].series], check(out, deal=d)


def test_waterfall_below_zero_ends_at_running_total(tmp_path):
    amounts = [3.76, -4.41, -6.41]
    (base, up, down), rep = _bridge(tmp_path, amounts, -7.06)
    run = 0.0
    for k, v in enumerate(amounts):
        a, b = run, run + v
        lo, hi = min(a, b), max(a, b)
        top = max(base[k], 0) + up[k]
        bottom = min(base[k], 0) + down[k]
        if hi > 0:
            assert abs(top - hi) < 1e-6
        if lo < 0:
            assert abs(bottom - lo) < 1e-6
        assert abs(up[k] - down[k] - abs(v)) < 1e-6          # 막대 전체 길이 = 금액
        run = b
    assert base[-1] == 0 and down[-1] == -7.06
    assert rep["pass"]


def test_waterfall_above_zero_unchanged(tmp_path):
    series, rep = _bridge(tmp_path, [5.0, 2.0, -1.0], 6.0)
    assert len(series) == 2 and series[0] == [0.0, 5.0, 6.0, 0.0] and series[1] == [5.0, 2.0, 1.0, 6.0]
    assert rep["pass"]
