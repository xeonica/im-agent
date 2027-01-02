"""딜 데이터 파일 + 아웃라인 → IM PPT.

슬라이드에 들어가는 모든 숫자는 deal.facts / deal.tables 의 Fact 에서 오고,
어느 경로의 값을 어떤 글자로 찍었는지 trace 에 남긴다(숫자 대조용, <pptx>.trace.json).
값이 빈칸이면 붉은 "[ ]" 로 찍고 검토 메모에 오른다.
"""
from __future__ import annotations

import json
import re
import math
from dataclasses import dataclass
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

from ..facts import Fact
from ..fmt import Segment, render_template, format_value, numbers_in, BLANK, plain

EMU_W, EMU_H = 12192000, 6858000



def _tbl_label(name: str) -> str:
    """표 이름(lease_comps_map)을 본문에 쓸 우리말로. 사전에 없으면 '해당 표'."""
    from ..labels import path as _lp
    t = _lp(None, f"tables.{name}")
    t = t.split(" · ", 1)[-1] if " · " in t else t
    return "해당 표" if any("a" <= c.lower() <= "z" for c in t) else t


_CLAUSE_SEP = re.compile(r" · |, ")


def _is_loss(deal) -> bool:
    f = deal.get("returns.profit")
    return isinstance(f.value, (int, float)) and not f.is_blank and f.value < 0


