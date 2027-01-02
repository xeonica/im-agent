"""12-27 확인에서 나온 디자인 오류: 표 칸 숫자 갈라짐 검사, 부록 장 탭 끄기, 긴 표 나누기, 짧은 글 맞춤."""
from pptx import Presentation
from pptx.util import Emu, Pt

from imagent.render import layout_deck as ld
from imagent.render import tpl_check as tc
from imagent.render import tpl_fill as tf


def _slide():
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
    return prs, prs.slides.add_slide(prs.slide_layouts[6])


def test_checker_flags_number_split_in_narrow_cell():
    _, s = _slide()
    gf = s.shapes.add_table(2, 2, Emu(500000), Emu(500000), Emu(1200000), Emu(600000))
    t = gf.table
    t.columns[0].width, t.columns[1].width = Emu(900000), Emu(300000)
    t.cell(1, 1).text = "200,081"
    for c in (t.cell(1, 0), t.cell(1, 1)):
        for r in c.text_frame.paragraphs[0].runs:
            r.font.size = Pt(10)
    items, _ = tc.check_slide(s, 12192000, 6858000, 1)
    assert any(x["kind"] == "칸 숫자 갈라짐" for x in items)


def test_auto_widths_keep_numbers_whole():
    _, s = _slide()
    gf = s.shapes.add_table(3, 3, Emu(500000), Emu(500000), Emu(4000000), Emu(900000))
    t = gf.table
    vals = [["용도", "면적", "근거"], ["공동주택", "200,081", "분양·이분양·임대 수입 " * 4], ["합계", "363,093", ""]]
    for i, row in enumerate(vals):
        for j, v in enumerate(row):
            t.cell(i, j).text = v
            for r in t.cell(i, j).text_frame.paragraphs[0].runs:
                r.font.size = Pt(10)
    tf._auto_widths(gf, t, 1)
    items, _ = tc.check_slide(s, 12192000, 6858000, 1)
    assert not any(x["kind"] == "칸 숫자 갈라짐" for x in items)


def test_appendix_tab_is_off():
    from pathlib import Path
    lp = Path(__file__).resolve().parents[1] / "imagent" / "layouts" / "base19.pptx"
    prs = Presentation(str(lp))
    s = prs.slides[ld.TABLE - 1]
    rep = []
    tf._set_tabs(s, ["가", "나", "다"], None, rep, "x", off=True)
    names = [sh.name for sh in s.shapes]
    assert "tabActive" not in names and "tabUnderline" not in names


def test_split_rows_and_dense():
    long = "가" * 130
    v = {"header": [["항목", "근거"]], "rows": [[f"항목{i}", long] for i in range(12)], "marks": [0, 11]}
    parts = ld._split_rows(v)
    assert len(parts) >= 2 and sum(len(p["rows"]) for p in parts) == 12
    assert parts[0]["marks"] == [0] and parts[-1]["marks"] == [len(parts[-1]["rows"]) - 1]
    assert ld._dense(v)
    assert ld._split_rows({"rows": [["a", "b"]] * 5}) == [{"rows": [["a", "b"]] * 5}]


def test_fit_labels_shrinks_slightly_long_label():
    _, s = _slide()
    tb = s.shapes.add_textbox(Emu(500000), Emu(500000), Emu(1300000), Emu(260000))
    tb.text_frame.word_wrap = True
    tb.text_frame.text = "명목 임대료(권역 중앙값)"
    tb.text_frame.paragraphs[0].runs[0].font.size = Pt(9)
    assert tc.text_need(tb.text_frame, tb.width)[0] > tb.height * 1.1
    ld.fit_labels(s)
    assert tc.text_need(tb.text_frame, tb.width)[0] <= tb.height * 1.1


def test_fit_labels_shrinks_one_line_in_thin_box():
    """한 줄에 들어가지만 상자 높이가 한 줄보다 낮은 글(얇은 누적 막대 칸): 높이에 맞게 글자를 줄인다(24쪽 용도 막대)."""
    _, s = _slide()
    tb = s.shapes.add_textbox(Emu(500000), Emu(500000), Emu(3000000), Emu(262500))
    tb.text_frame.word_wrap = True
    tb.text_frame.text = "공사비  2,153.0억원"
    tb.text_frame.paragraphs[0].runs[0].font.size = Pt(14.27)
    assert tc.text_need(tb.text_frame, tb.width)[0] > tb.height * 1.1
    ld.fit_labels(s)
    assert tc.text_need(tb.text_frame, tb.width)[0] <= tb.height * 1.1
    assert tb.text_frame.paragraphs[0].runs[0].font.size.pt >= 14.27 * 0.7


