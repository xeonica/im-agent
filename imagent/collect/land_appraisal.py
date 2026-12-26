"""공시지가기준법 토지비 추정 — 정식 감정평가가 아닌 공개자료 추정.

감정평가에 관한 규칙(국토교통부령, 2023-09-14 시행) 제2조제9호·제14조의 순서를 따른다:
비교표준지 선정 → 시점수정 → 지역요인 비교 → 개별요인 비교 → 그 밖의 요인 보정.
제12조(시산가액 조정)에 따라 실거래 기준 토지비(거래사례비교)와 나란히 두고 합리성을 견준다.

공개 근거가 있는 것만 쓴다.
- 비교표준지: 브이월드 표준지공시지가 속성조회(getReferLandPriceAttr), 대상과 같은 법정동·같은 용도지역 표준지.
- 시점수정: 한국부동산원 R-ONE 지역별 지가변동률(월) — 시군구 전체 값(용도지역별 값은 쓰지 않음). 못 받으면 1.00.
- 지역요인: 같은 법정동 표준지라 1.00(인근지역).
- 개별요인: 토지가격비준표 원표는 API 로 받을 수 없어, 비준표로 산정된 대상 필지 개별공시지가 ÷ 비교표준지 공시지가 비율로 대신.
- 그 밖의 요인: 같은 용도지역 토지 실거래 ㎡당 중앙값 ÷ (같은 법정동·같은 용도지역 표준지 ㎡당 중앙값 × 시점수정).
  거래 시점 수정은 하지 않음(12개월 안 거래). 실거래가 없으면 1.00.
기본 토지비는 실거래 기준 그대로(사용자 지침 2026-12-26). 이 값은 참고로만 나란히 둔다.
"""
from __future__ import annotations

import datetime as dt
import re
import statistics

from ..facts import Fact, Source
from .http import ApiError, CollectError, key

NED_REFER = "https://api.vworld.kr/ned/data/getReferLandPriceAttr"
REB_URL = "https://www.reb.or.kr/r-one/openapi/SttsApiTblData.do"
REB_LAND_CHANGE = "A_2024_00903"      # R-ONE (월) 지역별 지가변동률 — R-ONE 개발가이드 예시 표·항목(100001 변동률)
M2_PER_PY = 3.305785
WALK_MATCH = 0.3        # 분석 기본값(공개 출처 없음) — 따라간 필지 면적이 고시 구역면적 ±30% 밖이면 면적은 고시 값을 씀
PUBLIC_JIMOK = {"도", "천", "구", "제", "유", "공", "철", "수"}


def _g(r: dict, *names):
    for n in names:
        v = r.get(n)
        if v not in (None, ""):
            return v
    return None


def _num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def standard_lands(c, ld_code: str, year: int) -> tuple[list[dict], Source]:
    """같은 법정동 표준지 목록(㎡당 공시지가·용도지역·이용상황)."""
    import os
    p = {"key": key("VWORLD_KEY"), "ldCode": ld_code, "stdrYear": str(year), "format": "json",
         "numOfRows": 1000, "pageNo": 1}
    dom = os.environ.get("VWORLD_DOMAIN")
    if dom:
        p["domain"] = dom
    data, ts = c.get(NED_REFER, p)
    blk = (data or {}).get("referLandPrices") or {}
    if blk.get("resultCode") not in (None, "", "INFO-000") and not blk.get("field"):
        raise ApiError(f"브이월드 표준지공시지가: {blk.get('resultCode')} {blk.get('resultMsg')}")
    f = blk.get("field") or []
    f = f if isinstance(f, list) else [f]
    out = []
    for r in f:
        price = _num(_g(r, "pblntfPclnd", "pblntfPc", "stdlandPc"))
        if not price:
            continue
        out.append({"pnu": str(_g(r, "pnu") or ""), "jibun": str(_g(r, "mnnmSlno", "jibun") or ""),
                    "price": price, "year": str(_g(r, "stdrYear") or year),
                    "zone": str(_g(r, "prposAreaNm1", "prposArea1Nm", "prposAreaNm") or ""),
                    "land_use": str(_g(r, "ladUseSittnNm", "ladUseSittn") or ""),
                    "road": str(_g(r, "roadSideCodeNm", "roadSideNm") or ""),
                    "area": _num(_g(r, "lndpclAr", "ar")), "keys": sorted(r.keys())})
    src = Source(id="API_VWORLD_REFER", title=f"브이월드 표준지공시지가 속성조회({year})", publisher="국토교통부",
                 url=NED_REFER, retrieved_at=ts, as_of=f"{year}-01-01", method="api")
    return out, src


