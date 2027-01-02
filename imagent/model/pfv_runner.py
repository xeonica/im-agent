"""개발 PFV 엔진(pfv_dev)을 딜에 연결: 입력 읽기 → 계산 → Fact·표 쓰기 → 민감도.
housing_pfv · datacenter_dev · office_dev 세 모듈이 이걸 쓰고, 입력 정의(SPEC)와 수익 방식(kind)만 다르다."""
from __future__ import annotations

from ..facts import Fact
from .inputs import Inputs
from . import pfv_dev, krtax, scurve, fin_statements


def A(name, unit, desc, *fallback):
    """입력 경로: 사용자 가정 → 수집·고시값 → 추정값(imagent.estimate, 확인 필요) 순."""
    return name, ([f"assumptions.{name}", *fallback, f"estimates.{name}"], unit, desc)


COMMON = dict([
    A("site_area_m2", "㎡", "사업 대지면적(고시 획지면적 → 정비구역 순대지 필지 합 근사 → 필지 합)", "planning.lot_area_m2",
      "site.zone_net_area_m2", "site.parcels_area_m2"),
    A("far_pct", "%", "적용 용적률(연면적 직접 입력 시 생략)", "planning.far_max_pct"),
    A("below_ratio_pct", "%", "지하·용적률 제외 연면적 ÷ 지상 연면적(연면적 직접 입력 시 생략)"),
    A("gfa_total_m2", "㎡", "공사비 산정 연면적(지상+지하) 직접 입력(고시 민감도표 역산값이 있으면 그 값)", "planning.notice_gfa_total_m2"),
    A("gfa_above_m2", "㎡", "용적률 산정 연면적(지상) 직접 입력"),
    A("land_cost", "억원", "토지비(매입가 — 없으면 토지 실거래, 그다음 고시 종전자산 추정액)"),
    A("acq_tax_pct", "%", "토지 취득세 등 세율(PFV 중과배제 4.6%, 과밀억제권역 중과 9.4% — 확인 필요)"),
    A("acq_tax_relief_pct", "%", "취득세 감면율(예: 적격 현물출자·공원부지)"),
    A("land_price_krw_m2", "원/㎡", "토지 공시지가(보유세·부가세 안분용)"),
    A("land_price_growth_pct", "%", "공시지가 연 상승률"),
    A("bldg_std_price_krw_m2", "원/㎡", "건물 기준시가(㎡당, 분양가 부가세 안분용 — 비우면 기준 엑셀 값 2,419,990원)"),
    A("start_date", None, "토지 취득(사업 시작) 월 YYYY-MM — 보유세 납부월 계산용"),
    A("months_to_start", "개월", "토지 취득 → 착공 개월 수"),
    A("permit_done_month", "개월", "토지 취득 → 인허가 완료 개월 수(없으면 착공월)"),
    A("construction_months", "개월", "공사기간"),
    A("months_after_completion", "개월", "준공 → 청산(매각) 개월 수"),
    A("floors_above", "층", "지상 층수(공사기간 산정공식용)", "planning.floors_above"),
    A("floors_below", "층", "지하 층수(공사기간 산정공식용)", "planning.floors_below"),
    A("construction_ppy", "만원/평", "공사비(연면적 평당 — 정비계획 고시 공사비 평균단가가 있으면 그 값)", "planning.notice_build_ppy"),
    A("contingency_pct", "%", "공사 예비비 ÷ 공사비"),
    A("design_ppy", "만원/평", "설계·감리비(지상 연면적 평당)"),
    A("permit_cost", "억원", "인허가·영향평가 용역 합계"),
    A("advisory_cost", "억원", "타당성·법률·회계 자문 합계"),
    A("amc_fee_pct", "%", "AMC 매입보수 ÷ 총사업비(금융비 제외)"),
    A("levies", "억원", "각종 부담금(광역교통·상하수도·과밀 등) 합계"),
    A("art_cost", "억원", "미술작품 설치비"),
    A("admin_monthly", "억원", "관리운영비(월, PMC·AMC·자금관리·회계·세무)"),
    A("overcrowded_zone", None, "과밀억제권역 여부(true/false) — 비주택 보존등기 중과"),
    A("equity", "억원", "자기자본 — 출자자 A"),
    A("equity_b", "억원", "자기자본 — 출자자 B"),
    A("equity_c", "억원", "자기자본 — 출자자 C"),
    A("profit_share_a", "%", "출자자 A 이익배분 비율"),
    A("profit_share_b", "%", "출자자 B 이익배분 비율"),
    A("profit_share_c", "%", "출자자 C 이익배분 비율"),
    A("trust_fee_pct", "%", "담보신탁 수수료 ÷ 토지비"),
    A("mgmt_trust_fee_pct", "%", "관리형·책임준공형 토지신탁 수수료 ÷ 매출(착공~청산 균등)"),
    A("cost_escalation_pct", "%", "공사비 물가상승률(연, 기성 월까지 복리)"),
    A("compensation_cost", "억원", "보상비(토지·지장물, 착공 전 균등)"),
    A("eviction_cost", "억원", "명도·이주비(착공 전 균등)"),
    A("demolition_cost", "억원", "철거공사비(기존 건축물 철거, 착공 전 균등)"),
    A("public_contribution_cost", "억원", "공공기여·기부채납 비용(공사기간 균등)"),
    ("other_dev_cost", (["assumptions.other_dev_cost", "estimates.other_dev_cost"], "억원",
                        "기타 사업비(항목 미상, 공사기간 균등) — 비우면 고시 총지출이 있을 때 그 차액으로 자동 산정")),
    A("bridge_senior", "억원", "브릿지론 선순위(후순위는 부족분으로 자동 산정)"),
    A("bridge_rate_pct", "%", "브릿지론 금리(연)"),
    A("bridge_fee_pct", "%", "브릿지론 수수료(기간 전체)"),
    A("pf_a", "억원", "본PF Tranche A(착공 시 일시 인출)"),
    A("pf_rate_pct", "%", "본PF 금리(연)"),
    A("pf_fee_pct", "%", "본PF 취급수수료 ÷ Tr.A"),
    A("pf_b_limit", "억원", "본PF Tranche B 한도(부족분 인출, 비우면 한도 없음)"),
    A("pf_b_rate_pct", "%", "본PF Tranche B 금리(비우면 Tr.A 금리)"),
    A("pf_c", "억원", "본PF Tranche C 후순위(착공 시 인출, 청산 때 Tr.A·B 다음 상환, 비우면 미반영)"),
    A("pf_c_rate_pct", "%", "본PF Tranche C 금리(연)"),
    A("pf_c_fee_pct", "%", "본PF Tranche C 취급수수료 ÷ Tr.C"),
    A("pf_b_undrawn_fee_pct", "%", "본PF Tranche B 미인출수수료(연, 한도 − 잔액에 착공~준공 매월, 한도 입력 시만)"),
    A("pref_rate_a", "%", "출자자 A 우선배당률(연 단리, 원금 반환 뒤 이익에서 먼저 — 종류주)"),
    A("pref_rate_b", "%", "출자자 B 우선배당률(연 단리)"),
    A("pref_rate_c", "%", "출자자 C 우선배당률(연 단리)"),
    A("dividend_payout_pct", "%", "배당가능이익 대비 배당 비율(법인세 PFV 배당소득공제 — 90% 이상이어야 공제, 비우면 100%)"),
    A("land_deposit_pct", "%", "토지 계약금 ÷ 토지비(잔금월 입력 시만 분할, 토지 취득월 납부)"),
    A("land_middle_pct", "%", "토지 중도금 ÷ 토지비"),
    A("land_middle_month", "개월", "토지 취득 → 토지 중도금 납부(비우면 잔금월)"),
    A("land_balance_month", "개월", "토지 취득 → 토지 잔금(취득세·등기 납부월, 비우면 전액 토지 취득월)"),
    A("impact_env_cost", "억원", "환경영향평가 용역(환경영향평가법)"),
    A("impact_traffic_cost", "억원", "교통영향평가 용역(도시교통정비 촉진법)"),
    A("impact_disaster_cost", "억원", "재해영향평가 용역(자연재해대책법)"),
    A("impact_underground_cost", "억원", "지하안전영향평가 용역(지하안전관리에 관한 특별법)"),
    A("impact_edu_cost", "억원", "교육환경영향평가 용역(교육환경 보호에 관한 법률)"),
    A("impact_deposit_pct", "%", "영향평가 용역 착수금 비율(토지 취득월, 나머지는 인허가 완료월 — 비우면 인허가 전 균등)"),
    A("dev_charge", "억원", "개발부담금(개발이익환수법, 준공 월 — 각종 부담금에 넣었다면 비울 것)"),
    A("water_levy", "억원", "상하수도 원인자부담금(지자체 조례, 준공 월 — 각종 부담금에 넣었다면 비울 것)"),
    A("housing_bond_cost", "억원", "국민주택채권 매입 할인비용(토지 잔금월)"),
    A("cm_cost", "억원", "CM·정비업체 등 사업관리 용역(착공~준공 균등)"),
    A("target_irr_pct", "%", "목표 자기자본 IRR(최대 토지비 계산용)"),
    A("target_margin_pct", "%", "목표 사업이익률(매출 대비, 최대 토지비 계산용)"),
])
COMMON_OPTIONAL = {"floors_above", "floors_below", "permit_cost", "far_pct", "below_ratio_pct", "gfa_total_m2", "gfa_above_m2", "acq_tax_relief_pct", "land_price_krw_m2",
                   "land_price_growth_pct", "bldg_std_price_krw_m2", "start_date", "permit_done_month", "contingency_pct", "advisory_cost",
                   "amc_fee_pct", "levies", "art_cost", "admin_monthly", "overcrowded_zone", "equity_b", "equity_c",
                   "profit_share_a", "profit_share_b", "profit_share_c", "trust_fee_pct", "bridge_senior",
                   "bridge_rate_pct", "bridge_fee_pct", "pf_b_limit", "pf_b_rate_pct", "pf_c", "pf_c_rate_pct",
                   "pf_c_fee_pct", "target_irr_pct", "target_margin_pct",
                   "mgmt_trust_fee_pct", "cost_escalation_pct", "compensation_cost", "eviction_cost",
                   "demolition_cost", "public_contribution_cost", "other_dev_cost",
                   "pf_b_undrawn_fee_pct", "pref_rate_a", "pref_rate_b", "pref_rate_c", "dividend_payout_pct", "land_deposit_pct",
                   "land_middle_pct", "land_middle_month", "land_balance_month", "impact_env_cost", "impact_traffic_cost",
                   "impact_disaster_cost", "impact_underground_cost", "impact_edu_cost", "impact_deposit_pct",
                   "dev_charge", "water_levy", "housing_bond_cost", "cm_cost"}
