"""주택개발 PFV(공동주택 + 근생 분양) — 사용자 제공 '주택개발' 엑셀의 계산 순서.
분양률 일정 × 계약금·중도금·잔금, 85㎡ 초과·근생 건물분 VAT 차감, 시공사 분양불, 분양보증·중도금 이자, 학교용지부담금.
엔진은 pfv_dev, 딜 연결은 pfv_runner."""
from __future__ import annotations

from ..facts import Fact
from . import pfv_runner as R
from .pfv_runner import _mf

NAME, KIND = "housing_pfv", "housing"
SPEC = dict(R.COMMON)
SPEC.update(dict([
    R.A("units_small", "세대", "85㎡ 이하 분양 세대수", "planning.units_sale_small"),
    R.A("area_small_m2", "㎡", "85㎡ 이하 세대당 공급면적"),
    R.A("price_small_ppy", "만원/평", "85㎡ 이하 분양가(공급평당)", "planning.notice_sale_ppy"),
    R.A("units_large", "세대", "85㎡ 초과 분양 세대수", "planning.units_sale_large"),
    R.A("area_large_m2", "㎡", "85㎡ 초과 세대당 공급면적"),
    R.A("price_large_ppy", "만원/평", "85㎡ 초과 분양가(공급평당, VAT 포함)", "planning.notice_sale_ppy"),
    R.A("comm_area_py", "평", "근린생활시설 분양(계약)면적"),
    R.A("comm_price_ppy", "만원/평", "근생 분양가(계약평당, VAT 포함)"),
    R.A("resi_sale_rev", "억원", "공동주택 분양수입 합계(단가×면적 대신, VAT 구분 없음)", "planning.rev_resi_sale_100m"),
    R.A("other_sale_rev", "억원", "비주거(오피스텔·업무·판매) 분양수입 합계(근생과 같은 일정, VAT 구분 없음)", "planning.rev_nonres_100m"),
    R.A("rental_sale_rev", "억원", "임대주택 매각 수입(임대 후 분양·지자체 매각, 청산월 일괄)", "planning.rev_rental_100m"),
    R.A("sale_start_month", "개월", "토지 취득 → 공동주택 분양 시작 개월 수"),
    R.A("sale_months", "개월", "공동주택 분양 기간"),
    R.A("sale_rate_pct", "%", "최종 분양률"),
    R.A("comm_sale_start_month", "개월", "토지 취득 → 근생 분양 시작(비우면 준공 3개월 전)"),
    R.A("comm_sale_months", "개월", "근생 분양 기간(비우면 4개월)"),
    R.A("deposit_pct", "%", "계약금 비율"),
    R.A("middle_pct", "%", "중도금 비율(합계)"),
    R.A("middle_count", "회", "중도금 회차 수"),
    R.A("middle_months", "개월", "중도금 회차별 납부 월(분양 시작 후 개월, 쉼표 구분 — 비우면 균등 간격)"),
    R.A("contractor_deferred_pct", "%", "공사비 중 시공사 분양불 비율"),
    R.A("pf_sweep_pct", "%", "분양대금 중 본PF 중도 상환 비율(시공사 분양불을 뺀 입금액 대비, 매월 상환 — 비우면 청산 때 일시 상환)"),
    R.A("ad_pct", "%", "광고선전비 ÷ 분양수입"),
    R.A("agency_pct", "%", "분양대행 수수료 ÷ 공동주택 분양수입"),
    R.A("mh_cost", "억원", "모델하우스 임차·건설·운영 합계"),
    R.A("mid_loan_rate_pct", "%", "중도금 대출 금리(이자후불제, 시행사 부담)"),
    R.A("unsold_discount_pct", "%", "미분양분 할인율(분양률 밖 몫을 청산월에 할인 매각, 비우면 매각 안 함)"),
    R.A("move_in_cost", "억원", "입주관리비(입주지원·사전점검·관리비 예치 등, 준공 월)"),
    R.A("balcony_rev", "억원", "발코니 확장 매출(VAT 차감 후, 잔금 월 일괄)"),
]))
OPTIONAL = R.COMMON_OPTIONAL | {"resi_sale_rev", "units_large", "area_large_m2", "price_large_ppy", "comm_area_py", "comm_price_ppy",
                                "comm_sale_start_month", "comm_sale_months", "middle_count", "middle_months", "contractor_deferred_pct", "pf_sweep_pct",
                                "ad_pct", "agency_pct", "mh_cost", "mid_loan_rate_pct", "unsold_discount_pct",
                                "other_sale_rev", "rental_sale_rev", "move_in_cost", "balcony_rev"}
EXTRA = [("resi_rev", "revenue.resi", "억원", 2), ("comm_rev", "revenue.comm", "억원", 2),
         ("vat_collected", "revenue.vat_deducted", "억원", 2), ("unsold_rev", "revenue.unsold_sale", "억원", 2),
         ("other_rev", "revenue.nonres", "억원", 2), ("rental_rev", "revenue.rental_sale", "억원", 2),
         ("nonres_all", "revenue.nonres_all", "억원", 2), ("balcony_rev", "revenue.balcony", "억원", 2)]


def run(deal):
    from . import recon_charge
    res = R.run(deal, NAME, KIND, SPEC, OPTIONAL, EXTRA, [
        {"layer": "사업", "name": "공동주택 분양", "detail": "분양수입 {revenue.resi}억원"},
        {"layer": "사업", "name": "근린생활시설 분양", "detail": "분양수입 {revenue.comm}억원"},
        {"layer": "사업", "name": "비주거·임대주택 매각", "detail": "오피스텔·판매 {revenue.nonres}억원 · 임대주택 {revenue.rental_sale}억원"}])
    recon_charge.apply(deal)       # 재건축 사업이면 조합원 부담금 표(사업수지 밖)
    return res


