"""실물 업사이드·호텔 운영실적 — 예시 IM 의 '업사이드' '호텔 운영실적' 장.

업사이드(가치 영향, 억원) = 시장값과 모델 가정의 차이만큼 NOI 가 바뀔 때 매각 Cap 으로 환원한 값.
- 임대료: (시장 임대료 − 가정 임대료) × 임대면적 × 12 × 임대율 → ΔNOI ÷ 매각 Cap
- 임대율: 가정 임대료 × 임대면적 × 12 × (시장 임대율 − 가정 임대율) → ΔNOI ÷ 매각 Cap
- 호텔 점유율·ADR: Δ객실매출 × (1 + 부대매출 비율) × GOP 마진 → ΔNOI ÷ 매각 Cap(운영사 보수 차이 무시)
- 매각 Cap: 매각가 × 가정 Cap ÷ 리서치 Cap − 매각가
시장값이 없거나 단위가 다르면 그 줄은 넣지 않는다. 양수만 업사이드 합계에 더한다.
"""
from __future__ import annotations

from ..facts import Fact

SRC = "model.op_upside"


def _m(v, unit, nd=2, inputs=None, note=None):
    return Fact.model(None if v is None else round(v, nd), unit, list(inputs or [SRC]), note)


def _mk(deal, path, unit=None):
    f = deal.get(path)
    if f is None or f.value is None or not isinstance(f.value, (int, float)):
        return None
    if unit and f.unit and f.unit != unit:
        return None
    return float(f.value)


def upside(deal, base) -> None:
    p, res = base.get("params") or {}, base.get("result")
    kind = base.get("kind")
    rows = []
    if res:
        cap = p["exit_cap_pct"] / 100
        if kind == "lease" and p.get("nla_py") and not p.get("segments"):     # 복합건물은 용도별로 시장값이 달라 건물 평균과 비교 안 함
            m = _mk(deal, "market.lease_rent_median", "원/평/월")
            if m is not None and p.get("rent_ppy"):
                dn = (m - p["rent_ppy"]) * p["nla_py"] * 12 * p["occupancy_pct"] / 100 / 1e8
                rows.append(("임대료(평당 월)", p["rent_ppy"], m, "원/평/월", 0, (m / p["rent_ppy"] - 1) * 100, dn / cap,
                             ["model_inputs.rent_ppy", "market.lease_rent_median"], "리서치사 임대안내문 권역 중앙값"))
            vac = _mk(deal, "market.lease_vacancy_pct", "%")
            if vac is not None and p.get("rent_ppy"):
                mo = 100 - vac
                dn = p["rent_ppy"] * p["nla_py"] * 12 * (mo - p["occupancy_pct"]) / 100 / 1e8
                rows.append(("임대율", p["occupancy_pct"], mo, "%", 1, mo - p["occupancy_pct"], dn / cap,
                             ["model_inputs.occupancy_pct", "market.lease_vacancy_pct"], "100 − 권역 Grade A 공실률"))
        if kind == "hotel_hold" and p.get("rooms") and not p.get("lease_fixed_rent"):     # 임차형은 점유율·ADR 이 NOI 와 무관
            mult = (1 + p["other_rev_pct"] / 100) * p["gop_margin_pct"] / 100
            mo = _mk(deal, "market.hotel_occ_pct", "%")
            if mo is not None:
                dn = p["rooms"] * p["adr_won"] * 365 * (mo - p["occupancy_pct"]) / 100 / 1e8 * mult
                rows.append(("객실 점유율", p["occupancy_pct"], mo, "%", 1, mo - p["occupancy_pct"], dn / cap,
                             ["model_inputs.occupancy_pct", "market.hotel_occ_pct"], "서울 호텔 평균(C&W)"))
            ma = _mk(deal, "market.hotel_adr_won", "원")
            if ma is not None and p.get("adr_won"):
                dn = p["rooms"] * 365 * p["occupancy_pct"] / 100 * (ma - p["adr_won"]) / 1e8 * mult
                rows.append(("ADR", p["adr_won"], ma, "원", 0, (ma / p["adr_won"] - 1) * 100, dn / cap,
                             ["model_inputs.adr_won", "market.hotel_adr_won"], "서울 호텔 평균(C&W, RevPAR ÷ 점유율)"))
        rc = _mk(deal, "market.exit_cap_research_pct", "%")
        if rc and res.get("exit_value"):
            dv = res["exit_value"] * p["exit_cap_pct"] / rc - res["exit_value"]
            rows.append(("매각 Cap rate", p["exit_cap_pct"], rc, "%", 2, rc - p["exit_cap_pct"], dv,
                         ["model_inputs.exit_cap_pct", "market.exit_cap_research_pct", "returns.exit_value"], "리서치사 권역 Cap"))
    out = []
    for lab, b, m, u, nd, gap, dv, inp, basis in rows:
        gu = "%p" if u == "%" else "%"
        out.append({"item": lab, "base": _m(b, u, nd, inp), "market": _m(m, u, nd, inp), "gap": _m(gap, gu, 1 if u != "%" else 2, inp),
                    "value": _m(dv, "억원", 1, inp + [SRC]), "basis": basis})
    deal.set_table("upside", "시장 대비 업사이드(가치 영향)", [
        {"key": "item", "label": "항목", "w": 1.4}, {"key": "base", "label": "모델 가정", "fmt": ",.2f"},
        {"key": "market", "label": "시장값", "fmt": ",.2f"}, {"key": "gap", "label": "차이", "fmt": ",.2f"},
        {"key": "value", "label": "가치 영향(억원)", "fmt": ",.1f"}, {"key": "basis", "label": "시장값 근거", "w": 2}],
        out, unit="억원",
        note="가치 영향 = 차이만큼 바뀐 NOI ÷ 매각 Cap(매각 Cap 줄은 매각가 차이). 다른 가정은 그대로, 비용·임대 기간은 반영 안 함")
    pos = sum(r[6] for r in rows if r[6] > 0)
    note = None if res else "모델 결과 없음"
    if res and not rows:
        note = "비교할 시장값 없음"
    paths = ["tables.upside"]
    deal.set("returns.upside_value_total", _m(pos if rows else None, "억원", 1, paths, note))
    deal.set("returns.upside_value_pct", _m(pos / res["price"] * 100 if rows and res.get("price") else None, "%", 1,
                                            paths + ["cost.purchase_price"], note))
    deal.set("returns.upside_item_count", _m(sum(1 for r in rows if r[6] > 0) if rows else None, "개", 0, paths, note))


