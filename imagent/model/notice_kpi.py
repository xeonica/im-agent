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

# 모델 규칙을 맞추는 데 쓴 고시(표본 안). 여기서 잰 오차는 맞춤 결과라 낙관적 — 표본 밖 고시 오차와 나눠 본다.
# 분양 공동주택 용적률 제외 면적 76.2%(benchmarks.yaml housing_excl_gfa_ratio_pct)를 이 4건으로 만듦
CALIBRATION_NOTICES = {"SEOUL_2026_531_SEUN641": "연면적 배율", "SEOUL_2026_215_HYOCHANG": "연면적 배율",
                       "JUNGNANG_2026_32_MYEONMOK7": "연면적 배율", "SEOUL_2025_269_MACHEON2": "연면적 배율"}

# KPI 목표(모델 블라인드 오차, 고시 대비). 판정 기준일 뿐 가정값 아님
TARGETS = {"construction": 10.0, "spend": 15.0, "revenue": 10.0, "ratio": 10.0}
RATIO_NEEDS = ("spend", "revenue")   # 비례율 달성은 이 두 항목이 함께 목표 안일 때만
BASELINE = Path(__file__).resolve().parents[1] / "data" / "notice_kpi_baseline.yaml"
SERVER_ERRORS = Path(__file__).resolve().parents[1] / "data" / "notice_kpi_server.yaml"
RANGE_ITEMS = (("spend", "총지출(토지 제외)", "억원"), ("revenue", "총수입", "억원"))   # 표본 2건 이상인 항목만
RANGE_SECTORS = ("dev_residential",)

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


def blind_run(deal, land_zero: bool = False) -> Deal:
    """고시 금액·단가 값을 지우고 추정·모델을 다시 돌린 복사본.
    land_zero=True: 토지를 사지 않는(조합원 현물 출자) 재개발 방식 — 토지비 0으로 두어 토지 매입 금융비가 빠진 지출(KPI 기준)."""
    from ..estimate import estimator
    from . import MODELS
    d = Deal(copy.deepcopy(deal.to_dict()))
    d.facts.pop("estimates", None)
    for p in BLIND_BLANK:
        d.set(p, Fact.blank(note="KPI 블라인드: 고시 값 제외"))
    if land_zero:
        d.set("assumptions.land_cost", Fact.model(0.0, "억원", ["model.notice_kpi"], note="KPI: 재개발 방식(토지 매입 없음)"))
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
        if not sid:
            attach_range(deal)
        return None
    ref, fit = notice_values(deal), measure(deal)
    # 고시는 조합원이 토지를 현물로 내는 재개발 방식이라 총지출에 토지 매입 금융비가 없다. 고시 없이 모델도 토지비 0으로
    # 돌려(재개발 방식) 견준다. 토지를 사는 PFV 방식 값은 참고(범위 계산·진단)로 남긴다.
    bz = blind_run(deal, land_zero=True)
    blind = measure(bz)
    cats = {r["item"]: getattr(r.get("amount"), "value", None)
            for r in (bz.table("cost_breakdown") or {}).get("rows") or [] if r.get("item") not in ("합계", "토지비 등")}
    try:
        bp = blind_run(deal)
        ps = measure(bp)["spend"]
        pf = {r["item"]: getattr(r.get("amount"), "value", None)
              for r in (bp.table("cost_breakdown") or {}).get("rows") or []}.get("금융비용")
        blind_pfv = {"spend": None if ps is None else round(ps, 1), "finance": None if pf is None else round(pf, 1),
                     "err": None if _err("pct", ps, ref["spend"]) is None else round(_err("pct", ps, ref["spend"]), 1)}
    except Exception as e:   # 참고값이 실패해도 KPI 는 그대로
        blind_pfv = {"error": str(e)[:120]}
    calib = CALIBRATION_NOTICES.get(sid)
    out, rows = {"notice": sid, "items": {}, "calibration": calib}, []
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
        note="고시 없이 모델 = 고시의 금액·단가 값을 지우고 공개자료 추정만으로 다시 계산. 공사비·연면적 고시값은 민감도표 역산(확인 필요). "
             + (f"이 고시는 모델 규칙({calib})을 맞추는 데 쓴 표본 안 고시라 오차가 낙관적으로 나옴" if calib else
                "이 고시는 모델 규칙을 맞추는 데 쓰지 않은 표본 밖 고시"))
    out["blind_cats"] = {k: round(v, 1) for k, v in cats.items() if isinstance(v, (int, float))}
    out["blind_pfv"] = blind_pfv
    if out["blind_cats"]:
        bpv = out.get("blind_pfv") or {}
        num = lambda x: isinstance(x, (int, float))  # noqa: E731
        deal.review.append({"kind": "고시 없이 모델 지출 구성", "path": "tables.notice_kpi",
                            "reason": "고시 없이 돌린 모델(재개발 방식, 토지 매입 없음)의 토지 제외 지출: " + ", ".join(
                                f"{k} {v:,.0f}억원" for k, v in out["blind_cats"].items())
                                      + (f". 토지를 사는 PFV 방식이면 총지출 {bpv['spend']:,.0f}억원·금융비 {bpv['finance']:,.0f}억원"
                                         f"(고시 대비 {bpv['err']:+.1f}%) — 토지 매입 금융비가 더해진 값이라 고시와 직접 견주지 않음"
                                         if all(num(bpv.get(k)) for k in ("spend", "finance", "err")) else "")})
    rd = revenue_parts(bz, deal)
    out["blind_rev"] = rd
    if rd.get("text"):
        deal.review.append({"kind": "고시 없이 모델 수입 구성", "path": "tables.notice_kpi", "reason": rd["text"]})
    out["fit_check"] = fit_check(out)
    if not out["fit_check"]["pass"]:
        deal.review.append({"kind": "고시 준용 불일치", "path": "tables.notice_kpi",
                            "reason": "IM 결과가 고시와 다름: " + ", ".join(
                                f"{lab} {e:+.1f}{u}" for lab, e, u in out["fit_check"]["bad"])
                                      + " — 고시가 있는 딜은 총지출·총수입·비례율이 고시와 같아야 함"})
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
                                  + ". IM 결과는 고시 값을 준용함. "
                                  + (f"표본 안 고시({calib} 규칙을 만드는 데 씀)라 오차가 낙관적" if calib else "표본 밖 고시(규칙에 쓰지 않음)")})
    return out


