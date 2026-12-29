"""딜 목적별 IM 구성(audience)과 IC 요약본.

같은 딜·같은 숫자로 목적에 맞게 장을 고르고(빼기·부록), 순서·분량·앞세울 숫자를 바꾼다.
숫자 대조는 그대로 통과해야 한다. 구성은 공개된 국내 IM 의 목적별 목차 흐름을 참고한 분석 기본값이다.
- full    : 기본 목차(모든 장)
- equity  : 출자자 투자제안서 — 자산·임대차·운영실적·입지와 투자구조·배당·IRR·민감도를 앞으로, 내부 점검 장은 뺌
- lender  : 대주용 대출 IM — 대출 조건·담보·사업수지·상환 재원·하방 시나리오 중심, 출자자 수익 장(워터폴·업사이드 등)은 뺌
- forward : 선매입 IM — 인허가·추진 일정·건축 계획·운영 개시 시점 수익 중심, 토지 입찰·출자자 배당 장은 뺌
- ic      : 내부 투자심의 요약 — 핵심 10장 안팎(조건·수익·민감도·리스크 점수·예상 질문), 나머지 본문은 뺌
summary_outline(): IC 보고용 5~6장 요약본(표지 + 개요 + 수익 + 민감도 + 리스크 점수 + IC 질문)
"""
from __future__ import annotations

import copy

LABEL = {"full": "", "equity": "출자자용", "lender": "대주용", "forward": "선매입용", "ic": "투자심의용"}
FRONT = ("cover", "disclaimer", "toc")
INTERNAL = ["ic_qa", "checks", "review", "dd_checklist"]          # 내부 점검 장(외부 배포본에서 뺌)

# 앞으로 당길 장(chapter) 순서 — 목차에 있는 이름만 쓰고, 나머지는 원래 순서대로 뒤에 붙는다.
CHAPTER_ORDER = {
    "equity": ["투자 요약", "투자 하이라이트", "투자 대상 부동산", "사업·입지", "투자구조", "자금 조달·투자구조",
               "투자 구조·재원", "수익성 분석", "성과·리스크", "운용 전략"],
    "lender": ["투자 요약", "투자 하이라이트", "자금 조달·투자구조", "투자 구조·재원", "사업비", "사업수지", "수익성 분석",
               "투자 대상 부동산", "사업·입지", "성과·리스크", "리스크 요인"],
    "forward": ["투자 요약", "투자 하이라이트", "도시계획·추진 현황", "건축 계획", "투자 대상 부동산", "사업·입지",
                "수익성 분석", "사업수지", "시장 분석"],
    "ic": ["투자 요약", "투자 하이라이트", "성과·리스크", "리스크 요인", "투자 개요", "수익성 분석"],
}
# 장 안에서 맨 앞으로 올릴 슬라이드
LEAD = {
    "equity": ["tenancy", "stacking", "hotel_perf", "equity", "pref_waterfall", "hold_returns", "exit", "returns"],
    "lender": ["lender_terms", "pf_tranches", "sources_uses", "capital_stack", "phase_funding", "refi",
               "sale_downside", "exit_sens", "sensitivity"],
    "forward": ["permits", "schedule", "progress", "notice", "building", "scale_review", "scale_massing", "scale_plans", "floor_program", "buildings", "site",
                "cashflow", "exit"],
    "ic": ["risk_scores", "risk_matrix", "sensitivity"],
}
# 대주용은 본문 25장 안팎: 세부 근거 장은 부록으로 보낸다.
LENDER_APPX = ["equity", "structure", "parties", "tenant_financials", "tic_detail", "cost_estimate", "land_comps",
               "acq_tax", "estimates", "fs_cf_is", "vat_schedule", "notice_candidates", "notice_detail", "comps_list", "rate_scenarios",
               "comps_map", "access", "nearby_plans", "opex_detail", "scenarios", "stacking", "rollover", "leasing_costs",
               "hotel_perf", "uses", "lease_market", "scale_review", "scale_massing", "scale_plans"]
