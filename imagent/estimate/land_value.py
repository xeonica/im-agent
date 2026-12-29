"""토지 매입가 추정 — 매매사례 · 공시지가기준 · 개발법을 나란히 내고, 시세와 '낼 수 있는 상한'을 가른다.

정식 감정평가가 아니다. 감정평가에 관한 규칙(제2조제7호·제9호, 제12조, 제14조)의 순서를 공개자료로 따라간 추정이다.

- 매매사례: 같은 용도지역 토지 실거래만 쓴다. 다른 용도지역 거래는 섞지 않는다(임야·농지가 섞이면 값이 몇 배씩 틀어짐).
  3건이 안 되면 값을 비우고 무엇이 부족한지 적는다.
- 공시지가기준: 비교표준지 × 시점수정 × 개별요인 × 그 밖의 요인. 그 밖의 요인은 매매사례에서 나오므로 매매사례와
  서로 독립된 근거가 아니다. 독립된 확인값으로 공시지가 ÷ 전국 현실화율을 함께 낸다.
- 개발법: 매출 − 토지비를 뺀 사업비 − 목표 이익. 땅의 시세가 아니라 사업자가 낼 수 있는 상한이다. 그래서 평균에 넣지 않는다.

여기는 계산만 한다(통신 없음). 자료 수집은 collect/land_trades.py.
"""
from __future__ import annotations

import statistics
from functools import lru_cache
from pathlib import Path

import yaml

M2_PER_PY = 3.305785
# 아래 다섯 값은 분석 기본값(공개 출처 없음)
MIN_N = 3               # 이보다 적으면 가운데값을 내지 않음
MIN_M2 = 33.0           # 자투리 땅 제외
OUTLIER = 3.0           # 가운데값의 3배 초과·1/3 미만은 특수한 사정이 있는 거래로 보고 뺌
LOW_FAR = 0.10          # 건물 연면적이 대지의 10% 이하인 공장·창고 거래는 토지 거래로 봄
SIZE_GAP = 3.0          # 대상지가 가장 큰 사례의 3배를 넘으면 신뢰도를 낮춤
NOT_SITE_JIMOK = {"도로", "도", "구거", "구", "하천", "천", "제방", "제", "유지", "유", "공원", "공", "철도용지", "철",
                  "수도용지", "수", "학교용지", "학", "묘지", "묘"}
RAW_JIMOK = {"전", "답", "임야", "과수원", "목장용지", "임", "과", "목"}     # 개발 전 땅


@lru_cache(maxsize=1)
def evidence() -> dict:
    return yaml.safe_load(Path(__file__).with_name("asset_evidence.yaml").read_text(encoding="utf-8"))


def zone_name(z) -> str:
    """'일반공업' 과 '일반공업지역' 을 같은 이름으로."""
    z = str(z or "").strip()
    return z[:-2] if z.endswith("지역") else z


def entry(key, unit, method, low=None, base=None, high=None, basis=(), missing=(), confidence="none", n=0, steps=(), **more):
    """다른 화면(3차원 규모검토)과 약속한 모양. base 가 None 이면 빈칸으로 보여야 한다."""
    return {"key": key, "low": low, "base": base, "high": high, "unit": unit, "method": method, "basis": list(basis),
            "status": "estimate", "missing": list(missing), "confidence": confidence, "n": n, "steps": list(steps), **more}


def _step(label, value, basis=""):
    return {"label": label, "value": value, "basis": basis}


def _factor(index: dict | None, date: str) -> float:
    """거래한 달 다음 달부터 최신 달까지 지가변동률(%) 누계. index: {'YYYYMM': 월 변동률 %}"""
    f = 1.0
    for ym, v in (index or {}).items():
        if ym > date[:7].replace("-", ""):
            f *= 1 + v / 100
    return f


