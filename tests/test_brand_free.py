"""결과물·저장소에 회사명이 남지 않는지(사용자 요구: 디자인 고도화 시 회사명을 뺄 것). 회사명은 입력할 때만."""
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

from pptx import Presentation

from imagent import cli

ROOT = Path(__file__).resolve().parents[1]
RX = re.compile("\ud0dc\uc131|" + "tae" + "sung", re.I)          # 이 파일에도 글자 그대로 쓰지 않음
# 회사명을 찾아 지우는 코드와, 지워지는지 시험하는 가짜 템플릿만 예외
ALLOWED = {"imagent/render/tpl_fill.py", "imagent/render/tpl_check.py", "tests/test_tpl_fill.py"}


def _zip_hits(path):
    z = zipfile.ZipFile(path)
    return [n for n in z.namelist() if RX.search(z.read(n).decode("utf-8", "ignore"))]


def _footers(pptx, name):
    """바닥글: '[회사명  ·  ]프로젝트명 투자제안서' (표지 부제 '… 투자제안서' 는 프로젝트명이 없어 빠진다)."""
    out = []
    for s in Presentation(str(pptx)).slides:     # 새 디자인은 바닥글이 슬라이드 레이아웃에 있다
        for sh in list(s.shapes) + list(s.slide_layout.shapes):
            if sh.has_text_frame and sh.text_frame.text.endswith(f"{name} 투자제안서"):
                out.append(sh.text_frame.text)
    return out


def _run(tmp_path, **kw):
    d = tmp_path / "op"
    shutil.copytree(ROOT / "deals" / "demo_op_office", d, ignore=shutil.ignore_patterns("out"))
    m = json.loads((d / "deal.json").read_text(encoding="utf-8"))["meta"]
    kw.setdefault("design", "layout")            # 기본 출력(새 디자인)으로 시험
    return cli.run(d, m.get("address"), m.get("name"), m.get("sector"), collect_data=False,
                   log=lambda *a: None, **kw), m


def test_outputs_have_no_company_by_default(tmp_path):
    res, m = _run(tmp_path, lang="en", summary=True)
    files = [res["pptx"], res["xlsx"], res["english_pptx"], res["summary_pptx"],
             Path(res["pptx"]).parent / "review.md"]
    for f in files:
        assert Path(f).exists(), f
        if str(f).endswith((".pptx", ".xlsx")):
            assert _zip_hits(f) == [], f      # 본문·마스터·노트·테마·차트 데이터 전부
        else:
            assert not RX.search(Path(f).read_text(encoding="utf-8")), f
    foot = _footers(res["pptx"], m["name"])
    assert foot and all(t == f"{m['name']} 투자제안서" for t in foot)
    texts = [sh.text_frame.text for s in Presentation(str(res["pptx"])).slides for sh in s.shapes if sh.has_text_frame]
    assert any(t.startswith("본 자료는 ") and "공개자료를 바탕으로 작성한 초안" in t for t in texts)


def test_company_shows_only_when_given(tmp_path):
    res, m = _run(tmp_path, company="가나다자산운용", company_en="Ganada AM")
    foot = _footers(res["pptx"], m["name"])
    assert foot and all(t == f"가나다자산운용  ·  {m['name']} 투자제안서" for t in foot)
    allt = " ".join(sh.text_frame.text for s in Presentation(str(res["pptx"])).slides for sh in s.shapes
                    if sh.has_text_frame)
    assert "Ganada AM" in allt and "GANADA AM" in allt


def test_repo_has_no_company_name():
    files = subprocess.run(["git", "-c", "core.quotepath=false", "ls-files"], cwd=ROOT, capture_output=True,
                           text=True).stdout.split("\n")
    if not any(files):
        return                                  # git 없이 받은 사본
    bad = []
    for f in filter(None, files):
        if f in ALLOWED:
            continue
        if RX.search(f):
            bad.append(f)
            continue
        p = ROOT / f
        if not p.is_file():
            continue
        if f.endswith((".pptx", ".xlsx")):
            if _zip_hits(p):
                bad.append(f)
            continue
        try:
            txt = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if RX.search(txt):
            bad.append(f)
    assert bad == []
