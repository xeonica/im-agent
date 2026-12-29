"""복합건물(오피스·근생·주거 등이 섞인 실물) 매입·보유·매각 모델.

- 면적: 건축물대장 층별개요로 용도별 면적을 나눔(공용 면적은 용도 면적 비율로 배분, collect/floors.py).
- 용도마다 임대료·관리비·보증금·임대율·운영비·Cap 을 따로 넣는다(빈칸이면 지어내지 않고 빈칸).
- 가치 = Σ 용도별 NOI ÷ 용도별 Cap(sum of the parts). 매입가 추정(직접환원)과 매각가가 같은 식.
- 대출·세금·보수·IRR 은 건물 전체로 한 번 — 실물 공통 엔진(operating_hold)을 그대로 쓴다.
  엔진에 넣는 건물 전체 임대면적·임대료·임대율·관리비·보증금·운영비는 용도별 값의 정확한 가중평균이라
  총수입·운영비·보증금 합계가 용도별 합과 똑같다. 매각 Cap 은 해마다 용도별 NOI 비중으로 가중한 값(cap_at).
- 보유세·보험료·기타수입(건물 공통)은 용도별로 나누지 않고 가중 Cap 으로 자본화한다.
"""
from __future__ import annotations

from ..facts import Fact
from . import operating_hold as O

NAME = "mixed_hold"
SEGS = {"office": "오피스", "retail": "근생·판매", "residential": "주거", "hotel": "숙박", "other": "기타 용도"}
ORDER = ("office", "retail", "residential", "hotel", "other")
# 용도마다 넣는 값: 이름 → (단위, 설명)
FIELDS = {
    "area_py": ("평", "임대면적(공용 배분, 연면적 기준)"),
    "rent_ppy": ("원/평/월", "임대료"),
    "mgmt_ppy": ("원/평/월", "관리비(임차인 부담)"),
    "deposit_ppy": ("원/평", "보증금"),
    "occupancy_pct": ("%", "임대율(안정화)"),
    "opex_ppy": ("원/평/월", "운영비용(임대면적 기준)"),
    "exit_cap_pct": ("%", "Cap rate"),
}
# 용도마다 넣을 수 있는 선택 값(비우면 건물 전체 값 rent_free_months, 그것도 비면 0)
OPT_FIELDS = {"rent_free_months": ("개월/년", "렌트프리(연간)")}
# 용도별 값으로 계산해 엔진에 넣는 건물 전체 값(가정 입력 대상이 아님)
DERIVED = ("nla_py", "rent_ppy", "mgmt_ppy", "deposit_ppy", "occupancy_pct", "opex_ppy", "exit_cap_pct")
# 엔진의 rent_free_months 도 용도별 렌트프리로 다시 계산(임대료 합이 용도별 합과 같게). 입력 칸은 남긴다(용도별 빈칸의 기본값).


def seg_name(k: str, f: str) -> str:
    return f"seg_{k}_{f}"


def _seg_spec(k: str) -> dict:
    out = {}
    for f, (unit, desc) in {**FIELDS, **OPT_FIELDS}.items():
        paths = [f"assumptions.{seg_name(k, f)}"] + ([f"building.{seg_name(k, f)}"] if f == "area_py" else [])
        out[seg_name(k, f)] = (paths, unit, f"{SEGS[k]} {desc}")
    return out


NO_SEG = {"seg_areas": (["assumptions.seg_areas"], "평",
                        "용도별 면적(건축물대장 층별개요를 못 받으면 가정 입력의 용도별 임대면적(오피스·근생 등)으로 입력)")}
BASE = {k: v for k, v in O.SPEC.items() if k not in DERIVED}
SPEC = dict(BASE)
for _k in ORDER:
    SPEC.update(_seg_spec(_k))
SPEC.update(NO_SEG)
OPTIONAL = set(O.OPTIONAL) | {seg_name(k, f) for k in ORDER for f in OPT_FIELDS}


