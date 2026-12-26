"""모델 입력 읽기 — 가정값(assumptions.*)을 먼저 보고, 없으면 정해진 대체 경로(고시·수집값)를 본다.
입력이 비면 그 이름을 missing 에 모아 결과를 빈칸으로 만든다(숫자를 지어내지 않음)."""
from __future__ import annotations


class Inputs:
    def __init__(self, deal):
        self.deal = deal
        self.used: dict[str, str] = {}      # 이름 → 실제로 쓴 경로
        self.missing: list[str] = []

    def get(self, name: str, *paths: str, required: bool = True):
        for p in paths:
            f = self.deal.get(p)
            if not f.is_blank:
                self.used[name] = p
                return f.value
        if required and name not in self.missing:
            self.missing.append(name)
        return None

    def paths(self, *names: str) -> list[str]:
        return [self.used[n] for n in names if n in self.used]


# 분양형(주거 중심) 모델 입력 정의: 이름 → (경로 우선순위, 단위, 설명)
RESIDENTIAL_SALE = {
    "site_area_m2": (["assumptions.site_area_m2", "site.zone_net_area_m2", "site.parcels_area_m2"], "㎡",
                     "사업 대지면적(획지·순대지 기준). 대상지가 정비구역 안이면 구역 안 순대지 필지 합(근사)을 먼저 씀"),
    "far_pct": (["assumptions.far_pct", "planning.far_max_pct"], "%", "적용 용적률(없으면 고시 상한)"),
    "below_ratio_pct": (["assumptions.below_ratio_pct"], "%", "지하·용적률 제외 연면적 ÷ 지상 연면적"),
    "resi_share_pct": (["assumptions.resi_share_pct", "planning.residential_ratio_min_pct"], "%", "지상 연면적 중 주거 비율"),
    "resi_sale_ratio_pct": (["assumptions.resi_sale_ratio_pct"], "%", "주거 분양면적 ÷ 주거 지상연면적"),
    "comm_sale_ratio_pct": (["assumptions.comm_sale_ratio_pct"], "%", "비주거 분양면적 ÷ 비주거 지상연면적"),
    "resi_price_ppy": (["assumptions.resi_price_ppy", "planning.notice_sale_ppy"], "만원/평", "주거 분양가(공급평당)"),
    "comm_price_ppy": (["assumptions.comm_price_ppy"], "만원/평", "비주거 분양가(분양평당)"),
    "land_cost": (["assumptions.land_cost", "estimates.land_cost", "planning.prior_asset_100m"], "억원", "토지비(매입가 — 없으면 토지 실거래, 그다음 고시 종전자산 추정액)"),
    "acq_tax_pct": (["assumptions.acq_tax_pct"], "%", "토지 취득세 등 비율"),
    "construction_ppy": (["assumptions.construction_ppy", "planning.notice_build_ppy"], "만원/평", "공사비(연면적 평당 — 정비계획 고시 평균단가가 있으면 그 값)"),
    "design_pct": (["assumptions.design_pct"], "%", "설계·감리 ÷ 공사비"),
    "other_soft_pct": (["assumptions.other_soft_pct"], "%", "인허가·부담금·제경비 ÷ 공사비"),
    "sales_cost_pct": (["assumptions.sales_cost_pct"], "%", "분양경비 ÷ 분양수입"),
    "equity": (["assumptions.equity"], "억원", "자기자본(PFV 출자)"),
    "pf_loan": (["assumptions.pf_loan"], "억원", "본PF 대출 약정액"),
    "pf_rate_pct": (["assumptions.pf_rate_pct"], "%", "본PF 금리(연)"),
    "pf_fee_pct": (["assumptions.pf_fee_pct"], "%", "본PF 취급수수료 ÷ 대출액"),
    "construction_months": (["assumptions.construction_months"], "개월", "공사기간"),
    "sale_start_month": (["assumptions.sale_start_month"], "개월", "착공 후 분양 시작 월"),
    "initial_sale_pct": (["assumptions.initial_sale_pct"], "%", "분양 시작 달 계약률"),
    "deposit_pct": (["assumptions.deposit_pct"], "%", "계약금 비율"),
    "middle_pct": (["assumptions.middle_pct"], "%", "중도금 비율"),
    "start_date": (["assumptions.start_date"], None, "착공·PF 기표 예정월(YYYY-MM)"),
    "resi_large_share_pct": (["assumptions.resi_large_share_pct"], "%",
                             "주거 분양면적 중 85㎡ 초과 몫(부가세 과세분, 비우면 0 — 국민주택 규모 이하 면세)"),
    "bldg_ratio_pct": (["assumptions.bldg_ratio_pct"], "%",
                       "분양가 중 건물분 비율(부가세는 건물분에만, 비우면 분양 부가세를 빼지 않음)"),
}
RESIDENTIAL_SALE_OPTIONAL = {"start_date", "resi_large_share_pct", "bldg_ratio_pct"}

OFFICE_LEASE = {
    "tdc": (["assumptions.tdc", "cost.tdc"], "억원", "총사업비"),
    "noi_stabilized": (["assumptions.noi_stabilized", "revenue.noi_stabilized"], "억원", "안정화 NOI(연)"),
    "exit_cap_pct": (["assumptions.exit_cap_pct"], "%", "매각 Cap rate", ),
}
