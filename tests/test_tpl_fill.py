"""템플릿 장 복제·값 채우기·점검기 시험. 템플릿은 시험 안에서 새로 만든다(원본 템플릿은 저장소에 두지 않음)."""
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Emu, Pt

from imagent.render import tpl_check, tpl_fill


def _tb(slide, name, x, y, w, h, text, size=12):
    sh = slide.shapes.add_textbox(Emu(x), Emu(y), Emu(w), Emu(h))
    sh.name = name
    sh.text_frame.word_wrap = True
    sh.text_frame.text = text
    for p in sh.text_frame.paragraphs:
        for r in p.runs:
            r.font.size = Pt(size)
    return sh


def make_template(path):
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
    lay = prs.slide_layouts[5]  # 제목만
    s = prs.slides.add_slide(lay)
    # 레이아웃 하단 띠(회사명 + [프로젝트명]): 장에 만든 글상자를 레이아웃으로 옮긴다
    band = s.shapes.add_textbox(Emu(400000), Emu(6400000), Emu(6000000), Emu(300000))
    band.name = "footer"
    band.text_frame.text = "태성자산운용  ·  [프로젝트명] 투자제안서"
    lay.shapes._spTree.append(band._element)
    # 레이아웃 로고 그림 + 테마 이름에 회사명(보이지 않는 파일 속성)
    from PIL import Image
    png = path.parent / "logo.png"
    Image.new("RGB", (4, 4), "red").save(png)
    logo = s.shapes.add_picture(str(png), Emu(11000000), Emu(6400000), Emu(300000), Emu(300000))
    logo.name = "brandLogo"
    rid = logo._element.blipFill.blip.rEmbed
    img_part = s.part.related_part(rid)
    new_rid = lay.part.relate_to(img_part, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image")
    logo._element.blipFill.blip.rEmbed = new_rid
    lay.shapes._spTree.append(logo._element)
    s.part.drop_rel(rid)
    theme = [r.target_part for r in prs.slide_masters[0].part.rels.values() if r.reltype.endswith("/theme")][0]
    theme._blob = theme.blob.replace(b'name="Office Theme"', b'name="Taesung IM"')
    s.shapes.title.text = "[슬라이드 제목]"
    for i in range(4):
        _tb(s, "tab", 100000 + i * 1000000, 50000, 900000, 300000, f"[섹션 {i + 1}]", 10)
    on = s.shapes.add_shape(1, Emu(100000 + 2 * 1000000), Emu(50000), Emu(900000), Emu(300000))
    on.name = "tabActive"
    # 켜진 탭 글자는 표시 도형 위에 있어야 한다(템플릿 원래 z순서 재현)
    s.shapes._spTree.append(s.shapes[3]._element)
    _tb(s, "lead", 400000, 1100000, 11000000, 400000, "[본문 내용을 입력합니다.]")
    _tb(s, "subhead", 400000, 1600000, 5000000, 300000, "[소제목]")
    _tb(s, "subhead", 6400000, 1600000, 5000000, 300000, "[소제목]")
    _tb(s, "unit", 4400000, 1600000, 1000000, 300000, "(단위 : [ ])", 9)
    gf = s.shapes.add_table(4, 3, Emu(400000), Emu(2000000), Emu(5400000), Emu(1200000))
    gf.name = "table"
    t = gf.table
    for r in range(4):
        for c in range(3):
            t.cell(r, c).text = "[항목]" if r == 0 else "[00.0]"
    t.cell(1, 0).merge(t.cell(2, 0))  # 본문 병합(데이터 모양과 무관한 템플릿 병합)
    cd = CategoryChartData()
    cd.categories = ["[a]", "[b]", "[c]"]
    cd.add_series("[계열 1]", (1, 2, 3))
    ch = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Emu(6400000), Emu(2000000), Emu(5000000), Emu(2500000), cd)
    ch.name = "chart"
    _tb(s, "text", 400000, 4800000, 5400000, 600000, "[내용을 한 문장으로 입력]")
    _tb(s, "note", 400000, 5900000, 11000000, 250000, "※ [내용을 한 줄로 입력]", 8)
    prs.core_properties.author = "태성자산운용"
    prs.core_properties.title = "가상동 777 부지 복합개발 Equity IM"
    prs.core_properties.last_modified_by = "편집자"
    prs.save(str(path))