def change_factor(c, sido: str, sigungu: str, year: int) -> tuple[float, int, str, Source]:
    """공시기준일(1월 1일)부터 최신 달까지 시군구 지가변동률 누계 → 시점수정치."""
    p = {"KEY": key("REB_KEY"), "Type": "json", "STATBL_ID": REB_LAND_CHANGE, "DTACYCLE_CD": "MM",
         "ITM_ID": "100001", "START_WRTTIME": f"{year}01", "END_WRTTIME": f"{year}12", "pIndex": 1, "pSize": 1000}
    data, ts = c.get(REB_URL, p)
    rows = []
    for b in (data or {}).get("SttsApiTblData") or []:
        rows.extend(b.get("row") or [])
    sel = [r for r in rows if sigungu and sigungu in str(r.get("CLS_FULLNM") or r.get("CLS_NM") or "")
           and (not sido or sido[:2] in str(r.get("CLS_FULLNM") or ""))]
    if not sel:
        raise ApiError(f"R-ONE 지가변동률 {sigungu} 없음(행 {len(rows)})")
    by = {}
    for r in sel:
        v = _num(r.get("DTA_VAL"))
        t = str(r.get("WRTTIME_IDTFR_ID") or r.get("WRTTIME_DESC") or "")
        if v is not None and t:
            by[t] = v
    if not by:
        raise ApiError(f"R-ONE 지가변동률 {sigungu} 값 없음")
    f = 1.0
    for t in sorted(by):
        f *= 1 + by[t] / 100
    last = sorted(by)[-1]
    src = Source(id="API_REB_LANDCHANGE", title="한국부동산원 R-ONE 지역별 지가변동률(월)", publisher="한국부동산원",
                 url=REB_URL, retrieved_at=ts, as_of=ts[:10], method="api")
    return f, len(by), last, src


def pick_standard(stds: list[dict], zone: str, land_use: str, target_price: float | None):
    """비교표준지: 같은 용도지역 → 같은 이용상황 → 대상 공시지가와 가장 가까운 것."""
    same = [s for s in stds if zone and s["zone"] and (s["zone"] in zone or zone in s["zone"])]
    if not same:
        return None, 0, "같은 법정동에 같은 용도지역 표준지 없음"
    use = [s for s in same if land_use and s["land_use"] == land_use] or same
    why = ("같은 용도지역·같은 이용상황" if use is not same else "같은 용도지역(같은 이용상황 없음)")
    best = min(use, key=lambda s: abs(s["price"] - target_price) if target_price else 0)
    return best, len(same), why