def test_fit_labels_leaves_big_height_gap():
    """줄일 폭이 30% 넘게 크면 글자를 건드리지 않는다(배치 문제)."""
    _, s = _slide()
    tb = s.shapes.add_textbox(Emu(500000), Emu(500000), Emu(3000000), Emu(120000))
    tb.text_frame.word_wrap = True
    tb.text_frame.text = "공사비  2,153.0억원"
    tb.text_frame.paragraphs[0].runs[0].font.size = Pt(14)
    ld.fit_labels(s)
    assert tb.text_frame.paragraphs[0].runs[0].font.size.pt == 14


def test_fit_labels_head_allows_more_shrink():
    _, s = _slide()
    tb = s.shapes.add_textbox(Emu(500000), Emu(500000), Emu(1300000), Emu(260000))
    tb.name = "locHead"
    tb.text_frame.word_wrap = True
    tb.text_frame.text = "대상지 위치와 주변 개발 사업 현황"
    tb.text_frame.paragraphs[0].runs[0].font.size = Pt(9)
    ld.fit_labels(s)
    assert tc.text_need(tb.text_frame, tb.width)[0] <= tb.height * 1.1


def test_text_need_wraps_by_word():
    """칸 끝에서 단어가 통째로 다음 줄로 넘어가는 몫까지 센다(70쪽 검토 메모 표 넘침)."""
    em = 10 * 12700
    # 3글자 단어 셋, 줄 폭 5글자: 글자 단위로는 2줄이지만 실제로는 단어마다 한 줄
    assert tc._wrap_lines("가나다 라마바 사아자", em, 5 * em) == 3
    assert tc._wrap_lines("가나다라마바사아자차카", em, 5 * em) == 3     # 띄어쓰기 없는 긴 단어는 글자로 끊음


def test_fit_shrink_loc_body():
    from pptx import Presentation
    from pptx.util import Emu, Pt
    from imagent.render import layout_deck as ld
    from imagent.render import tpl_check as tc
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    box = s.shapes.add_textbox(Emu(0), Emu(0), Emu(3_000_000), Emu(600_000))
    box.name = "locBody"
    box.text_frame.word_wrap = True
    for i in range(6):
        p = box.text_frame.paragraphs[0] if i == 0 else box.text_frame.add_paragraph()
        r = p.add_run(); r.text = "역세권 도보 5분 거리 지하철역과 버스 정류장"; r.font.size = Pt(14)
    assert tc.text_need(box.text_frame, box.width)[0] > box.height
    ld.fit_shrink(s)
    sizes = {r.font.size.pt for p in box.text_frame.paragraphs for r in p.runs}
    assert max(sizes) < 14


def test_review_labels_korean():
    import re
    from imagent import labels
    cases = ["planning.bcr_max_pct", "planning.est_ratio_pct", "planning.far_allowed_pct", "planning.far_base_pct",
             "planning.lot_area_m2", "planning.notice_build_cost_100m", "planning.notice_build_step_pct",
             "cost.other_dev_notice", "structure.vehicle", "model_flags", "market.lease_sample_n",
             "tenancy.wale_area_yr", "images.photo_1", "assumptions.acq_tax_relief_pct", "returns.irr_prob_below_target_pct"]
    for p in cases:
        out = labels.path(None, p)
        rest = re.sub(r"\b(IRR|WALE)\b", "", out)
        assert not re.search(r"[a-z]{2,}", rest), (p, out)
    assert labels.path(None, "planning.bcr_max_pct").endswith("건폐율 상한(%)")
    assert labels.path(None, "model_flags") == "모델 경고"


def test_sentence_not_nested_into_placeholder():
    """자리표시 '[프로젝트명]'이 든 문장 자리에 완결 문장이 오면 통째로 바뀌어야 함(면책 문장 겹침 방지)."""
    from pptx import Presentation
    from pptx.util import Emu
    from imagent.render.tpl_fill import set_text
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    tb = s.shapes.add_textbox(Emu(0), Emu(0), Emu(1000000), Emu(300000))
    tb.text_frame.text = "본 자료는 [프로젝트명]에 대한 투자 검토를 위해 작성한 참고자료입니다."
    set_text(tb.text_frame, "본 자료는 시험 PFV 투자 검토를 위해 공개자료를 바탕으로 작성한 초안입니다.")
    assert tb.text_frame.text == "본 자료는 시험 PFV 투자 검토를 위해 공개자료를 바탕으로 작성한 초안입니다."
    tb.text_frame.text = "[프로젝트명] 투자제안서"
    set_text(tb.text_frame, "시험 PFV")
    assert tb.text_frame.text == "시험 PFV 투자제안서"
