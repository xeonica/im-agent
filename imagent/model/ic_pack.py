"""투자심의(IC)·대주(lender)용 보조 표 — 모두 이 딜의 Fact 를 그대로 옮기거나 단순 계산한 값.

- ic_qa        : IC 예상 질문 10개와 답변 초안. 답변은 '근거 지표' 값 + 고정 답변 방향(숫자 없음). 빈 지표는 빈칸.
- risk_scores  : 입지·임차인(매출)·시장·인허가·금융 리스크 점수(1 낮음 ~ 5 높음). 기준표는 RULES, 값 없으면 빈칸.
- lender_terms : 대주 관점 지표 — LTV·LTC·DSCR·상환 재원 배수 등.
"""
from __future__ import annotations

from ..facts import Fact

# (질문, 지표 이름, 경로, 답변 방향)
QA_DEV = [
    ("사업이익률이 리스크 대비 충분한가?", "사업이익률", "returns.margin_pct",
     "매출 대비 이익률과 민감도 장의 하방 시나리오를 함께 제시"),
    ("자기자본 수익률은 목표 대비 어떤가?", "자기자본 IRR", "returns.equity_irr_pct",
     "출자자별 배당·우선주 워터폴로 출자자별 수익 차이를 설명"),
    ("분양가(매출 단가)는 주변 시세 대비 적정한가?", "주변 실거래 평당 중위", "market.comps_ppy_median",
     "실거래 사례표와 분양가 가정 근거(HUG 통계)를 대조"),
    ("공사비가 오르면 이익은 얼마나 줄어드나?", "공사비(평당)", "model_inputs.construction_ppy",
     "민감도 표의 공사비 ±시나리오와 확정도급·물가변동 조항으로 대응"),
    ("분양률이 낮아지면 손실이 나는가?", "분양률 가정", "model_inputs.sale_rate_pct",
     "분양률 시나리오와 미분양 시 PF 상환 순서를 제시"),
    ("PF 금리가 오르면 영향은?", "본PF 금리", "model_inputs.pf_rate_pct",
     "금리 민감도와 금리 상한·트렌치 분산 검토 내용을 제시"),
    ("사업 중 추가 자금이 필요한가?", "월 최대 자금 부족", "returns.peak_shortfall",
     "월별 자금 수지와 추가 출자·후순위 약정 계획을 제시"),
    ("토지비는 적정한가?", "토지비 평당가", "cost.land_ppy",
     "토지 매입 사례(같은 용도지역 중위)와 비교"),
    ("인허가·착공 일정은 확실한가?", "착공까지 개월", "model_inputs.months_to_start",
     "고시·지구단위계획 원문과 인허가 단계별 일정, 지연 시 금융비 영향을 제시"),
    ("PF 원리금 상환 재원은 충분한가?", "상환 재원 배수", "finance.repay_cover_x",
     "분양·매각 수입 대비 PF 원금 배수와 상환 순서를 제시"),
]
QA_OP = [
    ("매입 Cap rate 는 시장 대비 적정한가?", "매입 Cap rate", "returns.going_in_cap_pct",
     "매매 사례표와 리서치사 Cap rate 범위로 비교"),
    ("레버리지 IRR 은 목표를 넘는가?", "레버리지 IRR", "returns.levered_irr_pct",
     "보유기간별 IRR 비교와 민감도 장을 함께 제시"),
    ("매각 Cap 이 매입 Cap 보다 높게 잡혔는가?", "매각−매입 Cap 차", "returns.exit_spread_pct",
     "보수적 매각 Cap 가정과 매각 Cap 민감도를 제시"),
    ("공실이 얼마나 늘면 손실인가?", "손익분기 공실률", "returns.breakeven_vacancy_pct",
     "현재 임대율·권역 공실률과 비교해 여유 폭을 설명"),
    ("이자 상환 능력(DSCR)은 충분한가?", "최소 DSCR", "returns.min_dscr",
     "연도별 DSCR 과 대출 약정 기준 비교"),
    ("임대료 가정은 시장 대비 어떤가?", "임대료 가정(원/평/월)", "model_inputs.rent_ppy",
     "리서치사 임대안내문 권역 중앙값과 비교"),
    ("주요 임차인 이탈 위험은?", "최대 임차인 비중", "tenancy.top_tenant_share_pct",
     "만기 분포·롤오버 현금흐름과 갱신 협의 계획을 제시"),
    ("매입가는 주변 매매 사례 대비 어떤가?", "매매 사례 평당 중위", "market.sale_ppy_median",
     "매매 사례 비교표와 평당 매입가를 대조"),
    ("금리가 오르면 배당은?", "대출 금리", "model_inputs.loan_rate_pct",
     "금리 시나리오 표와 고정금리·금리 상한 검토를 제시"),
    ("목표 수익률 기준 최대 매입가는?", "목표 IRR 최대 매입가", "returns.max_price_at_target",
     "목표 IRR 역산 가격과 제안가 차이를 설명"),
]


