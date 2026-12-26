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
    res = tpl_fill.build(tpl, plan, out, deck_values={"프로젝트명": "시험 PFV"})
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
