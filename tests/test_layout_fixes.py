"""새 디자인 오류 고침 확인: 늘린 표 행이 합계 모양(진한 바탕)으로 나오지 않음, 값 속 [사용] 같은 글은 지우지 않음,
단위 글은 소제목 뒤로, 점검기의 글자색 대비·표 이름 빠짐 검사."""
import copy

from pptx import Presentation
from pptx.oxml.ns import qn

from imagent.render import layout_deck, tpl_check
from imagent.render import tpl_fill as tf


def _layout():
    return Presentation(str(layout_deck.layout_path()))


def _fill_key(tc):
    pr = tc.find(qn("a:tcPr"))
    sf = pr.find(qn("a:solidFill")) if pr is not None else None
    return sf[0].get("val") if sf is not None and len(sf) else None


def test_grown_rows_are_not_total_style():
    prs = _layout()
    s = prs.slides[layout_deck.TWO - 1]
    gf = next(sh for sh in s.shapes if sh.has_table)
    rows = [[f"항목{i}", f"{i}.0"] for i in range(14)]
    tf.fill_table(gf, {"header": [["항목", "값"]], "rows": rows}, [], "t")
    trs = gf.table._tbl.findall(qn("a:tr"))
    keys = [_fill_key(tr.findall(qn("a:tc"))[0]) for tr in trs[1:]]
    assert "tx2" not in keys and len(set(keys)) == 1
    for i, s_ in enumerate(prs.slides, 1):
        if i == layout_deck.TWO:
            assert not tpl_check.check_contrast(s_, i)


def test_marked_row_is_bold_light():
    prs = _layout()
    s = prs.slides[layout_deck.TABLE - 1]
    gf = next(sh for sh in s.shapes if sh.has_table)
    rows = [["가", "1"], ["나", "2"], ["합계", "3"]]
    tf.fill_table(gf, {"header": [["항목", "값"]], "rows": rows, "marks": [2]}, [], "t")
    last = gf.table._tbl.findall(qn("a:tr"))[-1]
    assert all(r.get("b") == "1" for r in last.iter(qn("a:rPr")))
    assert not tpl_check.check_contrast(s, 1)


def test_value_brackets_survive_blanking():
    prs = _layout()
    toks = tf.layout_tokens(prs)
    assert "[사용]" not in toks and "[소제목]" in toks
    s = prs.slides[layout_deck.TABLE - 1]
    box = s.shapes.add_textbox(0, 0, 1000000, 300000)
    box.text_frame.text = "[사용] 사업비 [소제목]"
    tf.blank_leftovers(s, [], "t", only=toks)
    assert box.text_frame.text == "[사용] 사업비 [ ]"


def test_contrast_flags_dark_on_dark():
    prs = _layout()
    s = prs.slides[layout_deck.TABLE - 1]
    gf = next(sh for sh in s.shapes if sh.has_table)
    tc = gf.table._tbl.findall(qn("a:tr"))[1].findall(qn("a:tc"))[0]
    pr = tc.find(qn("a:tcPr"))
    for el in pr.findall(qn("a:solidFill")):
        pr.remove(el)
    from lxml import etree
    sf = etree.SubElement(pr, qn("a:solidFill"))
    etree.SubElement(sf, qn("a:schemeClr"), val="tx2")
    for r in tc.iter(qn("a:t")):
        r.text = "1,234"
    for rpr in tc.iter(qn("a:rPr")):
        for old in rpr.findall(qn("a:solidFill")):
            rpr.remove(old)
        f = etree.SubElement(rpr, qn("a:solidFill"))
        etree.SubElement(f, qn("a:schemeClr"), val="tx1")
        rpr.insert(0, f)
    assert any(x["kind"] == "글자색 대비 낮음" for x in tpl_check.check_contrast(s, 1))


def test_lost_labels(tmp_path):
    prs = _layout()
    s = prs.slides[layout_deck.TABLE - 1]
    gf = next(sh for sh in s.shapes if sh.has_table)
    tf.fill_table(gf, {"header": [["구분", "값"]], "rows": [["[사용] 사업비", "1"], ["[조달] 대출", "2"]]}, [], "t")
    a = tmp_path / "a.pptx"
    prs.save(str(a))
    b = tmp_path / "b.pptx"
    p2 = Presentation(str(a))
    for sh in p2.slides[layout_deck.TABLE - 1].shapes:
        if sh.has_table:
            sh.table.cell(1, 0).text = "[ ] 사업비"
    p2.save(str(b))
    assert "[사용] 사업비" in tpl_check.lost_labels(a, b)
    assert not tpl_check.lost_labels(a, a)
