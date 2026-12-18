"""딜 데이터 파일 + 아웃라인 → IM PPT.

슬라이드에 들어가는 모든 숫자는 deal.facts / deal.tables 의 Fact 에서 오고,
어느 경로의 값을 어떤 글자로 찍었는지 trace 에 남긴다(숫자 대조용, <pptx>.trace.json).
값이 빈칸이면 붉은 "[ ]" 로 찍고 검토 메모에 오른다.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

from ..facts import Fact
from ..fmt import Segment, render_template, format_value, numbers_in, BLANK

EMU_W, EMU_H = 12192000, 6858000


@dataclass
class Theme:
    primary: str = "6B1A2B"     # VELORA 버건디
    text: str = "2B2426"
    muted: str = "958B8D"
    light: str = "F7EEF0"
    light2: str = "F3EEEC"
    accent: str = "B9975B"
    blank: str = "B01E2E"
    white: str = "FFFFFF"
    font: str = "Arial"
    font_ea: str = "맑은 고딕"


def rgb(h: str) -> RGBColor:
    return RGBColor.from_string(h)


class Builder:
    def __init__(self, deal, outline: dict, theme: Theme | None = None, check_summary: dict | None = None):
        self.deal = deal
        self.outline = {**outline, "slides": [sl for sl in outline.get("slides", []) if self._wanted(deal, sl)]}
        self.t = theme or Theme()
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Emu(EMU_W), Emu(EMU_H)
        self.layout = self.prs.slide_layouts[6]
        self.chapters = outline.get("chapters", [])
        self.trace: dict[int, dict] = {}
        self.check_summary = check_summary or {}
        self._slide_no = 0
        self._cur_sources: set[str] = set()

    @staticmethod
    def _wanted(deal, spec) -> bool:
        """only_if: 경로(또는 목록) 중 하나라도 값·행이 있으면 장을 넣는다. 없으면 장을 빼서 빈 장이 나가지 않게."""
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
        nums = numbers_in(text)
        if nums:
            self.trace[self._slide_no]["static"].extend(nums)

    def _ea(self, run):
        rPr = run._r.get_or_add_rPr()
        for tag in ("a:ea",):
            el = rPr.find(qn(tag))
            if el is None:
                el = rPr.makeelement(qn(tag), {})
                rPr.append(el)
            el.set("typeface", self.t.font_ea)

    def _run(self, para, text, size=10, bold=False, color=None, italic=False):
        r = para.add_run()
        r.text = text
        f = r.font
        f.size = Pt(size)
        f.bold = bold
        f.italic = italic
        f.name = self.t.font
        f.color.rgb = rgb(color or self.t.text)
        self._ea(r)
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
                          self.t.blank if seg.blank else color)
                self._log_value(seg.path, seg.text, f, seg.spec)
            else:
                self._run(para, seg.text, size, bold, color)
                self._log_static(seg.text)

    def tmpl(self, s):
        return render_template(self.deal, s) if s else []

    # ================================================================ chrome
    def _chrome(self, s, spec):
        t = self.t
        n = max(len(self.chapters), 1)
        x0, tab_w = 137160, min(1097280, (EMU_W - 2 * 137160) // n)
        active = spec.get("chapter")
        if spec.get("chapter") == "Appendix":
            self._text(s, x0, 91440, 2500000, 365760, "APPENDIX", 11, True, t.primary,
                       anchor=MSO_ANCHOR.MIDDLE)
        else:
            for i, ch in enumerate(self.chapters):
                is_on = ch == active
                if is_on:
                    self._box(s, x0 + i * tab_w, 91440, tab_w, 365760, fill=t.primary)
                    self._box(s, x0 + i * tab_w, 502920, tab_w, 54864, fill=t.accent)
                self._text(s, x0 + i * tab_w, 91440, tab_w, 365760, ch, 9, is_on,
                           t.white if is_on else t.muted, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        self._box(s, 137160, 557784, EMU_W - 2 * 137160, 9144, fill="E7D0D5")
        self._text(s, 502920, 640080, 11185855, 457200, spec.get("title", ""), 20, True, t.primary,
                   anchor=MSO_ANCHOR.MIDDLE)
        hl = self.tmpl(spec.get("headline"))
        if hl:
            self._box(s, 502920, 1143000, 45720, 548640, fill=t.primary)
            self._text(s, 594360, 1124712, 11094415, 585216, hl, 12, True, t.text,
                       anchor=MSO_ANCHOR.MIDDLE)
        self._text(s, 5870448, 6437376, 457200, 274320, str(self._slide_no), 9, False, t.muted,
                   PP_ALIGN.CENTER)
        self._text(s, 137160, 6473952, 4800000, 228600,
                   "Draft · 공개자료 기반 자동 생성 초안 · 사람 검토 전", 7, False, t.muted)

    def _footnote(self, s, spec):
        t = self.t
        parts = []
        fn = self.tmpl(spec.get("footnote"))
        src_ids = sorted(i for i in self._cur_sources if i != "MODEL")
        uses_model = "MODEL" in self._cur_sources
        labels = []
        for sid in src_ids:
            src = self.deal.ledger.get(sid)
            labels.append(f"{sid} {src.title}" if src else sid)
        line: list = [Segment("※ ")]
        if fn:
            line += fn + [Segment("  ")]
        if labels:
            line.append(Segment("출처: " + " · ".join(labels)))
        if uses_model:
            line.append(Segment((" / " if labels else "") + "계산: 사업수지 모델"))
        if len(line) > 1:
            self._text(s, 502920, 6172200, 11185855, 265176, line, 7, False, t.muted)

    # ============================================================ components
    def _table(self, s, x, y, w, h, tname: str, max_font=9, show_title=True, start=0):
        """표를 그린다. 다 못 그리면 다음 시작 행 번호를 돌려준다(이어지는 쪽에서 계속)."""
        t = self.t
        tb = self.deal.table(tname)
        if tb is None:
            self._text(s, x, y, w, 300000, [Segment(f"표 없음: {tname} "), Segment(BLANK, path=f"tables.{tname}", blank=True)], 9)
            return
        cols = tb["columns"]
        rows = tb["rows"][start:]
        if tb.get("source_id"):
            self._cur_sources.add(tb["source_id"])
        top = y
        if show_title and (tb.get("title") or tb.get("unit")):
            self._text(s, x, y, w * 2 // 3, 228600, (tb.get("title") or "") + (" (계속)" if start else ""),
                       9, True, t.primary)
            if tb.get("unit"):
                self._text(s, x + w // 3, y, w * 2 // 3, 228600, f"단위: {tb['unit']}", 8, False,
                           t.muted, PP_ALIGN.RIGHT)
            top += 246888
        avail = y + h - top
        n = len(rows) + 1
        row_h = max(min(avail // max(n, 1), 320040), 160000)
        max_rows = max(int(avail // row_h) - 1, 1)
        shown = rows[:max_rows]
        font = max_font if row_h >= 240000 else max(max_font - 2, 6.5)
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
        for i, r in enumerate(shown, start=1):
            bg = t.light if i % 2 == 0 else t.white
            for j, c in enumerate(cols):
                v = r.get(c["key"])
                cell = gt.cell(i, j)
                if isinstance(v, Fact):
                    txt = format_value(v.value, v.unit, c.get("fmt"))
                    num = isinstance(v.value, (int, float))
                    self._cell(cell, txt, font, v.is_blank, t.blank if v.is_blank else t.text, bg,
                               PP_ALIGN.RIGHT if num else PP_ALIGN.CENTER if j else PP_ALIGN.LEFT)
                    self._log_value(f"tables.{tname}[{start + i - 1}].{c['key']}", txt, v, c.get("fmt"))
                else:
                    txt = "" if v is None else str(v)
                    self._cell(cell, txt, font, j == 0, t.text, bg, PP_ALIGN.LEFT if j == 0 else PP_ALIGN.CENTER)
                    self._log_static(txt)
        if len(rows) > len(shown):
            self._text(s, x, top + row_h * (len(shown) + 1), w, 200000, "다음 쪽에 계속", 7, False, t.muted)
            return start + len(shown)
        return None

    def _cell(self, cell, text, size, bold, color, fill, align):
        cell.fill.solid()
        cell.fill.fore_color.rgb = rgb(fill)
        cell.margin_left = cell.margin_right = Emu(45720)
        cell.margin_top = cell.margin_bottom = Emu(9144)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf = cell.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = align
        self._run(p, text, size, bold, color)

    def _kv(self, s, x, y, w, h, rows: list[dict], title: str | None = None):
        """[{label, value(템플릿)}] 2열 표."""
        t = self.t
        top = y
        if title:
            self._text(s, x, y, w, 228600, title, 9, True, t.primary)
            top += 246888
        n = max(len(rows), 1)
        row_h = max(min((y + h - top) // n, 340000), 170000)
        font = 9 if row_h >= 250000 else 7.5
        gt = s.shapes.add_table(n, 2, Emu(x), Emu(top), Emu(w), Emu(row_h * n)).table
        gt.columns[0].width = Emu(int(w * 0.24))
        gt.columns[1].width = Emu(w - int(w * 0.24))
        for i, r in enumerate(rows):
            gt.rows[i].height = Emu(row_h)
            self._cell(gt.cell(i, 0), r.get("label", ""), font, True, t.white, t.primary, PP_ALIGN.CENTER)
            self._log_static(r.get("label", ""))
            c = gt.cell(i, 1)
            c.fill.solid()
            c.fill.fore_color.rgb = rgb(t.light if i % 2 else t.white)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            c.margin_left = Emu(91440)
            p = c.text_frame.paragraphs[0]
            c.text_frame.word_wrap = True
            self._write(p, self.tmpl(r.get("value", "")), font, False, t.text)

    def _bullets(self, s, x, y, w, h, bullets: list, title: str | None = None, size=10):
        t = self.t
        top = y
        if title:
            self._text(s, x, y, w, 228600, title, 9, True, t.primary)
            top += 246888
        paras = []
        for b in bullets:
            paras.append([Segment("• ")] + self.tmpl(b))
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
            s.shapes.add_picture(str(p), Emu(x), Emu(y), Emu(w), Emu(h - 228600))
            self._log_value(path_key, "", f)
        else:
            sh = self._box(s, x, y, w, h - 228600, fill=t.light2, line="DDD5D7")
            note = img.get("note") or "이미지 자리"
            self._text(s, x, y, w, h - 228600, [[Segment(img.get("kind", "이미지"))],
                                                 [Segment(note)]], 10, False, t.muted,
                       PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        if img.get("caption"):
            self._text(s, x, y + h - 228600, w, 228600, self.tmpl(img["caption"]), 8, False, t.muted,
                       PP_ALIGN.CENTER)

    def _chart(self, s, x, y, w, h, ch: dict):
        t = self.t
        tb = self.deal.table(ch["table"])
        if tb is None:
            self._image(s, x, y, w, h, {"kind": "차트", "note": f"표 없음: {ch['table']}"})
            return
        if tb.get("source_id"):
            self._cur_sources.add(tb["source_id"])
        rows = tb["rows"]
        cats = []
        for r in rows:
            v = r.get(ch["x"])
            cats.append(format_value(v.value, v.unit) if isinstance(v, Fact) else str(v))
            self._log_static(cats[-1])
        cd = CategoryChartData()
        cd.categories = cats
        any_val = False
        for ser in ch["series"]:
            label = next((c.get("label", ser) for c in tb["columns"] if c["key"] == ser), ser)
            vals = []
            for i, r in enumerate(rows):
                v = r.get(ser)
                val = v.value if isinstance(v, Fact) and isinstance(v.value, (int, float)) else None
                vals.append(val)
                if isinstance(v, Fact):
                    if val is not None:
                        self._log_value(f"tables.{ch['table']}[{i}].{ser}",
                                        format_value(val, v.unit, "raw"), v, "raw")
                any_val = any_val or val is not None
            cd.add_series(label, vals, number_format=ch.get("number_format", "#,##0.0"))
        if not any_val:
            self._image(s, x, y, w, h, {"kind": "차트", "note": "값이 모두 빈칸이라 그릴 수 없음"})
            return
        kind = {"bar": XL_CHART_TYPE.COLUMN_CLUSTERED, "barh": XL_CHART_TYPE.BAR_CLUSTERED,
                "stacked": XL_CHART_TYPE.COLUMN_STACKED, "line": XL_CHART_TYPE.LINE_MARKERS,
                "pie": XL_CHART_TYPE.DOUGHNUT}[ch.get("kind", "bar")]
        gf = s.shapes.add_chart(kind, Emu(x), Emu(y), Emu(w), Emu(h), cd)
        c = gf.chart
        c.font.size = Pt(8)
        c.font.name = t.font
        c.has_legend = len(ch["series"]) > 1 or ch.get("kind") == "pie"
        if c.has_legend:
            c.legend.position = XL_LEGEND_POSITION.BOTTOM
            c.legend.include_in_layout = False
        palette = [t.primary, t.accent, t.muted, "D2A9B2", "3A3537", "E4D1A6"]
        plot = c.plots[0]
        plot.has_data_labels = True
        plot.data_labels.font.size = Pt(7)
        plot.data_labels.number_format = ch.get("number_format", "#,##0.0")
        plot.data_labels.number_format_is_linked = False
        if ch.get("kind") == "pie":
            for i, pt in enumerate(plot.series[0].points):
                pt.format.fill.solid()
                pt.format.fill.fore_color.rgb = rgb(palette[i % len(palette)])
        else:
            for i, ser in enumerate(plot.series):
                fmt = ser.format
                if ch.get("kind") == "line":
                    fmt.line.color.rgb = rgb(palette[i % len(palette)])
                else:
                    fmt.fill.solid()
                    fmt.fill.fore_color.rgb = rgb(palette[i % len(palette)])
        if ch.get("title"):
            c.has_title = True
            c.chart_title.text_frame.text = ch["title"]
            c.chart_title.text_frame.paragraphs[0].runs[0].font.size = Pt(9)

    # ================================================================ layout
    BODY = (502920, 1828800, 11185855, 4297680)   # x, y, w, h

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
        t = self.t
        s = self._new_slide(spec, chrome=False)
        self._box(s, 0, 0, EMU_W, EMU_H, fill=t.primary)
        self._box(s, 685800, 2651760, 1828800, 27432, fill=t.accent)
        self._text(s, 685800, 1188720, 10000000, 400000, self.tmpl(spec.get("tagline", "")), 11, False, "E4D1A6")
        self._text(s, 685800, 1600200, 10500000, 1000000, self.tmpl(spec.get("title", "")), 36, True, t.white)
        self._text(s, 685800, 2788920, 10500000, 500000, self.tmpl(spec.get("subtitle", "")), 18, False, t.white)
        self._text(s, 685800, 3383280, 10500000, 400000, self.tmpl(spec.get("address", "")), 13, False, "F1E2C2")
        self._text(s, 685800, 5577840, 10500000, 400000, self.tmpl(spec.get("date", "")), 11, False, "E4D1A6")
        self._text(s, 685800, 6035040, 10800000, 500000,
                   "본 자료는 공개자료로 자동 생성한 검토용 초안입니다. 빈칸과 붉은 표시는 사람 확인이 필요한 값입니다.",
                   8, False, "D2A9B2")

    def _type_disclaimer(self, spec):
        s = self._new_slide(spec)
        paras = [self.tmpl(p) for p in (spec.get("text") or [])] if isinstance(spec.get("text"), list) \
            else [self.tmpl(spec.get("text", ""))]
        box = self._text(s, 685800, 1828800, 10820400, 4000000, paras, 11, False, self.t.text)
        for p in box.text_frame.paragraphs:
            p.space_after = Pt(10)
        self._footnote(s, spec)

    def _type_toc(self, spec):
        t = self.t
        s = self._new_slide(spec)
        subs: dict[str, list[str]] = {}
        for sl in self.outline["slides"]:
            if sl.get("chapter") and sl.get("type") not in ("cover", "toc", "disclaimer"):
                subs.setdefault(sl["chapter"], []).append(sl.get("short") or sl.get("title", ""))
        chs = list(self.chapters) + (["Appendix"] if "Appendix" in subs else [])
        cols = 4
        cw = 11185855 // cols
        rh = 2100000
        for i, ch in enumerate(chs):
            r, c = divmod(i, cols)
            x, y = 502920 + c * cw, 1371600 + r * rh
            num = "A" if ch == "Appendix" else f"{i + 1:02d}"
            self._text(s, x, y, cw - 91440, 400000, num, 20, True, t.accent)
            self._text(s, x, y + 400000, cw - 91440, 300000, ch, 12, True, t.primary)
            items = [[Segment(x_)] for x_ in subs.get(ch, [])[:8]]
            if items:
                self._text(s, x, y + 720000, cw - 91440, rh - 800000, items, 8, False, t.text)

    def _type_points(self, spec):
        t = self.t
        s = self._new_slide(spec)
        items = spec.get("items", [])
        y = 1280160 if not spec.get("headline") else 1828800
        step = (6035040 - y) // max(len(items), 1)
        for i, it in enumerate(items, 1):
            yy = y + (i - 1) * step
            b = self._box(s, 685800, yy, 457200, 457200, fill=t.primary, shape=MSO_SHAPE.OVAL)
            self._text(s, 0, 0, 0, 0, f"{i:02d}", 12, True, t.white, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE, shape=b)
            self._text(s, 1325880, yy, 10360152, 457200, self.tmpl(it.get("title", "")), 13, True, t.primary,
                       anchor=MSO_ANCHOR.MIDDLE)
            self._box(s, 685800, yy + 502920, 11000232, 9144, fill="DDD5D7")
            paras = [[Segment("• ")] + self.tmpl(b_) for b_ in it.get("bullets", [])]
            if paras:
                self._text(s, 1371600, yy + 548640, 10314432, step - 600000, paras, 10, False, t.text)
        self._footnote(s, spec)

    def _type_dashboard(self, spec):
        t = self.t
        s = self._new_slide(spec)
        kpis = spec.get("kpis", [])
        x, y, w, _ = self.BODY
        n = max(len(kpis), 1)
        gap = 137160
        kw = (w - gap * (n - 1)) // n
        for i, k in enumerate(kpis):
            kx = x + i * (kw + gap)
            self._box(s, kx, y, kw, 914400, fill=t.light)
            self._box(s, kx, y, kw, 36576, fill=t.primary)
            self._text(s, kx, y + 73152, kw, 260000, k.get("label", ""), 9, False, t.muted, PP_ALIGN.CENTER)
            self._text(s, kx, y + 330000, kw, 420000, self.tmpl(k.get("value", "")), 16, True, t.primary,
                       PP_ALIGN.CENTER)
            if k.get("sub"):
                self._text(s, kx, y + 680000, kw, 230000, self.tmpl(k["sub"]), 8, False, t.text, PP_ALIGN.CENTER)
        blocks = []
        for tn in spec.get("tables", []) if isinstance(spec.get("tables"), list) else ([spec["table"]] if spec.get("table") else []):
            blocks.append(("table", tn))
        if spec.get("table") and not blocks:
            blocks.append(("table", spec["table"]))
        b = self._norm_bullets(spec.get("bullets"))
        if b:
            blocks.append(("bullets", b))
        ov = self._blocks(s, blocks, (x, y + 1097280, w, 4297680 - 1097280))
        self._footnote(s, spec)
        self._continue(spec, ov)

    def _type_content(self, spec):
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
        t = self.t
        s = self._new_slide(spec)
        tb = self.deal.table(spec["table"])
        x, y, w, h = self.BODY
        if not tb:
            self._image(s, x, y, w, h, {"kind": "투자구조도", "note": f"표 없음: {spec['table']}"})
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
            self._text(s, x, ly, 1100000, lh, lname, 9, True, t.muted, anchor=MSO_ANCHOR.MIDDLE)
            self._log_static(lname)
            m = len(items)
            iw = (w - 1200000 - 137160 * (m - 1)) // max(m, 1)
            for k, (ri, r) in enumerate(items):
                bx = x + 1200000 + k * (iw + 137160)
                center = r.get("emphasis")
                self._box(s, bx, ly, iw, lh, fill=t.primary if center else t.light,
                          line=None if center else "D2A9B2", shape=MSO_SHAPE.ROUNDED_RECTANGLE)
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
                box.text_frame.paragraphs[0].runs[0].font.bold = True
            if li < nl - 1:
                ar = s.shapes.add_shape(MSO_SHAPE.DOWN_ARROW, Emu(x + w // 2 - 91440), Emu(ly + lh + 18288),
                                        Emu(182880), Emu(146304))
                ar.fill.solid(); ar.fill.fore_color.rgb = rgb(t.accent); ar.line.fill.background()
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
            rows.append({"id": src.id, "title": src.title, "publisher": src.publisher or "",
                         "as_of": src.as_of or "", "method": {"api": "API", "document": "문서",
                                                               "human": "사람 입력"}.get(src.method, src.method)})
        cols = [{"key": "id", "label": "ID", "w": 1}, {"key": "title", "label": "자료", "w": 5},
                {"key": "publisher", "label": "기관", "w": 2}, {"key": "as_of", "label": "기준일", "w": 1.3},
                {"key": "method", "label": "방법", "w": 1}]
        self._paged_table(spec, cols, rows, "sources")

    def _type_review(self, spec):
        rows = []
        for p, f in self.deal.blanks():
            if p.startswith("tables.__"):
                continue
            rows.append({"path": p, "kind": "빈칸", "note": f.note or "자료·가정 입력 필요"})
        for p, f in self.deal.needs_review():
            rows.append({"path": p, "kind": "확인", "note": f.note or "원문 대조 필요"})
        for r in self.deal.review:
            rows.append({"path": r.get("path", ""), "kind": r.get("kind", "수집"), "note": r.get("reason", "")})
        cols = [{"key": "path", "label": "항목(경로)", "w": 3}, {"key": "kind", "label": "구분", "w": 0.8},
                {"key": "note", "label": "필요한 조치", "w": 5}]
        self._paged_table(spec, cols, rows, "review", per_page=14)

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


def build_pptx(deal, outline, out_path, check_summary=None) -> Path:
    return Builder(deal, outline, check_summary=check_summary).build(out_path)
