"""본문 다시 짜기 확인: 지표 카드 줄은 글로, 항목/내용 칸은 표로, '핵심 요약' 같은 꼬리표 상자는 지우되
숫자 칸은 남김, 번호 글머리 장은 원래 배치, 표 칸 폭은 글 길이에 맞춤."""
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Emu

from imagent.render import layout_deck as ld
from imagent.render import tpl_fill as tf

DARK, LIGHT = RGBColor(0x3E, 0x3A, 0x39), RGBColor(0xF7, 0xF5, 0xF3)


def _slide():
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
    return prs, prs.slides.add_slide(prs.slide_layouts[6])


def _cell(s, x, y, w, h, text, color, own=False):
    b = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, y, w, h)
    b.fill.solid()
    b.fill.fore_color.rgb = color
    if own:
        b.text_frame.text = text
        return [b]
    t = s.shapes.add_textbox(x, y, w, h)
    t.text_frame.text = text
    return [b, t]


def test_kpi_row_becomes_one_line():
    _, s = _slide()
    for i, (k, v) in enumerate([("무차입 IRR", "5.66%"), ("자기자본 IRR", "6.76%"), ("배수", "1.351x")]):
        x = 502920 + i * 2800000
        _cell(s, x, 2000000, 2700000, 237717, k, DARK)
        _cell(s, x, 2237717, 2700000, 554675, v, RGBColor(0xFF, 0xFF, 0xFF))
    items, used, _ = ld._cells(list(s.shapes))
    assert len(items) == 1 and items[0].get("kpi")
    assert items[0]["v"] == ["무차입 IRR 5.66% · 자기자본 IRR 6.76% · 배수 1.351x"]


def test_kv_rows_become_table():
    _, s = _slide()
    for i, (k, v) in enumerate([("보유기간", "5년"), ("매각 Cap", "4.75%"), ("매각가", "6,351억원")]):
        y = 2000000 + i * 420000
        _cell(s, 502920, y, 1800000, 400000, k, DARK)
        _cell(s, 2400000, y, 3000000, 400000, v, LIGHT)
    items, _, _ = ld._cells(list(s.shapes))
    assert len(items) == 1 and items[0]["k"] == "table" and items[0]["v"].get("kv")
    assert items[0]["v"]["rows"][1] == ["매각 Cap", "4.75%"]


def test_tag_dropped_but_number_kept():
    _, s = _slide()
    _cell(s, 502920, 1828800, 1463040, 694944, "핵심 요약", RGBColor(0xFF, 0xF1, 0xCC))
    side = s.shapes.add_textbox(2057400, 1828800, 9631375, 694944)
    side.text_frame.text = "▪ 매입가 5,500억원"
    _cell(s, 502920, 3000000, 1463040, 694944, "0.20%", RGBColor(0xFF, 0xF1, 0xCC))
    side2 = s.shapes.add_textbox(2057400, 3000000, 9631375, 694944)
    side2.text_frame.text = "▪ 이익률"
    drop, move = ld._tags(list(s.shapes))
    texts = {sh.shape_id: sh.text_frame.text for sh in s.shapes if sh.has_text_frame}
    dropped = {texts.get(i, "") for i in drop}
    assert "핵심 요약" in dropped and "0.20%" not in dropped
    assert move.get(side.shape_id) == 502920 and side2.shape_id not in move


def test_number_badges_keep_original_layout():
    _, s = _slide()
    t = s.shapes.add_textbox(502920, 600000, 8000000, 400000)
    t.text_frame.text = "딜 고유 리스크"
    for i, name in enumerate(["시장·운영", "금융·금리"]):
        y = 1828800 + i * 1018032
        _cell(s, 502920, y, 420624, 420624, f"0{i + 1}", DARK, own=True)
        h = s.shapes.add_textbox(1014984, y, 10673791, 420624)
        h.text_frame.text = name
    assert ld.harvest(s)["complex"]


def test_auto_widths_favour_long_column():
    prs = Presentation(str(ld.layout_path()))
    sl = prs.slides[ld.TABLE - 1]
    gf = next(sh for sh in sl.shapes if sh.has_table)
    total = sum(c.width for c in gf.table.columns)
    rows = [["가", "아주 길게 늘어진 설명 글이 들어가는 칸입니다"], ["나", "또 다른 긴 설명 글이 이어지는 칸입니다"]]
    tf.fill_table(gf, {"header": [["항목", "내용"]], "rows": rows}, [], "t")
    ws = [c.width for c in gf.table.columns]
    assert ws[1] > ws[0] * 2
    assert abs(sum(ws) - total) < len(ws) * 2
