"""템플릿 채움 점검: 장별로 빈 자리·글자 넘침·도형 겹침을 찾는다.

- 자리표시 남음: 템플릿 안내 글([내용을 한 줄로 입력] 같은 [..])이 그대로 남은 도형
- 빈칸: "[ ]"(출처 없는 값) 개수
- 글자 넘침: 글상자·표 칸의 글이 도형 높이(또는 줄바꿈 없는 글상자의 폭)를 넘을 것으로 추정되는 도형
- 표 넘침: 행이 늘어 표가 슬라이드 본문 아래 경계(레이아웃 하단 띠의 윗선)를 넘는 표
- 도형 겹침: 글·표가 늘어난 크기로 다른 글·표·차트와 새로 겹치는 쌍(템플릿 배치 그대로의 겹침은 의도로 본다)

글 폭은 글꼴 크기로 추정한다(한글·전각 1.0em, 영문·숫자 0.55em, 공백 0.3em, 줄 간격 1.27, 공백에서 단어 단위로 줄바꿈).
실제 렌더와 조금 다를 수 있어 경계에 걸린 경우는 '주의'로 적는다.
"""
from __future__ import annotations

import math
import re
import unicodedata
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn

TOKEN = re.compile(r"\[[^\[\]]*\]")
BLANK = "[ ]"
EMU_PT = 12700
DEFAULT_PT = 10.0


def _char_em(ch: str) -> float:
    if ch.isspace():
        return 0.3
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 1.0
    return 0.55


def _para_pt(p, fallback):
    for r in p.runs:
        if r.font.size:
            return r.font.size.pt
    end = p._p.find(qn("a:endParaRPr"))
    if end is not None and end.get("sz"):
        return int(end.get("sz")) / 100
    return fallback


def _insets(tf):
    bp = tf._txBody.find(qn("a:bodyPr"))
    g = lambda k, d: int(bp.get(k)) if bp is not None and bp.get(k) is not None else d
    return g("lIns", 91440), g("rIns", 91440), g("tIns", 45720), g("bIns", 45720)


def _wrap_none(tf):
    bp = tf._txBody.find(qn("a:bodyPr"))
    return bp is not None and bp.get("wrap") == "none"


def _autofit(tf):
    bp = tf._txBody.find(qn("a:bodyPr"))
    return bp is not None and (bp.find(qn("a:normAutofit")) is not None)


LINE_H = 1.27   # 줄 높이 ÷ 글자 크기 — LibreOffice 그림에서 잰 값(17pt 글자 줄 간격 21.6pt)


def _wrap_lines(text: str, em: float, avail: float) -> int:
    """단어 단위 줄바꿈(파워포인트·LibreOffice처럼 공백에서 끊음). 한 단어가 줄보다 길면 글자로 끊는다."""
    if not text:
        return 1
    lines, cur = 1, 0.0
    sp = _char_em(" ") * em
    for word in text.split(" "):
        ww = sum(_char_em(c) for c in word) * em
        add = ww if cur == 0 else sp + ww
        if cur and cur + add > avail:
            lines += 1
            cur, add = 0.0, ww
        if add > avail:                       # 줄보다 긴 단어
            for c in word:
                cw = _char_em(c) * em
                if cur and cur + cw > avail:
                    lines += 1
                    cur = 0.0
                cur += cw
            continue
        cur += add
    return lines


def text_need(tf, width_emu, fallback_pt=DEFAULT_PT, insets=None):
    """(필요 높이 EMU, 가장 긴 줄 폭 EMU)"""
    l, r, t, b = insets or _insets(tf)
    avail = max(width_emu - l - r, 1)
    h = t + b
    longest = 0
    for p in tf.paragraphs:
        pt = _para_pt(p, fallback_pt)
        em = pt * EMU_PT
        text = "".join(x.text for x in p.runs)
        longest = max(longest, sum(_char_em(c) for c in text) * em)
        lines = sum(_wrap_lines(part, em, avail) for part in text.split("\v")) if text else 1
        h += lines * em * LINE_H
    return int(h), int(longest + l + r)


