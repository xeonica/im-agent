"""소형 근생·상가주택 매입가 근거 — 비슷한 규모 건물 한 동 전체 매매 실거래.

사용자 지침(2026-12-29): 소형 근생·상가주택(예: 지방 꼬마빌딩)은 실거래가 기준으로 매입가를 추정한다.
대형 오피스는 지금처럼 NOI ÷ Cap(직접환원)을 쓰고 실거래는 대조값으로만 둔다.

자료
- 상업업무용 매매(국토부): 거래유형 '일반'(건물 한 동 전체)만, 지분 거래 제외. 연면적 하한 없음
  (실물 매매 사례 표는 연면적 1,000㎡ 이상만 남겨 소형 건물 거래가 빠짐).
- 단독/다가구 매매(국토부): 대상 건물의 주용도·기타용도에 '주택'이 있을 때(상가주택은 주용도가 주택이면
  상업업무용이 아니라 단독·다가구로 신고됨). 지분 거래 표시가 없는 자료라 그대로 씀.

비교 사례 고르기(앞 단계에서 남는 거래가 MIN_STEP 건 이상일 때만 좁힘)
1) 같은 용도지역(상업업무용 거래만 용도지역이 있어, 주택이 섞인 대상은 건너뜀)
2) 연면적 0.5~2배, 모자라면 1/3~3배
3) 같은 법정동
가격: 대지 평당 중앙값 × 대상 대지면적(소형 건물 거래는 땅값 비중이 커 대지 평당가로 비교하는 관행),
연면적 평당 중앙값 × 대상 연면적은 대조값으로 함께 둔다.
"""
from __future__ import annotations

import statistics

from ..facts import Fact
from .http import CollectError

M2_PER_PY = 3.305785
SMALL_GFA_M2 = 3000.0      # 분석 기본값(공개 출처 없음) — 대상 연면적이 이보다 작으면 소형 건물로 봄
SMALL_SECTORS = ("op_retail", "op_office", "op_mixed")
MIN_STEP = 5               # 분석 기본값 — 거르기 단계마다 이 건수 이상 남을 때만 좁힘
MIN_USE = 3                # 분석 기본값 — 이보다 적으면 매입가 추정에 쓰지 않음
BANDS = ((0.5, 2.0), (1 / 3, 3.0))


def target_gfa(deal) -> float | None:
    rows = (deal.table("existing_buildings") or {}).get("rows") or []
    vals = [r["tot_area"].value for r in rows if isinstance(r.get("tot_area"), Fact) and r["tot_area"].value]
    return round(sum(vals), 1) if vals else None


def has_housing(deal) -> bool:
    rows = (deal.table("existing_buildings") or {}).get("rows") or []
    return any("주택" in f"{r.get('use') or ''} {r.get('etc_use') or ''}" for r in rows)


def applies(deal) -> bool:
    g = target_gfa(deal)
    return (deal.meta.get("sector") in SMALL_SECTORS) and g is not None and g < SMALL_GFA_M2


def _rows(comps: list[dict], sh: list[dict]) -> list[dict]:
    out = []
    for it in comps:
        if not it["src"].id.endswith("NRG_TRADE") or it.get("btype") != "일반" or "지분" in (it.get("share") or ""):
            continue
        out.append({**it, "kind": "상업업무용"})
    for it in sh:
        out.append({**it, "kind": "단독·다가구", "use": it.get("house_type") or "단독·다가구"})
    return [r for r in out if r.get("area_m2") and r.get("plottage_m2") and r.get("amount_10k")]


def _rural(name: str) -> bool:
    """읍·면 지역 거래(법정동 이름이 '…읍'·'…면'으로 시작하거나 '…리'로 끝남)."""
    t = (name or "").split()
    return bool(t) and (t[0].endswith(("읍", "면")) or t[-1].endswith("리"))


def _zkey(z: str) -> str:
    return (z or "").replace("지역", "").replace(" ", "")


def select(rows: list[dict], gfa: float, zone: str, dong: str, mixed: bool,
           diag: dict | None = None) -> tuple[list[dict], list[str]]:
    """비교 사례 거르기. (남은 거래, 적용한 기준 목록). diag 에 단계별 건수를 남김."""
    diag = diag if diag is not None else {}
    use, steps = rows, []
    diag["pool"] = len(rows)
    if dong and not _rural(dong):                   # 시내 동 대상이면 읍·면 거래(땅값 수준이 다름) 제외
        town = [r for r in use if not _rural(r.get("dong") or "")]
        diag["town"] = len(town)
        if len(town) >= MIN_STEP and len(town) < len(use):
            use, steps = town, steps + ["읍·면 제외"]
    if zone and not mixed:
        zk = _zkey(zone)
        same = [r for r in use if r.get("land_use") and (_zkey(r["land_use"]) in zk or zk in _zkey(r["land_use"]))]
        diag["zone"] = len(same)
        if len(same) >= MIN_STEP:
            use, steps = same, steps + [f"같은 용도지역({zone})"]
    for lo, hi in BANDS:
        band = [r for r in use if lo <= r["area_m2"] / gfa <= hi]
        diag[f"band_{lo:.2g}_{hi:.0f}"] = len(band)
        if len(band) >= MIN_STEP:
            use, steps = band, steps + [f"연면적 {lo:.2g}~{hi:.0f}배"]
            break
    if dong:
        near = [r for r in use if r.get("dong") and (r["dong"] in dong or dong in r["dong"])]
        diag["dong"] = len(near)
        if len(near) >= MIN_STEP:
            use, steps = near, steps + [f"같은 법정동({dong})"]
    return use, steps


