"""대상지·참여사·임차인 최근 뉴스(공개 기사 제목) — 리스크 장에 출처·날짜와 함께.

Google 뉴스 RSS 검색(로그인·키 없음)으로 최근 1년 기사 제목만 가져온다. 본문은 읽지 않는다.
제목에 검색어가 그대로 들어간 기사만 남기고, 리스크 단어(소송·부도·공사 중단 등)가 있으면 표시한다.
기사 내용은 언론사의 주장이므로 '사실 확인 필요'로 검토 메모에 남긴다.
"""
from __future__ import annotations

import email.utils
import re
import xml.etree.ElementTree as ET

from ..facts import Fact, Source
from . import apis

RSS_URL = "https://news.google.com/rss/search"
PER_QUERY = 5
MAX_ROWS = 10
MAX_QUERIES = 6
RISK_WORDS = {
    "소송·분쟁": ("소송", "분쟁", "가처분", "고소", "고발"),
    "부도·회생": ("부도", "법정관리", "회생", "파산", "워크아웃", "자금난", "유동성 위기"),
    "공사 차질": ("공사 중단", "공사중단", "공사 지연", "착공 지연", "공사비 갈등", "유치권"),
    "사고": ("화재", "붕괴", "사망", "사고"),
    "분양 부진": ("미분양", "청약 미달", "분양 부진"),
    "압류·경매": ("압류", "경매", "공매"),
    "제재": ("영업정지", "과징금", "제재", "입건"),
    "갈등": ("조합 갈등", "비대위", "철거 갈등", "이주 갈등", "반발"),
    "신용": ("신용등급 하향", "등급 하락", "부정적 검토"),
}
GENERIC = re.compile(r"\s*(PFV|투자제안서|\(가상\)|합성 예시.*|프로젝트|개발사업)\s*", re.I)


def risk_tags(title: str) -> list[str]:
    return [k for k, ws in RISK_WORDS.items() if any(w in title for w in ws)]


def _date(s):
    try:
        return email.utils.parsedate_to_datetime(s).strftime("%Y-%m-%d")
    except (TypeError, ValueError, IndexError):
        return None


def search(c, term: str) -> tuple[list[dict], Source]:
    xml, ts = c.get(RSS_URL, {"q": f'"{term}" when:1y', "hl": "ko", "gl": "KR", "ceid": "KR:ko"}, kind="xml")
    root = ET.fromstring(xml)
    out = []
    key = term.replace(" ", "")
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        src_el = it.find("source")
        outlet = (src_el.text or "").strip() if src_el is not None else ""
        if outlet and title.endswith(" - " + outlet):
            title = title[: -len(outlet) - 3].strip()
        if not title or key not in title.replace(" ", ""):
            continue
        out.append({"title": title, "outlet": outlet, "date": _date(it.findtext("pubDate")), "term": term,
                    "tags": risk_tags(title)})
        if len(out) >= PER_QUERY:
            break
    src = Source(id="WEB_NEWS", title="Google 뉴스 RSS 검색(공개 기사 제목·언론사·날짜)", publisher="각 언론사",
                 url=RSS_URL, retrieved_at=ts, as_of=ts[:10], method="api",
                 note="기사 제목만 수집. 기사 내용은 언론사 주장 — 사실 확인 필요")
    return out, src


def terms(deal) -> list[tuple[str, str]]:
    """(검색어, 무엇) — 사업명·건물명·참여사·면적 상위 임차인."""
    out = []
    nm = GENERIC.sub(" ", str(deal.meta.get("name") or "")).strip()
    if nm and len(nm) >= 3 and "가상" not in str(deal.meta.get("name")):
        out.append((nm, "사업"))
    for r in ((deal.table("existing_buildings") or {}).get("rows") or [])[:1]:
        b = str(r.get("name") or "").replace("(본번 대장)", "")
        b = re.sub(r"\s*\([^)]*\)\s*", " ", b).strip()     # '미래에셋 센터원(Mirae Asset CENTER1)' → 괄호 속 영문명 빼고 검색
        if len(b) >= 3 and b != "-":
            out.append((b, "건물"))
    for role, lab in (("contractor", "시공사"), ("developer", "시행사"), ("sponsor", "스폰서")):
        v = deal.val(f"parties.{role}")
        if v:
            out.append((str(v), lab))
    rr = (deal.table("rent_roll") or {}).get("rows") or []
    names = []
    def v(x):
        return x.value if isinstance(x, Fact) else x
    for r in sorted(rr, key=lambda x: -(v(x.get("area")) or 0)):
        t = str(v(r.get("tenant")) or "").strip()
        if t and not t.startswith("공실") and t not in names:
            names.append(t)
    out += [(t, "임차인") for t in names[:3]]
    if not out:                          # 이름이 없으면: 대상지가 든 정비구역·지구단위계획 이름, 그다음 도로명 주소
        out += _place_terms(deal)
    seen, uniq = set(), []
    for t, w in out:
        if t not in seen:
            seen.add(t)
            uniq.append((t, w))
    return uniq[:MAX_QUERIES]