# 분양가상한제 적용지역(민간택지) — 2023-01-05 국토부 발표 기준. 최신 지정 여부는 확인 필요
PRICE_CAP_GU = ("강남구", "서초구", "송파구", "용산구")

KIND_LABEL = {"housing": "분양수입", "datacenter": "매각수입", "office": "매각·운영수입", "senior": "매각·운영·근생 분양수입"}


def read_inputs(deal, spec, optional):
    ins = Inputs(deal)
    p = {n: ins.get(n, *paths, required=n not in optional) for n, (paths, _, _) in spec.items()}
    # 연면적: 직접 입력 또는 (용적률 + 지하비율) 둘 중 하나는 있어야 함
    if p.get("gfa_total_m2") is None and (p.get("far_pct") is None or p.get("below_ratio_pct") is None):
        for n in ("far_pct", "below_ratio_pct"):
            if p.get(n) is None and n not in ins.missing:
                ins.missing.append(n)
    return p, ins


def _mf(v, unit="억원", nd=2, src="model.pfv_dev"):
    return Fact.model(None if v is None else round(v, nd), unit, [src])


OUTPUTS = [
    ("gfa_above_m2", "building.gfa_above_m2", "㎡", 2),
    ("gfa_total_m2", "building.gfa_total_m2", "㎡", 2),
    ("revenue_total", "revenue.total", "억원", 2),
    ("revenue", "revenue.sale", "억원", 2),
    ("op_income", "revenue.op_noi", "억원", 2),
    ("land", "cost.land", "억원", 2),
    ("acq", "cost.acq_tax", "억원", 2),
    ("constr", "cost.construction", "억원", 2),
    ("design", "cost.design", "억원", 2),
    ("finance", "cost.finance", "억원", 2),
    ("tic_ex_finance", "cost.tdc_ex_finance", "억원", 2),
    ("tdc", "cost.tdc", "억원", 2),
    ("corp_tax", "cost.corp_tax", "억원", 2),
    ("profit", "returns.profit", "억원", 2),
    ("margin_pct", "returns.margin_pct", "%", 2),
    ("margin_on_cost_pct", "returns.margin_on_cost_pct", "%", 2),
    ("project_irr_pct", "returns.project_irr_pct", "%", 2),
    ("equity_irr_pct", "returns.equity_irr_pct", "%", 2),
    ("equity_multiple", "returns.equity_multiple", "배", 3),
    ("peak_shortfall", "returns.peak_shortfall", "억원", 2),
    ("equity", "funding.equity", "억원", 2),
    ("bridge_senior", "funding.bridge_senior", "억원", 2),
    ("bridge_sub", "funding.bridge_sub", "억원", 2),
    ("pf_a", "funding.pf_a", "억원", 2),
    ("pf_b_total", "funding.pf_b", "억원", 2),
    ("senior", "funding.senior", "억원", 2),
    ("shortfall_total", "funding.extra_equity", "억원", 2),
    ("undrawn_fee", "cost.pf_b_undrawn_fee", "억원", 2),
    ("loan_bep_pct", "returns.loan_bep_sale_pct", "%", 1),
]


def pnl_identity(deal, pnl):
    """사업수지 요약 표에 적힌 값(소수 2자리)으로 합계 검산: 총수입 = 매각수입 + 운영 NOI,
    총수입 − 총사업비 − 법인세 = 사업이익. 결과는 meta.pnl_identity 에 남기고 검산 장에서 보여 준다."""
    val = {a: (b.value if isinstance(b, Fact) else None) for a, b, *_ in pnl}
    num = lambda k: val[k] if k in val else next((v for a, v in val.items() if a.startswith(k + "(")
                                                  and "제외" not in a), None)
    rev, sale = num("총수입"), val.get("매각수입")
    noi = val.get("운영 NOI(준공~청산)", val.get("운영 EBITDA(준공~청산)"))     # 시니어하우징은 운영 EBITDA
    tdc, tax, prof = num("총사업비"), num("법인세"), num("사업이익")
    out = []
    if None not in (rev, sale, noi):
        out.append({"rule": "총수입 = 매각수입 + 운영 NOI", "diff": round(rev - (sale + noi), 2)})
    if None not in (rev, tdc, tax, prof):
        out.append({"rule": "총수입 − 총사업비 − 법인세 = 사업이익", "diff": round(rev - tdc - tax - prof, 2)})
    deal.meta["pnl_identity"] = out


