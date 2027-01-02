"""고정 템플릿 장 복제 + 값 채우기.

템플릿 PPT(사람이 만든 장)를 그대로 복제하고 글·표·차트 값만 바꾼다.
위치·색·글꼴은 코드에 두지 않는다. 모두 템플릿 파일에서 온다.

값 자리를 찾는 규칙(사용자가 고친 템플릿도 코드 수정 없이 쓰기 위해):
- 도형 이름: plan 의 키가 도형 이름과 같으면 그 도형. 같은 이름이 여럿이면 "이름#2" 처럼
  문서 순서(슬라이드에 넣은 순서) 번호를 붙인다. 도형 이름 자체를 "subhead#2" 로 바꿔 두면 그 도형이 우선이다.
- "title": 슬라이드 제목 자리표시자(쪽 번호가 아닌 첫 자리표시자).
- "tabs" / "tab_active": 상단 탭 글자(이름 tab) 목록과 켜진 탭 번호(1부터). 켜짐 표시 도형
  (tabActive·tabUnderline)은 해당 탭 위치로 옮긴다(위치는 템플릿 탭에서 읽는다).
- [ ] 자리표시: 덱 값(deck_values)의 키가 "[키]" 글자와 같으면 슬라이드·레이아웃 어디서든 바꾼다
  (예: 레이아웃 하단의 "[프로젝트명]").

값 형태:
- 글: 문자열(줄바꿈은 단락) 또는 문자열 목록. 템플릿 단락에 [..] 토큰이 하나뿐이면 토큰만 바꾸고
  앞뒤 글자("※ ", "(단위 : ...)")는 남긴다.
- 표: 행 목록(헤더 포함) 또는 {"header": [행...], "rows": [행...], "total": 행}. None 칸은 "[ ]".
  행·열 수가 다르면 템플릿 행·열을 지우거나 복제하고, 열 너비는 원래 표 폭 안에서 비율로 맞춘다.
  본문 병합은 데이터 모양과 맞지 않으므로 풀고, 헤더 병합은 둔다.
- 차트: {"categories": [...], "series": [{"name": .., "values": [..]}], "number_format": ".."}.
  복제할 때 차트 파트와 내장 엑셀을 새로 만들어 원본과 데이터를 나누지 않는다.

채운 뒤 남은 템플릿 안내 글([내용을 한 줄로 입력] 같은 [..] 토큰)은 "[ ]"(출처 없음 빈칸)로 바꾸고,
어느 장 어느 도형에 남았는지 보고서에 적는다. 점검은 tpl_check 가 한다.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.oxml.ns import qn
from pptx.parts.chart import ChartPart
from pptx.parts.embeddedpackage import EmbeddedXlsxPart

BLANK = "[ ]"
TOKEN = re.compile(r"\[[^\[\]]*\]")
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

# 회사명·로고 제거: 회사명은 선택 입력(기본 빈칸)이라 템플릿에 박힌 이름을 지운다.
BRAND_PATTERNS = [
    re.compile(r"태성자산운용\s*(\(주\))?\s*[·∙•|]?\s*"),
    re.compile(r"Taesung\s+Asset\s+Management\s*[·∙•|]?\s*", re.I),
    re.compile(r"TAESUNG\s*[·∙•|]?\s*"),
]


# ------------------------------------------------------------------ 슬라이드 복제

def _next_partname(package, tmpl: str) -> PackURI:
    return package.next_partname(tmpl)


def _clone_chart_part(cp: ChartPart, package) -> ChartPart:
    """차트 파트와 내장 엑셀·스타일 파트를 새로 만든다(원본과 데이터 공유 없음)."""
    new_cp = ChartPart(_next_partname(package, ChartPart.partname_template), cp.content_type,
                       package, copy.deepcopy(cp._element))
    rid_map = {}
    for rid, rel in list(cp.rels.items()):
        if rel.is_external:
            rid_map[rid] = new_cp.rels.get_or_add_ext_rel(rel.reltype, rel.target_ref)
            continue
        tp = rel.target_part
        if rel.reltype == RT.PACKAGE:
            new_tp = EmbeddedXlsxPart.new(tp.blob, package)
        else:  # 차트 스타일·색 파트 등: 파일만 복사
            base = str(tp.partname).rsplit("/", 1)
            stem = re.sub(r"\d+\.xml$", "%d.xml", base[1])
            name = _next_partname(package, base[0] + "/" + stem) if "%d" in stem else \
                _next_partname(package, base[0] + "/" + base[1].replace(".xml", "_c%d.xml"))
            new_tp = Part(name, tp.content_type, package, tp.blob)
        rid_map[rid] = new_cp.relate_to(new_tp, rel.reltype)
    for el in new_cp._element.iter():
        for attr, v in list(el.attrib.items()):
            if attr.startswith("{%s}" % R_NS) and v in rid_map:
                el.set(attr, rid_map[v])
    return new_cp


def duplicate_slide(prs, src):
    """같은 프레젠테이션 안에서 장을 복제해 맨 뒤에 붙인다."""
    new = prs.slides.add_slide(src.slide_layout)
    tree = new.shapes._spTree
    for el in list(tree):
        if el.tag not in (qn("p:nvGrpSpPr"), qn("p:grpSpPr")):
            tree.remove(el)
    package = prs.part.package
    rid_map = {}
    for rid, rel in list(src.part.rels.items()):
        if rel.reltype in (RT.SLIDE_LAYOUT, RT.NOTES_SLIDE):
            continue
        if rel.is_external:
            rid_map[rid] = new.part.rels.get_or_add_ext_rel(rel.reltype, rel.target_ref)
        elif rel.reltype == RT.CHART:
            rid_map[rid] = new.part.relate_to(_clone_chart_part(rel.target_part, package), rel.reltype)
        else:
            rid_map[rid] = new.part.relate_to(rel.target_part, rel.reltype)
    for el in src.shapes._spTree:
        if el.tag in (qn("p:nvGrpSpPr"), qn("p:grpSpPr")):
            continue
        tree.append(copy.deepcopy(el))
    src_csld = src._element.find(qn("p:cSld"))
    bg = src_csld.find(qn("p:bg"))
    if bg is not None:
        new._element.find(qn("p:cSld")).insert(0, copy.deepcopy(bg))
    for el in new._element.iter():
        for attr, v in list(el.attrib.items()):
            if attr.startswith("{%s}" % R_NS) and v in rid_map:
                el.set(attr, rid_map[v])
    return new


def delete_slide(prs, slide):
    lst = prs.slides._sldIdLst
    for sld in list(lst):
        if prs.part.related_part(sld.rId) is slide.part:
            prs.part.drop_rel(sld.rId)
            lst.remove(sld)
            return


# ------------------------------------------------------------------ 글

def _runs_text(p):
    return "".join(r.text for r in p.runs)


def _set_para(p, text: str):
    """단락 글을 바꾼다. 토큰이 하나면 토큰만, 아니면 전체(첫 런 서식 유지)."""
    full = _runs_text(p)
    toks = TOKEN.findall(full)
    # 넣을 글이 이미 완결된 문장(긴 글·마침표로 끝남)이면 자리표시 앞뒤 문구까지 통째로 바꾼다
    # (예: 면책 '본 자료는 [프로젝트명]에 대한…' 자리에 면책 문장 전체가 오면 문장이 겹침)
    whole = len(text) > 40 or text.rstrip().endswith((".", "다"))
    if len(toks) == 1 and full.strip() != toks[0] and not whole:
        tok = toks[0]
        for r in p.runs:
            if tok in r.text:
                r.text = r.text.replace(tok, text, 1)
                return
        # 토큰이 여러 런에 걸침: 토큰 시작 런에 몰아 쓴다
        start = full.index(tok)
        pos = 0
        new_full = full.replace(tok, text, 1)
        runs = p.runs
        for i, r in enumerate(runs):
            if pos + len(r.text) > start:
                prefix = full[:pos]
                r.text = new_full[len(prefix):]
                for r2 in runs[i + 1:]:
                    r2._r.getparent().remove(r2._r)
                return
            pos += len(r.text)
    runs = p.runs
    if runs:
        runs[0].text = text
        for r in runs[1:]:
            r._r.getparent().remove(r._r)
    else:
        r = p.add_run()
        r.text = text
        end = p._p.find(qn("a:endParaRPr"))
        if end is not None:
            rpr = copy.deepcopy(end)
            rpr.tag = qn("a:rPr")
            old = r._r.find(qn("a:rPr"))
            if old is not None:
                r._r.remove(old)
            r._r.insert(0, rpr)


def set_text(tf, value):
    lines = value if isinstance(value, (list, tuple)) else str(BLANK if value is None else value).split("\n")
    lines = [BLANK if x is None else str(x) for x in lines] or [""]
    paras = list(tf.paragraphs)
    txBody = tf._txBody
    while len(paras) < len(lines):
        el = copy.deepcopy(paras[-1]._p)
        paras[-1]._p.addnext(el)
        paras = list(tf.paragraphs)
    for p, line in zip(paras, lines):
        _set_para(p, line)
    for p in paras[len(lines):]:
        txBody.remove(p._p)


# ------------------------------------------------------------------ 표

def _tc_grid(tbl):
    return [list(tr.findall(qn("a:tc"))) for tr in tbl._tbl.findall(qn("a:tr"))]


def _unmerge_from(tbl, start_row: int):
    """start_row 부터 병합을 푼다. 가려져 있던 칸은 병합 시작 칸의 서식(채움·테두리·글꼴)을 받는다."""
    trs = tbl._tbl.findall(qn("a:tr"))
    grid = [tr.findall(qn("a:tc")) for tr in trs]
    origin = {}
    for i, row in enumerate(grid):
        for j, tc in enumerate(row):
            rs, gs = int(tc.get("rowSpan", "1")), int(tc.get("gridSpan", "1"))
            if rs > 1 or gs > 1:
                for di in range(rs):
                    for dj in range(gs):
                        if di or dj:
                            origin[(i + di, j + dj)] = tc
    for i in range(start_row, len(grid)):
        for j, tc in enumerate(grid[i]):
            src = origin.get((i, j))
            if src is not None and (tc.get("hMerge") == "1" or tc.get("vMerge") == "1"):
                for child in ("a:txBody", "a:tcPr"):
                    old, new = tc.find(qn(child)), src.find(qn(child))
                    if new is not None:
                        if old is not None:
                            tc.replace(old, copy.deepcopy(new))
                        else:
                            tc.append(copy.deepcopy(new))
            for a in ("rowSpan", "gridSpan", "hMerge", "vMerge"):
                if a in tc.attrib:
                    del tc.attrib[a]
    # 헤더 병합이 본문까지 내려오면 잘라 준다
    trs = tbl._tbl.findall(qn("a:tr"))
    for i, tr in enumerate(trs[:start_row]):
        for tc in tr.findall(qn("a:tc")):
            rs = int(tc.get("rowSpan", "1"))
            if i + rs > start_row:
                if start_row - i > 1:
                    tc.set("rowSpan", str(start_row - i))
                else:
                    tc.attrib.pop("rowSpan", None)


def _delete_row(tbl, idx: int):
    trs = tbl._tbl.findall(qn("a:tr"))
    tr = trs[idx]
    # 이 행에서 시작하는 세로 병합은 다음 행으로 넘긴다
    for j, tc in enumerate(tr.findall(qn("a:tc"))):
        rs = int(tc.get("rowSpan", "1"))
        if rs > 1 and idx + 1 < len(trs):
            nxt = trs[idx + 1].findall(qn("a:tc"))[j]
            nxt.attrib.pop("vMerge", None)
            if rs - 1 > 1:
                nxt.set("rowSpan", str(rs - 1))
            body = tc.find(qn("a:txBody"))
            nb = nxt.find(qn("a:txBody"))
            if body is not None and nb is not None:
                nxt.replace(nb, copy.deepcopy(body))
        elif tc.get("vMerge") == "1":
            for k in range(idx - 1, -1, -1):
                up = trs[k].findall(qn("a:tc"))[j]
                if int(up.get("rowSpan", "1")) > 1:
                    n = int(up.get("rowSpan")) - 1
                    if n > 1:
                        up.set("rowSpan", str(n))
                    else:
                        up.attrib.pop("rowSpan", None)
                    break
    tbl._tbl.remove(tr)


def _clone_row(tbl, src_idx: int, before_idx: int | None):
    trs = tbl._tbl.findall(qn("a:tr"))
    el = copy.deepcopy(trs[src_idx])
    for tc in el.findall(qn("a:tc")):
        for a in ("rowSpan", "vMerge"):
            tc.attrib.pop(a, None)
    if before_idx is None or before_idx >= len(trs):
        trs[-1].addnext(el)
    else:
        trs[before_idx].addprevious(el)


def _delete_col(tbl, j: int):
    grid = tbl._tbl.find(qn("a:tblGrid"))
    cols = grid.findall(qn("a:gridCol"))
    for tr in tbl._tbl.findall(qn("a:tr")):
        tcs = tr.findall(qn("a:tc"))
        tc = tcs[j]
        gs = int(tc.get("gridSpan", "1"))
        if gs > 1 and j + 1 < len(tcs):
            nxt = tcs[j + 1]
            nxt.attrib.pop("hMerge", None)
            if gs - 1 > 1:
                nxt.set("gridSpan", str(gs - 1))
            body, nb = tc.find(qn("a:txBody")), nxt.find(qn("a:txBody"))
            if body is not None and nb is not None:
                nxt.replace(nb, copy.deepcopy(body))
        elif tc.get("hMerge") == "1":
            for k in range(j - 1, -1, -1):
                lf = tcs[k]
                if int(lf.get("gridSpan", "1")) > 1:
                    n = int(lf.get("gridSpan")) - 1
                    if n > 1:
                        lf.set("gridSpan", str(n))
                    else:
                        lf.attrib.pop("gridSpan", None)
                    break
        tr.remove(tc)
    grid.remove(cols[j])


def _clone_col(tbl, src_j: int):
    grid = tbl._tbl.find(qn("a:tblGrid"))
    cols = grid.findall(qn("a:gridCol"))
    cols[src_j].addnext(copy.deepcopy(cols[src_j]))
    for tr in tbl._tbl.findall(qn("a:tr")):
        tcs = tr.findall(qn("a:tc"))
        el = copy.deepcopy(tcs[src_j])
        for a in ("gridSpan", "hMerge"):
            el.attrib.pop(a, None)
        tcs[src_j].addnext(el)


def _fit_width(gf, tbl, total: int):
    cols = tbl._tbl.find(qn("a:tblGrid")).findall(qn("a:gridCol"))
    ws = [int(c.get("w")) for c in cols]
    s = sum(ws) or 1
    acc = 0
    for i, c in enumerate(cols):
        w = total - acc if i == len(cols) - 1 else round(ws[i] * total / s)
        c.set("w", str(w))
        acc += w
    gf.width = total


def _fit_height(gf, tbl):
    gf.height = sum(int(tr.get("h")) for tr in tbl._tbl.findall(qn("a:tr")))


def _cell_tf(tc_el, tbl):
    from pptx.table import _Cell
    return _Cell(tc_el, tbl)


def _header_rows(tbl) -> int:
    """병합이 내려오는 헤더 행 수(첫 행의 rowSpan 최댓값, 최소 1)."""
    tr0 = tbl._tbl.findall(qn("a:tr"))[0]
    return max([int(tc.get("rowSpan", "1")) for tc in tr0.findall(qn("a:tc"))] + [1])


def fill_table(gf, value, report: list, where: str):
    tbl = gf.table
    if isinstance(value, dict):
        header = value.get("header")
        rows = list(value.get("rows") or [])
        total = value.get("total")
    else:
        header, rows, total = None, list(value), None
    nh = _header_rows(tbl)
    if header is None:
        header, rows = rows[:nh], rows[nh:]
    elif header and not isinstance(header[0], (list, tuple)):
        header = [header]
    body_rows = rows + ([total] if total is not None else [])
    width0 = gf.width
    trs = tbl._tbl.findall(qn("a:tr"))
    n_tpl_body = len(trs) - nh
    _unmerge_from(tbl, nh)
    _normalize_body(tbl, nh, keep_last=total is not None)
    _plain_body_text(tbl, nh, keep_last=total is not None)

    # 행 수 맞추기(합계 행은 템플릿 마지막 행 서식을 쓴다)
    want = len(body_rows)
    if want == 0:
        want = 1
        body_rows = [[]]
    if n_tpl_body <= 0:
        report.append({"where": where, "kind": "표 행 없음"})
        return
    last_is_total = total is not None and n_tpl_body >= 2
    while len(tbl._tbl.findall(qn("a:tr"))) - nh > want:
        cur = len(tbl._tbl.findall(qn("a:tr")))
        # 합계 행을 쓸 때는 마지막 행을 남기고 그 앞을 지운다
        _delete_row(tbl, cur - 2 if last_is_total else cur - 1)
    while len(tbl._tbl.findall(qn("a:tr"))) - nh < want:
        cur = len(tbl._tbl.findall(qn("a:tr")))
        if last_is_total:
            _clone_row(tbl, cur - 2 if cur - 2 >= nh else nh, cur - 1)
        else:
            _clone_row(tbl, cur - 1, None)

    # 열 수 맞추기
    ncol_want = max([len(r) for r in (header or []) + body_rows if r] + [0])
    ncols = len(tbl._tbl.find(qn("a:tblGrid")).findall(qn("a:gridCol")))
    if ncol_want and ncol_want != ncols:
        while ncols > ncol_want:
            _delete_col(tbl, ncols - 1)
            ncols -= 1
        while ncols < ncol_want:
            _clone_col(tbl, ncols - 1)
            ncols += 1
        _fit_width(gf, tbl, width0)

    grid = _tc_grid(tbl)
    all_rows = list(header or []) + body_rows
    for i, row in enumerate(all_rows):
        if i >= len(grid):
            break
        for j, tc in enumerate(grid[i]):
            if tc.get("hMerge") == "1" or tc.get("vMerge") == "1":
                continue
            v = row[j] if j < len(row) else None
            if v is None and i < nh and j >= len(row):
                continue
            set_text(_cell_tf(tc, tbl).text_frame, v)
    _align_columns(tbl, len(header or []))
    _auto_widths(gf, tbl, len(header or []))
    marks = value.get("marks") if isinstance(value, dict) else None
    for ri in marks or []:
        i = len(header or []) + ri
        if nh <= i < len(grid):
            _emphasize_row(grid[i])
    _fit_height(gf, tbl)


_VALUE = re.compile(r"[+\-−▲▼△]?[\d,.]*\d[\d,.]*\s*[^\d\s]{0,4}(\s*/\s*[^\d\s]{1,3})?")
LONG_CELL = 24      # 이보다 긴 글이 든 열은 왼쪽 맞춤


def _align_columns(tbl, nh: int):
    """본문 열의 맞춤을 값에 맞춘다: 숫자 열은 가운데(레이아웃 14·18번과 같게), 긴 글 열은 왼쪽.
    전폭 표(17·19번)의 왼쪽 맞춤이 숫자 열에도 적용돼 머리글과 숫자가 어긋나던 문제를 막는다. 첫 열(항목)은 그대로."""
    grid = _tc_grid(tbl)[nh:]
    if not grid:
        return
    for j in range(1, len(grid[0])):
        tcs = [row[j] for row in grid if j < len(row) and row[j].get("hMerge") != "1" and row[j].get("vMerge") != "1"]
        texts = ["".join(t.text or "" for t in tc.iter(qn("a:t"))).strip() for tc in tcs]
        vals = [x for x in texts if x and x not in (BLANK, "-", "—")]
        if vals and max(len(x) for x in vals) > LONG_CELL:
            algn = "l"
        elif not vals or sum(bool(_VALUE.fullmatch(x)) for x in vals) * 2 > len(vals):
            algn = "ctr"
        else:
            continue
        for tc in tcs:
            for p in tc.iter(qn("a:p")):
                p.get_or_add_pPr().set("algn", algn)


def _auto_widths(gf, tbl, nh: int):
    """열 너비를 글 길이에 맞춰 다시 나눈다(긴 설명 열이 좁아 글이 여러 줄로 쪼개지던 문제).
    열마다 가장 긴 줄의 글자 수(4.5~28자로 자름)를 비중으로, 열 하나는 전체의 8% 이상."""
    grid = _tc_grid(tbl)
    cols = tbl._tbl.find(qn("a:tblGrid")).findall(qn("a:gridCol"))
    n = len(cols)
    if n < 2:
        return
    lens = [0.0] * n
    for i, row in enumerate(grid):
        for j, tc in enumerate(row[:n]):
            if tc.get("hMerge") == "1" or tc.get("vMerge") == "1" or int(tc.get("gridSpan", "1")) > 1:
                continue
            txt = "".join(t.text or "" for t in tc.iter(qn("a:t")))
            longest = max([len(x) for x in txt.split("\n")] + [0])
            if i < nh:                          # 긴 머리글은 두 줄로 접으면 되므로 본문 이름 열의 폭을 뺏지 않게 절반만 센다
                longest = max(min(longest, 10), longest / 2)
            lens[j] = max(lens[j], float(longest))
    w = [min(max(x, 4.5), 28.0) for x in lens]
    total = sum(int(c.get("w")) for c in cols)
    need = _word_min(tbl, grid, n, total)
    tot_w = sum(w)
    share = [x / tot_w for x in w]
    floor = 0.08
    low = [i for i, x in enumerate(share) if x < floor]
    if low and len(low) < n:
        rest = 1 - floor * len(low)
        hi = sum(share[i] for i in range(n) if i not in low)
        share = [floor if i in low else share[i] * rest / hi for i in range(n)]
    # 숫자·영문 덩어리가 칸 안에서 갈라지지 않게 열마다 최소 폭을 지키고, 모자라는 몫은 여유 있는 열에서 덜어 온다
    mins = [min(x / total, 0.6) for x in need]
    if sum(mins) < 0.98:
        for _ in range(4):
            short = [i for i in range(n) if share[i] < mins[i]]
            if not short:
                break
            gap = sum(mins[i] - share[i] for i in short)
            for i in short:
                share[i] = mins[i]
            spare = {i: share[i] - mins[i] for i in range(n) if i not in short and share[i] > mins[i]}
            tot_sp = sum(spare.values())
            if tot_sp <= 0:
                break
            take = min(gap, tot_sp)
            for i, sp in spare.items():
                share[i] -= take * sp / tot_sp
        k = sum(share)
        share = [x / k for x in share]
    acc = 0
    for i, c in enumerate(cols):
        ww = total - acc if i == n - 1 else round(share[i] * total)
        c.set("w", str(ww))
        acc += ww


_WORD = re.compile(r"[+\-−]?[0-9A-Za-z][0-9A-Za-z.,%+\-−×~/:]{2,}")


def _word_min(tbl, grid, n, total: int = 0) -> list[float]:
    """열마다 가장 긴 숫자·영문 덩어리가 한 줄에 들어갈 최소 폭(EMU, 좌우 여백 포함)."""
    pt = 10.0
    for t in tbl._tbl.iter(qn("a:rPr")):
        if t.get("sz"):
            pt = int(t.get("sz")) / 100
            break
    out = [0.0] * n
    lab = [0.0] * n
    for ri, row in enumerate(grid):
        for j, tc in enumerate(row[:n]):
            if tc.get("hMerge") == "1" or tc.get("vMerge") == "1" or int(tc.get("gridSpan", "1")) > 1:
                continue
            pr = tc.find(qn("a:tcPr"))
            mar = sum(int(pr.get(k)) if pr is not None and pr.get(k) else 91440 for k in ("marL", "marR"))
            sz = pt
            for r in tc.iter(qn("a:rPr")):
                if r.get("sz"):
                    sz = int(r.get("sz")) / 100
                    break
            txt = "".join(t.text or "" for t in tc.iter(qn("a:t")))
            for w in _WORD.findall(txt):
                out[j] = max(out[j], len(w) * 0.72 * sz * 12700 + mar)
            # 짧은 이름 칸(예: 'Ⅰ 직접공사비')은 통째로 한 줄에 들어가게 — 한글은 글자 폭이 숫자보다 넓다
            t1 = txt.strip()
            if t1 and "\n" not in t1 and (ri > 0 or len(grid) == 1):   # 머리글은 두 줄로 접혀도 됨 — 본문 칸 우선
                vis = sum(1.0 if ord(ch) > 0x2000 else 0.6 for ch in t1)
                if vis <= 8.5:
                    lab[j] = max(lab[j], vis * 1.02 * sz * 12700 + mar)
    # 이름 칸 한 줄은 숫자 칸 폭이 다 지켜질 때만(숫자가 갈라지는 것이 더 나쁨)
    if total and sum(max(a, b) for a, b in zip(out, lab)) <= 0.95 * total:
        out = [max(a, b) for a, b in zip(out, lab)]
    return out


def _fill_key(tc):
    """칸 채움 색 이름(schemeClr 값 또는 srgb 값). 없으면 None."""
    pr = tc.find(qn("a:tcPr"))
    if pr is None:
        return None
    sf = pr.find(qn("a:solidFill"))
    if sf is None or not len(sf):
        return None
    c = sf[0]
    return c.get("val")


def _normalize_body(tbl, nh: int, keep_last: bool):
    """본문 행 모양을 가장 흔한 본문 행 하나로 맞춘다.
    레이아웃 표의 마지막(합계) 행·강조 행이 늘린 행에 복제돼 진하게 칠해지던 문제를 막는다."""
    trs = tbl._tbl.findall(qn("a:tr"))
    body = trs[nh:]
    if keep_last and len(body) >= 2:
        body = body[:-1]
    if len(body) < 1:
        return
    keys = [_fill_key(tr.findall(qn("a:tc"))[0]) if tr.findall(qn("a:tc")) else None for tr in body]
    from collections import Counter
    common = Counter(keys).most_common(1)[0][0]
    plain = body[keys.index(common)]
    n_plain = len(plain.findall(qn("a:tc")))
    for tr, k in zip(body, keys):
        if k == common or len(tr.findall(qn("a:tc"))) != n_plain:
            continue
        new = copy.deepcopy(plain)
        new.set("h", tr.get("h", plain.get("h", "0")))
        tr.addprevious(new)
        tr.getparent().remove(tr)


def _plain_body_text(tbl, nh: int, keep_last: bool):
    """본문 칸의 강조 글자색(accent)을 기본 글자색으로. 늘린 열·행이 모두 주황 글자가 되어
    밝은 바탕에서 잘 안 읽히던 문제를 막는다(합계 행은 그대로).
    강조 열의 굵은 글꼴도 보통 굵기로 — 레이아웃에서 우연히 그 자리였던 열만 굵어지던 문제."""
    trs = tbl._tbl.findall(qn("a:tr"))[nh:]
    if keep_last and len(trs) >= 2:
        trs = trs[:-1]
    for tr in trs:
        for tc in tr.findall(qn("a:tc")):
            pr = tc.find(qn("a:tcPr"))
            fill = pr.find(qn("a:solidFill")) if pr is not None else None
            dark = fill is not None and len(fill) and fill[0].get("val") in ("tx1", "tx2", "dk1", "dk2")
            if dark:
                continue
            for tag in ("a:rPr", "a:endParaRPr", "a:defRPr"):
                for rpr in tc.iter(qn(tag)):
                    sf = rpr.find(qn("a:solidFill"))
                    if sf is not None and len(sf) and (sf[0].get("val") or "").startswith("accent"):
                        for face in rpr:
                            if (face.get("typeface") or "").endswith(" Bold"):
                                face.set("typeface", face.get("typeface")[:-len("Bold")] + "Medium")
                        sf[0].tag = qn("a:schemeClr")
                        sf[0].set("val", "tx1")
                        for m in list(sf[0]):
                            sf[0].remove(m)


def _emphasize_row(tcs):
    """원래 표에서 강조된 행(합계 등): 글자를 굵게, 칸을 조금 진한 밝은색으로. 글자색은 그대로 둬 대비를 지킨다."""
    for tc in tcs:
        for r in tc.iter(qn("a:rPr")):
            r.set("b", "1")
        pr = tc.find(qn("a:tcPr"))
        if pr is None:
            continue
        for tag in ("a:solidFill", "a:noFill", "a:gradFill"):
            for el in pr.findall(qn(tag)):
                pr.remove(el)
        sf = etree.SubElement(pr, qn("a:solidFill"))
        clr = etree.SubElement(sf, qn("a:schemeClr"), val="bg2")
        etree.SubElement(clr, qn("a:lumMod"), val="90000")
        # a:solidFill 은 선(ln*) 뒤, cell3D/headers/extLst 앞
        for tag in ("a:cell3D", "a:headers", "a:extLst"):
            el = pr.find(qn(tag))
            if el is not None:
                el.addprevious(sf)
                break


# ------------------------------------------------------------------ 차트

def fill_chart(gf, value):
    chart = gf.chart
    cd = CategoryChartData(number_format=value.get("number_format", "General"))
    cd.categories = [str(c) for c in value.get("categories", [])]
    for s in value.get("series", []):
        cd.add_series(s.get("name", ""), [None if v is None else float(v) for v in s.get("values", [])])
    chart.replace_data(cd)
    if not value.get("keep_scale"):  # 템플릿 자리 값에 맞춘 고정 눈금은 새 값에 안 맞으므로 자동으로 되돌린다
        for sc in chart._chartSpace.iter(qn("c:scaling")):
            for tag in ("c:max", "c:min"):
                el = sc.find(qn(tag))
                if el is not None:
                    sc.remove(el)
    vals = [v for s_ in value.get("series", []) for v in s_.get("values", []) if v is not None]
    if any(float(v) < 0 for v in vals):
        cat_labels_low(chart)


_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"


def cat_labels_low(chart):
    """음수 막대가 있으면 가로축(항목) 글자를 그림 영역 아래에 고정한다(0선 옆이면 막대 안에 묻힘)."""
    for ax in list(chart._chartSpace.iter(qn("c:catAx"))) + list(chart._chartSpace.iter(qn("c:dateAx"))):
        t = ax.find(qn("c:tickLblPos"))
        if t is None:
            t = etree.Element(qn("c:tickLblPos"))
            anchor = next((ax.find(qn(k)) for k in ("c:spPr", "c:txPr", "c:crossAx") if ax.find(qn(k)) is not None), None)
            if anchor is not None:
                anchor.addprevious(t)
            else:
                ax.append(t)
        t.set("val", "low")


def _chart_captions(slide, gf):
    """차트 틀 위쪽 30% 안에 놓인 글상자(차트 안 제목·축 제목)."""
    out = []
    for sh in slide.shapes:
        if sh is gf or sh.width is None or not sh.has_text_frame or not sh.text_frame.text.strip():
            continue
        inside = (sh.left >= gf.left - 50000 and sh.left + sh.width <= gf.left + gf.width + 50000
                  and sh.top >= gf.top - 50000 and sh.top < gf.top + gf.height * 0.3)
        if inside:
            out.append(sh)
    return out


def clear_chart_captions(slide):
    """차트 안 글상자(예: '사업비·금융비용(유출)')가 세로축 눈금과 겹치지 않게, 그림 영역을 그 글 아래부터 시작하게 고정한다."""
    done = []
    for gf in slide.shapes:
        if not (getattr(gf, "has_chart", False) and gf.has_chart):
            continue
        caps = _chart_captions(slide, gf)
        if not caps:
            continue
        cs = gf.chart._chartSpace
        pa = cs.find(f".//{{{_C}}}plotArea")
        if pa is None:
            continue
        bot = max(c.top + c.height for c in caps)
        y = min(0.45, max(0.0, (bot - gf.top) / gf.height) + 0.03)
        leg = cs.find(f".//{{{_C}}}legend/{{{_C}}}legendPos")
        below = 0.25 if (leg is not None and leg.get("val") == "b") else 0.12
        lay = pa.find(f"{{{_C}}}layout")
        if lay is None:
            lay = etree.Element(f"{{{_C}}}layout")
            pa.insert(0, lay)
        for el in list(lay):
            lay.remove(el)
        ml = etree.SubElement(lay, f"{{{_C}}}manualLayout")
        for tag, v in (("layoutTarget", "inner"), ("xMode", "edge"), ("yMode", "edge"), ("x", "0.07"),
                       ("y", f"{y:.3f}"), ("w", "0.91"), ("h", f"{max(0.2, 1 - y - below):.3f}")):
            etree.SubElement(ml, f"{{{_C}}}{tag}", val=v)
        done.append(gf.name)
    return done


# ------------------------------------------------------------------ 장 채우기

def _named_shapes(slide):
    by = {}
    for sh in slide.shapes:
        by.setdefault(sh.name, []).append(sh)
    return by


def _title_shape(slide):
    for sh in slide.shapes:
        if sh.is_placeholder:
            try:
                t = sh.placeholder_format.type
            except Exception:
                t = None
            if t in (PP_PLACEHOLDER.SLIDE_NUMBER, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.DATE):
                continue
            if sh.has_text_frame:
                return sh
    return None


def _resolve(slide, key):
    by = _named_shapes(slide)
    if key in by:
        return by[key][0]
    if key == "title":
        return _title_shape(slide)
    m = re.fullmatch(r"(.+)#(\d+)", key)
    if m and m.group(1) in by:
        k = int(m.group(2)) - 1
        lst = by[m.group(1)]
        return lst[k] if 0 <= k < len(lst) else None
    return None


def _set_tabs(slide, names, active, report, where, off=False):
    tabs = [sh for sh in slide.shapes if sh.name == "tab"]
    if not tabs:
        report.append({"where": where, "kind": "탭 없음", "shape": "tab"})
        return
    on = next((sh for sh in slide.shapes if sh.name == "tabActive"), None)
    under = next((sh for sh in slide.shapes if sh.name == "tabUnderline"), None)
    order = sorted(tabs, key=lambda s: s.left)
    cur = None
    if on is not None:
        cur = min(order, key=lambda s: abs(s.left - on.left))
    for i, sh in enumerate(order):
        set_text(sh.text_frame, names[i] if i < len(names) else "")
    if off and on is not None:
        # 어느 장에도 속하지 않는 쪽(부록 등): 켜짐 표시를 지우고 켜진 탭 글자도 꺼진 서식으로
        other = next((t for t in order if t is not cur and t.text_frame.text.strip()), None)
        b = [r._r.find(qn("a:rPr")) for p in other.text_frame.paragraphs for r in p.runs] if other is not None else []
        if b and b[0] is not None:
            for p in cur.text_frame.paragraphs:
                for r in p.runs:
                    old_pr = r._r.find(qn("a:rPr"))
                    if old_pr is not None:
                        r._r.replace(old_pr, copy.deepcopy(b[0]))
        for el in (on, under):
            if el is not None:
                el._element.getparent().remove(el._element)
        return
    if active and on is not None and 1 <= active <= len(order):
        tgt = order[active - 1]
        dx = tgt.left - cur.left
        on.left += dx
        if under is not None:
            under.left += dx
        top = under if under is not None else on
        top._element.addnext(tgt._element)  # 켜진 탭 글자가 켜짐 표시 위에 오게
        if tgt is not cur:  # 켜진 탭 글자 서식을 바꿔 준다
            a = [r._r.find(qn("a:rPr")) for p in cur.text_frame.paragraphs for r in p.runs]
            b = [r._r.find(qn("a:rPr")) for p in tgt.text_frame.paragraphs for r in p.runs]
            if a and b and a[0] is not None and b[0] is not None:
                ca, cb = copy.deepcopy(a[0]), copy.deepcopy(b[0])
                for r in tgt.text_frame.paragraphs[0].runs:
                    r._r.replace(r._r.find(qn("a:rPr")), copy.deepcopy(ca))
                for r in cur.text_frame.paragraphs[0].runs:
                    r._r.replace(r._r.find(qn("a:rPr")), copy.deepcopy(cb))


def _iter_text_frames(shapes):
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _iter_text_frames(sh.shapes)
            continue
        if sh.has_text_frame:
            yield sh, None, sh.text_frame
        if getattr(sh, "has_table", False) and sh.has_table:
            for ri, r in enumerate(sh.table.rows):
                for ci, c in enumerate(r.cells):
                    if not c.is_spanned:
                        yield sh, (ri, ci), c.text_frame


def replace_tokens(shapes, mapping: dict):
    """"[키]" 글자를 덱 값으로 바꾼다."""
    if not mapping:
        return
    for _sh, _cell, tf in _iter_text_frames(shapes):
        for p in tf.paragraphs:
            for r in p.runs:
                t = r.text
                for k, v in mapping.items():
                    tok = "[" + k + "]"
                    if tok in t:
                        t = t.replace(tok, str(v))
                if t != r.text:
                    r.text = t


def layout_tokens(prs) -> set:
    """레이아웃 파일 안의 안내 토큰([소제목] 등) 모음. 이것만 빈칸으로 바꾼다(값의 [사용] 같은 글은 남김)."""
    found = set()
    parts = list(prs.slides) + list(prs.slide_masters) + [l for m in prs.slide_masters for l in m.slide_layouts]
    for part in parts:
        for _sh, _c, tf in _iter_text_frames(part.shapes):
            for p in tf.paragraphs:
                found.update(TOKEN.findall(_runs_text(p)))
    found.discard(BLANK)
    return found


def blank_leftovers(slide, report, where, only=None):
    """남은 안내 토큰을 빈칸으로. only 를 주면 그 토큰만 바꾼다."""
    left = []

    def sub(m):
        t = m.group(0)
        if t == BLANK or (only is not None and t not in only):
            return t
        return BLANK

    for sh, cell, tf in _iter_text_frames(slide.shapes):
        for p in tf.paragraphs:
            for r in p.runs:
                if TOKEN.search(r.text):
                    new = TOKEN.sub(sub, r.text)
                    if new != r.text:
                        left.append(sh.name + (f"[{cell[0]+1},{cell[1]+1}]" if cell else ""))
                        r.text = new
    if left:
        report.append({"where": where, "kind": "안내 글 남음→빈칸", "shapes": sorted(set(left))})


def scrub_brand(prs, company: str | None = None, keep_slide_pictures: bool = False):
    """템플릿에 박힌 회사명·로고를 지운다. company 를 주면 회사명 자리 대신 그 이름을 넣지 않고
    덱 값 [회사명] 으로만 쓴다(빈 줄은 남기지 않는다).
    keep_slide_pictures: 장에 넣은 위치도·사진은 남기고 마스터·레이아웃의 그림만 지운다(새 디자인 출력)."""
    slides = list(prs.slides)
    parts = [m for m in prs.slide_masters] + [l for m in prs.slide_masters for l in m.slide_layouts] + slides
    for part in parts:
        for sh in list(part.shapes):
            if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:  # 로고·사진
                if keep_slide_pictures and part in slides:
                    continue
                sh._element.getparent().remove(sh._element)
                continue
        for sh, _c, tf in _iter_text_frames(part.shapes):
            for p in tf.paragraphs:
                for r in p.runs:
                    t = r.text
                    for pat in BRAND_PATTERNS:
                        t = pat.sub("", t)
                    if t != r.text:
                        r.text = t
    for s in prs.slides:
        if s.has_notes_slide:
            for sh, _c, tf in _iter_text_frames(s.notes_slide.shapes):
                for p in tf.paragraphs:
                    for r in p.runs:
                        t = r.text
                        for pat in BRAND_PATTERNS:
                            t = pat.sub("", t)
                        r.text = t
    # 지운 그림이 남긴 관계(로고 파일) 끊기: 참조 없는 이미지 관계는 저장 때 파일까지 빠진다.
    for part in parts:
        pp = part.part
        for rId, rel in list(pp.rels.items()):
            if rel.reltype == RT.IMAGE and not pp._element.xpath(f'.//@*[.="{rId}"]'):
                pp.drop_rel(rId)
    # 테마·글꼴·색 세트 이름 등 XML 안에 박힌 회사명(보이지 않아도 파일 속성으로 남음)
    rx = re.compile(r"Taesung|TAESUNG|태성자산운용|태성", re.I)
    for part in prs.part.package.iter_parts():
        ct = part.content_type or ""
        if not ct.endswith("+xml") or "slide" in ct and "theme" not in ct:
            continue
        el = getattr(part, "_element", None)
        if el is not None:
            for node in el.iter():
                for k, v in list(node.attrib.items()):
                    if rx.search(v):
                        node.set(k, rx.sub("IM", v).strip())
                if node.text and rx.search(node.text):
                    node.text = rx.sub("", node.text)
        else:
            blob = part.blob.decode("utf-8", "ignore")
            if rx.search(blob):
                part._blob = re.sub(r'(=")([^"]*)(")', lambda m: m.group(1) + rx.sub("IM", m.group(2)) + m.group(3),
                                    blob).replace("태성자산운용", "").encode("utf-8")
    cp = prs.core_properties
    for attr in ("author", "title", "subject", "keywords", "comments", "last_modified_by", "category"):
        v = getattr(cp, attr, None)
        if v and any(pat.search(v) for pat in BRAND_PATTERNS) or (v and re.search("태성|taesung", v, re.I)):
            setattr(cp, attr, "")


# ------------------------------------------------------------------ 문서 속성·편집 기록 비우기

DROP_RELTYPES = ("changesInfo", "revisionInfo", "customXml", "custom-properties", "comments",
                 "commentAuthors", "authors")


def source_names(template_prs) -> list[str]:
    """원본 템플릿 덱의 딜 이름(문서 제목)과 그 앞부분(예: '도산대로 173'). 결과물에 남았는지 점검할 때 쓴다."""
    t = (template_prs.core_properties.title or "").strip()
    if not t:
        return []
    out = [t]
    m = re.match(r"(.+?)\s*(부지|복합|개발|사업|Equity|IM|투자|PFV|리츠|펀드)", t)
    if m and len(m.group(1).replace(" ", "")) >= 3:
        out.append(m.group(1).strip())
    return out


def clean_package(prs, title: str = ""):
    """템플릿을 복제한 결과물에서 원본 정보를 지운다.
    - 문서 속성: 제목은 새 값(없으면 빈칸), 작성자·마지막 수정자·주제·키워드·설명·분류는 빈칸
    - app.xml: 원본 덱의 장 제목 목록(TitlesOfParts·HeadingPairs)과 회사·관리자 지움
    - 편집 기록(changesInfo·revisionInfo)·SharePoint 정보(customXml·custom.xml)·메모 작성자 파트 떼어 냄"""
    cp = prs.core_properties
    cp.title = title or ""
    for attr in ("author", "last_modified_by", "subject", "keywords", "comments", "category",
                 "content_status", "identifier", "version"):
        try:
            setattr(cp, attr, "")
        except (AttributeError, ValueError):
            pass
    pkg = prs.part.package
    holders = [pkg._rels, prs.part.rels] + [s.part.rels for s in prs.slides]
    for rels in holders:
        for rid, rel in list(rels.items()):
            if rel.reltype.rsplit("/", 1)[-1] in DROP_RELTYPES:
                rels.pop(rid)
    app = pkg._rels.part_with_reltype(
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties") \
        if any(r.reltype.endswith("/extended-properties") for r in pkg._rels.values()) else None
    if app is not None:
        root = etree.fromstring(app.blob)
        for el in list(root):
            tag = etree.QName(el).localname
            if tag in ("TitlesOfParts", "HeadingPairs"):
                root.remove(el)
            elif tag in ("Company", "Manager", "HyperlinkBase", "Template"):
                el.text = ""
        app._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _same_line(a, b) -> bool:
    norm = lambda x: re.sub(r"\s*\(계속\)\s*$", "", str(x).replace("▪", "")).strip()
    return isinstance(a, str) and isinstance(b, str) and norm(a) == norm(b)


def fill_slide(slide, values: dict, report: list, where: str):
    if _same_line(values.get("lead"), values.get("title")):
        values.pop("lead")              # 제목과 같은 말을 핵심 문장 자리에 되풀이하지 않음(자리는 정리 단계에서 지움)
    for key, v in values.items():
        if key in ("tabs", "tab_active"):
            continue
        sh = _resolve(slide, key)
        if sh is None:
            report.append({"where": where, "kind": "자리 없음(이름 바뀜?)", "shape": key})
            continue
        if getattr(sh, "has_table", False) and sh.has_table:
            fill_table(sh, v, report, f"{where} {key}")
        elif getattr(sh, "has_chart", False) and sh.has_chart:
            fill_chart(sh, v)
        elif sh.has_text_frame:
            set_text(sh.text_frame, v)
        else:
            report.append({"where": where, "kind": "글 자리 아님", "shape": key})
    if "tabs" in values:
        _set_tabs(slide, values["tabs"], values.get("tab_active"), report, where,
                  off="tab_active" in values and not values.get("tab_active"))


def build(template: str | Path, plan: list[dict], out: str | Path, deck_values: dict | None = None,
          scrub: bool = True, blank_unfilled: bool = True, fit: bool = True) -> dict:
    """fit: 넘치는 표는 행 높이·글자를 줄이고, 그래도 넘치면 다음 장으로 나눈다.
    plan: [{"src": 템플릿 쪽 번호(1부터), "values": {...}, "label": ".."}].
    반환: {"slides": [{"no", "src", "label"}], "issues": [...], "geom": {쪽: {도형id: 템플릿 위치}}}
    geom 은 점검기가 '템플릿에서부터 겹친 배치'와 '값 때문에 새로 생긴 겹침'을 가르는 데 쓴다."""
    prs = Presentation(str(template))
    forbid = source_names(prs)
    originals = list(prs.slides)
    report: list = []
    made = []
    geom: dict = {}
    no = 0
    for item in plan:
        src = originals[item["src"] - 1]
        new = duplicate_slide(prs, src)
        no += 1
        g = {sh.shape_id: (sh.left, sh.top, sh.left + sh.width, sh.top + sh.height)
             for sh in src.shapes if sh.width is not None}
        geom[no] = g
        where = f"{no}쪽"
        fill_slide(new, item.get("values", {}), report, where)
        clear_chart_captions(new)
        made.append({"no": no, "src": item["src"], "label": item.get("label", "")})
        if fit:
            for cont in fit_and_split(prs, new, g, report, no):
                no += 1
                geom[no] = g
                made.append({"no": no, "src": item["src"], "label": (item.get("label", "") + " (계속)").strip()})
    for s in originals:
        delete_slide(prs, s)
    dv = dict(deck_values or {})
    if scrub:
        scrub_brand(prs)
        clean_package(prs, dv.get("프로젝트명") or "")
    for m in prs.slide_masters:
        replace_tokens(m.shapes, dv)
        for l in m.slide_layouts:
            replace_tokens(l.shapes, dv)
    for i, s in enumerate(prs.slides, 1):
        replace_tokens(s.shapes, dv)
        if blank_unfilled:
            blank_leftovers(s, report, f"{i}쪽")
    if blank_unfilled:  # 레이아웃의 남은 안내 토큰([프로젝트명] 등 값이 없을 때)
        for m in prs.slide_masters:
            for l in m.slide_layouts:
                for sh, _c, tf in _iter_text_frames(l.shapes):
                    for p in tf.paragraphs:
                        for r in p.runs:
                            if TOKEN.search(r.text):
                                r.text = TOKEN.sub(lambda m_: m_.group(0) if m_.group(0) == BLANK else "", r.text).strip(" ·")
    prs.save(str(out))
    return {"slides": made, "issues": report, "geom": geom, "forbid": forbid}


# ------------------------------------------------------------------ 넘치는 표 맞추기

def _row_needs(tbl) -> list[int]:
    """행마다 글이 다 들어가는 높이(EMU). 세로 병합 칸은 빼고 본다."""
    from .tpl_check import _table_fallback_pt, text_need
    fb = _table_fallback_pt(tbl)
    cols = [c.width for c in tbl.columns]
    out = []
    for row in tbl.rows:
        need_row = 0
        for ci, c in enumerate(row.cells):
            if c.is_spanned or max(c.span_height, 1) > 1:
                continue
            w = sum(cols[ci:ci + max(c.span_width, 1)])
            need, _ = text_need(c.text_frame, w, fb, (c.margin_left, c.margin_right, c.margin_top, c.margin_bottom))
            need_row = max(need_row, need)
        out.append(need_row)
    return out


def _table_limit(slide, gf, tgeom, slide_h) -> int:
    """표가 내려갈 수 있는 아래 끝: 레이아웃 하단 띠 윗선, 또는 템플릿에서 표 아래에 있던 도형(주석·쪽 번호 등)의 윗선."""
    from .tpl_check import _content_bottom
    lim = _content_bottom(slide, slide_h)
    cur = lambda sh: (sh.left, sh.top, sh.left + sh.width, sh.top + sh.height)
    g = (tgeom or {}).get(gf.shape_id) or cur(gf)
    tol = int(slide_h * 0.003)
    gap = int(slide_h * 0.012)          # 표 끝과 출처 줄 사이 여백
    for sh in slide.shapes:
        if sh is gf or sh.width is None:
            continue
        b = (tgeom or {}).get(sh.shape_id) or cur(sh)
        if b[1] >= g[3] - tol and min(b[2], g[2]) - max(b[0], g[0]) > 0:
            lim = min(lim, b[1] - gap)
    return lim


def _scale_fonts(tbl, f: float, min_pt: float = 7.0):
    for el in tbl._tbl.iter(qn("a:rPr"), qn("a:endParaRPr"), qn("a:defRPr")):
        sz = el.get("sz")
        if sz:
            el.set("sz", str(max(int(min_pt * 100), int(int(sz) * f))))


def _sync_heights(tbl, shrink: bool):
    trs = tbl._tbl.findall(qn("a:tr"))
    for tr, need in zip(trs, _row_needs(tbl)):
        h = int(tr.get("h"))
        tr.set("h", str(need if shrink else max(h, need)))


def fit_table(gf, limit: int, min_scale: float = 0.85):
    """표가 limit 을 넘으면 ① 행 높이를 글 높이로 줄이고 ② 글자를 원래의 85%까지 줄인다.
    그래도 넘치면 이 장에 남길 본문 행 수를 돌려준다(나머지는 다음 장). 맞으면 None."""
    tbl = gf.table
    avail = limit - gf.top
    nh = _header_rows(tbl)
    _sync_heights(tbl, shrink=False)
    _fit_height(gf, tbl)
    if gf.height <= avail:
        return None
    # ① 여유 있는 행만 같은 비율로 줄인다(글 높이 아래로는 안 줄임) — 넘친 만큼만
    trs = tbl._tbl.findall(qn("a:tr"))
    hs = [int(tr.get("h")) for tr in trs]
    needs = _row_needs(tbl)
    if sum(needs) <= avail:
        lo, hi = 0.0, 1.0
        for _ in range(30):
            mid = (lo + hi) / 2
            if sum(max(n, int(h * mid)) for h, n in zip(hs, needs)) <= avail:
                lo = mid
            else:
                hi = mid
        for tr, h, n in zip(trs, hs, needs):
            tr.set("h", str(max(n, int(h * lo))))
        _fit_height(gf, tbl)
        return None
    _sync_heights(tbl, shrink=True)
    scale = 1.0
    while sum(_row_needs(tbl)) > avail and scale * 0.94 >= min_scale - 1e-9:
        _scale_fonts(tbl, 0.94)
        scale *= 0.94
        _sync_heights(tbl, shrink=True)
    _fit_height(gf, tbl)
    if gf.height <= avail:
        return None
    hs = [int(tr.get("h")) for tr in tbl._tbl.findall(qn("a:tr"))]
    room = avail - sum(hs[:nh])
    k = 0
    for h in hs[nh:]:
        if room - h < 0:
            break
        room -= h
        k += 1
    nbody = len(hs) - nh
    if nbody <= 1:
        return None
    return max(1, min(k, nbody - 1))


def _tables(slide):
    return [sh for sh in slide.shapes if getattr(sh, "has_table", False) and sh.has_table]


def _keep_body_rows(tbl, start: int, stop: int):
    """본문 행 중 [start, stop) 만 남긴다(헤더는 그대로)."""
    nh = _header_rows(tbl)
    n = len(tbl._tbl.findall(qn("a:tr"))) - nh
    for j in reversed(range(n)):
        if not (start <= j < stop):
            _delete_row(tbl, nh + j)


def fit_and_split(prs, slide, tgeom, report: list, where_no: int, max_pages: int = 5):
    """장의 표를 맞추고, 넘치면 같은 장을 복제해 남은 행을 다음 장(제목에 '(계속)')으로 넘긴다.
    반환: 새로 생긴 장 목록(순서대로)."""
    made = []
    cur = slide
    for _ in range(max_pages):
        split = None
        for ti, gf in enumerate(_tables(cur)):
            k = fit_table(gf, _table_limit(cur, gf, tgeom, prs.slide_height))
            if k is not None:
                split = (ti, k, gf.name)
                break
        if split is None:
            break
        ti, k, name = split
        cont = duplicate_slide(prs, cur)
        a, b = _tables(cur)[ti], _tables(cont)[ti]
        nbody = len(a.table._tbl.findall(qn("a:tr"))) - _header_rows(a.table)
        _keep_body_rows(a.table, 0, k)
        _keep_body_rows(b.table, k, nbody)
        _fit_height(a, a.table)
        t = _resolve(cont, "title")
        if t is not None and t.has_text_frame and not t.text_frame.text.endswith("(계속)"):
            runs = [r for p_ in t.text_frame.paragraphs for r in p_.runs]
            if runs:
                runs[-1].text = runs[-1].text + " (계속)"
        report.append({"where": f"{where_no + len(made) + 1}쪽", "kind": "표 나눔(다음 장으로 이어짐)", "shape": name})
        made.append(cont)
        cur = cont
    return made


# ------------------------------------------------------------------ 기준 레이아웃 만들기 보조

_A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _a(tag):
    return f"{{{_A}}}{tag}"


def _solid(parent_sppr, scheme: str):
    """spPr 에 테마 색 단색 채우기를 넣는다(기존 채우기는 지움)."""
    for tag in ("noFill", "solidFill", "gradFill", "blipFill", "pattFill"):
        for el in parent_sppr.findall(_a(tag)):
            parent_sppr.remove(el)
    sf = etree.SubElement(parent_sppr, _a("solidFill"))
    etree.SubElement(sf, _a("schemeClr"), val=scheme)
    # solidFill 은 prstGeom 뒤, ln 앞에 와야 한다
    geom = parent_sppr.find(_a("prstGeom"))
    if geom is not None:
        geom.addnext(sf)
    return sf


def pictures_to_slots(prs, bg_ratio: float = 0.6, thin_ratio: float = 0.01, label: str = "[이미지]"):
    """장 안의 그림(사진·지도·조감도)을 같은 자리·같은 이름의 빈 상자로 바꾼다. 그림 파일은 남기지 않는다.

    - 장 대부분을 덮는 배경 사진: 진한 테마 색(tx1) 상자, 글 없음(비워 두면 단색 배경).
      이름에 Overlay·Grad 가 들어간 덮개 그림은 지운다.
    - 가는 선 그림(높이가 장의 1% 미만): 흰색(bg1) 가는 상자.
    - 그 밖(사진·지도 자리): 연한 테마 색(bg2) 상자 + "[이미지]". 이름은 그대로라 나중에 이름으로 그림을 넣는다.
    - 이름에 logo 가 들어간 그림은 지운다(회사 로고).
    반환: [(장 번호, 도형 이름, 처리)]
    """
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Emu
    W, H = prs.slide_width, prs.slide_height
    done = []
    for no, s in enumerate(prs.slides, 1):
        for sh in list(s.shapes):
            if sh.shape_type != MSO_SHAPE_TYPE.PICTURE:
                continue
            nm = sh.name or ""
            el = sh._element
            if re.search(r"overlay|grad|logo", nm, re.I):
                el.getparent().remove(el)
                done.append((no, nm, "지움"))
                continue
            l, t, w, h = sh.left, sh.top, sh.width, sh.height
            box = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(l), Emu(t), Emu(w), Emu(h))
            box.name = nm
            box.line.fill.background()
            sppr = box._element.spPr
            full = w * h >= bg_ratio * W * H
            thin = h < thin_ratio * H
            _solid(sppr, "tx1" if full else ("bg1" if thin else "bg2"))
            # 도형 스타일(기본 파란 글·그림자) 대신 테마 글색
            st = box._element.find(qn("p:style"))
            if st is not None:
                box._element.remove(st)
            tf = box.text_frame
            if not (full or thin):
                tf.text = label
                r = tf.paragraphs[0].runs[0]
                rpr = r._r.get_or_add_rPr()
                sf = etree.SubElement(rpr, _a("solidFill"))
                etree.SubElement(sf, _a("schemeClr"), val="accent3")
                from pptx.enum.text import PP_ALIGN
                tf.paragraphs[0].alignment = PP_ALIGN.CENTER
            el.addprevious(box._element)  # 원래 겹침 순서 자리
            el.getparent().remove(el)
            done.append((no, nm, "배경 상자" if full else ("선" if thin else "이미지 자리")))
        # 지운 그림의 관계(파일) 끊기
        for rId, rel in list(s.part.rels.items()):
            if rel.reltype == RT.IMAGE and not s.part._element.xpath(f'.//@*[.="{rId}"]'):
                s.part.drop_rel(rId)
    return done


def _hex_rgb(h):
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _theme_colors(prs) -> dict:
    """테마 색 세트 {slot: 'RRGGBB'}. dk1/lt1 은 PowerPoint 이름 tx1/bg1 로도 쓴다."""
    master = prs.slide_masters[0]
    theme = [r.target_part for r in master.part.rels.values() if r.reltype == RT.THEME][0]
    root = etree.fromstring(theme.blob)
    cs = root.find(f".//{_a('clrScheme')}")
    out = {}
    for child in cs:
        tag = etree.QName(child).localname
        c = child[0]
        v = c.get("val") if etree.QName(c).localname == "srgbClr" else c.get("lastClr")
        if v:
            out[tag] = v.upper()
    return out


def colors_to_theme(prs, max_diff: int = 6) -> dict:
    """도형·글·표·차트에 직접 적힌 색(srgbClr)을 테마 색 참조(schemeClr)로 바꾼다.

    테마 색과 같으면 그대로 그 색 칸으로, 아니면 색상·채도가 가장 가까운 테마 색에 밝기 조정
    (lumMod/lumOff)을 붙여 같은 색이 나오면(채널 차이 max_diff 이하) 바꾼다. 못 맞추는 색은 그대로 둔다.
    그러면 테마 색만 바꿔도 장 전체 색이 따라 바뀐다. 반환: {'바꿈': n, '그대로': {색: 개수}}
    """
    import colorsys
    tc = _theme_colors(prs)
    alias = {"dk1": "tx1", "lt1": "bg1", "dk2": "tx2", "lt2": "bg2"}
    slots = [(alias.get(k, k), v) for k, v in tc.items() if k not in ("hlink", "folHlink")]
    exact = {}
    for k, v in slots:
        exact.setdefault(v, k)
    cache = {}

    def solve(hexv):
        if hexv in exact:
            return exact[hexv], None, None
        if hexv in cache:
            return cache[hexv]
        r, g, b = _hex_rgb(hexv)
        h, l, s = colorsys.rgb_to_hls(r, g, b)
        best = None
        for k, v in slots:
            br, bg_, bb = _hex_rgb(v)
            bh, bl, bs = colorsys.rgb_to_hls(br, bg_, bb)
            if l >= bl:   # 밝게: L' = L*mod + off, mod = 1-off
                off = (l - bl) / (1 - bl) if bl < 1 else 0
                mod = 1 - off
            else:         # 어둡게
                mod = l / bl if bl > 0 else 1
                off = 0
            nl = bl * mod + off
            rr, gg, bb2 = colorsys.hls_to_rgb(bh, min(1, max(0, nl)), bs)
            diff = max(abs(rr - r), abs(gg - g), abs(bb2 - b)) * 255
            if best is None or diff < best[0]:
                best = (diff, k, round(mod * 100000), round(off * 100000))
        res = (best[1], best[2], best[3]) if best and best[0] <= max_diff else (None, None, None)
        cache[hexv] = res
        return res

    changed, left = 0, {}
    parts = [m.part for m in prs.slide_masters] + [l.part for m in prs.slide_masters for l in m.slide_layouts] \
        + [s.part for s in prs.slides]
    for s in prs.slides:
        for rel in s.part.rels.values():
            if rel.reltype == RT.CHART:
                parts.append(rel.target_part)
    seen = set()
    for part in parts:
        if id(part) in seen:
            continue
        seen.add(id(part))
        for el in part._element.iter(_a("srgbClr")):
            v = (el.get("val") or "").upper()
            slot, mod, off = solve(v)
            if not slot:
                left[v] = left.get(v, 0) + 1
                continue
            el.tag = _a("schemeClr")
            el.set("val", slot)
            kids = list(el)  # alpha 등 기존 변형은 유지
            if mod is not None and mod != 100000:
                m = etree.Element(_a("lumMod"), val=str(mod))
                el.insert(0, m)
            if off:
                o = etree.Element(_a("lumOff"), val=str(off))
                el.insert(1 if mod is not None and mod != 100000 else 0, o)
            del kids
            changed += 1
    return {"바꿈": changed, "그대로": left}