def collect(deal, c, lawd: str, months: int, comps: list[dict], status: dict):
    if not applies(deal) or not lawd:
        return
    from . import apis
    from .orchestrator import months_back, site_zoning, _note
    mixed = has_housing(deal)
    sh = []
    if mixed:
        for ymd in months_back(months):
            try:
                items, src = apis.rtms(c, "sh_trade", lawd, ymd)
                deal.add_source(src)
                for it in items:
                    it["src"] = src
                sh.extend(items)
                status.setdefault("sh_trade", "ok")
            except CollectError as e:
                status["sh_trade"] = str(e)
                _note(deal, "tables.small_sale_comps", e, f"실거래가 단독/다가구 {ymd}")
                break
    gfa = target_gfa(deal)
    rows = _rows(comps, sh)
    zone, _ = site_zoning(deal)
    dong = str(deal.val("site.dong") or "")
    diag: dict = {}
    use, steps = select(rows, gfa, zone, dong, mixed and bool(sh), diag)   # 단독/다가구 거래는 용도지역이 없어 섞일 때만 용도지역 거르기 생략
    use.sort(key=lambda r: r["date"], reverse=True)
    use = use[:40]
    tbl = []
    for i, it in enumerate(use):
        src = it["src"]
        amt = Fact(round(it["amount_10k"] / 1e4, 2), "억원", src.id, src.as_of, "api", note="거래금액(만원) ÷ 10,000")
        r = {"date": it["date"], "kind": it["kind"], "dong": it.get("dong") or "", "use": it.get("use") or "",
             "zone": it.get("land_use") or "", "gfa": Fact(it["area_m2"], "㎡", src.id, src.as_of, "api"),
             "plot": Fact(it["plottage_m2"], "㎡", src.id, src.as_of, "api"), "amount": amt,
             "built": str(int(it["built"])) if it.get("built") else ""}
        r["land_ppy"] = Fact.model(round(amt.value * 1e4 / (it["plottage_m2"] / M2_PER_PY), 0), "만원/평",
                                   [f"tables.small_sale_comps[{i}].amount", f"tables.small_sale_comps[{i}].plot"], "거래금액 ÷ 대지(평)")
        r["gfa_ppy"] = Fact.model(round(amt.value * 1e4 / (it["area_m2"] / M2_PER_PY), 0), "만원/평",
                                  [f"tables.small_sale_comps[{i}].amount", f"tables.small_sale_comps[{i}].gfa"], "거래금액 ÷ 연면적(평)")
        tbl.append(r)
    src_txt = "상업업무용·단독/다가구" if mixed else "상업업무용"
    basis = (" · ".join(steps) if steps else "같은 시군구 전체") + f" {len(tbl)}건"
    deal.set_table("small_sale_comps", f"소형 건물 매매 사례({src_txt} 실거래 중 건물 한 동 전체 거래)", [
        {"key": "date", "label": "계약일"}, {"key": "kind", "label": "자료"}, {"key": "dong", "label": "법정동"},
        {"key": "use", "label": "용도"}, {"key": "gfa", "label": "연면적(㎡)", "fmt": ",.0f"},
        {"key": "plot", "label": "대지(㎡)", "fmt": ",.0f"}, {"key": "amount", "label": "거래금액(억원)", "fmt": ",.1f"},
        {"key": "land_ppy", "label": "대지 평당(만원)", "fmt": ",.0f"}, {"key": "built", "label": "준공"}], tbl,
        note=f"국토부 {src_txt} 매매 실거래, 최근 {months}개월, 같은 시군구. 거른 기준: {basis}")
    deal.meta["small_bldg"] = {"gfa": gfa, "mixed": mixed, "site_zone": zone, "sh_count": len(sh), "used": len(tbl), "steps": steps, **diag}
    if len(tbl) < MIN_USE:
        deal.review.append({"path": "market.small_land_ppy_median", "kind": "소형 건물 실거래 부족",
                            "reason": f"대상 연면적 {gfa:,.0f}㎡ 소형 건물이라 비슷한 규모 동 전체 거래로 매입가를 보려 했으나 "
                                      f"거래가 {len(tbl)}건뿐({src_txt}, 최근 {months}개월) — 매입가는 매도 호가·감정가 필요"})
        return
    ins = lambda k: [f"tables.small_sale_comps[{i}].{k}" for i in range(len(tbl))]
    lp = sorted(r["land_ppy"].value for r in tbl)
    gp = sorted(r["gfa_ppy"].value for r in tbl)
    q = (lambda v: (statistics.quantiles(v, n=4)[0], statistics.quantiles(v, n=4)[2]) if len(v) >= 4 else (v[0], v[-1]))
    deal.set("market.small_comps_used", Fact.model(len(tbl), "건", ["tables.small_sale_comps"], basis))
    deal.set("market.small_land_ppy_median", Fact.model(round(statistics.median(lp), 0), "만원/평", ins("land_ppy"),
                                                        f"{basis} 대지 평당가 중앙값"))
    deal.set("market.small_gfa_ppy_median", Fact.model(round(statistics.median(gp), 0), "만원/평", ins("gfa_ppy"),
                                                       f"{basis} 연면적 평당가 중앙값"))
    a, b = q(lp)
    deal.set("market.small_land_ppy_range", Fact.model(f"{a:,.0f}~{b:,.0f}만원/평(사분위) · 최저 {lp[0]:,.0f} · 최고 {lp[-1]:,.0f}",
                                                       None, ins("land_ppy")))
    if len(tbl) < MIN_STEP:
        deal.review.append({"path": "market.small_land_ppy_median", "kind": "소형 건물 실거래 표본",
                            "reason": f"매입가 근거 거래가 {len(tbl)}건({basis})으로 적음 — 중앙값이 한두 건에 좌우됨, "
                                      f"대지 평당 범위 {lp[0]:,.0f}~{lp[-1]:,.0f}만원"})