NONRES_COVER_MIN = 0.8     # 분양 면적 ÷ 지상 연면적이 이보다 작으면 비주거 수입 누락 경고(판정 기준일 뿐 가정값 아님)


def nonres_check(deal, p, res, src):
    """주택개발: 비주거 분양수입이 없는데 분양 면적이 지상 연면적보다 한참 작으면 맨 위 경고 + 수지 장 문구.
    고시 사업수입표가 있으면 모델 총수입·총사업비와 나란히 놓는 대조 메모."""
    rv = (res or {}).get("rv") or {}
    gfa = deal.val("building.gfa_above_m2")
    covered = ((p.get("units_small") or 0) * (p.get("area_small_m2") or 0)
               + (p.get("units_large") or 0) * (p.get("area_large_m2") or 0)
               + (p.get("comm_area_py") or 0) * pfv_dev.M2_PER_PY)
    warn = None
    # 오피스텔은 분양 면적이 전용면적 합이라 지상 연면적보다 작은 것이 정상(전용률) — 경고 안 함
    if res and not p.get("officetel") and not rv.get("other_rev") and isinstance(gfa, (int, float)) and gfa > 0 and covered < gfa * NONRES_COVER_MIN:
        warn = (f"비주거 수입 미반영 — 분양 면적 {covered:,.0f}㎡가 지상 연면적 {gfa:,.0f}㎡의 {covered / gfa * 100:.0f}%뿐이라 "
                "나머지(오피스텔·업무·판매·임대주택) 수입이 빠져 사업이익이 낮게 나올 수 있음")
        deal.review.insert(0, {"kind": "비주거 수입 미반영(중요)", "path": "revenue.nonres",
                               "reason": warn + ". 용도별 면적·분양가를 넣거나 비주거 분양수입 합계"
                                                "(가정 입력 '비주거 분양수입 합계', 억원)를 넣을 것"})
    deal.set("revenue.nonres_warning", Fact.model(warn, None, [src]) if warn else Fact.blank(note="비주거 수입 반영됨 또는 판정 불가"))
    A_, B_ = deal.val("planning.notice_rev_total_100m"), deal.val("planning.notice_cost_total_100m")
    if res and isinstance(A_, (int, float)) and isinstance(B_, (int, float)):
        # 고시 비례율 = (총수입 − 총지출) ÷ 종전자산 → 총지출에는 토지(종전자산)가 없다. 모델도 토지비를 빼고 견준다
        land = p.get("land_cost") or 0
        ex = res["tdc"] - land
        deal.review.append({"kind": "고시 대조", "path": "revenue.total",
                            "reason": f"고시 추정비례율 근거표 총수입 {A_:,.0f}억원·총지출 {B_:,.0f}억원(토지·종전자산 제외, 비례율 산정용 추정) vs "
                                      f"모델 총수입 {res['revenue']:,.0f}억원·총사업비 토지비 제외 {ex:,.0f}억원"
                                      f"(토지비 {land:,.0f}억원 포함 시 {res['tdc']:,.0f}억원) — 토지 제외 지출 차이 {B_ - ex:,.0f}억원. "
                                      "고시 총지출은 항목 내역이 공개되지 않아 공사비·공공기여·보상·금융비 중 어디서 차이가 나는지 확인 필요"})


NOTICE_FIT_TOL = 0.5      # 억원 — 고시 총지출 맞춤 반복 종료 기준


def notice_fit(deal, p, res, kind):
    """정비계획 고시 총지출(B, 토지·종전자산 제외)이 있으면 그 값을 준용한다(고시가 있는 딜은 고시와 일치).
    모델 항목 합(총사업비 − 토지비)이 B보다 작으면 차액을 '기타 사업비(항목 미상)'로 넣고, 크면 초과분을
    '고시 총지출 맞춤 감액(모델 추정 초과분)' 줄로 빼서 다시 계산(금융비가 따라 바뀌어 몇 번 반복).
    감액은 표에 별도 줄로 보이고, 어느 분류가 고시 대비 큰지 검토 메모에 남긴다. 사용자가 기타 사업비를 넣었으면 건드리지 않는다."""
    B = deal.val("planning.notice_cost_total_100m")
    user = any(not deal.get(f"{g}.other_dev_cost").is_blank for g in ("assumptions", "estimates"))      # 사람이 준 값이거나 근거와 함께 넘어온 추정
    deal.meta["notice_fit"] = None
    if user or not isinstance(B, (int, float)) or res is None:
        deal.set("cost.other_dev_notice", Fact.blank(note="고시 총지출 없음 또는 사용자 입력"))
        return res
    base = res
    land = p.get("land_cost") or 0
    add = 0.0
    for _ in range(12):
        gap = B - (res["tdc"] - land)
        if abs(gap) < NOTICE_FIT_TOL:
            break
        add += gap
        p["other_dev_cost"], p["notice_adj_cost"] = (add, None) if add > 0 else (None, add)
        res = pfv_dev.compute(p, kind)
    ex = res["tdc"] - land
    deal.meta["notice_fit"] = {"B": B, "other_dev_cost": round(add, 2), "model_ex_land": round(ex, 2),
                               "model_before_ex_land": round(base["tdc"] - land, 2)}
    note = (f"고시 총지출 {B:,.1f}억원(토지·종전자산 제외)에서 모델 항목 합을 뺀 차액 — 항목 미상, 확인 필요" if add >= 0 else
            f"모델 추정 지출(토지 제외)이 고시 총지출 {B:,.1f}억원보다 커서 초과분을 뺀 감액 — 어느 추정 항목이 큰지 확인 필요")
    f = Fact.model(round(add, 2), "억원", ["planning.notice_cost_total_100m", "model.pfv_dev"], note=note)
    f.status = "review"
    deal.set("cost.other_dev_notice", f)
    if add > 0:
        deal.review.append({"kind": "고시 총지출 준용", "path": "cost.other_dev_notice",
                            "reason": f"고시 총지출 {B:,.0f}억원에 맞추려고 모델에 없는 지출 {add:,.0f}억원을 '기타 사업비(항목 미상)'로 넣음 "
                                      "— 고시에 항목 내역이 없어 어떤 비용인지 확인 필요"})
    elif add < 0:
        cats = base.get("cats") or {}
        big = sorted(((c, sum(x for _, x in v)) for c, v in cats.items() if c != "토지비 등"), key=lambda t: -t[1])[:3]
        deal.review.append({"kind": "고시 총지출 준용", "path": "cost.other_dev_notice",
                            "reason": f"모델 추정 지출(토지 제외) {base['tdc'] - land:,.0f}억원이 고시 총지출 {B:,.0f}억원보다 커서 "
                                      f"{-add:,.0f}억원을 '고시 총지출 맞춤 감액(모델 추정 초과분)' 줄로 뺌(금융비 재계산 포함) — "
                                      "고시에 항목 내역이 없어 어느 항목을 줄일지 알 수 없음. 감액 전 큰 분류: "
                                      + ", ".join(f"{c} {v:,.0f}억원" for c, v in big)})
    return res


# 비우면 0으로 계산되는 비용 입력(값이 없다고 비용이 없는 건 아님 → 경고)
ZERO_COST_ITEMS = ("ad_pct", "agency_pct", "mh_cost", "mid_loan_rate_pct", "compensation_cost", "eviction_cost", "demolition_cost",
                   "public_contribution_cost", "permit_cost", "advisory_cost", "levies", "art_cost", "admin_monthly",
                   "trust_fee_pct", "amc_fee_pct", "impact_cost", "power_charge")