def _purchase_area(deal):
    """매입 대상 면적과 그 면적의 개별공시지가 가중평균(원/㎡)."""
    v = deal.val
    if v("site.zone_net_area_m2") and v("site.zone_official_land_value"):
        a = v("site.zone_net_area_m2")
        return a, v("site.zone_official_land_value") * 1e8 / a, "정비구역 경계 안 사유 지목 필지(지적도 근사, 도로·공원 등 공공용지 지목 제외)"
    rows = [r for r in (deal.table("zone_flag_parcels") or {}).get("rows") or [] if r.get("rel") == "구역 안"]
    net = [r for r in rows if r.get("jimok") not in PUBLIC_JIMOK and isinstance(r.get("area"), Fact) and r["area"].value]
    if net:
        a = sum(r["area"].value for r in net)
        a_all = sum(r["area"].value for r in rows if isinstance(r.get("area"), Fact) and r["area"].value)
        pv = [(r["area"].value, r["price"].value) for r in net if isinstance(r.get("price"), Fact) and r["price"].value]
        pa = sum(x for x, _ in pv)
        avg = sum(x * y for x, y in pv) / pa if pa else None
        zone = v("planning.zone_area_m2")
        if zone and a_all and not (1 - WALK_MATCH <= a_all / zone <= 1 + WALK_MATCH):
            # 필지 따라가기가 구역 밖까지 번지거나 덜 모은 경우: 고시 구역면적 × 따라간 필지의 사유 지목 비율
            share = a / a_all
            return (zone * share, avg,
                    f"고시 구역면적 {zone:,.0f}㎡ × 사유 지목 비율 {share:.1%}(정비구역 표시가 이어진 필지 {len(rows)}개 {a_all:,.0f}㎡가 "
                    f"구역면적과 {a_all / zone - 1:+.0%} 달라 면적은 고시 값, 비율만 씀 — 도로·공원 등 공공용지 지목 제외, 국공유 대지는 못 가림)")
        return a, avg, f"정비구역 표시가 이어진 필지 중 사유 지목 {len(net)}필지(지적도 근사, 도로·공원 등 공공용지 지목 제외)"
    prow = [r for r in (deal.table("parcels") or {}).get("rows") or []
            if isinstance(r.get("area"), Fact) and r["area"].value]
    if prow:
        a = sum(r["area"].value for r in prow)
        pv = [(r["area"].value, r["price"].value) for r in prow if isinstance(r.get("price"), Fact) and r["price"].value]
        pa = sum(x for x, _ in pv)
        avg = sum(x * y for x, y in pv) / pa if pa else None
        lot = v("planning.lot_area_m2") or v("planning.zone_area_m2")
        if lot and a < lot * (1 - WALK_MATCH):
            # 정비구역 필지를 못 모아 대표 필지만 남은 경우: 면적은 쓰지 않고 공시지가(개별요인 기준)만 씀
            return None, avg, (f"입력 필지 {len(prow)}개 {a:,.0f}㎡가 사업 대지 {lot:,.0f}㎡보다 훨씬 작아 매입 대상 면적을 구하지 못함"
                               " — 구역 필지 목록이 있으면 함께 넣을 것")
        return a, avg, f"입력 필지 {len(prow)}개(토지특성 면적)"
    return None, None, ""


def _prior_multiplier(note: str):
    m = re.search(r"토지\s*=\s*[^,]*?보정률\s*([\d.]+)", note or "")
    return float(m.group(1)) if m else None


