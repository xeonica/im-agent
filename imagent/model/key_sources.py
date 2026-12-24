"""주요 숫자 출처·기준일 표 한 장 — 대시보드에 나오는 핵심 숫자가 어디서, 언제 기준으로, 어떤 방식으로 왔는지.

값 칸은 원래 Fact 를 그대로 쓴다(숫자 대조에서 같은 값으로 잡힘). 출처 이름·기준일은 출처 장부에서 옮긴다.
"""
from __future__ import annotations

import datetime as dt

from ..facts import Fact

KEYS = {
    "development": [
        ("총사업비", "cost.tdc"), ("총수입", "revenue.total"), ("사업이익", "returns.profit"),
        ("매출 대비 이익률", "returns.margin_pct"), ("자기자본 IRR", "returns.equity_irr_pct"),
        ("대지면적(필지 합)", "site.parcels_area_m2"), ("연면적", "building.gfa_total_m2"),
        ("상한 용적률(고시)", "planning.far_max_pct"), ("공사비(평당)", "model_inputs.construction_ppy"),
        ("분양률 가정", "model_inputs.sale_rate_pct"), ("본PF 금리", "model_inputs.pf_rate_pct"),
        ("주변 실거래 평당 중위", "market.comps_ppy_median"), ("국고채 3년", "market.rate_ktb3y_pct")],
    "operating": [
        ("매입가", "cost.purchase_price"), ("1년차 NOI", "revenue.noi_y1"), ("Going-in Cap", "returns.going_in_cap_pct"),
        ("매각 Cap 가정", "model_inputs.exit_cap_pct"), ("자기자본 IRR", "returns.levered_irr_pct"),
        ("무차입 IRR", "returns.unlevered_irr_pct"), ("임대면적", "model_inputs.nla_py"),
        ("임대율 가정", "model_inputs.occupancy_pct"), ("권역 공실률", "market.vacancy_pct"),
        ("대출 금리", "model_inputs.loan_rate_pct"), ("대출금", "finance.loan"),
        ("대지면적(필지 합)", "site.parcels_area_m2"), ("국고채 3년", "market.rate_ktb3y_pct")],
}
METHOD = {"api": "공공 API", "document": "문서·리서치", "human": "입력·가정", "model": "모델 계산"}


def build(deal, kind):
    rows = []
    for label, path in KEYS["operating" if kind == "operating" else "development"]:
        f = deal.get(path)
        if f.is_blank:
            continue
        src = deal.ledger.get(f.source_id) if f.source_id else None
        as_of = f.as_of or (src.as_of if src else None) or (src.retrieved_at[:10] if src and src.retrieved_at else None)
        if f.method == "model":
            as_of = as_of or deal.meta.get("date") or f"작성일 {dt.date.today().isoformat()}"
        how = METHOD.get(f.method or "", f.method or "")
        if f.note and "추정" in f.note:
            how = "추정 — 확인 필요"
        unit = f" ({f.unit})" if f.unit else ""
        rows.append({"item": f"{label}{unit}", "value": f, "source": src.title if src else "출처 없음",
                     "as_of": str(as_of or "기준일 없음"), "how": how})
    if not rows:
        return None
    deal.set("key_sources.count", Fact.model(len(rows), "개", ["tables.key_sources"]))
    deal.set_table("key_sources", "주요 숫자 출처·기준일", [
        {"key": "item", "label": "항목", "w": 2.0}, {"key": "value", "label": "값", "w": 1.0},
        {"key": "source", "label": "출처", "w": 2.8}, {"key": "as_of", "label": "기준일", "w": 1.0},
        {"key": "how", "label": "방식", "w": 1.1}], rows, note="빈칸 값은 표에서 뺌")
    return rows