def screen(site: dict, trades: list[dict], index: dict | None = None) -> tuple[list[dict], dict]:
    """쓸 수 있는 거래만 고른다. (㎡당 단가를 붙인 목록, {제외 이유: 건수})"""
    zone, raw_ok = zone_name(site.get("zone")), site.get("jimok") in RAW_JIMOK
    out, why, seen = [], {}, set()

    def drop(reason):
        why[reason] = why.get(reason, 0) + 1

    for t in sorted(trades, key=lambda t: t["date"], reverse=True):
        factory = t.get("kind") == "factory"
        area = t.get("plottage_m2") if factory else t.get("area_m2")
        if zone_name(t.get("land_use")) != zone:
            drop("용도지역이 다름")
        elif not area or not t.get("amount_10k") or area < MIN_M2:
            drop("33㎡ 미만이거나 면적이 없음(집합건물 포함)")
        elif "지분" in (t.get("share") or ""):
            drop("지분 거래")
        elif t.get("jimok") in NOT_SITE_JIMOK:
            drop("도로·구거 등 건축할 수 없는 지목")
        elif t.get("jimok") in RAW_JIMOK and not raw_ok:
            drop("개발 전 농지·임야")
        elif factory and (t.get("area_m2") or 0) > area * LOW_FAR:
            drop("건물값이 섞인 공장·창고 거래")
        elif (t.get("dong"), area) in seen:
            drop("같은 땅이 다시 팔리거나 신고된 거래(최근 것만 씀)")
        else:
            seen.add((t.get("dong"), area))
            f = _factor(index, t["date"])
            out.append({"date": t["date"], "dong": t.get("dong") or "", "jimok": t.get("jimok") or ("공장·창고 대지" if factory else ""),
                        "area_m2": area, "won_m2": t["amount_10k"] * 1e4 / area, "time": round(f, 4),
                        "adj_won_m2": t["amount_10k"] * 1e4 / area * f})
    return out, why


def _drop_outliers(rows):
    if len(rows) < MIN_N + 1:
        return rows, []
    m = statistics.median(r["adj_won_m2"] for r in rows)
    keep = [r for r in rows if m / OUTLIER <= r["adj_won_m2"] <= m * OUTLIER]
    return keep, [r for r in rows if r not in keep]


def by_trades(site: dict, trades: list[dict], index: dict | None = None, source: dict | None = None) -> dict:
    """매매사례(거래사례비교법). site: {dong, sigungu, zone, jimok, area_m2}"""
    key, unit, method = "land_price_won_m2", "원/㎡", "매매사례"
    rows, why = screen(site, trades, index)
    dong = site.get("dong") or ""
    urban = [r for r in rows if not r["dong"].split(" ")[0].endswith(("읍", "면"))]
    tiers = [(f"같은 법정동({dong})", [r for r in rows if dong and r["dong"] == dong])]
    if not dong.split(" ")[0].endswith(("읍", "면")):
        tiers.append((f"{site.get('sigungu') or '같은 시·군·구'}의 동 지역(읍·면 제외)", urban))
    tiers.append((f"{site.get('sigungu') or '같은 시·군·구'} 전체", rows))
    use, label, odd = [], tiers[-1][0], []
    for name, sel in tiers:
        keep, bad = _drop_outliers(sel)
        if len(keep) >= MIN_N:
            use, label, odd = keep, name, bad
            break
    if odd:
        why["주변 시세의 3배 초과 또는 1/3 미만"] = len(odd)
    used = f"{label}, 같은 용도지역({site.get('zone')})"
    if not use:
        lo, hi = (min(r["adj_won_m2"] for r in rows), max(r["adj_won_m2"] for r in rows)) if rows else (None, None)
        return entry(key, unit, method, lo and round(lo), None, hi and round(hi), n=len(rows), excluded=why, rows=rows,
                     missing=[f"같은 용도지역 거래가 {len(rows)}건뿐이라 가운데값을 내지 않음. 조회 기간을 늘리거나 감정평가·중개 사례가 필요"],
                     steps=[_step("쓸 수 있는 거래", f"{len(rows)}건", used)])
    v = sorted(r["adj_won_m2"] for r in use)
    base = statistics.median(v)
    lo, hi = (statistics.quantiles(v, n=4)[0], statistics.quantiles(v, n=4)[2]) if len(v) >= 5 else (v[0], v[-1])
    big, area = max(r["area_m2"] for r in use), site.get("area_m2") or 0
    miss, conf = [], "high" if len(use) >= 10 else "medium"
    if area > big * SIZE_GAP:
        conf = "low"
        miss.append(f"대상지({area:,.0f}㎡)가 가장 큰 사례({big:,.0f}㎡)의 {area / big:,.1f}배. 큰 땅은 ㎡당 값이 낮아질 수 있음")
    if index is None:
        miss.append("지가변동률을 받지 못해 거래 시점 차이를 고치지 않음")
    dates = sorted(r["date"] for r in use)
    return entry(key, unit, method, round(lo), round(base), round(hi), n=len(use), confidence=conf, excluded=why, rows=use, outliers=odd,
                 missing=miss, basis=[{"text": f"{used} 토지 실거래 {len(use)}건, 계약 {dates[0]}~{dates[-1]}",
                                       **(source or {"url": "https://rt.molit.go.kr", "date": dates[-1]})}],
                 steps=[_step("사례 범위", used, ", ".join(f"{k} {n}건 제외" for k, n in why.items())),
                        _step("가운데값", f"{base:,.0f}원/㎡", f"{len(use)}건, 사례 면적 {min(r['area_m2'] for r in use):,.0f}~{big:,.0f}㎡"),
                        _step("시점수정", "반영" if index is not None else "안 함", "한국부동산원 지가변동률 누계")])


