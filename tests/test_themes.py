"""디자인 테마: 고를 수 있고, 어느 테마든 숫자 대조가 그대로 통과하며, 원본 템플릿·로고는 저장소에 없다."""
import json
import shutil
from pathlib import Path

import pytest
from pptx import Presentation

from imagent import cli
from imagent.render.themes import DEFAULT, THEMES, get_theme, list_themes

ROOT = Path(__file__).resolve().parents[1]


def test_default_is_velora_and_unknown_theme_errors():
    assert DEFAULT == "velora" and get_theme(None).name == "velora"
    with pytest.raises(ValueError, match="고를 수 있는 테마"):
        get_theme("없는테마")
    ids = [t["id"] for t in list_themes()]
    assert ids[0] == "velora" and {"velora_photo", "navy", "forest", "mono"} <= set(ids)


def test_presets_cover_all_header_and_cover_kinds():
    assert {t.header for t in THEMES.values()} == {"tabs", "bar"}
    assert {t.cover for t in THEMES.values()} == {"dark", "photo", "panel"}


def test_cli_rejects_unknown_theme_before_collecting(tmp_path):
    with pytest.raises(ValueError):
        cli.run(tmp_path / "d", "서울특별시 중구 세종대로 110", "x", "op_office", offline=True, theme="nope")
    assert not (tmp_path / "d").exists()


@pytest.mark.parametrize("theme", ["velora", "velora_photo", "navy", "mono"])
def test_every_theme_passes_number_check(tmp_path, theme):
    src = ROOT / "deals" / "demo_op_office"
    d = tmp_path / "deal"
    shutil.copytree(src, d, ignore=shutil.ignore_patterns("out"))
    m = json.loads((d / "deal.json").read_text(encoding="utf-8"))["meta"]
    res = cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False,
                  log=lambda *a: None, theme=theme)
    assert res["check"]["pass"], res["check"]
    prs = Presentation(res["pptx"])
    assert len(prs.slides) > 10
    assert json.loads((d / "deal.json").read_text(encoding="utf-8"))["meta"]["theme"] == theme


def test_no_template_files_or_logo_in_repo():
    """템플릿 원본(pptx)·로고는 저장소에 올리지 않는다. 디자인 값만 코드(themes.py)에 있다.
    예외: 새 기본 디자인의 기준 레이아웃(imagent/layouts/base19.pptx). 회사명·로고·사진이 없는 파일로,
    사용자가 공개 저장소에 올리기로 함(2026-12-27). 그 파일이 깨끗한지는 test_layout_deck 이 본다."""
    import subprocess
    try:
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git 저장소가 아님")
    allowed = {"imagent/layouts/base19.pptx"}
    assert [f for f in files if f.lower().endswith((".pptx", ".potx", ".pptm")) and f not in allowed] == []
