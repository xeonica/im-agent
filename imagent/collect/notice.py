"""도시계획 고시문(PDF) 읽기 — 구역면적·용적률·건폐율·높이·세대수·고시번호를 후보로 뽑는다.

고시문 서식이 고시마다 달라서 자동 추출값은 모두 status="review"(사람 원문 대조)로 넣고,
쪽 번호와 앞뒤 문맥을 note 에 남긴다. 후보가 여러 개면 규칙으로 하나를 고르고
나머지는 notice_candidates 표에 남겨 사람이 고를 수 있게 한다.
"""
from __future__ import annotations

import re
from pathlib import Path

from ..facts import Fact, Source

NUM = r"([\d,]+(?:\.\d+)?)"

PATTERNS = {
    # key: (정규식, 단위, 고르는 규칙)
    "zone_area_m2": (rf"(?:구역|촉진구역|정비구역|사업)?\s*면적\s*[:：]?\s*{NUM}\s*㎡", "㎡", "first"),
    "far_max_pct": (rf"용적률[^%\n]{{0,40}}?{NUM}\s*%\s*(?:이하|상한)?", "%", "max"),
    "far_base_pct": (rf"기준\s*용적률[^%\n]{{0,20}}?{NUM}\s*%", "%", "first"),
    "far_allowed_pct": (rf"허용\s*용적률[^%\n]{{0,20}}?{NUM}\s*%", "%", "first"),
    "bcr_max_pct": (rf"건폐율[^%\n]{{0,40}}?{NUM}\s*%", "%", "max"),
    "height_max_m": (rf"높이[^m\n]{{0,30}}?{NUM}\s*(?:m|ｍ|미터)", "m", "max"),
    "units_planned": (rf"{NUM}\s*세대", "세대", "max"),
    "residential_ratio_min_pct": (rf"주거[^%\n]{{0,30}}?{NUM}\s*%\s*이상", "%", "first"),
    "public_contribution_pct": (rf"(?:공공기여|기부채납)[^%\n]{{0,30}}?{NUM}\s*%", "%", "first"),
}
NOTICE_NO = re.compile(r"고시\s*제\s*(\d{4})\s*[-－]\s*(\d+)\s*호")
DATE = re.compile(r"(20\d{2})\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.?")


def pdf_pages(path: str | Path) -> list[str]:
    import pdfplumber
    with pdfplumber.open(str(path)) as pdf:
        return [(p.extract_text() or "") for p in pdf.pages]


def _num(s: str):
    t = s.replace(",", "")
    f = float(t)
    return int(f) if f.is_integer() and "." not in t else f


def extract(pages: list[str]) -> dict:
    """페이지 텍스트 목록 → {key: [후보...]}. 후보 = {value, page, context}."""
    out: dict[str, list] = {k: [] for k in PATTERNS}
    out["notice_no"], out["notice_date"] = [], []
    for pi, text in enumerate(pages, 1):
        flat = re.sub(r"[ \t]+", " ", text)
        for k, (pat, unit, _) in PATTERNS.items():
            for m in re.finditer(pat, flat):
                try:
                    v = _num(m.group(1))
                except ValueError:
                    continue
                if unit == "%" and not (0 < v <= 2000):
                    continue
                ctx = flat[max(0, m.start() - 30): m.end() + 20].replace("\n", " ")
                out[k].append({"value": v, "page": pi, "context": ctx.strip()})
        for m in NOTICE_NO.finditer(flat):
            out["notice_no"].append({"value": f"{m.group(1)}-{m.group(2)}호", "page": pi,
                                     "context": flat[max(0, m.start() - 20): m.end() + 10].strip()})
        if pi <= 2:
            for m in DATE.finditer(flat):
                out["notice_date"].append({"value": f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}",
                                           "page": pi, "context": m.group(0)})
    return out


def pick(key: str, cands: list[dict]):
    if not cands:
        return None
    rule = PATTERNS.get(key, (None, None, "first"))[2]
    if rule == "max":
        return max(cands, key=lambda c: c["value"])
    return cands[0]


def apply_to_deal(deal, cands: dict, source: Source, prefix: str = "planning") -> list[str]:
    """후보를 deal 에 넣는다(모두 review). 넣은 경로 목록을 돌려준다."""
    deal.add_source(source)
    put = []
    units = {k: v[1] for k, v in PATTERNS.items()}
    for k, lst in cands.items():
        best = pick(k, lst)
        path = f"{prefix}.{k}"
        if best is None:
            if deal.get(path).is_blank:
                deal.set(path, Fact.blank(unit=units.get(k), note="고시문에서 찾지 못함"))
            continue
        others = len(lst) - 1
        note = f"고시문 p.{best['page']} 자동 추출: “{best['context'][:60]}”"
        if others:
            note += f" (다른 후보 {others}개, notice_candidates 표 참조)"
        deal.set(path, Fact(value=best["value"], unit=units.get(k), source_id=source.id,
                            as_of=source.as_of, method="document", status="review", note=note))
        put.append(path)
    rows = []
    for k, lst in cands.items():
        for c in lst[:12]:
            rows.append({"key": k, "value": Fact(value=c["value"], unit=units.get(k), source_id=source.id,
                                                 method="document", status="review"),
                         "page": str(c["page"]), "context": c["context"][:70]})
    deal.set_table("notice_candidates", "고시문 자동 추출 후보", [
        {"key": "key", "label": "항목"}, {"key": "value", "label": "값"},
        {"key": "page", "label": "쪽"}, {"key": "context", "label": "문맥", "w": 4}], rows,
        source_id=source.id, note="사람이 원문과 대조해 확정")
    return put
