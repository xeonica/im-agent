"""새 기본 디자인: 기준 레이아웃 PPT(19종)의 장을 복제해 IM 을 다시 짠다.

흐름
1) 기존 엔진(pptx_builder)이 IM 을 만든다. 숫자·출처 기록(trace)은 여기서 이미 정해진다.
2) 이 모듈이 그 IM 의 장마다 내용(제목·핵심 문장·표·차트·그림·글·각주)을 읽고, 장 종류와 내용에 맞는
   레이아웃을 골라 복제한 장에 값을 넣는다. 글·표 칸의 문자열은 기존 엔진이 쓴 그대로 옮긴다.
3) 장이 나뉘면(표 넘침) 숫자 기록(trace)을 새 쪽 번호에 맞게 다시 적는다. 그래서 숫자 대조는 그대로 돈다.

레이아웃에 바로 못 옮기는 장(도형을 직접 그린 구조도·카드 등)은 기존 엔진이 그린 본문을 새 디자인의
머리(탭·제목·핵심 문장·각주·바닥)를 가진 장 위에 크기만 맞춰 옮긴다(본문 옮김).

레이아웃 파일 위치는 한 곳에서 정한다: 환경변수 IMAGENT_LAYOUT_PPTX, 없으면 imagent/layouts/base19.pptx.
파일을 못 읽으면 기존 디자인 IM 을 그대로 두고, 이유를 돌려준다(검토 메모에 적힘).
"""
from __future__ import annotations

import copy
import io
import json
import os
import re
from collections import Counter
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

from ..fmt import numbers_in, BLANK
from . import tpl_fill as tf

LAYOUT_FILE = Path(os.environ.get("IMAGENT_LAYOUT_PPTX")
                   or Path(__file__).resolve().parents[1] / "layouts" / "base19.pptx")

# 레이아웃 번호(장 이름 앞 두 자리)
COVER, DISCLAIMER, TOC, CONTACT, POINTS, MAP, CHART, TABLE, TWO, GATE = 1, 2, 3, 4, 5, 8, 14, 17, 18, 19
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

# 기존 엔진 장의 영역(EMU, 12192000×6858000 기준)
HEAD_BOTTOM = 566928 + 60000
TITLE_TOP = (600000, 780000)
LEAD_TOP = 1188720
NOTE_TOP = 5900000
FOOT_TOP = 6370000


def layout_path() -> Path:
    return Path(LAYOUT_FILE)


# ------------------------------------------------------------------ 기존 장 읽기

def _txt(sh) -> str:
    return sh.text_frame.text if getattr(sh, "has_text_frame", False) and sh.has_text_frame else ""


def _paras(sh) -> list[str]:
    out = []
    for p in sh.text_frame.paragraphs:
        t = "".join(r.text for r in p.runs).strip()
        t = re.sub(r"^▪\s*", "", t)
        if t:
            out.append(t)
    return out


def _is_dark(cell) -> bool:
    try:
        if cell.fill.type != 1:
            return False
        c = cell.fill.fore_color.rgb
    except Exception:
        return False
    r, g, b = int(str(c)[0:2], 16), int(str(c)[2:4], 16), int(str(c)[4:6], 16)
    return (0.299 * r + 0.587 * g + 0.114 * b) < 120


BADGE_RE = re.compile(r"^\d{1,2}$")
SLOT_RE = re.compile(r"자리|이미지|사진|지도|조감도|그림|투시도")
UNIT_RE = re.compile(r"^\(?\s*단위\s*[:：]")
CONT_TEXTS = ("다음 쪽에 계속", "(다음 쪽에 계속)", "다음 쪽 계속")
TOTAL_NAMES = ("합계", "총계", "소계", "계", "합 계", "total", "Total", "TOTAL", "총합", "총액")


def _fill_rgb(cell):
    try:
        if cell.fill.type != 1:
            return None
        return str(cell.fill.fore_color.rgb)
    except Exception:
        return None


def _row_marks(tbl, start: int) -> list[int]:
    """원래 표에서 강조된 본문 행(합계 이름, 또는 다른 행과 다른 채움색)의 번호(본문 기준)."""
    trs = list(tbl.rows)[start:]
    fills = [_fill_rgb(r.cells[0]) for r in trs]
    from collections import Counter
    common = Counter(fills).most_common(1)[0][0] if fills else None
    marks = []
    for i, r in enumerate(trs):
        name = (r.cells[0].text or "").strip()
        if name in TOTAL_NAMES or name.startswith(("합계", "총계", "소계")):
            marks.append(i)
        elif fills[i] != common and len(trs) >= 3:
            marks.append(i)
    return marks


def _table_rows(tbl) -> dict:
    rows = [[c.text for c in r.cells] for r in tbl.rows]
    has_head = bool(rows) and _is_dark(tbl.cell(0, 0))
    if has_head:
        return {"header": [rows[0]], "rows": rows[1:], "marks": _row_marks(tbl, 1)}
    n = max((len(r) for r in rows), default=1)
    head = ["항목", "내용"] if n == 2 else [""] * n
    return {"header": [head], "rows": rows, "kv": True, "marks": _row_marks(tbl, 0)}


class _Rect:
    """여러 도형을 묶은 자리(가짜 도형): 정렬·단위 붙이기에 쓰는 위치만 가진다."""
    def __init__(self, shapes):
        self.left = min(sh.left or 0 for sh in shapes)
        self.top = min(sh.top or 0 for sh in shapes)
        self.width = max((sh.left or 0) + (sh.width or 0) for sh in shapes) - self.left
        self.height = max((sh.top or 0) + (sh.height or 0) for sh in shapes) - self.top


TAG_MAX = 10           # '핵심 요약'·'확인할 것' 같은 꼬리표 상자 글자 수
THIN = 30000           # 이보다 얇은 상자는 장식(밑줄·강조 띠)
CELL_MAX_H = 1000000   # 칸으로 볼 상자 최대 높이(그 위는 그림 자리 등)


def _inside(inner, outer, tol=25000) -> bool:
    return ((inner.left or 0) >= (outer.left or 0) - tol and (inner.top or 0) >= (outer.top or 0) - tol
            and (inner.left or 0) + (inner.width or 0) <= (outer.left or 0) + (outer.width or 0) + tol
            and (inner.top or 0) + (inner.height or 0) <= (outer.top or 0) + (outer.height or 0) + tol)