def test_clone_fill_and_check(tmp_path):
    tpl = tmp_path / "tpl.pptx"
    make_template(tpl)
    plan = [
        {"src": 1, "values": {
            "title": "연도별 현금흐름", "tabs": ["개요", "사업지", "수지"], "tab_active": 1,
            "lead": "사업이익 54.1억원", "subhead": "왼쪽", "subhead#2": "오른쪽", "unit": "억원",
            "table": [["연차", "유입", "유출"], ["1년차", "10.0", "-5.0"]],
            "chart": {"categories": ["1년차", "2년차"], "series": [{"name": "순현금", "values": [5, 6]}]},
            "note": "모델 계산", "없는자리": "x"}},
        {"src": 1, "values": {
            "title": "많은 데이터", "lead": "가" * 400,
            "table": {"header": [["연차", "유입", "유출", "순"]], "rows": [[f"{i}년차", "1", "2", None] for i in range(1, 16)]},
            "chart": {"categories": ["1", "2", "3", "4"], "series": [{"name": "a", "values": [1, 2, 3, 4]},
                                                                    {"name": "b", "values": [1, 1, 1, 1]}]}}},
    ]
    out = tmp_path / "out.pptx"
    res = tpl_fill.build(tpl, plan, out, deck_values={"프로젝트명": "시험 PFV"}, fit=False)
    prs = Presentation(str(out))
    assert len(prs.slides) == 2
    s1, s2 = prs.slides
    by1 = {}
    for sh in s1.shapes:
        by1.setdefault(sh.name, []).append(sh)
    assert s1.shapes.title.text == "연도별 현금흐름"
    assert by1["unit"][0].text_frame.text == "(단위 : 억원)"          # 토큰만 바꾸고 앞뒤 글자 유지
    assert by1["note"][0].text_frame.text == "※ 모델 계산"
    assert [sh.text_frame.text for sh in sorted(by1["tab"], key=lambda x: x.left)] == ["개요", "사업지", "수지", ""]
    assert by1["tabActive"][0].left == min(sh.left for sh in by1["tab"])  # 켜짐 표시가 1번 탭으로
    t1 = by1["table"][0].table
    assert len(t1.rows) == 2 and t1.cell(1, 0).text == "1년차"
    assert by1["table"][0].height == sum(r.height for r in t1.rows)
    # 차트 데이터는 장마다 따로(복제 원본과 공유 없음)
    c1 = by1["chart"][0].chart
    c2 = [sh for sh in s2.shapes if sh.name == "chart"][0].chart
    assert list(c1.plots[0].categories) == ["1년차", "2년차"]
    assert len(list(c2.plots[0].categories)) == 4 and len(c2.series) == 2
    assert by1["chart"][0].chart.part is not c2.part
    assert c1.part.chart_workbook.xlsx_part is not c2.part.chart_workbook.xlsx_part
    # 두 번째 장: 열 4개로 늘고 폭은 그대로, 빈 값은 [ ]
    g2 = [sh for sh in s2.shapes if sh.name == "table"][0]
    assert len(g2.table.columns) == 4 and g2.width == 5400000
    assert g2.table.cell(1, 3).text == "[ ]"
    # 남은 안내 글은 [ ] 로, 보고서에 도형 이름
    kinds = [x["kind"] for x in res["issues"]]
    assert "자리 없음(이름 바뀜?)" in kinds
    assert any(x["kind"].startswith("안내 글 남음") and "2쪽" == x["where"] for x in res["issues"])
    # 회사명 제거, 레이아웃 [프로젝트명] 채움
    texts = [sh.text_frame.text for sh in s1.slide_layout.shapes if sh.has_text_frame]
    assert any(t == "시험 PFV 투자제안서" for t in texts)
    assert prs.core_properties.author == ""
    rep = tpl_check.check(out, res["issues"], res["geom"])
    assert rep["brand_hits"] == []
    import re
    import zipfile
    with zipfile.ZipFile(str(out)) as z:
        assert not [n for n in z.namelist() if n.startswith("ppt/media/")]
        assert not [n for n in z.namelist() if n.endswith((".xml", ".rels"))
                    and re.search("태성|taesung", z.read(n).decode("utf-8", "ignore"), re.I)]
    # 회사명을 지우지 않은 템플릿은 점검기가 잡는다
    assert tpl_check.check(tpl)["brand_hits"]
    s2_kinds = {x["kind"] for x in rep["issues"] if x["slide"] == 2}
    assert "글자 넘침" in s2_kinds                       # 400자 lead
    assert "표 넘침(본문 아래 경계 넘음)" in s2_kinds       # 16행 표
    assert any(k.startswith("도형 겹침") for k in s2_kinds)
    assert any(x["kind"].startswith("자리 없음") and x["slide"] == 1 for x in rep["issues"])
    assert not any(x["slide"] == 1 and x["kind"] in ("글자 넘침", "표 넘침(본문 아래 경계 넘음)") for x in rep["issues"])
    assert rep["blanks"][2] >= 1
    assert tpl_check.summary(rep)
    # 원본 덱 정보: 문서 제목은 새 프로젝트명, 작성자·수정자 빈칸, 장 제목 목록 없음, 원본 딜 이름 0건
    assert res["forbid"][:2] == ["가상동 777 부지 복합개발 Equity IM", "가상동 777"]
    assert prs.core_properties.title == "시험 PFV" and prs.core_properties.last_modified_by == ""
    assert rep["meta_hits"] == []
    with zipfile.ZipFile(str(out)) as z:
        assert "<TitlesOfParts" not in z.read("docProps/app.xml").decode()
    assert tpl_check.meta_hits(tpl, res["forbid"], "시험 PFV")          # 원본은 잡힌다

    # 넘치는 표 맞추기: 행 높이·글자를 줄이고, 그래도 넘치면 다음 장으로 '(계속)'
    out2 = tmp_path / "fit.pptx"
    res2 = tpl_fill.build(tpl, plan, out2, deck_values={"프로젝트명": "시험 PFV"})
    p2 = Presentation(str(out2))
    assert len(p2.slides) >= 3
    assert p2.slides[2].shapes.title.text == "많은 데이터 (계속)"
    t_a = [sh for sh in p2.slides[1].shapes if sh.name == "table"][0].table
    t_b = [sh for sh in p2.slides[2].shapes if sh.name == "table"][0].table
    firsts = [t_a.cell(r, 0).text for r in range(1, len(t_a.rows))] + \
             [t_b.cell(r, 0).text for r in range(1, len(t_b.rows))]
    assert firsts[:15] == [f"{i}년차" for i in range(1, 16)]               # 행 순서 그대로, 빠짐 없음
    assert t_b.cell(0, 0).text == "연차"                                    # 다음 장에도 머리 행
    rep2 = tpl_check.check(out2, res2["issues"], res2["geom"])
    assert not any(x["kind"] == "표 넘침(본문 아래 경계 넘음)" for x in rep2["issues"])
    assert any(x["kind"].startswith("표 나눔") for x in res2["issues"])
    assert [m["label"] for m in res2["slides"]][2].endswith("(계속)")


