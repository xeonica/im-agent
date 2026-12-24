import re
from pathlib import Path

from imagent.i18n import Translator, glossary
from imagent.fmt import _TOKEN


def test_glossary_keeps_template_tokens():
    g = glossary("en")
    assert len(g) > 500
    for ko, en in g.items():
        assert sorted(_TOKEN.findall(ko)) == sorted(_TOKEN.findall(en)), ko
        assert not re.search(r"[가-힣]", en), en


def test_translator_whole_string_and_patterns():
    tr = Translator("en")
    assert tr(" 투자 요약 ") == " Executive Summary "
    assert tr("3년차") == "Year 3" and tr("5년") == "5 yrs"
    assert tr("(단위 : 억원, %)") == "(Unit: KRW 100m, %)"
    assert tr("매입 비용 (계속)") == "Acquisition Cost (cont.)"
    assert tr("임대율 −5%p") == "Occupancy −5%p"
    assert tr("없는 문장입니다") == "없는 문장입니다" and "없는 문장입니다" in tr.missed
    assert Translator("ko")("투자 요약") == "투자 요약"


def test_english_im_same_numbers(tmp_path):
    import json, shutil
    from imagent import cli
    src = Path(__file__).resolve().parents[1] / "deals" / "demo_op_office"
    d = tmp_path / "op"
    shutil.copytree(src, d, ignore=shutil.ignore_patterns("out"))
    m = json.loads((d / "deal.json").read_text(encoding="utf-8"))["meta"]
    res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False,
                  log=lambda *a: None, lang="en")
    e = res["check"]["english"]
    assert res["english_pptx"].exists()
    assert e["pass"] and e["values_checked"] == res["check"]["values_checked"]
    from imagent.render.versions import slide_texts
    txt = " ".join(t for sl in slide_texts(res["english_pptx"]) for t in sl["texts"])
    assert "Executive Summary" in txt or "Investment Highlights" in txt
