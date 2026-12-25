"""토네이도 민감도 — 변수 하나씩 같은 폭으로 내리고 올렸을 때 핵심 지표가 얼마나 움직이는지, 폭이 큰 순으로.

변수와 폭은 각 모델의 민감도 시나리오(1차원 표)에서 그대로 가져온다: 같은 변수 묶음 중 폭이 가장 큰
시나리오를 고르고, 반대 방향 같은 폭을 짝으로 만든다(배수 m ↔ 2−m, 가산 +x ↔ −x). 새 가정값은 없다.
비율 변수(분양률·임대율)는 100%를 넘지 않게 자른다.
"""
from __future__ import annotations

from ..facts import Fact

CAPPED = {"sale_rate_pct", "occupancy_pct", "stabilized_occupancy_pct", "occ_pct"}


def drivers_from_cases(cases):
    """[(이름, 변경)] → [(변수 이름, 하방 변경, 상방 변경, 하방 표시, 상방 표시)]. 같은 키 묶음은 폭 큰 하나만."""
    best = {}
    for label, chg in cases:
        if not chg:
            continue
        keys = tuple(sorted(chg))
        v = chg[keys[0]]
        mag = abs(v[1]) if isinstance(v, tuple) else abs(v - 1)
        if mag == 0:
            continue
        if keys not in best or mag > best[keys][0]:
            best[keys] = (mag, label, chg)
    out = []
    for keys, (mag, label, chg) in best.items():
        mirror = {k: (("+", -v[1]) if isinstance(v, tuple) else 2 - v) for k, v in chg.items()}
        name = label.rsplit(" ", 1)[0] if " " in label else label
        mlabel = _mirror_label(label)
        # 하방 = 원래 시나리오가 나빠지는 쪽인지 모르므로 '변경 전 방향' 기준으로 −쪽을 하방으로 둔다
        v = chg[keys[0]]
        neg = (v[1] < 0) if isinstance(v, tuple) else (v < 1)
        lo, hi, lol, hil = (chg, mirror, label, mlabel) if neg else (mirror, chg, mlabel, label)
        out.append((name, lo, hi, lol, hil))
    return out


def _mirror_label(label: str) -> str:
    for a, b in (("+", "−"), ("-", "+"), ("−", "+")):
        i = label.find(a)
        if i > 0:
            return label[:i] + b + label[i + 1:]
    return label + "(반대)"


def _cap(p):
    for k in CAPPED:
        if isinstance(p.get(k), (int, float)) and p[k] > 100:
            p[k] = 100.0
    return p


def build(deal, run, cases, metric_label: str, unit: str, src: str, nd: int = 2):
    """run(변경 dict) → 지표 값. 표 tornado(변수·하방·상방·폭) + 가장 민감한 변수 사실값."""
    base = run({})
    rows = []
    if base is not None:
        for name, lo, hi, lol, hil in drivers_from_cases(cases):
            a, b = run(lo), run(hi)
            if a is None or b is None:
                continue
            rows.append({"driver": name, "range": f"{lol.rsplit(' ', 1)[-1]} / {hil.rsplit(' ', 1)[-1]}", "low": a - base, "high": b - base,
                         "swing": abs(b - a)})
    rows.sort(key=lambda r: -r["swing"])
    mf = lambda v: Fact.model(None if v is None else round(v, nd), unit, [src])  # noqa: E731
    deal.set_table("tornado", f"토네이도 민감도({metric_label} 변화)", [
        {"key": "driver", "label": "변수"}, {"key": "range", "label": "폭(낮출 때 / 높일 때)", "w": 2},
        {"key": "low", "label": "낮출 때", "fmt": ",.2f"}, {"key": "high", "label": "높일 때", "fmt": ",.2f"},
        {"key": "swing", "label": "변동 폭", "fmt": ",.2f"}],
        [{"driver": r["driver"], "range": r["range"], "low": mf(r["low"]), "high": mf(r["high"]),
          "swing": mf(r["swing"])} for r in rows], unit=unit,
        note=f"기본안 {metric_label} {base:,.{nd}f}{unit.replace('%p', '%')} 기준. 민감도 시나리오의 폭을 위아래로 같게 적용" if base is not None else None)
    if rows:
        deal.set("sens.tornado_top", Fact.model(rows[0]["driver"], None, ["tables.tornado"], "변동 폭이 가장 큰 변수"))
        deal.set("sens.tornado_top_swing", mf(rows[0]["swing"]))
        deal.set("sens.tornado_metric", Fact.model(metric_label, None, ["tables.tornado"]))
        deal.set("sens.tornado_unit", Fact.model(unit, None, ["tables.tornado"]))
    return rows
