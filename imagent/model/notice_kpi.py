"""정비계획 고시 대조 KPI — 모델이 고시와 얼마나 차이 나는지 잰다.

두 가지로 돌린다.
- 준용 모델: IM 에 쓰는 실제 결과. 고시 값(공사비 평균단가·민감도 역산 연면적·사업수입·총지출·종전자산)을 입력으로 씀.
- 고시 없이(블라인드): 고시의 금액·단가 값을 지우고 같은 딜을 다시 추정·계산. 모델 자체(단가표·면적 기본값·
  비용 항목)가 공개자료만으로 고시에 얼마나 가까운지 — 이 차이를 줄이는 것이 모델 개선 KPI.
고시의 물리 값(대지·용적률·세대수·층수)과 종전자산(토지 기준)은 두 경우 모두 그대로 둔다(토지는 비교 대상이 아님).
"""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

from ..deal import Deal
from ..facts import Fact
from .. import sectors

# 블라인드에서 지우는 고시 금액·단가 값(물리 값·종전자산은 남김)
BLIND_BLANK = ("planning.rev_resi_sale_100m", "planning.rev_nonres_100m", "planning.rev_rental_100m",
               "planning.notice_rev_total_100m", "planning.notice_cost_total_100m", "planning.est_ratio_pct",
               "planning.notice_build_ppy", "planning.notice_build_step_pct", "planning.notice_ratio_build_low_pct",
               "planning.notice_ratio_build_high_pct", "planning.notice_build_cost_100m", "planning.notice_gfa_total_m2",
               "planning.notice_sale_ppy")

# KPI 목표(모델 블라인드 오차, 고시 대비). 판정 기준일 뿐 가정값 아님
TARGETS = {"construction": 10.0, "spend": 15.0, "revenue": 10.0, "ratio": 10.0}
RATIO_NEEDS = ("spend", "revenue")   # 비례율 달성은 이 두 항목이 함께 목표 안일 때만
BASELINE = Path(__file__).resolve().parents[1] / "data" / "notice_kpi_baseline.yaml"

ITEMS = (  # key, 항목, 단위, 오차 방식(pct=상대 %, pp=%p)
    ("construction", "공사비(예비비 포함)", "억원", "pct"),
    ("build_ppy", "공사비 연면적 평당", "만원/평", "pct"),
    ("gfa", "공사비 산정 연면적", "㎡", "pct"),
    ("spend", "총지출(토지·종전자산 제외)", "억원", "pct"),
    ("revenue", "총수입", "억원", "pct"),
    ("ratio", "비례율((총수입−총지출)÷종전자산)", "%", "pp"),
)


def _cat(deal, name):
    for r in (deal.table("cost_breakdown") or {}).get("rows") or []:
        if r.get("item") == name:
            v = getattr(r.get("amount"), "value", None)
            return v
    return None


def measure(deal) -> dict:
    """딜의 현재 모델 결과를 KPI 항목 값으로."""
    v = deal.val
    constr = _cat(deal, "공사비")
    gfa = v("building.gfa_total_m2")
    tdc, land, rev = v("cost.tdc"), v("cost.land"), v("revenue.total")
    c = v("planning.prior_asset_100m")
    num = lambda x: isinstance(x, (int, float))
    spend = tdc - (land or 0) if num(tdc) else None
    return {"construction": constr,
            "build_ppy": constr * 1e4 / (gfa / 3.305785) if num(constr) and num(gfa) and gfa else None,
            "gfa": gfa, "spend": spend, "revenue": rev,
            "ratio": (rev - spend) / c * 100 if num(rev) and num(spend) and num(c) and c else None}


def notice_values(deal) -> dict:
    v = deal.val
    A, B, C = v("planning.notice_rev_total_100m"), v("planning.notice_cost_total_100m"), v("planning.prior_asset_100m")
    return {"construction": v("planning.notice_build_cost_100m"), "build_ppy": v("planning.notice_build_ppy"),
            "gfa": v("planning.notice_gfa_total_m2"), "spend": B, "revenue": A,
            "ratio": v("planning.est_ratio_pct")}


def blind_run(deal) -> Deal:
    """고시 금액·단가 값을 지우고 추정·모델을 다시 돌린 복사본."""
    from ..estimate import estimator
    from . import MODELS
    d = Deal(copy.deepcopy(deal.to_dict()))
    d.facts.pop("estimates", None)
    for p in BLIND_BLANK:
        d.set(p, Fact.blank(note="KPI 블라인드: 고시 값 제외"))
    d.review = []
    estimator.run(d)
    MODELS[sectors.get(d.meta.get("sector")).model].run(d)
    return d