def zero_cost_check(deal, p, spec, res):
    """선택 비용 입력이 비어 0으로 계산된 항목을 사업수지 장 문구와 검토 메모로 알린다."""
    names = [n for n in ZERO_COST_ITEMS if n in spec and p.get(n) is None]
    if res is None or not names:
        deal.set("cost.zero_items_warning", Fact.blank(note="0으로 계산한 선택 비용 없음 또는 계산 전"))
        return
    labels = [spec[n][2].split("(")[0].split(" ÷")[0] for n in names]
    fit = (deal.meta.get("notice_fit") or {}).get("other_dev_cost")
    tail = (f" — 고시 총지출 맞춤 '기타 사업비' {fit:,.0f}억원에 일부 들어 있을 수 있음" if fit and fit > 0 else
            " — 총지출은 고시 값에 맞춰 감액했으므로 이 항목들은 고시 총지출 안에 든 것으로 봄" if fit and fit < 0 else
            " — 사업비가 낮게 잡혀 이익이 높게 나올 수 있음")
    msg = f"비용 {len(names)}개 미입력(0원 계산): " + ", ".join(labels[:6]) + (f" 외 {len(labels) - 6}개" if len(labels) > 6 else "") + tail
    deal.set("cost.zero_items_warning", Fact.model(msg, None, [f"assumptions.{n}" for n in names]))
    deal.review.append({"kind": "0원 계산 비용", "path": "cost.tdc",
                        "reason": msg + ". 넣을 곳: 가정 입력(엑셀 Inputs 시트 또는 가정값) — " + ", ".join(labels)})


