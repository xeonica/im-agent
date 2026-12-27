"""새 기본 디자인(기준 레이아웃 19종) 출력: 숫자 대조 통과 · 회사명 0 · 파일 못 읽으면 예전 디자인."""
import json
import shutil
import zipfile
from pathlib import Path

import pytest
from pptx import Presentation

from imagent import cli
from imagent.render import layout_deck

ROOT = Path(__file__).resolve().parents[1]


def _run(tmp_path, deal="demo_op_office", **kw):
    kw.setdefault("design", "layout")
    folder = tmp_path / deal
    shutil.copytree(ROOT / "deals" / deal, folder)
    for p in (folder / "out").glob("*") if (folder / "out").exists() else []:
        if p.is_file():
            p.unlink()
    return folder, cli.run(folder, None, None, None, offline=True, collect_data=False, log=lambda *a: None, **kw)


def test_layout_file_is_clean():
    p = layout_deck.layout_path()
    assert p.exists()
    with zipfile.ZipFile(p) as z:
        assert not [n for n in z.namelist() if n.startswith("ppt/media/")]
        app = z.read("docProps/app.xml").decode()
        assert "<Slides>19</Slides>" in app
        core = z.read("docProps/core.xml").decode()
        assert "<dc:creator></dc:creator>" in core or "<dc:creator/>" in core
    assert len(Presentation(str(p)).slides) == 19


def test_default_design_is_layout_and_numbers_match(tmp_path):
    folder, res = _run(tmp_path)
    rep = res["check"]
    assert rep["pass"], {k: rep[k][:5] for k in ("lost", "mismatch", "unexplained")}
    prs = Presentation(str(res["pptx"]))
    assert prs.slide_width == Presentation(str(layout_deck.layout_path())).slide_width
    memo = (folder / "out" / "review.md").read_text(encoding="utf-8")
    assert "기준 레이아웃 디자인" in memo
    lr = res["layout_check"]
    assert lr is not None and not lr["brand_hits"] and not lr["meta_hits"]
    tr = json.loads(Path(res["pptx"]).with_suffix(".trace.json").read_text(encoding="utf-8"))
    assert len(tr["slides"]) == len(prs.slides)
    assert not list((folder / "out").glob("*.classic.*"))


def test_classic_design_option(tmp_path):
    _folder, res = _run(tmp_path, design="classic")
    assert res["check"]["pass"]
    assert res["layout_check"] is None
    assert Presentation(str(res["pptx"])).slide_width == 12192000


def test_missing_layout_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(layout_deck, "LAYOUT_FILE", tmp_path / "없음.pptx")
    folder, res = _run(tmp_path)
    assert res["check"]["pass"]
    assert Presentation(str(res["pptx"])).slide_width == 12192000
    memo = (folder / "out" / "review.md").read_text(encoding="utf-8")
    assert "레이아웃 파일을 못 읽어 예전 디자인으로" in memo


def test_layout_file_can_be_swapped(tmp_path, monkeypatch):
    """사용자가 고친 레이아웃 파일(같은 도형 이름)을 환경변수·설정 한 곳으로 바꿔 끼울 수 있다."""
    alt = tmp_path / "edited.pptx"
    prs = Presentation(str(layout_deck.layout_path()))
    prs.core_properties.title = "edited"
    prs.save(str(alt))
    monkeypatch.setattr(layout_deck, "LAYOUT_FILE", alt)
    folder, res = _run(tmp_path)
    assert res["check"]["pass"]
    tr = json.loads(Path(res["pptx"]).with_suffix(".trace.json").read_text(encoding="utf-8"))
    assert tr["design"]["layout"] == "edited.pptx"


def test_pictures_survive_new_design(tmp_path):
    """위치도·사진이 새 디자인에서도 남아야 한다(로고 지우기가 장의 그림까지 지우면 안 됨)."""
    from PIL import Image
    from imagent.deal import Deal
    from imagent.facts import Fact, Source
    folder = tmp_path / "demo_op_office"
    shutil.copytree(ROOT / "deals" / "demo_op_office", folder)
    (folder / "assets").mkdir(exist_ok=True)
    Image.new("RGB", (800, 500), (90, 140, 200)).save(folder / "assets" / "location_panel.png")
    d = Deal.load(folder / "deal.json")
    d.add_source(Source(id="API_IMG", title="시험 그림", method="api"))
    d.set("images.location_map", Fact("assets/location_panel.png", None, "API_IMG", None, "api"))
    d.save()
    res = cli.run(folder, None, None, None, offline=True, collect_data=False, log=lambda *a: None, design="layout")
    assert res["check"]["pass"], res["check"]["lost"][:5]
    assert res.get("layout_check"), "새 디자인으로 나와야 함(예전 디자인으로 돌아가면 안 됨)"
    prs = Presentation(str(folder / "out" / "IM.pptx"))
    assert any(sh.shape_type == 13 for s in prs.slides for sh in s.shapes)