def revenue_parts(bz, deal) -> dict:
    """고시 없이 돌린 모델의 총수입을 세대수 × 공급면적 × 분양가와 비주거·임대 수입으로 풀고, 고시 사업수입표와 나란히 적는다.
    고시 쪽은 원문에 있는 값만(분양 세대수·임대 세대수·분양/임대/비주거 수입·84형 일반분양가) 쓴다."""
    I = lambda n: bz.val(f"model_inputs.{n}")   # noqa: E731
    V = deal.val
    num = lambda x: isinstance(x, (int, float))   # noqa: E731
    us, as_, ps = I("units_small"), I("area_small_m2"), I("price_small_ppy")
    ul, al, pl = I("units_large") or 0, I("area_large_m2") or 0, I("price_large_ppy") or 0
    if not all(num(x) for x in (us, as_, ps)):
        return {}
    py = 3.305785
    units = us + ul
    area_py = (us * as_ + ul * al) / py
    resi = (us * as_ / py * ps + ul * al / py * pl) / 1e4
    rows = {r.get("item"): getattr(r.get("value"), "value", None) for r in (bz.table("revenue_summary") or {}).get("rows") or []}
    comm = sum(v for k, v in rows.items() if num(v) and ("근생" in str(k) or "비주거" in str(k)))
    rent = sum(v for k, v in rows.items() if num(v) and "임대주택" in str(k))
    out = {"units": units, "area_py_per_unit": area_py / units if units else None,
           "price_ppy": resi * 1e4 / area_py if area_py else None, "resi": resi, "nonres": comm, "rental": rent,
           "total": bz.val("revenue.total")}
    nu_sale, nu_rent = V("planning.units_sale"), V("planning.units_rental")
    if not num(nu_sale):
        a, b = V("planning.units_sale_small"), V("planning.units_sale_large")
        nu_sale = (a or 0) + (b or 0) if num(a) or num(b) else None
    n_resi, n_rent, n_non = V("planning.rev_resi_sale_100m"), V("planning.rev_rental_100m"), V("planning.rev_nonres_100m")
    n_tot, n_ppy = V("planning.notice_rev_total_100m"), V("planning.notice_sale_ppy")
    out["notice"] = {"units_sale": nu_sale, "units_rental": nu_rent, "resi": n_resi, "rental": n_rent, "nonres": n_non,
                     "total": n_tot, "sale_ppy_84": n_ppy,
                     "per_unit": n_resi / nu_sale if num(n_resi) and num(nu_sale) and nu_sale else None}
    pf = bz.get("model_inputs.price_small_ppy")
    basis = (pf.note or "")[:60] if pf and not pf.is_blank else ""
    m = (f"분양 {units:,.0f}세대 × 세대당 공급 {out['area_py_per_unit']:,.1f}평 × 평당 {out['price_ppy']:,.0f}만원 "
         f"= 공동주택 {resi:,.0f}억원(분양률 전)"
         + (f", 비주거 {comm:,.0f}억원" if comm else "") + (f", 임대 {rent:,.0f}억원" if rent else ", 임대 수입 0원")
         + (f" — 분양가 근거: {basis}" if basis else ""))
    nparts = []
    if num(nu_sale):
        nparts.append(f"분양 {nu_sale:,.0f}세대" + (f"(임대 {nu_rent:,.0f}세대 별도)" if num(nu_rent) else ""))
    if num(n_resi):
        nparts.append(f"공동주택 분양수입 {n_resi:,.0f}억원" + (f"(세대당 {out['notice']['per_unit']:,.1f}억원)"
                                                         if out["notice"]["per_unit"] else ""))
    if num(n_rent):
        nparts.append(f"임대 {n_rent:,.0f}억원")
    if num(n_non):
        nparts.append(f"비주거 {n_non:,.0f}억원")
    if num(n_ppy):
        nparts.append(f"84형 일반분양가 평당 {n_ppy:,.0f}만원")
    if not nparts and num(n_tot):
        nparts.append(f"총수입 {n_tot:,.0f}억원(항목 내역 없음)")
    out["text"] = ("고시 없이 돌린 모델 수입: " + m + ". 고시: " + ", ".join(nparts)
                   + (f". 모델 세대당 {resi / units:,.1f}억원" if units else "")
                   + " — 고시 분양수입에는 조합원 분양분이 조합원 분양가로 들어 있어 일반분양가보다 낮을 수 있음")
    dm, dn = deal.val("market.comps_dong_ppy_median"), deal.val("market.comps_dong_count")
    gm, gn = deal.val("market.comps_ppy_median"), deal.val("market.comps_count")
    if num(dm) and num(dn):
        out["dong"] = {"median": dm, "n": dn, "gu_median": gm, "gu_n": gn}
        out["text"] += (f". 참고: 같은 법정동 아파트 거래 {dn:,.0f}건 전용평당 중앙값 {dm:,.0f}만원"
                        + (f"(구 전체 최근 {gn:,.0f}건 {gm:,.0f}만원)" if num(gm) and num(gn) else ""))
    ps = deal.meta.get("presale_stats") or {}
    if ps.get("all"):
        out["presale"] = ps
        lab = (("all", "전체"), ("pre", f"고시 공고일({ps.get('notice_date')}) 전"), ("dong", "같은 동·공고일 전"))
        parts = [f"{t} {st['houses']}단지 {st['n']}개 주택형 중앙값 {st['median']:,.0f}만원·세대 가중 {st['wavg']:,.0f}만원·"
                 f"공급면적 {st['area']:,.1f}㎡(마지막 공고 {st['latest']})" for k, t in lab if (st := ps.get(k))]
        out["text"] += f". 참고: {ps.get('gu')} 청약홈 분양 공급평당 최고분양가 — " + "; ".join(parts)
    rs = deal.meta.get("resale_stats") or {}
    if rs.get("median"):
        out["resale"] = rs
        out["text"] += (f". 참고: 분양권 전매 실거래({rs['window']}) {rs['n']:,}건 전용평당 중앙값 {rs['median']:,.0f}만원"
                        f"({rs['first']}~{rs['last']}, 분양가에 웃돈이 더해진 값)")
    return out