PLAN_SUFFIX = re.compile(r"\s*(지구단위계획구역|지구단위계획|정비구역|재정비촉진지구|구역)$")


def _place_terms(deal) -> list[tuple[str, str]]:
    def v(x):
        return x.value if isinstance(x, Fact) else x
    out = []
    zn = v(deal.get("site.zone_name").value) if not deal.get("site.zone_name").is_blank else None
    if zn:
        out.append((str(zn), "구역"))
    for r in ((deal.table("nearby_plans") or {}).get("rows") or []):
        if "포함" in str(v(r.get("where")) or "") and v(r.get("kind")) in ("정비사업", "지구단위계획"):
            nm = PLAN_SUFFIX.sub("", str(v(r.get("name")) or "")).strip()
            if len(nm) >= 3:
                out.append((nm, "구역"))
    for r in ((deal.table("land_use_plan") or {}).get("rows") or []):
        nm = str(v(r.get("name")) or "")
        if "재정비촉진" in nm or nm.endswith("정비구역"):
            dong = str(deal.val("site.dong") or "")
            if dong:
                out.append((f"{dong} 재개발", "구역"))
            break
    road = str(deal.val("site.road_address") or "")
    m = re.search(r"([가-힣0-9]+(?:로|길)\s*\d+(?:-\d+)?)$", road)
    if m:
        out.append((m.group(1), "주소"))
    return out[:2]


# 건물 이름 기사 거르기: 'D타워'로 찾으면 'D타워 효제'(다른 건물) 기사도 걸린다.
# (1) 이름 바로 뒤에 조사가 아닌 글자가 붙거나(센터원2), 따옴표 안 이름이 더 길면('D타워 효제') 다른 건물.
# (2) 짧은 건물 이름(6자 미만)은 제목에 대상지 위치 단서(동·구·도로명·가까운 역 이름)가 있어야 남긴다.
PARTICLES = ("으로", "에서", "까지", "처럼", "보다", "은", "는", "이", "가", "의", "을", "를", "에", "와", "과", "도", "로", "만")
QUOTED = re.compile(r"[\'‘’\"“”]([^\'‘’\"“”]{2,40})[\'‘’\"“”]")
SHORT_NAME = 6


def _name_pat(term: str):
    return re.compile(r"\s*".join(re.escape(ch) for ch in term.replace(" ", "")))


def other_name(title: str, term: str) -> bool:
    """제목 속 이름이 검색어보다 긴 다른 이름(검색어 + 다른 말)으로 쓰였으면 True."""
    key = term.replace(" ", "")
    for m in QUOTED.finditer(title):
        seg = m.group(1).replace(" ", "")
        if key in seg and seg != key and not any(seg == key + p for p in PARTICLES):
            return True
    hits = list(_name_pat(term).finditer(title))
    if not hits:
        return False
    for m in hits:
        rest = title[m.end():]
        if not rest or not re.match(r"[가-힣A-Za-z0-9]", rest[0]):
            return False                       # 이름이 따로 쓰인 곳이 하나라도 있으면 대상 건물로 봄
        if any(rest.startswith(p) and (len(rest) == len(p) or not re.match(r"[가-힣A-Za-z0-9]", rest[len(p)]))
               for p in PARTICLES):
            return False
    return True


def local_words(deal) -> set[str]:
    """제목에서 대상지를 가리키는 말: 법정동·구·도로명·가까운 역 이름."""
    def v(x):
        return x.value if isinstance(x, Fact) else x
    out = set()
    dong = str(deal.val("site.dong") or "").strip()
    if dong:
        out.add(dong)
        out.add(re.sub(r"동?\d*가?$", "", dong))
    for a in (deal.val("site.jibun_address"), deal.val("site.road_address"), deal.val("site.address_input")):
        for tok in str(a or "").split():
            if re.fullmatch(r"[가-힣]+(구|군)", tok):
                out.update({tok, tok[:-1]})
            m = re.fullmatch(r"([가-힣]+?)\d*(?:대로|로|길)(?:\d+길)?", tok)
            if m:
                out.update({tok, m.group(1)})
    for tb in ("nearby_stations", "osm_stations"):
        for r in ((deal.table(tb) or {}).get("rows") or [])[:3]:
            nm = re.sub(r"(역)?\s*\S*호선$|역$", "", str(v(r.get("name")) or "")).strip()
            if nm:
                out.add(nm)
    return {w for w in out if len(w) >= 2}


