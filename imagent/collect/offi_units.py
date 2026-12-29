"""오피스텔 호실 면적·호당 연면적(분양형 오피스텔 개발의 호실 수 추정 근거).

- 호실당 전용면적: 주변 오피스텔 매매 실거래(국토부) 전용면적 중앙값.
- 호당 연면적: 같은 법정동에서 거래된 오피스텔 건물의 건축물대장 표제부
  '용적률 산정 연면적 ÷ 호수'. 전용률(공개 기준 없음)을 따로 두지 않고 실제 건물에서 바로 잰다.
  표제부 연면적에는 저층 근생 면적이, 호수에는 근생 호실이 섞일 수 있어 설계 면적표로 바꿔야 한다."""
from __future__ import annotations

import statistics

from ..facts import Fact
from .http import CollectError

MAX_BLDGS = 8          # 표제부를 부를 건물 수(거래가 많은 순)
MIN_BLDGS = 3          # 호당 연면적 중앙값에 쓸 최소 건물 수
GROSS_RANGE = (15.0, 300.0)   # 호당 연면적으로 믿을 범위(㎡) — 밖이면 대장 기재 오류·근생 위주로 보고 뺌
RATIO_RANGE = (25.0, 90.0)    # 전용 ÷ 호당 연면적(%) 참고값 범위


def _bun_ji(jibun: str):
    j = str(jibun or "").strip()
    san = j.startswith("산")
    j = j.lstrip("산").strip()
    if not j:
        return None
    a, _, b = j.partition("-")
    if not a.isdigit() or (b and not b.isdigit()):
        return None
    return san, int(a), int(b or 0)


def pnu_of(legal_dong_code: str, jibun: str) -> str | None:
    bj = _bun_ji(jibun)
    if not bj or len(str(legal_dong_code or "")) != 10:
        return None
    san, bun, ji = bj
    return f"{legal_dong_code}{'2' if san else '1'}{bun:04d}{ji:04d}"


def building_ratio(rows: list[dict]) -> tuple[float, float] | None:
    """표제부 행들 → (용적률 산정 연면적 합, 호수 합). 호수가 있는 동만 쓴다."""
    area = units = 0.0
    for r in rows:
        u, a = r.get("units") or 0, r.get("far_area") or 0
        if u > 0 and a > 0:
            area += a
            units += u
    return (area, units) if units > 0 else None


def collect(deal, c, comps: list[dict], status: dict, titles_fn) -> None:
    """comps: 오피스텔 매매 실거래 행(area_m2·dong·jibun·name). titles_fn(c, pnu, status) → (표제부 행, 출처)."""
    offi = [it for it in comps if it["src"].id == "API_RTMS_OFFI_TRADE" and it.get("area_m2")]
    if not offi:
        return
    # 분양가(비교표 최근 200건 전용평당 중앙값)와 같은 표본으로 면적을 잡는다
    t = deal.table("comps")
    rows_ = (t or {}).get("rows") or []
    areas = [r["area"].value for r in rows_ if getattr(r.get("area"), "value", None)]
    if areas:
        deal.set("market.offi_excl_median_m2",
                 Fact.model(round(statistics.median(areas), 1), "㎡", ["tables.comps[*].area"],
                            f"주변 오피스텔 매매 실거래 {len(areas):,}건(분양가와 같은 비교표) 전용면적 중앙값"))
    dong = str(deal.val("site.dong") or "").strip()
    code = str(deal.val("site.legal_dong_code") or "")
    groups: dict[tuple, list] = {}
    for it in offi:
        if dong and str(it.get("dong") or "").strip() == dong and it.get("jibun"):
            groups.setdefault((it["jibun"], it.get("name") or ""), []).append(it["area_m2"])
    rows = []
    for (jibun, name), ar in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:MAX_BLDGS]:
        pn = pnu_of(code, jibun)
        if not pn:
            continue
        try:
            bl, src = titles_fn(c, pn, status)
        except CollectError:
            continue
        got = building_ratio(bl)
        if not got:
            continue
        area, units = got
        gross = area / units
        if not (GROSS_RANGE[0] <= gross <= GROSS_RANGE[1]):
            continue
        deal.add_source(src)
        sid, asof = src.id, src.as_of
        i = len(rows)
        excl = statistics.median(ar)
        rows.append({"name": name or f"{dong} {jibun}", "jibun": jibun,
                     "far_area": Fact(round(area, 1), "㎡", sid, asof, "api"),
                     "units": Fact(int(units), "호", sid, asof, "api"),
                     "gross": Fact.model(round(gross, 1), "㎡", [f"tables.offi_unit_area[{i}].far_area",
                                                                 f"tables.offi_unit_area[{i}].units"],
                                         "용적률 산정 연면적 ÷ 호수"),
                     "excl": Fact.model(round(excl, 1), "㎡", ["tables.comps"], f"이 건물 거래 {len(ar)}건 전용 중앙값"),
                     "n": len(ar)})
    for i, r in enumerate(rows):
        ratio = r["excl"].value / r["gross"].value * 100
        r["ratio"] = Fact.model(round(ratio, 1), "%", [f"tables.offi_unit_area[{i}].excl", f"tables.offi_unit_area[{i}].gross"],
                                "거래 전용 중앙값 ÷ 호당 연면적(참고)")
    deal.set_table("offi_unit_area", f"주변 오피스텔 호당 연면적({dong}, 건축물대장 표제부)", [
        {"key": "name", "label": "건물", "w": 2}, {"key": "jibun", "label": "지번"},
        {"key": "far_area", "label": "용적률산정 연면적(㎡)", "fmt": ",.0f"}, {"key": "units", "label": "호수", "fmt": ",.0f"},
        {"key": "gross", "label": "호당 연면적(㎡)", "fmt": ",.1f"}, {"key": "excl", "label": "거래 전용(㎡)", "fmt": ",.1f"},
        {"key": "ratio", "label": "전용÷호당(%)", "fmt": ",.1f"}], rows)
    if len(rows) >= MIN_BLDGS:
        g = statistics.median(r["gross"].value for r in rows)
        deal.set("market.offi_gross_per_unit_m2",
                 Fact.model(round(g, 1), "㎡", ["tables.offi_unit_area[*].gross"],
                            f"같은 법정동({dong}) 오피스텔 {len(rows)}개 건물 표제부 호당 연면적 중앙값"))
        ok = [r["ratio"].value for r in rows if RATIO_RANGE[0] <= r["ratio"].value <= RATIO_RANGE[1]]
        if ok:
            deal.set("market.offi_excl_ratio_pct",
                     Fact.model(round(statistics.median(ok), 1), "%", ["tables.offi_unit_area[*].ratio"],
                                "거래 전용 중앙값 ÷ 호당 연면적, 건물별 중앙값(참고)"))
        status["offi_units"] = "ok"
    else:
        deal.set("market.offi_gross_per_unit_m2",
                 Fact.blank("㎡", f"같은 법정동({dong})에서 호수가 적힌 오피스텔 표제부가 {len(rows)}개뿐이라 "
                                  f"({MIN_BLDGS}개 미만) 호당 연면적을 쓰지 않음"))
        status["offi_units"] = f"표제부 {len(rows)}개 건물(최소 {MIN_BLDGS})"