def segments(deal) -> list[str]:
    """이 딜에 있는 용도: 층별개요로 나눈 용도 + 사용자가 면적을 넣은 용도."""
    have = set((deal.meta.get("floor_uses") or {}).get("segments") or [])
    for k in ORDER:
        for path in _seg_spec(k)[seg_name(k, "area_py")][0]:
            if not deal.get(path).is_blank:
                have.add(k)
    return [k for k in ORDER if k in have]


def spec(deal) -> dict:
    segs = segments(deal)
    s = dict(BASE)
    for k in segs:
        s.update(_seg_spec(k))
    if not segs:
        s.update(NO_SEG)
    return s


def mix(p: dict, segs: list[str]) -> dict | None:
    """용도별 값 → 엔진 입력(가중평균)과 Cap 가중치. 빈칸이 하나라도 있으면 None."""
    rf = p.get("rent_free_months") or 0.0
    rows = []
    for k in segs:
        v = {f: p.get(seg_name(k, f)) for f in FIELDS}
        if any(x is None for x in v.values()) or not v["exit_cap_pct"]:
            return None
        a, o = v["area_py"], v["occupancy_pct"] / 100
        rk = p.get(seg_name(k, "rent_free_months"))
        v["rent_free_months"] = rf if rk is None else rk               # 용도별 렌트프리(비우면 건물 전체 값)
        A = a * o * v["rent_ppy"] * 12 / 1e8 * (1 - v["rent_free_months"] / 12)   # 임대료 부분(임대료 상승률로 커짐)
        B = a * (o * v["mgmt_ppy"] - v["opex_ppy"]) * 12 / 1e8        # 관리비 − 운영비(비용 상승률로 커짐)
        c = v["exit_cap_pct"] / 100
        rows.append({"key": k, "label": SEGS[k], **v, "A": A, "B": B, "noi": A + B, "value": (A + B) / c})
    if not rows:
        return None
    a = sum(r["area_py"] for r in rows)
    ao = sum(r["area_py"] * r["occupancy_pct"] for r in rows)
    if a <= 0 or ao <= 0:
        return None
    sa, sb = sum(r["A"] for r in rows), sum(r["B"] for r in rows)
    va = sum(r["A"] / (r["exit_cap_pct"] / 100) for r in rows)
    vb = sum(r["B"] / (r["exit_cap_pct"] / 100) for r in rows)
    if va + vb <= 0:
        return None
    base = (sa + sb) / (va + vb) * 100
    gross = sum(r["area_py"] * r["occupancy_pct"] * r["rent_ppy"] for r in rows)
    rf_eq = 12 - 12 * sum(r["area_py"] * r["occupancy_pct"] * r["rent_ppy"] * (1 - r["rent_free_months"] / 12)
                          for r in rows) / gross if gross > 0 else rf
    agg = {"rent_free_months": rf_eq, "nla_py": a, "occupancy_pct": ao / a,
           "rent_ppy": sum(r["area_py"] * r["occupancy_pct"] * r["rent_ppy"] for r in rows) / ao,
           "mgmt_ppy": sum(r["area_py"] * r["occupancy_pct"] * r["mgmt_ppy"] for r in rows) / ao,
           "deposit_ppy": sum(r["area_py"] * r["occupancy_pct"] * r["deposit_ppy"] for r in rows) / ao,
           "opex_ppy": sum(r["area_py"] * r["opex_ppy"] for r in rows) / a,
           "exit_cap_pct": base}
    return {"rows": rows, "agg": agg, "cap_mix": {"sa": sa, "sb": sb, "va": va, "vb": vb, "base": base}}


def value_of(m: dict, hold: float) -> float:
    """1년차 기준 건물 가치 = Σ 용도별 NOI ÷ Cap − 건물 공통 보유비 ÷ 가중 Cap."""
    return sum(r["value"] for r in m["rows"]) - hold / (m["cap_mix"]["base"] / 100)


