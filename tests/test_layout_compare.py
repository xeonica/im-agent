"""배치 비교 도구(디자인 D6): 렌더링 없이 이미지 칸 요약·점수만 확인."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import layout_compare as L  # noqa: E402


def _img(boxes):
    im = Image.new("RGB", (320, 180), "white")
    d = ImageDraw.Draw(im)
    for b in boxes:
        d.rectangle(b, fill="black")
    return im


def test_same_layout_scores_one_and_different_lower():
    a = L.ink_grid(_img([(0, 0, 320, 20), (20, 40, 150, 170)]))
    b = L.ink_grid(_img([(0, 0, 320, 20), (20, 40, 150, 170)]))
    c = L.ink_grid(_img([(170, 40, 310, 170)]))
    assert L.layout_score(a, b) == 1.0
    assert L.layout_score(a, c) < 0.5


def test_compare_picks_best_reference():
    gen = [L.ink_grid(_img([(170, 40, 310, 170)]))]
    ref = [L.ink_grid(_img([(20, 40, 150, 170)])), L.ink_grid(_img([(165, 35, 315, 175)]))]
    r = L.compare(gen, ref)
    assert r[0]["ref"] == 2 and r[0]["score"] > 0.7
