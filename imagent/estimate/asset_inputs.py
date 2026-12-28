"""자산별로 꼭 필요한 가정(목표 MW, MW당 매각가, 분양 단가 등)을 공개 사례로 추정한다. 근거가 없으면 비우고 누구에게 받아야 하는지 적는다.

값의 모양은 land_value.entry 와 같다. 사례는 asset_evidence.yaml 에 출처와 함께 있다. 여기는 계산만 한다(통신 없음).
"""
from __future__ import annotations

import statistics

from .land_value import MIN_N, M2_PER_PY, OUTLIER, _step, by_residual, entry, evidence

METRO = ("서울", "경기", "인천")


def region_of(address: str | None) -> str:
    return "metro" if (address or "").strip().startswith(METRO) else "nonmetro"


def _spread(v):
    v = sorted(v)
    return v[0], statistics.median(v), v[-1]


def _ref(rows):
    return [{"text": r["text"], "url": r["url"], "date": r.get("date", "")} for r in rows]


def it_ratio() -> tuple[float, float, float, int]:
    v = [p["it_mw"] / p["grid_mw"] for p in evidence()["datacenter"]["projects"] if p.get("it_mw") and p.get("grid_mw")]
    return (*_spread(v), len(v))


def dc_capacity(gfa_m2: float | None, address: str | None = None, grid_mw: float | None = None, today: str | None = None) -> dict:
    """목표 수전용량. 면적으로 담을 수 있는 MW 와 전력 쪽 문턱 가운데 먼저 걸리는 것을 고른다.

    gfa_m2: 지하를 포함한 연면적. grid_mw: 한전에서 회신받은 공급 가능 용량(있으면 이 값이 상한)."""
    ev = evidence()["datacenter"]
    g, region = ev["grid_rules"], region_of(address)
    if not gfa_m2:
        return entry("capacity_mw", "MW", "사례 밀도 × 연면적", missing=["지하를 포함한 연면적(규모검토 결과)"])
    ps = [p for p in ev["projects"] if p.get("gfa_m2") and p.get("grid_mw")]
    lo, mid, hi = _spread([p["grid_mw"] * 1000 / p["gfa_m2"] for p in ps])
    area = {k: x * gfa_m2 / 1000 for k, x in (("low", lo), ("base", mid), ("high", hi))}
    caps = [("연면적", area["base"], f"연면적 {gfa_m2:,.0f}㎡ × 사례 {len(ps)}곳 가운데값 {mid:.2f}kW/㎡(범위 {lo:.2f}~{hi:.2f})")]
    if grid_mw:
        caps.append(("한전 회신 용량", grid_mw, "입력값"))
    else:
        caps.append(("22.9kV 수전 한도", g["mv_cap_mw"], g["mv_text"]))
    name, base, _ = min(caps, key=lambda c: c[1])
    top = grid_mw or area["high"]
    flags = []
    if base >= g["impact_mw"]:
        s = g["impact_text"]
        if region == "nonmetro" and base <= g["exempt_mw"]:
            s += (". 이 규모는 면제 대상이 될 수 있음: " if (today or "") < g["exempt_from"] else ". ") + g["exempt_text"]
        flags.append(s)
    years = max((y for mw, y in g["notice"].items() if base >= float(mw)), default=0)
    if years:
        flags.append(f"사용 예정일 {years}년 전까지 한전에 전기 공급을 요청해야 함")
    r_lo, r_mid, r_hi, r_n = it_ratio()
    return entry("capacity_mw", "MW", "사례 밀도 × 연면적, 전력 한도로 자름", round(min(area["low"], base, g["impact_mw"] - 0.1), 1), round(base, 1),
                 round(min(area["high"], top), 1), n=len(ps), confidence="medium" if grid_mw else "low",
                 basis=_ref([{"text": f"{p['name']}: {p['grid_mw']}MW, 연면적 {p['gfa_m2']:,}㎡", **{k: p.get(k, "") for k in ("url", "date")}} for p in ps]
                            + [{"text": g["mv_text"], "url": g["mv_url"]}, {"text": g["impact_text"], "url": g["impact_url"]},
                               {"text": g["exempt_text"], "url": g["exempt_url"]}, {"text": g["notice_text"], "url": g["notice_url"]}]),
                 missing=[] if grid_mw else ["한전의 전력 공급 가능 용량 회신(전기사용예정통지). 이 값이 나오기 전에는 목표일 뿐임"],
                 steps=[_step(n, f"{v:,.1f}MW", b) for n, v, b in caps] + [_step("먼저 걸리는 한도", name),
                        _step("필요한 연면적", f"{base * 1000 / mid:,.0f}㎡", "이 용량을 담는 데 드는 연면적(사례 가운데값)"),
                        _step("IT 용량", f"{base * r_mid:,.1f}MW", f"수전용량의 {r_mid:.1%}(사례 {r_n}곳, {r_lo:.1%}~{r_hi:.1%})")],
                 binding=name, it_mw=round(base * r_mid, 1), area_mw={k: round(v, 1) for k, v in area.items()}, flags=flags)