def run(deal) -> dict:
    segs = segments(deal)
    sp = spec(deal)
    state = {}

    def prep(p, ins):
        m = mix(p, segs)
        state["mix"] = m
        if m is None:
            for k in DERIVED:
                p.setdefault(k, None)
            # 엑셀 Segments 시트에 빈칸째 싣는다 — 빈 용도 값을 엑셀에서 채우면 바로 계산됨
            p["segments"] = [{"key": k, "label": SEGS[k], **{f: p.get(seg_name(k, f)) for f in {**FIELDS, **OPT_FIELDS}}}
                             for k in segs]
            if not ins.missing:              # 빈칸은 없는데 면적·임대율·Cap 이 0 이라 계산할 수 없을 때
                ins.missing.append(seg_name(segs[0], "area_py") if segs else "seg_areas")
            return
        p.update(m["agg"])
        p["cap_mix"] = m["cap_mix"]
        p["segments"] = [{k: r[k] for k in ("key", "label", *FIELDS, *OPT_FIELDS)} for r in m["rows"]]

    base = O.run(deal, NAME, sp, OPTIONAL, prep=prep)
    base["kind"] = "lease"
    _derived_inputs(deal, sp, base, state.get("mix"))
    _value_table(deal, base, state.get("mix"), segs)
    if not segs:
        deal.review.append({"path": "tables.floor_uses", "kind": "가정",
                            "reason": "복합건물: 용도별 면적이 없어 계산 안 함 — 건축물대장 층별개요가 없으면 "
                                      "가정 입력에 용도별 임대면적(오피스·근생·판매 등)을 넣어야 함"})
    return base


def _seg_paths(deal, sp) -> list[str]:
    out = []
    for n in sp:
        if n.startswith("seg_"):
            for path in sp[n][0] + [f"estimates.{n}"]:
                if not deal.get(path).is_blank:
                    out.append(path)
                    break
    return out


def _derived_inputs(deal, sp, base, m) -> None:
    """엔진에 넣은 건물 전체 값(용도별 가중평균)을 model_inputs 와 가정표 맨 앞에 싣는다."""
    used = _seg_paths(deal, sp)
    p = base["params"]
    notes = {"nla_py": "용도별 임대면적 합", "occupancy_pct": "용도별 임대율의 면적 가중평균",
             "rent_ppy": "용도별 임대료의 임대 면적(면적 × 임대율) 가중평균", "mgmt_ppy": "용도별 관리비의 임대 면적 가중평균",
             "deposit_ppy": "용도별 보증금의 임대 면적 가중평균", "opex_ppy": "용도별 운영비의 면적 가중평균",
             "exit_cap_pct": "용도별 Cap 가중값 = Σ 용도별 NOI ÷ Σ(용도별 NOI ÷ 용도별 Cap) — 매각 때는 매각 다음 해 용도별 NOI 비중으로 다시 가중"}
    rows = []
    notes["rent_free_months"] = "용도별 렌트프리를 임대료 수입(면적 × 임대율 × 임대료) 비중으로 가중한 값"
    for k in DERIVED + ("rent_free_months",):
        unit, desc = O.SPEC[k][1], O.SPEC[k][2]
        v = None if m is None else p.get(k)
        nd = 2 if k in ("exit_cap_pct", "occupancy_pct", "rent_free_months") else 1 if k == "nla_py" else 0
        f = Fact.model(None if v is None else round(v, nd), unit, used,
                       f"복합건물: {notes[k]}" if v is not None else "용도별 값 중 빈칸이 있어 계산 안 함")
        deal.set(f"model_inputs.{k}", f)
        rows.append({"desc": f"{desc} — 용도 합산", "value": deal.get(f"model_inputs.{k}"), "unit": unit or "",
                     "src": "용도별 값으로 계산"})
    t = deal.table("inputs")
    if t:       # 건물 전체 렌트프리 입력 줄은 용도 합산 줄로 바꾼다(엔진은 용도별 가중값을 씀)
        rf_desc = O.SPEC["rent_free_months"][2]
        t["rows"] = rows + [r for r in t["rows"] if r.get("desc") != rf_desc]


