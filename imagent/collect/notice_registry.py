"""원문 대조한 공개 고시 값(notice_registry.yaml)을 주소로 찾아 deal 에 넣는다.

- 맞추는 기준: 시군구 + 법정동 + 본번-부번(고시의 대표 지번). 구역 안 다른 필지는 고시에 목록이 없어 맞추지 않는다.
- 이번 실행에 사람이 넣은 값(documents.yaml·method=human)은 덮지 않는다. 지난 실행의 같은 경로 값은 새 고시 값으로 바꾼다.
- 모든 값은 method=document, status=review(원문 대조 기록이 있어도 사람 확인 대상).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from ..facts import Fact, Source
from .apis import parse_jibun

FILE = Path(__file__).with_name("notice_registry.yaml")


@lru_cache(maxsize=1)
def entries() -> list[dict]:
    return (yaml.safe_load(FILE.read_text(encoding="utf-8")) or {}).get("notices") or []


def _key(addr: str):
    j = parse_jibun(addr or "")
    if "bun" not in j or "dong" not in j:
        return None
    return (j.get("sigungu"), j["dong"], j["bun"], j["ji"])


def find(address: str) -> dict | None:
    k = _key(address)
    if not k:
        return None
    for e in entries():
        if any(_key(a) == k for a in e.get("addresses") or []):
            return e
    return None


def apply(deal, address: str) -> str | None:
    """맞는 고시가 있으면 넣고 그 출처 id 를, 없으면 None."""
    e = find(address)
    if not e:
        return None
    sid = e["id"]
    deal.add_source(Source(id=sid, title=e["title"], publisher=e.get("publisher"), as_of=e.get("as_of"),
                           url=e.get("url"), method="document"))
    for x in e.get("extra_sources") or []:
        deal.add_source(Source(id=x["id"], title=x["title"], publisher=x.get("publisher"), as_of=x.get("as_of"),
                               url=x.get("url"), method="document"))
    mine = set(deal.meta.get("document_paths") or [])
    for path, f in (e.get("facts") or {}).items():
        cur = deal.get(path)
        if path in mine or (not cur.is_blank and cur.method == "human"):     # 사람이 넣은 값이 우선
            continue
        if f.get("source") and f["source"] not in {x["id"] for x in e.get("extra_sources") or []}:
            raise ValueError(f"notice_registry: {path} 의 source {f['source']} 가 extra_sources 에 없음")
        deal.set(path, Fact(value=f["value"], unit=f.get("unit"), source_id=f.get("source") or sid, method="document",
                            status="review", note=f.get("note")))
    derive(deal, sid)
    for name, t in (e.get("tables") or {}).items():
        cur = deal.table(name)
        if cur and cur.get("source_id") not in (None, sid):
            continue
        units = {c["key"]: c.get("unit") for c in t["columns"]}
        rows = [{k: (Fact(value=v, unit=units.get(k), source_id=sid, method="document", status="review")
                     if isinstance(v, (int, float)) and not isinstance(v, bool) else v) for k, v in r.items()}
                for r in t["rows"]]
        cols = [{kk: vv for kk, vv in c.items() if kk != "unit"} for c in t["columns"]]
        deal.set_table(name, t["title"], cols, rows, source_id=sid)
    deal.meta["notice_registry"] = sid
    return sid


M2_PER_PY = 3.305785


def rev_lump(deal) -> None:
    """고시가 총수입만 적고 수입 내역(분양·임대·비주거)을 안 적었으면 총수입 전체를 분양수입 한 덩어리로 둔다(고시 준용)."""
    tot = deal.get("planning.notice_rev_total_100m")
    parts = ("planning.rev_resi_sale_100m", "planning.rev_rental_100m", "planning.rev_nonres_100m")
    if tot.is_blank or not all(deal.get(x).is_blank for x in parts):
        return
    f = Fact.model(tot.value, "억원", ["planning.notice_rev_total_100m"],
                   note=f"고시 총수입 {tot.value:,.1f}억원 — 고시에 수입 내역이 없어 전체를 분양수입 한 덩어리로 둠"
                        "(임대주택·비주거 수입이 섞여 있을 수 있음, 확인 필요)")
    f.status = "review"
    deal.set("planning.rev_resi_sale_100m", f)
    deal.review.append({"path": "planning.rev_resi_sale_100m", "kind": "고시 총수입 준용",
                        "reason": f"고시에 수입 내역이 없어 총수입 {tot.value:,.0f}억원 전체를 분양수입으로 둠 — "
                                  "임대주택·비주거 수입 구분과 분양가는 확인 필요"})


def derive(deal, sid: str) -> None:
    """고시 민감도표에서 공사비 총액·공사비 연면적을 역산한다(둘 다 고시에 직접 적힌 값은 아님 → 확인 필요).

    비례율 = (총수입 − 총지출) ÷ 종전자산 이므로, 공사비만 ±s% 바꿨을 때 비례율 차이 Δ(%p)는
    공사비 × 2s% ÷ 종전자산. → 공사비 = Δ/100 × 종전자산 ÷ (2s/100). 연면적 = 공사비 ÷ 평균단가.
    """
    g = lambda p: deal.get(p).value
    rev_lump(deal)
    lo, hi, step = g("planning.notice_ratio_build_low_pct"), g("planning.notice_ratio_build_high_pct"), g("planning.notice_build_step_pct")
    c, ppy = g("planning.prior_asset_100m"), g("planning.notice_build_ppy")
    if None in (lo, hi, step, c) or not step:
        return
    ins = ["planning.notice_ratio_build_low_pct", "planning.notice_ratio_build_high_pct",
           "planning.notice_build_step_pct", "planning.prior_asset_100m"]
    cost = (lo - hi) / 100 * c / (2 * step / 100)
    spend = g("planning.notice_cost_total_100m")
    if spend and cost >= 0.95 * spend:
        # 공사비 변동을 총지출 전체에 건 민감도표(공사비 ≈ 총지출) — 공사비·연면적으로 역산하면 틀림
        deal.review.append({"path": "planning.notice_ratio_build_low_pct", "kind": "고시 민감도표",
                            "reason": f"민감도표의 공사비 ±{step:g}% 변동이 총지출 {spend:,.0f}억원 전체에 걸린 것으로 보임"
                                      f"(역산 {cost:,.0f}억원 ≈ 총지출) — 공사비 총액·연면적을 역산하지 않음"})
        return
    for path, val, unit, note, extra in (
        ("planning.notice_build_cost_100m", round(cost, 1), "억원",
         f"고시 민감도표 역산: 공사비 ±{step:g}% 때 비례율 {lo:g}% → {hi:g}%({lo - hi:.2f}%p) × 종전자산 {c:,.1f}억원 "
         f"÷ {2 * step:g}% — 고시에 직접 적힌 값 아님, 확인 필요", []),
        ("planning.notice_gfa_total_m2", round(cost * 1e4 / ppy * M2_PER_PY, 1) if ppy else None, "㎡",
         f"고시 민감도표 역산 공사비 {cost:,.1f}억원 ÷ 공사비 평균단가 {ppy:,.0f}만원/3.3㎡ — 공사비 산정 연면적 추정, "
         "고시에 연면적 없음, 확인 필요", ["planning.notice_build_ppy"]),
    ):
        cur = deal.get(path)
        if val is None or (not cur.is_blank and cur.method == "human"):
            continue
        f = Fact.model(val, unit, ins + extra, note=note)
        f.status = "review"
        deal.set(path, f)