def dc_price(address: str | None = None) -> dict:
    """MW당 매각가(수전용량 기준, 억원/MW). 보도마다 MW 기준이 달라 IT 용량 기준으로 맞춘 뒤 수전용량 기준으로 바꾼다."""
    region, ds = region_of(address), [d for d in evidence()["datacenter"]["deals"] if d.get("it_mw") and not d.get("exclude")]
    ratio = it_ratio()[1]
    per = lambda sel: [d["price_100m"] / d["it_mw"] for d in sel]
    near = [d for d in ds if d["region"] == region]
    if not near:
        return entry("price_per_mw", "억원/MW", "거래사례", missing=["MW당 거래 사례"])
    lo, base, hi = _spread(per(near))
    if region == "nonmetro":                                # 비수도권 사례가 적어 위쪽은 수도권 가운데값까지 열어 둠
        hi = max(hi, statistics.median(per([d for d in ds if d["region"] == "metro"])))
    stage = {"closed": "매매계약", "preferred": "우선협상", "forward": "선매매 약정"}
    miss = [f"{'비수도권' if region == 'nonmetro' else '수도권'} 신축 거래 사례가 {len(near)}건뿐. 임차인·매수 의향이 정해지면 그 값으로 바꿀 것"] if len(near) < 5 else []
    return entry("price_per_mw", "억원/MW", "거래사례(IT 용량 기준으로 맞춤)", *(round(x * ratio, 1) for x in (lo, base, hi)), n=len(near),
                 confidence="low", missing=miss,
                 basis=_ref([{"text": f"{d['name']}: {d['price_100m']:,}억원, IT {d['it_mw']}MW({stage[d['stage']]})" + (f". {d['note']}" if d.get("note") else ""),
                              "url": d["url"], "date": d["date"]} for d in sorted(ds, key=lambda d: d["region"] != region)]),
                 steps=[_step("IT 1MW당", f"{base:,.0f}억원", f"{len(near)}건"),
                        _step("수전 1MW당", f"{base * ratio:,.0f}억원", f"IT 용량 = 수전용량의 {ratio:.1%}")], per_it_mw=round(base, 1))


def dc_cost(address: str | None = None) -> dict:
    """수전 1MW당 총사업비(억원). 보도된 총사업비라 그 사업의 토지비와 금융비가 들어 있다."""
    ps = [p for p in evidence()["datacenter"]["projects"] if p.get("total_cost_100m") and p.get("it_mw")]
    ratio = it_ratio()[1]
    lo, base, hi = (x * ratio for x in _spread([p["total_cost_100m"] / p["it_mw"] for p in ps]))
    return entry("total_cost_per_mw", "억원/MW", "사업비 사례", round(lo, 1), round(base, 1), round(hi, 1), n=len(ps), confidence="low",
                 basis=_ref([{"text": f"{p['name']}: 총사업비 {p['total_cost_100m']:,}억원, IT {p['it_mw']}MW", **{k: p.get(k, "") for k in ("url", "date")}} for p in ps]),
                 missing=["시공사 견적(건물, 전기·냉각 설비, 수전 공사)"], includes=["그 사업의 토지비", "금융비"])