# 고시 준용 검사: IM 결과(준용 모델)가 고시와 같아야 하는 항목과 허용 차이(반복 계산 반올림 수준)
FIT_CHECK = (("spend", "총지출(토지 제외)", 0.5, "%"), ("revenue", "총수입", 0.5, "%"), ("ratio", "비례율", 0.5, "%p"))


def fit_check(out: dict) -> dict:
    """notice_kpi 결과에서 준용 모델이 고시와 일치하는지 판정. 고시에 값이 없는 항목은 건너뜀."""
    items, bad = {}, []
    for key, label, tol, unit in FIT_CHECK:
        e = (out.get("items") or {}).get(key, {}).get("err_fit")
        if e is None:
            continue
        items[key] = round(e, 2)
        if abs(e) > tol:
            bad.append((label, e, unit))
    return {"pass": not bad, "items": items, "bad": bad}


def server_errors() -> dict:
    return (yaml.safe_load(SERVER_ERRORS.read_text(encoding="utf-8")) or {}) if SERVER_ERRORS.exists() else {}


def attach_range(deal) -> dict | None:
    """고시가 없는 주택 정비·복합 딜: 등록한 고시들에서 서버로 잰 모델 오차만큼 실제 값이 벌어질 수 있는 범위를 붙인다.
    실제 ≈ 모델 ÷ (1 + 오차). 범위 폭은 표본 오차의 최소~최대이고 신뢰구간이 아님."""
    if deal.meta.get("sector") not in RANGE_SECTORS or deal.val("cost.tdc") is None:
        deal.meta["notice_kpi_range"] = None
        return None
    se = server_errors()
    samples = [s_ for s_ in (se.get("notices") or {}).values() if s_.get("range", True)]   # 수집 실패 표본(range: false) 제외
    fit = measure(deal)
    mf = lambda x, u, nd=1: Fact.model(None if x is None else round(x, nd), u, ["model.notice_kpi"])
    rows, out = [], {"measured": se.get("measured"), "n": len(samples), "items": {}}
    for key, label, unit in RANGE_ITEMS:
        # 고시 없는 딜의 모델 값은 토지를 사는 PFV 방식이라, 같은 방식으로 잰 오차(spend_pfv)가 있으면 그것을 씀
        rk = f"{key}_pfv" if any(isinstance(s_.get(f"{key}_pfv"), (int, float)) for s_ in samples) else key
        # range_exclude: 원인을 다 못 고친 항목은 그 표본에서만 뺌(예: 마천2 총수입)
        errs = [s_[rk] for s_ in samples if isinstance(s_.get(rk), (int, float)) and key not in (s_.get("range_exclude") or ())]
        m = fit.get(key)
        if len(errs) < 2 or not isinstance(m, (int, float)):
            continue
        implied = sorted(m / (1 + e / 100) for e in errs if e > -100)
        lo, hi = implied[0], implied[-1]
        out["items"][key] = {"model": m, "low": lo, "high": hi, "err_min": min(errs), "err_max": max(errs), "n": len(errs)}
        rows.append({"item": label, "model": mf(m, unit), "low": mf(lo, unit), "high": mf(hi, unit),
                     "emin": mf(min(errs), "%"), "emax": mf(max(errs), "%"), "n": mf(len(errs), "건", 0)})
    if not rows:
        deal.meta["notice_kpi_range"] = None
        return None
    outside = []
    for key, label, _ in RANGE_ITEMS:
        it = out["items"].get(key)
        if it and not (it["low"] <= it["model"] <= it["high"]):
            side = "밑" if it["model"] < it["low"] else "위"
            sign = "적게" if side == "밑" else "많게"
            outside.append(f"{label}은 표본 고시 모두에서 모델이 실제보다 {sign} 잡혀 모델 값이 범위 {side}에 있음")
    out["outside"] = outside
    deal.set_table("notice_kpi_range", "고시 없는 딜의 모델 오차 범위", [
        {"key": "item", "label": "항목", "w": 1.8}, {"key": "model", "label": "모델 값", "fmt": ",.1f"},
        {"key": "low", "label": "범위 하한", "fmt": ",.1f"}, {"key": "high", "label": "범위 상한", "fmt": ",.1f"},
        {"key": "emin", "label": "표본 오차 최소", "fmt": "+,.1f"}, {"key": "emax", "label": "표본 오차 최대", "fmt": "+,.1f"},
        {"key": "n", "label": "표본", "fmt": ",d"}], rows, unit="억원",
        note="범위 = 모델 값 ÷ (1 + 등록 고시에서 잰 모델 오차). 표본이 서울 정비사업 고시 몇 건뿐이라 통계적 신뢰구간이 아님"
             + ("".join(f". {o}" for o in outside)))
    deal.meta["notice_kpi_range"] = out
    parts = [f"{lab} {out['items'][k]['low']:,.0f}~{out['items'][k]['high']:,.0f}억원(모델 {out['items'][k]['model']:,.0f}억원)"
             for k, lab, _ in RANGE_ITEMS if k in out["items"]]
    deal.review.append({"kind": "모델 오차 범위", "path": "tables.notice_kpi_range",
                        "reason": "정비계획 고시가 없어 고시와 맞춰 볼 수 없음 — 등록한 고시 " + f"{len(samples)}건"
                                  "에서 잰 모델 오차를 그대로 적용한 범위: " + ", ".join(parts)
                                  + ". 표본이 적고 모두 서울 정비사업이라 신뢰구간이 아님 — 정비계획·사업계획 수치를 넣으면 그 값을 씀"})
    return out