def test_user_renamed_shape_wins(tmp_path):
    """사용자가 도형 이름을 'subhead#2' 로 직접 바꾸면 그 도형이 우선."""
    tpl = tmp_path / "tpl.pptx"
    make_template(tpl)
    prs = Presentation(str(tpl))
    s = prs.slides[0]
    subs = [sh for sh in s.shapes if sh.name == "subhead"]
    subs[0].name = "subhead#2"
    prs.save(str(tpl))
    out = tmp_path / "o.pptx"
    tpl_fill.build(tpl, [{"src": 1, "values": {"subhead#2": "이 도형"}}], out)
    s = Presentation(str(out)).slides[0]
    assert [sh for sh in s.shapes if sh.name == "subhead#2"][0].text_frame.text == "이 도형"


def test_pictures_to_slots_and_theme_colors(tmp_path):
    """기준 레이아웃 만들기: 그림은 같은 이름의 빈 자리로, 직접 색은 테마 색 참조로(테마만 바꾸면 색이 바뀜)."""
    import io
    import zipfile
    from PIL import Image
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Emu
    from imagent.render.tpl_fill import colors_to_theme, pictures_to_slots

    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    W, H = prs.slide_width, prs.slide_height
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 10, 10)).save(buf, "PNG")

    def pic(name, x, y, w, h):
        buf.seek(0)
        p = s.shapes.add_picture(buf, Emu(x), Emu(y), Emu(w), Emu(h))
        p.name = name
        return p
    pic("photoA", W // 10, H // 10, W // 3, H // 3)
    pic("bgPhoto", 0, 0, W, H)
    pic("companyLogo", W - 600000, 100000, 500000, 200000)
    pic("rule", 0, H // 2, W, H // 500)
    box = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(0), Emu(0), Emu(100000), Emu(100000))
    box.name = "accentBox"
    done = pictures_to_slots(prs)
    names = {sh.name: sh for sh in s.shapes}
    assert "companyLogo" not in names
    assert {"photoA", "bgPhoto", "rule"} <= set(names)
    assert all(not hasattr(sh, "image") for sh in s.shapes)
    assert names["photoA"].text_frame.text == "[이미지]" and names["bgPhoto"].text_frame.text == ""
    assert (names["photoA"].left, names["photoA"].width) == (W // 10, W // 3)
    assert {d[1] for d in done} == {"photoA", "bgPhoto", "companyLogo", "rule"}

    # 테마의 강조색 1 정확히, 강조색 1을 조금 밝힌 색, 테마와 먼 색
    from imagent.render.tpl_fill import _theme_colors
    tc = _theme_colors(prs)
    acc1 = tc["accent1"]
    box.fill.solid()
    box.fill.fore_color.rgb = RGBColor.from_string(acc1)
    box.line.color.rgb = RGBColor.from_string("FF00FF")
    rep = colors_to_theme(prs)
    xml = box._element.xml
    assert '<a:schemeClr val="accent1"/>' in xml or 'schemeClr val="accent1"' in xml
    assert rep["바꿈"] >= 1 and "FF00FF" in rep["그대로"]
    out = tmp_path / "base.pptx"
    prs.save(out)
    z = zipfile.ZipFile(out)
    assert not [n for n in z.namelist() if n.startswith("ppt/media/")]


def test_colors_to_theme_tint():
    """테마 색과 밝기만 다른 색은 lumMod/lumOff 붙은 테마 색으로."""
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Emu
    import colorsys
    from imagent.render.tpl_fill import _hex_rgb, _theme_colors, colors_to_theme

    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    tc = _theme_colors(prs)
    h, l, sat = colorsys.rgb_to_hls(*_hex_rgb(tc["accent1"]))
    r, g, b = colorsys.hls_to_rgb(h, min(1, l + (1 - l) * 0.4), sat)
    tint = "%02X%02X%02X" % tuple(round(c * 255) for c in (r, g, b))
    box = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(0), Emu(0), Emu(100000), Emu(100000))
    box.fill.solid()
    box.fill.fore_color.rgb = RGBColor.from_string(tint)
    colors_to_theme(prs)
    xml = box._element.xml
    assert "schemeClr" in xml and ("lumMod" in xml or "lumOff" in xml) and tint not in xml


def test_negative_chart_and_caption(tmp_path):
    """음수 막대: 항목 글자를 아래로 고정. 차트 안 글상자: 그림 영역을 그 아래부터. 점검기는 고치기 전 상태를 잡는다."""
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Emu
    from imagent.render import tpl_check, tpl_fill

    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    cd = CategoryChartData()
    cd.categories = ["1", "2"]
    cd.add_series("a", (1, 2))
    gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_STACKED, Emu(500000), Emu(1500000), Emu(8000000), Emu(3000000), cd)
    gf.name = "chart"
    cap = s.shapes.add_textbox(Emu(550000), Emu(1520000), Emu(2000000), Emu(200000))
    cap.text_frame.text = "사업비(유출)"
    tpl = tmp_path / "c.pptx"
    prs.save(tpl)
    neg = {"categories": ["1년차", "2년차"], "series": [{"name": "a", "values": [-5, -3]}]}
    before = tmp_path / "before.pptx"
    p0 = Presentation(str(tpl))
    tpl_fill.fill_chart([x for x in p0.slides[0].shapes if x.name == "chart"][0], {**neg})
    # fill_chart 는 음수면 바로 아래로 고정하므로, 점검기 확인용으로 되돌린다
    for t in p0.slides[0].shapes[0].chart._chartSpace.iter(
            "{http://schemas.openxmlformats.org/drawingml/2006/chart}tickLblPos"):
        t.set("val", "nextTo")
    p0.save(before)
    kinds = {x["kind"] for x in tpl_check.check(before)["issues"]}
    assert "차트 항목 글자 막대에 묻힘(음수)" in kinds and "차트 안 글·세로축 눈금 겹침" in kinds

    out = tmp_path / "out.pptx"
    res = tpl_fill.build(tpl, [{"src": 1, "values": {"chart": neg}}], out, blank_unfilled=False)
    xml = [x for x in Presentation(str(out)).slides[0].shapes if x.name == "chart"][0].chart._chartSpace.xml
    assert 'tickLblPos val="low"' in xml and "manualLayout" in xml
    kinds = {x["kind"] for x in tpl_check.check(out, res["issues"], res["geom"])["issues"]}
    assert not kinds & {"차트 항목 글자 막대에 묻힘(음수)", "차트 안 글·세로축 눈금 겹침"}