def _err(kind, model, ref):
    if not isinstance(model, (int, float)) or not isinstance(ref, (int, float)) or (kind == "pct" and not ref):
        return None
    return (model - ref) / ref * 100 if kind == "pct" else model - ref


def baseline() -> dict:
    return (yaml.safe_load(BASELINE.read_text(encoding="utf-8")) or {}) if BASELINE.exists() else {}


def attach(deal) -> dict | None:
    """고시가 있는 딜이면 KPI 를 재서 표·검토 메모·meta 로 남긴다."""
    sid = deal.meta.get("notice_registry")
    if not sid or deal.get("planning.notice_cost_total_100m").is_blank or deal.val("cost.tdc") is None:
        deal.meta["notice_kpi"] = None
        return None
    ref, fit = notice_values(deal), measure(deal)
    blind = measure(blind_run(deal))
    out, rows = {"notice": sid, "items": {}}, []
    mf = lambda x, u, nd=1: Fact.model(None if x is None else round(x, nd), u, ["model.notice_kpi"])
    for key, label, unit, kind in ITEMS:
        eb, ef = _err(kind, blind[key], ref[key]), _err(kind, fit[key], ref[key])
        tgt = TARGETS.get(key)
        ok = None if eb is None or tgt is None else abs(eb) <= tgt
        offset = False
        if key == "ratio" and ok:
            # 총지출·총수입이 둘 다 목표 밖인데 서로 상쇄돼 비례율만 맞은 경우는 달성으로 세지 않는다
            parts = [out["items"].get(k, {}).get("pass") for k in RATIO_NEEDS]
            if not all(parts):
                ok, offset = False, True
        out["items"][key] = {"notice": ref[key], "fit": fit[key], "blind": blind[key], "err_blind": eb, "err_fit": ef,
                             "target": tgt, "pass": ok}
        eu = "%p" if kind == "pp" else "%"
        rows.append({"item": label, "notice": mf(ref[key], unit), "fit": mf(fit[key], unit), "blind": mf(blind[key], unit),
                     "err": mf(eb, eu), "target": ("±" + f"{tgt:g}{eu}") if tgt else "참고",
                     "judge": "—" if ok is None else ("달성" if ok else "미달(총지출·총수입 오차 상쇄)" if offset else "미달")})
    deal.set_table("notice_kpi", "고시 대조 KPI(모델 오차)", [
        {"key": "item", "label": "항목", "w": 2.2}, {"key": "notice", "label": "고시", "fmt": ",.1f"},
        {"key": "fit", "label": "준용 모델", "fmt": ",.1f"}, {"key": "blind", "label": "고시 없이 모델", "fmt": ",.1f"},
        {"key": "err", "label": "오차(고시 없이)", "fmt": "+,.1f"}, {"key": "target", "label": "목표"},
        {"key": "judge", "label": "판정"}], rows,
        note="고시 없이 모델 = 고시의 금액·단가 값을 지우고 공개자료 추정만으로 다시 계산. 공사비·연면적 고시값은 민감도표 역산(확인 필요)")
    main = [k for k in TARGETS if out["items"][k]["pass"] is not None]
    passed = sum(out["items"][k]["pass"] for k in main)
    out["passed"], out["total"] = passed, len(main)
    deal.meta["notice_kpi"] = out
    parts = [f"{lab} {out['items'][k]['err_blind']:+.1f}{'%p' if kd == 'pp' else '%'}"
             for k, lab, _, kd in ITEMS if k in TARGETS and out["items"][k]["err_blind"] is not None]
    if any(r["judge"].startswith("미달(") for r in rows):
        parts.append("비례율은 총지출·총수입 오차가 서로 상쇄돼 맞은 것이라 미달로 셈")
    deal.review.append({"kind": "고시 대조 KPI", "path": "tables.notice_kpi",
                        "reason": f"고시 없이 돌린 모델 오차(목표 공사비 ±10%·총지출 ±15%·총수입 ±10%·비례율 ±10%p) "
                                  f"{passed}/{len(main)} 달성 — " + ", ".join(parts)
                                  + ". IM 결과는 고시 값을 준용함"})
    return out