def run(deal, name, kind, spec, optional, extra_outputs=(), structure_rows=None, fixed=None):
    p, ins = read_inputs(deal, spec, optional)
    p.update(fixed or {})          # 섹터 고정값(예: 오피스텔 = 주택 아님) — 입력 표에는 나오지 않음
    used_paths = ins.paths(*spec.keys())
    res = None
    if not ins.missing:
        res = pfv_dev.compute(p, kind)
        res = notice_fit(deal, p, res, kind)
        # 총수입은 표에 적는 두 값(소수 2자리)의 합으로: 매각수입 + 운영 NOI = 총수입이 표에서 그대로 맞게
        res["revenue_total"] = round(res["revenue"], 2) + round(res["op_income"], 2)
    zero_cost_check(deal, p, spec, res)
    miss_note = ("입력 빈칸: " + ", ".join(ins.missing)) if ins.missing else None
    src = f"model.{name}"
    for key_, path, unit, nd in OUTPUTS + list(extra_outputs):
        v = None if res is None else (res[key_] if key_ in res else res["rv"].get(key_))
        v = None if v is None else round(v, nd)
        deal.set(path, Fact.model(v, unit, used_paths, miss_note if res is None else None))

    def mf(v, unit="억원", nd=2):
        return _mf(v, unit, nd, src)
    tdc = res["tdc"] if res else None
    # 총투자비 6개 분류
    cat_order = ["토지비 등", "공사비", "용역비 및 부대비용", "제세공과금", "판매비 및 관리비", "금융비용"]
    rows, detail = [], []
    for c in cat_order:
        items = res["cats"].get(c, []) if res else []
        v = sum(x for _, x in items) if res else None
        rows.append({"item": c, "amount": mf(v), "share": mf(None if v is None or not tdc else v / tdc * 100, "%")})
        for n, x in items:
            if res and abs(x) < 1e-9:
                continue
            detail.append({"cat": c, "item": n, "amount": mf(x),
                           "share": mf(None if not tdc else x / tdc * 100, "%")})
    rows.append({"item": "합계", "amount": mf(tdc), "share": mf(100.0 if tdc else None, "%")})
    cols = [{"key": "item", "label": "항목", "w": 2}, {"key": "amount", "label": "금액(억원)", "fmt": ",.2f"},
            {"key": "share", "label": "비중(%)", "fmt": ".1f"}]
    deal.set_table("cost_breakdown", "총투자비 구성", cols, rows, unit="억원")
    deal.set_table("cost_breakdown_items", "총투자비 구성(합계 제외)", cols, rows[:-1], unit="억원")
    # 사업수지 요약(매출 − 사업비 − 세금 = 이익)
    g = (lambda k: res.get(k) if res else None)
    gfa_py = (res["gfa_total_m2"] / 3.305785) if res and res.get("gfa_total_m2") else None
    has_op = bool(res and abs(res.get("op_income") or 0) > 1e-9)
    if has_op and kind == "senior":     # 보증금은 부채라 수입 아님(청산 때 매수인 승계)
        rev_rows = [("매각수입", mf(g("revenue")), "억원", "건물 매각가 + 근생 분양(입주 보증금 제외)"),
                    ("운영 EBITDA(준공~청산)", mf(g("op_income")), "억원", "관리비·식비 매출 − 운영비 합계"),
                    ("총수입", mf(g("revenue_total")), "억원", "매각수입 + 운영 EBITDA")]
    elif has_op:       # 매각수입과 운영 NOI를 나눠 적고 합계를 총수입으로(사업이익 계산과 같은 정의)
        rev_rows = [("매각수입", mf(g("revenue")), "억원",
                     "분양수입(VAT 차감) + 임대분 매각가" if res and "sale_rev" in res["rv"] else "VAT 차감 매각가"),
                    ("운영 NOI(준공~청산)", mf(g("op_income")), "억원", "준공 후 임대 운영 순수입 합계"),
                    ("총수입", mf(g("revenue_total")), "억원", "매각수입 + 운영 NOI")]
    else:
        rev_rows = [("총수입(" + KIND_LABEL[kind] + ")", mf(g("revenue_total")), "억원", "VAT 차감 매출")]
    pnl = rev_rows + [
           ("총사업비(금융비 제외)", mf(g("tic_ex_finance")), "억원", "토지·공사·용역·제세·판매관리"),
           ("금융비용", mf(g("finance")), "억원", "신탁·브릿지·본PF 이자·수수료"),
           ("총사업비", mf(tdc), "억원", "연면적 평당 " + (f"{tdc * 1e4 / gfa_py:,.0f}만원" if tdc and gfa_py else "[ ]")),
           ("법인세", mf(g("corp_tax")), "억원", "세전이익 − PFV 배당소득공제 기준(지방세 포함)"),
           ("사업이익", mf(g("profit")), "억원", "총수입 − 총사업비 − 법인세"),
           ("매출 대비 이익률", mf(g("margin_pct"), "%"), "%", "사업이익 ÷ 총수입"),
           ("사업비 대비 이익률", mf(g("margin_on_cost_pct"), "%"), "%", "사업이익 ÷ 총사업비"),
           ("자기자본 IRR", mf(g("equity_irr_pct"), "%"), "%", "월별 출자·배당 기준")]
    pnl_identity(deal, pnl if res else [])
    deal.set_table("pnl_summary", "사업수지 요약", [
        {"key": "item", "label": "항목", "w": 2}, {"key": "value", "label": "값", "fmt": ",.2f"},
        {"key": "unit", "label": "단위", "w": 0.6}, {"key": "basis", "label": "산정", "w": 2.2}],
        [{"item": a, "value": b, "unit": u, "basis": c} for a, b, u, c in pnl] if res else [])
    dcols = [{"key": "cat", "label": "구분", "w": 1.6}, {"key": "item", "label": "항목", "w": 2.2},
             {"key": "amount", "label": "금액(억원)", "fmt": ",.2f"}, {"key": "share", "label": "비중(%)", "fmt": ".1f"}]
    first = {"토지비 등", "공사비", "용역비 및 부대비용"}
    deal.set_table("tic_detail", "총투자비 세부(토지·공사·용역)", dcols, [r for r in detail if r["cat"] in first], unit="억원")
    deal.set_table("tic_detail_2", "총투자비 세부(제세공과·판매관리·금융)", dcols,
                   [r for r in detail if r["cat"] not in first], unit="억원")
    # 자금조달
    if res:
        fund = [("자기자본", res["equity"]), ("추가 출자(부족분)", res["shortfall_total"]),
                ("브릿지론 선순위", res["bridge_senior"]), ("브릿지론 후순위", res["bridge_sub"]),
                ("본PF Tr.A", res["pf_a"]), ("본PF Tr.B(부족분 인출)", res["pf_b_total"])]
        if res.get("pf_c"):
            fund.append(("본PF Tr.C(후순위)", res["pf_c"]))
        if res["senior"]:
            fund.append(("준공 후 선순위 대출", res["senior"]))
        if kind == "housing":
            fund.append(("시공사 분양불", res["deferred"]))
    else:
        fund = [("자기자본", None), ("브릿지론", None), ("본PF", None)]
    deal.set_table("funding", "자금조달", [
        {"key": "item", "label": "조달원", "w": 2}, {"key": "amount", "label": "금액(억원)", "fmt": ",.2f"},
        {"key": "note", "label": "비고", "w": 2}],
        [{"item": a, "amount": mf(b), "note": {"브릿지론 선순위": "토지 취득 시 인출, 착공 시 본PF로 상환",
                                               "브릿지론 후순위": "토지비·착공 전 비용 부족분(이자 선취 포함)",
                                               "본PF Tr.A": "착공 시 일시 인출, " + ("분양대금으로 중도 상환" if res and res.get("pf_early_repaid") else "청산 시 상환"),
                                               "본PF Tr.B(부족분 인출)": "착공~청산 사이 월별 부족분",
                                               "본PF Tr.C(후순위)": "착공 시 인출, 청산 때 Tr.A·B 다음 상환",
                                               "시공사 분양불": "공사비 중 분양대금으로 지급하는 몫"}.get(a, "")}
         for a, b in fund], unit="억원")
    # 출자자별
    eq_rows = []
    for e in (res["eq_rows"] if res else []):
        eq_rows.append({"name": e["name"], "equity": mf(e["equity"]), "share": mf(e["profit_share"], "%"),
                        "pref": mf(e.get("pref_paid") if e.get("pref_rate_pct") else None),
                        "profit": mf(e["profit"]), "multiple": mf(e["multiple"], "배", 3), "irr": mf(e["irr_pct"], "%")})
    has_pref = any(e.get("pref_rate_pct") for e in (res["eq_rows"] if res else []))
    deal.set_table("equity_returns", "출자자별 배당", [
        {"key": "name", "label": "출자자"}, {"key": "equity", "label": "출자액(억원)", "fmt": ",.2f"},
        {"key": "share", "label": "이익배분(%)", "fmt": ".1f"},
        *([{"key": "pref", "label": "우선배당(억원)", "fmt": ",.2f"}] if has_pref else []),
        {"key": "profit", "label": "시행이익(억원)", "fmt": ",.2f"},
        {"key": "multiple", "label": "Multiple(배)", "fmt": ".2f"}, {"key": "irr", "label": "IRR(%)", "fmt": ".2f"}],
        eq_rows, unit="억원, %")
    # 연도별
    ann = []
    for a in (res["annual"] if res else []):
        ann.append({"year": f"{a['year']}년차", "inflow": mf(a["inflow"]), "cost": mf(-a["cost"]),
                    "finance": mf(-a["finance"]), "net": mf(a["net"])})
    deal.set_table("annual_cf", "연도별 현금흐름", [
        {"key": "year", "label": "연차"}, {"key": "inflow", "label": KIND_LABEL[kind], "fmt": ",.1f"},
        {"key": "cost", "label": "사업비", "fmt": ",.1f"}, {"key": "finance", "label": "금융비용", "fmt": ",.1f"},
        {"key": "net", "label": "순현금흐름", "fmt": ",.1f"}], ann, unit="억원")
    # 검산
    chk = []
    if res:
        for k, v in res["checks"].items():
            if v is None:
                chk.append({"item": k, "value": Fact.blank(note="원금 미회수라 비교 생략"), "verdict": "REVIEW",
                            "basis": "월별 원장 합산"})
                continue
            chk.append({"item": k, "value": Fact.model(v, None, [src]),
                        "verdict": "PASS" if abs(v) < 1e-4 else "FAIL", "basis": "월별 원장 합산"})
        _, in_table = scurve.curve(p["construction_months"])
        chk.append({"item": "표준공정률 적용", "value": "표 적용" if in_table else "균등 대체",
                    "verdict": "PASS" if in_table else "REVIEW", "basis": "표준공정률 표 10~52개월"})
        chk.append({"item": "월 최대 자금 부족(추가 출자)", "value": Fact.model(round(res["peak_shortfall"], 2), "억원", [src]),
                    "verdict": "PASS" if res["peak_shortfall"] < 1e-6 else "REVIEW",
                    "basis": "자기자본·브릿지·PF로 부족한 달의 최대액"})
        fs = fin_statements.build(res, p.get("start_date"))
        _fin_tables(deal, fs, mf)
        _vat_tables(deal, fin_statements.vat_schedule(res, krtax.RATES["vat"], p.get("pf_rate_pct")), mf)
        for label, k, basis in (("재무상태표 대차 차이(최대 월)", "bs_gap", "자산 − 부채 − 자본, 매월"),
                                ("현금흐름표 기말현금 차이(최대 월)", "cf_gap", "기초현금 + 현금 증감 − 기말현금"),
                                ("손익 합계 − 사업이익", "pl_gap", "당기순이익 합계와 사업수지 이익")):
            v = round(fs["checks"][k], 6)
            chk.append({"item": label, "value": Fact.model(v, "억원", [src]),
                        "verdict": "PASS" if abs(v) < 1e-4 else "FAIL", "basis": basis})
    deal.set_table("model_checks", "모델 검산", [
        {"key": "item", "label": "항목"}, {"key": "value", "label": "검산값"},
        {"key": "verdict", "label": "판정"}, {"key": "basis", "label": "근거"}], chk)
    # 입력 표
    in_rows = []
    for nm, (paths, unit, desc) in spec.items():
        path = ins.used.get(nm)
        if path:
            f = deal.get(path)
        elif nm in optional:
            f = Fact.blank(unit=unit, note=f"선택 입력(미반영): {desc}")
        else:
            f = Fact.blank(unit=unit, note=f"가정 입력 필요: {desc} ({paths[0]})")
        deal.set(f"model_inputs.{nm}", Fact(**{**f.__dict__, "inputs": list(f.inputs)}))
        if path or nm not in optional:
            from ..labels import source as _src_name
            src_label = ("추정·확인 필요" if path and path.startswith("estimates.") else _src_name(deal, f.source_id)) or "빈칸"
            in_rows.append({"desc": desc, "value": deal.get(f"model_inputs.{nm}"), "unit": unit or "",
                            "src": src_label})
    deal.set_table("inputs", "사업수지 가정", [
        {"key": "desc", "label": "항목", "w": 3}, {"key": "value", "label": "값", "w": 1.2},
        {"key": "unit", "label": "단위", "w": 0.8}, {"key": "src", "label": "출처", "w": 1.4}], in_rows)
    # 수익 요약(수익 방식별)
    I = lambda n: deal.get(f"model_inputs.{n}")
    rv = res["rv"] if res else {}
    if kind == "housing":
        offi = bool(p.get("officetel"))
        rev_rows = [(("오피스텔 분양수입(VAT 차감)" if offi else "공동주택 분양수입(VAT 차감)"), mf(rv.get("resi_rev")),
                     ("호실수×공급면적×평당 분양가×분양률" if offi else "세대수×공급면적×평당 분양가×분양률")),
                    ("근생 분양수입(VAT 차감)", mf(rv.get("comm_rev")), "계약면적×평당 분양가"),
                    *([("비주거 분양수입(오피스텔·판매 등)", mf(rv.get("other_rev")),
                        "입력 합계 그대로(VAT 구분 없음), 근생과 같은 일정으로 회수")] if rv.get("other_rev") else []),
                    *([("임대주택 매각 수입", mf(rv.get("rental_rev")), "임대 후 분양·지자체 매각 가정, 청산월 일괄")]
                      if rv.get("rental_rev") else []),
                    ("건물분 VAT 차감액", mf(rv.get("vat_collected")),
                     "오피스텔·근생 분양가×건물 비율×10/110" if offi else "85㎡ 초과·근생 분양가×건물 비율×10/110"),
                    *([("미분양분 할인 매각(VAT 차감)", mf(rv.get("unsold_rev")),
                        f"분양률 밖 몫 × (1 − 할인율 {p.get('unsold_discount_pct')}%), 청산월 일괄")]
                      if rv.get("unsold_rev") else []),
                    *([("발코니 확장 매출", mf(rv.get("balcony_rev")), "입력 합계, 잔금(준공) 월 일괄")]
                      if rv.get("balcony_rev") else []),
                    ("최종 분양률(%)", I("sale_rate_pct"), "가정"), ("분양 기간(개월)", I("sale_months"), "가정"),
                    ("대출금 BEP 분양률(%)", mf(res and res.get("loan_bep_pct"), "%", 1),
                     "본PF 합계 ÷ 100% 분양 매출(대출을 다 갚는 분양률)"),
                    ("계약금(%)", I("deposit_pct"), "분양 계약 월에 납부"),
                    ("중도금(%)", I("middle_pct"),
                     (f"분양 시작 후 {p.get('middle_months')}개월 차 회차별 납부, 잔금은 준공 월"
                      if len(pfv_dev.middle_months(p.get("middle_months"))) == int(p.get("middle_count") or 0) > 0
                      else "분양 시작 다음 달~준공 전월 사이 회차별 납부, 잔금은 준공 월"))]
    elif kind == "senior":
        rev_rows = [("세대수", I("senior_units"), "가정"), ("세대당 전용면적(평)", I("unit_excl_py"), "가정"),
                    ("전용평당 보증금(만원)", I("deposit_ppy"), "가정"), ("입소율(%)", I("move_in_pct"), "가정"),
                    ("입주 보증금(억원)", mf(rv.get("deposit_rev")),
                     "세대수×전용평×평당 보증금×입소율, 준공 월 유입 — 돌려줄 부채라 수입 아님, 청산 때 매수인 승계"),
                    ("안정화 EBITDA(억원/년)", mf(rv.get("ebitda_fwd")), "청산 다음 12개월 운영 매출 − 운영비"),
                    ("매각 Cap(%)", I("exit_cap_pct"), "가정"),
                    ("건물 매각가(억원)", mf(rv.get("sale_value")), "안정화 EBITDA ÷ 매각 Cap"),
                    ("매각 대금(억원)", mf(rv.get("sale_net")), "건물 매각가 − 승계 보증금, 청산월"),
                    ("준공 후 운영 EBITDA 합계(억원)", mf(res and res["op_income"]), "준공~청산"),
                    ("근생 분양수입(억원)", mf(rv.get("comm_rev")), "계약면적×평당 분양가, 준공 월")]
    elif kind == "datacenter":
        rev_rows = [("수전용량(MW)", I("capacity_mw"), "가정"), ("MW당 매각가(억원)", I("price_per_mw"), "가정"),
                    ("매각가(억원)", mf(rv.get("sale_value")), "수전용량×MW당 매각가, 청산월 일시 유입")]
    else:
        rev_rows = [("임대면적(평)", I("nla_py"), "가정"), ("월 임대료(만원/평)", I("rent_ppy"), "가정"),
                    ("임대율(%)", I("occupancy_pct"), "가정"),
                    ("안정화 NOI(억원/년)", mf(rv.get("noi_fwd")), "임대료+관리비 수입−운영비, 12개월"),
                    ("매각 Cap(%)", I("exit_cap_pct"), "가정"),
                    ("매각가(억원)", mf(rv.get("sale_value")), "안정화 NOI ÷ 매각 Cap"),
                    ("준공 후 운영 NOI 합계(억원)", mf(res and res["op_income"]),
                     "준공~청산, 렌트프리" + (f"·임대 안정화 {int(p['leaseup_months'])}개월" if p.get("leaseup_months") else "")
                     + " 반영")]
        if "sale_rev" in rv:          # 복합개발: 분양분
            rev_rows[5] = ("임대분 매각가(억원)", mf(rv.get("sale_value")), "임대 부분 안정화 NOI ÷ 매각 Cap, 청산월")
            rev_rows += [("분양 면적(평)", I("sale_area_py"), "가정"), ("분양가(만원/평, VAT 포함)", I("sale_price_ppy"), "가정"),
                         ("분양률(%)", I("sale_rate_pct"), "가정"),
                         ("분양수입(VAT 차감, 억원)", mf(rv.get("sale_rev")), "분양 면적 × 분양가 × 분양률 − 건물분 VAT"),
                         ("건물분 VAT 차감액(억원)", mf(rv.get("sale_vat")), "분양가 × 건물 비율 × 10/110(VAT 포함가)"),
                         *([("미분양분 할인 매각(억원)", mf(rv.get("unsold_rev")),
                             f"분양률 밖 몫 × (1 − 할인율 {p.get('unsold_discount_pct')}%), 청산월")] if rv.get("unsold_rev") else []),
                         ("대출금 BEP(%)", mf(res and res.get("loan_bep_pct"), "%", 1),
                          "본PF 합계 ÷ (100% 분양수입 + 임대분 매각가)")]
    deal.set_table("revenue_summary", "수익 구조", [
        {"key": "item", "label": "항목", "w": 2.2}, {"key": "value", "label": "값", "fmt": ",.2f"},
        {"key": "basis", "label": "산정", "w": 2.6}],
        [{"item": a, "value": b, "basis": c} for a, b, c in rev_rows])
    deal.set_table("structure", "투자구조", [
        {"key": "layer", "label": "구분"}, {"key": "name", "label": "주체"}, {"key": "detail", "label": "내용"}],
        [{"layer": "조달", "name": "자기자본(출자자)", "detail": "출자 {funding.equity}억원"},
         {"layer": "조달", "name": "브릿지론 대주", "detail": "선순위 {funding.bridge_senior}억원 · 후순위 {funding.bridge_sub}억원"},
         {"layer": "조달", "name": "본PF 대주", "detail": "Tr.A {funding.pf_a}억원 · Tr.B {funding.pf_b}억원"},
         {"layer": "사업주체", "name": "PFV(프로젝트금융투자회사)", "detail": "총투자비 {cost.tdc}억원", "emphasis": True}]
        + (structure_rows or []))
    zone, parc = deal.val("planning.zone_area_m2"), deal.val("site.parcels_area_m2")
    if deal.val("site.zone_net_area_m2"):
        deal.review.append({"kind": "검토", "path": "site.zone_net_area_m2",
                            "reason": f"대지면적은 '{deal.val('site.zone_name')}' 구역 경계 안 순대지 필지 "
                                      f"{deal.val('site.zone_net_parcel_count')}개를 묶어 지적도 경계로 계산한 근사값 — "
                                      "토지대장 면적·정비계획 획지면적으로 확인 필요"})
    elif (isinstance(zone, (int, float)) and isinstance(parc, (int, float)) and parc > 0 and zone > parc * 1.5
          and not deal.val("planning.lot_area_m2")):     # 고시 획지면적을 대지면적으로 쓰면 경고 불필요
        deal.review.append({"kind": "검토", "path": "site.parcels_area_m2",
                            "reason": f"고시 구역면적 {zone:,.0f}㎡가 수집한 필지 합 {parc:,.0f}㎡보다 훨씬 큼 — 통합 개발이면 "
                                      "다른 필지 주소를 함께 넣어야 대지면적·토지비가 맞음(구역면적엔 도로·공원도 포함)"})
    if kind == "housing" and not p.get("officetel"):        # 분양가상한제는 공동주택만(오피스텔 아님)
        addr = str(deal.val("site.jibun_address") or deal.val("site.road_address") or deal.meta.get("address") or "")
        gu = next((g for g in PRICE_CAP_GU if g in addr), None)
        if gu:
            deal.review.append({"kind": "검토", "path": "model_inputs.price_small_ppy",
                                "reason": f"{gu}는 분양가상한제 적용지역(민간택지, 2023-01-05 국토부 발표 기준) — "
                                          "분양가가 상한(기본형건축비+택지비) 안인지, 최신 지정 여부 확인 필요"})
    if kind == "housing":
        nonres_check(deal, p, res, src)
        from . import redev_modes
        redev_modes.use_split(deal, p, res, src)
        redev_modes.biz_modes(deal, p, res, src)
        redev_modes.completion_coverage(deal, p, res, src)
    notes = list(res["notes"]) if res else []
    if res and res["shortfall_total"] > 1e-6:
        notes.append(f"자기자본·브릿지·PF로 모자란 {res['shortfall_total']:,.1f}억원을 추가 출자로 가정함")
    deal.meta["model"] = {"name": name, "missing_inputs": ins.missing, "inputs_used": ins.used,
                          "not_included": [n for n in optional if n not in ins.used and n not in
                                           ("far_pct", "below_ratio_pct", "gfa_total_m2", "gfa_above_m2")],
                          "notes": notes, "constants_source": krtax.SOURCE}
    land_bid(deal, p, kind, res, src)
    from . import dev_chapters
    dev_chapters.build(deal, p, kind, res, src)
    return {"result": res, "params": p, "missing": ins.missing, "kind": kind}