WORD = re.compile(r"[+\-−]?[0-9A-Za-z][0-9A-Za-z.,%+\-−×~/:]{2,}")   # 줄바꿈 없이 붙어 나와야 하는 숫자·영문 덩어리


def split_words(tf, width_emu, fallback_pt=DEFAULT_PT, insets=None) -> list[str]:
    """칸 폭보다 긴 숫자·영문 덩어리(200,081 → '200,0' / '81'로 갈라짐)."""
    l, r, _, _ = insets or _insets(tf)
    avail = max(width_emu - l - r, 1)
    out = []
    for p in tf.paragraphs:
        em = _para_pt(p, fallback_pt) * EMU_PT
        for w in WORD.findall("".join(x.text for x in p.runs)):
            if sum(max(_char_em(c), 0.62) for c in w) * em > avail:    # 숫자 폭은 0.55em보다 넓게 잡는다
                out.append(w)
    return out


def _content_bottom(slide, slide_h):
    """레이아웃 하단 띠(슬라이드 아래 20% 안의 레이아웃 도형) 윗선. 없으면 슬라이드 높이."""
    tops = [sh.top for sh in slide.slide_layout.shapes
            if sh.top is not None and sh.top > slide_h * 0.8 and not sh.is_placeholder]
    return min(tops) if tops else slide_h


def _table_fallback_pt(tbl):
    for r in tbl.rows:
        for c in r.cells:
            for p in c.text_frame.paragraphs:
                for run in p.runs:
                    if run.font.size:
                        return run.font.size.pt
    return DEFAULT_PT


_C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"


def check_charts(slide, no):
    """차트: 음수 막대인데 항목 글자가 0선 옆(막대 안에 묻힘), 차트 안 글상자가 세로축 눈금 자리와 겹침."""
    items = []
    for gf in slide.shapes:
        if not (getattr(gf, "has_chart", False) and gf.has_chart):
            continue
        cs = gf.chart._chartSpace
        neg = any(float(v.text) < 0 for v in cs.iter(_C + "v") if _num(v.text))
        if neg:
            for ax in list(cs.iter(_C + "catAx")) + list(cs.iter(_C + "dateAx")):
                if ax.find(_C + "delete") is not None and ax.find(_C + "delete").get("val") in ("1", "true"):
                    continue
                t = ax.find(_C + "tickLblPos")
                if t is None or t.get("val") != "low":
                    items.append({"slide": no, "shape": gf.name, "kind": "차트 항목 글자 막대에 묻힘(음수)"})
                    break
        pa = cs.find(f".//{_C}plotArea")
        manual = pa is not None and pa.find(f"{_C}layout/{_C}manualLayout") is not None
        if manual:
            continue
        for sh in slide.shapes:
            if sh is gf or sh.width is None or not sh.has_text_frame or not sh.text_frame.text.strip():
                continue
            if (sh.left >= gf.left - 50000 and sh.left < gf.left + gf.width * 0.15
                    and sh.top >= gf.top - 50000 and sh.top < gf.top + gf.height * 0.3
                    and sh.left + sh.width <= gf.left + gf.width + 50000):
                items.append({"slide": no, "shape": f"{sh.name} ↔ {gf.name}", "kind": "차트 안 글·세로축 눈금 겹침"})
                break
    return items


def _num(t):
    try:
        float(t)
        return True
    except (TypeError, ValueError):
        return False


def _box(sh, h=None):
    return (sh.left, sh.top, sh.left + sh.width, sh.top + (h if h is not None else sh.height))


def _overlap(a, b, tol):
    return min(a[2], b[2]) - max(a[0], b[0]) > tol and min(a[3], b[3]) - max(a[1], b[1]) > tol


def _contains(a, b):
    return a[0] <= b[0] and a[1] <= b[1] and a[2] >= b[2] and a[3] >= b[3]