def _cells(body: list) -> tuple[list, set, set]:
    """기존 엔진이 '상자 + 같은 자리 글상자'로 그린 칸(지표 카드·항목/내용 줄·꼬리표)을 찾는다.
    반환: (items, 쓴 도형 id, 남은 빈 상자 id). 칸은 행·열이 맞으면 표로, 지표 카드 한 줄은 글로 바꾼다.
    꼬리표('핵심 요약' 등)는 지우고 옆 글만 남긴다(AI 같은 네모 상자를 없앰)."""
    autos = [sh for sh in body if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE]
    texts = [sh for sh in body if sh.shape_type == MSO_SHAPE_TYPE.TEXT_BOX]
    pics = [sh for sh in body if sh.shape_type == MSO_SHAPE_TYPE.PICTURE]
    used, orphan, cells = set(), set(), []
    for b in autos:
        if (b.height or 0) <= THIN or (b.width or 0) <= 64008:
            used.add(b.shape_id)                      # 장식
            continue
        if (b.height or 0) > CELL_MAX_H:
            continue                                  # 큰 상자(그림 자리 등)는 칸으로 보지 않음
        if (b.height or 0) > 760000 and any(_inside(t, b) and SLOT_RE.search(_txt(t)) for t in texts):
            continue                                  # '사진 자리' 같은 그림 자리
        if any(_inside(b, pc) for pc in pics):        # 사진 위 꼬리표(대상지·실거래 사례)
            used.add(b.shape_id)
            used.update(t.shape_id for t in texts if _inside(t, b))
            continue
        inner = [t for t in texts if t.shape_id not in used and _inside(t, b) and _txt(t).strip()]
        own = _paras(b) if _txt(b).strip() else []
        if not inner and not own:
            orphan.add(b.shape_id)
            continue
        lines = own + [x for t in sorted(inner, key=lambda t: ((t.top or 0), t.left or 0)) for x in _paras(t)]
        for t in inner:
            used.add(t.shape_id)
        used.add(b.shape_id)
        cells.append({"box": b, "lines": lines, "dark": _is_dark(b), "parts": [b] + inner})
    # 빈 상자 안에 다른 칸이 다 들어가면(카드 바탕) 바탕으로 보고 지운다
    for b in autos:
        if b.shape_id in orphan and any(_inside(c["box"], b) for c in cells):
            orphan.discard(b.shape_id)
            used.add(b.shape_id)
    items = []
    # 꼬리표: 짧은 글 칸 하나 + 같은 높이 오른쪽에 상자 밖 글상자
    rest = []
    for c in cells:
        b = c["box"]
        txt = " ".join(c["lines"])
        side = [t for t in texts if t.shape_id not in used and abs((t.top or 0) - (b.top or 0)) < 40000
                and (t.left or 0) >= (b.left or 0) + (b.width or 0) - 25000
                and (t.width or 0) >= 2 * (b.width or 0)]
        if len(txt) <= TAG_MAX and side and not c["dark"] and not re.search(r"\d", txt):
            continue                                 # 꼬리표는 버림(옆 글은 보통 글로 남음)
        rest.append(c)
    rows = []
    for c in sorted(rest, key=lambda c: ((c["box"].top or 0), c["box"].left or 0)):
        if rows and abs((rows[-1][0]["box"].top or 0) - (c["box"].top or 0)) < 30000:
            rows[-1].append(c)
        else:
            rows.append([c])
    for r in rows:
        r.sort(key=lambda c: c["box"].left or 0)

    def lefts(r):
        return [c["box"].left or 0 for c in r]

    blocks = []
    for r in rows:
        if blocks:
            prev = blocks[-1][-1]
            gap = (r[0]["box"].top or 0) - max((c["box"].top or 0) + (c["box"].height or 0) for c in prev)
            if (len(r) == len(prev) and all(abs(a - b) < 30000 for a, b in zip(lefts(r), lefts(prev)))
                    and gap < 300000):
                blocks[-1].append(r)
                continue
        blocks.append([r])
    for bl in blocks:
        shapes = [sh for r in bl for c in r for sh in c["parts"]]
        rect = _Rect(shapes)
        n = len(bl[0])
        grid = [[" ".join(c["lines"]) for c in r] for r in bl]
        if n == 1 and len(bl) == 1:
            ls = bl[0][0]["lines"]
            items.append({"k": "text", "sh": rect, "v": ls})
            continue
        if len(bl) == 2 and n >= 3 and all(c["dark"] for c in bl[0]) and not any(c["dark"] for c in bl[1]):
            line = " · ".join(f"{a} {b}" for a, b in zip(grid[0], grid[1]))   # 지표 카드 한 줄 → 글 한 줄
            items.append({"k": "text", "sh": rect, "v": [line], "kpi": True})
            continue
        if len(bl) > 1 and all(c["dark"] for c in bl[0]) and not all(c["dark"] for c in bl[1]):
            items.append({"k": "table", "sh": rect, "v": {"header": [grid[0]], "rows": grid[1:], "marks": []}})
            continue
        head = ["항목", "내용"] if n == 2 else [""] * n
        items.append({"k": "table", "sh": rect, "v": {"header": [head], "rows": grid, "kv": True, "marks": []}})
    return items, used, orphan


def _tags(body: list) -> tuple[set, dict]:
    """꼬리표 상자('핵심 요약'·'확인할 것' 등 짧은 글 상자 + 오른쪽 글). 반환: (지울 도형 id, {옆 글 id: 새 left})."""
    autos = [sh for sh in body if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE
             and (sh.height or 0) > THIN and (sh.width or 0) > 64008 and (sh.height or 0) <= CELL_MAX_H]
    texts = [sh for sh in body if sh.shape_type == MSO_SHAPE_TYPE.TEXT_BOX]
    drop, move = set(), {}
    for b in autos:
        if _is_dark(b):
            continue
        inner = [t for t in texts if _inside(t, b) and _txt(t).strip()]
        words = " ".join([_txt(b).strip()] + [_txt(t).strip() for t in inner]).strip()
        if not words or len(words) > TAG_MAX or re.search(r"\d", words):
            continue
        right = (b.left or 0) + (b.width or 0)
        side = [t for t in texts if t not in inner and abs((t.top or 0) - (b.top or 0)) < 40000
                and (t.left or 0) >= right - 25000 and _txt(t).strip()
                and (t.width or 0) >= 2 * (b.width or 0)]
        if not side:
            continue
        drop.add(b.shape_id)
        drop.update(t.shape_id for t in inner)
        for t in side:
            move[t.shape_id] = b.left or 0
    return drop, move