def by_official(site: dict, trade: dict | None = None, std: dict | None = None, time_factor: float | None = None) -> dict:
    """공시지가기준법. site: {official_won_m2(개별공시지가), area_m2}. std: {price(비교표준지), median(같은 용도지역 표준지 가운데값)}"""
    key, unit, method = "land_price_won_m2", "원/㎡", "공시지가기준"
    own, std, tf = site.get("official_won_m2"), std or {}, time_factor or 1.0
    if not own:
        return entry(key, unit, method, missing=["개별공시지가"])
    r = evidence()["land"]["realization_pct"]
    by_ratio = own * tf / (r["value"] / 100)
    price = std.get("price") or own
    indiv = own / price
    basis = [{"text": r["text"], "url": r["url"], "date": r["date"]}]
    steps = [_step("비교표준지", f"{price:,.0f}원/㎡", "브이월드 표준지공시지가" if std.get("price") else "표준지를 받지 못해 대상지 개별공시지가로 시작"),
             _step("시점수정", f"{tf:.4f}", "지가변동률 누계" if time_factor else "지가변동률이 없어 1.0"),
             _step("지역요인", "1.000", "같은 법정동 표준지"),
             _step("개별요인", f"{indiv:.3f}", "대상지 개별공시지가 ÷ 비교표준지")]
    t = (trade or {}).get("base")
    if t is None:                       # 사례가 없으면 전국 평균 비율로만 가늠
        steps.append(_step("그 밖의 요인", f"{100 / r['value']:.2f}", "매매사례가 없어 전국 현실화율의 역수를 씀"))
        return entry(key, unit, method, round(own * tf), round(by_ratio), None, n=0, confidence="low", steps=steps, basis=basis,
                     missing=["같은 용도지역 매매사례 3건 이상(지금은 전국 평균 비율만 반영)"], check=round(by_ratio))
    ref = (std.get("median") or price) * tf
    other = t / ref
    steps.append(_step("그 밖의 요인", f"{other:.2f}", "매매사례 가운데값 ÷ 같은 용도지역 표준지. 매매사례와 독립된 근거가 아님"))
    base = price * tf * indiv * other
    v = sorted((by_ratio, base))
    return entry(key, unit, method, round(v[0]), round(base), round(v[1]), n=trade["n"], confidence=trade["confidence"], steps=steps, basis=basis,
                 check=round(by_ratio), missing=[] if std.get("price") else ["비교표준지"])


