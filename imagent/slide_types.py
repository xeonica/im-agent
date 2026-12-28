"""슬라이드 유형 카탈로그.

VELORA OFFICE IM B-2(52장)를 기준으로 뽑은 유형이다. 모든 슬라이드는 공통 틀
(상단 장 탭, 제목, 헤드라인 1~2줄, 본문, 출처 줄, 쪽 번호)을 쓰고 본문만 유형별로 다르다.

공통 필드(아웃라인 YAML)
  id, type, chapter, title, headline(템플릿), footnote(템플릿), sources(추가 출처 id 목록)

유형별 필드
  cover      : subtitle, address, date, tagline
  disclaimer : text
  toc        : (자동)  아웃라인의 chapters/소제목에서 목차 생성
  points     : items: [{title, bullets: [..]}]          투자 포인트 (VELORA 4p)
  dashboard  : kpis: [{label, value}], table, bullets     투자 개요 (VELORA 5p)
  content    : tables: [이름..], kv: [{label, value}], bullets, image   범용 표·문단 (대부분 장)
               또는 rows: [[블록, 블록], [블록]] 격자(참고 양식). 블록 = {kind, w, ...}
               kind: table(name, heat) · kv(title, rows) · bullets(title, items) · chart · image
                     · cards(①②③: title, items[{label, value, sub}]) · kpis(items) · timeline(table|items)
                     · numbered(01~04: items[{title, bullets}])
  contact    : people: [{name, role, contact}]  (입력값만, 없으면 빈칸)
  chart      : chart: {kind, table, x, series, unit}, tables, bullets   표+차트 (임대료 비교, 사업비)
  image      : image: {kind, caption, note}, bullets      지도·사진·도면 자리
  structure  : table(행: layer, name, detail)              투자구조도
  checks     : (자동) 슬라이드-모델 숫자 대조와 모델 검산 결과   부록 A-1
  sources    : (자동) 출처 장부                           부록 A-3
  review     : (자동) 빈칸·확인 필요 목록                  검토 메모
템플릿 안의 {경로} 는 deal.facts 값으로 채워지고, 값이 없으면 빈칸 표시로 나간다.
"""
from __future__ import annotations

SLIDE_TYPES: dict[str, dict] = {
    "cover": {"fields": ["subtitle", "address", "date", "tagline", "asset_type", "scale", "summary", "dept"],
              "velora": [1]},
    "disclaimer": {"fields": ["text", "items", "lead"], "velora": [2]},
    "toc": {"fields": [], "velora": [3]},
    "contact": {"fields": ["people", "date"], "velora": []},
    "points": {"fields": ["items"], "velora": [4]},
    "dashboard": {"fields": ["kpis", "table", "tables", "bullets"], "velora": [5]},
    "content": {"fields": ["tables", "kv", "bullets", "image", "rows", "heights"],
                "velora": [6, 7, 9, 10, 11, 12, 14, 15, 16, 17, 18, 19, 21, 22, 23, 24, 25, 27, 28,
                           29, 30, 31, 32, 33, 34, 35, 37, 38, 39, 41, 42, 44, 45, 46, 47, 48, 49, 51]},
    "chart": {"fields": ["chart", "tables", "bullets"], "velora": [20, 26, 40, 43]},
    "image": {"fields": ["image", "bullets"], "velora": [8, 13]},
    "structure": {"fields": ["table"], "velora": [36]},
    "checks": {"fields": [], "velora": [50]},
    "sources": {"fields": [], "velora": [52]},
    "review": {"fields": [], "velora": []},
}

COMMON_FIELDS = ["id", "type", "chapter", "title", "short", "headline", "footnote", "sources", "only_if", "skip_if",
                 "sectors", "skip_sectors"]   # sectors: 이 섹터 id 딜에서만 넣는 장 · skip_sectors: 이 섹터에선 뺌


def validate_outline(outline: dict) -> list[str]:
    errs = []
    chapters = outline.get("chapters", [])
    seen = set()
    for i, s in enumerate(outline.get("slides", []), 1):
        t = s.get("type")
        sid = s.get("id", f"#{i}")
        if t not in SLIDE_TYPES:
            errs.append(f"{sid}: 알 수 없는 유형 {t}")
            continue
        if sid in seen:
            errs.append(f"{sid}: id 중복")
        seen.add(sid)
        if s.get("chapter") and chapters and s["chapter"] not in chapters and s["chapter"] != "Appendix":
            errs.append(f"{sid}: 목차에 없는 장 {s['chapter']}")
        allowed = set(COMMON_FIELDS) | set(SLIDE_TYPES[t]["fields"])
        extra = set(s) - allowed
        if extra:
            errs.append(f"{sid}: {t} 유형에 없는 필드 {sorted(extra)}")
    return errs


def _apply_extras(data: dict) -> dict:
    """공통 추가 장(_extras.yaml)을 기준 장 앞뒤에 끼운다. 기준 장이 없으면 넣지 않는다. extras: false 면 그대로."""
    import copy
    import yaml
    from pathlib import Path
    if data.get("extras") is False:
        return data
    extras = yaml.safe_load((Path(__file__).parent / "outlines" / "_extras.yaml").read_text(encoding="utf-8"))
    slides = data.get("slides", [])
    for ex in extras:
        sl = copy.deepcopy(ex["slide"])
        if any(s.get("id") == sl["id"] for s in slides):
            continue
        ids = [s.get("id") for s in slides]
        for anchor in ex.get("after", []) + ex.get("before", []):
            if anchor in ids:
                i = ids.index(anchor)
                sl.setdefault("chapter", slides[i].get("chapter"))
                slides.insert(i + 1 if anchor in ex.get("after", []) else i, sl)
                break
    data["slides"] = slides
    return data


def _apply_front(data: dict) -> dict:
    """공통 표지·면책·목차·연락처를 붙인다(_front.yaml). front: false 면 그대로."""
    import yaml
    from pathlib import Path
    if data.get("front") is False:
        return data
    raw = (Path(__file__).parent / "outlines" / "_front.yaml").read_text(encoding="utf-8")
    raw = raw.replace("{{kind}}", str(data.get("im_kind", "투자"))).replace(
        "{{scale}}", str(data.get("scale", "")))
    front = yaml.safe_load(raw)
    slides = [s for s in data.get("slides", []) if s.get("type") not in ("cover", "disclaimer", "toc", "contact")]
    own_cover = next((s for s in data.get("slides", []) if s.get("type") == "cover"), {})
    cover = dict(front["cover"])
    for k in ("title", "address"):
        if own_cover.get(k):
            cover[k] = own_cover[k]
    if not data.get("scale"):
        cover.pop("scale", None)
    data["slides"] = [cover, front["disclaimer"], front["toc"]] + slides + [front["contact"]]
    return data


def load_outline(path) -> dict:
    import yaml
    from pathlib import Path
    data = _apply_extras(_apply_front(yaml.safe_load(Path(path).read_text(encoding="utf-8"))))
    errs = validate_outline(data)
    if errs:
        raise ValueError("아웃라인 오류:\n" + "\n".join(errs))
    return data