def check_slide(slide, slide_w, slide_h, no, tgeom=None, tokens=None):
    items = []
    bottom = _content_bottom(slide, slide_h)
    leftovers, blanks = [], 0
    grown = {}  # shape_id -> 늘어난 높이
    for sh in slide.shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            continue
        name = sh.name
        if getattr(sh, "has_table", False) and sh.has_table:
            tbl = sh.table
            fb = _table_fallback_pt(tbl)
            total = 0
            for ri, row in enumerate(tbl.rows):
                need_row = row.height
                for ci, c in enumerate(row.cells):
                    if c.is_spanned:
                        continue
                    txt = c.text
                    for tk in TOKEN.findall(txt):
                        if tk == BLANK:
                            blanks += 1
                        elif tokens is None or tk in tokens:
                            leftovers.append(f"{name}[{ri+1},{ci+1}]")
                    w = sum(tbl.columns[k].width for k in range(ci, min(ci + max(c.span_width, 1), len(tbl.columns))))
                    ins = (c.margin_left, c.margin_right, c.margin_top, c.margin_bottom)
                    need, longest = text_need(c.text_frame, w, fb, ins)
                    if split_words(c.text_frame, w, fb, ins):
                        items.append({"slide": no, "shape": f"{name}[{ri+1},{ci+1}]", "kind": "칸 숫자 갈라짐"})
                    rows_span = max(c.span_height, 1)
                    if rows_span == 1:
                        need_row = max(need_row, need)
                    if need > sum(tbl.rows[k].height for k in range(ri, min(ri + rows_span, len(tbl.rows)))) * 1.15:
                        items.append({"slide": no, "shape": f"{name}[{ri+1},{ci+1}]", "kind": "칸 글자 넘침(행 늘어남)"})
                total += need_row
            if total > sh.height * 1.02:
                grown[sh.shape_id] = total
            if sh.top + total > bottom:
                items.append({"slide": no, "shape": name, "kind": "표 넘침(본문 아래 경계 넘음)",
                              "detail": f"{(sh.top + total - bottom) / slide_h * 100:.1f}% 초과"})
            continue
        if not sh.has_text_frame:
            continue
        tf = sh.text_frame
        txt = tf.text
        for tk in TOKEN.findall(txt):
            if tk == BLANK:
                blanks += 1
            elif tokens is None or tk in tokens:
                leftovers.append(name)
        if not txt.strip():
            continue
        need, longest = text_need(tf, sh.width)
        if _wrap_none(tf):
            if longest > sh.width * 1.05:
                items.append({"slide": no, "shape": name, "kind": "글자 넘침(폭)"})
        elif need > sh.height * 1.10:
            kind = "글자 넘침(자동 줄임 설정)" if _autofit(tf) else "글자 넘침"
            items.append({"slide": no, "shape": name, "kind": kind,
                          "detail": f"필요 {need / sh.height:.1f}배"})
            grown[sh.shape_id] = need
        if sh.top + max(sh.height, need if need > sh.height * 1.10 else 0) > bottom and sh.top < bottom:
            if need > bottom - sh.top and not sh.is_placeholder:
                items.append({"slide": no, "shape": name, "kind": "글 본문 아래 경계 넘음"})
    if leftovers:
        items.append({"slide": no, "shape": ", ".join(sorted(set(leftovers))[:12]), "kind": "자리표시 남음"})
    items.extend(check_charts(slide, no))
    # 겹침: 값 때문에 새로 생긴 겹침만 본다.
    # tgeom(템플릿 원래 위치)이 있으면 템플릿에서 안 겹쳤던 쌍, 없으면 지금 배치에서 안 겹쳤던 쌍이 대상.
    shapes = [s for s in slide.shapes if s.shape_type != MSO_SHAPE_TYPE.GROUP and s.width is not None and
              ((getattr(s, "has_table", False) and s.has_table) or (getattr(s, "has_chart", False) and s.has_chart)
               or (s.has_text_frame and s.text_frame.text.strip()))]
    tol = int(slide_h * 0.003)
    seen = set()
    for a in shapes:
        ga = _box(a, max(a.height, grown.get(a.shape_id, 0)))
        base_a = (tgeom or {}).get(a.shape_id) if tgeom else _box(a)
        if base_a is None:
            continue
        for b in shapes:
            if b is a or (b.shape_id, a.shape_id) in seen:
                continue
            gb = _box(b, max(b.height, grown.get(b.shape_id, 0)))
            base_b = (tgeom or {}).get(b.shape_id) if tgeom else _box(b)
            if base_b is None:
                continue
            if _overlap(base_a, base_b, tol) or _contains(base_a, base_b) or _contains(base_b, base_a):
                continue  # 원래부터 겹친 배치(라벨+상자 등)는 의도
            if (a.shape_id not in grown and b.shape_id not in grown and
                    (_contains(_box(a), _box(b)) or _contains(_box(b), _box(a)))):
                continue  # 한쪽이 다른 쪽 안에 통째로 든 배치(도넛 가운데 합계 등)는 의도
            if _overlap(ga, gb, tol):
                seen.add((a.shape_id, b.shape_id))
                items.append({"slide": no, "shape": f"{a.name} ↔ {b.name}", "kind": "도형 겹침(늘어난 글·표)"})
    return items, blanks