def residual(revenue: float, cost_ex_land: float, months: float, target_pct: float = 10.0, rate_pct: float = 5.5,
             fee_pct: float = 1.5, acq_pct: float = 4.6, cost_has_finance: bool = False) -> float:
    """개발법: 목표 이익을 남기고 토지에 낼 수 있는 금액(억원, 음수면 땅이 공짜여도 목표에 못 미침).

    규모검토 화면의 landMax 와 같은 식이다(목표 이익률만 더함). 토지비는 공기 내내, 나머지는 고르게 나가 절반 기간만 이자.
    target_pct: 매출 대비 이익률. cost_has_finance: 사업비에 금융비가 이미 들어 있으면 True."""
    yr = months / 12
    ks = 0 if cost_has_finance else yr / 2 * rate_pct / 100 + fee_pct / 100
    kl = yr * rate_pct / 100 + fee_pct / 100
    return (revenue * (1 - target_pct / 100) - cost_ex_land * (1 + ks)) / ((1 + acq_pct / 100) * (1 + kl))


def needed_revenue(land: float, cost_ex_land: float, months: float, target_pct: float = 10.0, **kw) -> float:
    """토지를 land(억원)에 살 때 목표 이익이 남으려면 필요한 매출(억원). residual 의 역산."""
    at0, at1 = (residual(x, cost_ex_land, months, target_pct, **kw) for x in (0.0, 1.0))
    return (land - at0) / (at1 - at0)


def by_residual(area_m2: float, cases: dict, basis=(), missing=(), cost_note="", target_pct: float = 10.0, **kw) -> dict:
    """개발법 항목. cases: {'low'|'base'|'high': {revenue, cost, months}} (억원·개월). 규모검토 안마다 다시 부른다."""
    v = {k: residual(c["revenue"], c["cost"], c["months"], target_pct, **kw) for k, c in cases.items()}
    won, b = {k: round(x * 1e8 / area_m2) for k, x in v.items()}, cases["base"]
    return entry("land_ceiling_won_m2", "원/㎡", "개발법", won.get("low"), won["base"], won.get("high"), n=1, confidence="low",
                 basis=basis, missing=missing, total_100m={k: round(x, 1) for k, x in v.items()},
                 steps=[_step("매출", f"{b['revenue']:,.0f}억원"), _step("토지비를 뺀 사업비", f"{b['cost']:,.0f}억원", cost_note),
                        _step("목표 이익률", f"매출의 {target_pct:g}%", "분석 기본값(공개 출처 없음)"),
                        _step("토지에 낼 수 있는 상한", f"{v['base']:,.0f}억원", "취득세·이자까지 빼고 남는 금액. 0 이하면 땅이 공짜여도 목표 이익에 못 미침")],
                 inputs={"cost": b["cost"], "months": b["months"], "target_pct": target_pct, **kw})


def reconcile(site: dict, trade: dict, official: dict, ceiling: dict | None = None) -> dict:
    """시세 하나로 정리하고 개발법 상한과 견준다. 개발법은 평균에 넣지 않는다(시세가 아니라 상한이라서)."""
    main = trade if trade.get("base") is not None else official
    base, area = main.get("base"), site.get("area_m2") or 0
    if base is None:
        return entry("land_price_won_m2", "원/㎡", "종합", missing=trade.get("missing", []) + official.get("missing", []))
    lows = [e["low"] for e in (trade, official) if e.get("low") is not None]
    highs = [e["high"] for e in (trade, official) if e.get("high") is not None]
    lo, hi = min(lows + [base]), max(highs + [base])
    out = entry("land_price_won_m2", "원/㎡", "종합", lo, base, hi, n=main["n"], confidence=main["confidence"],
                basis=trade.get("basis", []) + official.get("basis", []), missing=main.get("missing", []),
                steps=[_step("기준으로 삼은 방법", main["method"], "매매사례가 3건 이상이면 매매사례, 아니면 공시지가기준")],
                total_100m={k: round(x * area / 1e8, 1) for k, x in (("low", lo), ("base", base), ("high", hi))} if area else None)
    if site.get("official_won_m2"):
        out["times_official"] = round(base / site["official_won_m2"], 2)
    if ceiling and ceiling.get("base") is not None:
        c, worst, best = ceiling["base"], ceiling.get("low"), ceiling.get("high")
        worst, best = c if worst is None else worst, c if best is None else best
        out["verdict"] = ("시세에 사도 목표 이익이 남음" if worst >= base else "시세에 사면 목표 이익이 안 남음" if best < base else
                          "매출·사업비 조건에 따라 갈림. 중간값으로는 " + ("시세에 사도 목표 이익이 남음" if c >= base else "시세에 사면 목표 이익이 안 남음"))
        if area and ceiling.get("inputs"):
            i = dict(ceiling["inputs"])
            out["needed_revenue_100m"] = round(needed_revenue(base * area / 1e8, i.pop("cost"), i.pop("months"), **i), 1)
    return out