def apply(deal, c, status, today: dt.date | None = None):
    """감정평가 방식(공시지가기준법) 토지비 추정을 표·값·검토 메모로. 모델 입력(토지비)은 바꾸지 않는다."""
    from .orchestrator import site_zoning
    today = today or dt.date.today()
    pnu = str(deal.val("site.pnu") or "")
    zone, _ = site_zoning(deal)
    if len(pnu) < 10 or not zone:
        status["land_appraisal"] = "대상 필지 코드·용도지역 없음"
        return None
    area, target, abasis = _purchase_area(deal)
    land_use = ""
    for r in (deal.table("parcels") or {}).get("rows") or []:
        if isinstance(r.get("land_use"), Fact) and r["land_use"].value:
            land_use = str(r["land_use"].value)
            break
    stds, ssrc, year = [], None, None
    for y in (today.year, today.year - 1):
        try:
            stds, ssrc = standard_lands(c, pnu[:10], y)
        except CollectError as e:
            status["land_appraisal"] = f"표준지 조회 실패: {e}"[:160]
            stds = []
        if stds:
            year = y
            break
    if not stds:
        status.setdefault("land_appraisal", "같은 법정동 표준지 없음")
        return None
    deal.add_source(ssrc)
    std, n_same, why = pick_standard(stds, zone, land_use, target)
    if not std:
        status["land_appraisal"] = why
        return None
    same_vals = sorted(s["price"] for s in stds if s["zone"] and (s["zone"] in zone or zone in s["zone"]))
    # 시점수정
    addr = str(deal.val("site.jibun_address") or deal.val("site.address_input") or "").split()
    sido, sigungu = (addr[0] if addr else ""), (addr[1] if len(addr) > 1 else "")
    tf, tnote, tsrc = 1.0, "지가변동률 못 받음 — 1.00(확인 필요)", None
    try:
        f, n, last, tsrc = change_factor(c, sido, sigungu, year)
        if year < today.year:                        # 전년도 표준지면 그해 12개월 + 올해 누계
            try:
                f2, n2, last, _ = change_factor(c, sido, sigungu, today.year)
                f, n = f * f2, n + n2
            except CollectError:
                pass
        tf, tnote = f, f"{sigungu} 지가변동률 {year}년 1월~{last} {n}개월 누계(시군구 전체, 용도지역별 아님)"
        deal.add_source(tsrc)
    except CollectError as e:
        status["land_change"] = str(e)[:120]
    # 개별요인
    indiv = round(target / std["price"], 3) if target else 1.0
    inote = ("대상 매입 면적 개별공시지가 가중평균 ÷ 비교표준지 공시지가(토지가격비준표 원표 대신 비준표로 산정된 개별공시지가를 씀)"
             if target else "대상 개별공시지가 없음 — 1.00(확인 필요)")
    # 그 밖의 요인
    ppy = deal.get("market.land_ppy_median")
    other, onote = 1.0, "토지 실거래 없음 — 1.00(확인 필요)"
    if not ppy.is_blank and same_vals:
        trade_m2 = ppy.value * 1e4 / M2_PER_PY
        base = statistics.median(same_vals) * tf
        other = round(trade_m2 / base, 3)
        onote = (f"실거래 ㎡당 {trade_m2:,.0f}원({ppy.note or ''}) ÷ (같은 법정동 같은 용도지역 표준지 {len(same_vals)}개 ㎡당 중앙값 "
                 f"{statistics.median(same_vals):,.0f}원 × 시점수정 {tf:.4f}). 거래 시점 수정 생략")
    unit = std["price"] * tf * 1.0 * indiv * other
    ins = ["tables.land_appraisal"]
    rows = [
        ("비교표준지 공시지가", f"{std['price']:,.0f}원/㎡", f"{year}년 표준지(같은 법정동, {why}, 후보 {n_same}개) 용도지역 {std['zone']}·이용상황 {std['land_use'] or '-'}"),
        ("시점수정", f"{tf:.4f}", tnote),
        ("지역요인", "1.000", "같은 법정동 표준지(인근지역)"),
        ("개별요인", f"{indiv:.3f}", inote),
        ("그 밖의 요인 보정", f"{other:.3f}", onote),
        ("산정 단가", f"{unit:,.0f}원/㎡ ({unit * M2_PER_PY / 1e4:,.0f}만원/평)", "위 다섯 값의 곱"),
    ]
    if area:
        rows.append(("매입 대상 면적", f"{area:,.1f}㎡", abasis))
        rows.append(("토지가액(추정)", f"{unit * area / 1e8:,.1f}억원", "산정 단가 × 매입 대상 면적 — 건물·지장물 보상 제외"))
    deal.set_table("land_appraisal", "토지비 감정평가 방식 추정(공시지가기준법 — 정식 감정평가 아님)", [
        {"key": "item", "label": "항목", "w": 1.4}, {"key": "value", "label": "값", "w": 1.4}, {"key": "basis", "label": "근거", "w": 4.2}],
        [{"item": a, "value": b, "basis": cc} for a, b, cc in rows], source_id=ssrc.id,
        note="감정평가에 관한 규칙 제14조 순서. 추정 — 확인 필요. 기본 토지비는 실거래 기준이고 이 값은 비교용")
    deal.set("market.land_appraisal_unit_m2", Fact.model(round(unit, 0), "원/㎡", ins, "추정 — 공시지가기준법(정식 감정평가 아님)"))
    deal.set("market.land_appraisal_other_factor", Fact.model(other, None, ins, onote))
    deal.set("market.land_appraisal_time_factor", Fact.model(round(tf, 4), None, ins, tnote))
    out = {"std": std["price"], "time": tf, "indiv": indiv, "other": other, "unit": unit, "area": area, "basis": abasis,
           "target": target, "n_std": n_same, "year": year}
    if area:
        deal.set("market.land_purchase_area_m2", Fact.model(round(area, 1), "㎡", ins, abasis))
        deal.set("market.land_appraisal_100m", Fact.model(round(unit * area / 1e8, 1), "억원", ins,
                                                          "추정 — 공시지가기준법 단가 × 매입 대상 면적(건물 제외)"))
    _compare(deal, out)
    deal.meta["land_appraisal"] = out
    status["land_appraisal"] = (f"ok(표준지 {year} 후보 {n_same}개 {std['price']:,.0f}원/㎡ · 시점 {tf:.4f} · 개별 {indiv:.3f} · "
                                f"그 밖 {other:.3f} → {unit:,.0f}원/㎡" + (f" × {area:,.0f}㎡ = {unit * area / 1e8:,.1f}억원" if area else "") + ")")
    return out