def hotel_perf(deal, base) -> None:
    p, res = base.get("params") or {}, base.get("result")
    on = bool(res) and base.get("kind") == "hotel_hold" and bool(p.get("rooms"))
    rows = []
    if on:
        n = int(p["hold_years"])
        for y in res["years"][:n]:
            rr = y["rooms_rev"] if y.get("rooms_rev") is not None else y["rent"]
            tot = y["hotel_total"] if y.get("hotel_total") is not None else y["rent"] + y["other"]
            rows.append({"year": f"{y['year']}년차", "rooms_rev": _m(rr, "억원", 1), "other": _m(tot - rr, "억원", 1),
                         "total": _m(tot, "억원", 1), "gop": _m(y["gop"], "억원", 1),
                         "gop_m": _m(y["gop"] / tot * 100 if tot else None, "%", 1),
                         "fee": _m((y["base_fee"] or 0) + (y["incentive"] or 0), "억원", 1), "noi": _m(y["noi"], "억원", 1),
                         "noi_m": _m(y["noi"] / tot * 100 if tot else None, "%", 1),
                         "revpar": _m(rr * 1e8 / (p["rooms"] * 365), "원", 0)})
    deal.set_table("hotel_perf", "호텔 운영 지표(모델 추정, 연차별)", [
        {"key": "year", "label": "연차"}, {"key": "rooms_rev", "label": "객실매출", "fmt": ",.1f"},
        {"key": "other", "label": "부대매출", "fmt": ",.1f"}, {"key": "total", "label": "총매출", "fmt": ",.1f"},
        {"key": "gop", "label": "GOP", "fmt": ",.1f"}, {"key": "gop_m", "label": "GOP 마진(%)", "fmt": ".1f"},
        {"key": "fee", "label": "운영사 보수", "fmt": ",.1f"}, {"key": "noi", "label": "NOI", "fmt": ",.1f"},
        {"key": "noi_m", "label": "NOI 마진(%)", "fmt": ".1f"}, {"key": "revpar", "label": "RevPAR(원)", "fmt": ",.0f"}],
        rows, unit="억원", note="과거 운영실적이 아니라 가정으로 계산한 예상치 — 실제 실적(최근 3년 P&L)은 운영사 자료로 갱신 필요")
    kp = []
    if on:
        y1 = res["years"][0]
        rp = (y1["rooms_rev"] if y1.get("rooms_rev") is not None else y1["rent"]) * 1e8 / (p["rooms"] * 365)
        for lab, v, mpath, u, nd in (("객실 점유율", p["occupancy_pct"], "market.hotel_occ_pct", "%", 1),
                                     ("ADR", p["adr_won"], "market.hotel_adr_won", "원", 0),
                                     ("RevPAR", rp, "market.hotel_revpar_won", "원", 0)):
            m = _mk(deal, mpath, u)
            gap = None if m is None or not m else (v / m - 1) * 100
            kp.append({"item": lab, "model": _m(v, u, nd), "market": _m(m, u, nd, [mpath]),
                       "gap": _m(gap, "%", 1, [SRC, mpath])})
    deal.set_table("hotel_kpis", "운영 지표 vs 서울 호텔 시장(1년차)", [
        {"key": "item", "label": "지표"}, {"key": "model", "label": "모델 1년차", "fmt": ",.1f"},
        {"key": "market", "label": "서울 시장", "fmt": ",.1f"}, {"key": "gap", "label": "시장 대비(%)", "fmt": "+.1f"}],
        kp, note="서울 시장값은 C&W 2026 리포트의 2025년 전 등급 평균 — 등급·입지 보정 전")


def build(deal, base) -> None:
    if not isinstance(base, dict) or "params" not in base:
        return
    upside(deal, base)
    hotel_perf(deal, base)