def _solve_land(p, kind, metric, target, base_land):
    """토지비만 바꿔 metric(이익·이익률·IRR)이 target 이 되는 가장 높은 토지비. IRR 은 토지비와 단조 관계가 아닐 수 있어 구간을 훑는다."""
    def f(x):
        try:
            r = pfv_dev.compute({**p, "land_cost": x}, kind)
        except (ValueError, ZeroDivisionError):
            return None
        return r.get(metric)
    step = max(base_land, 1.0) / 4
    xs = [step * k for k in range(17)]                 # 0 ~ 현 토지비 4배를 훑어 목표를 지나는 가장 높은 구간을 찾는다
    vs = [f(x) for x in xs]
    pair = None
    for i in range(len(xs) - 1):
        if vs[i] is not None and vs[i + 1] is not None and vs[i] >= target > vs[i + 1]:
            pair = (xs[i], xs[i + 1])
    if pair is None:
        ok = [v for v in vs if v is not None]
        if not ok:
            return None, "계산 불가"
        if max(ok) < target:
            return None, "토지비를 낮춰도 목표에 못 미침"
        return None, "탐색 범위(현 토지비 4배) 안에서 목표 아래로 내려가지 않음"
    lo, hi = pair
    for _ in range(30):
        m = (lo + hi) / 2
        v = f(m)
        if v is None:
            return None, "계산 불가"
        lo, hi = (m, hi) if v >= target else (lo, m)
        if hi - lo < 0.05:
            break
    return (lo + hi) / 2, None