def combine(parts: list[tuple[dict, dict]], ceiling: dict | None = None) -> dict:
    """용도지역이 다른 필지를 합칠 때: 용도지역별로 따로 추정해 금액을 더한다. parts: [(site, land_estimate 결과)]."""
    if len(parts) == 1:
        s, e = parts[0]
        return {**e, **({"residual": ceiling} if ceiling else {}), "summary": reconcile(s, e["trades"], e["official"], ceiling)}
    lead_s, lead = max(parts, key=lambda p: p[0].get("area_m2") or 0)
    area, sums = sum(s.get("area_m2") or 0 for s, _ in parts), [e["summary"] for _, e in parts]
    more = [{"zone": s["zone"], "area_m2": s.get("area_m2"), "summary": e["summary"]} for s, e in parts]
    if any(not (x.get("total_100m") or {}).get("base") for x in sums):      # 일부만 더한 값을 전체 땅값처럼 보이지 않게 한다
        none = [s["zone"] or "용도지역 모름" for (s, _), x in zip(parts, sums) if not (x.get("total_100m") or {}).get("base")]
        return {**lead, "parts": more, "summary": entry("land_price_won_m2", "원/㎡", "종합", missing=[f"{', '.join(none)} 필지의 땅값을 추정하지 못해 합계를 내지 않음"])}
    won = {k: round(sum(x[k] * s["area_m2"] for (s, _), x in zip(parts, sums)) / area) for k in ("low", "base", "high")}
    off = [(s["official_won_m2"], s["area_m2"]) for s, _ in parts if s.get("official_won_m2")]
    joint = {"area_m2": area, "official_won_m2": sum(p * a for p, a in off) / area if len(off) == len(parts) else None}
    low = min((x["confidence"] for x in sums), key=["none", "low", "mid", "medium", "high"].index)
    whole = entry("land_price_won_m2", "원/㎡", "용도지역별 합산", won["low"], won["base"], won["high"], n=sum(x["n"] for x in sums), confidence=low, basis=[b for x in sums for b in x.get("basis", [])], missing=[m for x in sums for m in x.get("missing", [])])
    out = reconcile(joint, whole, {}, ceiling)
    out["steps"] = [_step(s["zone"], f"{x['total_100m']['base']:,.1f}억원", f"{s['area_m2']:,.0f}㎡") for (s, _), x in zip(parts, sums)]
    return {**lead, **({"residual": ceiling} if ceiling else {}), "parts": more, "summary": out}


def land_estimate(site: dict, trades: list[dict], index: dict | None = None, std: dict | None = None,
                  time_factor: float | None = None, ceiling: dict | None = None) -> dict:
    """세 방법과 종합을 한 번에. 규모검토 화면은 이 결과의 entries 를 그대로 보여 주면 된다."""
    t = by_trades(site, trades, index)
    o = by_official(site, t, std, time_factor)
    return {"trades": t, "official": o, **({"residual": ceiling} if ceiling else {}), "summary": reconcile(site, t, o, ceiling)}
