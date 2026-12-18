"""기존 IM PPT 가져오기 — 슬라이드의 제목·헤드라인·표·문구를 딜 데이터 파일과 아웃라인으로 옮긴다.

쓰임
1) 1단계 통과 시험: VELORA B-2 를 가져와 다시 만들고, 원본 숫자가 빠짐없이 다시 나오는지 대조.
2) 입사 후: 사내 기존 IM 을 가져와 새 딜의 출발점으로 쓰기(회사 자료는 준법 확인 후).

가져온 값은 모두 method="document", source_id=<원본 id> 이고, 쪽 번호를 note 에 적는다.
"""
from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from .deal import Deal
from .facts import Fact, Source

NAV_MAX_TOP = 560000
FOOT_MIN_TOP = 6400000


def _walk(shapes):
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _walk(sh.shapes)
        else:
            yield sh


def _clean(t: str) -> str:
    return " ".join(t.replace("\u000b", " ").replace("\xa0", " ").split())


def read_slides(pptx_path: str | Path) -> list[dict]:
    prs = Presentation(str(pptx_path))
    out = []
    for n, s in enumerate(prs.slides, 1):
        title, texts, tables, pics, charts = None, [], [], 0, []
        items = []
        for sh in _walk(s.shapes):
            top = sh.top or 0
            if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
                pics += 1
                continue
            if getattr(sh, "has_table", False) and sh.has_table:
                rows = [[_clean(c.text) for c in r.cells] for r in sh.table.rows]
                tables.append({"top": top, "left": sh.left or 0, "rows": rows})
                continue
            if getattr(sh, "has_chart", False) and sh.has_chart:
                ch = sh.chart
                charts.append({"categories": [str(c) for c in ch.plots[0].categories],
                               "series": [{"name": se.name, "values": list(se.values)} for se in ch.plots[0].series]})
                continue
            if not getattr(sh, "has_text_frame", False) or not sh.has_text_frame:
                continue
            txt = _clean(sh.text_frame.text)
            if not txt or txt == "‹#›":
                continue
            is_ph_title = sh.is_placeholder and sh.placeholder_format.type is not None and \
                "TITLE" in str(sh.placeholder_format.type)
            if (is_ph_title or (600000 <= top <= 900000 and (sh.width or 0) > 5_000_000)) and title is None:
                title = txt
                continue
            if top < NAV_MAX_TOP and n > 3:
                continue       # 상단 장 탭
            if top >= FOOT_MIN_TOP and txt.isdigit():
                continue       # 쪽 번호
            items.append((top, sh.left or 0, txt))
        items.sort()
        texts = [t for _, _, t in items]
        out.append({"n": n, "title": title, "texts": texts, "tables": tables, "pics": pics,
                    "charts": charts})
    return out


def import_im(pptx_path, deal_id: str, source: Source, chapter_map: dict[int, str],
              chapters: list[str], name: str | None = None, sector: str | None = None):
    """PPT → (Deal, outline). chapter_map: 쪽 번호 → 장 이름."""
    slides = read_slides(pptx_path)
    deal = Deal({"meta": {"deal_id": deal_id, "name": name or deal_id, "sector": sector,
                          "imported_from": source.title}})
    deal.add_source(source)
    sid = source.id
    outline = {"name": f"{deal_id} (가져온 IM)", "chapters": chapters, "slides": []}

    def fact(text, n):
        return Fact(value=text, source_id=sid, as_of=source.as_of, method="document",
                    note=f"원본 {n}쪽")

    for sl in slides:
        n = sl["n"]
        key = f"s{n:02d}"
        texts = list(sl["texts"])
        headline = None
        if texts and n > 3:
            headline = texts.pop(0)
        if headline:
            deal.set(f"imported.{key}.headline", fact(headline, n))
        for i, t in enumerate(texts):
            deal.set(f"imported.{key}.x{i:03d}", fact(t, n))
        tnames = []
        for k, tb in enumerate(sorted(sl["tables"], key=lambda t: (t["top"], t["left"]))):
            rows = tb["rows"]
            if not rows:
                continue
            ncol = max(len(r) for r in rows)
            header = rows[0] + [""] * (ncol - len(rows[0]))
            cols = [{"key": f"c{j}", "label": header[j] or " ", "w": 1} for j in range(ncol)]
            body = []
            for r in rows[1:]:
                r = r + [""] * (ncol - len(r))
                body.append({f"c{j}": (fact(v, n) if v else "") for j, v in enumerate(r)})
            tname = f"{key}_t{k}"
            deal.set_table(tname, title=None, columns=cols, rows=body, source_id=sid)
            tnames.append(tname)
        for k, ch in enumerate(sl["charts"]):
            cols = [{"key": "cat", "label": "구분"}] + [{"key": f"v{j}", "label": se["name"]} for j, se in enumerate(ch["series"])]
            rows = []
            for i, c in enumerate(ch["categories"]):
                row = {"cat": c}
                for j, se in enumerate(ch["series"]):
                    v = se["values"][i] if i < len(se["values"]) else None
                    row[f"v{j}"] = Fact(value=v, source_id=sid if v is not None else None,
                                        method="document" if v is not None else None, note=f"원본 {n}쪽 차트")
                rows.append(row)
            tname = f"{key}_c{k}"
            deal.set_table(tname, title="차트 데이터", columns=cols, rows=rows, source_id=sid)
            tnames.append(tname)
        chapter = chapter_map.get(n)
        spec = {"id": key, "chapter": chapter, "title": sl["title"] or "",
                "headline": f"{{imported.{key}.headline}}" if headline else None}
        bullets = [f"{{imported.{key}.x{i:03d}}}" for i in range(len(texts))]
        if n == 1:
            spec = {"id": key, "type": "cover", "title": f"{{imported.{key}.x000}}" if texts else "",
                    "subtitle": " ".join(f"{{imported.{key}.x{i:03d}}}" for i in range(1, len(texts)))}
            if sl["title"]:
                deal.set(f"imported.{key}.title", fact(sl["title"], n))
                spec["tagline"] = f"{{imported.{key}.title}}"
        elif n == 2:
            spec.update({"type": "disclaimer", "text": bullets})
        else:
            spec["type"] = "content"
            if tnames:
                spec["tables"] = tnames
            if sl["pics"]:
                spec["image"] = {"kind": f"원본 그림 {sl['pics']}개", "note": "지도·사진·도면은 사람이 고름"}
            if bullets:
                spec["bullets"] = bullets
        outline["slides"].append({k: v for k, v in spec.items() if v not in (None, [], "")})
    return deal, outline, slides