TO_APPENDIX = {"lender": LENDER_APPX, "equity": ["lender_terms", "pf_tranches"], "forward": ["lender_terms", "pf_tranches"]}
FROM_APPENDIX = {"ic": ["ic_qa"]}
# 목적에 맞지 않아 빼는 장
DROP = {
    "lender": INTERNAL + ["pref_waterfall", "promote", "upside", "hold_compare", "irr_dist", "after_tax", "return_bridge",
                          "photo_compare", "green_certs", "monthly_cf", "rent_path", "pct_rent", "judgement", "strategy",
                          "land_bid", "floor_program", "fs_bs", "tic_detail_2", "news", "location", "summary_returns",
                          "hold_returns", "returns"],
    "equity": INTERNAL,
    "forward": INTERNAL + ["land_bid", "land_comps", "acq_tax", "pref_waterfall", "promote", "tic_detail_2", "fs_bs",
                           "irr_dist", "monthly_cf"],
    "ic": [],
}
# 투자심의 요약: 본문에 남길 장(없는 id 는 무시). 나머지 본문은 빼고 근거 부록만 남긴다.
IC_BODY = ["points", "dashboard", "termsheet", "summary_returns", "pnl_summary", "sources_uses", "lender_terms",
           "cashflow", "returns", "sensitivity", "tornado", "sale_downside", "risk_scores", "risk_matrix", "ic_qa"]
IC_APPX = ["assumptions", "assumptions_full", "estimates", "key_sources", "sources"]
HEADLINE = {
    "equity": "출자자 관점: 자산·임대차와 자기자본 수익률·배당·회수 시점 중심으로 구성",
    "lender": "대주 관점: 담보가치 대비 대출(LTV·LTC)·상환 재원·하방 시나리오 중심으로 구성",
    "forward": "선매입 관점: 인허가·추진 일정·건축 계획과 운영 개시 시점 수익 중심으로 구성",
    "ic": "투자심의 관점: 핵심 조건·수익·민감도·리스크 점수·예상 질문 중심으로 구성",
}
# 개요(dashboard) 장 헤드라인을 목적에 맞는 숫자로 바꾼다. (목적, 실물/개발)
KPI_HEADLINE = {
    ("lender", "op"): "대출 {finance.loan}억원 · LTV {model_inputs.ltv_pct}% · 최저 DSCR {returns.min_dscr:.2f}배 · "
                      "Debt Yield {returns.debt_yield_pct}%",
    ("lender", "dev"): "본PF {finance.pf_total}억원 · LTC {finance.ltc_pct}% · 상환 재원 배수 {finance.repay_cover_x:.2f}배",
    ("equity", "op"): "자기자본 {finance.equity}억원 · 자기자본 IRR {returns.levered_irr_pct}% · "
                      "지분 배수 {returns.equity_multiple:.2f}배 · 평균 배당률 {returns.avg_coc_pct}%",
    ("equity", "dev"): "자기자본 {funding.equity}억원 · 자기자본 IRR {returns.equity_irr_pct}% · 지분 배수 {returns.equity_multiple:.2f}배",
    ("forward", "op"): "매입가 {cost.purchase_price}억원 · 1년차 NOI {revenue.noi_y1}억원 · Going-in Cap {returns.going_in_cap_pct}%",
    ("forward", "dev"): "총사업비 {cost.tdc}억원 · 총수입 {revenue.total}억원 · 사업이익 {returns.profit}억원",
}
DEV_IDS = {"pnl_summary", "revenue", "revenue_sale", "revenue_senior", "cost", "pricing", "notice"}


def kind_of(outline: dict) -> str:
    return "dev" if any(s.get("id") in DEV_IDS for s in outline.get("slides", [])) else "op"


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
    kind = kind_of(o)
    drop = set(DROP.get(aud, []))
    if aud == "ic":
        keep = set(IC_BODY) | set(IC_APPX) | set(FROM_APPENDIX["ic"])
        drop |= {s.get("id") for s in o["slides"] if s.get("type") not in FRONT + ("contact",) and s.get("id") not in keep}
    slides = [s for s in o["slides"] if s.get("id") not in drop]
    used = {s.get("chapter") for s in slides}
    order = [c for c in order if c in used or c == "Appendix"]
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
    head = KPI_HEADLINE.get((aud, kind))
    for s in o["slides"]:
        if head and s.get("id") == "dashboard":
            s["headline"] = head
    o["audience"] = aud
    o["dropped"] = sorted(i for i in drop if i)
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
