"""정비·복합 주택개발 딜의 용도별 계산표와 사업 방식 비교표.

- 용도별 면적·공사비·수입: 지상층은 용도별 건물신축단가표 단가로 나눠 계산한 기준 금액 비율로 모델 공사비를 나눔
  (모델 공사비 = 연면적 × 공사비 단가, 합계가 같음). 수입은 모델의 용도별 수입 그대로.
- 사업 방식 비교: 재개발 방식(조합원이 종전자산을 현물로 내고 비례율로 정산)과 토지 매입 방식(PFV 가 토지를 사서
  개발이익을 가짐)을 같은 총수입·총지출(토지 제외)로 나란히. 두 결과를 섞지 않는다.
"""
from __future__ import annotations

from ..facts import Fact

M2_PER_PY = 3.305785


def use_split(deal, p, res, src):
    parts = (deal.meta.get("cost_estimate") or {}).get("use_parts")
    if not res or not parts:
        return None
    mf = lambda v, u="억원", nd=1: Fact.model(None if v is None else round(v, nd), u, [src])
    rv = res["rv"]
    base = sum(x["base_won"] for x in parts) or 1.0
    notice_unit = deal.val("planning.notice_build_ppy") is not None and p.get("construction_ppy") == deal.val("planning.notice_build_ppy")
    rev_home = (rv.get("resi_rev") or 0) + (rv.get("unsold_rev") or 0) + (rv.get("rental_rev") or 0)
    rev_nonres = (rv.get("comm_rev") or 0) + (rv.get("other_rev") or 0)
    label = {"아파트": "공동주택(분양·임대)", "오피스텔": "비주거(오피스텔·상가 등)"}
    rows, tot_m2 = [], 0.0
    has_nonres = any(not x["below"] and x["use"] != "아파트" for x in parts)
    for x in parts:
        if x["below"]:
            name, rev, basis = x["use"], 0.0, "수입 없음(주차·설비 면적)"
            if p.get("gfa_total_m2"):
                name, basis = "지하·용적률 제외 면적", "수입 없음 — 연면적이 고시 역산값이라 지상 제외 면적이 섞여 있음"
        elif x["use"] == "아파트":
            name, rev, basis = label["아파트"], rev_home, "분양·미분양·임대 수입"
        else:
            name, rev = label.get(x["use"], x["use"]), rev_nonres
            basis = "비주거 분양 수입 — 용도 구성 미상이라 오피스텔 단가 준용(추정)"
        tot_m2 += x["m2"]
        rows.append({"use": name, "area": mf(x["m2"], "㎡", 0), "unit": mf(x["unit_won"] * M2_PER_PY / 1e4, "만원/평", 0),
                     "constr": mf(res["constr"] * x["base_won"] / base), "rev": mf(rev), "basis": basis})
    if rev_nonres and not has_nonres:
        rows.insert(len(rows) - (1 if parts[-1]["below"] else 0),
                    {"use": "비주거(면적 미상)", "area": mf(None, "㎡"), "unit": mf(None, "만원/평"), "constr": mf(None),
                     "rev": mf(rev_nonres), "basis": "수입만 있음 — 비주거 면적을 못 나눠 공사비는 공동주택 행에 포함"})
    rows.append({"use": "합계", "area": mf(tot_m2, "㎡", 0), "unit": mf(None, "만원/평"), "constr": mf(res["constr"]),
                 "rev": mf(res["revenue"]), "basis": "", "_total": True})
    note = ("단가 = 건물신축단가표 2025 용도별 단가 × 공사비지수 보정(지상은 고층 보정, 지하는 할증 10%). "
            + ("공사비 합계는 정비계획 고시 평균단가 × 연면적이고, 용도별 금액은 단가표 기준 비율로 나눈 값"
               if notice_unit else "공사비 합계 = 연면적 × 모델 공사비 단가(물가·간접비 포함), 용도별 금액은 단가표 기준 비율로 나눈 값"))
    deal.set_table("use_split", "용도별 면적·공사비·수입", [
        {"key": "use", "label": "용도", "w": 2}, {"key": "area", "label": "면적(㎡)", "fmt": ",.0f"},
        {"key": "unit", "label": "단가표 단가(만원/평)", "fmt": ",.0f"}, {"key": "constr", "label": "공사비(억원)", "fmt": ",.1f"},
        {"key": "rev", "label": "수입(억원)", "fmt": ",.1f"}, {"key": "basis", "label": "근거", "w": 2.4}], rows,
        unit="억원", note=note)
    return rows


def biz_modes(deal, p, res, src):
    prior = deal.get("planning.prior_asset_100m")
    if not res or prior.is_blank or not prior.value:
        return None
    mf = lambda v, u="억원", nd=1: Fact.model(None if v is None else round(v, nd), u, [src, "planning.prior_asset_100m"])
    rev, land, tdc = res["revenue"], res["land"], res["tdc"]
    spend = tdc - land
    ratio = (rev - spend) / prior.value * 100
    lsrc = deal.get("estimates.land_cost") if deal.get("assumptions.land_cost").is_blank else deal.get("assumptions.land_cost")
    lnote = (lsrc.note or "").split(" — ")[0] if lsrc and not lsrc.is_blank else "입력값"
    rows = [
        {"item": "토지 확보", "redev": "조합원 종전자산 현물 출자", "pfv": "토지 매입(토지비 출처는 주석)"},
        {"item": "토지 금액(억원)", "redev": mf(prior.value), "pfv": mf(land)},
        {"item": "총수입(억원)", "redev": mf(rev), "pfv": mf(rev)},
        {"item": "총지출, 토지 제외(억원)", "redev": mf(spend), "pfv": mf(spend)},
        {"item": "총사업비(억원)", "redev": mf(spend), "pfv": mf(tdc)},
        {"item": "비례율(%)", "redev": mf(ratio, "%"), "pfv": "해당 없음"},
        {"item": "사업이익(억원)", "redev": "해당 없음", "pfv": mf(res["profit"])},
        {"item": "매출 대비 이익률(%)", "redev": "해당 없음", "pfv": mf(res.get("margin_pct"), "%")},
        {"item": "자기자본 IRR(%)", "redev": "해당 없음", "pfv": mf(res.get("equity_irr_pct"), "%")},
    ]
    deal.set_table("biz_modes", "사업 방식별 수지(재개발 방식 · 토지 매입 방식)", [
        {"key": "item", "label": "항목", "w": 2}, {"key": "redev", "label": "재개발 방식(종전자산·비례율)", "fmt": ",.1f", "w": 1.8},
        {"key": "pfv", "label": "토지 매입 방식(PFV)", "fmt": ",.1f", "w": 1.8}], rows, unit="억원",
        note="두 방식은 같은 총수입·총지출(토지 제외)을 쓰고 토지만 다르게 봄. 비례율 = (총수입 − 총지출) ÷ 종전자산(고시 정의). "
             "토지 매입 방식의 토지비 출처: " + lnote + ". 총지출에는 토지 매입 금융비 일부가 섞여 있을 수 있음")
    deal.review.append({"kind": "사업 방식 비교", "path": "tables.biz_modes",
                        "reason": f"재개발 방식 비례율 {ratio:,.1f}%(종전자산 {prior.value:,.1f}억원 기준) · 토지 매입 방식 "
                                  f"토지비 {land:,.1f}억원에 사업이익 {res['profit']:,.1f}억원 — 두 결과는 서로 다른 사업 방식이라 "
                                  "섞어 읽지 말 것. 실제 사업 방식(조합·신탁·PFV 매입) 확인 필요"})
    return {"ratio": ratio, "profit": res["profit"], "land": land}