LEFTOVER_PARTS = re.compile(r"^(ppt/changesInfos/|ppt/revisionInfo\.xml|customXml/|docProps/custom\.xml|"
                            r"ppt/comments/|ppt/commentAuthors\.xml|ppt/authors\.xml)")


def _squash(t: str) -> str:
    return re.sub(r"\s+", "", t)


def meta_hits(pptx_path, forbid: list[str] | None = None, title: str | None = None) -> list[str]:
    """복제 결과물에 원본 덱 정보가 남았는지: 문서 속성·장 제목 목록·편집 기록·원본 딜 이름(공백 무시)."""
    import zipfile
    hits = []
    words = [w for w in (forbid or []) if w and len(_squash(w)) >= 3]
    with zipfile.ZipFile(str(pptx_path)) as z:
        names = z.namelist()
        for n in names:
            if LEFTOVER_PARTS.match(n):
                hits.append(f"남은 파트:{n}")
        if "docProps/app.xml" in names:
            a = z.read("docProps/app.xml").decode("utf-8", "ignore")
            if "<TitlesOfParts" in a or "<HeadingPairs" in a:
                hits.append("문서 속성:장 제목 목록")
        if "docProps/core.xml" in names:
            c = z.read("docProps/core.xml").decode("utf-8", "ignore")
            for tag in ("dc:creator", "cp:lastModifiedBy", "dc:subject", "cp:keywords", "dc:description"):
                m = re.search(rf"<{tag}>([^<]+)</{tag}>", c)
                if m and m.group(1).strip():
                    hits.append(f"문서 속성:{tag.split(':')[1]}")
            m = re.search(r"<dc:title>([^<]*)</dc:title>", c)
            if title is not None and m and m.group(1).strip() != title.strip():
                hits.append("문서 속성:title")
        for n in names:
            if not n.endswith((".xml", ".rels")):
                continue
            txt = _squash(z.read(n).decode("utf-8", "ignore"))
            for w in words:
                if _squash(w) in txt:
                    hits.append(f"원본 딜 이름:{n}")
                    break
    return hits