def _copy(deal, path):
    f = deal.get(path)
    return (Fact.model(f.value, f.unit, [path]) if not f.is_blank else Fact.blank(unit=f.unit, note=f"{path} 빈칸")), f


def ic_questions(deal, kind):
    rows = []
    for i, (q, label, path, ans) in enumerate(QA_OP if kind == "operating" else QA_DEV, 1):
        v, f = _copy(deal, path)
        rows.append({"no": f"Q{i}", "q": q, "metric": f"{label}({f.unit})" if f.unit else label, "value": v, "a": ans})
    deal.set_table("ic_qa", "IC 예상 질문과 답변 초안", [
        {"key": "no", "label": "No", "w": 0.5}, {"key": "q", "label": "예상 질문", "w": 3.0},
        {"key": "metric", "label": "근거 지표", "w": 1.6}, {"key": "value", "label": "이 딜의 값", "w": 1.0},
        {"key": "a", "label": "답변 방향(초안)", "w": 3.4}], rows,
        note="예상 질의·답변은 공통 검토 항목 기준, 근거 값은 본건 사업수지·조사 결과(담당자 확인 필요)")


# 점수 기준: (이하 → 점수) 오름차순. reverse=True 면 값이 클수록 위험이 낮음.
RULES = {
    "station": ("입지", "가까운 역까지 거리", "location.nearest_station_m", [(300, 1), (500, 2), (800, 3), (1200, 4)], False,
                "역 300m 이내 1점 · 500m 2점 · 800m 3점 · 1.2km 4점 · 그 밖 5점"),
    "tenant": ("임차인", "최대 임차인 비중", "tenancy.top_tenant_share_pct", [(20, 1), (35, 2), (50, 3), (70, 4)], False,
               "20% 이하 1점 · 35% 2점 · 50% 3점 · 70% 4점 · 그 밖 5점"),
    "margin": ("매출", "사업이익률", "returns.margin_pct", [(15, 1), (10, 2), (7, 3), (4, 4)], True,
               "15% 이상 1점 · 10% 2점 · 7% 3점 · 4% 4점 · 그 밖 5점"),
    "occupancy": ("시장", "임대율 가정", "model_inputs.occupancy_pct", [(97, 1), (95, 2), (92, 3), (88, 4)], True,
                  "97% 이상 1점 · 95% 2점 · 92% 3점 · 88% 4점 · 그 밖 5점"),
    "sale_rate": ("시장", "분양률 가정", "model_inputs.sale_rate_pct", [(95, 1), (85, 2), (75, 3), (60, 4)], True,
                  "95% 이상 1점 · 85% 2점 · 75% 3점 · 60% 4점 · 그 밖 5점"),
    "dscr": ("금융", "최소 DSCR", "returns.min_dscr", [(1.6, 1), (1.4, 2), (1.2, 3), (1.0, 4)], True,
             "1.6배 이상 1점 · 1.4배 2점 · 1.2배 3점 · 1.0배 4점 · 그 밖 5점"),
    "shortfall": ("금융", "월 최대 자금 부족 ÷ 자기자본", "finance.shortfall_ratio_pct", [(0, 1), (10, 2), (25, 3), (50, 4)], False,
                  "0% 1점 · 10% 2점 · 25% 3점 · 50% 4점 · 그 밖 5점"),
}
KEYS = {"operating": ["station", "tenant", "occupancy", "permit", "dscr"],
        "development": ["station", "margin", "sale_rate", "permit", "shortfall"]}


def _score(v, steps, reverse):
    for th, sc in steps:
        if (v >= th) if reverse else (v <= th):
            return sc
    return 5


def risk_scores(deal, kind):
    rows, scores = [], []
    for k in KEYS[kind]:
        if k == "permit":
            rows.append(_permit_row(deal, kind))
            if rows[-1]["score"].value is not None:
                scores.append(rows[-1]["score"].value)
            continue
        cat, label, path, steps, rev, rule = RULES[k]
        if kind == "development" and k == "sale_rate" and deal.get(path).is_blank:
            cat, label, path, steps, rev, rule = RULES["occupancy"]
        v, f = _copy(deal, path)
        sc = None if f.is_blank else _score(float(f.value), steps, rev)
        if sc is not None:
            scores.append(sc)
        rows.append({"cat": cat, "metric": f"{label}({f.unit})" if f.unit else label, "value": v,
                     "score": Fact.model(sc, "점", [path]) if sc is not None else Fact.blank(unit="점", note=f"{path} 빈칸"),
                     "rule": rule})
    avg = round(sum(scores) / len(scores), 1) if scores else None
    deal.set("risk.score_avg", Fact.model(avg, "점", ["tables.risk_scores"]) if avg is not None
             else Fact.blank(unit="점", note="점수 낼 지표 없음"))
    deal.set("risk.score_count", Fact.model(len(scores), "개", ["tables.risk_scores"]))
    deal.set_table("risk_scores", "리스크 점수표(1 낮음 ~ 5 높음)", [
        {"key": "cat", "label": "구분", "w": 0.9}, {"key": "metric", "label": "지표", "w": 2.0},
        {"key": "value", "label": "이 딜의 값", "w": 1.0}, {"key": "score", "label": "점수", "w": 0.7},
        {"key": "rule", "label": "기준", "w": 3.6}], rows, note="기준은 검토용 예시 기준(확인 필요)")


