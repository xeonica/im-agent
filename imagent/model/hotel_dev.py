"""호텔 개발 PFV(준공 후 임차형 마스터리스 → 매각). 계산 엔진은 오피스 개발(pfv_dev 'office')과 같다:
NOI = 운영사 임대료(연면적 평당 환산) − 소유자 부담 비용, 매각가 = 향후 12개월 NOI ÷ 매각 Cap.
위탁운영형(객실 매출·GOP)은 실물 호텔(op_hotel) 모델을 쓰고, 개발 단계에서는 임대료 계약을 전제로 본다.
공사비 추정은 단가표에 호텔이 없어 '기숙사'(객실형 숙박 구조) 대용 — 연회·주방·FF&E 는 별도공사로 넣는다."""
from __future__ import annotations

from . import office_dev as OD
from . import pfv_runner as R

NAME, KIND, COST_KIND = "hotel_dev", "office", "hotel"
SPEC = dict(OD.SPEC)
SPEC.update(dict([
    R.A("nla_py", "평", "임대면적(마스터리스 대상 연면적)"),
    R.A("rent_ppy", "만원/평", "월 임대료(평당, 운영사 고정 임대료 환산)"),
    R.A("mgmt_ppy", "만원/평", "월 관리비 수입(평당, 마스터리스면 보통 0)"),
    R.A("occupancy_pct", "%", "임대율(마스터리스면 100)"),
]))
OPTIONAL = OD.OPTIONAL
EXTRA = OD.EXTRA


def run(deal):
    return R.run(deal, NAME, KIND, SPEC, OPTIONAL, EXTRA, [
        {"layer": "사업", "name": "호텔 개발·임대(마스터리스)·매각", "detail": "매각가 {revenue.sale_value}억원"}])


def sensitivity(deal, base):
    R.sensitivity(deal, base, NAME, [
        ("기본안", {}), ("매각 Cap +0.5%p", {"exit_cap_pct": ("+", 0.5)}), ("매각 Cap -0.5%p", {"exit_cap_pct": ("+", -0.5)}),
        ("임대료 -10%", {"rent_ppy": 0.9}), ("공사비 +10%", {"construction_ppy": 1.10}),
        ("공기 +6개월", {"construction_months": ("+", 6)}), ("금리 +1%p", {"pf_rate_pct": ("+", 1.0), "bridge_rate_pct": ("+", 1.0)})],
        grid=(("임대료", ["rent_ppy"], [0.0, -0.05, -0.10, -0.15]), ("공사비", ["construction_ppy"], [0.0, 0.05, 0.10, 0.15])))
