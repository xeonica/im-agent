"""숫자 표기와 문구 템플릿.

템플릿 예: "총사업비 {cost.tdc}억 원, YoC {returns.yoc_pct:.2f}%"
- {경로} 는 deal.facts 경로, {경로:형식} 으로 파이썬 형식 지정.
- 값이 빈칸이면 BLANK 표시("[확인 필요]")가 들어가고 검토 대상으로 기록된다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .facts import Fact

BLANK = "[ ]"
_TOKEN = re.compile(r"\{([a-zA-Z0-9_.\[\]]+)(?::([^}]*))?\}")

DEFAULT_SPEC = {"억원": ",.1f", "%": ".2f", "%p": ".2f", "㎡": ",.2f", "평": ",.1f",
                "m": ",.1f", "세대": ",d", "대": ",d", "개": ",d", "층": "d", "원": ",.0f",
                "만원": ",.0f", "원/평": ",.0f", "원/㎡": ",.0f", "만원/평": ",.0f", "배": ".2f",
                "개월": "d", "년": "d", "필지": "d", "명": ",d", "석": ",d", "건": ",d", "만원/㎡": ",.1f",
                "실": ",d", "백만원/실": ",.1f", "억원/MW": ",.1f", "MW": ",.1f", "원/kW/월": ",.0f",
                "가구": ",d", "호": ",d", "세": ".1f", "점": ".1f"}


def format_value(value, unit: str | None = None, spec: str | None = None) -> str:
    if value is None:
        return BLANK
    if isinstance(value, bool):
        return "예" if value else "아니오"
    if isinstance(value, (int, float)):
        if spec == "raw":                      # 차트 값: PPT 안에 원래 숫자 그대로 저장됨
            return repr(float(value) + 0.0)       # -0.0 → 0.0(엑셀·JSON 왕복 때 부호가 사라져 대조가 틀어지지 않게)
        sp = spec or DEFAULT_SPEC.get(unit or "")
        if not spec and sp and sp.endswith("f") and unit != "배" and float(value).is_integer():
            # 정수 값은 소수점 없이(1086.00% → 1,086%, 180.0m → 180m)
            sp = ("," if "," in (DEFAULT_SPEC.get(unit or "") or "") or abs(value) >= 1000 else "") + ".0f"
        if sp is None:
            # 0.0 도 0 으로(엑셀 왕복 때 정수 0 이 되어 대조가 틀어지지 않게)
            sp = ",d" if isinstance(value, int) or float(value).is_integer() and (abs(value) >= 1000 or value == 0) else ",.2f"
        try:
            if sp.endswith("d"):
                out = format(int(round(value)), sp)
            else:
                out = format(float(value), sp)
        except (ValueError, TypeError):
            out = str(value)
        if out.startswith("-") and not any(ch in "123456789" for ch in out):
            out = out[1:]                      # -0.0 → 0.0
        return out
    return polish_note(str(value))


# 추정 근거·메모 글은 개발 메모 말투(…바꿀 것, …못 받음)를 IM 문장 끝맺음으로 바꿔 보여 준다
_NOTE_FIX = [
    (re.compile(r"(으로|로) 바꿀 것"), r"\1 갱신 필요"),
    (re.compile(r"바꿀 것"), "갱신 필요"),
    (re.compile(r"넣을 것"), "입력 필요"),
    (re.compile(r"확인할 것"), "확인 필요"),
    (re.compile(r"를 못 받음|을 못 받음|못 받음"), " 미확보"),
    (re.compile(r"이라 쓰지 않음|라 쓰지 않음"), "으로 미반영"),
    (re.compile(r"쓰지 않음"), "미반영"),
    (re.compile(r"쓰지 않고"), "반영하지 않고"),
    (re.compile(r"(으로|로) 봄(?=$|[ .,)—·])"), r"\1 가정"),
    (re.compile(r"못 나눠"), "구분할 수 없어"),
]


def polish_note(s: str) -> str:
    if not s or not any("\uac00" <= c <= "\ud7a3" for c in s):
        return s
    for rx, rep in _NOTE_FIX:
        s = rx.sub(rep, s)
    return s.replace("  미확보", " 미확보").replace("( 미확보", "(미확보")


def format_fact(f: Fact, spec: str | None = None, with_unit: bool = False) -> str:
    s = format_value(f.value, f.unit, spec)
    if with_unit and f.value is not None and f.unit and isinstance(f.value, (int, float)):
        s += f.unit if f.unit in ("%", "㎡", "m", "%p") else f" {f.unit}"
    return s


@dataclass
class Segment:
    text: str
    path: str | None = None        # 이 조각이 온 facts 경로 (숫자 대조용)
    blank: bool = False
    spec: str | None = None
    color: str | None = None       # 꾸밈 글자색(예: 골드 ▪). 값 조각에는 쓰지 않음

    @property
    def is_value(self):
        return self.path is not None


def render_template(deal, template: str | None) -> list[Segment]:
    if not template:
        return []
    segs: list[Segment] = []
    pos = 0
    for m in _TOKEN.finditer(template):
        if m.start() > pos:
            segs.append(Segment(template[pos:m.start()]))
        path, spec = m.group(1), m.group(2)
        f = deal.get(path)
        segs.append(Segment(format_value(f.value, f.unit, spec), path=path, blank=f.is_blank, spec=spec))
        pos = m.end()
    if pos < len(template):
        segs.append(Segment(template[pos:]))
    return segs


def plain(segs: list[Segment]) -> str:
    return "".join(s.text for s in segs)


NUM_RE = re.compile(r"(?<![A-Za-z])[-−]?\d[\d,]*(?:\.\d+)?")


def numbers_in(text: str) -> list[str]:
    """대조용 숫자 토큰. 쉼표는 지우고, 소수점 뒤 0 은 정규화."""
    out = []
    for m in NUM_RE.finditer(text or ""):
        out.append(norm_num(m.group(0)))
    return out


def norm_num(tok: str) -> str:
    t = tok.replace(",", "").replace("−", "-")
    if "." in t:
        t = t.rstrip("0").rstrip(".")
    if t in ("-0", ""):
        t = "0"
    return t
