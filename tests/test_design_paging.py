"""디자인 D1(긴 표 이어지는 쪽)·D2(빈칸 많은 장 부록으로)."""
import json

from pptx import Presentation

from imagent.deal import Deal
from imagent.facts import Fact, Source
from imagent.render.check import check
from imagent.render.pptx_builder import build_pptx


def _deal(tmp_path, n_rows):
    d = Deal(path=tmp_path / "deal.json")
    d.add_source(Source(id="DOC", title="t", method="document"))
    rows = [{"item": f"항목{i}", "amount": Fact(float(i), "억원", "DOC", None, "document")} for i in range(1, n_rows + 1)]
    d.set_table("long", "긴 표", [{"key": "item", "label": "항목"}, {"key": "amount", "label": "금액", "fmt": ",.1f"}],
                rows, unit="억원", source_id="DOC")
    d.set("a.v1", Fact(1.0, "억원", "DOC", None, "document"))
    return d


def test_long_table_continues_at_14_rows(tmp_path):
    d = _deal(tmp_path, 20)
    outline = {"chapters": ["본문"], "slides": [{"id": "t", "type": "content", "chapter": "본문", "title": "긴 표",
                                                "rows": [[{"kind": "table", "name": "long"}]]}]}
    out = build_pptx(d, outline, tmp_path / "o.pptx")
    prs = Presentation(out)
    assert len(prs.slides) == 2
    texts = " ".join(sh.text_frame.text for sh in prs.slides[1].shapes if sh.has_text_frame)
    assert "(계속)" in texts or "계속" in texts
    first = [sh for sh in prs.slides[0].shapes if sh.has_table][0].table
    assert len(first.rows) - 1 == 14
    assert check(out, deal=d)["pass"]


def test_mostly_blank_slide_moves_to_appendix(tmp_path):
    d = _deal(tmp_path, 3)
    blank = {"id": "blanky", "type": "content", "chapter": "본문", "title": "빈칸 장",
             "rows": [[{"kind": "bullets", "items": ["{a.v1} · {a.v2} · {a.v3}", "{a.v4} · {a.v5}"]}]]}
    full = {"id": "fully", "type": "content", "chapter": "본문", "title": "찬 장",
            "rows": [[{"kind": "table", "name": "long"}]]}
    app = {"id": "review", "type": "content", "chapter": "Appendix", "title": "부록",
           "rows": [[{"kind": "bullets", "items": ["부록"]}]]}
    out = build_pptx(d, {"chapters": ["본문", "Appendix"], "slides": [blank, full, app]}, tmp_path / "o.pptx")
    tr = json.loads(out.with_suffix(".trace.json").read_text(encoding="utf-8"))["slides"]
    ids = [v["id"] for _, v in sorted(tr.items(), key=lambda kv: int(kv[0]))]
    assert ids == ["fully", "blanky", "review"]
    keep = {**blank, "keep": True}
    out2 = build_pptx(d, {"chapters": ["본문", "Appendix"], "slides": [keep, full, app]}, tmp_path / "o2.pptx")
    tr2 = json.loads(out2.with_suffix(".trace.json").read_text(encoding="utf-8"))["slides"]
    assert [v["id"] for _, v in sorted(tr2.items(), key=lambda kv: int(kv[0]))][0] == "blanky"