def _permit_row(deal, kind):
    """인허가: 위반건축물 표시(건축물대장) 또는 정비계획 고시 확인 여부로 점수."""
    viol = deal.get("building.violation")
    if not viol.is_blank:
        sc = 5 if viol.value else 1
        return {"cat": "인허가", "metric": "위반건축물 표시", "value": Fact.model(viol.value, None, ["building.violation"]),
                "score": Fact.model(sc, "점", ["building.violation"]), "rule": "위반건축물 표시 있음 5점 · 없음 1점"}
    if kind == "development":
        n = deal.get("planning.far_max_pct")
        sc = 2 if not n.is_blank else 4
        return {"cat": "인허가", "metric": "고시 상한 용적률 확인(%)", "value": _copy(deal, "planning.far_max_pct")[0],
                "score": Fact.model(sc, "점", ["planning.far_max_pct"]), "rule": "정비계획·지구단위 고시 확인 2점 · 미확인 4점"}
    return {"cat": "인허가", "metric": "위반건축물 표시", "value": Fact.blank(note="건축물대장 확인 필요"),
            "score": Fact.blank(unit="점", note="건축물대장 확인 필요"), "rule": "위반건축물 표시 있음 5점 · 없음 1점"}


def lender_terms(deal, kind):
    """대주 관점 지표. 개발: LTC = 본PF ÷ 총사업비, 분양·매각가치 대비 LTV, 상환 재원 배수. 실물: LTV·DSCR·Debt Yield."""
    m = lambda v, u, ins, nd=2: Fact.model(None if v is None else round(v, nd), u, ins)
    if kind == "development":
        pf, tdc, rev = deal.val("funding.pf_a"), deal.val("cost.tdc"), deal.val("revenue.total")
        sale = deal.val("revenue.sale")
        noi = deal.val("revenue.op_noi") or 0
        has_op = isinstance(noi, (int, float)) and abs(noi) > 1e-9
        sale_p = "revenue.sale" if isinstance(sale, (int, float)) else "revenue.total"
        sale = sale if isinstance(sale, (int, float)) else rev
        pfb = deal.val("funding.pf_b") or 0
        debt = (pf or 0) + pfb if pf is not None else None
        ins = ["funding.pf_a", "funding.pf_b"]
        deal.set("finance.pf_total", m(debt, "억원", ins))
        deal.set("finance.ltc_pct", m(debt / tdc * 100 if debt and tdc else None, "%", ins + ["cost.tdc"]))
        deal.set("finance.ltv_value_pct", m(debt / sale * 100 if debt and sale else None, "%", ins + [sale_p]))
        deal.set("finance.repay_cover_x", m(rev / debt if debt and rev else None, "배", ins + ["revenue.total"], 2))
        sf, eq = deal.val("returns.peak_shortfall"), deal.val("funding.equity")
        deal.set("finance.shortfall_ratio_pct", m(sf / eq * 100 if sf is not None and eq else None, "%",
                                                  ["returns.peak_shortfall", "funding.equity"], 1))
        rows = [("본PF 합계(억원)", "finance.pf_total"), ("LTC(본PF ÷ 총사업비, %)", "finance.ltc_pct"),
                ("LTV(본PF ÷ 매각수입, %)" if has_op else "LTV(본PF ÷ 총수입, %)", "finance.ltv_value_pct"),
                ("상환 재원 배수(총수입(매각+운영 NOI) ÷ 본PF, 배)" if has_op else "상환 재원 배수(총수입 ÷ 본PF, 배)",
                 "finance.repay_cover_x"),
                ("본PF 금리(%)", "model_inputs.pf_rate_pct"), ("자기자본(억원)", "funding.equity"),
                ("월 최대 자금 부족(억원)", "returns.peak_shortfall")]
    else:
        rows = [("대출금(억원)", "finance.loan"), ("LTV(%)", "model_inputs.ltv_pct"), ("대출 금리(%)", "model_inputs.loan_rate_pct"),
                ("최소 DSCR(배)", "returns.min_dscr"), ("평균 DSCR(배)", "returns.avg_dscr"),
                ("Debt Yield(%)", "returns.debt_yield_pct"), ("매각 시 대출 잔액(억원)", "finance.loan_balance_exit"),
                ("손익분기 공실률(%)", "returns.breakeven_vacancy_pct")]
    deal.set_table("lender_terms", "대주 관점 지표", [{"key": "item", "label": "지표", "w": 2.6},
                   {"key": "value", "label": "값", "w": 1.0, "fmt": ",.2f"}],
                   [{"item": lab, "value": _copy(deal, p)[0]} for lab, p in rows])


def build(deal, kind):
    lender_terms(deal, kind)
    ic_questions(deal, kind)
    risk_scores(deal, kind)