def _value_table(deal, base, m, segs) -> None:
    res, p = base.get("result"), base["params"]
    src = [f"model.{NAME}"]
    rows = []
    if m:
        hold = (p.get("holding_tax") or 0.0) + (p.get("insurance") or 0.0)
        tot_v = value_of(m, hold)
        a = sum(r["area_py"] for r in m["rows"])
        for r in m["rows"]:
            rows.append({"use": r["label"], "area": Fact.model(round(r["area_py"], 1), "평", src),
                         "share": Fact.model(round(r["area_py"] / a * 100, 1), "%", src),
                         "rent": Fact.model(round(r["rent_ppy"]), "원/평/월", src),
                         "occ": Fact.model(round(r["occupancy_pct"], 1), "%", src),
                         "noi": Fact.model(round(r["noi"], 2), "억원", src),
                         "cap": Fact.model(round(r["exit_cap_pct"], 2), "%", src),
                         "value": Fact.model(round(r["value"], 1), "억원", src)})
        if hold:
            cb = m["cap_mix"]["base"]
            rows.append({"use": "보유세·보험료(건물 공통)", "area": Fact.model(None, "평", src), "share": Fact.model(None, "%", src),
                         "rent": Fact.model(None, "원/평/월", src), "occ": Fact.model(None, "%", src),
                         "noi": Fact.model(round(-hold, 2), "억원", src), "cap": Fact.model(round(cb, 2), "%", src),
                         "value": Fact.model(round(-hold / (cb / 100), 1), "억원", src)})
        noi = sum(r["noi"] for r in m["rows"]) - hold
        rows.append({"use": "합계", "area": Fact.model(round(a, 1), "평", src), "share": Fact.model(100.0, "%", src),
                     "rent": Fact.model(round(p["rent_ppy"]), "원/평/월", src),
                     "occ": Fact.model(round(p["occupancy_pct"], 1), "%", src),
                     "noi": Fact.model(round(noi, 2), "억원", src),
                     "cap": Fact.model(round(noi / tot_v * 100, 2) if tot_v else None, "%", src),
                     "value": Fact.model(round(tot_v, 1), "억원", src)})
        if res is not None:
            res["sotp_value"] = tot_v
        deal.set("returns.sotp_value", Fact.model(round(tot_v, 1), "억원", src,
                                                  "용도별 1년차 NOI ÷ 용도별 Cap 의 합(보유세·보험료는 가중 Cap 으로 차감)"))
        deal.set("returns.blended_cap_pct", Fact.model(round(m["cap_mix"]["base"], 2), "%", src,
                                                       "Σ 용도별 NOI ÷ Σ(용도별 NOI ÷ Cap)"))
        price = p.get("purchase_price")
        if price and tot_v:
            deal.set("returns.sotp_vs_price_pct", Fact.model(round((price / tot_v - 1) * 100, 1), "%",
                                                             src + ["model_inputs.purchase_price"], "매입가 ÷ 용도별 가치 합 − 1"))
    else:
        deal.set("returns.sotp_value", Fact.model(None, "억원", src, "용도별 값 중 빈칸이 있어 계산 안 함"))
    deal.set_table("mixed_value", "용도별 가치(용도별 NOI ÷ 용도별 Cap)", [
        {"key": "use", "label": "용도", "w": 1.6}, {"key": "area", "label": "임대면적(평)", "fmt": ",.0f"},
        {"key": "share", "label": "비중(%)", "fmt": ".1f"}, {"key": "rent", "label": "임대료(원/평/월)", "fmt": ",.0f"},
        {"key": "occ", "label": "임대율(%)", "fmt": ".1f"}, {"key": "noi", "label": "1년차 NOI(억원)", "fmt": ",.2f"},
        {"key": "cap", "label": "Cap(%)", "fmt": ".2f"}, {"key": "value", "label": "가치(억원)", "fmt": ",.1f"}],
        rows, unit="억원, 평, %",
        note="대출·세금·보수·IRR 은 건물 전체로 한 번 계산. 매각가 = 매각 다음 해 용도별 NOI 를 용도별 Cap 으로 나눠 더한 값"
             "(임대료는 임대료 상승률, 관리비·운영비는 비용 상승률로 커짐)")


def sensitivity(deal, base):
    O.sensitivity(deal, base)