LAND_STEPS = (-20, -10, 0, 10, 20)       # 토지비 증감(%) 표


def land_bid(deal, p, kind, res, src):
    """토지비 역산 — 손익분기(사업이익 0)·목표 이익률·목표 자기자본 IRR 을 맞추는 최대 토지비(억원)."""
    rows = []
    land = p.get("land_cost")
    site_py = (p.get("site_area_m2") or 0) / 3.305785
    cases = [("손익분기(사업이익 0)", "profit", 0.0, "cost.land_breakeven", "사업이익 0억원"),
             ("목표 사업이익률", "margin_pct", p.get("target_margin_pct"), "cost.land_max_margin", None),
             ("목표 자기자본 IRR", "equity_irr_pct", p.get("target_irr_pct"), "cost.land_max_irr", None)]
    for label, metric, tgt, path, basis in cases:
        if res is None or land is None:
            deal.set(path, Fact.blank(unit="억원", note="사업수지 결과 없음"))
            continue
        if tgt is None:
            deal.set(path, Fact.blank(unit="억원", note=f"{label} 빈칸(가정 입력 시 계산)"))
            continue
        v, why = _solve_land(p, kind, metric, tgt, land)
        deal.set(path, Fact.model(None if v is None else round(v, 1), "억원", [src], why))
        rows.append({"case": label, "target": basis or (f"{tgt:g}%"),
                     "land": Fact.model(None if v is None else round(v, 1), "억원", [src], why),
                     "gap": Fact.model(None if v is None else round(v - land, 1), "억원", [src]),
                     "gap_pct": Fact.model(None if v is None or not land else round((v / land - 1) * 100, 1), "%", [src]),
                     "ppy": Fact.model(None if v is None or not site_py else round(v * 1e4 / site_py, 0), "만원/평", [src])})
    deal.set_table("land_bid", "토지비 역산(최대 토지비)", [
        {"key": "case", "label": "기준", "w": 1.6}, {"key": "target", "label": "목표"},
        {"key": "land", "label": "최대 토지비(억원)", "fmt": ",.1f"}, {"key": "gap", "label": "현 토지비 대비(억원)", "fmt": ",.1f"},
        {"key": "gap_pct", "label": "증감(%)", "fmt": ".1f"}, {"key": "ppy", "label": "대지 평당(만원)", "fmt": ",.0f"}],
        rows, unit="억원",
        note="토지비만 변경해 재산정(취득세·브릿지 이자 등 토지비 연동 비용 포함), 공사비·분양가·일정은 고정")
    # 토지비 증감별 사업이익·이익률·IRR(같은 방식으로 토지비만 바꿈)
    srows = []
    for st in LAND_STEPS:
        r = None
        if res is not None and land is not None:
            try:
                r = pfv_dev.compute({**p, "land_cost": land * (1 + st / 100)}, kind)
            except (ValueError, ZeroDivisionError):
                r = None
        srows.append({"case": "현 토지비" if st == 0 else f"토지비 {st:+d}%",
                      "land": Fact.model(None if land is None else round(land * (1 + st / 100), 1), "억원", [src]),
                      "profit": Fact.model(None if r is None else round(r["profit"], 1), "억원", [src]),
                      "margin": Fact.model(None if r is None or r.get("margin_pct") is None else round(r["margin_pct"], 2), "%", [src]),
                      "irr": Fact.model(None if r is None or r.get("equity_irr_pct") is None else round(r["equity_irr_pct"], 2), "%", [src])})
    deal.set_table("land_sens", "토지비 증감별 수익성", [
        {"key": "case", "label": "토지비 변화", "w": 1.2}, {"key": "land", "label": "토지비(억원)", "fmt": ",.1f"},
        {"key": "profit", "label": "사업이익(억원)", "fmt": ",.1f"}, {"key": "margin", "label": "이익률(%)", "fmt": ".1f"},
        {"key": "irr", "label": "자기자본 IRR(%)", "fmt": ".1f"}], srows, unit="억원, %")