def sensitivity(deal, base):
    price = ["price_small_ppy", "price_large_ppy", "comm_price_ppy"]
    R.sensitivity(deal, base, NAME, [
        ("기본안", {}), ("분양가 -10%", {k: 0.9 for k in price}), ("분양가 -5%", {k: 0.95 for k in price}),
        ("분양률 -10%p", {"sale_rate_pct": ("+", -10)}), ("공사비 +5%", {"construction_ppy": 1.05}),
        ("공사비 +10%", {"construction_ppy": 1.10}), ("공기 +6개월", {"construction_months": ("+", 6)}),
        ("금리 +1%p", {"pf_rate_pct": ("+", 1.0), "bridge_rate_pct": ("+", 1.0)})],
        grid=(("분양가", price, [0.0, -0.05, -0.10, -0.15]), ("분양률", ["sale_rate_pct"], [0.0, -0.05, -0.10, -0.20])))
    sale_downside(deal, base)


BEP_TOL = 0.05      # 손익분기 분양률 탐색 오차(%p) — 계산 정밀도일 뿐 가정값 아님


def _bep(p, kind):
    """사업이익이 0 이 되는 분양률(%). 100%에서도 손실이면 None, 0%에서도 이익이면 0."""
    from . import pfv_dev
    f = lambda s: pfv_dev.compute(dict(p, sale_rate_pct=s), kind)["profit"]  # noqa: E731
    if f(100.0) < 0:
        return None
    if f(0.0) >= 0:
        return 0.0
    lo, hi = 0.0, 100.0
    while hi - lo > BEP_TOL:
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if f(mid) >= 0 else (mid, hi)
    return round(hi, 1)


def sale_downside(deal, base, name=NAME):
    """분양률 하방: HUG 지역별 초기분양률을 그대로 넣어 다시 계산 + 손익분기 분양률."""
    from . import pfv_dev
    from ..estimate.estimator import bench
    if base.get("result") is None:
        return
    p, kind = base["params"], base["kind"]
    src = f"model.{name}"
    from ..estimate.estimator import hug_initial
    hug = {k: v[0] for k, v in hug_initial().items()}
    cases = [("기준(모델 가정)", p["sale_rate_pct"])]
    cur = deal.get("market.hug_initial_region").value
    for reg in ("서울", "수도권", "전국"):
        if reg != cur and hug.get(reg) is not None:
            cases.append((f"HUG {reg} 초기분양률", hug[reg]))
    low = min(hug.items(), key=lambda kv: kv[1])
    cases.append((f"HUG 최저 지역({low[0]}) 초기분양률", low[1]))
    bep = _bep(p, kind)
    if bep is not None:
        cases.append(("손익분기 분양률", bep))
    rows = []
    full = pfv_dev.compute(dict(p, sale_rate_pct=100.0), kind)["revenue"]
    for label, s in cases:
        r = pfv_dev.compute(dict(p, sale_rate_pct=s), kind)
        # PF 상환: 분양대금 전부를 PF(Tr.A·B·C) 상환에 먼저 쓴다고 보고(분석 기본값) 남는 대출과 미분양 물건 대비 LTV
        pf = r["pf_a"] + r["pf_b_total"] + (r.get("pf_c") or 0)
        left = max(0.0, pf - r["revenue"])
        unsold = max(0.0, full - r["revenue"])
        rows.append({"case": label, "rate": _mf(s, "%", 1, src), "profit": _mf(r["profit"], src=src),
                     "margin": _mf(r["margin_pct"], "%", src=src), "eq_irr": _mf(r["equity_irr_pct"], "%", src=src),
                     "short": _mf(r["peak_shortfall"], src=src), "pf_left": _mf(left, src=src),
                     "ltv": _mf(left / unsold * 100 if unsold > 1e-6 and left > 0 else None if left > 0 else 0.0, "%", src=src)})
    deal.set_table("sale_downside", "분양률 하방 시나리오", [
        {"key": "case", "label": "시나리오", "w": 2.0}, {"key": "rate", "label": "분양률(%)", "fmt": ".1f"},
        {"key": "profit", "label": "사업이익(억원)", "fmt": ",.1f"}, {"key": "margin", "label": "이익률(%)", "fmt": ".1f"},
        {"key": "eq_irr", "label": "자기자본 IRR(%)", "fmt": ".1f"},
        {"key": "short", "label": "최대 자금부족(억원)", "fmt": ",.1f"},
        {"key": "pf_left", "label": "PF 미상환(억원)", "fmt": ",.1f"}, {"key": "ltv", "label": "미분양 LTV(%)", "fmt": ".1f"}],
        rows, unit="억원, %",
        note="HUG 2026년 2분기 지역별 초기분양률(분양개시 후 6개월)을 최종 분양률로 넣어 다시 계산. 미분양분 할인매각은 입력이 있을 때만 반영. "
             "PF 미상환 = 본PF(Tr.A·B·C) − 분양대금(분양대금 전부를 PF 상환에 먼저 쓴다고 본 분석 기본값, 실제는 대주 약정의 상환 비율), "
             "미분양 LTV = PF 미상환 ÷ 미분양 물건 분양가")
    deal.set("returns.bep_sale_rate_pct", Fact.model(bep, "%", [src], "사업이익이 0 이 되는 분양률") if bep is not None
             else Fact.blank("%", "분양률 100%에서도 손실"))
    deal.set("returns.bep_sale_margin_pp", Fact.model(None if bep is None else round(p["sale_rate_pct"] - bep, 1), "%p",
                                                      [src, "model_inputs.sale_rate_pct"], "가정 분양률 − 손익분기 분양률")
             if bep is not None else Fact.blank("%p", "손익분기 분양률 없음"))
