"""물류센터 개발 PFV(준공 후 임대 → 매각). 계산 엔진은 오피스 개발(pfv_dev 'office')과 같다:
NOI = 임대료(렌트프리 반영)+관리비 수입 − 운영비, 매각가 = 향후 12개월 NOI ÷ 매각 Cap.
공사비 추정만 다르다: 사용자 템플릿의 건물신축단가표 '창고'(개산) × 비주거 공사비지수. 저온 설비는 별도공사로 넣는다."""
from __future__ import annotations

from . import office_dev as OD
from . import pfv_runner as R

NAME, KIND, COST_KIND = "logistics_dev", "office", "logistics"
SPEC = dict(OD.SPEC)
SPEC.update(dict([
    R.A("nla_py", "평", "임대면적(상온·저온 합계)"),
    R.A("rent_ppy", "만원/평", "월 임대료(평당, 상온·저온 면적 가중평균)"),
]))
OPTIONAL = OD.OPTIONAL
EXTRA = OD.EXTRA


def run(deal):
    return R.run(deal, NAME, KIND, SPEC, OPTIONAL, EXTRA, [
        {"layer": "사업", "name": "물류센터 개발·임대·매각", "detail": "매각가 {revenue.sale_value}억원"}])


def sensitivity(deal, base):
    R.sensitivity(deal, base, NAME, [
        ("기본안", {}), ("매각 Cap +0.5%p", {"exit_cap_pct": ("+", 0.5)}), ("매각 Cap -0.5%p", {"exit_cap_pct": ("+", -0.5)}),
        ("임대료 -10%", {"rent_ppy": 0.9}), ("임대율 -10%p", {"occupancy_pct": ("+", -10)}),
        ("공사비 +10%", {"construction_ppy": 1.10}), ("금리 +1%p", {"pf_rate_pct": ("+", 1.0), "bridge_rate_pct": ("+", 1.0)})],
        grid=(("임대료", ["rent_ppy"], [0.0, -0.05, -0.10, -0.15]), ("공사비", ["construction_ppy"], [0.0, 0.05, 0.10, 0.15])))