# 단가 대신 합계(억원)로 넣은 수입(예: 정비계획 고시 사업수입표 준용) — 시나리오에서 단가를 바꾸면 합계도 같은 비율로 바꾼다.
# 기본안은 고시 합계 그대로. 임대주택 매각(rental_sale_rev)은 분양가와 무관해 고정.
PRICE_TOTALS = {"resi_sale_rev": ("price_small_ppy", "price_large_ppy"),
                "other_sale_rev": ("comm_price_ppy",)}


def scale(p, chg):
    q = dict(p)
    for k, v in chg.items():
        if q.get(k) is None:
            continue
        q[k] = q[k] + v[1] if isinstance(v, tuple) else q[k] * v
    for total, keys in PRICE_TOTALS.items():
        if not q.get(total):
            continue
        mult = next((chg[k] for k in keys if k in chg and not isinstance(chg[k], tuple)), None)
        if mult is not None:
            q[total] = q[total] * mult
    return q


def sensitivity(deal, base, name, cases, grid=None):
    """1차원 시나리오 표 + (선택) 2차원 격자(엑셀 '민감도분석' 시트처럼 수익 단가 × 수익 비율)."""
    src = f"model.{name}"
    ok = base.get("result") is not None
    rows = []
    for label, chg in cases:
        r = pfv_dev.compute(scale(base["params"], chg), base["kind"]) if ok else None
        rows.append({"case": label, "profit": _mf(r and r["profit"], src=src),
                     "margin": _mf(r and r["margin_pct"], "%", src=src),
                     "eq_irr": _mf(r and r["equity_irr_pct"], "%", src=src)})
    deal.set_table("sensitivity", "민감도 분석", [
        {"key": "case", "label": "시나리오", "w": 1.6}, {"key": "profit", "label": "사업이익(억원)", "fmt": ",.2f"},
        {"key": "margin", "label": "이익률(%)", "fmt": ".2f"}, {"key": "eq_irr", "label": "자기자본 IRR(%)", "fmt": ".2f"}],
        rows, unit="억원, %")
    if ok:
        from . import tornado
        tornado.build(deal, lambda chg: pfv_dev.compute(tornado._cap(scale(base["params"], chg)), base["kind"])["profit"],
                      cases, "사업이익", "억원", src)
    if grid:
        (rlabel, rkeys, rsteps), (clabel, ckeys, csteps) = grid
        g_rows = []
        for rs in rsteps:
            row = {"row": f"{rlabel} {rs:+.0%}" if rs else f"{rlabel} 기본"}
            for j, cs in enumerate(csteps):
                if ok:
                    chg = {k: 1 + rs for k in rkeys}
                    chg.update({k: 1 + cs for k in ckeys})
                    r = pfv_dev.compute(scale(base["params"], chg), base["kind"])
                    v = r["profit"]
                else:
                    v = None
                row[f"c{j}"] = _mf(v, src=src)
            g_rows.append(row)
        cols = [{"key": "row", "label": f"{rlabel} \\ {clabel}", "w": 1.6}] + [
            {"key": f"c{j}", "label": f"{clabel} {cs:+.0%}" if cs else f"{clabel} 기본", "fmt": ",.0f"}
            for j, cs in enumerate(csteps)]
        deal.set_table("sensitivity_grid", f"사업이익 민감도({rlabel} × {clabel})", cols, g_rows, unit="억원")


def _fin_tables(deal, fs, mf):
    """재무제표 3종(회계연도) 표와 총투자비 회계 처리 표."""
    pcols = [{"key": f"p{i}", "label": n, "fmt": ",.1f"} for i, n in enumerate(fs["periods"])]
    head = [{"key": "item", "label": "구분", "w": 2.2}]
    for tid, title, lines in (("fs_cf", "현금흐름표(연도별)", fs["cf"]), ("fs_is", "손익계산서(연도별)", fs["is"]),
                              ("fs_bs", "재무상태표(연도말)", fs["bs"])):
        rows = []
        for name, vals in lines:
            r = {"item": name}
            for i, v in enumerate(vals):
                r[f"p{i}"] = mf(v, nd=1)
            rows.append(r)
        deal.set_table(tid, title, head + pcols, rows, unit="억원")
    deal.set("returns.fs_net_income", mf(fs["net_income"], nd=2))
    deal.set("returns.fs_years", Fact.model(len(fs["periods"]), "개", ["model.fin_statements"]))
    cap_total = sum(v for n, v in fs["cap"] if "자산화" in n)
    deal.set("cost.capitalized", mf(cap_total, nd=1))
    deal.set_table("fs_cap", "총투자비 회계 처리(자산화·비용화)", [
        {"key": "item", "label": "구분", "w": 2}, {"key": "amount", "label": "금액(억원)", "fmt": ",.1f"}],
        [{"item": n, "amount": mf(v, nd=1)} for n, v in fs["cap"]], unit="억원")
    t = fs["tax_ref"]
    deal.set("returns.fs_depreciation", mf(fs["depreciation"], nd=1))
    deal.set("returns.tax_engine", mf(t["tax_engine"], nd=1))
    deal.set("returns.tax_deducted", mf(t["tax_deducted"], nd=1))
    pay = t.get("payout_pct")
    deal.set_table("fs_tax", "법인세 산정(세전이익 − PFV 배당소득공제)", [
        {"key": "item", "label": "구분", "w": 2}, {"key": "amount", "label": "금액(억원)", "fmt": ",.1f"}], [
        {"item": "세전이익", "amount": mf(t["pre_tax"], nd=1)},
        {"item": "배당가능이익(세후 − 이익준비금)", "amount": mf(t["distributable"], nd=1)},
        {"item": f"이익 배당(배당가능이익의 {pay:,.0f}%)" if pay is not None else "이익 배당", "amount": mf(t["dividend"], nd=1)},
        {"item": "배당소득공제(90% 이상 배당 시)", "amount": mf(t["deduct"], nd=1)},
        {"item": "공제 후 과세표준", "amount": mf(t["base"], nd=1)},
        {"item": "법인세(지방소득세 포함)", "amount": mf(t["tax_engine"], nd=1)}], unit="억원")


def _vat_tables(deal, vs, mf):
    """부가세 매입세액 납부·조기환급 일정(연도별)과 필요 자금 한도."""
    deal.set("funding.vat_paid", mf(vs["paid"], nd=1))
    deal.set("funding.vat_peak", mf(vs["peak"], nd=1))
    deal.set("funding.vat_peak_month", Fact.model(vs["peak_month"], "개월", ["model.fin_statements"]))
    deal.set("funding.vat_interest", mf(vs["interest"], nd=1))
    rows = [{"period": r["period"], "paid": mf(r["paid"], nd=1), "refund": mf(r["refund"], nd=1),
             "end": mf(r["end"], nd=1), "peak": mf(r["peak"], nd=1)} for r in vs["years"]]
    deal.set_table("vat_schedule", "부가세 매입세액·환급 일정", [
        {"key": "period", "label": "연도"}, {"key": "paid", "label": "매입세액 납부", "fmt": ",.1f"},
        {"key": "refund", "label": "조기환급", "fmt": ",.1f"}, {"key": "end", "label": "연말 미환급 잔액", "fmt": ",.1f"},
        {"key": "peak", "label": "연중 최대 잔액", "fmt": ",.1f"}], rows, unit="억원")
