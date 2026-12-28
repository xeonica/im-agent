"""투자 구조도(리츠·펀드·PFV): 투자자 → 투자기구 → 자산, 왼쪽 대주, 오른쪽 운용·관리 주체.

투자기구는 assumptions.vehicle(reits·fund·pfv 또는 리츠·펀드·PFV)로 고른다.
넣지 않으면 개발 = PFV, 실물 = 부동산펀드를 기본으로 쓴다(검토 메모에 '확인 필요').
구조도의 금액은 모두 모델·가정 경로를 그대로 쓴다(숫자 대조 대상).
"""
from __future__ import annotations

from ..facts import Fact

ALIASES = {"reits": "reits", "리츠": "reits", "reit": "reits", "fund": "fund", "펀드": "fund",
           "부동산펀드": "fund", "pfv": "pfv", "PFV": "pfv"}

VEHICLES = {
    "pfv": {"label": "PFV(프로젝트금융투자회사)", "law": "조세특례제한법 제104조의31 명목회사",
            "investor": "출자자", "services": [
                ("자산관리회사(AMC)", "PFV 업무 위탁", "위탁"),
                ("자금관리 사무수탁", "자금 집행·관리", "자금관리"),
                ("시공사", "도급·책임준공", "도급")]},
    "fund": {"label": "부동산집합투자기구(펀드)", "law": "자본시장법 부동산펀드",
             "investor": "수익자", "services": [
                 ("집합투자업자(자산운용사)", "운용 지시", "운용"),
                 ("신탁업자(수탁)", "자산 보관·관리", "보관"),
                 ("일반사무관리회사", "기준가·회계", "사무"),
                 ("PM·FM", "임대·시설 관리", "관리")]},
    "reits": {"label": "위탁관리 부동산투자회사(리츠)", "law": "부동산투자회사법",
              "investor": "주주", "services": [
                  ("자산관리회사(AMC)", "자산 운용 위탁", "위탁"),
                  ("자산보관기관", "자산 보관", "보관"),
                  ("일반사무수탁", "운영·회계 사무", "사무"),
                  ("PM·FM", "임대·시설 관리", "관리")]},
}


def _pick(deal, kind):
    v = deal.val("assumptions.vehicle")
    key = ALIASES.get(str(v).strip()) if v is not None else None
    if key:
        return key, False
    return ("pfv" if kind == "development" else "fund"), True


def _exists(deal, path):
    f = deal.get(path)
    return f.value is not None or not str(f.note or "").startswith(("경로 없음", "Fact 가 아님"))


def build(deal, kind):
    key, dflt = _pick(deal, kind)
    vz = VEHICLES[key]
    rows = []

    def add(role, name, detail="", link=""):
        rows.append({"role": role, "name": name, "detail": detail, "link": link})

    eq = next((p for p in ("funding.equity", "finance.equity", "model_inputs.equity") if _exists(deal, p)), None)
    eq_link = f"출자 {{{eq}}}억원" if eq else "출자"
    if deal.has("structure.pref_equity_pct"):
        add("investor", f"우선 {vz['investor']}", "자기자본의 {structure.pref_equity_pct}% · 우선수익 연 {structure.pref_return_pct}%", eq_link)
        add("investor", f"보통 {vz['investor']}", "잔여 지분 · 잔여이익", "")
    else:
        add("investor", vz["investor"], "자기자본", eq_link)

    if _exists(deal, "funding.pf_a"):
        if _exists(deal, "funding.bridge_senior"):
            add("lender", "브릿지론 대주", "선순위 {funding.bridge_senior}억원 · 후순위 {funding.bridge_sub}억원", "대출 → 본PF 로 상환")
        add("lender", "본PF 대주", "Tr.A {funding.pf_a}억원 · Tr.B {funding.pf_b}억원", "대출")
    elif _exists(deal, "model_inputs.pf_loan"):
        add("lender", "본PF 대주", "대출 {model_inputs.pf_loan}억원", "대출")
    elif _exists(deal, "finance.loan"):
        rate = " · 금리 {model_inputs.loan_rate_pct}%" if _exists(deal, "model_inputs.loan_rate_pct") else ""
        add("lender", "선순위 대주", "대출 {finance.loan}억원" + rate, "대출")

    tdc = "총사업비 {cost.tdc}억원" if _exists(deal, "cost.tdc") else ""
    add("vehicle", vz["label"], (tdc + " · " if tdc else "") + vz["law"])

    for name, detail, link in vz["services"]:
        if name == "시공사" and deal.has("parties.contractor"):
            name = "시공사 {parties.contractor}"
        add("service", name, detail, link)
    if kind == "operating" and deal.has("parties.tenant"):
        add("service", "주요 임차인 {parties.tenant}", "임대차", "임대")

    if kind == "development":
        det = "대상지 {site.parcels_area_m2}㎡" if _exists(deal, "site.parcels_area_m2") else "대상지"
        if _exists(deal, "revenue.resi"):
            det += (" · 분양수입 주거 {revenue.resi}억원 · 비주거 "
                    + ("{revenue.nonres_all}" if _exists(deal, "revenue.nonres_all") else "{revenue.comm}") + "억원")
        add("asset", "개발 사업", det, "개발·분양/매각")
    else:
        det = "매입가 {cost.purchase_price}억원" + (" · 보증금 {finance.deposits}억원" if _exists(deal, "finance.deposits") else "")
        add("asset", "대상 자산", det, "매입·보유")

    deal.set_table("vehicle_chart", "투자 구조도", [
        {"key": "role", "label": "역할"}, {"key": "name", "label": "주체"},
        {"key": "detail", "label": "내용"}, {"key": "link", "label": "관계"}], rows)
    deal.set("structure.vehicle", Fact.model(vz["label"], None, ["assumptions.vehicle"] if not dflt else ["model.vehicle"],
                                             "기본값 — 확인 필요(assumptions.vehicle 로 리츠·펀드·PFV 선택)" if dflt else None))
    if dflt:
        deal.review.append({"kind": "확인", "path": "structure.vehicle",
                            "reason": f"투자기구를 기본값 '{vz['label']}' 로 그림 — 리츠·펀드·PFV 중 실제 구조 확인 필요"})
