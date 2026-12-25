"""만든 IM 장을 이미지로 그려 참고 양식(예: 태성 템플릿)의 장과 배치를 자동 비교한다(디자인 D6).

사용: python3 scripts/layout_compare.py out/IM.pptx 참고양식.pptx [--out 보고서.md] [--min 0.75]
- 두 파일을 LibreOffice 로 PDF → PNG(저해상도)로 바꾼 뒤, 장마다 잉크(글자·도형) 분포를 12×8 칸으로 요약한다.
- 만든 장마다 참고 양식에서 가장 비슷한 장을 찾아 점수(0~1)를 매기고, 점수가 낮은 장을 목록으로 낸다.
- 참고 양식 파일은 저장소에 올리지 않는다(경로만 인자로 받음). 결과 보고서에도 양식의 글은 옮기지 않는다.
필요: soffice(LibreOffice), pdftoppm(poppler). Pillow 는 python-pptx 의존성으로 이미 설치됨.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

GRID_W, GRID_H = 12, 8          # 배치 요약 칸 수(가로×세로)
INK_ON = 0.06                   # 칸 평균 잉크가 이 값을 넘으면 '채워진 칸'(분석 기본값)
MIN_SCORE = 0.55                # 이보다 낮으면 '양식과 배치가 다름'으로 표시(분석 기본값, 빈 양식 기준 평균 0.6 안팎)


def ink_grid(img: Image.Image, gw: int = GRID_W, gh: int = GRID_H) -> list[float]:
    """장 이미지 → 칸별 평균 잉크(0=흰 바탕, 1=검정). 배경색이 흰색이 아니어도 가장 흔한 색을 바탕으로 본다."""
    g = img.convert("L").resize((gw * 8, gh * 8))
    px = g.tobytes()
    hist = g.histogram()
    bg = max(range(256), key=lambda i: hist[i])
    w = gw * 8
    out = []
    for cy in range(gh):
        for cx in range(gw):
            tot = 0
            for y in range(cy * 8, cy * 8 + 8):
                row = y * w
                for x in range(cx * 8, cx * 8 + 8):
                    tot += abs(px[row + x] - bg)
            out.append(tot / (64 * 255))
    return out


def layout_score(a: list[float], b: list[float]) -> float:
    """두 칸 요약의 배치 유사도(0~1). 채워진 칸의 겹침(Jaccard)과 잉크 분포 차이를 반반 섞는다."""
    on_a = {i for i, v in enumerate(a) if v > INK_ON}
    on_b = {i for i, v in enumerate(b) if v > INK_ON}
    union = on_a | on_b
    jac = len(on_a & on_b) / len(union) if union else 1.0
    sa, sb = sum(a) or 1.0, sum(b) or 1.0
    dist = sum(abs(x / sa - y / sb) for x, y in zip(a, b)) / 2       # 0(같음)~1(전혀 다름)
    return round(0.5 * jac + 0.5 * (1 - dist), 4)


def density(a: list[float]) -> float:
    return round(sum(a) / len(a), 4)


def render(pptx: Path, work: Path, dpi: int = 24) -> list[Path]:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice or not shutil.which("pdftoppm"):
        raise SystemExit("soffice 와 pdftoppm 이 필요합니다.")
    work.mkdir(parents=True, exist_ok=True)
    subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(work), str(pptx)],
                   check=True, capture_output=True, timeout=600)
    pdf = work / (pptx.stem + ".pdf")
    subprocess.run(["pdftoppm", "-r", str(dpi), "-png", str(pdf), str(work / "p")], check=True, timeout=600)
    return sorted(work.glob("p-*.png"), key=lambda p: int(p.stem.split("-")[-1]))


def compare(gen: list[list[float]], ref: list[list[float]]) -> list[dict]:
    rows = []
    for i, g in enumerate(gen, 1):
        best = max(range(len(ref)), key=lambda j: layout_score(g, ref[j])) if ref else None
        rows.append({"slide": i, "ref": None if best is None else best + 1,
                     "score": 0.0 if best is None else layout_score(g, ref[best]),
                     "density": density(g), "ref_density": None if best is None else density(ref[best])})
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("im")
    ap.add_argument("reference")
    ap.add_argument("--out")
    ap.add_argument("--min", type=float, default=MIN_SCORE)
    ap.add_argument("--skip", type=int, default=3, help="앞쪽 표지·고지·목차 장 수(비교에서 뺌)")
    a = ap.parse_args(argv)
    im, ref = Path(a.im), Path(a.reference)
    with tempfile.TemporaryDirectory() as td:
        g = [ink_grid(Image.open(p)) for p in render(im, Path(td) / "gen")]
        r = [ink_grid(Image.open(p)) for p in render(ref, Path(td) / "ref")]
    trace = im.with_suffix(".trace.json")
    ids = {}
    if trace.exists():
        ids = {int(k): v.get("id") for k, v in json.loads(trace.read_text(encoding="utf-8"))["slides"].items()}
    rows = [x for x in compare(g, r) if x["slide"] > a.skip]
    low = [x for x in rows if x["score"] < a.min]
    avg = round(sum(x["score"] for x in rows) / len(rows), 3) if rows else 0.0
    lines = [f"# 배치 비교: {im.name} ↔ 참고 양식({len(r)}장)", "",
             f"- 비교 장 {len(rows)}개, 평균 점수 {avg}, 기준 {a.min} 미만 {len(low)}개", "",
             "| 장 | id | 가장 비슷한 양식 장 | 점수 | 잉크 밀도(만든 장/양식) |", "|---|---|---|---|---|"]
    for x in sorted(rows, key=lambda x: x["score"]):
        lines.append(f"| {x['slide']} | {ids.get(x['slide'], '')} | {x['ref']} | {x['score']:.3f} | "
                     f"{x['density']:.3f}/{x['ref_density']:.3f} |")
    text = "\n".join(lines) + "\n"
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return {"avg": avg, "low": low, "rows": rows}


if __name__ == "__main__":
    main()