def dc_land_cases(mw: float, address: str | None = None, months: float = 36) -> dict:
    """개발법에 넣을 세 경우. 매출이 높고 사업비가 낮은 쪽이 high."""
    p, c = dc_price(address), dc_cost(address)
    return {"low": {"revenue": mw * p["low"], "cost": mw * c["high"], "months": months},
            "base": {"revenue": mw * p["base"], "cost": mw * c["base"], "months": months},
            "high": {"revenue": mw * p["high"], "cost": mw * c["low"], "months": months}}


def dc_ceiling(area_m2: float, mw: float, address: str | None = None, months: float = 36, target_pct: float = 10.0) -> dict:
    """데이터센터 개발법. 총사업비 사례에 토지비·금융비가 이미 들어 있어 이자를 다시 빼지 않고, 상한은 그만큼 낮게(보수적으로) 나온다."""
    p, c = dc_price(address), dc_cost(address)
    return by_residual(area_m2, dc_land_cases(mw, address, months), basis=p["basis"] + c["basis"], missing=p["missing"] + c["missing"],
                       cost_note="보도된 총사업비 사례라 그 사업의 토지비와 금융비가 섞여 있음", target_pct=target_pct, cost_has_finance=True)


def sale_price(trades: list[dict], dong: str | None = None, label: str = "매매", min_m2: float = 0) -> dict:
    """주변 실거래로 본 전용(또는 연면적) 평당 가격(만원/평). 신축 분양가가 아니라 기존 거래 시세다."""
    rows = [t for t in trades if t.get("area_m2") and t.get("amount_10k") and t["area_m2"] >= min_m2 and "지분" not in (t.get("share") or "")]
    near = [t for t in rows if dong and t.get("dong") == dong]
    where, use = ("같은 법정동", near) if len(near) >= 10 else ("같은 시·군·구", rows)
    v = [t["amount_10k"] / t["area_m2"] * M2_PER_PY for t in use]
    if len(v) > MIN_N:
        m = statistics.median(v)
        v = [x for x in v if m / OUTLIER <= x <= m * OUTLIER]
    if len(v) < MIN_N:
        return entry("sale_price_ppy", "만원/평", f"{label} 실거래", n=len(v), missing=[f"{label} 실거래 {MIN_N}건 이상(지금 {len(v)}건)"])
    q = statistics.quantiles(v, n=4) if len(v) >= 5 else (min(v), statistics.median(v), max(v))
    dates = sorted(t["date"] for t in use)
    return entry("sale_price_ppy", "만원/평", f"{label} 실거래", round(q[0]), round(statistics.median(v)), round(q[2]), n=len(v),
                 confidence="medium" if len(v) >= 10 else "low", missing=["신축 분양 사례(기존 건물 거래라 신축보다 낮을 수 있음)"],
                 basis=[{"text": f"{where} {label} 실거래 {len(v)}건, 계약 {dates[0]}~{dates[-1]}", "url": "https://rt.molit.go.kr", "date": dates[-1]}])


def inputs_for(asset: str, address: str | None = None, gfa_m2: float | None = None, grid_mw: float | None = None,
               trades: list[dict] | None = None, dong: str | None = None, today: str | None = None) -> list[dict]:
    """자산에 필요한 값 목록. 추정한 것, 기존 추정기가 채우는 것(model), 사람이 받아야 하는 것(ask)을 한 줄씩."""
    out = []
    for need in evidence()["needs"].get(asset, []):
        if need["key"] == "capacity_mw":
            e = dc_capacity(gfa_m2, address, grid_mw, today)
        elif need["key"] == "price_per_mw":
            e = dc_price(address)
        elif need["how"] == "trades":
            e = sale_price(trades or [], dong)
        elif need["how"] == "model":
            e = entry(need["key"], need.get("unit"), "사업수지 추정기", missing=["make_im 이 임대·매각 Cap 기준값으로 채움"])
        elif need["key"] == "grid_reply" and grid_mw:
            e = entry(need["key"], "MW", "입력값", base=grid_mw, confidence="high", n=1)
        else:
            e = entry(need["key"], need.get("unit"), "받아야 할 자료", missing=[need["from"]])
        out.append({**e, "label": need["label"], "how": need["how"]})
    return out
