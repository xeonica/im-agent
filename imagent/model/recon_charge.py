"""재건축초과이익 부담금(재건축부담금) 계산 — 「재건축초과이익 환수에 관한 법률」(2024.3.27 시행 개정) 부과율.

재건축초과이익 = 종료시점 주택가액 − (개시시점 주택가액 + 정상주택가격상승분 + 개발비용)
조합원 1인당 평균이익에 구간 부과율(8천만원 이하 면제, 5천만원 구간마다 10~50%)을 적용한다.
재개발·도시정비형 재개발·지구단위계획 개발은 대상이 아니다. 1세대1주택 장기보유 감면·납부 유예는 반영하지 않는다.
부담금은 조합(조합원)이 내는 돈이라 PFV 사업수지에는 넣지 않고 별도 표로만 보여 준다.
금액 단위: 억원(내부 계산은 만원).
"""
from __future__ import annotations

from ..facts import Fact, Source

LAW = Source(id="LAW_RECON_CHARGE", title="재건축초과이익 환수에 관한 법률 — 부과율(1인당 평균이익 구간)",
             publisher="법제처 찾기쉬운 생활법령정보(국토교통부 소관)",
             url="https://www.easylaw.go.kr/CSA/template/hwp/csm/1170/6-1-2-8/parsed/content.view.html",
             as_of="2024-03-27", retrieved_at="2026-12-26", method="document",
             note="면제 8천만원, 5천만원 구간마다 10·20·30·40·50%")
EXEMPT = 8000                                  # 만원
BANDS = [(8000, 13000, 0.10), (13000, 18000, 0.20), (18000, 23000, 0.30), (23000, 28000, 0.40), (28000, None, 0.50)]
INPUTS = {
    "recon_end_value": "종료시점 주택가액 합계(준공 시 조합원분 공시가 + 일반분양가 총액)",
    "recon_start_value": "개시시점 주택가액 합계(추진위 승인일 공시가)",
    "recon_normal_rise": "정상주택가격상승분(정기예금 이자율·주택가격 상승률 중 높은 쪽)",
    "recon_dev_cost": "개발비용(공사비·설계감리비·조합운영비·기부채납 등)",
    "recon_members": "조합원 수",
}
UNITS = {"recon_members": "명"}


def per_member_charge(gain_per_member_manwon: float) -> float:
    """1인당 평균이익(만원) → 1인당 부담금(만원)."""
    g = gain_per_member_manwon
    if g <= EXEMPT:
        return 0.0
    out = 0.0
    for lo, hi, r in BANDS:
        if g <= lo:
            break
        out += ((min(g, hi) if hi else g) - lo) * r
    return out


def is_reconstruction(deal) -> bool | None:
    kind = str(deal.val("assumptions.project_kind") or "")
    if kind:
        return "재건축" in kind
    zone = str(deal.val("site.zone_name") or "")
    if "재건축" in zone:
        return True
    if any(w in zone for w in ("재개발", "도시정비", "재정비촉진", "도시환경")):
        return False
    return None


def apply(deal):
    """재건축이면 입력(가정)으로 부담금을 계산해 표 recon_charge 로 남긴다. 아니면 아무것도 하지 않는다."""
    if not is_reconstruction(deal):
        return None
    deal.add_source(LAW)
    vals = {k: deal.val(f"assumptions.{k}") for k in INPUTS}
    miss = [k for k, v in vals.items() if v in (None, "")]
    rows = [{"item": desc, "value": deal.get(f"assumptions.{k}") if vals[k] not in (None, "")
             else Fact.blank(UNITS.get(k, "억원"), "조합 자료(관리처분·추정 부담금 통지) 필요")} for k, desc in INPUTS.items()]
    total = per = None
    if not miss and vals["recon_members"]:
        n = float(vals["recon_members"])
        gain = vals["recon_end_value"] - (vals["recon_start_value"] + vals["recon_normal_rise"] + vals["recon_dev_cost"])
        per_gain = gain / n * 1e4                                   # 억원 → 만원
        per = per_member_charge(max(per_gain, 0.0))
        total = per * n / 1e4
        ins = [f"assumptions.{k}" for k in INPUTS]
        deal.set("recon.gain", Fact.model(round(gain, 2), "억원", ins, "재건축초과이익(종료 − 개시 − 정상상승 − 개발비용)"))
        deal.set("recon.gain_per_member", Fact.model(round(per_gain, 0), "만원", ins, "조합원 1인당 평균이익"))
        deal.set("recon.charge_per_member", Fact.model(round(per, 0), "만원", ins,
                                                       "구간 부과율 적용(장기보유 감면 미반영)"))
        deal.set("recon.charge_total", Fact.model(round(total, 2), "억원", ins, "1인당 부담금 × 조합원 수"))
        rows += [{"item": "재건축초과이익", "value": deal.get("recon.gain")},
                 {"item": "조합원 1인당 평균이익", "value": deal.get("recon.gain_per_member")},
                 {"item": "1인당 부담금(감면 전)", "value": deal.get("recon.charge_per_member")},
                 {"item": "부담금 합계", "value": deal.get("recon.charge_total")}]
    else:
        deal.review.append({"path": "tables.recon_charge", "kind": "검토",
                            "reason": "재건축 사업: 재건축부담금 입력 빈칸(" + ", ".join(miss) + ") — 조합 추정 부담금 통지서로 채우면 계산"})
    deal.set_table("recon_charge", "재건축초과이익 부담금(조합원 부담, 사업수지 밖)", [
        {"key": "item", "label": "항목", "w": 3}, {"key": "value", "label": "값", "fmt": ",.2f"}], rows,
        source_id=LAW.id, note="부과율: 1인당 평균이익 8천만원 이하 면제, 5천만원 구간마다 10~50%. 1세대1주택 장기보유 감면 미반영")
    return total
