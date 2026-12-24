import shutil

from pptx import Presentation
from pptx.util import Inches

from imagent.render import versions


def _deck(path, slides):
    prs = Presentation()
    for title, lines in slides:
        s = prs.slides.add_slide(prs.slide_layouts[5])
        s.shapes.title.text = title
        tb = s.shapes.add_textbox(Inches(1), Inches(2), Inches(6), Inches(3)).text_frame
        tb.text = lines[0]
        for ln in lines[1:]:
            tb.add_paragraph().text = ln
    prs.save(path)


def test_diff_numbers_sentences_and_slides(tmp_path):
    a, b = tmp_path / "a.pptx", tmp_path / "b.pptx"
    _deck(a, [("투자 요약", ["자기자본 IRR 12.5%", "도심 핵심 입지"]), ("삭제될 장", ["x"])])
    _deck(b, [("투자 요약", ["자기자본 IRR 13.1%", "을지로 역세권 업무 수요가 꾸준함"]), ("새 장", ["y"])])
    ch = versions.diff(a, b)
    kinds = {c["kind"] for c in ch}
    assert {"숫자", "장 추가", "장 삭제"} <= kinds
    num = next(c for c in ch if c["kind"] == "숫자")
    assert num["before"] == "자기자본 IRR 12.5%" and num["after"] == "자기자본 IRR 13.1%"
    assert "바뀐 곳" in versions.changes_md(ch, "t")


def test_record_and_pending_edits(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    gen = out / "IM.pptx"
    _deck(gen, [("투자 요약", ["사업 개요 문장 자리"])])
    edited = tmp_path / "edited.pptx"
    _deck(edited, [("투자 요약", ["세운지구 첫 주거 복합 개발"])])
    ch = versions.record_edits(tmp_path, edited)
    assert ch and ch[0]["after"] == "세운지구 첫 주거 복합 개발"
    assert versions.pending_edits(tmp_path, gen)[0]["after"] == "세운지구 첫 주거 복합 개발"   # 재생성본엔 없음
    assert versions.pending_edits(tmp_path, edited) == []
    p = versions.keep_previous(gen)
    assert p.exists() and p.parent.name == "history"