def check(pptx_path: str | Path, fill_issues: list | None = None, geom: dict | None = None,
          forbid: list[str] | None = None, title: str | None = None, tokens: set | None = None) -> dict:
    """tokens: 레이아웃 안내 토큰 모음. 주면 그 토큰만 '자리표시 남음'으로 본다(값 속 [사용] 같은 글은 제외)."""
    prs = Presentation(str(pptx_path))
    out, blanks = [], {}
    for i, s in enumerate(prs.slides, 1):
        it, nb = check_slide(s, prs.slide_width, prs.slide_height, i, (geom or {}).get(i) or (geom or {}).get(str(i)),
                             tokens)
        out.extend(it)
        blanks[i] = nb
    for x in fill_issues or []:
        if x.get("kind", "").startswith("자리 없음") or x.get("kind") in ("탭 없음", "글 자리 아님", "표 행 없음"):
            out.append({"slide": int(re.match(r"(\d+)", x["where"]).group(1)), "shape": x.get("shape", ""),
                        "kind": x["kind"]})
    brand = []
    rx = re.compile(r"태성|taesung", re.I)
    for part in list(prs.slide_masters) + [l for m in prs.slide_masters for l in m.slide_layouts] + list(prs.slides):
        for sh in part.shapes:
            t = sh.text_frame.text if sh.has_text_frame else ""
            if getattr(sh, "has_table", False) and sh.has_table:
                t = " ".join(c.text for r in sh.table.rows for c in r.cells)
            if rx.search(t) or rx.search(sh.name or ""):
                brand.append(sh.name)
            if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
                brand.append(f"그림:{sh.name}")
    for s in prs.slides:
        if s.has_notes_slide and rx.search(s.notes_slide.notes_text_frame.text if s.notes_slide.notes_text_frame else ""):
            brand.append("노트")
    # 파일 속 전체(테마·속성·관계 포함)에서 회사명 글자와 남은 그림 파일
    import zipfile
    with zipfile.ZipFile(str(pptx_path)) as z:
        for name in z.namelist():
            if name.startswith("ppt/media/") and name.rsplit(".", 1)[-1].lower() in ("png", "jpg", "jpeg", "gif", "emf", "wmf", "svg"):
                brand.append(f"그림 파일:{name}")
            elif name.endswith((".xml", ".rels")) and rx.search(z.read(name).decode("utf-8", "ignore")):
                brand.append(f"파일 속 글자:{name}")
    meta = meta_hits(pptx_path, forbid, title)
    ok = not any(x["kind"] != "빈칸" for x in out) and not brand and not meta
    return {"ok": ok, "issues": out, "blanks": blanks, "brand_hits": brand, "meta_hits": meta}


def summary(rep: dict) -> list[str]:
    lines = []
    by = {}
    for x in rep["issues"]:
        by.setdefault(x["slide"], []).append(x)
    for no in sorted(set(list(by) + list(rep["blanks"]))):
        xs = by.get(no, [])
        nb = rep["blanks"].get(no, 0)
        head = f"{no}쪽: " + ("문제 없음" if not xs else f"{len(xs)}건")
        if nb:
            head += f", 빈칸 {nb}개"
        lines.append(head)
        for x in xs:
            lines.append(f"  - {x['kind']}: {x['shape']}" + (f" ({x['detail']})" if x.get("detail") else ""))
    if rep["brand_hits"]:
        lines.append("회사명·로고 남음: " + ", ".join(rep["brand_hits"]))
    if rep.get("meta_hits"):
        lines.append("원본 정보 남음: " + ", ".join(rep["meta_hits"]))
    return lines


# ------------------------------------------------------------------ 글자색 대비 · 원문 글자 빠짐

_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_SCHEME_MAP = {"tx1": "dk1", "bg1": "lt1", "tx2": "dk2", "bg2": "lt2"}


def _theme_colors(slide) -> dict:
    """슬라이드 마스터 테마의 색 이름 → 'RRGGBB'."""
    from lxml import etree
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    master = slide.slide_layout.slide_master
    try:
        part = master.part.part_related_by(RT.THEME)
        root = etree.fromstring(part.blob)
    except Exception:
        return {}
    out = {}
    cs = root.find(f".//{_A}clrScheme")
    if cs is None:
        return out
    for el in cs:
        name = el.tag.split("}")[1]
        c = el[0] if len(el) else None
        if c is None:
            continue
        v = c.get("val") if c.tag.endswith("srgbClr") else c.get("lastClr")
        if v:
            out[name] = v.upper()
    return out