def tidy_clauses(deal, segs: list[Segment]) -> list[Segment]:
    """제목·불릿 한 줄을 다듬는다.
    - 손실 딜의 빈 IRR 은 '산정 불가', 0배 Multiple 은 '0배(출자금 전액 손실)'로(빈칸·0.00배 대신)
    - ' · ' 나 ', ' 로 이어진 구절 중 값이 빈칸이거나 0억원인 구절은 뺀다(남는 구절이 있을 때만)"""
    if not segs:
        return segs
    loss = _is_loss(deal)
    out: list[Segment] = []
    skip_unit = None
    for sg in segs:
        if skip_unit and not sg.path and sg.text.startswith(skip_unit):
            sg = Segment(sg.text[len(skip_unit):], color=sg.color)
        skip_unit = None
        if loss and sg.path and sg.blank and sg.path.endswith("irr_pct"):
            out.append(Segment("산정 불가"))
            skip_unit = "%"
            continue
        if loss and sg.path and sg.path.endswith("multiple") and not sg.blank:
            f = deal.get(sg.path)
            if isinstance(f.value, (int, float)) and f.value == 0:
                out.append(Segment("0배(출자금 전액 손실)"))
                skip_unit = "배"
                continue
        out.append(sg)
    segs = out
    # 구절 나누기(괄호 안의 쉼표는 나누지 않음)
    clauses, seps, depth = [[]], [], 0
    cur = clauses[0]
    for sg in segs:
        if sg.path:
            cur.append(sg)
            continue
        txt, start = sg.text, 0
        i = 0
        while i < len(txt):
            ch = txt[i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            if depth == 0:
                m = _CLAUSE_SEP.match(txt, i)
                if m:
                    if i > start:
                        cur.append(Segment(txt[start:i], color=sg.color))
                    seps.append(m.group(0))
                    cur = []
                    clauses.append(cur)
                    i = m.end()
                    start = i
                    continue
            i += 1
        if start < len(txt):
            cur.append(Segment(txt[start:], color=sg.color))
    if len(clauses) < 2:
        return segs

    def empty(cl):
        for sg in cl:
            if not sg.path:
                continue
            if sg.blank:
                return True
            f = deal.get(sg.path)
            if f.unit == "억원" and isinstance(f.value, (int, float)) and f.value == 0:
                return True
        return False

    keep = [not empty(cl) for cl in clauses]
    if not any(keep) or all(keep):
        return segs
    res: list[Segment] = []
    first = True
    for k, cl in enumerate(clauses):
        if not keep[k]:
            continue
        if not first:
            res.append(Segment(seps[k - 1]))
        first = False
        res.extend(cl)
    return res


@dataclass
class Theme:
    """IM 빈템플릿(도산대로173 · VELORA Ver41) 배치에서 옮긴 기본 테마.

    테마 색: dk1 2E2A29 · dk2/accent1 3E3A39 · accent2 FFB718 · accent5 D99500 ·
    accent3 8A8584 · accent4 BDB8B5 · lt2 F3F1EF. 글꼴은 KoPubWorldDotum(Medium/Bold/Light).
    KoPub 돋움이 없는 PC에서는 PowerPoint가 기본 글꼴로 바꿔 보여준다.
    """
    primary: str = "3E3A39"     # 진회색: 활성 탭 · 표 머리 · 번호 상자
    dark: str = "2E2A29"        # 본문 글자 · 면책/목차 바탕
    text: str = "2E2A29"
    muted: str = "6B6564"       # 보조 글자 · 비활성 탭
    note: str = "8A8584"        # 각주 · 단위
    light: str = "F3F1EF"       # 표 첫 열 · 옅은 바탕
    light2: str = "F7F5F3"      # 카드 바탕
    band: str = "E3DFDC"        # 상단 띠 · 세로 괘선
    rule: str = "DDD9D6"        # 가로 괘선 · [소제목] 띠
    accent: str = "FFB718"      # 골드: 탭 밑줄 · 강조 도형
    accent_text: str = "D99500"  # 골드 글자
    highlight: str = "FFF1CC"   # 강조 셀
    grey4: str = "BDB8B5"
    grey6: str = "C9C4C1"
    blank: str = "C0392B"       # 빈칸 [ ] (검토 표시)
    white: str = "FFFFFF"
    font: str = "KoPubWorldDotum Medium"
    font_bold: str = "KoPubWorldDotum Bold"
    font_light: str = "KoPubWorldDotum Light"
    font_ea: str = "KoPubWorldDotum Medium"
    # 테마별 모양(디자인 값만, 원본 파일·로고 없음)
    name: str = "velora"
    label: str = "VELORA(기본)"
    header: str = "tabs"        # tabs: 상단 장 탭(템플릿) · bar: 장 번호 + 제목 + 밑줄
    cover: str = "dark"         # dark: 어두운 전면(도산대로173) · photo: 전면 사진 + 왼쪽 그러데이션(VELORA Ver41) · panel: 왼쪽 색 패널
    cover_note: str = "F2CE73"  # 표지 기밀 문구
    heat_hi: str = "FFE6A3"     # 민감도 표 가장 진한 칸
    panel: str = "bar"          # bar: 템플릿 '▌[소제목]'(왼쪽 세로 막대 + 굵은 글자) · band: 회색 띠 가운데 글자


@dataclass
class Brand:
    """작성 회사 표기. 테마(디자인)와 따로 둔다. 기본은 빈칸(회사명 없음) — 입력할 때만 나온다."""
    en: str = ""
    en_title: str = ""
    ko: str = ""
    ko_corp: str = ""

    @classmethod
    def from_name(cls, name: str | None, en: str | None = None) -> "Brand":
        name = (name or "").strip()
        en = (en or "").strip()
        return cls(en=en.upper(), en_title=en, ko=name, ko_corp=name)


def _pre(name: str, sep: str = "  ·  ") -> str:
    """회사명이 있을 때만 '회사명  ·  ' 앞붙임."""
    return f"{name}{sep}" if name else ""


def rgb(h: str) -> RGBColor:
    return RGBColor.from_string(h)


class Builder:
    def __init__(self, deal, outline: dict, theme: Theme | None = None, check_summary: dict | None = None,
                 brand: Brand | None = None, lang: str | None = None):
        from ..i18n import Translator
        self.deal = deal
        self.outline = {**outline, "slides": [sl for sl in outline.get("slides", []) if self._wanted(deal, sl)]}
        self.t = theme or Theme()
        meta = getattr(deal, "meta", None) or {}
        self.b = brand or Brand.from_name(meta.get("company"), meta.get("company_en"))
        # 영문판: 고정 문구만 통째 번역(값은 같은 모델 숫자). 회사명도 영문으로(영문명이 없으면 그대로).
        extra = {"개발사업": "Development", "실물자산 매입": "Asset Acquisition"}
        if self.b.ko and self.b.en_title:
            extra.update({self.b.ko: self.b.en_title, self.b.ko_corp: self.b.en_title})
        self.tr = Translator(lang, extra)
        self.demoted: list[str] = []
        self.outline["slides"] = self._demote_blank(self.outline["slides"])
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Emu(EMU_W), Emu(EMU_H)
        self.layout = self.prs.slide_layouts[6]
        used = {sl.get("chapter") for sl in self.outline["slides"]}
        self.chapters = [c for c in outline.get("chapters", []) if c in used]   # 장이 다 빠진 장 탭은 숨김
        self.trace: dict[int, dict] = {}
        self.check_summary = check_summary or {}
        self._slide_no = 0
        self._cur_sources: set[str] = set()

    @staticmethod
    def _wanted(deal, spec) -> bool:
        """only_if: 경로(또는 목록) 중 하나라도 값·행이 있으면 장을 넣는다. 없으면 장을 빼서 빈 장이 나가지 않게."""
        secs = spec.get("sectors")              # sectors: 이 섹터 딜에서만(같은 장을 섹터별 문구로 나눠 둘 때)
        sec = deal.meta.get("sector") or "dev_residential"   # 섹터 미지정 개발 딜은 예전처럼 공동주택으로 본다
        if secs and sec not in secs:
            return False
        if sec in (spec.get("skip_sectors") or ()):
            return False
        skip = spec.get("skip_if")              # skip_if: 경로 중 하나라도 값·행이 있으면 뺀다(다른 장이 같은 내용을 그릴 때)
        for path in ([skip] if isinstance(skip, str) else (skip or [])):
            t = deal.table(path[7:]) if path.startswith("tables.") else None
            if (t and t.get("rows")) if path.startswith("tables.") else not deal.get(path).is_blank:
                return False
        cond = spec.get("only_if")
        if not cond:
            return True
        for path in ([cond] if isinstance(cond, str) else cond):
            if path.startswith("tables."):
                t = deal.table(path[7:])
                if t and t.get("rows"):
                    return True
            elif not deal.get(path).is_blank:
                return True
        return False

    # 빈칸 장 정리(디자인 D2): 값 자리의 절반 넘게 '[ ]' 이면 본문에서 빼 부록 앞으로 옮긴다.
    TABLE_MAX_ROWS = 14             # 한 쪽에 그리는 표 본문 행 수 상한(참고 템플릿 표 밀도). 넘치면 이어지는 쪽
    BLANK_DEMOTE_SHARE = 0.5        # 분석 기본값(공개 출처 없음) — 장을 부록으로 옮기는 빈칸 비율
    BLANK_DEMOTE_MIN = 4            # 값 자리가 이보다 적으면 비율을 보지 않음(작은 장 보호)
    DEMOTABLE = {"content", "chart", "image"}

    def _value_slots(self, spec) -> tuple[int, int]:
        """(값 자리 수, 그중 빈칸 수). 문장 템플릿의 {경로} 와 장이 그리는 표의 값 칸을 센다."""
        tot = blank = 0
        tables: set[str] = set()

        def walk(o, key=None):
            nonlocal tot, blank
            if isinstance(o, dict):
                if o.get("kind") == "table" and o.get("name"):
                    tables.add(o["name"])
                if o.get("kind") == "chart" and o.get("table"):
                    tables.add(o["table"])
                for k, v in o.items():
                    if k in ("only_if", "skip_if", "footnote", "sources", "id", "type", "chapter", "short"):
                        continue
                    walk(v, k)
            elif isinstance(o, list):
                for v in o:
                    walk(v, key)
            elif isinstance(o, str) and "{" in o:
                for g in render_template(self.deal, o):
                    if g.is_value:
                        tot += 1
                        blank += bool(g.blank)
        walk(spec)
        for tn in tables | set(spec.get("tables") or []):
            tb = self.deal.table(tn)
            for r in (tb or {}).get("rows") or []:
                for v in r.values():
                    if isinstance(v, Fact):
                        tot += 1
                        blank += v.is_blank
        return tot, blank

    def _demote_blank(self, slides: list[dict]) -> list[dict]:
        keep, moved = [], []
        for sl in slides:
            if sl.get("type") in self.DEMOTABLE and not sl.get("keep") and sl.get("chapter") != "Appendix":
                tot, bl = self._value_slots(sl)
                if tot >= self.BLANK_DEMOTE_MIN and bl / tot > self.BLANK_DEMOTE_SHARE:
                    sl = {**sl, "chapter": "Appendix",
                          "footnote": ((sl.get("footnote") or "") + " · " if sl.get("footnote") else "")
                          + f"값 {tot}개 중 {bl}개는 공개자료로 확인되지 않아 빈칸"}
                    moved.append(sl)
                    self.demoted.append(sl.get("id") or sl.get("title"))
                    continue
            keep.append(sl)
        if not moved:
            return slides
        i = next((k for k, sl in enumerate(keep) if sl.get("chapter") == "Appendix"), len(keep))
        return keep[:i] + moved + keep[i:]

    # ================================================================ public
    def build(self, out_path: str | Path) -> Path:
        for spec in self.outline["slides"]:
            fn = getattr(self, f"_type_{spec['type']}")
            fn(spec)
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.prs.save(out)
        trace_path = out.with_suffix(".trace.json")
        trace_path.write_text(json.dumps({"deal_id": self.deal.meta.get("deal_id"),
                                          "slides": self.trace}, ensure_ascii=False, indent=1),
                              encoding="utf-8")
        return out

    # ============================================================ primitives
    def _new_slide(self, spec: dict, chrome: bool = True):
        self._slide_no += 1
        self._cur_sources = set(spec.get("sources", []) or [])
        s = self.prs.slides.add_slide(self.layout)
        self.trace[self._slide_no] = {"id": spec.get("id"), "type": spec.get("type"),
                                      "values": [], "static": []}
        if chrome:
            self._chrome(s, spec)
        return s

    def _log_value(self, path: str, text: str, fact: Fact | None = None, spec: str | None = None):
        item = {"path": path, "text": text}
        if spec:
            item["spec"] = spec
        self.trace[self._slide_no]["values"].append(item)
        if fact is not None and fact.source_id:
            self._cur_sources.add(fact.source_id)

    def _log_static(self, text: str):
        nums = numbers_in(self.tr(text))
        if nums:
            self.trace[self._slide_no]["static"].extend(nums)

    def _ea(self, run, face=None):
        """동아시아·복합 문자 글꼴도 같은 KoPub 굵기로 지정(템플릿과 동일하게 latin·ea·cs)."""
        rPr = run._r.get_or_add_rPr()
        for tag in ("a:ea", "a:cs"):
            el = rPr.find(qn(tag))
            if el is None:
                el = rPr.makeelement(qn(tag), {})
                rPr.append(el)
            el.set("typeface", face or self.t.font_ea)

    def _run(self, para, text, size=10, bold=False, color=None, italic=False, light=False, raw=False):
        r = para.add_run()
        r.text = text if raw else self.tr(text)     # raw: 모델 값(문자 값 포함)은 번역하지 않음 — 숫자 대조 그대로
        f = r.font
        f.size = Pt(size)
        f.bold = bold
        f.italic = italic
        face = self.t.font_bold if bold else self.t.font_light if light else self.t.font
        f.name = face
        f.color.rgb = rgb(color or self.t.text)
        self._ea(r, face)
        return r

    def _box(self, slide, x, y, w, h, fill=None, line=None, shape=MSO_SHAPE.RECTANGLE):
        sh = slide.shapes.add_shape(shape, Emu(x), Emu(y), Emu(w), Emu(h))
        if fill:
            sh.fill.solid()
            sh.fill.fore_color.rgb = rgb(fill)
        else:
            sh.fill.background()
        if line:
            sh.line.color.rgb = rgb(line)
            sh.line.width = Pt(0.75)
        else:
            sh.line.fill.background()
        sh.shadow.inherit = False
        # 테마 효과 참조(effectRef idx=2)를 없애 그림자 없이 평면으로 (템플릿과 동일)
        st = sh._element.find(qn("p:style"))
        if st is not None:
            sh._element.remove(st)
        return sh

    def _text(self, slide, x, y, w, h, content, size=10, bold=False, color=None,
              align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, shape=None):
        """content: str | list[Segment] | list[list[Segment]] (여러 문단)."""
        if shape is None:
            shape = slide.shapes.add_textbox(Emu(x), Emu(y), Emu(w), Emu(h))
        tf = shape.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = anchor
        for m in ("margin_left", "margin_right"):
            setattr(tf, m, Emu(45720))
        tf.margin_top = tf.margin_bottom = Emu(18288)
        paras = content
        if isinstance(content, str) or (content and isinstance(content[0], Segment)):
            paras = [content]
        first = True
        for p_content in paras:
            para = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False
            para.alignment = align
            self._write(para, p_content, size, bold, color)
        return shape

    def _write(self, para, content, size, bold, color):
        if isinstance(content, str):
            self._run(para, content, size, bold, color)
            self._log_static(content)
            return
        for seg in content:
            if seg.path:
                f = self.deal.get(seg.path)
                self._run(para, seg.text, size, True if seg.blank else bold,
                          self.t.blank if seg.blank else color, raw=True)
                self._log_value(seg.path, seg.text, f, seg.spec)
            else:
                self._run(para, seg.text, size, bold, seg.color or color)
                self._log_static(seg.text)

    def tmpl(self, s):
        if isinstance(s, str) and "배경지도: 브이월드" in s and not self.deal.get("images.map_credit").is_blank:
            s = s.replace("배경지도: 브이월드", "{images.map_credit}")    # OSM 판넬 지도면 그 저작권 표시로
        return tidy_clauses(self.deal, render_template(self.deal, self.tr(s))) if s else []

    # ================================================================ chrome
    def _chrome(self, s, spec):
        t = self.t
        if t.header == "bar":
            self._chrome_bar(s, spec)
        else:
            self._chrome_tabs(s, spec)
        hl = self.tmpl(spec.get("headline"))
        if hl:
            # 제목 아래 핵심 문장: ▪ + 12pt 2E2A29 (템플릿 548640, 1188720)
            self._text(s, 548640, 1188720, 11140135, 457200, [Segment("▪  ", color=t.primary)] + hl, 12, False,
                       t.text, anchor=MSO_ANCHOR.MIDDLE)
        # 바닥: 강조색 선(y=6382512) · 왼쪽 '회사 · 프로젝트명 투자제안서' · 가운데 쪽 번호
        self._box(s, 502920, 6382512, 11185855, 9525, fill=t.accent)
        self._text(s, 502920, 6437376, 4572000, 274320,
                   ([Segment(_pre(self.b.ko))] if self.b.ko else []) + self.tmpl("{deal.name}") + [Segment(" 투자제안서")],
                   9, False, t.text, anchor=MSO_ANCHOR.MIDDLE)
        self._text(s, 5870448, 6437376, 457200, 274320, str(self._slide_no), 9, False, t.text,
                   PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        self._text(s, 7315200, 6437376, 4370832, 274320,
                   "자동 생성 초안 · 사람 검토 전", 7, False, t.note, PP_ALIGN.RIGHT, MSO_ANCHOR.MIDDLE)

    def _chrome_tabs(self, s, spec):
        t = self.t
        # 템플릿: 탭 1097280×365760, 간격 1115568, y=91440 · 활성 탭 3E3A39 + 골드 밑줄(높이 54864, y=502920)
        x0, pitch, tab_w = 137160, 1115568, 1097280
        active = spec.get("chapter")
        # 레이아웃 'CONTENT' 머리띠(E3DFDC, 높이 566928)와 기밀 배지(흰 바탕 · 골드 테두리 · D99500 글자)
        self._box(s, 0, 0, EMU_W, 566928, fill=t.band)
        badge = self._box(s, 9464040, 155448, 2221992, 256032, fill=t.white, line=t.accent)
        self._text(s, 0, 0, 0, 0, "STRICTLY PRIVATE & CONFIDENTIAL", 8.5, False, t.accent_text,
                   PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE, shape=badge)
        max_tabs_w = 9464040 - 91440 - x0
        if active == "Appendix":
            # 부록: 'APPENDIX' 상자(2E2A29)만 표시
            self._box(s, x0, 91440, tab_w, 365760, fill=t.dark)
            self._text(s, x0, 91440, tab_w, 365760, "APPENDIX", 11, True, t.white,
                       PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        else:
            n = max(len(self.chapters), 1)
            if pitch * n > max_tabs_w:          # 배지 왼쪽까지 한 줄에 들어가게 좁힘
                pitch = max_tabs_w // n
                tab_w = pitch - 18288
            size = 11 if pitch >= 1115568 else 9.5
            for i, ch in enumerate(self.chapters):
                is_on = ch == active
                if is_on:
                    self._box(s, x0 + i * pitch, 91440, tab_w, 365760, fill=t.primary)
                    self._box(s, x0 + i * pitch, 502920, tab_w, 54864, fill=t.accent)
                self._text(s, x0 + i * pitch, 91440, tab_w, 365760, ch, size, is_on,
                           t.white if is_on else t.muted, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        # 제목: 템플릿 제목 자리(502920, 713232, 11185855×457200) 22pt 2E2A29
        self._text(s, 502920, 713232, 11185855, 457200, spec.get("title", ""), 22, False, t.text,
                   anchor=MSO_ANCHOR.MIDDLE)

    def _chrome_bar(self, s, spec):
        """탭 없는 머리: 맨 위 얇은 색 띠 · '01  장 이름' · 22pt 제목 · 제목 밑 굵은 선 · 오른쪽 위 기밀 문구."""
        t = self.t
        active = spec.get("chapter")
        self._box(s, 0, 0, EMU_W, 64008, fill=t.primary)
        if active == "Appendix":
            label = "APPENDIX"
        elif active in self.chapters:
            label = f"{self.chapters.index(active) + 1:02d}   {active}"
        else:
            label = active or ""
        if label:
            self._box(s, 502920, 283464, 45720, 219456, fill=t.accent)
            self._text(s, 594360, 256032, 6400800, 274320, label, 10, True, t.accent_text, anchor=MSO_ANCHOR.MIDDLE)
            self._log_static(label)
        self._text(s, 7315200, 256032, 4373575, 274320, "STRICTLY PRIVATE & CONFIDENTIAL", 8, False, t.note,
                   PP_ALIGN.RIGHT, MSO_ANCHOR.MIDDLE)
        self._text(s, 502920, 621792, 11185855, 502920, spec.get("title", ""), 22, True, t.primary,
                   anchor=MSO_ANCHOR.MIDDLE)
        self._box(s, 502920, 1143000, 11185855, 19050, fill=t.primary)

    def _footnote(self, s, spec):
        """참고 양식: 본문 아래 '※ 각주' 한 줄, 그 아래 '출처:' 한 줄."""
        t = self.t
        fn = self.tmpl(spec.get("footnote"))
        src_ids = sorted(i for i in self._cur_sources if i != "MODEL")
        uses_model = "MODEL" in self._cur_sources
        labels = []
        for sid in src_ids:
            src = self.deal.ledger.get(sid)
            lab = f"{src.title}" + (f"({src.as_of})" if src and src.as_of else "") if src else sid
            if lab not in labels:                  # 같은 이름·기준일 출처(예: 웹 사진 여러 장)는 한 번만
                labels.append(lab)
        y = 5980176 if (fn and (src_ids or uses_model)) else 6172200
        if fn:
            self._text(s, 502920, y, 11185855, 228600, [Segment("※ ")] + fn, 7.5, False, t.note)
            y += 192024
        src_line = ""
        if labels:
            src_line = "출처: " + " · ".join(labels)
        if uses_model:
            src_line += (" / " if src_line else "출처: ") + "사업수지 모델 산출"
        if src_line:
            self._text(s, 502920, y, 11185855, 228600, src_line, 7, False, t.note)

    def _panel_title(self, s, x, y, w, text):
        """[소제목] 머리. bar(기본): 템플릿처럼 진회색 세로 막대 + 굵은 글자(왼쪽 정렬).
        band: DDD9D6 바탕에 가운데 글자. 높이는 같아(210312) 배치가 바뀌지 않는다."""
        t = self.t
        if not text:
            return
        if t.panel == "band":
            self._box(s, x, y, w, 210312, fill=t.rule)
            self._text(s, x, y, w, 210312, text, 9.5, True, t.text, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        else:
            self._box(s, x, y + 27432, 45720, 155448, fill=t.primary)
            self._text(s, x + 91440, y, w - 91440, 210312, text, 10, True, t.text, anchor=MSO_ANCHOR.MIDDLE)
        self._log_static(text)

    def _section_mark(self, s, x, y, w, text, size=12):
        """[항목] 머리: 진회색 세로 막대(64008×237744) + 13pt 글자 (템플릿 '[내용을 한 줄로 입력]')."""
        t = self.t
        self._box(s, x, y + 22860, 64008, 237744, fill=t.primary)
        self._text(s, x + 201168, y, w - 201168, 274320, text, size, True, t.text, anchor=MSO_ANCHOR.MIDDLE)
        self._log_static(text)

    # ============================================================ components
    TOTAL_LABELS = ("합계", "총계", "계", "소계", "총사업비", "총투자비", "Total")

    def _table(self, s, x, y, w, h, tname: str, max_font=9, show_title=True, start=0, heat=False, title=None,
               emph_cols=None):
        """표를 그린다. 다 못 그리면 다음 시작 행 번호를 돌려준다(이어지는 쪽에서 계속)."""
        t = self.t
        tb = self.deal.table(tname)
        if tb is None:
            self._text(s, x, y, w, 300000, [Segment(f"{_tbl_label(tname)} 자료 없음 "), Segment(BLANK, path=f"tables.{tname}", blank=True)], 9)
            return
        cols = tb["columns"]
        rows = tb["rows"][start:]
        if tb.get("source_id"):
            self._cur_sources.add(tb["source_id"])
        top = y
        heat_rng = None
        if heat:
            nums = [v.value for r in tb["rows"] for c in cols[1:] for v in [r.get(c["key"])]
                    if isinstance(v, Fact) and isinstance(v.value, (int, float))]
            if len(nums) >= 2 and max(nums) > min(nums):
                heat_rng = (min(nums), max(nums))
        ttl = title if title is not None else tb.get("title")
        if show_title and (ttl or tb.get("unit")):
            self._panel_title(s, x, y, w, (ttl or "") + (" (계속)" if start else ""))
            if tb.get("unit"):
                self._text(s, x + w // 3, y, w * 2 // 3, 210312, f"(단위 : {tb['unit']})", 7.5, False,
                           t.note, PP_ALIGN.RIGHT, MSO_ANCHOR.MIDDLE)
            top += 246888
        avail = y + h - top
        n = len(rows) + 1
        # 행이 적으면 행 높이를 키워 영역을 채운다(빈 여백 줄이기). 큰 행에는 글자도 반 포인트 키움.
        row_h = max(min(avail // max(n, 1), 393192), 160000)
        max_rows = max(int(avail // row_h) - 1, 1)
        cap = self.TABLE_MAX_ROWS if self.deal.table(tname) and not heat else None
        if cap and max_rows > cap and len(rows) > cap + 2:   # 긴 표(디자인 D1): 한 쪽 14행까지, 나머지는 '(계속)' 쪽
            max_rows = cap
            row_h = max(min(avail // (cap + 1), 393192), 160000)
        elif 0 < len(rows) - max_rows <= 2 and avail // n >= 128016:
            row_h, max_rows = avail // n, len(rows)       # 1~2행만 넘치면 다음 쪽 대신 행을 줄여 한 쪽에
        shown = rows[:max_rows]
        font = (max_font + 0.5 if row_h >= 347472 else max_font) if row_h >= 240000 else max(max_font - 2, 6.5)
        gt = s.shapes.add_table(len(shown) + 1, len(cols), Emu(x), Emu(top), Emu(w),
                                Emu(row_h * (len(shown) + 1))).table
        widths = [c.get("w", 1) for c in cols]
        tw = sum(widths)
        for j, c in enumerate(cols):
            gt.columns[j].width = Emu(int(w * widths[j] / tw))
        for i in range(len(shown) + 1):
            gt.rows[i].height = Emu(row_h)
        for j, c in enumerate(cols):
            cell = gt.cell(0, j)
            self._cell(cell, c.get("label", c["key"]), font, True, t.white, t.primary, PP_ALIGN.CENTER)
            self._log_static(c.get("label", c["key"]))
        k0 = cols[0]["key"]
        for i, r in enumerate(shown, start=1):
            first = r.get(k0)
            total = r.get("_total") or (isinstance(first, str) and first.strip() in self.TOTAL_LABELS)
            for j, c in enumerate(cols):
                bg = t.light if j == 0 else t.white
                if r.get("_hl") or total:
                    bg = t.highlight
                v = r.get(c["key"])
                cell = gt.cell(i, j)
                if isinstance(v, Fact):
                    fmt = (r.get("_fmt") if j else None) or c.get("fmt")      # 행마다 단위가 다른 표(가정 값 표 등)
                    txt = format_value(v.value, v.unit, fmt)
                    num = isinstance(v.value, (int, float))
                    if heat_rng and num and j:
                        bg = self._heat(v.value, *heat_rng)
                    emph = j and c["key"] in (emph_cols or ())
                    self._cell(cell, txt, font, v.is_blank or j == 0 or total or emph,
                               t.blank if v.is_blank else t.accent_text if emph else t.text, bg,
                               PP_ALIGN.RIGHT if num else PP_ALIGN.CENTER if j else PP_ALIGN.LEFT, raw=True)
                    self._log_value(f"tables.{tname}[{start + i - 1}].{c['key']}", txt, v, fmt)
                else:
                    txt = "" if v is None else str(v)
                    self._cell(cell, txt, font, j == 0 or total, t.text, bg, PP_ALIGN.LEFT if j == 0 else PP_ALIGN.CENTER)
                    self._log_static(txt)
        if len(rows) > len(shown):
            self._text(s, x, top + row_h * (len(shown) + 1), w, 200000, "다음 쪽에 계속", 7, False, t.note)
            return start + len(shown)
        return None

    def _borders(self, cell):
        """템플릿 표 괘선: 좌우 E3DFDC 0.5pt, 위 흰색 0.75pt, 아래 DDD9D6 0.75pt."""
        tcPr = cell._tc.get_or_add_tcPr()
        for tag, w, col in (("a:lnL", 6350, self.t.band), ("a:lnR", 6350, self.t.band),
                            ("a:lnT", 9525, self.t.white), ("a:lnB", 9525, self.t.rule)):
            old = tcPr.find(qn(tag))
            if old is not None:
                tcPr.remove(old)
            ln = tcPr.makeelement(qn(tag), {"w": str(w), "cap": "flat", "cmpd": "sng", "algn": "ctr"})
            sf = ln.makeelement(qn("a:solidFill"), {})
            sf.append(sf.makeelement(qn("a:srgbClr"), {"val": col}))
            ln.append(sf)
            ln.append(ln.makeelement(qn("a:prstDash"), {"val": "solid"}))
            tcPr.append(ln)
        # 스키마 순서: 괘선(lnL·lnR·lnT·lnB) 다음에 채우기
        for fill_tag in ("a:solidFill", "a:noFill"):
            f = tcPr.find(qn(fill_tag))
            if f is not None:
                tcPr.remove(f)
                tcPr.append(f)

    def _cell(self, cell, text, size, bold, color, fill, align, raw=False):
        cell.fill.solid()
        cell.fill.fore_color.rgb = rgb(fill)
        cell.margin_left = cell.margin_right = Emu(50000)
        cell.margin_top = cell.margin_bottom = Emu(0)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        self._borders(cell)
        tf = cell.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = align
        self._run(p, text, size, bold, color, raw=raw)

    def _legend(self, s, x, y, w, h, b: dict):
        """지도 범례(참고 위치도 오른쪽 판넬): ◆ 점 · ━ 선 · ■ 면. items: [{mark, color(RRGGBB), label}]."""
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.dml.color import RGBColor
        top = y
        if b.get("title"):
            self._panel_title(s, x, y, w, b["title"])
            top += 246888
        row = 210312
        for i, it in enumerate(b.get("items", [])):
            yy = top + i * row
            if yy + row > y + h:
                break
            col = RGBColor.from_string(it.get("color", "808080"))
            mk = it.get("mark", "square")
            if mk == "line":
                sh = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(x + 45720), Emu(yy + row // 2 - 19050), Emu(228600), Emu(38100))
            elif mk == "dash":
                sh = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(x + 45720), Emu(yy + row // 2 - 12700), Emu(228600), Emu(25400))
                sh.line.dash_style = MSO_LINE_DASH_STYLE.DASH
            else:
                shape = {"diamond": MSO_SHAPE.DIAMOND, "ring": MSO_SHAPE.DONUT, "circle": MSO_SHAPE.OVAL}.get(mk, MSO_SHAPE.RECTANGLE)
                sh = s.shapes.add_shape(shape, Emu(x + 91440), Emu(yy + 45720), Emu(137160), Emu(137160))
            sh.fill.solid()
            sh.fill.fore_color.rgb = col
            if mk == "outline":
                sh.fill.background()
                sh.line.color.rgb = col
                sh.line.width = Emu(28575)
            else:
                sh.line.fill.background()
            sh.shadow.inherit = False
            self._text(s, x + 365760, yy, w - 365760, row, self.tmpl(it.get("label", "")), 9, False, self.t.text,
                       anchor=MSO_ANCHOR.MIDDLE)

    def _kv(self, s, x, y, w, h, rows: list[dict], title: str | None = None):
        """[{label, value(템플릿)}] 2열 표."""
        t = self.t
        top = y
        if title:
            self._panel_title(s, x, y, w, title)
            top += 246888
        n = max(len(rows), 1)
        row_h = max(min((y + h - top) // n, 393192), 170000)
        font = (9.5 if row_h >= 347472 else 9) if row_h >= 250000 else 7.5
        gt = s.shapes.add_table(n, 2, Emu(x), Emu(top), Emu(w), Emu(row_h * n)).table
        gt.columns[0].width = Emu(int(w * 0.24))
        gt.columns[1].width = Emu(w - int(w * 0.24))
        for i, r in enumerate(rows):
            gt.rows[i].height = Emu(row_h)
            self._cell(gt.cell(i, 0), r.get("label", ""), font, True, t.text, t.light, PP_ALIGN.CENTER)
            self._log_static(r.get("label", ""))
            c = gt.cell(i, 1)
            c.fill.solid()
            c.fill.fore_color.rgb = rgb(t.white)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            c.margin_left = Emu(91440)
            c.margin_top = c.margin_bottom = Emu(0)
            self._borders(c)
            p = c.text_frame.paragraphs[0]
            c.text_frame.word_wrap = True
            self._write(p, self.tmpl(r.get("value", "")), font, False, t.text)

    def _bullets(self, s, x, y, w, h, bullets: list, title: str | None = None, size=10):
        t = self.t
        # 문장 전체가 경로 하나('{returns.fee_basis}' 같은 선택 문구)인데 비어 있으면 그 줄은 뺀다
        bullets = [z for z in bullets if not (isinstance(z, str) and re.fullmatch(r"\{[\w.\[\]]+\}", z.strip())
                                             and self._all_blank(z))]
        top = y
        if title:
            self._panel_title(s, x, y, w, title)
            top += 246888
        paras = []
        for b in bullets:
            paras.append([Segment("▪  ", color=t.accent_text)] + self.tmpl(b))
        if paras:
            box = self._text(s, x, top, w, y + h - top, paras, size, False, t.text)
            for p in box.text_frame.paragraphs:
                p.space_after = Pt(4)

    def _image(self, s, x, y, w, h, img: dict):
        t = self.t
        path_key = img.get("fact")
        f = self.deal.get(path_key) if path_key else Fact.blank()
        p = None
        if not f.is_blank and self.deal.path:
            cand = (self.deal.path.parent / str(f.value))
            if cand.exists():
                p = cand
        if p:
            ph = h - 228600
            if img.get("contain"):                         # 도면은 늘이지 않고 비율대로 가운데에
                from PIL import Image
                with Image.open(p) as im:
                    k = min(w / im.width, ph / im.height)
                    pw, qh = round(im.width * k), round(im.height * k)
                s.shapes.add_picture(str(p), Emu(x + (w - pw) // 2), Emu(y + (ph - qh) // 2), Emu(pw), Emu(qh))
            else:
                s.shapes.add_picture(str(p), Emu(x), Emu(y), Emu(w), Emu(ph))
            self._log_value(path_key, "", f, "image")      # 그림은 글자로 대조하지 않음(파일 경로)
        else:
            sh = self._box(s, x, y, w, h - 228600, fill=t.light2, line=t.rule)
            note = img.get("note") or "이미지 자리"
            self._text(s, x, y, w, h - 228600, [[Segment(img.get("kind", "이미지"))],
                                                 [Segment(note)]], 10, False, t.note,
                       PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        if img.get("caption"):
            self._text(s, x, y + h - 228600, w, 228600, self.tmpl(img["caption"]), 8, False, t.note,
                       PP_ALIGN.CENTER)

    def _waterfall_total(self, spec: dict):
        """폭포 차트 마지막 막대(합계): deal 값(fact) 또는 다른 표의 합계 행을 그대로 씀(새로 더하지 않음)."""
        if spec.get("fact"):
            f = self.deal.get(spec["fact"])
            if isinstance(f, Fact) and isinstance(f.value, (int, float)):
                return f.value, spec["fact"], f
            return None, None, None
        tb = self.deal.table(spec.get("table", ""))
        if not tb or not tb["rows"]:
            return None, None, None
        i = spec.get("row", -1) % len(tb["rows"])
        v = tb["rows"][i].get(spec.get("col", "amount"))
        if isinstance(v, Fact) and isinstance(v.value, (int, float)):
            return v.value, f"tables.{spec['table']}[{i}].{spec.get('col', 'amount')}", v
        return None, None, None

    def _waterfall(self, s, x, y, w, h, ch: dict, tb: dict):
        """항목이 쌓여 합계가 되는 폭포 차트. 숨은 받침 막대 + 보이는 금액 막대(누적 막대 차트로 그림).
        받침 높이는 앞 항목들의 누계(그리기용)라 숫자 대조에서는 '파생값'으로 둔다."""
        t = self.t
        key = ch["series"][0]
        cats, vals, base, run, neg, neg_txt = [], [], [], 0.0, [], []
        spans = []                                          # 막대마다 (시작 누계, 끝 누계, 부호 있는 값)
        for i, r in enumerate(tb["rows"]):
            v = r.get(key)
            if not (isinstance(v, Fact) and isinstance(v.value, (int, float))):
                continue
            c = r.get(ch["x"])
            cats.append(self.tr(format_value(c.value, c.unit) if isinstance(c, Fact) else str(c)))
            self._log_static(cats[-1])
            self._log_value(f"tables.{ch['table']}[{i}].{key}", format_value(v.value, v.unit, "raw"), v, "raw")
            base.append(round(run if v.value >= 0 else run + v.value, 6))
            spans.append((round(run, 6), round(run + v.value, 6), v.value))
            vals.append(abs(v.value))
            if v.value < 0:
                neg.append(len(vals) - 1)
                neg_txt.append(f"{cats[-1]} {format_value(v.value, v.unit, 'raw')}")
                self._log_static(repr(abs(v.value)))       # 감소 막대 높이(= 같은 값의 절댓값, 그리기용)
            run += v.value
        if not vals:
            self._image(s, x, y, w, h, {"kind": "차트", "note": "공개자료로 확인된 값이 없어 차트 생략"})
            return
        tot = ch.get("total") or {}
        tv, tpath, tf = self._waterfall_total(tot) if tot else (None, None, None)
        if tv is not None:
            cats.append(self.tr(tot.get("label", "합계")))
            self._log_static(cats[-1])
            self._log_value(tpath, format_value(tv, tf.unit, "raw"), tf, "raw")
            base.append(0.0)
            vals.append(tv)
            spans.append((0.0, tv, tv))
        below = min(min(a, b) for a, b, _v in spans) < 0    # 누계가 0 아래로 내려가면 막대를 0선 위·아래로 나눠 그린다
        parts = None
        if below:
            base, parts = [], ([], [])
            for a, b, _v in spans:
                lo, hi = min(a, b), max(a, b)
                base.append(lo if lo > 0 else hi if hi < 0 else 0.0)
                parts[0].append(round(hi - max(lo, 0.0), 6) if hi > 0 else 0.0)
                parts[1].append(round(lo - min(hi, 0.0), 6) if lo < 0 else 0.0)
            for z in (*parts[0], *parts[1]):
                self._log_static(repr(z))
        for b in base:
            self._log_static(repr(b))
        fmt_ = ch.get("number_format", "#,##0.0")
        cd = CategoryChartData()
        cd.categories = cats
        cd.add_series("_base", base, number_format=ch.get("number_format", "#,##0.0"))
        cd.add_series(self.tr("금액"), parts[0] if below else vals, number_format=fmt_)
        if below:
            cd.add_series("_below", parts[1], number_format=fmt_)
        gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_STACKED, Emu(x), Emu(y), Emu(w), Emu(h), cd)
        c = gf.chart
        c.font.size = Pt(8)
        c.font.name = t.font
        c.has_legend = False
        plot = c.plots[0]
        plot.gap_width = 60
        b0, s1 = plot.series[0], plot.series[1]
        b0.format.fill.background()
        b0.format.line.fill.background()
        s1.format.fill.solid()
        s1.format.fill.fore_color.rgb = rgb(t.accent)
        if below:
            self._waterfall_below(c, spans, tv is not None, neg, fmt_)
        else:
            s1.data_labels.show_value = True
            s1.data_labels.font.size = Pt(7)
            s1.data_labels.number_format = fmt_
            s1.data_labels.number_format_is_linked = False
        if neg_txt:                                         # 막대는 크기만 보이므로 감소 금액(부호 포함)을 글로 덧붙임
            self._text(s, x, y, w, 182880, "▼ 감소(회색): " + " · ".join(neg_txt), 7, False, t.note, PP_ALIGN.RIGHT)
        for k in [] if below else neg:                      # 감소 항목은 회색으로 구분
            pt = s1.points[k]
            pt.format.fill.solid()
            pt.format.fill.fore_color.rgb = rgb(t.grey4)
        if tv is not None and not below:
            pt = s1.points[len(vals) - 1]
            pt.format.fill.solid()
            pt.format.fill.fore_color.rgb = rgb(t.primary)
            pt.data_label.font.color.rgb = rgb(t.white)
            pt.data_label.font.size = Pt(8)
            pt.data_label.font.bold = True
            pt.data_label.has_text_frame = False
        c.value_axis.has_major_gridlines = True
        c.value_axis.major_gridlines.format.line.color.rgb = rgb(t.rule)
        c.value_axis.tick_labels.font.size = Pt(7)
        c.category_axis.tick_labels.font.size = Pt(7)

    def _waterfall_below(self, c, spans: list, has_total: bool, neg: list, fmt_: str):
        """누계가 0 아래로 내려가는 폭포 차트의 색과 값 글자. 한 항목이 0선 위·아래 두 조각일 수 있어
        값 글자(부호 포함)는 더 큰 조각에 한 번만 적는다."""
        t = self.t
        up, down = c.plots[0].series[1], c.plots[0].series[2]
        n_dec = len(fmt_.split(".")[1]) if "." in fmt_ else 0
        for k, (a, b, v) in enumerate(spans):
            total = has_total and k == len(spans) - 1
            color = t.primary if total else t.grey4 if k in neg else t.accent
            for ser in (up, down):
                f = ser.points[k].format.fill
                f.solid()
                f.fore_color.rgb = rgb(color)
            big = up if max(a, b, 0.0) >= -min(a, b, 0.0) else down
            txt = f"{v:,.{n_dec}f}".replace("-", "−")
            self._log_static(txt)
            tf_ = big.points[k].data_label.text_frame
            tf_.text = txt
            font = tf_.paragraphs[0].runs[0].font
            font.size = Pt(8 if total else 7)
            font.bold = total
            font.color.rgb = rgb(t.white if total else t.text)
        from pptx.enum.chart import XL_TICK_LABEL_POSITION
        c.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW

    def _chart(self, s, x, y, w, h, ch: dict):
        t = self.t
        tb = self.deal.table(ch["table"])
        if tb is not None and ch.get("kind") == "waterfall":
            if tb.get("source_id"):
                self._cur_sources.add(tb["source_id"])
            return self._waterfall(s, x, y, w, h, ch, tb)
        if tb is None:
            self._image(s, x, y, w, h, {"kind": "차트", "note": f"{_tbl_label(ch['table'])} 자료 없음"})
            return
        if tb.get("source_id"):
            self._cur_sources.add(tb["source_id"])
        idx = [i % len(tb["rows"]) for i in ch["rows"] if tb["rows"]] if ch.get("rows") else range(len(tb["rows"]))
        pairs = [(i, tb["rows"][i]) for i in idx]
        cats = []
        for _, r in pairs:
            v = r.get(ch["x"])
            cats.append(self.tr(format_value(v.value, v.unit) if isinstance(v, Fact) else str(v)))
            self._log_static(cats[-1])
        if ch.get("transpose"):
            return self._chart_transposed(s, x, y, w, h, ch, tb, pairs)
        step = ch.get("step") and ch.get("kind") == "line"
        cd = CategoryChartData()
        # 계단선(템플릿 p28): 각 구간의 시작·끝에 같은 값을 두 번 찍어 수평선 → 다음 값으로 수직 이동
        cd.categories = [z for c_ in cats for z in (c_, " ")] if step else cats
        any_val = False
        for ser in ch["series"]:
            label = self.tr(next((c.get("label", ser) for c in tb["columns"] if c["key"] == ser), ser))
            vals = []
            for i, r in pairs:
                v = r.get(ser)
                val = v.value if isinstance(v, Fact) and isinstance(v.value, (int, float)) else None
                if val == 0 and ch.get("kind") == "stacked" and ch.get("zero_blank", True):
                    val = None                              # 누적 막대의 0 조각은 그리지 않음('0' 표시가 겹치지 않게)
                vals.append(val)
                if isinstance(v, Fact):
                    for _ in range(2 if step else 1):      # 계단선은 같은 값을 두 번 찍는다
                        if val is not None:
                            self._log_value(f"tables.{ch['table']}[{i}].{ser}",
                                            format_value(val, v.unit, "raw"), v, "raw")
                any_val = any_val or val is not None
            if step:
                vals = [z for v_ in vals for z in (v_, v_)]
            cd.add_series(label, vals, number_format=ch.get("number_format", "#,##0.0"))
        if not any_val:
            self._image(s, x, y, w, h, {"kind": "차트", "note": "공개자료로 확인된 값이 없어 차트 생략"})
            return
        kind = {"bar": XL_CHART_TYPE.COLUMN_CLUSTERED, "barh": XL_CHART_TYPE.BAR_CLUSTERED,
                "stacked": XL_CHART_TYPE.COLUMN_STACKED, "line": XL_CHART_TYPE.LINE_MARKERS,
                "barh_stacked": XL_CHART_TYPE.BAR_STACKED,
                "pie": XL_CHART_TYPE.DOUGHNUT}[ch.get("kind", "bar")]
        if step:
            kind = XL_CHART_TYPE.LINE
        gf = s.shapes.add_chart(kind, Emu(x), Emu(y), Emu(w), Emu(h), cd)
        c = gf.chart
        c.font.size = Pt(8)
        c.font.name = t.font
        c.has_legend = len(ch["series"]) > 1 or ch.get("kind") == "pie"
        if c.has_legend:
            c.legend.position = XL_LEGEND_POSITION.BOTTOM
            c.legend.include_in_layout = False
        palette = [t.primary, t.accent, t.note, t.grey4, t.accent_text, t.grey6]
        plot = c.plots[0]
        plot.has_data_labels = True
        plot.data_labels.font.size = Pt(7)
        plot.data_labels.number_format = ch.get("number_format", "#,##0.0")
        plot.data_labels.number_format_is_linked = False
        if ch.get("kind") == "pie":
            donut = [t.primary, t.note, t.accent, t.grey4, t.band, t.grey6]   # 템플릿 p32 도넛 색 순서
            for i, pt in enumerate(plot.series[0].points):
                pt.format.fill.solid()
                pt.format.fill.fore_color.rgb = rgb(donut[i % len(donut)])
                pt.format.line.color.rgb = rgb(t.white)
            self._donut_style(s, c, plot, x, y, w, h, ch)
        else:
            for i, ser in enumerate(plot.series):
                fmt = ser.format
                if ch.get("kind") == "line":
                    fmt.line.color.rgb = rgb(palette[i % len(palette)])
                else:
                    fmt.fill.solid()
                    fmt.fill.fore_color.rgb = rgb(palette[i % len(palette)])
        if step:
            self._step_style(c, plot)
        if ch.get("kind") == "barh_stacked":
            self._barh_stacked_style(c, plot, palette)
        if ch.get("kind") == "barh":
            self._barh_order(c, plot)
        if ch.get("kind", "bar") in ("bar", "stacked"):
            self._chart_template_style(c, plot)
            if not ch.get("line"):
                c.has_title = False                       # 칸 제목(panel)이 이미 있음 — 계열 하나일 때 자동 제목 끔
            if any(v is not None and v < 0 for ser in plot.series for v in ser.values):
                from pptx.enum.chart import XL_TICK_LABEL_POSITION
                c.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW   # 음수 막대와 이름이 겹치지 않게
            if ch.get("kind") == "stacked" and len(ch["series"]) > 1:
                for i, se in enumerate(plot.series):     # 계열별 값 표시(조각별로 지울 수 있게)
                    dl = se.data_labels
                    dl.show_value = True
                    dl.number_format = ch.get("number_format", "#,##0.0")
                    dl.number_format_is_linked = False
                    dl.font.size = Pt(7)
                    dl.font.bold = True
                    if palette[i % len(palette)] in (t.primary, t.note):
                        dl.font.color.rgb = rgb(t.white)
                self._hide_small_labels(plot)            # 얇은 조각의 값은 지움(겹침 방지)
            if ch.get("line"):
                self._combo_line(c, ch, palette)
        if ch.get("title"):
            c.has_title = True
            c.chart_title.text_frame.text = self.tr(ch["title"])
            c.chart_title.text_frame.paragraphs[0].runs[0].font.size = Pt(9)

    def _step_style(self, c, plot):
        """계단선: 골드 굵은 선, 값 표시는 구간 시작점에만, 옅은 가로 눈금선, 제목 없음."""
        from pptx.enum.chart import XL_LABEL_POSITION
        t = self.t
        c.has_title = False
        pal = [t.accent, t.accent_text, t.grey4]
        for i, se in enumerate(plot.series):
            se.format.line.color.rgb = rgb(pal[i % len(pal)])
            se.format.line.width = Pt(2.25)
            se.smooth = False
            for k, pt in enumerate(se.points):
                if k % 2:
                    pt.data_label.has_text_frame = True
                    pt.data_label.text_frame.text = ""
        plot.data_labels.font.color.rgb = rgb(t.text)
        plot.data_labels.position = XL_LABEL_POSITION.ABOVE
        va = c.value_axis
        va.has_major_gridlines = True
        va.major_gridlines.format.line.color.rgb = rgb(t.rule)
        va.format.line.fill.background()
        va.tick_labels.font.size = Pt(7)
        va.tick_labels.font.color.rgb = rgb(t.note)
        c.category_axis.tick_labels.font.size = Pt(7)

    def _chart_transposed(self, s, x, y, w, h, ch, tb, pairs):
        """표의 행을 계열로, 열(series)을 항목으로 바꿔 그린다(템플릿 p23 가로 누적 막대: 항목=단계, 조각=재원)."""
        cats = []
        for ser in ch["series"]:
            lab = self.tr(next((c.get("label", ser) for c in tb["columns"] if c["key"] == ser), ser))
            cats.append(lab)
            self._log_static(lab)
        cd = CategoryChartData()
        cd.categories = cats
        any_val = False
        for i, r in pairs:
            v = r.get(ch["x"])
            name = self.tr(format_value(v.value, v.unit) if isinstance(v, Fact) else str(v))
            if ch.get("strip"):
                name = name.replace(ch["strip"], "").strip()
            self._log_static(name)
            vals = []
            for ser in ch["series"]:
                f = r.get(ser)
                val = f.value if isinstance(f, Fact) and isinstance(f.value, (int, float)) else None
                if val == 0 and ch.get("zero_blank", True):
                    val = None                          # 0 조각은 그리지 않음(값 표시도 없음)
                elif val is not None:
                    self._log_value(f"tables.{ch['table']}[{i}].{ser}", format_value(val, f.unit, "raw"), f, "raw")
                vals.append(val)
                any_val = any_val or val is not None
            cd.add_series(name, vals, number_format=ch.get("number_format", "#,##0.0"))
        if not any_val:
            self._image(s, x, y, w, h, {"kind": "차트", "note": "공개자료로 확인된 값이 없어 차트 생략"})
            return
        t = self.t
        kind = XL_CHART_TYPE.BAR_STACKED if ch.get("kind") == "barh_stacked" else XL_CHART_TYPE.COLUMN_STACKED
        gf = s.shapes.add_chart(kind, Emu(x), Emu(y), Emu(w), Emu(h), cd)
        c = gf.chart
        c.font.size = Pt(8)
        c.font.name = t.font
        c.has_legend = True
        c.legend.position = XL_LEGEND_POSITION.TOP
        c.legend.include_in_layout = False
        c.legend.font.size = Pt(7.5)
        plot = c.plots[0]
        plot.has_data_labels = True
        plot.data_labels.font.size = Pt(7)
        plot.data_labels.number_format = ch.get("number_format", "#,##0.0")
        plot.data_labels.number_format_is_linked = False
        palette = [t.note, t.grey4, t.accent, t.primary, t.band, t.grey6]
        for i, ser in enumerate(plot.series):
            ser.format.fill.solid()
            ser.format.fill.fore_color.rgb = rgb(palette[i % len(palette)])
        self._barh_stacked_style(c, plot, palette)

    def _barh_order(self, c, plot):
        """가로 막대: 표 순서대로 위에서 아래로, 값 축은 아래, 막대 굵게(템플릿 p31)."""
        t = self.t
        try:
            plot.gap_width = 60
            c.has_title = False                           # 칸 제목(panel)이 이미 있음
            from pptx.enum.chart import XL_TICK_LABEL_POSITION
            c.category_axis.reverse_order = True
            c.category_axis.tick_labels.font.size = Pt(7.5)
            c.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW   # 음수 막대와 이름이 겹치지 않게
            vx = c._chartSpace.find(".//" + qn("c:valAx")).find(qn("c:crosses"))
            if vx is not None:
                vx.set("val", "max")
            va = c.value_axis
            if all(v is None or v >= 0 for se in plot.series for v in se.values):
                va.minimum_scale = 0                       # 막대 길이가 값에 비례하게(축이 0 에서 시작)
            va.has_major_gridlines = True
            va.major_gridlines.format.line.color.rgb = rgb(t.rule)
            va.major_gridlines.format.line.width = Pt(0.5)
            va.format.line.fill.background()
            va.tick_labels.font.size = Pt(7)
            va.tick_labels.font.color.rgb = rgb(t.note)
            plot.data_labels.font.bold = True
        except Exception:  # noqa: BLE001 — 꾸밈 실패는 차트 자체에 영향 없음
            pass

    def _barh_stacked_style(self, c, plot, palette):
        """템플릿 p23: 두꺼운 가로 누적 막대, 조각 사이 틈 없음, 진한 조각 위 값은 흰 글씨, 세로 눈금선."""
        t = self.t
        try:
            plot.gap_width = 45
            plot.overlap = 100
            from pptx.enum.chart import XL_TICK_LABEL_POSITION
            ca = c.category_axis
            ca.reverse_order = True                     # 표 순서대로 위에서 아래로
            ca.tick_labels.font.size = Pt(7.5)
            ca.format.line.fill.background()
            ca.tick_label_position = XL_TICK_LABEL_POSITION.LOW
            vx = c._chartSpace.find(".//" + qn("c:valAx")).find(qn("c:crosses"))
            if vx is not None:
                vx.set("val", "max")                      # 순서를 뒤집어도 값 축은 아래
            va = c.value_axis
            va.has_major_gridlines = True
            va.major_gridlines.format.line.color.rgb = rgb(t.rule)
            va.major_gridlines.format.line.width = Pt(0.5)
            va.format.line.fill.background()
            va.tick_labels.font.size = Pt(7)
            va.tick_labels.font.color.rgb = rgb(t.note)
            dark = {t.primary.upper(), t.dark.upper(), t.note.upper()}
            for ser in plot.series:
                dl = ser.data_labels
                dl.number_format = plot.data_labels.number_format
                dl.number_format_is_linked = False
                dl.font.size = Pt(7)
                dl.font.bold = True
                try:
                    fc = str(ser.format.fill.fore_color.rgb).upper()
                except Exception:  # noqa: BLE001
                    fc = ""
                dl.font.color.rgb = rgb(t.white if fc in dark else t.text)
                dl.show_value = True
            self._hide_small_labels(plot)
        except Exception:  # noqa: BLE001 — 꾸밈 실패는 차트 자체에 영향 없음
            pass

    def _donut_style(self, s, c, plot, x, y, w, h, ch):
        """템플릿 p32 도넛: 비중(%) 표시, 가는 고리, 가운데 합계 글자, 범례 아래."""
        t = self.t
        try:
            dl = plot.series[0].data_labels              # 계열 단위로 설정(조각별 지우기와 함께 쓰려고)
            dl.show_value = False
            dl.show_percentage = True
            dl.number_format = "0%"
            dl.number_format_is_linked = False
            dl.font.size = Pt(7.5)
            dl.font.bold = True
            dl.font.color.rgb = rgb(t.white)
            dn = c._chartSpace.find(".//" + qn("c:doughnutChart"))
            hs = dn.find(qn("c:holeSize")) if dn is not None else None
            if hs is not None:
                hs.set("val", "58")
            vals = [v or 0 for v in plot.series[0].values]
            tot = sum(abs(v) for v in vals)
            dls = plot.series[0]._element.find(qn("c:dLbls"))
            for j, v in enumerate(vals):                 # 5% 미만 조각은 비중 글자를 지움(겹침)
                if dls is not None and tot and abs(v) / tot < 0.05:
                    d = dls.makeelement(qn("c:dLbl"), {})
                    d.append(dls.makeelement(qn("c:idx"), {"val": str(j)}))
                    d.append(dls.makeelement(qn("c:delete"), {"val": "1"}))
                    dls.insert(0, d)
            c.has_title = False
            c.legend.font.size = Pt(7.5)
            wide = w > h * 1.6
            pa = c._chartSpace.find(".//" + qn("c:plotArea"))
            # 넓은 칸: 도넛 왼쪽, 범례 오른쪽(템플릿 p32). 좁은 칸: 도넛 위, 범례 아래.
            px, py, pw, ph = (0.03, 0.04, 0.5, 0.92) if wide else (0.1, 0.03, 0.8, 0.78)
            self._manual_layout(pa, px, py, pw, ph, inner=True)
            if wide:
                c.legend.position = XL_LEGEND_POSITION.RIGHT
                self._manual_layout(c._chartSpace.find(".//" + qn("c:legend")), 0.56, 0.1, 0.42, 0.8)
            cx_, cy_ = x + int(w * (px + pw / 2)), y + int(h * (py + ph / 2))
        except Exception:  # noqa: BLE001 — 꾸밈 실패는 차트 자체에 영향 없음
            cx_, cy_ = x + w // 2, y + h // 2
        if ch.get("center"):
            bw = min(w, h) * 6 // 10
            segs = self.tmpl(ch["center"])
            # 큰 합계(30,258.89억원)가 고리 안에서 '30,258 / 89억원'으로 갈라지지 않게: 숫자와 단위를 두 줄로,
            # 숫자 줄이 한 줄에 들어가는 크기로 글자를 줄인다
            paras = [segs[:-1], [segs[-1]]] if len(segs) > 1 and not segs[-1].is_value else [segs]
            em = max(sum(0.6 if ord(c_) < 0x1100 else 1.0 for sg in pa_ for c_ in sg.text) for pa_ in paras)
            pt = max(5.5, min(8.5, (bw - 91440) / max(em * 12700 * 1.08, 1)))
            bh = int(len(paras) * pt * 12700 * 1.3) + 36576
            self._text(s, cx_ - bw // 2, cy_ - bh // 2, bw, bh, paras, pt, True, t.text,
                       PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)

    @staticmethod
    def _manual_layout(el, x, y, w, h, inner=False):
        """차트 요소(plotArea·legend)에 c:layout/c:manualLayout 을 넣는다(비율 0~1)."""
        if el is None:
            return
        for old in el.findall(qn("c:layout")):
            el.remove(old)
        lay = el.makeelement(qn("c:layout"), {})
        ml = el.makeelement(qn("c:manualLayout"), {})
        if inner:
            ml.append(el.makeelement(qn("c:layoutTarget"), {"val": "inner"}))
        for tag, v in (("c:xMode", "edge"), ("c:yMode", "edge")):
            ml.append(el.makeelement(qn(tag), {"val": v}))
        for tag, v in (("c:x", x), ("c:y", y), ("c:w", w), ("c:h", h)):
            ml.append(el.makeelement(qn(tag), {"val": f"{v:.3f}"}))
        lay.append(ml)
        if el.tag == qn("c:legend"):                       # legend: legendPos 다음 자리
            pos = el.find(qn("c:legendPos"))
            (pos.addnext(lay) if pos is not None else el.insert(0, lay))
        else:
            el.insert(0, lay)

    @staticmethod
    def _hide_small_labels(plot, share=0.09):
        """누적 막대에서 가장 긴 막대 대비 작은 조각의 값 표시는 지운다(글자가 조각 밖으로 넘쳐 겹침)."""
        sers = list(plot.series)
        n = max((len(list(se.values)) for se in sers), default=0)
        tot = [sum(abs(v or 0) for v in (list(se.values)[j] if j < len(list(se.values)) else 0 for se in sers))
               for j in range(n)]
        top = max(tot or [0])
        for se in sers:
            vals = list(se.values)
            dls = se._element.find(qn("c:dLbls"))
            if dls is None:
                continue
            for j, v in enumerate(vals):
                if v is None or not top or abs(v) / top >= share:
                    continue
                d = dls.makeelement(qn("c:dLbl"), {})
                d.append(dls.makeelement(qn("c:idx"), {"val": str(j)}))
                d.append(dls.makeelement(qn("c:delete"), {"val": "1"}))
                dls.insert(0, d)

    def _chart_template_style(self, c, plot):
        """템플릿 p17 막대 차트 모양: 막대 간격 좁게, 값 표시 굵게, 옅은 가로 눈금선, 축선 없음, 범례 위."""
        t = self.t
        try:
            plot.gap_width = 70
            plot.data_labels.font.bold = True
            plot.data_labels.font.color.rgb = rgb(t.text)
            va = c.value_axis
            va.has_major_gridlines = True
            va.major_gridlines.format.line.color.rgb = rgb(t.rule)
            va.major_gridlines.format.line.width = Pt(0.5)
            va.format.line.fill.background()
            va.tick_labels.font.size = Pt(7)
            va.tick_labels.font.color.rgb = rgb(t.note)
            ca = c.category_axis
            ca.format.line.color.rgb = rgb(t.rule)
            ca.tick_labels.font.size = Pt(7.5)
            if c.has_legend:
                c.legend.position = XL_LEGEND_POSITION.TOP
                c.legend.font.size = Pt(7.5)
            dark = {t.primary.upper(), t.dark.upper(), t.note.upper()}
            for ser in plot.series:                  # 진한 막대 위 값은 흰 글씨
                try:
                    fc = str(ser.format.fill.fore_color.rgb).upper()
                except Exception:  # noqa: BLE001 — 채우기 없는 계열
                    continue
                if fc in dark and c.chart_type == XL_CHART_TYPE.COLUMN_STACKED:
                    dl = ser.data_labels
                    dl.number_format = plot.data_labels.number_format
                    dl.number_format_is_linked = False
                    dl.font.size = Pt(7)
                    dl.font.bold = True
                    dl.font.color.rgb = rgb(t.white)
                    dl.show_value = True
        except Exception:  # noqa: BLE001 — 꾸밈 실패는 차트 자체에 영향 없음
            pass

    def _combo_line(self, c, ch, palette):
        """막대 + 꺾은선(오른쪽 보조축) 혼합 차트(템플릿 p17 아래). ch['line'] 의 계열을 꺾은선으로 옮긴다."""
        t = self.t
        names = {self.tr(next((col.get("label", k) for col in self.deal.table(ch["table"])["columns"]
                               if col["key"] == k), k)) for k in ch["line"]}
        pa = c._chartSpace.find(qn("c:chart")).find(qn("c:plotArea"))
        bar = pa.find(qn("c:barChart"))
        if bar is None:
            return
        moving = []
        for ser in bar.findall(qn("c:ser")):
            tx = ser.find(qn("c:tx"))
            v = tx.find(".//" + qn("c:v")) if tx is not None else None
            if v is not None and v.text in names:
                moving.append(ser)
        if not moving or len(moving) == len(bar.findall(qn("c:ser"))):
            return
        mk = lambda tag, **a: pa.makeelement(qn(tag), {k: str(v) for k, v in a.items()})
        line = mk("c:lineChart")
        line.append(mk("c:grouping", val="standard"))
        line.append(mk("c:varyColors", val="0"))
        for j, ser in enumerate(moving):
            bar.remove(ser)
            for tag in ("c:invertIfNegative", "c:spPr", "c:dLbls", "c:shape"):
                for el in ser.findall(qn(tag)):
                    ser.remove(el)
            col = t.accent if j == 0 else palette[(j + 2) % len(palette)]
            sp = mk("c:spPr")
            ln = mk("a:ln", w=28575, cap="rnd")
            sf = mk("a:solidFill"); sf.append(mk("a:srgbClr", val=col)); ln.append(sf)
            sp.append(ln)
            marker = mk("c:marker")
            marker.append(mk("c:symbol", val="circle")); marker.append(mk("c:size", val=5))
            msp = mk("c:spPr"); mf = mk("a:solidFill"); mf.append(mk("a:srgbClr", val=col)); msp.append(mf)
            mln = mk("a:ln"); mlf = mk("a:solidFill"); mlf.append(mk("a:srgbClr", val=col)); mln.append(mlf); msp.append(mln)
            marker.append(msp)
            dl = mk("c:dLbls")
            nf = mk("c:numFmt", formatCode=ch.get("line_format", "0.0"), sourceLinked="0"); dl.append(nf)
            dsp = mk("c:spPr"); dsp.append(mk("a:noFill")); dl.append(dsp)
            txpr = mk("c:txPr"); bp = mk("a:bodyPr"); txpr.append(bp); txpr.append(mk("a:lstStyle"))
            ap = mk("a:p"); ppr = mk("a:pPr"); dr = mk("a:defRPr", sz=750, b=1)
            df = mk("a:solidFill"); df.append(mk("a:srgbClr", val=t.accent_text)); dr.append(df)
            ppr.append(dr); ap.append(ppr); ap.append(mk("a:endParaRPr", lang="ko-KR")); txpr.append(ap); dl.append(txpr)
            dl.append(mk("c:dLblPos", val="t"))
            for tag in ("c:showLegendKey", "c:showVal", "c:showCatName", "c:showSerName", "c:showPercent", "c:showBubbleSize"):
                dl.append(mk(tag, val="1" if tag == "c:showVal" else "0"))
            # c:ser 자식 순서: idx, order, tx, spPr, marker, dLbls, …, cat, val, smooth
            tx = ser.find(qn("c:tx"))
            tx.addnext(sp); sp.addnext(marker); marker.addnext(dl)
            ser.append(mk("c:smooth", val="0"))
            line.append(ser)
        line.append(mk("c:marker", val="1"))
        line.append(mk("c:axId", val="70001"))
        line.append(mk("c:axId", val="70002"))
        bar.addnext(line)
        # 템플릿처럼 막대는 아래쪽, 선은 위쪽에 놓이게 축 범위를 잡는다(겹침 방지)
        tb = self.deal.table(ch["table"])
        num = lambda v: v.value if isinstance(v, Fact) and isinstance(v.value, (int, float)) else None
        bar_keys = [k for k in ch["series"] if k not in ch["line"]]
        stacked = ch.get("kind") == "stacked"
        bvals = [(sum(num(r.get(k)) or 0 for k in bar_keys) if stacked else max([num(r.get(k)) or 0 for k in bar_keys] or [0]))
                 for r in tb["rows"]]
        lvals = [num(r.get(k)) for r in tb["rows"] for k in ch["line"] if num(r.get(k)) is not None]
        bmax = max(bvals or [0])
        if bmax > 0:
            c.value_axis.maximum_scale = bmax * 1.75
            c.value_axis.minimum_scale = 0
        lmax, lmin = max(lvals or [0]), min(lvals or [0])
        lscale = None
        if lvals and lmax > 0:
            span = (lmax - min(lmin, 0)) or lmax
            lscale = (min(lmin, 0) - span * 1.3, lmax + span * 0.15)
        for i, ser in enumerate(bar.findall(qn("c:ser"))):          # 막대: 진회색·연회색(템플릿)
            sp = ser.find(qn("c:spPr"))
            if sp is not None:
                for el in sp.iter(qn("a:srgbClr")):
                    el.set("val", (t.primary, t.grey4, t.note)[i % 3])
                    break
        axes = [el for el in pa if el.tag in (qn("c:catAx"), qn("c:valAx"))]
        cat = mk("c:catAx")
        for el in (mk("c:axId", val="70001"), self._scaling(mk), mk("c:delete", val="1"), mk("c:axPos", val="b"),
                   mk("c:majorTickMark", val="none"), mk("c:minorTickMark", val="none"),
                   mk("c:tickLblPos", val="nextTo"), mk("c:crossAx", val="70002"), mk("c:crosses", val="autoZero"),
                   mk("c:auto", val="1"), mk("c:lblAlgn", val="ctr"), mk("c:lblOffset", val="100"), mk("c:noMultiLvlLbl", val="0")):
            cat.append(el)
        val = mk("c:valAx")
        nfv = mk("c:numFmt", formatCode=ch.get("line_format", "0.0"), sourceLinked="0")
        vsp = mk("c:spPr"); vln = mk("a:ln"); vln.append(mk("a:noFill")); vsp.append(vln)
        vtx = mk("c:txPr"); vtx.append(mk("a:bodyPr")); vtx.append(mk("a:lstStyle"))
        vp = mk("a:p"); vpp = mk("a:pPr"); vdr = mk("a:defRPr", sz=700)
        vdf = mk("a:solidFill"); vdf.append(mk("a:srgbClr", val=t.note)); vdr.append(vdf)
        vpp.append(vdr); vp.append(vpp); vp.append(mk("a:endParaRPr", lang="ko-KR")); vtx.append(vp)
        for el in (mk("c:axId", val="70002"), self._scaling(mk, lscale), mk("c:delete", val="0"), mk("c:axPos", val="r"), nfv,
                   mk("c:majorTickMark", val="none"), mk("c:minorTickMark", val="none"),
                   mk("c:tickLblPos", val="none" if lscale else "nextTo"),
                   vsp, vtx, mk("c:crossAx", val="70001"), mk("c:crosses", val="max"), mk("c:crossBetween", val="between")):
            val.append(el)
        axes[-1].addnext(cat)
        cat.addnext(val)
        if not c.has_legend:
            c.has_legend = True
            c.legend.position = XL_LEGEND_POSITION.TOP
            c.legend.include_in_layout = False
            c.legend.font.size = Pt(7.5)

    @staticmethod
    def _scaling(mk, rng=None):
        sc = mk("c:scaling")
        sc.append(mk("c:orientation", val="minMax"))
        if rng:                                      # c:scaling 자식 순서: orientation, max, min
            sc.append(mk("c:max", val=f"{rng[1]:.6g}"))
            sc.append(mk("c:min", val=f"{rng[0]:.6g}"))
        return sc

    # ================================================================ layout
    BODY = (502920, 1828800, 11185855, 4114800)   # x, y, w, h (각주·바닥 골드선 위까지)

    def _blocks(self, s, blocks: list[tuple[str, object]], area=None):
        """블록들을 본문 영역에 격자로 배치. block=(kind, payload)."""
        x, y, w, h = area or self.BODY
        n = len(blocks)
        if n == 0:
            return
        gap = 182880
        if n == 1:
            cells = [(x, y, w, h)]
        elif n == 2:
            k0, k1 = blocks[0][0], blocks[1][0]
            r = 0.62 if k1 == "bullets" else 0.38 if k0 == "bullets" else 0.5
            w0 = int((w - gap) * r)
            cells = [(x, y, w0, h), (x + w0 + gap, y, w - w0 - gap, h)]
        else:
            cols = 2
            nrows = math.ceil(n / cols)
            ch = (h - gap * (nrows - 1)) // nrows
            cw = (w - gap) // 2
            cells = []
            for i in range(n):
                rr, cc = divmod(i, cols)
                if i == n - 1 and n % 2 == 1:
                    cells.append((x, y + rr * (ch + gap), w, ch))
                else:
                    cells.append((x + cc * (cw + gap), y + rr * (ch + gap), cw, ch))
        overflow = []
        for (kind, payload), (bx, by, bw, bh) in zip(blocks, cells):
            if kind == "table":
                tname, st = (payload if isinstance(payload, tuple) else (payload, 0))
                nxt = self._table(s, bx, by, bw, bh, tname, start=st)
                if nxt is not None:
                    overflow.append((tname, nxt))
            elif kind == "kv":
                self._kv(s, bx, by, bw, bh, payload.get("rows", []), payload.get("title"))
            elif kind == "bullets":
                self._bullets(s, bx, by, bw, bh, payload.get("items", []), payload.get("title"),
                              size=10 if n <= 2 else 9)
            elif kind == "image":
                self._image(s, bx, by, bw, bh, payload)
            elif kind == "chart":
                self._chart(s, bx, by, bw, bh, payload)
        return overflow

    # ---------------------------------------------------------- 격자 배치
    def _grid(self, s, rows: list, area=None, heights=None):
        """rows: [[block, block], [block]]. block 은 {kind, w(비율), ...}. 넘친 표 목록을 돌려준다."""
        x, y, w, h = area or self.BODY
        gap = 137160
        rows = [r if isinstance(r, list) else [r] for r in rows if r]
        if not rows:
            return []
        hs = heights or [1] * len(rows)
        hs = (list(hs) + [1] * len(rows))[:len(rows)]
        avail = h - gap * (len(rows) - 1)
        overflow = []
        yy = y
        for r, hf in zip(rows, hs):
            rh = int(avail * hf / sum(hs))
            ws = [b.get("w", 1) for b in r]
            aw = w - gap * (len(r) - 1)
            xx = x
            for b, wf in zip(r, ws):
                bw = int(aw * wf / sum(ws))
                ov = self._block(s, b, xx, yy, bw, rh)
                if ov:
                    overflow.append(ov)
                xx += bw + gap
            yy += rh + gap
        return overflow

    def _block(self, s, b: dict, x, y, w, h):
        kind = b.get("kind")
        if kind == "table":
            nxt = self._table(s, x, y, w, h, b["name"], max_font=b.get("font", 9), heat=b.get("heat", False),
                              title=b.get("title"), emph_cols=b.get("emph"))
            return (b["name"], nxt) if nxt is not None else None
        if kind == "kv":
            self._kv(s, x, y, w, h, b.get("rows", []), b.get("title"))
        elif kind == "bullets":
            self._bullets(s, x, y, w, h, b.get("items", []), b.get("title"), size=b.get("size", 9))
        elif kind == "image":
            self._image(s, x, y, w, h, {**b, "kind": b.get("label", "이미지")})
        elif kind == "chart":
            top = y
            if b.get("panel"):
                self._panel_title(s, x, y, w, b["panel"])
                top += 246888
            self._chart(s, x, top, w, y + h - top, {**b, "kind": b.get("kind_", "bar")})
        elif kind == "cards":
            self._cards(s, x, y, w, h, b)
        elif kind == "kpis":
            self._kpis(s, x, y, w, h, b.get("items", []))
        elif kind == "timeline":
            self._timeline(s, x, y, w, h, b)
        elif kind == "numbered":
            self._numbered(s, x, y, w, h, b)
        elif kind == "tags":
            self._tags(s, x, y, w, h, b)
        elif kind == "stack":
            self._stack(s, x, y, w, h, b)
        elif kind == "gantt":
            self._gantt(s, x, y, w, h, b)
        elif kind == "photos":
            self._photos(s, x, y, w, h, b)
        elif kind == "twin":
            self._twin(s, x, y, w, h, b)
        elif kind == "meters":
            self._meters(s, x, y, w, h, b)
        elif kind == "section":
            self._section(s, x, y, w, h, b)
        elif kind == "labels":
            self._labels(s, x, y, w, h, b)
        elif kind == "arrows":
            self._arrows(s, x, y, w, h, b)
        elif kind == "legend":
            self._legend(s, x, y, w, h, b)
        elif kind == "column":
            ov = self._grid(s, [[c] for c in b.get("blocks", [])], area=(x, y, w, h), heights=b.get("heights"))
            return ov[0] if ov else None
        else:
            raise ValueError(f"알 수 없는 블록 {kind}")
        return None

    def _heat(self, v, lo, hi):
        """값이 클수록 진한 바탕(민감도 표). 흰색 → 템플릿 강조 노랑(FFE6A3)."""
        r = (v - lo) / (hi - lo)
        a = (0xFF, 0xFF, 0xFF)
        hx = self.t.heat_hi
        b_ = (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))
        c = tuple(int(a[i] + (b_[i] - a[i]) * r) for i in range(3))
        return "%02X%02X%02X" % c

    def _kpis(self, s, x, y, w, h, kpis):
        """핵심 지표 칸(템플릿 하단 지표표): 진회색 머리 + 흰 칸에 골드 큰 값 + 회색 보조 줄."""
        t = self.t
        n = max(len(kpis), 1)
        gap = 91440
        kw = (w - gap * (n - 1)) // n
        for i, k in enumerate(kpis):
            kx = x + i * (kw + gap)
            head = min(h * 30 // 100, 256032)
            self._box(s, kx, y, kw, head, fill=t.primary)
            self._text(s, kx, y, kw, head, k.get("label", ""), 8.5, True, t.white,
                       PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            self._log_static(k.get("label", ""))
            body = h - head
            self._box(s, kx, y + head, kw, body, fill=t.white, line=t.rule)
            self._box(s, kx, y + h - 18288, kw, 18288, fill=t.accent)
            vh = body * 62 // 100 if k.get("sub") else body
            self._text(s, kx, y + head, kw, vh, self.tmpl(k.get("value", "")), 16, True,
                       t.accent_text, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            if k.get("sub"):
                self._text(s, kx, y + head + vh, kw, body - vh - 18288, self.tmpl(k["sub"]), 7.5, False, t.muted,
                           PP_ALIGN.CENTER, MSO_ANCHOR.TOP)

    def _meters(self, s, x, y, w, h, b):
        """지표 막대 목록(템플릿 p14 오른쪽): 골드 큰 값 + 이름, 아래 가는 막대(값/기준 비율만큼 채움).
        items: [{label, value: '{path}%', bar: path, max: 100(기본), note: '보조 줄'}]."""
        t = self.t
        top = y
        if b.get("title"):
            self._panel_title(s, x, y, w, b["title"])
            top += 246888
        items = b.get("items", [])
        n = max(len(items), 1)
        gap = 91440
        track = 45720
        wide = b.get("across", w > 4572000)      # 넓은 자리: 가로로 나란히(칸마다 이름 위·값 아래)
        if wide:
            gap = 228600
            cw = (w - gap * (n - 1)) // n
            rh = min(y + h - top, 914400)
            cells = [(x + i * (cw + gap), top, cw) for i in range(n)]
        else:
            rh = min((y + h - top - gap * (n - 1)) // n, 731520)
            cells = [(x, top + i * (rh + gap), w) for i in range(n)]
        for i, it in enumerate(items):
            x_, ry, w_ = cells[i]
            vh = rh - track - 201168
            if wide:
                lh = 201168
                self._text(s, x_, ry, w_, lh, self.tmpl(it.get("label", "")), 8.5, True, t.text,
                           PP_ALIGN.LEFT, MSO_ANCHOR.TOP)
                self._text(s, x_, ry + lh, w_, vh - lh, self.tmpl(it.get("value", "")), 16, True, t.accent_text,
                           PP_ALIGN.LEFT, MSO_ANCHOR.BOTTOM)
            else:
                vw = w_ * 52 // 100
                self._text(s, x_, ry, vw, vh, self.tmpl(it.get("value", "")), 16, True, t.accent_text,
                           PP_ALIGN.LEFT, MSO_ANCHOR.BOTTOM)
                self._text(s, x_ + vw, ry, w_ - vw, vh, self.tmpl(it.get("label", "")), 8.5, True, t.text,
                           PP_ALIGN.RIGHT, MSO_ANCHOR.BOTTOM)
            x, w = x_, w_
            by = ry + vh + 45720
            self._box(s, x, by, w, track, fill=t.light2)
            ratio = None
            if it.get("bar"):
                f = self.deal.get(it["bar"])
                mx = it.get("max", 100)
                if isinstance(mx, str):
                    mf = self.deal.get(mx)
                    mx = None if mf.is_blank else mf.value
                if not f.is_blank and isinstance(f.value, (int, float)) and mx:
                    ratio = max(0.0, min(1.0, float(f.value) / float(mx)))
            if ratio:
                self._box(s, x, by, max(int(w * ratio), 18288), track, fill=t.accent)
            if it.get("note"):
                self._text(s, x, by + track + 9144, w, rh - vh - track - 54864, self.tmpl(it["note"]), 7, False,
                           t.muted, PP_ALIGN.LEFT, MSO_ANCHOR.TOP)

    def _num_of(self, path):
        f = self.deal.get(path) if path else Fact.blank()
        return None if f.is_blank or not isinstance(f.value, (int, float)) else f.value

    def _section(self, s, x, y, w, h, b):
        """층별 단면(템플릿 p6): 지상 층(옅은 회색)·지하 층(진한 회색)을 쌓고 GL 선, 오른쪽에 층수·면적 설명.
        above/below: 층수 경로. above_label/below_label: 설명 문구. 층수가 빈칸이면 윤곽만 그리고 '층수 확인 필요'."""
        t = self.t
        top = y
        if b.get("title"):
            self._panel_title(s, x, y, w, b["title"])
            top += 246888
        fa, fb = self._num_of(b.get("above")), self._num_of(b.get("below"))
        avail = y + h - top - 91440
        bw = w * 40 // 100
        bx = x + w * 6 // 100
        lx = bx + bw + 182880
        lw = x + w - lx
        if fa is None:
            gy = top + avail * 72 // 100
            self._box(s, bx, top + 91440, bw, gy - top - 91440, fill=t.light2, line=t.grey4)
            self._box(s, bx, gy, bw, avail - (gy - top), fill=t.grey6, line=t.grey4)
            self._text(s, bx, top, bw, gy - top, "층수 확인 필요", 8, False, t.blank, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        else:
            na, nb = int(round(fa)), int(round(fb or 0))
            n = max(na + nb, 1)
            fh = min(avail // n, 164592)
            gy = top + (avail - fh * n) // 2 + fh * na
            step = max(1, -(-na // 40))            # 40층을 넘으면 몇 층씩 묶어 한 칸
            cells_a = -(-na // step)
            fa_h = fh * na // max(cells_a, 1)
            for i in range(cells_a):
                yy = gy - (i + 1) * fa_h
                fill = t.accent if b.get("podium") and i < int(b["podium"]) else t.light2
                self._box(s, bx, yy, bw, fa_h - 9144, fill=fill, line=t.grey4)
            cells_b = -(-nb // step) if nb else 0
            fb_h = fh * nb // max(cells_b, 1) if nb else 0
            for i in range(cells_b):
                self._box(s, bx, gy + i * fb_h + 9144, bw, fb_h - 9144, fill=t.grey4, line=t.muted)
        self._box(s, x, gy, w, 12700, fill=t.dark)
        self._text(s, x, gy - 182880, bx - x, 182880, "GL", 7, True, t.muted, PP_ALIGN.LEFT, MSO_ANCHOR.BOTTOM)
        lab_h = 420624
        if b.get("above_label"):
            self._box(s, lx, gy - lab_h - 91440, 18288, lab_h, fill=t.accent)
            self._text(s, lx + 64008, gy - lab_h - 91440, lw - 64008, lab_h, self.tmpl(b["above_label"]), 8.5, True,
                       t.text, PP_ALIGN.LEFT, MSO_ANCHOR.MIDDLE)
        if b.get("below_label"):
            self._box(s, lx, gy + 91440, 18288, lab_h, fill=t.grey4)
            self._text(s, lx + 64008, gy + 91440, lw - 64008, lab_h, self.tmpl(b["below_label"]), 8.5, True,
                       t.text, PP_ALIGN.LEFT, MSO_ANCHOR.MIDDLE)

    def _labels(self, s, x, y, w, h, b):
        """진회색 라벨 행(템플릿 p29 오른쪽): 왼쪽 진회색 상자에 흰 글자 이름, 오른쪽 옅은 바탕에 설명.
        items: [{label, text}] — text 는 경로 서식 가능."""
        t = self.t
        top = y
        if b.get("title"):
            self._panel_title(s, x, y, w, b["title"])
            top += 246888
        items = b.get("items", [])
        n = max(len(items), 1)
        gap = 73152
        rh = min((y + h - top - gap * (n - 1)) // n, 548640)
        lw = min(w * 28 // 100, 1600200)
        for i, it in enumerate(items):
            ry = top + i * (rh + gap)
            self._box(s, x, ry, lw, rh, fill=t.primary)
            self._text(s, x, ry, lw, rh, self.tmpl(it.get("label", "")), 8.5, True, t.white,
                       PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            self._box(s, x + lw, ry, w - lw, rh, fill=t.light2)
            self._text(s, x + lw + 91440, ry, w - lw - 137160, rh, self.tmpl(it.get("text", "")), 8, False, t.text,
                       PP_ALIGN.LEFT, MSO_ANCHOR.MIDDLE)

    def _arrows(self, s, x, y, w, h, b):
        """화살표 카드(템플릿 p32 오른쪽): 진회색 머리 · 설명 한 줄 · 옅은 노랑 칸에 큰 값 · 회색 칸에 위 화살표와 보조 글.
        items: [{label, sub, value, note}] 한 줄에 cols(기본 3)개씩."""
        t = self.t
        top = y
        if b.get("title"):
            self._panel_title(s, x, y, w, b["title"])
            top += 246888
        items = b.get("items", [])
        if not items:
            return
        cols = min(b.get("cols", 3), len(items))
        nrows = -(-len(items) // cols)
        gx, gy = 91440, 137160
        cw = (w - gx * (cols - 1)) // cols
        ch = (y + h - top - gy * (nrows - 1)) // nrows
        for i, it in enumerate(items):
            cx = x + (i % cols) * (cw + gx)
            cy = top + (i // cols) * (ch + gy)
            hh = min(ch * 18 // 100, 274320)
            sh_ = min(ch * 16 // 100, 237744)
            vh = (ch - hh - sh_) * 46 // 100
            gh = ch - hh - sh_ - vh
            self._box(s, cx, cy, cw, hh, fill=t.primary)
            self._text(s, cx, cy, cw, hh, self.tmpl(it.get("label", "")), 9.5, True, t.white,
                       PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            if it.get("sub"):
                self._text(s, cx, cy + hh, cw, sh_, self.tmpl(it["sub"]), 8, False, t.text,
                           PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            vy = cy + hh + sh_
            self._box(s, cx, vy, cw, vh, fill=t.highlight)
            segs = self.tmpl(it.get("value", ""))
            self._text(s, cx + 45720, vy, cw - 91440, vh, segs, 13 if len(plain(segs)) <= 11 else 10, True, t.accent_text,
                       PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            gy0 = vy + vh
            self._box(s, cx, gy0, cw, gh, fill=t.grey4)
            aw = min(cw // 5, 365760)
            ah = min(gh * 45 // 100, 393192)
            arr = self._box(s, cx + (cw - aw) // 2, gy0 - ah // 3, aw, ah, fill=t.note, shape=MSO_SHAPE.UP_ARROW)
            if it.get("note"):
                ny = gy0 - ah // 3 + ah
                self._text(s, cx + 45720, ny, cw - 91440, gy0 + gh - ny, self.tmpl(it["note"]), 7.5, False, t.white,
                           PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)

    CIRCLED = "①②③④⑤⑥⑦⑧⑨"

    def _cards(self, s, x, y, w, h, b):
        """①②③ 비교 카드: 번호·항목명·큰 값·보조 줄."""
        t = self.t
        top = y
        if b.get("title"):
            self._panel_title(s, x, y, w, b["title"])
            top += 246888
        items = b.get("items", [])
        n = max(len(items), 1)
        vertical = b.get("stack", w < 4000000)
        gap = 91440
        if vertical:
            ch = (y + h - top - gap * (n - 1)) // n
            cells = [(x, top + i * (ch + gap), w, ch) for i in range(n)]
        else:
            cw = (w - gap * (n - 1)) // n
            cells = [(x + i * (cw + gap), top, cw, y + h - top) for i in range(n)]
        for i, (it, (cx, cy, cw, ch)) in enumerate(zip(items, cells)):
            self._box(s, cx, cy, cw, ch, fill=t.light2)
            self._box(s, cx, cy, cw, 27432, fill=t.primary)
            self._text(s, cx + 45720, cy + 45720, 320040, 280000, self.CIRCLED[i % 9], 13, True, t.accent_text)
            self._text(s, cx + 365760, cy + 45720, cw - 411480, 280000, it.get("label", ""), 9.5, True, t.text,
                       anchor=MSO_ANCHOR.MIDDLE)
            self._log_static(it.get("label", ""))
            val_h = min(ch * 45 // 100, 480000)
            val = self.tmpl(it.get("value", ""))
            subs = it.get("sub") or []
            subs = [subs] if isinstance(subs, str) else subs
            if "".join(sg.text for sg in val).strip() in ("0억원", "0원", "0만원"):
                val, subs = [Segment(it.get("zero", "미사용"))], []      # 쓰지 않는 재원은 0억원·금리 대신 '미사용'(카드별 zero 로 바꿈)
            self._text(s, cx + 45720, cy + 320040, cw - 91440, val_h, val, 16, True,
                       t.text, PP_ALIGN.RIGHT if vertical else PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            if subs:
                self._text(s, cx + 45720, cy + 320040 + val_h, cw - 91440, ch - 340000 - val_h,
                           [self.tmpl(z) for z in subs], 7.5, False, t.muted,
                           PP_ALIGN.RIGHT if vertical else PP_ALIGN.CENTER)

    def _timeline(self, s, x, y, w, h, b):
        """사업 일정: 가로 선 위 이정표. items: [{date, label, note}] 또는 table+열 이름."""
        t = self.t
        top = y
        if b.get("title"):
            self._panel_title(s, x, y, w, b["title"])
            top += 246888
        items = list(b.get("items") or [])
        if b.get("table"):
            tb = self.deal.table(b["table"])
            if tb:
                if tb.get("source_id"):
                    self._cur_sources.add(tb["source_id"])
                for i, r in enumerate(tb["rows"]):
                    items.append({"date": r.get(b.get("date", "date")), "label": r.get(b.get("label", "label")),
                                  "note": r.get(b.get("note", "note")), "_row": i})
        if not items:
            self._image(s, x, top, w, y + h - top, {"kind": "사업 일정", "note": "일정 자료 없음"})
            return
        n = len(items)
        mid = top + (y + h - top) // 2
        self._box(s, x, mid - 13716, w, 27432, fill=t.note)
        step = w // n
        for i, it in enumerate(items):
            cx = x + step * i + step // 2
            dot = self._box(s, cx - 91440, mid - 91440, 182880, 182880,
                            fill=t.primary if i % 2 == 0 else t.white, line=t.primary, shape=MSO_SHAPE.OVAL)
            for key, yy, size, bold, col in (("date", mid - 420000, 11, True, t.text),
                                             ("label", mid + 137160, 9, True, t.accent_text),
                                             ("note", mid + 360000, 7.5, False, t.muted)):
                v = it.get(key)
                if v is None or v == "":
                    continue
                if isinstance(v, Fact):
                    txt = format_value(v.value, v.unit)
                    segs = [Segment(txt, path=f"tables.{b['table']}[{it['_row']}].{b.get(key, key)}",
                                    blank=v.is_blank)]
                else:
                    segs = self.tmpl(str(v))
                self._text(s, cx - step // 2, yy, step, 300000 if key != "date" else 300000, segs, size, bold, col,
                           PP_ALIGN.CENTER)

    def _numbered(self, s, x, y, w, h, b):
        """01~04 번호 + 한 줄 제목 + 본문(투자 하이라이트 축약형)."""
        t = self.t
        items = b.get("items", [])
        n = max(len(items), 1)
        cols = b.get("cols", 2 if n >= 4 else 1)
        rows = math.ceil(n / cols)
        gap = 137160
        cw = (w - gap * (cols - 1)) // cols
        ch = (h - gap * (rows - 1)) // rows
        if b.get("max_h"):                                 # 항목이 적으면 위에 모아 빈 띠를 줄인다(템플릿 p24 목록)
            ch = min(ch, int(b["max_h"] * 914400))
        for i, it in enumerate(items):
            r, c = divmod(i, cols)
            cx, cy = x + c * (cw + gap), y + r * (ch + gap)
            sq = 420624
            nb = self._box(s, cx, cy, sq, sq, fill=t.primary)
            self._text(s, 0, 0, 0, 0, f"{i + 1:02d}", 14, True, t.white, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE,
                       shape=nb)
            self._text(s, cx + sq + 91440, cy, cw - sq - 91440, sq, self.tmpl(it.get("title", "")), 11.5, True,
                       t.accent_text, anchor=MSO_ANCHOR.MIDDLE)
            self._box(s, cx, cy + sq + 45720, cw, 9144, fill=t.rule)
            paras = [[Segment("▪  ", color=t.accent_text)] + self.tmpl(z) for z in it.get("bullets", [])]
            if paras:
                self._text(s, cx + sq + 91440, cy + sq + 91440, cw - sq - 91440, ch - sq - 91440, paras, 9,
                           False, t.text)

    # ------------------------------------------------ 템플릿 레이아웃 부품
    def _num(self, ref):
        """경로·상수·[경로, 상수…](합) → (숫자 | None, 쓴 경로 목록). 값이 하나라도 비면 None."""
        refs = ref if isinstance(ref, list) else [ref]
        tot, used = 0.0, []
        for r in refs:
            if isinstance(r, (int, float)):
                tot += r
                continue
            f = self.deal.get(str(r))
            if f is None or f.is_blank or not isinstance(f.value, (int, float)):
                return None, used
            tot += f.value
            used.append(str(r))
        return tot, used

    def _tags(self, s, x, y, w, h, b):
        """진회색 태그 줄(템플릿 p25 왼쪽 위): 진회색 칸(층·이름) · 골드 칸(큰 값 + 작은 설명) · 옅은 노랑 칸(한 줄 글).
        table 의 행을 위에서부터 max 개(기본 4)까지: tag · value(fmt, suffix) · sub · text 열 키."""
        t = self.t
        tb = self.deal.table(b.get("table", ""))
        top = y
        if b.get("title"):
            self._panel_title(s, x, y, w, b["title"])
            top += 246888
        rows = (tb or {}).get("rows", [])[:b.get("max", 4)]
        if not rows:
            return
        gy = 64008
        rh = min((y + h - top - gy * (len(rows) - 1)) // len(rows), 548640)
        w1, w2 = w * 17 // 100, w * 30 // 100
        w3 = w - w1 - w2 - 2 * 18288
        tn = b["table"]
        for i, r in enumerate(rows):
            ry = top + i * (rh + gy)
            tag = r.get(b.get("tag", ""))
            self._box(s, x, ry, w1, rh, fill=t.primary)
            ttxt = format_value(tag.value, tag.unit, None) if isinstance(tag, Fact) else str(tag or "")
            self._text(s, x, ry, w1, rh, ttxt, 11 if len(ttxt) <= 4 else 9, True, t.white, PP_ALIGN.CENTER,
                       MSO_ANCHOR.MIDDLE)
            if isinstance(tag, Fact):
                self._log_value(f"tables.{tn}[{i}].{b['tag']}", ttxt, tag)
            v = r.get(b.get("value", ""))
            x2 = x + w1 + 18288
            self._box(s, x2, ry, w2, rh, fill=t.accent)
            paras = []
            if isinstance(v, Fact):
                vt = format_value(v.value, v.unit, b.get("fmt"))
                paras.append([Segment(vt, path=f"tables.{tn}[{i}].{b['value']}", blank=v.is_blank, spec=b.get("fmt")),
                              Segment(b.get("suffix", ""))])
            sub = r.get(b["sub"]) if b.get("sub") in r else b.get("sub_label")
            box = self._text(s, x2, ry, w2, rh, paras or "", 12, True, t.primary, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            if sub:
                sp = box.text_frame.add_paragraph()
                sp.alignment = PP_ALIGN.CENTER
                self._run(sp, sub.value if isinstance(sub, Fact) else str(sub), 7.5, False, t.primary)
            x3 = x2 + w2 + 18288
            self._box(s, x3, ry, w3, rh, fill=t.highlight)
            tx = r.get(b.get("text", ""))
            ttx = format_value(tx.value, tx.unit, None) if isinstance(tx, Fact) else str(tx or "")
            if ttx and b.get("text_prefix"):
                self._log_static(b["text_prefix"])
                ttx = b["text_prefix"] + ttx
            self._text(s, x3, ry, w3, rh, ttx, 9.5, False, t.text, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            if isinstance(tx, Fact):
                self._log_value(f"tables.{tn}[{i}].{b['text']}", ttx, tx)

    def _summary_strip(self, s, x, y, w, h, title, items):
        """요약 띠(템플릿 p27·p29): 왼쪽 골드 테두리 제목 칸 + 오른쪽 불릿 줄 + 아래 괘선."""
        t = self.t
        lw = 1463040
        self._box(s, x, y, lw, h - 64008, fill=t.highlight, line=t.accent)
        self._text(s, x, y, lw, h - 64008, title or "핵심 요약", 11, True, t.accent_text, PP_ALIGN.CENTER,
                   MSO_ANCHOR.MIDDLE)
        # 글자 크기: 템플릿 제목 아래 요약(22.8pt, 25.4in 폭) ≈ 이 장(13.3in) 12pt — 4줄이 들어가게 11pt
        paras = [[Segment("▪  ", color=t.accent_text)] + self.tmpl(z) for z in items]
        box = self._text(s, x + lw + 91440, y, w - lw - 91440, h - 64008, paras, 11, False, t.text,
                         anchor=MSO_ANCHOR.MIDDLE)
        for p in box.text_frame.paragraphs:
            p.space_after = Pt(2)
        self._box(s, x, y + h - 27432, w, 9144, fill=t.rule)

    def _strip_height(self, items, w):
        """불릿 글자 수로 줄 수를 어림해 요약 띠 높이를 정한다(11pt 한 줄 ≈ 0.23in)."""
        per_line = max(int((w - 1554480) / 145000), 30)
        lines = 0
        for z in items:
            txt = "".join(seg.text for seg in self.tmpl(z)) if isinstance(z, str) else str(z)
            lines += max(1, -(-len(txt) // per_line))
        return min(max(lines, 2) * 210312 + 128016, 1325880)

    TONES = ("primary", "grey4", "accent", "note", "grey6")

    def _stack(self, s, x, y, w, h, b):
        """자본 구조 막대(템플릿 p24 가운데): 세로 누적 막대 + 오른쪽 이름·금액.
        items: [{label, value: 경로 | [경로…]}] 위에서 아래 순서. 금액은 Fact 값 그대로 쓴다."""
        t = self.t
        top = y
        if b.get("title"):
            self._panel_title(s, x, y, w, b["title"])
            top += 246888
        rows = []
        for it in b.get("items", []):
            v, used = self._num(it.get("value"))
            if v is None or v <= 0:
                continue
            rows.append((it, v, used))
        if not rows:
            self._image(s, x, top, w, y + h - top, {"kind": b.get("title") or "자본 구조", "note": "금액 자료 없음"})
            return
        tot = sum(v for _, v, _ in rows)
        bh = y + h - top - 45720
        bw = min(w * 42 // 100, 1645920)
        yy = top
        mn = min(228600, bh // len(rows))
        for i, (it, v, used) in enumerate(rows):
            sh = mn + int((bh - mn * len(rows)) * v / tot)
            if i == len(rows) - 1:
                sh = top + bh - yy
            tone = getattr(t, it.get("tone") or self.TONES[i % len(self.TONES)])
            dark = tone in (t.primary, t.note, t.dark)
            self._box(s, x, yy, bw, sh, fill=tone, line=t.white)
            self._text(s, x, yy, bw, sh, it.get("label", ""), 8.5, True, t.white if dark else t.text,
                       PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            self._log_static(it.get("label", ""))
            lx = x + bw + 91440
            self._box(s, lx - 91440, yy + sh // 2, 73152, 9144, fill=t.note)
            val = self.deal.get(used[0]) if len(used) == 1 else None
            segs = ([Segment(format_value(val.value, val.unit), path=used[0])] if val is not None
                    else self.tmpl(it.get("text", "")))
            self._text(s, lx, yy, x + w - lx, sh, [Segment(it.get("label", "") + "  ", color=t.text)] + segs
                       + [Segment(it.get("unit") or (val.unit if val is not None else "") or "")],
                       8.5, True, t.accent_text, anchor=MSO_ANCHOR.MIDDLE)
            yy += sh

    def _twin_side(self, side: dict):
        """twin 한쪽의 [(이름, 값, Segment)] 와 합계 Segment. table(합계 행 제외) 또는 items(경로)."""
        out, total = [], None
        tname = side.get("table")
        if tname:
            tb = self.deal.table(tname) or {}
            xk, vk = side.get("x", "item"), side.get("v", "amount")
            fmt = next((c.get("fmt") for c in tb.get("columns", []) if c["key"] == vk), None)
            for i, r in enumerate(tb.get("rows") or []):
                lab, f = r.get(xk), r.get(vk)
                lab = lab.value if isinstance(lab, Fact) else lab
                if not isinstance(f, Fact) or not isinstance(f.value, (int, float)):
                    continue
                # 막대 칸 금액은 본문 기본 자릿수(억원 소수 1자리)로 — 표의 소수 2자리를 그대로 쓰면 빽빽함
                seg = Segment(format_value(f.value, f.unit), path=f"tables.{tname}[{i}].{vk}")
                if r.get("_total") or str(lab).strip() in self.TOTAL_LABELS:
                    total = seg
                elif f.value > 0:
                    out.append((str(lab), f.value, seg))
            if tb.get("source_id"):
                self._cur_sources.add(tb["source_id"])
        for it in side.get("items", []):
            f = self.deal.get(it["value"])
            if isinstance(f.value, (int, float)) and not f.is_blank and f.value > 0:
                out.append((it["label"], f.value, Segment(format_value(f.value, f.unit), path=it["value"])))
        tt = side.get("total")
        if isinstance(tt, str):
            f = self.deal.get(tt)
            if isinstance(f.value, (int, float)) and not f.is_blank:
                total = Segment(format_value(f.value, f.unit), path=tt)
        elif isinstance(tt, dict):
            tb = self.deal.table(tt["table"]) or {}
            vk = tt.get("v", "amount")
            fmt = next((c.get("fmt") for c in tb.get("columns", []) if c["key"] == vk), None)
            for i, r in enumerate(tb.get("rows") or []):
                first = r.get(tb["columns"][0]["key"]) if tb.get("columns") else None
                if r.get("_total") or (isinstance(first, str) and first.strip() == tt.get("label", "합계")):
                    f = r.get(vk)
                    if isinstance(f, Fact) and isinstance(f.value, (int, float)):
                        total = Segment(format_value(f.value, f.unit), path=f"tables.{tt['table']}[{i}].{vk}")
        return out, total

    def _twin(self, s, x, y, w, h, b):
        """용도·재원 나란히 누적 막대(템플릿 p38 왼쪽): 두 기둥 위에 이름, 칸 안에 이름·금액, 아래 골드선과 합계.
        b: {title, unit, left: {label, table|items, total}, right: {...}}. 높이는 두 쪽 중 큰 합계 기준."""
        t = self.t
        top = y
        if b.get("title"):
            self._panel_title(s, x, y, w, b["title"])
            top += 246888
        sides = [self._twin_side(b.get("left", {})), self._twin_side(b.get("right", {}))]
        if not sides[0][0] and not sides[1][0]:
            self._image(s, x, top, w, y + h - top, {"kind": b.get("title") or "용도·재원", "note": "금액 자료 없음"})
            return
        unit = b.get("unit", "억원")
        head, foot = 228600, 320040
        bh = y + h - top - head - foot
        gap = max(w // 14, 137160)
        cw = (w - gap * 3) // 2
        big = max(sum(v for _, v, _ in rows) for rows, _ in sides) or 1
        tones = [t.dark, t.primary, t.note, t.grey4, t.rule, t.light2]
        for k, (rows, total) in enumerate(sides):
            cx = x + gap + k * (cw + gap)
            spec = b.get("left" if k == 0 else "right", {})
            self._text(s, cx, top, cw, head, spec.get("label", ""), 9.5, True, t.text, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            if not rows:
                continue
            rows = sorted(rows, key=lambda r: -r[1])          # 큰 금액이 위(템플릿처럼 진한 색)
            col_h = int(bh * sum(v for _, v, _ in rows) / big)
            # 칸마다 글 한 줄 높이는 남긴다: 한쪽 합계가 훨씬 작아 기둥이 낮으면 칸 수 × 최소 높이까지 키운다
            # (자금 조달 장 — 용도 기둥이 낮아 칸 글자가 넘치던 문제)
            MN = 256032
            col_h = min(bh, max(col_h, MN * len(rows)))
            mn = min(MN, col_h // len(rows))
            free = col_h - mn * len(rows)
            tot = sum(v for _, v, _ in rows)
            yy = top + head + (bh - col_h)
            for i, (lab, v, seg) in enumerate(rows):
                sh = mn + int(free * v / tot) if i < len(rows) - 1 else top + head + bh - yy
                tone = tones[min(i, len(tones) - 1)]
                dark = tone in (t.dark, t.primary, t.note)
                col = t.white if dark else t.text
                self._box(s, cx, yy, cw, sh, fill=tone, line=t.white)
                if sh >= 365760:
                    paras = [[Segment(lab)], [seg, Segment(unit)]]
                    pt = 8.5
                else:
                    paras = [[Segment(lab + "  "), seg, Segment(unit)]]
                    # 얇은 칸은 한 줄로: 글이 칸 폭보다 길면 글자를 줄여 줄바꿈(금액 갈라짐)을 막는다
                    em = sum(0.3 if c_ == " " else 0.6 if ord(c_) < 0x1100 else 1.0
                             for sg in paras[0] for c_ in sg.text)
                    pt = max(5.5, min(7.5, (cw - 91440) / max(em * 12700 * 1.05, 1)))
                self._text(s, cx, yy, cw, sh, paras, pt, sh >= 365760, col,
                           PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
                yy += sh
            if total is not None:
                self._text(s, cx, top + head + bh + 73152, cw, foot - 73152,
                           [Segment("총액  "), total, Segment(unit)], 10, False, t.text, PP_ALIGN.CENTER,
                           MSO_ANCHOR.MIDDLE)
        self._box(s, x + gap // 2, top + head + bh + 27432, w - gap, 27432, fill=t.accent, line=None)

    def _gantt(self, s, x, y, w, h, b):
        """사업 일정 간트(템플릿 p32): 왼쪽 단계 이름, 월 눈금 위 막대.
        items: [{label, start: 경로|[경로,상수], dur: 경로|[…], text}] 월 단위."""
        t = self.t
        top = y
        if b.get("title"):
            self._panel_title(s, x, y, w, b["title"])
            top += 246888
        bars = []
        for it in b.get("items", []):
            st, _ = self._num(it.get("start", 0))
            du, _ = self._num(it.get("dur"))
            if st is None or du is None:
                continue
            bars.append((it, st, du))
        if not bars:
            self._image(s, x, top, w, y + h - top, {"kind": b.get("title") or "사업 일정", "note": "일정 가정 없음"})
            return
        end = max(st + du for _, st, du in bars) or 1
        step = next(k for k in (3, 6, 12, 24, 36) if end / k <= 10)
        lw = w * 22 // 100
        gx, gw = x + lw, w - lw
        head = 201168
        self._box(s, x, top, w, head, fill=t.primary)
        self._text(s, x, top, lw, head, "단계", 8, True, t.white, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        m = 0
        while m <= end:
            tx = gx + int(gw * m / end)
            self._text(s, tx - 228600, top, 457200, head, f"{m}", 7.5, True, t.white, PP_ALIGN.CENTER,
                       MSO_ANCHOR.MIDDLE)
            m += step
        rh = min((y + h - top - head) // len(bars), 365760)
        for i, (it, st, du) in enumerate(bars):
            ry = top + head + i * rh
            self._box(s, x, ry, w, rh, fill=t.light if i % 2 == 0 else t.white)
            self._text(s, x, ry, lw, rh, it.get("label", ""), 8.5, True, t.text, anchor=MSO_ANCHOR.MIDDLE)
            self._log_static(it.get("label", ""))
            bx = gx + int(gw * st / end)
            bwid = max(int(gw * du / end), 45720)
            tone = getattr(t, it.get("tone") or ("accent" if i % 2 else "primary"))
            self._box(s, bx, ry + rh // 4, bwid, rh // 2, fill=tone)
            if it.get("text"):
                tw = 1097280
                if bwid >= tw:      # 막대 안 가운데
                    tx, al, col = bx, PP_ALIGN.CENTER, t.white if tone in (t.primary, t.note) else t.text
                    tw = bwid
                elif bx + bwid + tw <= gx + gw:   # 막대 오른쪽
                    tx, al, col = bx + bwid + 27432, PP_ALIGN.LEFT, t.text
                else:                             # 막대 왼쪽
                    tx, al, col = bx - tw - 27432, PP_ALIGN.RIGHT, t.text
                self._text(s, tx, ry, tw, rh, self.tmpl(it["text"]), 7.5, True, col, al, MSO_ANCHOR.MIDDLE)
        m = step
        while m < end:
            self._box(s, gx + int(gw * m / end), top + head, 3175, rh * len(bars), fill=t.rule)
            m += step
        self._text(s, x, top + head + rh * len(bars), w, 182880, "단위: 개월(토지 취득 = 0)", 7, False, t.note,
                   PP_ALIGN.RIGHT)

    def _pic_fill(self, s, path, x, y, w, h):
        """사진을 칸에 꽉 차게(비율 유지, 넘치는 쪽 잘라냄) 넣는다."""
        from PIL import Image
        pic = s.shapes.add_picture(str(path), Emu(x), Emu(y), Emu(w), Emu(h))
        try:
            with Image.open(path) as im:
                iw, ih = im.size
        except Exception:  # noqa: BLE001
            return pic
        box, img = w / h, iw / ih
        if img > box:                      # 사진이 더 넓음 → 좌우 자름
            cut = (1 - box / img) / 2
            pic.crop_left = pic.crop_right = cut
        elif img < box:                    # 사진이 더 높음 → 위아래 자름(위쪽을 조금 덜)
            cut = 1 - img / box
            pic.crop_top, pic.crop_bottom = cut * 0.35, cut * 0.65
        return pic

    def _photos(self, s, x, y, w, h, b):
        """사진 비교 카드(템플릿 p27·p19): 사진 + 이름(굵게) + 구분·사진 출처 두 줄. 대상지 카드는 강조색.
        b: {table: photo_cards, n: 4, title}. 사진이 없으면 회색 '사진 자리'."""
        t = self.t
        tname = b.get("table", "photo_cards")
        tb = self.deal.table(tname)
        rows = (tb or {}).get("rows") or []
        n = int(b.get("n") or max(len(rows), 1))
        rows = rows[:n]
        n = max(min(n, len(rows)), 3) if rows else n          # 사진이 적으면 칸을 줄이되 최소 3칸 폭(한 장이 너무 커지지 않게)
        top = y
        if b.get("title"):
            self._panel_title(s, x, y, w, b["title"])
            top += 246888
        if not rows:
            self._box(s, x, top, w, y + h - top, fill=t.light2, line=t.rule)
            self._text(s, x, top, w, y + h - top, [[Segment("사진 비교 카드")], [Segment("사진 수집 키(카카오) 설정 시 자동으로 채움")]],
                       10, False, t.note, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            return
        gap = 137160
        cw = (w - gap * (n - 1)) // n
        text_h = 420624
        ih = max(min(y + h - top - text_h, int(cw * 0.66)), 457200)   # 사진 비율 약 3:2 상한
        for i, r in enumerate(rows):
            cx = x + i * (cw + gap)
            no = str(r.get("no") if not isinstance(r.get("no"), Fact) else r["no"].value)
            fpath = f"images.photo_{no}"
            f = self.deal.get(fpath)
            p = None
            if not f.is_blank and self.deal.path:
                cand = self.deal.path.parent / str(f.value)
                if cand.exists():
                    p = cand
            if p:
                self._pic_fill(s, p, cx, top, cw, ih)
                self._log_value(fpath, "", f, "image")
            else:
                self._box(s, cx, top, cw, ih, fill=t.band, line=None)
                self._text(s, cx, top, cw, ih, "사진 자리", 9, False, t.white, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            kind = str(r.get("kind") or "")
            badge_w = min(cw // 2, 868680)
            self._box(s, cx, top, badge_w, 192024, fill=t.primary if i else t.accent, line=None)
            self._text(s, cx, top, badge_w, 192024, kind, 7.5, True, t.white, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            name = str(r.get("name") or "")
            self._text(s, cx, top + ih + 36576, cw, 228600, name, 10, True, t.accent_text if i == 0 else t.text,
                       anchor=MSO_ANCHOR.TOP)
            site = r.get("site")
            line = [Segment("사진: ")]
            if isinstance(site, Fact) and not site.is_blank:
                line.append(Segment(format_value(site.value, None, None), path=f"tables.{tname}[{i}].site"))
            elif isinstance(site, Fact):
                line.append(Segment("찾지 못함"))
            else:
                line.append(Segment(str(site or "-")))
            self._text(s, cx, top + ih + 265176, cw, 228600, [line], 7.5,
                       False, t.muted, anchor=MSO_ANCHOR.TOP)

    def _continue(self, spec, overflow):
        """넘친 표를 '(계속)' 쪽에 이어 그린다."""
        while overflow:
            sp = dict(spec)
            sp["title"] = f"{spec.get('title', '')} (계속)"
            sp["headline"] = None
            sp["footnote"] = None
            s = self._new_slide(sp)
            overflow = self._blocks(s, [("table", ov) for ov in overflow])
            self._footnote(s, sp)

    @staticmethod
    def _norm_kv(kv):
        if not kv:
            return None
        if isinstance(kv, list):
            return {"rows": kv}
        return kv

    @staticmethod
    def _norm_bullets(b):
        if not b:
            return None
        if isinstance(b, list):
            return {"items": b}
        return b

    # ================================================================= types
    def _type_cover(self, spec):
        """표지. 테마 cover 값으로 모양을 고른다(dark · photo · panel). 글자 내용은 셋 다 같다."""
        s = self._new_slide(spec, chrome=False)
        {"photo": self._cover_photo, "panel": self._cover_panel}.get(self.t.cover, self._cover_dark)(s, spec)

    def _cover_rows(self, spec):
        rows = []
        for key, label in (("address", "소재지"), ("scale", "시설 구성 · 규모"), ("summary", "사업 개요")):
            if spec.get(key):
                rows.append([Segment(f"{label}  ", color=self.t.grey6), *self.tmpl(spec[key])])
        return rows

    def _cover_dept(self, spec):
        return [*([Segment(_pre(self.b.ko_corp))] if self.b.ko_corp else []),
                *(self.tmpl(spec.get("dept", "")) or [Segment(BLANK, path="deal.dept", blank=True)])]

    def _cover_legal(self):
        who = f"of {self.b.en_title or self.b.ko_corp} " if (self.b.en_title or self.b.ko_corp) else ""
        return [[Segment(f"This report is solely for the use of prospective investors {who}"
                         "and may not be circulated, quoted, or reproduced without prior written approval.")],
                [Segment("Draft · 공개자료 기반 검토용 초안. 붉은 [ ]는 확인이 필요한 값.")]]

    def _cover_dark(self, s, spec):
        """IM 표지(도산대로173 양식): 어두운 전면 바탕 · 회사/자산유형 · 구분선 · 프로젝트명 ·
        Equity Investment Memorandum · 소재지/규모 · 작성일 · 기밀 문구(F2CE73)."""
        t = self.t
        self._box(s, 0, 0, EMU_W, EMU_H, fill=t.dark)
        # 조감도 자리: 템플릿은 전면 사진. 사진 Fact가 있으면 오른쪽에 넣고, 없으면 비워 둔다.
        img = spec.get("image")
        if img:
            self._image(s, 6400800, 0, EMU_W - 6400800, EMU_H + 228600, {"fact": img, "kind": "조감도",
                                                                         "note": "조감도 · 투시도 자리"})
        self._text(s, 502920, 777240, 5000000, 384048, self.b.en or self.b.ko, 13, True, t.white,
                   anchor=MSO_ANCHOR.MIDDLE)
        kicker = [[Segment(self.b.en_title)]] if self.b.en_title else []
        at = self.tmpl(spec.get("asset_type", ""))
        if at:
            kicker.append(at)
        self._text(s, 502920, 1417320, 5800000, 548640, kicker, 11, True, t.light2)
        self._box(s, 502920, 2057400, 3566160, 18288, fill=t.grey4)
        img_w = 5800000 if img else 11185855
        self._text(s, 502920, 2148840, img_w, 868680, self.tmpl(spec.get("title", "")), 36, True, t.white,
                   anchor=MSO_ANCHOR.BOTTOM)
        sub = self.tmpl(spec.get("subtitle", ""))
        if sub:
            self._text(s, 502920, 3063240, img_w, 384048, sub, 16, False, t.white, anchor=MSO_ANCHOR.MIDDLE)
        self._text(s, 502920, 3493008, 5800000, 457200, "Equity Investment Memorandum", 20, False, t.white)
        rows = self._cover_rows(spec)
        if rows:
            self._text(s, 502920, 4041648, 5800000, 1200000, rows, 11, False, t.light2)
        self._text(s, 502920, 5669280, 5800000, 300000,
                   self._cover_dept(spec),
                   11, False, t.light2)
        self._text(s, 502920, 5989320, 5800000, 274320, self.tmpl(spec.get("date", "")), 13, True, t.white)
        self._text(s, 502920, 6236208, 11185855, 457200, self._cover_legal(), 7.5, False, t.cover_note)

    def _cover_photo(self, s, spec):
        """VELORA Ver41 표지: 전면 사진 + 왼쪽에서 오른쪽으로 옅어지는 어두운 그러데이션, 왼쪽 글자 묶음.
        사진이 없으면 어두운 바탕에 같은 그러데이션만 깐다. (원본 좌표 ÷ 1.9027)"""
        t = self.t
        self._box(s, 0, 0, EMU_W, EMU_H, fill=t.dark)
        img = spec.get("image")
        if img:
            self._image(s, 0, 0, EMU_W, EMU_H + 228600, {"fact": img, "kind": "조감도", "note": "조감도 · 투시도 자리"})
        g = self._box(s, 0, 0, EMU_W, EMU_H)
        g.fill.gradient()
        g.fill.gradient_angle = 0
        st = g.fill.gradient_stops
        st[0].color.rgb, st[0].position = rgb(t.dark), 0.0
        st[1].color.rgb, st[1].position = rgb(t.dark), 1.0
        alpha = st[1]._gs.find(qn("a:srgbClr"))
        alpha.append(alpha.makeelement(qn("a:alpha"), {"val": "15000"}))
        self._text(s, 685800, 685800, 5000000, 384048, self.b.en or self.b.ko, 13, True, t.white, anchor=MSO_ANCHOR.MIDDLE)
        kicker = [[Segment(f"{_pre(self.b.en_title)}Investment Memorandum")]]
        at = self.tmpl(spec.get("asset_type", ""))
        if at:
            kicker.append(at)
        self._text(s, 685800, 1389888, 5029200, 420624, kicker, 11, False, t.light2, anchor=MSO_ANCHOR.TOP)
        title = [self.tmpl(spec.get("title", ""))]
        sub = self.tmpl(spec.get("subtitle", ""))
        if sub:
            title.append(sub)
        tb = self._text(s, 685800, 1810512, 5120640, 1920240, title, 30, True, t.white, anchor=MSO_ANCHOR.BOTTOM)
        if sub:
            for r in tb.text_frame.paragraphs[1].runs:
                r.font.size = Pt(16)
        self._box(s, 685800, 3858768, 1600200, 22860, fill=t.accent)
        self._text(s, 685800, 4023360, 5120640, 320040, "Equity Investment Memorandum", 14, False, t.white,
                   anchor=MSO_ANCHOR.MIDDLE)
        rows = self._cover_rows(spec)
        if rows:
            self._text(s, 685800, 4434840, 5120640, 900000, rows, 10, False, t.light2)
        self._text(s, 685800, 5788152, 5486400, 256032, self._cover_dept(spec), 10.5, False, t.light2,
                   anchor=MSO_ANCHOR.MIDDLE)
        self._text(s, 685800, 6071616, 5486400, 237744, self.tmpl(spec.get("date", "")), 9.5, True, t.white,
                   anchor=MSO_ANCHOR.MIDDLE)
        self._text(s, 685800, 6336792, 7315200, 365760, self._cover_legal(), 6.5, False, t.cover_note)
        if img:
            self._text(s, 8229600, 6510528, 3749040, 201168, "※ 조감도 · 투시도는 개념 이미지", 7, False, t.light2,
                       PP_ALIGN.RIGHT)

    def _cover_panel(self, s, spec):
        """왼쪽 색 패널(회사·문서 구분·작성일) + 오른쪽 흰 바탕(프로젝트명·소재지). 사진은 오른쪽 아래."""
        t = self.t
        pw = 4206240
        self._box(s, 0, 0, EMU_W, EMU_H, fill=t.white)
        self._box(s, 0, 0, pw, EMU_H, fill=t.primary)
        self._box(s, pw, 0, 91440, EMU_H, fill=t.accent)
        self._text(s, 502920, 685800, pw - 822960, 384048, self.b.en or self.b.ko, 12, True, t.white, anchor=MSO_ANCHOR.MIDDLE)
        kicker = [[Segment(self.b.en_title)]] if self.b.en_title else []
        at = self.tmpl(spec.get("asset_type", ""))
        if at:
            kicker.append(at)
        self._text(s, 502920, 1188720, pw - 822960, 640080, kicker, 10, False, t.light)
        self._text(s, 502920, 4572000, pw - 822960, 640080, [[Segment("Equity")], [Segment("Investment Memorandum")]], 16, True, t.white)
        self._text(s, 502920, 5669280, pw - 822960, 300000, self._cover_dept(spec), 10, False, t.light)
        self._text(s, 502920, 5989320, pw - 822960, 274320, self.tmpl(spec.get("date", "")), 12, True, t.white)
        x = pw + 640080
        w = EMU_W - x - 548640
        self._text(s, x, 1554480, w, 1188720, self.tmpl(spec.get("title", "")), 34, True, t.primary,
                   anchor=MSO_ANCHOR.BOTTOM)
        sub = self.tmpl(spec.get("subtitle", ""))
        if sub:
            self._text(s, x, 2788920, w, 384048, sub, 15, False, t.accent_text, anchor=MSO_ANCHOR.MIDDLE)
        self._box(s, x, 3291840, 2286000, 22860, fill=t.accent)
        rows = []
        for key, label in (("address", "소재지"), ("scale", "시설 구성 · 규모"), ("summary", "사업 개요")):
            if spec.get(key):
                rows.append([Segment(f"{label}  ", color=t.note), *self.tmpl(spec[key])])
        if rows:
            self._text(s, x, 3474720, w, 1097280, rows, 11, False, t.text)
        img = spec.get("image")
        if img:
            self._image(s, x, 4663440, w, 1463040 + 228600, {"fact": img, "kind": "조감도", "note": "조감도 · 투시도 자리"})
        self._text(s, x, 6236208, w, 457200, self._cover_legal(), 7, False, t.note)

    def _dark_head(self, s, active: str, title: str):
        """면책·목차 공통 머리(도산대로173): 2E2A29 전면 · E3DFDC 상단 띠 · 탭 2개 · 기밀 배지 · 28pt 제목."""
        t = self.t
        self._box(s, 0, 0, EMU_W, EMU_H, fill=t.dark)
        self._box(s, 0, 0, EMU_W, 566928, fill=t.band)
        badge = self._box(s, 9464040, 155448, 2221992, 256032, fill=t.white)
        self._text(s, 0, 0, 0, 0, "STRICTLY PRIVATE & CONFIDENTIAL", 8.5, False, t.accent_text,
                   PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE, shape=badge)
        for i, name in enumerate(("면책 조항", "목차")):
            x = 137160 + i * 1005840
            on = name == active
            if on:
                self._box(s, x, 91440, 987552, 365760, fill=t.primary)
                self._box(s, x, 502920, 987552, 54864, fill=t.accent)
            self._text(s, x, 91440, 987552, 365760, name, 10.5, on, t.white if on else t.muted,
                       PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        if title:
            self._text(s, 777240, 960120, 9000000, 548640, title, 28, True, t.white, anchor=MSO_ANCHOR.MIDDLE)

    def _type_disclaimer(self, spec):
        """items: [{title, text}] 이면 번호 8줄(VELORA Ver41 양식), text 면 문단(도산대로173 양식)."""
        t = self.t
        s = self._new_slide(spec, chrome=False)
        self._dark_head(s, "면책 조항", spec.get("title") or "면책 조항")
        items = spec.get("items")
        if items:
            top = 1554480
            if spec.get("lead"):
                self._text(s, 777240, 1508760, 10652760, 320040, self.tmpl(spec["lead"]), 11, False, t.light,
                           anchor=MSO_ANCHOR.MIDDLE)
                top = 1920240
            rh = min(548640, (6309360 - top) // max(len(items), 1))
            for i, it in enumerate(items):
                y = top + i * rh
                sq = min(329184, rh - 91440)
                nb = self._box(s, 777240, y + (rh - sq) // 2, sq, sq, fill=t.primary if i % 2 == 0 else t.note)
                self._text(s, 0, 0, 0, 0, str(i + 1), 10.5, True, t.white, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE,
                           shape=nb)
                self._text(s, 1325880, y, 1965960, rh, it.get("title", ""), 12, True, t.white,
                           anchor=MSO_ANCHOR.MIDDLE)
                self._log_static(it.get("title", ""))
                self._text(s, 3337560, y, 8138160, rh, self.tmpl(it.get("text", "")), 9.5, False, t.band,
                           anchor=MSO_ANCHOR.MIDDLE)
                if i < len(items) - 1:
                    self._box(s, 1325880, y + rh, 10149840, 6350, fill=t.muted)
        else:
            paras = [self.tmpl(p) for p in (spec.get("text") or [])] if isinstance(spec.get("text"), list) \
                else [self.tmpl(spec.get("text", ""))]
            box = self._text(s, 777240, 1965960, 10652760, 4114800, paras, 11, False, t.light)
            for p in box.text_frame.paragraphs:
                p.space_after = Pt(10)

    def _type_toc(self, spec):
        """목차(도산대로173): 장마다 세로 칸 · 24pt 번호 · 13.5pt 장 이름 · 가로선 · 10pt 세부 항목."""
        t = self.t
        s = self._new_slide(spec, chrome=False)
        self._dark_head(s, "목차", None)
        subs: dict[str, list[str]] = {}
        for sl in self.outline["slides"]:
            if sl.get("chapter") and sl.get("type") not in ("cover", "toc", "disclaimer", "contact"):
                subs.setdefault(sl["chapter"], []).append(sl.get("short") or sl.get("title", ""))
        chs = [c for c in self.chapters if c in subs] + (["Appendix"] if "Appendix" in subs else [])
        x0, span = 365760, 11457432
        pitch = min(1273352, span // max(len(chs), 1))
        name_size = 13.5 if pitch >= 1273352 else 12
        for i, ch in enumerate(chs):
            x = x0 + i * pitch
            num = "A" if ch == "Appendix" else f"{self.chapters.index(ch) + 1:02d}"
            self._text(s, x, 1874519, pitch, 457200, num, 24, True, t.white)
            self._text(s, x, 2395728, pitch - 45720, 457200, ch, name_size, True, t.white,
                       anchor=MSO_ANCHOR.TOP)
            seen, items = set(), []
            for x_ in subs.get(ch, []):
                x_ = x_.split(" (")[0]
                if x_ not in seen:
                    seen.add(x_)
                    items.append([Segment(x_)])
            if items:
                box = self._text(s, x + 146304, 3200400, pitch - 182880, 2926080, items[:10], 9.5, False, t.band)
                for p in box.text_frame.paragraphs:
                    p.space_after = Pt(5)
        self._box(s, x0, 2907792, span, 9525, fill=t.muted)

    def _type_contact(self, spec):
        """마지막 장: 담당자 연락처. 사람 이름·연락처는 입력값만 쓰고, 없으면 빈칸."""
        t = self.t
        s = self._new_slide(spec, chrome=False)
        self._box(s, 0, 0, EMU_W, EMU_H, fill=t.dark)
        self._text(s, 777240, 777240, 6000000, 384048, self.b.en or self.b.ko, 13, True, t.white,
                   anchor=MSO_ANCHOR.MIDDLE)
        self._text(s, 777240, 1417320, 10500000, 320000, f"{_pre(self.b.en_title)}Investment Memorandum",
                   11, True, t.light2)
        self._box(s, 777240, 2057400, 3566160, 18288, fill=t.grey4)
        self._text(s, 777240, 2212848, 10500000, 700000, "Contact", 32, True, t.white)
        people = spec.get("people") or [{}]
        y = 3108960
        for i, pp in enumerate(people[:4]):
            yy = y + i * 731520
            self._box(s, 777240, yy, 54864, 594360, fill=t.accent)
            name = self.tmpl(pp.get("name", "")) or [Segment(BLANK, path=f"contacts[{i}].name", blank=True)]
            role = self.tmpl(pp.get("role", "")) or [Segment(BLANK, path=f"contacts[{i}].role", blank=True)]
            mail = self.tmpl(pp.get("contact", "")) or [Segment(BLANK, path=f"contacts[{i}].contact", blank=True)]
            self._text(s, 960120, yy, 9000000, 594360, [name, role, mail], 10, False, t.light2)
        self._text(s, 777240, 5989320, 10500000, 300000,
                   [*([Segment(_pre(self.b.ko_corp))] if self.b.ko_corp else []), *self.tmpl(spec.get("date", ""))], 11, True, t.white)
        self._text(s, 777240, 6236208, 10652760, 300000,
                   "STRICTLY PRIVATE & CONFIDENTIAL", 7.5, False, t.cover_note)

    def _has_blank(self, z) -> bool:
        return isinstance(z, str) and any(g.is_value and g.blank for g in self.tmpl(z))

    def _clean_points(self, items):
        """하이라이트 정리(개선 12): 제목에 빈칸이 있으면 alt 제목으로, 없으면 항목을 뺀다(2개 미만이 되면 그대로).
        값이 전부 빈칸인 불릿은 뺀다."""
        out = []
        for it in items:
            title = it.get("title", "")
            if self._has_blank(title):
                alt = next((a for a in (it.get("alt") or []) if not self._has_blank(a)), None)
                if not alt:
                    continue
                title = alt
            out.append({**it, "title": title, "bullets": [b for b in it.get("bullets", []) if not self._all_blank(b)]})
        return out if len(out) >= 2 else items

    def _type_points(self, spec):
        """번호 항목(도산대로173 · VELORA Ver41): 3E3A39 번호 상자 · 골드 한 줄 · 괘선 · 본문."""
        t = self.t
        s = self._new_slide(spec)
        items = self._clean_points(spec.get("items", []))
        y = 1371600 if not spec.get("headline") else 1828800
        step = (6035040 - y) // max(len(items), 1)
        sq = min(502920, step - 182880)
        for i, it in enumerate(items, 1):
            yy = y + (i - 1) * step
            b = self._box(s, 502920, yy, sq, sq, fill=t.primary)
            self._text(s, 0, 0, 0, 0, f"{i:02d}", 15, True, t.white, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE, shape=b)
            self._text(s, 1188720, yy, 10497312, sq, self.tmpl(it.get("title", "")), 14, True, t.accent_text,
                       anchor=MSO_ANCHOR.MIDDLE)
            self._box(s, 502920, yy + sq + 45720, 11183112, 9525, fill=t.rule)
            paras = [[Segment("▪  ", color=t.accent_text)] + self.tmpl(b_) for b_ in it.get("bullets", [])]
            if paras:
                self._text(s, 1234440, yy + sq + 91440, 10451592, step - sq - 137160, paras, 10.5, False, t.text)
        self._footnote(s, spec)

    def _type_dashboard(self, spec):
        t = self.t
        s = self._new_slide(spec)
        kpis = spec.get("kpis", [])
        x, y, w, _ = self.BODY
        n = max(len(kpis), 1)
        gap = 137160
        kw = (w - gap * (n - 1)) // n
        self._kpis(s, x, y, w, 914400, kpis)
        blocks = []
        for tn in spec.get("tables", []) if isinstance(spec.get("tables"), list) else ([spec["table"]] if spec.get("table") else []):
            blocks.append(("table", tn))
        if spec.get("table") and not blocks:
            blocks.append(("table", spec["table"]))
        b = self._norm_bullets(spec.get("bullets"))
        if b:
            blocks.append(("bullets", b))
        ov = self._blocks(s, blocks, (x, y + 1097280, w, self.BODY[3] - 1097280))
        self._footnote(s, spec)
        self._continue(spec, ov)

    def _drop_cells(self, spec):
        """칸 단위 only_if: 자료가 없는 칸(예: 키가 없어 못 그린 지도)은 빼고 남은 칸이 자리를 나눠 쓴다."""
        rows = [r if isinstance(r, list) else [r] for r in spec["rows"]]
        if not any(isinstance(c, dict) and (c.get("only_if") or c.get("skip_if")) for r in rows for c in r):
            return spec
        hs = list(spec.get("heights") or [])
        nr, nh = [], []
        for i, r in enumerate(rows):
            kept = [c for c in r if not isinstance(c, dict) or self._wanted(self.deal, c)]
            if kept:
                nr.append(kept)
                if i < len(hs):
                    nh.append(hs[i])
        return {**spec, "rows": nr, **({"heights": nh} if hs else {})}

    def _type_content(self, spec):
        if spec.get("rows"):
            spec = self._drop_cells(spec)
            s = self._new_slide(spec)
            rows, heights, area = self._lift_bullets(s, spec)
            if spec.get("footnote"):          # '※ 각주'·'출처' 두 줄이 본문 바로 아래 붙지 않게 여백
                ax, ay, aw, ah = area or self.BODY
                area = (ax, ay, aw, ah - 73152)
            ov = self._grid(s, rows, heights=heights, area=area)
            self._footnote(s, spec)
            self._continue(spec, ov)
            return
        s = self._new_slide(spec)
        blocks = []
        kv = self._norm_kv(spec.get("kv"))
        if kv:
            blocks.append(("kv", kv))
        for tn in spec.get("tables", []) or []:
            blocks.append(("table", tn))
        if spec.get("image"):
            blocks.append(("image", spec["image"]))
        b = self._norm_bullets(spec.get("bullets"))
        if b:
            blocks.append(("bullets", b))
        ov = self._blocks(s, blocks)
        self._footnote(s, spec)
        self._continue(spec, ov)

    def _all_blank(self, z) -> bool:
        """불릿 한 줄의 값 자리가 모두 빈칸이면 True(값 자리가 없는 문장은 False)."""
        if not isinstance(z, str):
            return False
        vals = [g for g in self.tmpl(z) if g.is_value]
        return bool(vals) and all(g.blank for g in vals)

    def _lift_bullets(self, s, spec):
        """핵심 불릿을 장 맨 위로(사용자 지시 12-25): 본문의 짧은 불릿 블록을 요약 띠로 올리고
        나머지 블록을 그 아래에 배치한다. 불릿이 장의 주 내용이면(불릿만 있거나 5줄 이상) 그대로 둔다."""
        rows = [r if isinstance(r, list) else [r] for r in spec["rows"] if r]
        heights = list(spec.get("heights") or [1] * len(rows))
        heights = (heights + [1] * len(rows))[:len(rows)]
        lifted = [b for r in rows for b in r if b.get("kind") == "bullets" and not b.get("keep")]
        others = [b for r in rows for b in r if b.get("kind") != "bullets" or b.get("keep")]
        items = [z for b in lifted for z in b.get("items", [])]
        if spec.get("keep_bullets") or not lifted or not others or len(items) > 4:
            return rows, heights, None
        items = [z for z in items if not self._all_blank(z)]   # 값이 전부 빈칸인 해석 불릿은 띠에서 뺀다
        if not items:                                         # 남는 게 없으면 띠 없이 나머지 블록만
            nr = [[b for b in r if b.get("kind") != "bullets" or b.get("keep")] for r in rows]
            keep = [(r, hf) for r, hf in zip(nr, heights) if r]
            return [r for r, _ in keep], [hf for _, hf in keep], None
        x, y, w, h = self.BODY
        sh = self._strip_height(items, w)
        title = lifted[0].get("title") if len(lifted) == 1 else "핵심 요약"
        self._summary_strip(s, x, y, w, sh, title, items)
        nr, nh = [], []
        for r, hf in zip(rows, heights):
            keep = [b for b in r if b.get("kind") != "bullets" or b.get("keep")]
            if keep:
                nr.append(keep)
                nh.append(hf)
        gap = 137160
        return nr, nh, (x, y + sh + gap, w, h - sh - gap)

    def _type_chart(self, spec):
        s = self._new_slide(spec)
        blocks = [("chart", spec["chart"])]
        for tn in spec.get("tables", []) or []:
            blocks.append(("table", tn))
        b = self._norm_bullets(spec.get("bullets"))
        if b:
            blocks.append(("bullets", b))
        ov = self._blocks(s, blocks)
        self._footnote(s, spec)
        self._continue(spec, ov)

    def _type_image(self, spec):
        s = self._new_slide(spec)
        blocks = [("image", spec.get("image", {}))]
        b = self._norm_bullets(spec.get("bullets"))
        if b:
            blocks.append(("bullets", b))
        self._blocks(s, blocks)
        self._footnote(s, spec)

    def _type_structure(self, spec):
        vc = self.deal.table("vehicle_chart")
        if vc and vc.get("rows") and not spec.get("layers_only"):
            return self._vehicle_chart(spec, vc)
        t = self.t
        s = self._new_slide(spec)
        tb = self.deal.table(spec["table"])
        x, y, w, h = self.BODY
        if not tb:
            self._image(s, x, y, w, h, {"kind": "투자구조도", "note": f"{_tbl_label(spec['table'])} 자료 없음"})
            self._footnote(s, spec)
            return
        if tb.get("source_id"):
            self._cur_sources.add(tb["source_id"])
        layers: dict[str, list] = {}
        for i, r in enumerate(tb["rows"]):
            layers.setdefault(str(r.get("layer")), []).append((i, r))
        nl = len(layers)
        lh = (h - 182880 * (nl - 1)) // max(nl, 1)
        for li, (lname, items) in enumerate(layers.items()):
            ly = y + li * (lh + 182880)
            self._text(s, x, ly, 1100000, lh, lname, 9, True, t.accent_text, anchor=MSO_ANCHOR.MIDDLE)
            self._log_static(lname)
            m = len(items)
            iw = (w - 1200000 - 137160 * (m - 1)) // max(m, 1)
            for k, (ri, r) in enumerate(items):
                bx = x + 1200000 + k * (iw + 137160)
                center = r.get("emphasis")
                self._box(s, bx, ly, iw, lh, fill=t.primary if center else t.light2,
                          line=None if center else t.rule)
                col = t.white if center else t.text
                name = r.get("name")
                detail = r.get("detail")
                paras = [[Segment(str(name) if not isinstance(name, Fact) else format_value(name.value))]]
                dsegs = []
                if isinstance(detail, Fact):
                    txt = format_value(detail.value, detail.unit)
                    dsegs = [Segment(txt, path=f"tables.{spec['table']}[{ri}].detail", blank=detail.is_blank)]
                elif detail:
                    dsegs = self.tmpl(str(detail))
                if dsegs:
                    paras.append(dsegs)
                box = self._text(s, bx, ly, iw, lh, paras, 9, False, col, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
                r0 = box.text_frame.paragraphs[0].runs[0]
                r0.font.bold = True
                r0.font.name = t.font_bold
                self._ea(r0, t.font_bold)
            if li < nl - 1:
                ar = s.shapes.add_shape(MSO_SHAPE.DOWN_ARROW, Emu(x + w // 2 - 91440), Emu(ly + lh + 18288),
                                        Emu(182880), Emu(146304))
                ar.fill.solid(); ar.fill.fore_color.rgb = rgb(t.note); ar.line.fill.background()
        self._footnote(s, spec)

    def _arrow(self, s, x1, y1, x2, y2, label=None):
        t = self.t
        cn = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Emu(x1), Emu(y1), Emu(x2), Emu(y2))
        cn.line.color.rgb = rgb(t.note)
        cn.line.width = Pt(1)
        ln = cn.line._get_or_add_ln()
        tail = ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"})
        ln.append(tail)
        if label:
            mx, my = (x1 + x2) // 2, (y1 + y2) // 2
            lw, lh = 1600000, 228600
            vertical = abs(x2 - x1) < abs(y2 - y1)
            lx = mx + 64008 if vertical else mx - lw // 2
            ly = my - lh // 2 if vertical else my - lh - 9144
            self._text(s, lx, ly, lw, lh, label, 8, False, t.note,
                       PP_ALIGN.LEFT if vertical else PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)

    def _vehicle_chart(self, spec, vc):
        """투자 구조도: 위 투자자 → 가운데 투자기구 → 아래 자산, 왼쪽 대주, 오른쪽 운용·관리 주체."""
        t = self.t
        s = self._new_slide(spec)
        x, y, w, h = self.BODY
        by = {}
        for r in vc["rows"]:
            by.setdefault(r["role"], []).append(r)
        gap = 91440

        def box(bx, byy, bw, bh, r, center=False):
            self._box(s, bx, byy, bw, bh, fill=t.primary if center else t.light2, line=None if center else t.rule)
            paras = [self.tmpl(r["name"])]
            if r.get("detail"):
                paras.append(self.tmpl(r["detail"]))
            tb = self._text(s, bx, byy, bw, bh, paras, 9 if not center else 10, False, t.white if center else t.text,
                            PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            for run in tb.text_frame.paragraphs[0].runs:
                run.font.bold = True
                run.font.name = t.font_bold
                self._ea(run, t.font_bold)

        cx, cw = x + int(w * 0.27), int(w * 0.42)
        lx, lw = x, int(w * 0.19)
        rx, rw = x + int(w * 0.77), int(w * 0.23)
        rh = int(h * 0.17)
        top, mid, bot = y, y + int(h * 0.415), y + h - rh
        # 투자기구
        vr = (by.get("vehicle") or [None])[0]
        if vr:
            box(cx, mid, cw, rh, vr, center=True)
        # 투자자(위)
        inv = by.get("investor") or []
        if inv:
            iw = (cw - gap * (len(inv) - 1)) // len(inv)
            for k, r in enumerate(inv):
                bx = cx + k * (iw + gap)
                box(bx, top, iw, rh, r)
            link = next((r["link"] for r in inv if r.get("link")), None)
            self._arrow(s, cx + cw // 2, top + rh, cx + cw // 2, mid, self.tmpl(link) if link else None)
        # 자산(아래)
        for r in by.get("asset") or []:
            box(cx, bot, cw, rh, r)
            self._arrow(s, cx + cw // 2, mid + rh, cx + cw // 2, bot, self.tmpl(r.get("link")) if r.get("link") else None)
            break
        # 대주(왼쪽, 투자기구 높이를 가운데로)
        lend = by.get("lender") or []
        if lend:
            lh = min(rh, (h - gap * (len(lend) - 1)) // len(lend))
            tot = len(lend) * lh + gap * (len(lend) - 1)
            ly0 = mid + rh // 2 - tot // 2
            for k, r in enumerate(lend):
                byy = ly0 + k * (lh + gap)
                box(lx, byy, lw, lh, r)
                self._arrow(s, lx + lw, byy + lh // 2, cx, mid + rh // 2, None)
            self._text(s, lx + lw, mid - 228600, cx - lx - lw, 228600, self.tmpl(lend[-1].get("link") or ""), 8, False,
                       t.note, PP_ALIGN.CENTER, MSO_ANCHOR.BOTTOM)
        # 운용·관리(오른쪽)
        svc = by.get("service") or []
        if svc:
            sh = min(rh, (h - gap * (len(svc) - 1)) // len(svc))
            tot = len(svc) * sh + gap * (len(svc) - 1)
            sy0 = y + (h - tot) // 2
            for k, r in enumerate(svc):
                byy = sy0 + k * (sh + gap)
                box(rx, byy, rw, sh, r)
                self._arrow(s, rx, byy + sh // 2, cx + cw, mid + rh // 2, None)
        self._footnote(s, spec)

    def _paged_table(self, spec, columns, rows, tname, per_page=13):
        pages = [rows[i:i + per_page] for i in range(0, max(len(rows), 1), per_page)] or [[]]
        for pi, chunk in enumerate(pages):
            sp = dict(spec)
            if len(pages) > 1:
                sp["title"] = f"{spec.get('title', '')} ({pi + 1}/{len(pages)})"
            s = self._new_slide(sp)
            tmp = f"__{tname}_{pi}"
            self.deal.tables[tmp] = {"title": None, "unit": None, "columns": columns, "rows": chunk}
            x, y, w, h = self.BODY
            self._table(s, x, y, w, h, tmp, max_font=8, show_title=False)
            del self.deal.tables[tmp]
            self._footnote(s, sp)

    def _type_sources(self, spec):
        used = self.deal.used_source_ids() - {"MODEL"}
        rows = []
        for src in self.deal.ledger:
            if src.id == "MODEL" or (spec.get("used_only", True) and src.id not in used):
                continue
            rows.append({"id": str(len(rows) + 1), "title": src.title, "publisher": src.publisher or "",
                         "as_of": src.as_of or "", "method": {"api": "API", "document": "문서",
                                                               "human": "직접 입력"}.get(src.method, src.method)})
        cols = [{"key": "id", "label": "번호", "w": 0.6}, {"key": "title", "label": "자료", "w": 5.4},
                {"key": "publisher", "label": "기관", "w": 2}, {"key": "as_of", "label": "기준일", "w": 1.3},
                {"key": "method", "label": "방법", "w": 1}]
        self._paged_table(spec, cols, rows, "sources")

    from ..labels import AREA as _AREA
    AREA_LABEL = {**_AREA, "assumptions": "가정(직접 입력)"}     # 영역 이름은 labels.AREA 하나로 관리

    def _type_review(self, spec):
        """검토 메모는 요약 1장 + 우선 확인 1장만 싣고, 전체 목록은 review.md·model.xlsx 로 보낸다."""
        rows = []
        for p, f in self.deal.blanks():
            if p.startswith("tables.__"):
                continue
            rows.append({"path": p, "kind": "빈칸", "note": f.note or "자료·가정 입력 필요"})
        for p, f in self.deal.needs_review():
            rows.append({"path": p, "kind": "확인", "note": f.note or "원문 대조 필요"})
        for r in self.deal.review:
            rows.append({"path": r.get("path", ""), "kind": r.get("kind", "수집"), "note": r.get("reason", "")})
        # 영역별 집계
        agg: dict[str, dict] = {}
        for r in rows:
            area = str(r["path"]).split(".")[0].split("[")[0] or "기타"
            a_ = agg.setdefault(area, {"빈칸": 0, "확인": 0, "기타": 0})
            a_[r["kind"] if r["kind"] in ("빈칸", "확인") else "기타"] += 1
        sum_rows = [{"area": self.AREA_LABEL.get(k, k), "blank": str(v["빈칸"]), "check": str(v["확인"]),
                     "etc": str(v["기타"]), "tot": str(v["빈칸"] + v["확인"] + v["기타"])}
                    for k, v in sorted(agg.items(), key=lambda kv: -sum(kv[1].values()))]
        cols = [{"key": "area", "label": "영역", "w": 2.2}, {"key": "blank", "label": "빈칸", "w": 1},
                {"key": "check", "label": "원문 확인", "w": 1}, {"key": "etc", "label": "수집·기타", "w": 1},
                {"key": "tot", "label": "계", "w": 1}]
        sp = dict(spec)
        sp["headline"] = sp.get("headline") or (
            f"확인이 필요한 항목 {len(rows)}건 · 전체 목록은 별첨 검토 메모와 사업수지 모델 참고")
        s = self._new_slide(sp)
        x, y, w, h = self.BODY
        tmp = "__review_sum"
        self.deal.tables[tmp] = {"title": "영역별 확인 항목 수", "unit": "건", "columns": cols, "rows": sum_rows[:14]}
        self._table(s, x, y, w * 45 // 100, h, tmp, max_font=8.5)
        del self.deal.tables[tmp]
        from ..labels import path as _path_name
        order = {"확인": 0, "수집": 1, "빈칸": 2}
        top = sorted(rows, key=lambda r: (order.get(r["kind"], 1), not str(r["path"]).startswith(
            ("returns", "cost", "revenue", "funding", "planning")), str(r["path"])))[:14]
        from ..labels import plain_note as _plain
        top = [{**r, "path": _path_name(self.deal, r["path"]) if r.get("path") else "-",
                "note": _plain(self.deal, r.get("note"))} for r in top]     # 내부 항목·API 키 이름 → 한글
        tmp = "__review_top"
        self.deal.tables[tmp] = {"title": "먼저 확인할 항목", "unit": None,
                                 "columns": [{"key": "path", "label": "항목", "w": 2.4},
                                             {"key": "kind", "label": "구분", "w": 0.8},
                                             {"key": "note", "label": "필요한 조치", "w": 4}],
                                 "rows": top}
        self._table(s, x + w * 45 // 100 + 137160, y, w * 55 // 100 - 137160, h, tmp, max_font=8)
        del self.deal.tables[tmp]
        self._footnote(s, sp)

    def _type_checks(self, spec):
        s = self._new_slide(spec)
        rows = []
        for c in self.check_summary.get("items", []):
            rows.append({"item": c["item"], "value": c["value"], "verdict": c["verdict"], "basis": c.get("basis", "")})
        if not rows:
            rows.append({"item": "숫자 대조", "value": "-", "verdict": "미실행", "basis": "check 단계 실행 후 표시"})
        cols = [{"key": "item", "label": "검증 항목", "w": 3}, {"key": "value", "label": "검산값", "w": 1.4},
                {"key": "verdict", "label": "판정", "w": 1}, {"key": "basis", "label": "근거", "w": 4}]
        tmp = "__checks"
        self.deal.tables[tmp] = {"title": None, "columns": cols, "rows": rows}
        x, y, w, h = self.BODY
        self._table(s, x, y, w, h, tmp, show_title=False)
        del self.deal.tables[tmp]
        self._footnote(s, spec)


def build_pptx(deal, outline, out_path, check_summary=None, theme: str | Theme | None = None,
               lang: str | None = None) -> Path:
    from .themes import get_theme
    th = theme if isinstance(theme, Theme) else get_theme(theme)
    return Builder(deal, outline, theme=th, check_summary=check_summary, lang=lang).build(out_path)