def building_filter(deal, rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """건물 이름으로 찾은 기사 중 다른 건물 기사를 뺀다 → (남긴 것, 뺀 것)."""
    words = local_words(deal)
    keep, drop = [], []
    for r in rows:
        if r.get("what") != "건물":
            keep.append(r)
            continue
        if other_name(r["title"], r["term"]):
            drop.append({**r, "reason": "다른 건물 이름(검색어 + 다른 말)"})
        elif len(r["term"].replace(" ", "")) < SHORT_NAME and not any(w in r["title"] for w in words):
            drop.append({**r, "reason": "흔한 건물 이름인데 제목에 대상지 위치 단서 없음"})
        else:
            keep.append(r)
    return keep, drop


def collect(deal, c, status):
    ts_ = terms(deal)
    if not ts_:
        status["news"] = "검색어 없음(사업명·참여사·임차인)"
        return
    rows, seen, src, errs = [], set(), None, []
    for term, what in ts_:
        try:
            items, src = apis.with_retry(search, c, term)   # 일시 장애(HTTP 5xx·429·연결 실패)는 다시 부름
        except Exception as e:  # noqa: BLE001 — 뉴스는 부가 자료
            errs.append(f"{term}: {type(e).__name__}")
            continue
        for it in items:
            if it["title"] in seen:
                continue
            seen.add(it["title"])
            it["what"] = what
            rows.append(it)
    if src is None:
        status["news"] = "뉴스 검색 실패(" + ", ".join(errs[:3]) + ")"
        return
    deal.add_source(src)
    if errs:                              # 일부 검색어만 실패 — 기사가 덜 모였을 수 있음
        deal.review.append({"path": "collect.news", "kind": "수집",
                            "reason": f"최근 뉴스: 검색어 {len(errs)}개 검색 실패({', '.join(errs[:3])}), "
                                      "다시 불러도 안 돼 기사가 덜 모였을 수 있음 — 다시 실행해 확인 필요"})
    rows, dropped = building_filter(deal, rows)
    if dropped:
        deal.meta["news_dropped"] = {"count": len(dropped), "examples": [
            {"date": r["date"], "outlet": r["outlet"], "title": r["title"][:80], "reason": r["reason"]} for r in dropped[:5]]}
    if not rows:
        status["news"] = "관련 기사 없음" + (f"(다른 건물 기사 {len(dropped)}건 제외)" if dropped else "")
        return
    rows.sort(key=lambda r: r["date"] or "", reverse=True)   # 최신순
    rows.sort(key=lambda r: not r["tags"])                   # 리스크 단어 있는 기사 먼저(안정 정렬)
    rows = rows[:MAX_ROWS]
    f = lambda v: Fact(v, None, src.id, src.as_of, "api") if v else Fact.blank(note="날짜 없음")
    trs = [{"date": f(r["date"]), "outlet": r["outlet"] or "-", "about": f"{r['what']} · {r['term']}",
            "title": Fact(r["title"], None, src.id, src.as_of, "api"), "tag": ", ".join(r["tags"]) or "-"} for r in rows]
    deal.set_table("news", "최근 1년 관련 기사(제목)", [
        {"key": "date", "label": "날짜"}, {"key": "outlet", "label": "언론사"}, {"key": "about", "label": "검색 대상"},
        {"key": "title", "label": "기사 제목", "w": 4}, {"key": "tag", "label": "리스크 단어"}], trs,
        source_id=src.id, note="기사 제목만 수집. 내용은 언론사 주장 — 사실 확인 필요")
    n_risk = sum(1 for r in rows if r["tags"])
    deal.set("news.count", Fact.model(len(rows), "건", ["tables.news"], "제목에 검색어가 들어간 기사"))
    deal.set("news.risk_count", Fact.model(n_risk, "건", ["tables.news"], "제목에 리스크 단어가 있는 기사"))
    for r in rows:
        if r["tags"]:
            deal.review.append({"kind": "확인", "path": "tables.news",
                                "reason": f"최근 기사({r['date'] or '날짜 없음'}, {r['outlet'] or '언론사 미상'}): "
                                          f"'{r['title'][:60]}' — {', '.join(r['tags'])} 관련, 사실 확인 필요"})
    status["news"] = (f"ok({len(rows)}건, 리스크 {n_risk}건)" + (f", 다른 건물 {len(dropped)}건 제외" if dropped else "")
                      + (f", 실패 {len(errs)}" if errs else ""))
