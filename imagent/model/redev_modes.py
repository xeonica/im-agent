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
                     "rev": mf(rev_nonres), "basis": "수입만 반영, 비주거 면적 구분 자료가 없어 공사비는 공동주택 행에 포함"})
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


REDEV_ONLY = (("union_ops_cost", "조합운영비"), ("union_loan_interest", "조합 대여금 이자"), ("appraisal_fee", "감정평가 수수료"))
REDEV_ONLY_WHY = {
    "union_ops_cost": "조합 총회 의결 예산 필요(공개 기준 없음) — assumptions.union_ops_cost",
    "union_loan_interest": "시공사·HUG 사업비 대여 조건 필요(공개 기준 없음) — assumptions.union_loan_interest",
    "appraisal_fee": "감정평가법인등의 보수에 관한 기준(국토부 고시) 요율표 원문을 못 읽어 빈칸 — assumptions.appraisal_fee",
}


def biz_modes(deal, p, res, src):
    prior = deal.get("planning.prior_asset_100m")
    if not res or prior.is_blank or not prior.value:
        return None
    mf = lambda v, u="억원", nd=1: Fact.model(None if v is None else round(v, nd), u, [src, "planning.prior_asset_100m"])
    rev, land, tdc = res["revenue"], res["land"], res["tdc"]
    spend = tdc - land
    # 재개발 방식에만 드는 비용 — 법정 요율이 없어 사용자 입력이 있을 때만 넣음(없으면 빈칸, 비례율에 미반영)
    extra_rows, extra = [], 0.0
    for key, label in REDEV_ONLY:
        f = deal.get(f"assumptions.{key}")
        if f.is_blank or f.value is None:
            extra_rows.append({"item": f"{label}(억원)", "redev": Fact.blank("억원", REDEV_ONLY_WHY[key]), "pfv": "해당 없음"})
        else:
            extra += f.value
            extra_rows.append({"item": f"{label}(억원)", "redev": Fact.model(round(f.value, 1), "억원", [f"assumptions.{key}"]),
                               "pfv": "해당 없음"})
    spend_r = spend + extra
    ratio = (rev - spend_r) / prior.value * 100
    lsrc = deal.get("estimates.land_cost") if deal.get("assumptions.land_cost").is_blank else deal.get("assumptions.land_cost")
    lnote = (lsrc.note or "").split(" — ")[0] if lsrc and not lsrc.is_blank else "입력값"
    rows = [
        {"item": "토지 확보", "redev": "조합원 종전자산 현물 출자", "pfv": "토지 매입(토지비 출처는 주석)"},
        {"item": "토지 금액(억원)", "redev": mf(prior.value), "pfv": mf(land)},
        {"item": "총수입(억원)", "redev": mf(rev), "pfv": mf(rev)},
        {"item": "총지출, 토지 제외(억원)", "redev": mf(spend), "pfv": mf(spend)},
        *extra_rows,
        {"item": "총사업비(억원)", "redev": mf(spend_r), "pfv": mf(tdc)},
        {"item": "비례율(%)", "redev": mf(ratio, "%"), "pfv": "해당 없음"},
        {"item": "권리가액 합계(억원)", "redev": mf(prior.value * ratio / 100), "pfv": "해당 없음"},
        {"item": "사업이익(억원)", "redev": "해당 없음", "pfv": mf(res["profit"])},
        {"item": "매출 대비 이익률(%)", "redev": "해당 없음", "pfv": mf(res.get("margin_pct"), "%")},
        {"item": "자기자본 IRR(%)", "redev": "해당 없음", "pfv": mf(res.get("equity_irr_pct"), "%")},
    ]
    deal.set_table("biz_modes", "사업 방식별 수지(재개발 방식 · 토지 매입 방식)", [
        {"key": "item", "label": "항목", "w": 2}, {"key": "redev", "label": "재개발 방식(종전자산·비례율)", "fmt": ",.1f", "w": 1.8},
        {"key": "pfv", "label": "토지 매입 방식(PFV)", "fmt": ",.1f", "w": 1.8}], rows, unit="억원",
        note="두 방식은 같은 총수입·총지출(토지 제외)을 쓰고 토지만 다르게 봄. 비례율 = (총수입 − 총지출) ÷ 종전자산(고시 정의). "
             "권리가액 = 종전자산 × 비례율, 조합원 분담금 = 조합원 분양가 − 권리가액(조합원 분양가·조합원 수는 공개 자료에 없어 빈칸). "
             "조합운영비·조합 대여금 이자·감정평가 수수료는 법정 요율이 없어(감정평가 보수 기준 원문 미확인) 입력값이 있을 때만 재개발 방식 총사업비와 비례율에 넣음. "
             "토지 매입 방식의 토지비 출처: " + lnote + ". 총지출에는 토지 매입 금융비 일부가 섞여 있을 수 있음")
    deal.review.append({"kind": "사업 방식 비교", "path": "tables.biz_modes",
                        "reason": f"재개발 방식 비례율 {ratio:,.1f}%(종전자산 {prior.value:,.1f}억원 기준) · 토지 매입 방식 "
                                  f"토지비 {land:,.1f}억원에 사업이익 {res['profit']:,.1f}억원 — 두 결과는 서로 다른 사업 방식이라 "
                                  "섞어 읽지 말 것. 실제 사업 방식(조합·신탁·PFV 매입) 확인 필요"})
    return {"ratio": ratio, "profit": res["profit"], "land": land}


