"""기준 레이아웃 디자인: 기존 엔진이 꾸밈으로 그린 카드·패널 상자를 새로 만들지 않고 걷어낸다."""
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Emu, Pt

from imagent.render.layout_deck import debox


def _deck():
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    def box(x, y, w, h, fill, name):
        sh = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(x), Emu(y), Emu(w), Emu(h))
        sh.fill.solid(); sh.fill.fore_color.rgb = RGBColor.from_string(fill); sh.name = name
        return sh
    box(0, 0, 2000000, 250000, "3E3A39", "deco:head")
    box(0, 250000, 2000000, 800000, "F7F5F3", "deco:panel")
    box(0, 1200000, 2000000, 300000, "3E3A39", "deco:row")
    box(3000000, 0, 300000, 1500000, "3E3A39", "Rectangle 9")        # 데이터 막대: 건드리지 않음
    tb = s.shapes.add_textbox(Emu(0), Emu(0), Emu(2000000), Emu(250000))
    r = tb.text_frame.paragraphs[0].add_run(); r.text = "지표"; r.font.size = Pt(9)
    r.font.color.rgb = RGBColor.from_string("FFFFFF")
    return s, r


def test_debox_removes_panels_and_thins_heads():
    s, run = _deck()
    n = debox(s, "222222", "DDDDDD", "3E3A39")
    assert n == 3
    names = [sh.name for sh in s.shapes]
    assert "deco:panel" not in names and "Rectangle 9" in names
    heads = [sh for sh in s.shapes if sh.name.startswith("rule:")]
    assert len(heads) == 2 and all(sh.height <= 12700 for sh in heads)
    assert str(run.font.color.rgb) == "222222"       # 진한 띠 위 흰 글자 → 본문 글색


def test_contrast_check_catches_white_text_left_on_white_after_debox():
    """상자를 걷은 뒤 흰 글자가 흰 바탕에 남으면 디자인 검사가 잡아야 함(7쪽 화살표 근거 글자 사례)."""
    from pptx import Presentation
    from pptx.util import Emu, Pt
    from pptx.dml.color import RGBColor
    from imagent.render import tpl_check
    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[6])
    tb = s.shapes.add_textbox(Emu(914400), Emu(914400), Emu(1828800), Emu(457200))
    r = tb.text_frame.paragraphs[0].add_run()
    r.text = "사업이익 -1,317.3억원"
    r.font.size = Pt(8)
    r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    assert any(x["kind"] == "글자색 대비 낮음" for x in tpl_check.check_contrast(s, 1))
    # 진한 도형 위라면 흰 글자는 괜찮음
    p2 = Presentation()
    s2 = p2.slides.add_slide(p2.slide_layouts[6])
    box = s2.shapes.add_shape(1, Emu(800000), Emu(800000), Emu(2200000), Emu(700000))
    box.fill.solid(); box.fill.fore_color.rgb = RGBColor(0x2E, 0x2A, 0x29)
    tb2 = s2.shapes.add_textbox(Emu(914400), Emu(914400), Emu(1828800), Emu(457200))
    r2 = tb2.text_frame.paragraphs[0].add_run(); r2.text = "흰 글자"
    r2.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    assert not tpl_check.check_contrast(s2, 1)