def _rgb(hexv):
    return tuple(int(hexv[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _apply_mods(rgb, el):
    import colorsys
    h, l, s = colorsys.rgb_to_hls(*rgb)
    for m in el:
        tag = m.tag.split("}")[1]
        v = int(m.get("val", "100000")) / 100000
        if tag == "lumMod":
            l *= v
        elif tag == "lumOff":
            l += v
        elif tag == "tint":
            l = l + (1 - l) * (1 - v)
        elif tag == "shade":
            l *= v
    return colorsys.hls_to_rgb(h, max(0, min(1, l)), s)


def _color_of(fill_el, theme):
    """a:solidFill → (r,g,b) 0~1. 알 수 없으면 None."""
    if fill_el is None or not len(fill_el):
        return None
    c = fill_el[0]
    tag = c.tag.split("}")[1]
    if tag == "srgbClr":
        base = c.get("val")
    elif tag == "schemeClr":
        nm = c.get("val")
        base = theme.get(_SCHEME_MAP.get(nm, nm))
    else:
        return None
    if not base:
        return None
    return _apply_mods(_rgb(base), c)


def _lum(rgb):
    f = lambda x: x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    r, g, b = (f(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _run_colors(txBody, theme):
    out = []
    for r in txBody.iter(f"{_A}r"):
        t = r.find(f"{_A}t")
        if t is None or not (t.text or "").strip():
            continue
        pr = r.find(f"{_A}rPr")
        sf = pr.find(f"{_A}solidFill") if pr is not None else None
        c = _color_of(sf, theme) if sf is not None else _color_of_name("tx1", theme)
        if c is not None:
            out.append((c, t.text.strip()))
    return out


def _color_of_name(name, theme):
    v = theme.get(_SCHEME_MAP.get(name, name))
    return _rgb(v) if v else None


def _bg_of(cSld_parent, theme):
    """슬라이드·레이아웃·마스터의 p:bg 단색 → rgb. 그림·그라데이션·없음이면 None, 'img' 면 판단 안 함."""
    bg = cSld_parent.find(f".//{qn('p:bg')}")
    if bg is None:
        return None
    pr = bg.find(qn("p:bgPr"))
    if pr is not None:
        sf = pr.find(f"{_A}solidFill")
        return _color_of(sf, theme) if sf is not None else "img"
    ref = bg.find(qn("p:bgRef"))
    if ref is not None and len(ref):
        return _color_of(ref, theme) or "img"
    return "img"


def _behind_color(slide, sh, theme):
    """글상자 가운데 점 뒤에 보이는 색: 슬라이드에서 그보다 앞에 그린 단색 도형(맨 위 것) → 레이아웃 도형 →
    슬라이드·레이아웃·마스터 바탕색(없으면 테마 밝은 색). 그림·차트·그룹·그라데이션이 뒤에 있으면 None(판단 안 함)."""
    cx = (sh.left or 0) + (sh.width or 0) / 2
    cy = (sh.top or 0) + (sh.height or 0) / 2

    def hit(o):
        return o.left is not None and o.width and o.left <= cx <= o.left + o.width and o.top <= cy <= o.top + o.height

    def scan(shapes, stop=None):
        found = None
        for o in shapes:
            if o is stop or (stop is not None and o._element is stop._element):
                break
            if not hit(o):
                continue
            st = o.shape_type
            if st in (MSO_SHAPE_TYPE.PICTURE, MSO_SHAPE_TYPE.GROUP) or getattr(o, "has_chart", False) and o.has_chart \
                    or getattr(o, "has_table", False) and o.has_table:
                found = "img"
                continue
            spp = o._element.find(qn("p:spPr"))
            if spp is None:
                continue
            if spp.find(f"{_A}gradFill") is not None or spp.find(f"{_A}blipFill") is not None:
                found = "img"
            elif spp.find(f"{_A}solidFill") is not None:
                found = _color_of(spp.find(f"{_A}solidFill"), theme) or "img"
        return found

    c = scan(slide.shapes, sh)
    if c is None:
        c = scan([o for o in slide.slide_layout.shapes if not o.is_placeholder])
    if c is None:
        for part in (slide, slide.slide_layout, slide.slide_layout.slide_master):
            c = _bg_of(part._element, theme)
            if c is not None:
                break
    if c is None:
        c = _color_of_name("lt1", theme)
    return None if c == "img" else c


def check_contrast(slide, no, min_ratio: float = 2.0) -> list:
    """칸·도형의 채움색과 글자색 대비가 낮은 곳(진한 바탕에 진한 글자 등)."""
    theme = _theme_colors(slide)
    if not theme:
        return []
    items = []
    for sh in slide.shapes:
        if getattr(sh, "has_table", False) and sh.has_table:
            for ri, row in enumerate(sh.table.rows):
                for ci, cell in enumerate(row.cells):
                    tc = cell._tc
                    pr = tc.find(f"{_A}tcPr")
                    bg = _color_of(pr.find(f"{_A}solidFill"), theme) if pr is not None else None
                    if bg is None:
                        continue
                    body = tc.find(f"{_A}txBody")
                    for col, txt in (_run_colors(body, theme) if body is not None else []):
                        if contrast(bg, col) < min_ratio:
                            items.append({"slide": no, "shape": f"{sh.name}[{ri+1},{ci+1}]",
                                          "kind": "글자색 대비 낮음", "detail": txt[:20]})
                            break
            continue
        if not sh.has_text_frame or not sh.text_frame.text.strip():
            continue
        sp = sh._element.find(qn("p:spPr"))
        bg = _color_of(sp.find(f"{_A}solidFill"), theme) if sp is not None else None
        if bg is None and (sp is None or (sp.find(f"{_A}gradFill") is None and sp.find(f"{_A}blipFill") is None)):
            bg = _behind_color(slide, sh, theme)     # 제 바탕이 없는 글상자: 뒤에 깔린 도형·슬라이드 바탕
        if bg is None:
            continue
        for col, txt in _run_colors(sh.text_frame._txBody, theme):
            if contrast(bg, col) < min_ratio:
                items.append({"slide": no, "shape": sh.name, "kind": "글자색 대비 낮음", "detail": txt[:20]})
                break
    return items


def _norm(t: str) -> str:
    return re.sub(r"\s+", "", t or "")


def table_labels(prs) -> list[str]:
    """표 머리 행·첫 열의 이름(한글이나 [ ]가 아닌 꺾쇠 글이 든 것)."""
    out = []
    for s in prs.slides:
        for sh in s.shapes:
            if not (getattr(sh, "has_table", False) and sh.has_table):
                continue
            tbl = sh.table
            cells = [c for c in tbl.rows[0].cells] + [r.cells[0] for r in list(tbl.rows)[1:]]
            for c in cells:
                t = (c.text or "").strip()
                if not t or len(t) > 40 or not re.search(r"[가-힣]", t):
                    continue
                if t not in out:
                    out.append(t)
    return out


def lost_labels(classic_path, new_path) -> list[str]:
    """예전 디자인 표에 있던 이름이 새 디자인 어디에도 없는 것(예: '[사용] 사업비'가 '[ ] 사업비'로 바뀜)."""
    old = Presentation(str(classic_path))
    new = Presentation(str(new_path))
    parts = []
    for s in new.slides:
        for sh in s.shapes:
            if getattr(sh, "has_table", False) and sh.has_table:
                parts.extend(c.text for r in sh.table.rows for c in r.cells)
            elif sh.has_text_frame:
                parts.append(sh.text_frame.text)
            elif sh.shape_type == MSO_SHAPE_TYPE.GROUP:
                for g in sh.shapes:
                    if g.has_text_frame:
                        parts.append(g.text_frame.text)
    got = _norm("\n".join(parts))
    return [t for t in table_labels(old) if _norm(t) not in got]
