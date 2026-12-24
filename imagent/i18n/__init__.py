"""같은 숫자로 영문 IM 을 만들기 위한 고정 문구 번역.

- 번역은 문장 '통째' 일치만 한다(앞뒤 공백은 그대로 둠). 문구 안의 {경로} 토큰은 그대로 두므로
  숫자는 한국어판과 똑같은 모델 값이 들어간다.
- 용어집에 없는 문구는 한국어 그대로 남긴다(검토 메모에 '번역 안 된 문구' 개수로 표시).
- 용어집: en_short.tsv(제목·표 머리글), en_long.tsv(헤드라인·각주). 탭으로 구분한 두 열.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).parent
LANGS = ("ko", "en")
_HANGUL = re.compile(r"[가-힣]")

# 뒤에 붙는 꼬리 문구(표 이어짐 등)와 단위 표기
_PATTERNS = [
    (re.compile(r"^(.*) \(계속\)$"), "{0} (cont.)"),
    (re.compile(r"^(\d+)년차$"), "Year {0}"),
    (re.compile(r"^(\d+)년차 \(매각 기준\)$"), "Year {0} (exit basis)"),
    (re.compile(r"^(\d+)년$"), "{0} yrs"),
    (re.compile(r"^(\d+)개월$"), "{0} months"),
    (re.compile(r"^출처: (.+)$"), "Source: {0}"),
    (re.compile(r"^추정 — 확인 필요: (.+)$"), "Estimate — to verify: {0}"),
    (re.compile(r"^(.+)  ·$"), "{0}  ·"),
    (re.compile(r"^임대율 ([−+-].+)$"), "Occupancy {0}"),
    (re.compile(r"^임대료 ([−+-].+)$"), "Rent {0}"),
    (re.compile(r"^분양가 ([−+-].+)$"), "Sale price {0}"),
    (re.compile(r"^분양률 ([−+-].+)$"), "Sales rate {0}"),
    (re.compile(r"^공사비 ([−+-].+)$"), "Construction cost {0}"),
    (re.compile(r"^공기 ([−+-].+)$"), "Schedule {0}"),
    (re.compile(r"^금리 ([−+-].+)$"), "Rate {0}"),
    (re.compile(r"^매각 Cap ([−+-].+)$"), "Exit cap {0}"),
    (re.compile(r"^\(단위 : (.+)\)$"), "(Unit: {0})", "units"),
    (re.compile(r"^(.*) 투자제안서$"), "{0} Investment Memorandum"),
    (re.compile(r"^표 없음: (.+)$"), "No table: {0}"),
]
UNITS = {"억원": "KRW 100m", "만원": "KRW 10k", "원": "KRW", "백만원": "KRW m", "평": "py", "개월": "months",
         "년": "yrs", "배": "x", "건": "deals", "층": "floors", "세대": "units", "명": "persons", "개": "count",
         "점": "pts", "원/평/월": "KRW/py/month", "원/평": "KRW/py", "만원/평": "KRW 10k/py", "실": "keys",
         "백만원/실": "KRW m/key", "억원/MW": "KRW 100m/MW", "원/kW/월": "KRW/kW/month", "가구": "households",
         "개발": "Development", "실물": "Acquisition", "필지": "parcels"}


@lru_cache(maxsize=None)
def glossary(lang: str = "en") -> dict[str, str]:
    if lang not in LANGS:
        raise ValueError(f"lang 은 {LANGS} 중 하나: {lang}")
    if lang == "ko":
        return {}
    out: dict[str, str] = {}
    for name in ("en_short.tsv", "en_long.tsv"):
        for line in (HERE / name).read_text(encoding="utf-8").splitlines():
            if "\t" in line and not line.startswith("#"):
                ko, en = line.split("\t", 1)
                out[ko.strip()] = en.strip()
    return out


class Translator:
    def __init__(self, lang: str | None = None, extra: dict[str, str] | None = None):
        self.lang = lang or "ko"
        self.table = {**glossary(self.lang), **(extra or {})} if self.lang != "ko" else {}
        self.missed: set[str] = set()

    @property
    def on(self) -> bool:
        return self.lang != "ko"

    def __call__(self, text):
        if not self.on or not isinstance(text, str) or not text.strip():
            return text
        core = text.strip()
        hit = self._lookup(core)
        if hit is None:
            if _HANGUL.search(core):
                self.missed.add(core)
            return text
        lead = text[:len(text) - len(text.lstrip())]
        tail = text[len(text.rstrip()):]
        return lead + hit + tail

    def _lookup(self, core: str):
        if core in self.table:
            return self.table[core]
        for rx, fmt, *kind in _PATTERNS:
            m = rx.match(core)
            if m:
                inner = m.group(1)
                if kind:                       # 단위 목록: "억원, %" → "KRW 100m, %"
                    return fmt.format(", ".join(UNITS.get(u.strip(), u.strip()) for u in inner.split(",")))
                if inner.isdigit():
                    return fmt.format(inner)
                return fmt.format(self._lookup(inner) or inner)
        return None