def harvest(slide) -> dict:
    """기존 엔진이 그린 장을 역할별로 나눈다."""
    out = {"title": "", "lead": "", "notes": [], "items": [], "complex": False, "chrome": [], "body": []}
    shapes = list(slide.shapes)
    boxes = {}
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and not _txt(sh).strip():
            boxes[(sh.left, sh.top, sh.width, sh.height)] = sh
    used_boxes = set()
    for sh in shapes:
        top, h = sh.top or 0, sh.height or 0
        t = _txt(sh)
        if top + h <= HEAD_BOTTOM or top >= FOOT_TOP:
            if t.strip():
                out["chrome"].append(t)
            continue
        is_text = sh.shape_type == MSO_SHAPE_TYPE.TEXT_BOX or (sh.has_text_frame and t.strip()
                                                               and sh.shape_type != MSO_SHAPE_TYPE.AUTO_SHAPE)
        if is_text and TITLE_TOP[0] <= top < TITLE_TOP[1] and (sh.width or 0) > 10_000_000:
            out["title"] = t.strip()
            continue
        if is_text and abs(top - LEAD_TOP) < 30000:
            out["lead"] = re.sub(r"^▪\s*", "", t.strip())
            continue
        if is_text and top >= NOTE_TOP and t.strip().startswith(("※", "출처")):
            out["notes"].append(t.strip())
            continue
        out["body"].append(sh)
    if any(sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and sh.has_text_frame
           and BADGE_RE.match(sh.text_frame.text.strip())
           and abs((sh.width or 0) - (sh.height or 0)) < 60000 for sh in out["body"]):
        out["complex"] = True                         # 01·02 번호 글머리 장은 원래 배치 그대로
    cell_items, cell_used, orphan = _cells(out["body"])
    out["items"].extend(cell_items)
    for sh in out["body"]:
        if sh.shape_id in cell_used:
            if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
                used_boxes.add((sh.left, sh.top, sh.width, sh.height))
            continue
        top, h = sh.top or 0, sh.height or 0
        t = _txt(sh)
        is_text = sh.shape_type == MSO_SHAPE_TYPE.TEXT_BOX or (sh.has_text_frame and t.strip()
                                                               and sh.shape_type != MSO_SHAPE_TYPE.AUTO_SHAPE)
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            out["complex"] = True
            continue
        if getattr(sh, "has_table", False) and sh.has_table:
            out["items"].append({"k": "table", "sh": sh, "v": _table_rows(sh.table)})
        elif getattr(sh, "has_chart", False) and sh.has_chart:
            out["items"].append({"k": "chart", "sh": sh})
        elif sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
            out["items"].append({"k": "pic", "sh": sh})
        elif sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
            key = (sh.left, sh.top, sh.width, sh.height)
            if t.strip():
                out["complex"] = True              # 글이 든 상자(카드·배지 등)
            elif sh.width in (45720, 64008):       # [소제목] 앞 세로 막대
                used_boxes.add(key)
            elif key in boxes:
                pass                               # 그림 자리 상자일 수 있음(아래에서 짝 확인)
            else:
                out["complex"] = True
        elif is_text and UNIT_RE.match(t.strip()) and len(t.strip()) <= 30:
            out["items"].append({"k": "unit", "sh": sh, "v": t.strip()})
        elif is_text and t.strip() in CONT_TEXTS:
            out["chrome"].append(t)                # '다음 쪽에 계속'은 새 디자인에서 뺌
        elif is_text:
            key = (sh.left, sh.top, sh.width, sh.height)
            if key in boxes and SLOT_RE.search(t):  # 그림 자리(상자 + 같은 크기 글상자)
                used_boxes.add(key)
                out["items"].append({"k": "imgslot", "sh": sh, "v": _paras(sh)})
            elif key in boxes:                     # 큰 상자에 든 지표 묶음 등은 원래 배치대로
                out["complex"] = True
            elif (sh.height or 0) in (210312, 274320) and len(sh.text_frame.paragraphs) == 1:
                out["items"].append({"k": "head", "sh": sh, "v": t.strip()})
            else:
                out["items"].append({"k": "text", "sh": sh, "v": _paras(sh)})
        else:
            out["complex"] = True
    for key, sh in boxes.items():
        if key not in used_boxes and (sh.top or 0) + (sh.height or 0) > HEAD_BOTTOM and (sh.top or 0) < FOOT_TOP:
            if sh.width not in (45720, 64008):
                out["complex"] = True
    if sum(1 for it in out["items"] if it["k"] == "pic") >= 2:
        out["complex"] = True                      # 사진 여러 장(사진 비교 카드)은 원래 배치대로
    out["items"].sort(key=lambda it: ((it["sh"].top or 0) // 120000, it["sh"].left or 0))
    # 단위 글('(단위 : 억원)')은 글머리 불릿이 아니라 같은 줄·바로 아래 표의 소제목 뒤에 붙인다
    units = [it for it in out["items"] if it["k"] == "unit"]
    out["items"] = [it for it in out["items"] if it["k"] != "unit"]
    # 머리([소제목])를 바로 아래 요소에 붙인다
    heads = [it for it in out["items"] if it["k"] == "head"]
    items = [it for it in out["items"] if it["k"] != "head"]
    for hd in sorted(heads, key=lambda it: (it["sh"].top or 0, it["sh"].left or 0)):
        hl, ht = hd["sh"].left or 0, hd["sh"].top or 0
        cands = [it for it in items if "head" not in it and (it["sh"].top or 0) >= ht - 40000
                 and abs((it["sh"].left or 0) - hl) < 260000]
        if cands:
            min(cands, key=lambda it: (it["sh"].top or 0))["head"] = hd["v"]
        else:
            items.append({"k": "text", "v": [hd["v"]], "sh": hd["sh"]})
    items.sort(key=lambda it: ((it["sh"].top or 0) // 120000, it["sh"].left or 0))
    for u in units:
        ut = u["sh"].top or 0
        cands = [it for it in items if it["k"] in ("table", "chart") and (it["sh"].top or 0) >= ut - 60000]
        if not cands:
            items.append({"k": "text", "v": [u["v"]], "sh": u["sh"]})
            continue
        ul, ur = u["sh"].left or 0, (u["sh"].left or 0) + (u["sh"].width or 0)

        def _cost(it):
            l, r = it["sh"].left or 0, (it["sh"].left or 0) + (it["sh"].width or 0)
            side = 0 if (ur > l and ul < r and ur <= r + 200000) else 10 ** 8    # 단위 글이 표 가로 범위 안(오른쪽 끝 맞춤)
            return side + abs((it["sh"].top or 0) - ut)

        tgt = min(cands, key=_cost)
        if u["v"] in (tgt.get("head") or ""):
            continue
        tgt["head"] = (tgt.get("head", "") + "  " + u["v"]).strip()
    out["items"] = items
    return out


# ------------------------------------------------------------------ 레이아웃 장 다루기

def _layout_index(prs) -> dict[int, object]:
    idx = {}
    for i, s in enumerate(prs.slides, 1):
        name = s._element.find(qn("p:cSld")).get("name") or ""
        m = re.match(r"\s*(\d{1,2})", name)
        idx[int(m.group(1)) if m else i] = s
    return idx


def _layout_numbers(slide) -> list[str]:
    """레이아웃 장에 박힌 고정 숫자(번호 상자 01·02 등). 숫자 대조에서 '고정 문구'로 친다."""
    out = []
    for sh, _c, tfr in tf._iter_text_frames(slide.shapes):
        if sh.is_placeholder:
            continue
        out.extend(numbers_in(tf.TOKEN.sub("", tfr.text)))
    return out


def _drop(slide, *keys):
    for k in keys:
        sh = tf._resolve(slide, k)
        if sh is not None:
            sh._element.getparent().remove(sh._element)


def _drop_named(slide, names: set, keep: int = 0):
    """같은 이름 도형 중 keep 번째 이후를 지운다."""
    for nm in names:
        lst = [sh for sh in slide.shapes if sh.name == nm]
        for sh in lst[keep:]:
            sh._element.getparent().remove(sh._element)


S_FONT_TAGS = (qn("a:rPr"), qn("a:defRPr"), qn("a:endParaRPr"))


def _scale_xml(el, k: float):
    for e in el.iter():
        tag = e.tag
        if tag in (qn("a:off"), qn("a:chOff")):
            e.set("x", str(int(int(e.get("x")) * k)))
            e.set("y", str(int(int(e.get("y")) * k)))
        elif tag in (qn("a:ext"), qn("a:chExt")) and e.get("cx") is not None:
            e.set("cx", str(int(int(e.get("cx")) * k)))
            e.set("cy", str(int(int(e.get("cy")) * k)))
        elif tag == qn("a:gridCol"):
            e.set("w", str(int(int(e.get("w")) * k)))
        elif tag == qn("a:tr"):
            e.set("h", str(int(int(e.get("h")) * k)))
        elif tag in S_FONT_TAGS and e.get("sz"):
            e.set("sz", str(min(400000, int(int(e.get("sz")) * k))))
        elif tag in (qn("a:ln"), qn("a:lnL"), qn("a:lnR"), qn("a:lnT"), qn("a:lnB")) and e.get("w"):
            e.set("w", str(int(int(e.get("w")) * k)))
        elif tag == qn("a:bodyPr"):
            for a in ("lIns", "rIns", "tIns", "bIns"):
                if e.get(a):
                    e.set(a, str(int(int(e.get(a)) * k)))
        elif tag == qn("a:tcPr"):
            for a in ("marL", "marR", "marT", "marB"):
                if e.get(a):
                    e.set(a, str(int(int(e.get(a)) * k)))
        elif tag == qn("a:spcPts"):
            e.set("val", str(int(int(e.get("val")) * k)))


def _copy_chart_part(src_part, dst_slide, k: float):
    """다른 PPT 의 차트 파트를 새 PPT 에 복사하고 차트 안 글자 크기를 k 배로."""
    new_cp = tf._clone_chart_part(src_part, dst_slide.part.package)
    for e in new_cp._element.iter():
        if e.tag in S_FONT_TAGS and e.get("sz"):
            e.set("sz", str(min(400000, int(int(e.get("sz")) * k))))
    return dst_slide.part.relate_to(new_cp, RT.CHART)


def copy_shape(sh, dst_slide, k: float, at=None):
    """기존 장의 도형을 새 장에 복사(위치·크기·글자 k 배). at=(x, y, w, h) 면 그 자리에 맞춘다."""
    el = copy.deepcopy(sh._element)
    src_part = sh.part
    for e in el.iter():
        for attr, v in list(e.attrib.items()):
            if not attr.startswith("{%s}" % R_NS):
                continue
            rel = src_part.rels.get(v) if hasattr(src_part.rels, "get") else None
            if rel is None:
                try:
                    rel = src_part.rels[v]
                except KeyError:
                    rel = None
            if rel is None or rel.is_external:
                del e.attrib[attr]
                continue
            if rel.reltype == RT.CHART:
                e.set(attr, _copy_chart_part(rel.target_part, dst_slide, k))
            elif rel.reltype == RT.IMAGE:
                _ip, rid = dst_slide.part.get_or_add_image_part(io.BytesIO(rel.target_part.blob))
                e.set(attr, rid)
            else:
                del e.attrib[attr]
    _scale_xml(el, k)
    dst_slide.shapes._spTree.append(el)
    new = dst_slide.shapes[-1]
    if at is not None:
        x, y, w, h = at
        new.left, new.top, new.width, new.height = int(x), int(y), int(w), int(h)
    return new


def _hex_luma(h: str) -> float:
    h = str(h).lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _solid_rgb(sh):
    try:
        if sh.fill.type == 1:
            return str(sh.fill.fore_color.rgb)
    except Exception:  # 테마 색·그라데이션 등
        return None
    return None


def debox(slide, text_rgb: str, rule_rgb: str, dark_rgb: str) -> int:
    """기존 엔진이 꾸밈으로 그린 상자(이름 'deco:…')를 기준 레이아웃처럼 바꾼다 — 새 네모 상자를 만들지 않는다.
    panel: 바탕 상자를 지움. head(진한 머리 띠): 띠 아래쪽 얇은 진한 괘선만 남김(레이아웃 소제목 괘선과 같은 방식).
    row(표처럼 늘어선 칸): 줄 아래쪽 얇은 회색 괘선만 남김. 진한 상자 위에 있던 흰 글자는 본문 글색으로 바꾼다.
    반환: 바꾼 상자 수."""
    from pptx.dml.color import RGBColor
    from pptx.util import Emu
    dark_areas, n = [], 0
    for sh in list(slide.shapes):
        nm = sh.name or ""
        if not nm.startswith("deco:"):
            continue
        kind = nm.split(":", 1)[1]
        fill = _solid_rgb(sh)
        box = (sh.left or 0, sh.top or 0, sh.width or 0, sh.height or 0)
        if fill and _hex_luma(fill) < 0.5:
            dark_areas.append(box)
        x, y, w, h = box
        if kind == "panel":
            sh._element.getparent().remove(sh._element)
        elif kind in ("head", "row"):
            t = 12700 if kind == "head" else 6350
            sh.top, sh.height = Emu(y + h - t), Emu(t)
            sh.fill.solid()
            sh.fill.fore_color.rgb = RGBColor.from_string(dark_rgb if kind == "head" else rule_rgb)
            sh.line.fill.background()
            sh.name = f"rule:{kind}"
        else:
            continue
        n += 1
    if not dark_areas:
        return n
    for sh in slide.shapes:
        if not getattr(sh, "has_text_frame", False) or not sh.has_text_frame:
            continue
        cx, cy = (sh.left or 0) + (sh.width or 0) / 2, (sh.top or 0) + (sh.height or 0) / 2
        if not any(x <= cx <= x + w and y <= cy <= y + h for x, y, w, h in dark_areas):
            continue
        for para in sh.text_frame.paragraphs:
            for r in para.runs:
                try:
                    c = str(r.font.color.rgb) if r.font.color and r.font.color.type is not None else None
                except Exception:
                    c = None
                if c and _hex_luma(c) > 0.8:
                    r.font.color.rgb = RGBColor.from_string(text_rgb)
    return n


def _tighten(sh):
    """한 줄짜리 글상자는 글 길이만큼만 폭을 남긴다(옆 글상자와 겹쳐 보이는 것 방지)."""
    from pptx.enum.text import PP_ALIGN
    from .tpl_check import text_need
    if sh.shape_type != MSO_SHAPE_TYPE.TEXT_BOX or not sh.has_text_frame:
        return
    paras = sh.text_frame.paragraphs
    if len(paras) != 1 or not paras[0].runs:
        return
    need_h, need_w = text_need(sh.text_frame, 10 ** 9)
    need_w = int(need_w * 1.18) + 40000      # 글꼴 폭 추정이 실제보다 좁아 줄바꿈되던 문제 → 여유를 더 둠
    bp = sh.text_frame._txBody.find(qn("a:bodyPr"))
    if need_h > sh.height * 1.05:
        return
    if bp is not None and len("".join(r.text for r in paras[0].runs)) <= 24 and need_w <= sh.width * 1.12:
        bp.set("wrap", "none")                # 한 줄짜리 숫자·이름은 줄바꿈하지 않음(1086.00 %·999 세대 갈라짐 방지)
    if need_w >= sh.width:
        return
    al = paras[0].alignment
    if al == PP_ALIGN.RIGHT:
        sh.left = sh.left + sh.width - need_w
    elif al == PP_ALIGN.CENTER:
        sh.left = sh.left + (sh.width - need_w) // 2
    sh.width = need_w


def _geom(sh):
    return (sh.left, sh.top, sh.width, sh.height)


def _replace_with(slide, key, src_sh, k):
    """레이아웃의 자리(key)를 기존 장의 도형(차트 등)으로 바꿔 끼운다."""
    tgt = tf._resolve(slide, key)
    at = _geom(tgt) if tgt is not None else None
    new = copy_shape(src_sh, slide, k, at)
    if tgt is not None:
        tgt._element.addprevious(new._element)
        tgt._element.getparent().remove(tgt._element)
    return new


def _tile_pictures(slide, key, pics, k):
    tgt = tf._resolve(slide, key)
    if tgt is None:
        return
    x, y, w, h = _geom(tgt)
    n = len(pics)
    cols = 1 if n == 1 else 2 if n <= 4 else 3
    rows = -(-n // cols)
    gap = int(w * 0.015)
    cw, ch = (w - gap * (cols - 1)) // cols, (h - gap * (rows - 1)) // rows
    for i, p in enumerate(pics):
        r, c = divmod(i, cols)
        pw, ph = p.width or 1, p.height or 1
        sc = min(cw / pw, ch / ph)
        nw, nh = int(pw * sc), int(ph * sc)
        copy_shape(p, slide, k, (x + c * (cw + gap) + (cw - nw) // 2, y + r * (ch + gap) + (ch - nh) // 2, nw, nh))
    tgt._element.getparent().remove(tgt._element)


def _set_page_numbers(slide, no: int):
    for sh in slide.shapes:
        if sh.is_placeholder and sh.has_text_frame:
            for fld in sh._element.iter(qn("a:fld")):
                if (fld.get("type") or "") == "slidenum":
                    t = fld.find(qn("a:t"))
                    if t is not None:
                        t.text = str(no)


def fit_note(slide, min_pt: float = 7.0):
    """각주가 한 줄 자리보다 길면 위로 늘리고, 본문과 닿으면 글자를 줄인다(최소 7pt)."""
    from .tpl_check import text_need, _para_pt
    note = tf._resolve(slide, "note")
    if note is None or not note.has_text_frame:
        return
    bottom = note.top + note.height
    above = [sh.top + sh.height for sh in slide.shapes
             if sh is not note and sh.width and sh.top is not None and not sh.is_placeholder
             and sh.name not in ("tab", "tabActive", "tabUnderline") and sh.top < note.top
             and sh.top > slide.part.package.presentation_part.presentation.slide_height * 0.12]
    ceiling = min(max(above, default=0) + 40000, note.top)
    for _ in range(12):
        need, _w = text_need(note.text_frame, note.width)
        if need <= note.height:
            return
        top = bottom - need
        if top >= ceiling:
            note.top, note.height = int(top), int(need)
            return
        note.top, note.height = int(ceiling), int(bottom - ceiling)
        sizes = [_para_pt(p_, 9) for p_ in note.text_frame.paragraphs]
        if max(sizes) <= min_pt:
            return
        for p_ in note.text_frame.paragraphs:
            new = max(min_pt, _para_pt(p_, 9) * 0.9)
            for r in p_.runs:
                r.font.size = int(new * 12700)


def fit_text(slide, key="text", min_pt: float = 8.0):
    """글 자리(text)가 넘치면 각주 바로 위까지 늘리고, 그래도 넘치면 글자를 줄인다."""
    from .tpl_check import text_need, _para_pt
    box = tf._resolve(slide, key)
    if box is None or not box.has_text_frame:
        return
    note = tf._resolve(slide, "note")
    floor = (note.top - 60000) if note is not None and note.top > box.top else box.top + box.height
    for _ in range(12):
        need, _w = text_need(box.text_frame, box.width)
        if need <= box.height:
            return
        box.height = int(max(box.height, min(need, floor - box.top)))
        if need <= box.height:
            return
        if max(_para_pt(p_, 10) for p_ in box.text_frame.paragraphs) <= min_pt:
            return
        for p_ in box.text_frame.paragraphs:
            new = max(min_pt, _para_pt(p_, 10) * 0.9)
            for r in p_.runs:
                r.font.size = int(new * 12700)


HEAD_NAMES = ("locHead", "subhead", "hlHead")
SHRINK_NAMES = ("locBody",)     # 지도 옆 본문: 자리를 늘릴 수 없어 글자만 줄인다


def fit_shrink(slide, names=SHRINK_NAMES, min_pt: float = 8.0):
    """이름이 names 인 글상자 중 하나라도 넘치면 같은 이름 상자들의 글자를 함께 10%씩 줄인다(최소 min_pt).
    한 장 안 본문 칸들의 글자 크기를 맞추려고 같이 줄인다."""
    from .tpl_check import text_need, _para_pt
    for name in names:
        boxes = [sh for sh in slide.shapes
                 if sh.name == name and sh.has_text_frame and sh.text_frame.text.strip()]
        for _ in range(12):
            if all(text_need(b.text_frame, b.width)[0] <= b.height for b in boxes):
                break
            if max(_para_pt(p_, 10) for b in boxes for p_ in b.text_frame.paragraphs) <= min_pt:
                break
            for b in boxes:
                for p_ in b.text_frame.paragraphs:
                    new = max(min_pt, _para_pt(p_, 10) * 0.9)
                    for r in p_.runs:
                        r.font.size = int(new * 12700)


def fit_labels(slide, slack: float = 1.35):
    """한두 글자 차이로 줄이 넘어가 상자를 넘치는 짧은 글(꼬리표·소제목 등)은 한 줄에 들어가게 글자를 조금 줄인다.
    넘침이 크면(폭의 1.35배 넘게 긴 글) 건드리지 않는다 — 그건 배치를 고쳐야 할 문제."""
    from .tpl_check import text_need, _para_pt, _insets
    for sh in slide.shapes:
        if sh.is_placeholder or not sh.has_text_frame or sh.width is None or not sh.text_frame.text.strip():
            continue
        if sh.name in ("tab", "text", "note", "lead"):
            continue
        tf_ = sh.text_frame
        need, longest = text_need(tf_, sh.width)
        if need <= sh.height * 1.10:
            continue
        l, r, _t, _b = _insets(tf_)
        avail = sh.width - l - r
        long_ = longest - l - r
        lim = 2.0 if sh.name in HEAD_NAMES else slack     # 소제목은 한 줄이어야 해서 더 많이 줄여도 맞춘다
        if long_ <= avail:
            # 한 줄에 들어가는데 상자 높이가 한 줄보다 낮은 글(얇은 누적 막대 칸 등): 높이에 맞게 글자를 줄인다.
            # 줄일 폭이 크면(30% 넘게) 건드리지 않는다 — 그건 배치를 고쳐야 할 문제.
            paras = [p_ for p_ in tf_.paragraphs if "".join(x.text for x in p_.runs).strip()]
            room = sh.height - _t - _b
            if len(paras) == 1 and need - _t - _b > 0 and room > 0:
                k = room / (need - _t - _b) * 0.98
                if 0.7 <= k < 1:
                    pt = _para_pt(paras[0], 10) * k
                    for run in paras[0].runs:
                        run.font.size = int(pt * 12700)
            continue
        if long_ > avail * lim:
            continue
        k = avail / long_ * 0.97
        for p_ in tf_.paragraphs:
            pt = _para_pt(p_, 10) * k
            for run in p_.runs:
                run.font.size = int(pt * 12700)


# ------------------------------------------------------------------ 장 종류별 값 만들기

def _seg(segs) -> str:
    return "".join(s.text for s in segs or [])


def _note(h) -> list[str]:
    lines = [re.sub(r"^※\s*", "", n) for n in h["notes"]]
    return lines


DENSE_CHARS = 900      # 표 하나의 글자 수가 이보다 많으면 반쪽 칸에 넣지 않는다
PAGE_LINES = 26        # 전폭 표 한 장에 들어가는 줄 수(머리행 제외, 대략)
LINE_CHARS = 60        # 전폭 표에서 가장 넓은 열 한 줄 글자 수(대략)


def _dense(v) -> bool:
    return sum(len(str(c or "")) for r in v.get("rows", []) for c in r) > DENSE_CHARS


def _row_lines(row) -> int:
    longest = max([len(str(c or "")) for c in row] + [0])
    return max(1, -(-longest // LINE_CHARS))


def _split_rows(v) -> list:
    """줄 수가 한 장을 넘는 표를 여러 장으로(머리행 반복, 강조 행 번호도 따라 옮김)."""
    rows = v.get("rows") or []
    if sum(_row_lines(r) for r in rows) <= PAGE_LINES:
        return [v]
    parts, cur, n, start = [], [], 0, 0
    for i, r in enumerate(rows):
        k = _row_lines(r)
        if cur and n + k > PAGE_LINES:
            parts.append((start, cur))
            cur, n, start = [], 0, i
        cur.append(r)
        n += k
    if cur:
        parts.append((start, cur))
    marks = v.get("marks") or []
    return [{**v, "rows": rr, "marks": [m - st for m in marks if st <= m < st + len(rr)]} for st, rr in parts]


def _common(h, tabs, active) -> dict:
    v = {"tabs": tabs, "tab_active": active}
    if h["title"]:
        v["title"] = h["title"]
    if h["lead"]:
        v["lead"] = h["lead"]
    if h["notes"]:
        v["note"] = _note(h)
    return v


LEAD_GAP = 200000     # 제목과 핵심 문장 사이를 조금 띄운다(레이아웃 단위 EMU)


def _cleanup_common(slide, v):
    if "lead" not in v:
        _drop(slide, "lead")
    else:
        from .tpl_check import text_need
        lead = tf._resolve(slide, "lead")
        if lead is not None and lead.has_text_frame:
            need, _w = text_need(lead.text_frame, lead.width)
            bottom = lead.top + max(need, 1)
            below = [sh.top for sh in slide.shapes if sh.shape_id != lead.shape_id and sh.top is not None and sh.width
                     and sh.top >= lead.top + 50000 and sh.top < lead.top + 3_000_000
                     and sh.left < lead.left + lead.width and sh.left + sh.width > lead.left]
            room = (min(below) - 40000 - bottom) if below else LEAD_GAP
            shift = min(LEAD_GAP, room)
            if shift > 60000:
                lead.top = lead.top + shift
                cap = (min(below) - 40000 - lead.top) if below else lead.height
                lead.height = int(max(need, min(lead.height, cap)))
    if "note" not in v:
        _drop(slide, "note")


class Composer:
    def __init__(self, layout_prs, builder, deal):
        self.prs = layout_prs
        self.L = _layout_index(layout_prs)
        self.b = builder
        self.deal = deal
        self.k = layout_prs.slide_width / 12192000
        self.specs = {}
        for sp in builder.outline["slides"]:
            self.specs.setdefault(sp.get("id"), sp)
        self.chapters = list(builder.chapters)
        self.report: list = []
        self.method = Counter()
        self.copied: set = set()      # 본문 옮김 장(기존 엔진이 이미 맞춘 배치라 표 나누기 안 함)

    # 새 장 하나 만들기
    def new(self, no):
        src = self.L[no]
        s = tf.duplicate_slide(self.prs, src)
        g = {sh.shape_id: (sh.left, sh.top, sh.left + sh.width, sh.top + sh.height)
             for sh in src.shapes if sh.width is not None}
        return s, g

    def tabs(self, spec):
        ch = (spec or {}).get("chapter")
        names = self.chapters[:8]
        if ch == "Appendix":
            return names, None
        return names, (names.index(ch) + 1) if ch in names else None

    # ---- 장 종류별
    def cover(self, spec, h):
        s, g = self.new(COVER)
        b = self.b
        title = _seg(b.tmpl(spec.get("title") or "{deal.name}")) or _seg(b.tmpl("{deal.name}"))
        v = {"coverTitle": [title]}
        sub = _seg(b.tmpl(spec.get("subtitle", ""))) if spec.get("subtitle") else ""
        v["coverSub"] = sub or "투자제안서"
        desc = []
        for key in ("address", "scale", "summary"):
            if spec.get(key):
                desc.append(_seg(b.tmpl(spec[key])))
        v["coverDesc"] = desc or [""]
        team = b.b.ko_corp if getattr(b.b, "ko_corp", "") else ""
        dept = _seg(b.tmpl(spec.get("dept", ""))) if spec.get("dept") else ""
        v["coverTeam"] = "  ·  ".join(x for x in (team, dept) if x)
        v["coverDate"] = _seg(b.tmpl(spec.get("date", ""))) if spec.get("date") else ""
        v["coverImgNote"] = ""
        if b.b.en:                              # 영문 회사명은 입력할 때만
            v["coverKicker"] = f"{b.b.en}  ·  Investment Memorandum"
        tf.fill_slide(s, v, self.report, "표지")
        for k_ in ("coverTeam", "coverDate", "coverImgNote"):
            if not v.get(k_):
                _drop(s, k_)
        return [(s, g, COVER)]

    def disclaimer(self, spec, h):
        s, g = self.new(DISCLAIMER)
        b = self.b
        items = spec.get("items") or []
        if not items:
            txt = spec.get("text") or []
            txt = txt if isinstance(txt, list) else [txt]
            items = [{"title": "", "text": t_} for t_ in txt]
        v = {"title": spec.get("title") or "면책 조항"}
        if spec.get("lead"):
            v["disHead"] = _seg(b.tmpl(spec["lead"]))
        n = len([sh for sh in s.shapes if sh.name == "disTxt"])
        for i, it in enumerate(items[:n], 1):
            v[f"disLab#{i}"] = it.get("title", "")
            v[f"disTxt#{i}"] = _seg(b.tmpl(it.get("text", "")))
        tabs = [sh for sh in s.shapes if sh.name == "tab"]
        tf.fill_slide(s, v, self.report, "면책")
        if "disHead" not in v:
            _drop(s, "disHead")
        m = min(len(items), n)
        _drop_named(s, {"disNum", "disNumT", "disLab", "disTxt"}, keep=m)
        _drop_named(s, {"disRule"}, keep=max(m - 1, 0))
        return [(s, g, DISCLAIMER)]

    def toc(self, spec, h):
        s, g = self.new(TOC)
        subs: dict[str, list[str]] = {}
        for sl in self.b.outline["slides"]:
            if sl.get("chapter") and sl.get("type") not in ("cover", "toc", "disclaimer", "contact"):
                x_ = (sl.get("short") or sl.get("title", "")).split(" (")[0]
                lst = subs.setdefault(sl["chapter"], [])
                if x_ not in lst:
                    lst.append(x_)
        chs = [c for c in self.chapters if c in subs] + (["Appendix"] if "Appendix" in subs else [])
        cols = sorted([sh for sh in s.shapes if sh.name == "tocTitle"], key=lambda z: z.left)
        bottom = int(1250 * 9144)
        for ci, col in enumerate(cols):
            x0 = col.left
            mine = lambda nm: sorted([sh for sh in s.shapes if sh.name == nm and abs(sh.left - x0) < 300000],
                                     key=lambda z: z.top)
            if ci >= len(chs):
                for nm in ("tocNo", "tocTitle", "tocRule", "tocItem"):
                    for sh in mine(nm):
                        sh._element.getparent().remove(sh._element)
                continue
            ch = chs[ci]
            for sh in mine("tocNo"):
                tf.set_text(sh.text_frame, "A" if ch == "Appendix" else f"{self.chapters.index(ch) + 1:02d}")
            tf.set_text(col.text_frame, ch)
            items = mine("tocItem")
            lines = subs.get(ch, [])[:10]
            if items:
                tf.set_text(items[0].text_frame, lines or [""])
                items[0].height = bottom - items[0].top
                bp = items[0].text_frame._txBody.find(qn("a:bodyPr"))
                if bp is not None:
                    bp.set("anchor", "t")
                for sh in items[1:]:
                    sh._element.getparent().remove(sh._element)
        tf._set_tabs(s, ["면책 조항", "목차"], 2, self.report, "목차")
        return [(s, g, TOC)]

    def contact(self, spec, h):
        s, g = self.new(CONTACT)
        b = self.b
        people = spec.get("people") or []
        v = {"ctSub": b.b.ko_corp or ""}
        if b.b.en_title:
            v["ctKicker"] = f"{b.b.en_title}  ·  Investment Memorandum"
        for i, pp in enumerate(people[:4], 1):
            v[f"ctName#{i}"] = _seg(b.tmpl(pp.get("name", ""))) or BLANK
            v[f"ctOrg#{i}"] = _seg(b.tmpl(pp.get("role", ""))) or BLANK
            v[f"ctMail#{i}"] = _seg(b.tmpl(pp.get("contact", ""))) or BLANK
        if not people:
            v.update({"ctName": BLANK, "ctOrg": BLANK, "ctMail": BLANK})
        v["ctDate"] = "  ·  ".join(x for x in (b.b.ko_corp, _seg(b.tmpl(spec.get("date", ""))) if spec.get("date")
                                               else "") if x)
        tf.fill_slide(s, v, self.report, "연락처")
        m = max(len(people[:4]), 1)
        _drop_named(s, {"ctName", "ctOrg", "ctMail"}, keep=m)
        if not v["ctSub"]:
            _drop(s, "ctSub")
        return [(s, g, CONTACT)]

    def points(self, spec, h):
        b = self.b
        items = b._clean_points(spec.get("items", []))
        out = []
        for page in range(0, max(len(items), 1), 3):
            chunk = items[page:page + 3]
            s, g = self.new(POINTS)
            tabs, act = self.tabs(spec)
            v = _common(h, tabs, act)
            v.pop("lead", None)
            for i, it in enumerate(chunk, 1):
                v[f"hlHead#{i}"] = _seg(b.tmpl(it.get("title", "")))
                v[f"hlBody#{i}"] = [_seg(b.tmpl(x)) for x in it.get("bullets", [])] or [""]
            tf.fill_slide(s, v, self.report, "핵심 포인트")
            _drop_named(s, {"hlNum", "hlHead", "hlRule", "hlBody"}, keep=len(chunk))
            if h["lead"] and page == 0:     # 핵심 문장은 레이아웃에 자리가 없어 각주 위 줄로
                pass
            _cleanup_common(s, v)
            out.append((s, g, POINTS))
        return out

    def body_copy(self, spec, h):
        """본문 옮김: 새 머리 + 기존 엔진이 그린 본문."""
        s, g = self.new(TABLE)
        tabs, act = self.tabs(spec)
        v = _common(h, tabs, act)
        tf.fill_slide(s, v, self.report, h["title"])
        _drop(s, "opsTable")
        _cleanup_common(s, v)
        drop, move = _tags(h["body"])       # 꼬리표 상자는 빼고 옆 글을 왼쪽으로 넓힘
        for sh in h["body"]:
            if sh.shape_id in drop:
                continue
            if sh.shape_id in move:
                r = (sh.left or 0) + (sh.width or 0)
                sh.left, sh.width = move[sh.shape_id], r - move[sh.shape_id]
            new = copy_shape(sh, s, self.k)
            _tighten(new)
        t = self.b.t
        if debox(s, t.text, t.rule, t.primary):
            self.method["상자 걷어냄"] += 1
        self.method["본문 옮김"] += 1
        self.copied.add(id(s))
        return [(s, g, TABLE)]

    def generic(self, spec, h):
        items = h["items"]
        tables = [it for it in items if it["k"] == "table"]
        charts = [it for it in items if it["k"] == "chart"]
        pics = [it for it in items if it["k"] == "pic"]
        slots = [it for it in items if it["k"] == "imgslot"]
        texts = [it for it in items if it["k"] == "text"]
        tabs, act = self.tabs(spec)
        out = []

        def text_lines(ts):
            lines = []
            for it in ts:
                if it.get("head"):
                    lines.append(it["head"])
                lines.extend(it["v"])
            return lines

        if pics or slots:
            s, g = self.new(MAP)
            v = _common(h, tabs, act)
            heads = [it.get("head") for it in items if it.get("head")]
            v["locHead"] = heads[0] if heads else ""
            lines = text_lines(texts)
            if slots and not pics:
                v["mapWide"] = [x for it in slots for x in it["v"]]
            subs = [sh for sh in s.shapes if sh.name == "locBody"]
            chunks = [lines[i::len(subs)] for i in range(len(subs))] if lines else []
            if lines:
                per = -(-len(lines) // len(subs))
                chunks = [lines[i * per:(i + 1) * per] for i in range(len(subs))]
            for i, c in enumerate(chunks, 1):
                if c:
                    v[f"locBody#{i}"] = c
            tf.fill_slide(s, v, self.report, h["title"])
            used = len([c for c in chunks if c])
            _drop_named(s, {"locBody"}, keep=used)
            _drop_named(s, {"locSub", "lg", "lgT"}, keep=0)
            _drop_named(s, {"locRule"}, keep=max(used, 1))
            if not v["locHead"]:
                _drop(s, "locHead")
            if pics:
                _tile_pictures(s, "mapWide", [p["sh"] for p in pics], self.k)
            _cleanup_common(s, v)
            out.append((s, g, MAP))
            for t_ in tables:
                out += self._table_page(spec, h, t_, tabs, act, cont=True)
            for c in charts:
                out += self._chart_page(spec, h, c, None, [], tabs, act, cont=True)
            self.method["지도"] += 1
            return out

        if charts:
            first_tab = tables[0] if tables else None
            out += self._chart_page(spec, h, charts[0], first_tab, text_lines(texts), tabs, act)
            for c in charts[1:]:
                out += self._chart_page(spec, h, c, None, [], tabs, act, cont=True)
            for t_ in tables[1:]:
                out += self._table_page(spec, h, t_, tabs, act, cont=True)
            self.method["차트+표"] += 1
            return out

        if len(tables) >= 2 and any(_dense(t_["v"]) for t_ in tables[:2]):
            # 글이 긴 표 두 개를 반씩 나눠 놓으면 칸이 빽빽해져 글이 잘린다 → 표마다 전폭 장
            for i, t_ in enumerate(tables):
                out += self._table_page(spec, h, t_, tabs, act, cont=i > 0)
            self.method["전폭 표"] += 1
            return out

        if len(tables) >= 2:
            s, g = self.new(TWO)
            v = _common(h, tabs, act)
            v["table"] = tables[0]["v"]
            v["table#2"] = tables[1]["v"]
            for i, t_ in enumerate(tables[:2], 1):
                if t_.get("head"):
                    v["subhead" + ("" if i == 1 else "#2")] = t_["head"]
            lines = text_lines(texts)
            if lines:
                v["text"] = lines
            tf.fill_slide(s, v, self.report, h["title"])
            self._drop_heads(s, v, 2)
            if "text" not in v:
                _drop(s, "text")
            _cleanup_common(s, v)
            out.append((s, g, TWO))
            for t_ in tables[2:]:
                out += self._table_page(spec, h, t_, tabs, act, cont=True)
            self.method["표 두 개"] += 1
            return out

        if len(tables) == 1:
            lines = text_lines(texts)
            if lines:
                s, g = self.new(TWO)
                v = _common(h, tabs, act)
                v["table"] = tables[0]["v"]
                if tables[0].get("head"):
                    v["subhead"] = tables[0]["head"]
                v["text"] = lines
                t1, t2 = tf._resolve(s, "table"), tf._resolve(s, "table#2")
                if t1 is not None and t2 is not None:
                    t1.width = t2.left + t2.width - t1.left
                    tf._fit_width(t1, t1.table, t1.width)
                    t2._element.getparent().remove(t2._element)
                tf.fill_slide(s, v, self.report, h["title"])
                self._drop_heads(s, v, 2)
                tb, txt = tf._resolve(s, "table"), tf._resolve(s, "text")
                if tb is not None and txt is not None:     # 짧은 표면 글을 표 바로 아래로 올림
                    want = tb.top + tb.height + 260000
                    if want < txt.top:
                        txt.height, txt.top = txt.height + (txt.top - want), want
                _cleanup_common(s, v)
                out.append((s, g, TWO))
                self.method["표+글"] += 1
                return out
            out += self._table_page(spec, h, tables[0], tabs, act)
            self.method["전폭 표"] += 1
            return out

        if texts:
            groups = []
            for it in texts:
                head = it.get("head") or ""
                body = list(it["v"])
                if not head and body:
                    head, body = body[0], body[1:]
                groups.append((head, body))
            for page in range(0, len(groups), 3):
                chunk = groups[page:page + 3]
                s, g = self.new(POINTS)
                v = _common(h, tabs, act)
                for i, (hd, bd) in enumerate(chunk, 1):
                    v[f"hlHead#{i}"] = hd
                    v[f"hlBody#{i}"] = bd or [""]
                lead = v.pop("lead", None)
                if lead:
                    v["hlHead#1"] = v.get("hlHead#1", "")
                tf.fill_slide(s, v, self.report, h["title"])
                _drop_named(s, {"hlNum", "hlHead", "hlRule", "hlBody"}, keep=len(chunk))
                for i, (hd, bd) in enumerate(chunk, 1):
                    if not bd:
                        sh = tf._resolve(s, f"hlBody#{i}")
                        if sh is not None:
                            tf.set_text(sh.text_frame, "")
                if lead:
                    self._extra_lead[id(s)] = lead
                _cleanup_common(s, v)
                out.append((s, g, POINTS))
            self.method["글"] += 1
            return out

        s, g = self.new(TABLE)
        v = _common(h, tabs, act)
        tf.fill_slide(s, v, self.report, h["title"])
        _drop(s, "opsTable")
        _cleanup_common(s, v)
        self.method["빈 장"] += 1
        return [(s, g, TABLE)]

    _extra_lead: dict = {}

    def _drop_heads(self, s, v, n):
        heads = [sh for sh in s.shapes if sh.name == "subhead"]
        dots = [sh for sh in s.shapes if sh.name == "subDot"]
        for i in range(len(heads)):
            key = "subhead" + ("" if i == 0 else f"#{i + 1}")
            gone = key not in v
            if i == 1 and tf._resolve(s, "table#2") is None:
                gone = True
            if gone:
                heads[i]._element.getparent().remove(heads[i]._element)
                if i < len(dots):
                    dots[i]._element.getparent().remove(dots[i]._element)

    def _table_page(self, spec, h, t_, tabs, act, cont=False):
        parts = _split_rows(t_["v"])
        if len(parts) > 1:
            out = []
            for i, part in enumerate(parts):
                out += self._table_page(spec, h, {**t_, "v": part}, tabs, act, cont=cont or i > 0)
            return out
        cells = [c for r in t_["v"]["rows"] for c in r if c]
        avg = sum(len(c) for c in cells) / max(len(cells), 1)
        no, key = (GATE, "gateTable") if avg > 22 else (TABLE, "opsTable")
        s, g = self.new(no)
        v = _common(h, tabs, act)
        if cont:
            v = {"tabs": tabs, "tab_active": act, "title": (h["title"] + " (계속)").strip()}
        v[key] = t_["v"]
        if t_.get("head"):
            v["lead"] = t_["head"] if cont or "lead" not in v else v["lead"]
        tf.fill_slide(s, v, self.report, h["title"])
        _cleanup_common(s, v)
        return [(s, g, no)]

    def _chart_page(self, spec, h, c, t_, lines, tabs, act, cont=False):
        s, g = self.new(CHART)
        v = _common(h, tabs, act)
        if cont:
            v = {"tabs": tabs, "tab_active": act, "title": (h["title"] + " (계속)").strip()}
        if c.get("head"):
            v["subhead"] = c["head"]
        if t_ is not None:
            v["table"] = t_["v"]
            if t_.get("head"):
                v["subhead#2"] = t_["head"]
        if lines:
            v["text"] = lines
        tf.fill_slide(s, v, self.report, h["title"])
        _replace_with(s, "chart", c["sh"], self.k)
        _drop(s, "unit")
        if t_ is None:
            tb = tf._resolve(s, "table")
            txt = tf._resolve(s, "text")
            if tb is not None:
                if txt is not None and lines:
                    txt.top, txt.height = tb.top, txt.top + txt.height - tb.top
                tb._element.getparent().remove(tb._element)
        heads = [sh for sh in s.shapes if sh.name == "subhead"]
        dots = [sh for sh in s.shapes if sh.name == "subDot"]
        for i, key in enumerate(("subhead", "subhead#2")):
            if key not in v and i < len(heads):
                heads[i]._element.getparent().remove(heads[i]._element)
                if i < len(dots):
                    dots[i]._element.getparent().remove(dots[i]._element)
        if "text" not in v:
            _drop(s, "text")
        _cleanup_common(s, v)
        return [(s, g, CHART)]

    def compose(self, spec, h):
        t = (spec or {}).get("type")
        fn = {"cover": self.cover, "disclaimer": self.disclaimer, "toc": self.toc,
              "contact": self.contact, "points": self.points}.get(t)
        if fn is not None:
            self.method[t] += 1
            return fn(spec, h)
        if h["complex"] or t == "structure":
            return self.body_copy(spec, h)
        return self.generic(spec, h)


# ------------------------------------------------------------------ 전체

def _page_text(slide) -> str:
    from .check import slide_texts
    return "\n".join(slide_texts(slide))


def restyle(pptx_path, deal, builder, layout: str | Path | None = None) -> dict:
    """기존 엔진 결과(pptx_path)를 새 디자인으로 바꿔 같은 자리에 저장한다. trace 도 다시 쓴다.
    반환: {"ok", "reason", "slides", "methods", "issues"}. 실패하면 원래 파일을 그대로 둔다."""
    pptx_path = Path(pptx_path)
    lp = Path(layout or layout_path())
    try:
        lprs = Presentation(str(lp))
        L = _layout_index(lprs)
        missing = [n for n in (COVER, DISCLAIMER, TOC, CONTACT, POINTS, MAP, CHART, TABLE, TWO, GATE) if n not in L]
        if missing:
            raise ValueError(f"레이아웃 장 없음: {missing}")
    except Exception as e:  # 파일 없음·깨짐
        return {"ok": False, "reason": f"레이아웃 파일을 못 읽어 예전 디자인으로 만들었습니다({type(e).__name__}: {e})"}
    trace_path = pptx_path.with_suffix(".trace.json")
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    src = Presentation(str(pptx_path))
    comp = Composer(lprs, builder, deal)
    originals = list(lprs.slides)
    ltoks = tf.layout_tokens(lprs)
    lay_nums = {no: _layout_numbers(sl) for no, sl in L.items()}
    pages = []   # (builder page no, new slide, geom, layout no)
    for i, sl in enumerate(src.slides, 1):
        tr = trace["slides"].get(str(i)) or {}
        spec = comp.specs.get(tr.get("id")) or {"type": tr.get("type")}
        h = harvest(sl)
        made = comp.compose(spec, h)
        # 기존 장의 값이 새 장 어디에도 없으면 각주에 붙인다(빠뜨림 방지)
        got = "\n".join(_page_text(s) for s, _g, _n in made)
        chrome = "\n".join(h["chrome"])
        miss = []
        for v in tr.get("values", []):
            txt = v.get("text") or ""
            if v.get("spec") == "image" or not txt or txt == BLANK or txt in got:
                continue
            if txt in chrome:
                continue
            if txt not in miss:
                miss.append(txt)
        if miss:
            s0 = made[0][0]
            note = tf._resolve(s0, "note")
            extra = "  ·  ".join(miss)
            if note is None:
                box = s0.shapes.add_textbox(int(104 * 9144 * comp.k / 1.9027559), int(1278 * 9144),
                                            int(2327 * 9144), int(38 * 9144))
                box.text_frame.text = extra
                if made[0][2] in (COVER, DISCLAIMER, TOC, CONTACT):   # 진한 배경 장: 밝은 글색(기본 글색이면 안 보임)
                    from pptx.util import Pt
                    for r in box.text_frame.paragraphs[0].runs:
                        r.font.size = Pt(9)
                        sf = tf.etree.SubElement(r._r.get_or_add_rPr(), tf._a("solidFill"))
                        tf.etree.SubElement(sf, tf._a("schemeClr"), val="bg2")
            else:
                tf.set_text(note.text_frame, [p for p in _paras(note)] + [extra])
            comp.report.append({"where": f"{i}쪽", "kind": "값을 각주로 옮김", "values": miss})
        for s, _g, _no in made:
            fit_note(s)
            if id(s) not in comp.copied:
                fit_text(s)
                fit_shrink(s)
            fit_labels(s)
        lead = None
        for s, g, no in made:
            lead = comp._extra_lead.pop(id(s), None) or lead
            pages.append((i, s, g, no))
    for s in originals:
        tf.delete_slide(lprs, s)
    # 넘치는 표 나누기
    final, geoms = [], {}
    for (i, s, g, no) in pages:
        final.append((i, s, no))
        geoms[len(final)] = g
        if id(s) in comp.copied:
            continue
        conts = tf.fit_and_split(lprs, s, g, comp.report, len(final))
        for c in conts:
            final.append((i, c, no))
            geoms[len(final)] = g
    # 나뉜 장은 맨 뒤에 붙었으므로 순서를 다시 맞춘다
    lst = lprs.slides._sldIdLst
    ids = {lprs.part.related_part(x.rId): x for x in lst}
    for x in list(lst):
        lst.remove(x)
    for (_i, s, _no) in final:
        lst.append(ids[s.part])
    name = _seg(builder.tmpl("{deal.name}"))
    dv = {"프로젝트명": name, "회사명": builder.b.ko_corp or ""}
    tf.scrub_brand(lprs, keep_slide_pictures=True)     # 위치도·사진은 남김(레이아웃 파일 자체엔 그림 없음)
    tf.clean_package(lprs, f"{name} 투자제안서".strip())
    pal = deal.meta.get("palette")
    if pal:                                            # 색 지정: 테마 색 세트를 주 색상·강조 색상으로
        from . import palette as pal_mod
        pr = pal_mod.apply(lprs, pal)
        deal.meta["palette_result"] = {"primary": pr["scheme"]["accent1"], "accent": pr["scheme"]["accent2"],
                                       "notes": pr["notes"], "backgrounds": pr["backgrounds"],
                                       "left": sorted(pr["left"])}
    from . import palette as _pal
    deal.meta["contrast_fixed"] = _pal.fix_contrast(lprs)   # 연한 상자 위 흰 글자처럼 안 읽히는 글자색 고침
    corp = builder.b.ko_corp or ""
    dv_foot = dict(dv, 프로젝트명=(f"{corp}  ·  {name}" if corp else name))   # 바닥글: [회사명  ·  ]프로젝트명 투자제안서
    for m in lprs.slide_masters:
        tf.replace_tokens(m.shapes, dv_foot)
        for l_ in m.slide_layouts:
            tf.replace_tokens(l_.shapes, dv_foot)
    for p, (_i, s, _no) in enumerate(final, 1):
        tf.replace_tokens(s.shapes, dv)
        tf.blank_leftovers(s, comp.report, f"{p}쪽", only=ltoks)
        _set_page_numbers(s, p)
    for m in lprs.slide_masters:
        for l_ in m.slide_layouts:
            for sh, _c, tfr in tf._iter_text_frames(l_.shapes):
                for para in tfr.paragraphs:
                    for r in para.runs:
                        if tf.TOKEN.search(r.text):
                            r.text = tf.TOKEN.sub(lambda m_: m_.group(0) if m_.group(0) == BLANK else "", r.text).strip(" ·")
    lprs.part.rename_slide_parts([x.rId for x in lprs.slides._sldIdLst])
    tmp = pptx_path.with_suffix(".restyle.pptx")
    lprs.save(str(tmp))
    # trace 다시 쓰기
    chk = Presentation(str(tmp))
    texts = [_page_text(s) for s in chk.slides]
    has_pic = [any(sh.shape_type == MSO_SHAPE_TYPE.PICTURE for sh in s.shapes) for s in chk.slides]
    groups: dict[int, list[int]] = {}
    for p, (i, _s, no) in enumerate(final, 1):
        groups.setdefault(i, []).append(p)
    new_tr = {}
    for p, (i, _s, no) in enumerate(final, 1):
        old = trace["slides"].get(str(i)) or {}
        new_tr[p] = {"id": old.get("id"), "type": old.get("type"), "values": [],
                     "static": list(old.get("static", [])) + lay_nums.get(no, []) + numbers_in(" (계속)"),
                     "from": i}
    for i, ps in groups.items():
        old = trace["slides"].get(str(i)) or {}
        for v in old.get("values", []):
            txt = v.get("text") or ""
            if v.get("spec") == "image":
                p = next((q for q in ps if has_pic[q - 1]), ps[0])
            elif not txt or txt == BLANK:
                p = ps[0]
            else:
                hit = [q for q in ps if txt in texts[q - 1]]
                for q in hit[1:]:              # 나뉜 장에 또 나오는 값: 대조 개수는 한 번, 그 장에선 설명된 숫자로
                    new_tr[q]["static"].extend(numbers_in(txt))
                p = hit[0] if hit else ps[0]
            new_tr[p]["values"].append(v)
    trace["slides"] = new_tr
    trace["design"] = {"layout": lp.name, "methods": dict(comp.method)}
    tmp.replace(pptx_path)
    trace_path.write_text(json.dumps(trace, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "reason": "", "slides": len(final), "methods": dict(comp.method), "issues": comp.report,
            "geom": geoms, "layout": str(lp)}


def apply(pptx_path, deal, outline, theme=None, check_summary=None, lang=None, layout=None) -> dict:
    """run() 에서 부르는 입구. 기존 엔진 결과를 새 디자인으로 바꾼다(실패하면 그대로 둠)."""
    from .pptx_builder import Builder
    from .themes import get_theme
    th = theme if theme is not None and not isinstance(theme, str) else get_theme(theme)
    pptx_path = Path(pptx_path)
    backup = pptx_path.with_suffix(".classic.pptx")
    tr = pptx_path.with_suffix(".trace.json")
    tr_backup = pptx_path.with_suffix(".classic.trace.json")
    import shutil
    shutil.copyfile(pptx_path, backup)
    shutil.copyfile(tr, tr_backup)
    try:
        b = Builder(deal, outline, theme=th, check_summary=check_summary, lang=lang)
        res = restyle(pptx_path, deal, b, layout)
    except Exception as e:  # 새 디자인 변환 중 오류 → 예전 디자인 유지
        res = {"ok": False, "reason": f"새 디자인 변환 중 오류로 예전 디자인으로 만들었습니다({type(e).__name__}: {e})"}
    if not res.get("ok"):
        shutil.copyfile(backup, pptx_path)
        shutil.copyfile(tr_backup, tr)
    res["classic"] = backup
    res["classic_trace"] = tr_backup
    return res


def revert(res: dict, pptx_path) -> None:
    """새 디자인이 숫자 대조를 통과하지 못하면 예전 디자인으로 되돌린다."""
    import shutil
    pptx_path = Path(pptx_path)
    shutil.copyfile(res["classic"], pptx_path)
    shutil.copyfile(res["classic_trace"], pptx_path.with_suffix(".trace.json"))


def cleanup(res: dict) -> None:
    for k in ("classic", "classic_trace"):
        p = res.get(k)
        if p and Path(p).exists():
            Path(p).unlink()


def layout_check(pptx_path, res: dict, deal_name: str = "") -> dict:
    """새 디자인 결과의 글자 넘침·도형 겹침·회사명 검사(tpl_check). 지도·사진 그림은 정상이므로 회사명 검사에서 뺀다."""
    from . import tpl_check
    fills = [x for x in res.get("issues") or [] if re.match(r"\d+쪽", str(x.get("where", "")))
             and x.get("kind") != "값을 각주로 옮김"]
    try:
        toks = tf.layout_tokens(Presentation(str(res.get("layout") or layout_path())))
    except Exception:
        toks = None
    rep = tpl_check.check(pptx_path, fills, res.get("geom"), title=f"{deal_name} 투자제안서".strip(), tokens=toks)
    rep["brand_hits"] = [b for b in rep["brand_hits"] if not b.startswith(("그림:", "그림 파일:"))]
    prs = Presentation(str(pptx_path))
    for i, s in enumerate(prs.slides, 1):
        rep["issues"].extend(tpl_check.check_contrast(s, i))
    classic = res.get("classic")
    if classic and Path(classic).exists():
        for t in tpl_check.lost_labels(classic, pptx_path)[:12]:
            rep["issues"].append({"slide": 0, "shape": t, "kind": "표 이름 글자 빠짐(예전 디자인 대비)"})
    probs = [x for x in rep["issues"] if x["kind"] != "빈칸"]
    rep["problems"] = probs
    return rep
