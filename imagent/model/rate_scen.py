"""금리 시나리오 표 — ECOS 기준금리·국고채 3년(수집값)과 이 딜의 대출금리를 같은 폭(%p)으로 움직였을 때의 이자 부담.

- 시장금리 변동이 대출금리에 1:1 로 옮겨 간다고 가정(기본값 — 확인 필요). 스프레드는 고정.
- 연 환산 이자 = 대출(본PF) 전액 × 금리. 개발은 공사 기간 중 인출 일정에 따라 실제 이자는 더 적을 수 있음.
- 자기자본 IRR 은 모델이 이미 다시 계산한 시나리오만 옮긴다(실물: 금리·공실 격자의 공실 0 열, 개발: '금리 +1%p' 민감도).
  모델이 계산하지 않은 칸은 빈칸.
"""
from __future__ import annotations

from ..facts import Fact

STEPS = [-1.0, -0.5, 0.0, 0.5, 1.0]


def _num(f):
    return f.value if isinstance(f, Fact) and not f.is_blank and isinstance(f.value, (int, float)) else None


def _irr_by_step(deal, kind):
    """{변화(%p): (값, 경로)}."""
    out = {}
    if kind == "operating":
        g = deal.table("sensitivity_grid") or {}
        for i, r in enumerate(g.get("rows") or []):
            lab = str(r.get("rate") or "")
            try:
                step = float(lab.replace("%p", ""))
            except ValueError:
                continue
            v = _num(r.get("v0"))
            if v is not None:
                out[step] = (v, f"tables.sensitivity_grid[{i}].v0")
        return out
    s = deal.table("sensitivity") or {}
    for i, r in enumerate(s.get("rows") or []):
        v = _num(r.get("eq_irr"))
        if v is None:
            continue
        if r.get("case") == "기본안":
            out[0.0] = (v, f"tables.sensitivity[{i}].eq_irr")
        elif r.get("case") == "금리 +1%p":
            out[1.0] = (v, f"tables.sensitivity[{i}].eq_irr")
    return out


def _chg12m(deal, key):
    rows = (deal.table("rates") or {}).get("rows") or []
    vals = [(i, _num(r.get(key))) for i, r in enumerate(rows)]
    vals = [(i, v) for i, v in vals if v is not None]
    if len(vals) < 2:
        return None
    (i0, a), (i1, b) = vals[0], vals[-1]
    return Fact.model(round(b - a, 2), "%p", [f"tables.rates[{i0}].{key}", f"tables.rates[{i1}].{key}"],
                      f"{rows[i0].get('month')} → {rows[i1].get('month')}")


def build(deal, kind):
    if kind == "development":
        debt_p, rate_p = "finance.pf_total", "model_inputs.pf_rate_pct"
    else:
        debt_p, rate_p = "finance.loan", "model_inputs.loan_rate_pct"
    debt, rate = deal.val(debt_p), deal.val(rate_p)
    if rate is None:
        return None
    ktb, base = deal.val("market.rate_ktb3y_pct"), deal.val("market.rate_base_pct")
    noi = deal.val("revenue.noi_y1") if kind == "operating" else None
    irr = _irr_by_step(deal, kind)
    for key, path in (("ktb3y", "market.rate_ktb3y_chg12m_pp"), ("base", "market.rate_base_chg12m_pp")):
        f = _chg12m(deal, key)
        deal.set(path, f if f is not None else Fact.blank(unit="%p", note="ECOS 월별 금리 2개월 이상 필요"))

    base_int = debt * rate / 100 if debt else None
    rows = []
    for st in STEPS:
        r = rate + st
        interest = debt * r / 100 if debt else None
        row = {"case": "기본" if st == 0 else f"{st:+.1f}%p",
               "base": Fact.model(round(base + st, 2), "%", ["market.rate_base_pct"]) if base is not None
               else Fact.blank("%", "ECOS 미수집"),
               "ktb3y": Fact.model(round(ktb + st, 2), "%", ["market.rate_ktb3y_pct"]) if ktb is not None
               else Fact.blank("%", "ECOS 미수집"),
               "rate": Fact.model(round(r, 2), "%", [rate_p]),
               "interest": Fact.model(round(interest, 2), "억원", [debt_p, rate_p]) if interest is not None
               else Fact.blank("억원", "대출금 빈칸"),
               "delta": Fact.model(round(interest - base_int, 2), "억원", [debt_p, rate_p]) if interest is not None
               else Fact.blank("억원", "대출금 빈칸")}
        if kind == "operating":
            row["icr"] = (Fact.model(round(noi / interest, 2), "배", ["revenue.noi_y1", debt_p, rate_p])
                          if noi is not None and interest else Fact.blank("배", "NOI 또는 이자 빈칸"))
        v = irr.get(st)
        row["irr"] = (Fact.model(v[0], "%", [v[1]]) if v else Fact.blank("%", "모델 재계산 시나리오 없음"))
        rows.append(row)
    up = rows[-1]["delta"]
    deal.set("finance.rate_up1_interest_delta", up if not up.is_blank else Fact.blank("억원", "대출금 빈칸"))
    cols = [{"key": "case", "label": "금리 변화", "w": 0.9},
            {"key": "base", "label": "기준금리(%)", "fmt": ".2f"}, {"key": "ktb3y", "label": "국고채 3년(%)", "fmt": ".2f"},
            {"key": "rate", "label": "대출금리(%)", "fmt": ".2f"},
            {"key": "interest", "label": "연 환산 이자(억원)", "fmt": ",.2f"},
            {"key": "delta", "label": "기본 대비 증감(억원)", "fmt": "+,.2f"}]
    if kind == "operating":
        cols.append({"key": "icr", "label": "이자보상배율(배)", "fmt": ".2f"})
    cols.append({"key": "irr", "label": "자기자본 IRR(%)", "fmt": ".2f"})
    deal.set_table("rate_scenarios", "금리 시나리오(시장금리 변동 1:1 반영)", cols, rows, unit="%, 억원",
                   note="스프레드 고정 가정 — 확인 필요")
    return rows
