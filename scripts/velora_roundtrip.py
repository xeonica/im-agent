"""1단계 통과 시험: VELORA B-2 IM 을 가져와 딜 파일·아웃라인으로 옮기고 다시 PPT 로 만든 뒤,
원본에 있던 숫자가 새 PPT 에 빠짐없이 다시 나오는지 대조한다.

사용: python scripts/velora_roundtrip.py <원본.pptx> [출력폴더]
"""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml
from imagent.facts import Source
from imagent.importer import import_im, read_slides
from imagent.render.pptx_builder import build_pptx
from imagent.render.check import pptx_numbers
from imagent.slide_types import validate_outline

CHAPTERS = ["투자 요약", "사업·입지", "도시계획", "건축·MD", "시장·임대", "사업비·제도", "투자구조·배당", "성과·리스크"]
RANGES = [(4, 5, 0), (6, 8, 1), (9, 12, 2), (13, 19, 3), (20, 25, 4), (26, 33, 5), (34, 41, 6), (42, 49, 7)]


def chapter_map():
    m = {}
    for a, b, i in RANGES:
        for n in range(a, b + 1):
            m[n] = CHAPTERS[i]
    for n in (50, 51, 52):
        m[n] = "Appendix"
    return m


def main(src, outdir):
    outdir = Path(outdir)
    source = Source(id="VELORA_B2", title="VELORA OFFICE IM 최종 B-2안 (Google Slides)", publisher="부동산개발캡스톤디자인 팀",
                    as_of="2026-11-30", method="document", note="사용자 Drive 원본, 52장")
    deal, outline, slides = import_im(src, "velora_b2_import", source, chapter_map(), CHAPTERS,
                                      name="VELORA OFFICE (가져온 IM)", sector="mixed_use")
    errs = validate_outline(outline) + deal.validate()
    deal.save(outdir / "deal_imported.json")
    (outdir / "outline_imported.yaml").write_text(yaml.safe_dump(outline, allow_unicode=True, sort_keys=False), encoding="utf-8")
    out = build_pptx(deal, outline, outdir / "velora_regenerated.pptx")
    orig = Counter(pptx_numbers(src, skip_nav=True))
    regen = Counter(pptx_numbers(out))
    missing = {k: v - regen.get(k, 0) for k, v in orig.items() if regen.get(k, 0) < v}
    report = {"slides_original": len(slides), "slides_regenerated": len(outline["slides"]),
              "numbers_original": sum(orig.values()), "numbers_missing": sum(missing.values()),
              "missing_examples": dict(list(missing.items())[:30]), "schema_errors": errs,
              "tables": len(deal.tables), "facts": sum(1 for _ in deal.iter_facts()),
              "pass": not missing and not errs}
    (outdir / "velora_roundtrip_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return report


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ROOT / "out" / "velora")