# 필수사업비에서 빼는 항목(분양 연동 수수료 — 분양대금으로 지급)
SALE_LINKED = ("분양대행 수수료", "관리형토지신탁 수수료")


def completion_coverage(deal, p, res, src):
    """책임준공 재원 확보: 분양대금 없이 확정된 조달(자기자본 + 본PF 일시 인출분)이 준공까지 꼭 드는 사업비
    (토지 제외 공사비·용역·제세·판관비(분양 연동 수수료 제외)·금융비)를 얼마나 덮는지. 기준 비율은 대주·시공사마다
    달라 넣지 않음."""
    if not res:
        return None
    mf = lambda v, u="억원", nd=1: Fact.model(None if v is None else round(v, nd), u, [src])
    cats = res["cats"]
    need_parts = []
    for c in ("공사비", "용역비 및 부대비용", "제세공과금", "판매비 및 관리비", "금융비용"):
        v = sum(x for n, x in cats.get(c, []) if n not in SALE_LINKED)
        need_parts.append((c, v))
    need = sum(v for _, v in need_parts)
    land = sum(x for _, x in cats.get("토지비 등", []))
    eq = res["equity"] + (p.get("equity_b") or 0) + (p.get("equity_c") or 0)
    fixed = eq + res["pf_a"] + (res.get("pf_c") or 0)
    secured = fixed - land
    ratio = secured / need * 100 if need else None
    rows = [{"item": f"필수사업비 — {c}", "value": mf(v)} for c, v in need_parts]
    rows += [{"item": "필수사업비 합계(B)", "value": mf(need), "_total": True},
             {"item": "자기자본 + 본PF 일시 인출(Tr.A·C)", "value": mf(fixed)},
             {"item": "− 토지비 등", "value": mf(land)},
             {"item": "확보 재원(A)", "value": mf(secured), "_total": True},
             {"item": "확보 비율(A÷B, %)", "value": mf(ratio, "%")}]
    deal.set_table("completion_coverage", "책임준공 재원 확보(분양대금 제외)", [
        {"key": "item", "label": "항목", "w": 2.4}, {"key": "value", "label": "금액(억원)·비율", "fmt": ",.1f"}], rows,
        unit="억원", note="필수사업비 = 토지 제외 총사업비에서 분양대행·관리형신탁 수수료(분양대금으로 지급)를 뺀 값. "
                         "Tr.B(부족분 한도 인출)는 분양 실적에 따라 달라 확보 재원에서 뺌. 요구 확보 비율은 대주·시공사 심의 기준 확인")
    deal.set("funding.completion_coverage_pct", Fact.model(None if ratio is None else round(ratio, 1), "%", [src],
                                                          "확보 재원(자기자본 + Tr.A·C − 토지비) ÷ 필수사업비"))
    return {"ratio": ratio, "need": need, "secured": secured}
