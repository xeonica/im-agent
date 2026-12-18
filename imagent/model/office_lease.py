"""임대형(오피스·복합) 모델 — 안정화 NOI 기준 YoC·가치 산정.

VELORA 같은 장기보유 임대형 딜의 핵심 지표(YoC, 직접환원가치)를 계산한다.
월별 원장·배당 워터폴은 2차 확장 대상이며, 원본 모델 값이 있으면 그 값과 대조만 한다.
"""
from __future__ import annotations

from ..facts import Fact
from .inputs import Inputs, OFFICE_LEASE

SPEC = OFFICE_LEASE


def run(deal) -> dict:
    ins = Inputs(deal)
    tdc = ins.get("tdc", *OFFICE_LEASE["tdc"][0])
    noi = ins.get("noi_stabilized", *OFFICE_LEASE["noi_stabilized"][0])
    cap = ins.get("exit_cap_pct", *OFFICE_LEASE["exit_cap_pct"][0], required=False)
    yoc = None if None in (tdc, noi) or not tdc else round(noi / tdc * 100, 2)
    deal.set("returns.yoc_model_pct", Fact.model(yoc, "%", ins.paths("tdc", "noi_stabilized"),
                                                 None if yoc is not None else "총사업비·NOI 필요"))
    val = None if None in (noi, cap) or not cap else round(noi / (cap / 100), 2)
    deal.set("returns.direct_cap_value", Fact.model(val, "억원", ins.paths("noi_stabilized", "exit_cap_pct"),
                                                    None if val is not None else "Exit Cap 가정 필요"))
    chk = []
    doc_yoc = deal.get("returns.yoc_pct")
    if yoc is not None and not doc_yoc.is_blank:
        diff = round(yoc - float(doc_yoc.value), 6)
        chk.append({"item": "YoC 재계산 = 원본 모델", "value": Fact.model(diff, "%p", ["returns.yoc_model_pct", "returns.yoc_pct"]),
                    "verdict": "PASS" if abs(diff) < 0.005 else "FAIL", "basis": "NOI ÷ 총사업비, 반올림 0.01%p"})
    tb = deal.table("cost_breakdown")
    if tb and tdc is not None:
        vals = [r["amount"].value for r in tb["rows"] if r.get("item") != "합계" and isinstance(r.get("amount"), Fact)
                and r["amount"].value is not None]
        if vals:
            diff = round(sum(vals) - tdc, 6)
            chk.append({"item": "사업비 항목 합계 = 총사업비", "value": Fact.model(diff, "억원", ["tables.cost_breakdown", "cost.tdc"]),
                        "verdict": "PASS" if abs(diff) < 0.015 else "FAIL", "basis": "표 항목 합산(반올림 허용 0.01억)"})
    deal.set_table("model_checks", "모델 검산", [
        {"key": "item", "label": "항목"}, {"key": "value", "label": "검산값"},
        {"key": "verdict", "label": "판정"}, {"key": "basis", "label": "근거"}], chk)
    deal.meta["model"] = {"name": "office_lease", "missing_inputs": ins.missing, "inputs_used": ins.used}
    return {"yoc": yoc, "missing": ins.missing, "checks": chk}
