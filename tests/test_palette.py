"""색 지정(주 색상·강조 색상)과 개발 섹터별 수익 구조 장."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli  # noqa: E402
from imagent.render import palette, tpl_fill  # noqa: E402

Q = lambda *a: None  # noqa: E731


def test_resolve_presets_and_hex():
    assert palette.resolve(None) is None and palette.resolve("", "") is None
    p = palette.resolve("navy")
    assert p["primary"] == palette.PRESETS["navy"][0] and p["accent"] == palette.PRESETS["navy"][1]
    assert palette.resolve("네이비")["preset"] == "navy"
    q = palette.resolve("#123456", "abcdef")
    assert q == {"primary": "123456", "accent": "ABCDEF", "preset": None}
    with pytest.raises(ValueError):
        palette.resolve("not-a-colour")


def test_light_primary_is_darkened_for_white_text():
    base = {"dk1": "2E2A29", "lt1": "FFFFFF", "dk2": "3E3A39", "lt2": "F3F1EF", "accent1": "3E3A39",
            "accent2": "FFB718", "accent3": "8A8584", "accent4": "BDB8B5", "accent5": "D99500", "accent6": "C9C4C1"}
    sc, notes = palette.scheme_for(base, "FFE066", "1E4E8C")
    assert palette.contrast(sc["accent1"], "FFFFFF") >= 4.5 and notes
    assert sc["accent2"] == "1E4E8C"


def test_apply_changes_theme_only(tmp_path):
    src = ROOT / "imagent" / "layouts" / "base19.pptx"
    prs = Presentation(str(src))
    before = [s.shapes.title.text if s.shapes.title is not None else "" for s in prs.slides]
    r = palette.apply(prs, palette.resolve("green"))
    out = tmp_path / "g.pptx"
    prs.save(str(out))
    p2 = Presentation(str(out))
    tc = tpl_fill._theme_colors(p2)
    assert tc["accent1"] == palette.PRESETS["green"][0] and tc["accent2"] == palette.PRESETS["green"][1]
    assert [s.shapes.title.text if s.shapes.title is not None else "" for s in p2.slides] == before
    assert r["backgrounds"] >= 1          # 표지 배경도 주 색상으로


def _copy(tmp_path, name):
    d = tmp_path / name
    shutil.copytree(ROOT / "deals" / name, d, ignore=shutil.ignore_patterns("out", "cache"))
    return d


def _texts(pptx):
    return [[sh.text_frame.text for sh in s.shapes if getattr(sh, "has_text_frame", False) and sh.has_text_frame]
            for s in Presentation(str(pptx)).slides]


def test_office_dev_color_and_revenue_split(tmp_path):
    d = _copy(tmp_path, "demo_office_dev")
    res = cli.run(d, None, None, None, offline=True, collect_data=False, log=Q, color="navy", design="layout")
    assert res["check"]["pass"]
    prs = Presentation(str(res["pptx"]))
    assert tpl_fill._theme_colors(prs)["accent1"] == palette.PRESETS["navy"][0]
    pages = _texts(res["pptx"])
    rev = [p for p in pages if "수익 구조" in p and any(t.startswith("총수입") for t in p)]
    assert rev, "수익 구조 장이 없음"
    flat = " ".join(rev[0])
    assert "매각수입" in flat and "운영 NOI" in flat and "주거 분양수입" not in flat
    assert "색 지정" in (d / "out" / "review.md").read_text(encoding="utf-8")
    # 서버 make_im 결과(design.colors)가 읽는 색 지정 결과가 deal.json 에 남아야 함
    from imagent.deal import Deal
    pr = Deal.load(d / "deal.json").meta.get("palette_result")
    assert pr and pr["primary"] == palette.PRESETS["navy"][0] and pr["accent"] == palette.PRESETS["navy"][1]


def test_datacenter_revenue_has_no_blank_residential_cards(tmp_path):
    d = _copy(tmp_path, "demo_dc")
    res = cli.run(d, None, None, None, offline=True, collect_data=False, log=Q, design="layout")
    assert res["check"]["pass"]
    rev = [p for p in _texts(res["pptx"]) if "수익 구조" in p and any(t.startswith("총수입") for t in p)]
    flat = " ".join(rev[0])
    assert "주거 분양수입" not in flat and "해당 없음" in flat and "[ ]" not in flat


def test_senior_revenue_cards(tmp_path):
    d = tmp_path / "senior"
    shutil.copytree(ROOT / "deals" / "demo_dev_logistics", d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    a = yaml.safe_load((d / "assumptions.yaml").read_text(encoding="utf-8"))
    a["assumptions"].update({"senior_units": 100, "unit_excl_py": 20, "deposit_ppy": 5000, "move_in_pct": 90,
                             "comm_area_py": 200, "comm_price_ppy": 3000, "mgmt_fee_month": 100, "meal_fee_month": 50,
                             "fee_growth_pct": 2, "labor_pct": 40, "food_cost_pct": 60, "other_opex_pct": 20,
                             "exit_cap_pct": 5})
    (d / "assumptions.yaml").write_text(yaml.safe_dump(a, allow_unicode=True), encoding="utf-8")
    res = cli.run(d, "서울특별시 중구 가상로 9", None, "dev_senior_housing", collect_data=False, log=Q, design="layout")
    assert res["check"]["pass"]
    rev = [p for p in _texts(res["pptx"]) if "수익 구조" in p and any(t.startswith("총수입") for t in p)]
    flat = " ".join(rev[0])
    assert "입주 보증금" in flat and "근생 분양" in flat and "주거 분양수입" not in flat
    assert "건물 매각가" in flat and "승계 보증금" in flat


def test_fix_contrast_light_box_white_text():
    """연회색 상자 위 흰 글자는 본문색으로 바뀌고, 진한 상자 위 흰 글자는 그대로."""
    from pptx import Presentation
    from pptx.util import Emu
    from lxml import etree
    from imagent.render import palette
    prs = Presentation(str(ROOT / "imagent" / "layouts" / "base19.pptx"))
    s = prs.slides.add_slide(prs.slide_layouts[-1])

    def box(x, fill):
        r = s.shapes.add_shape(1, Emu(x), Emu(1000000), Emu(2000000), Emu(800000))
        r.fill.solid()
        r.fill.fore_color.rgb = __import__("pptx").dml.color.RGBColor.from_string(fill)
        t = s.shapes.add_textbox(Emu(x + 200000), Emu(1200000), Emu(1600000), Emu(400000))
        run = t.text_frame.paragraphs[0].add_run()
        run.text = "글자"
        run.font.color.rgb = __import__("pptx").dml.color.RGBColor.from_string("FFFFFF")
        return run
    light = box(500000, "B5B8BD")
    dark = box(4000000, "1F3A5F")
    n = palette.fix_contrast(prs)
    assert n >= 1
    q = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    assert light._r.find(f"{q}rPr/{q}solidFill/{q}schemeClr").get("val") == "tx1"
    assert dark._r.find(f"{q}rPr/{q}solidFill/{q}srgbClr").get("val") == "FFFFFF"