def _compare(deal, a: dict):
    """고시 종전자산 · 실거래 방식 · 감정평가 방식 차이를 면적·단가·건물 포함 여부로 나눈다."""
    v = deal.val
    prior, ppy = deal.get("planning.prior_asset_100m"), v("market.land_ppy_median")
    lot = v("planning.lot_area_m2") or v("site.zone_net_area_m2") or v("site.parcels_area_m2")
    if not ppy or not lot:
        return
    tm2 = ppy * 1e4 / M2_PER_PY
    t_lot = tm2 * lot / 1e8
    parts = [f"실거래 방식(기본값) {t_lot:,.1f}억원 = ㎡당 {tm2:,.0f}원 × 사업 대지 {lot:,.0f}㎡"]
    out = {"trade_lot": round(t_lot, 1), "lot": lot}
    if a.get("area"):
        t_buy = tm2 * a["area"] / 1e8
        a_buy = a["unit"] * a["area"] / 1e8
        parts.append(f"매입 대상 면적 {a['area']:,.0f}㎡로 바꾸면 {t_buy:,.1f}억원(면적 차이 {t_buy - t_lot:+,.1f}억원)")
        parts.append(f"감정평가 방식 {a_buy:,.1f}억원(단가 차이 {a_buy - t_buy:+,.1f}억원)")
        out.update(trade_buy=round(t_buy, 1), appraisal=round(a_buy, 1), area_eff=round(t_buy - t_lot, 1),
                   unit_eff=round(a_buy - t_buy, 1))
        if not prior.is_blank:
            rem = prior.value - a_buy
            parts.append(f"고시 종전자산 {prior.value:,.1f}억원과 남은 차이 {rem:+,.1f}억원 — 고시 종전자산은 건물·공동주택 값이 들고 "
                         "공시지가 × 보정률로 산정해 이 값에는 건물 몫과 보정률 차이가 섞임")
            out.update(prior=prior.value, rest=round(rem, 1))
            mul = _prior_multiplier(prior.note)
            if mul and a.get("target"):
                parts.append(f"고시 토지 보정률 {mul:g}배 vs 감정평가 방식 단가 ÷ 개별공시지가 {a['unit'] / a['target']:.2f}배")
                out.update(prior_mult=mul, our_mult=round(a["unit"] / a["target"], 2))
    else:
        a_lot = a["unit"] * lot / 1e8
        parts.append(f"매입 대상 면적을 구하지 못해 사업 대지로 견줌: 감정평가 방식 {a_lot:,.1f}억원(단가 차이 {a_lot - t_lot:+,.1f}억원)"
                     + (f" — {a['basis']}" if a.get("basis") else ""))
        out.update(appraisal=round(a_lot, 1), unit_eff=round(a_lot - t_lot, 1), area_eff=None)
        if not prior.is_blank:
            rem = prior.value - a_lot
            parts.append(f"고시 종전자산 {prior.value:,.1f}억원과 남은 차이 {rem:+,.1f}억원 — 면적 차이·건물 몫·보정률 차이가 섞임")
            out.update(prior=prior.value, rest=round(rem, 1))
    deal.meta["land_compare"] = out
    deal.review.append({"path": "tables.land_appraisal", "kind": "토지비 비교(감정평가 방식 추정)", "reason": ". ".join(parts)
                        + ". 기본 토지비는 실거래 기준 유지 — 감정평가 방식은 정식 감정평가가 아닌 공개자료 추정"})
