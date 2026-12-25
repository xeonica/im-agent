"""읽는 사람별 IM(audience)과 IC 요약본.

같은 딜·같은 숫자로 장 순서·강조만 바꾼다(숫자 대조는 그대로 통과해야 함).
- full   : 기본 목차
- equity : LP·우선/보통주 — 투자구조(배당·워터폴)·성과(IRR·Exit)를 앞으로
- lender : 대주·PF — 사업비·재원·대주 지표·하방 시나리오를 앞으로, 출자자 배당·워터폴은 부록으로
- ic     : 내부 투자심의 — 리스크 점수·민감도·IC 예상 질문을 앞으로
summary_outline(): IC 보고용 5~6장 요약본(표지 + 개요 + 수익 + 민감도 + 리스크 점수 + IC 질문)
"""
from __future__ import annotations

import copy

LABEL = {"full": "", "equity": "출자자용", "lender": "대주용", "ic": "투자심의용"}
FRONT = ("cover", "disclaimer", "toc")

# 앞으로 당길 장(chapter) 순서 — 목차에 있는 이름만 쓰고, 나머지는 원래 순서대로 뒤에 붙는다.
CHAPTER_ORDER = {
    "equity": ["투자 요약", "투자 하이라이트", "투자구조", "자금 조달·투자구조", "성과·리스크", "투자 개요",
               "투자 구조·재원", "수익성 분석", "운용 전략"],
    "lender": ["투자 요약", "투자 하이라이트", "사업비", "사업수지", "자금 조달·투자구조", "투자 개요",
               "투자 구조·재원", "수익성 분석", "성과·리스크", "리스크 요인"],
    "ic": ["투자 요약", "투자 하이라이트", "성과·리스크", "리스크 요인", "투자 개요", "수익성 분석"],
}
# 장 안에서 맨 앞으로 올릴 슬라이드
LEAD = {
    "equity": ["equity", "pref_waterfall", "hold_returns", "exit", "returns"],
    "lender": ["lender_terms", "sources_uses", "phase_funding", "sensitivity", "exit_sens"],
    "ic": ["risk_scores", "risk_matrix", "sensitivity"],
}
TO_APPENDIX = {"lender": ["equity", "pref_waterfall"]}
FROM_APPENDIX = {"ic": ["ic_qa"]}
HEADLINE = {
    "equity": "출자자 관점: 자기자본 수익률·배당 순서·회수 시점 중심으로 구성",
    "lender": "대주 관점: 담보가치 대비 대출(LTV·LTC)·상환 재원·하방 시나리오 중심으로 구성",
    "ic": "투자심의 관점: 리스크 점수·민감도·예상 질문 중심으로 구성",
}


def apply(outline: dict, audience: str | None) -> dict:
    aud = (audience or "full").lower()
    if aud not in LABEL:
        raise ValueError(f"audience 는 {', '.join(LABEL)} 중 하나: {audience}")
    if aud == "full":
        return outline
    o = copy.deepcopy(outline)
    chapters = list(o.get("chapters", []))
    order = [c for c in CHAPTER_ORDER[aud] if c in chapters]
    order += [c for c in chapters if c not in order]
    risk_ch = next((c for c in ("성과·리스크", "리스크 요인") if c in chapters), order[0] if order else None)
    slides = o["slides"]
    for s in slides:
        if s.get("id") in TO_APPENDIX.get(aud, []):
            s["chapter"] = "Appendix"
        if s.get("id") in FROM_APPENDIX.get(aud, []) and risk_ch:
            s["chapter"] = risk_ch
    front = [s for s in slides if s.get("type") in FRONT]
    tail = [s for s in slides if s.get("type") == "contact"]
    body = [s for s in slides if s not in front and s not in tail]
    appx = [s for s in body if s.get("chapter") == "Appendix"]
    body = [s for s in body if s.get("chapter") != "Appendix"]
    lead = LEAD[aud]
    rank = {c: i for i, c in enumerate(order)}
    pos = {id(s): i for i, s in enumerate(body)}
    body.sort(key=lambda s: (rank.get(s.get("chapter"), len(rank)),
                             lead.index(s["id"]) if s.get("id") in lead else len(lead), pos[id(s)]))
    # 출자자용에서 앞으로 끌어온 TO_APPENDIX 는 없음. 부록 맨 앞에는 옮겨 온 장을 둔다.
    appx.sort(key=lambda s: 0 if s.get("id") in TO_APPENDIX.get(aud, []) else 1)
    o["slides"] = front + body + appx + tail
    o["chapters"] = order
    for s in front:
        if s.get("type") == "cover":
            s["subtitle"] = f"{s.get('subtitle', '')} · {LABEL[aud]}".strip(" ·")
            s.setdefault("summary", HEADLINE[aud])
    o["audience"] = aud
    return o


SUMMARY_IDS = [["dashboard"], ["points"], ["returns", "hold_returns", "cashflow"], ["sensitivity"],
               ["risk_scores", "risk_matrix"], ["ic_qa"]]


def summary_outline(outline: dict) -> dict:
    """IC 보고용 요약본: 표지 + 최대 6장. 고른 장의 장(chapter)만 목차로 남긴다."""
    o = copy.deepcopy(outline)
    by_id = {s.get("id"): s for s in o["slides"]}
    pick = []
    for alts in SUMMARY_IDS:
        s = next((by_id[a] for a in alts if a in by_id), None)
        if s is not None:
            pick.append(s)
    cover = copy.deepcopy(by_id.get("cover")) if "cover" in by_id else None
    if cover:
        cover["subtitle"] = f"{cover.get('subtitle', '')} · IC 요약본".strip(" ·")
    for s in pick:
        if s.get("chapter") == "Appendix":
            s["chapter"] = "IC 질문"
    chapters = []
    for s in pick:
        if s.get("chapter") and s["chapter"] not in chapters:
            chapters.append(s["chapter"])
    o["slides"] = ([cover] if cover else []) + pick
    o["chapters"] = chapters
    o["summary"] = True
    return o
