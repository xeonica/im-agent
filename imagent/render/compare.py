"""여러 주소 딜 비교 장 — 이미 만든 딜(deal.json) 여럿을 한 표·차트로 나란히 본다.

값은 각 딜의 모델·수집 값을 그대로 옮기고(출처 장부도 같이 옮김), 새로 계산하는 값은
'연면적 평당 총사업비'(개발) 하나뿐이다(모델 계산값, 입력 경로 기록). 없는 값은 빈칸.
"""
from __future__ import annotations

import copy
import datetime as dt
from pathlib import Path

from ..deal import Deal
from ..facts import Fact, Source

PY_PER_M2 = 0.3025

# (열 key, 머리글, 개발 경로, 실물 경로, fmt)
COLUMNS = [
    ("size", "투자 규모(억원)", "cost.tdc", "cost.purchase_price", ",.0f"),
    ("ppy", "평당가(만원/평)", None, "cost.price_ppy", ",.0f"),
    ("cap_in", "매입 Cap(%)", None, "returns.going_in_cap_pct", ".2f"),
    ("cap_exit", "매각 Cap(%)", "model_inputs.exit_cap_pct", "model_inputs.exit_cap_pct", ".2f"),
    ("irr_eq", "자기자본 IRR(%)", "returns.equity_irr_pct", "returns.levered_irr_pct", ".2f"),
    ("irr_proj", "프로젝트·무차입 IRR(%)", "returns.project_irr_pct", "returns.unlevered_irr_pct", ".2f"),
    ("mult", "배수(배)", "returns.equity_multiple", "returns.equity_multiple", ".2f"),
    ("margin", "매출 대비 이익률(%)", "returns.margin_pct", None, ".2f"),
]


def _is_dev(d: Deal) -> bool:
    return d.has("cost.tdc") and not d.get("cost.tdc").is_blank or str(d.val("deal.track") or "").startswith("개발")


def _copy(src: Deal, dst: Deal, path: str | None) -> Fact:
    if not path or not src.has(path):
        return Fact.blank()
    f = copy.deepcopy(src.get(path))
    if f.source_id and f.source_id not in dst.ledger:
        s = src.ledger.get(f.source_id)
        dst.add_source(copy.deepcopy(s) if s else Source(id=f.source_id, title=f.source_id))
    return f


def compare(deals: list[Deal], name: str | None = None) -> Deal:
    if len(deals) < 2:
        raise ValueError("비교하려면 딜이 2개 이상 필요합니다")
    out = Deal({"meta": {"deal_id": "compare", "name": name or f"딜 비교 {len(deals)}건"}})
    out.add_source(Source(id="USER_INPUT", title="사용자 입력(비교할 딜 목록)", method="human"))
    out.set("deal.name", Fact(value=out.meta["name"], source_id="USER_INPUT", method="human"))
    out.set("deal.track", Fact(value="딜 비교", source_id="USER_INPUT", method="human"))
    out.set("deal.sector", Fact(value=" · ".join(dict.fromkeys(str(d.val("deal.sector") or "") for d in deals)),
                                source_id="USER_INPUT", method="human"))
    out.set("deal.date", Fact(value=dt.date.today().strftime("%Y. %m."), source_id="USER_INPUT", method="human"))
    rows, best = [], None
    for i, d in enumerate(deals):
        dev = _is_dev(d)
        nm = str(d.val("deal.name") or d.meta.get("name") or f"딜 {i + 1}")
        r = {"name": nm, "kind": "개발" if dev else "실물",
             "addr": str(d.val("site.address_input") or d.meta.get("address") or "")}
        for key, _, p_dev, p_op, _ in COLUMNS:
            r[key] = _copy(d, out, p_dev if dev else p_op)
        if dev:                                    # 개발: 총사업비 ÷ 전체 연면적(평)
            tdc, gfa = d.val("cost.tdc"), d.val("building.gfa_total_m2")
            v = round(tdc * 10000 / (gfa * PY_PER_M2), 1) if tdc and gfa else None
            r["ppy"] = Fact.model(v, "만원/평", ["cost.tdc", "building.gfa_total_m2"], "총사업비 ÷ 전체 연면적(평)")
        irr = r["irr_eq"].value
        if isinstance(irr, (int, float)) and (best is None or irr > best[1]):
            best = (nm, irr, i)
        rows.append(r)
    cols = [{"key": "name", "label": "딜", "w": 1.6}, {"key": "kind", "label": "트랙", "w": 0.6}]
    cols += [{"key": k, "label": lab, "fmt": fmt} for k, lab, _, _, fmt in COLUMNS]
    out.set_table("deal_compare", "딜별 핵심 지표", cols, rows,
                  note="개발 평당가 = 총사업비 ÷ 전체 연면적, 실물 평당가 = 매입가 ÷ 임대면적(각 딜 모델 기준)")
    out.set_table("deal_addr", "비교한 딜", [{"key": "name", "label": "딜", "w": 1}, {"key": "addr", "label": "주소", "w": 2}],
                  [{"name": r["name"], "addr": r["addr"]} for r in rows])
    out.set("compare.count", Fact(value=len(deals), unit="건", source_id="USER_INPUT", method="human"))
    if best:
        out.set("compare.best_name", Fact(value=best[0], source_id="USER_INPUT", method="human"))
        out.set("compare.best_irr_pct", copy.deepcopy(rows[best[2]]["irr_eq"]))
    else:
        out.set("compare.best_name", Fact.blank())
        out.set("compare.best_irr_pct", Fact.blank("%"))
    return out


def outline() -> dict:
    return {"chapters": ["딜 비교"], "slides": [
        {"id": "cover", "type": "cover", "asset_type": "{deal.track} · {deal.sector}", "title": "{deal.name}",
         "subtitle": "여러 주소 딜 비교", "date": "{deal.date}"},
        {"id": "compare", "chapter": "딜 비교", "type": "content", "title": "딜별 핵심 지표 비교", "short": "딜 비교",
         "headline": "{compare.count}개 딜 중 자기자본 IRR 최고는 {compare.best_name}({compare.best_irr_pct}%)",
         "footnote": "값은 각 딜의 모델·수집 결과(출처는 각 딜의 출처 장부). 개발 평당가 = 총사업비 ÷ 전체 연면적, "
                     "실물 평당가 = 매입가 ÷ 임대면적. 빈칸은 해당 트랙에 없는 지표",
         "heights": [1.6, 1.4],
         "rows": [[{"kind": "table", "name": "deal_compare"}],
                  [{"kind": "chart", "panel": "자기자본 IRR(%)", "kind_": "bar", "table": "deal_compare", "x": "name",
                    "series": ["irr_eq"], "number_format": "0.00"},
                   {"kind": "table", "name": "deal_addr"}]]},
        {"id": "sources", "type": "sources", "chapter": "Appendix", "title": "출처 장부", "short": "출처"},
    ]}


def build(folders: list[Path | str], out_path: Path | str, theme: str | None = None, name: str | None = None,
          lang: str | None = None) -> dict:
    from .check import check
    from .pptx_builder import build_pptx
    from ..slide_types import validate_outline
    deals = [Deal.load(Path(f) / "deal.json" if Path(f).is_dir() else f) for f in folders]
    cd = compare(deals, name)
    o = outline()
    validate_outline(o)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    build_pptx(cd, o, out_path, theme=theme, lang=lang)
    rep = check(out_path, deal=cd)
    return {"pptx": out_path, "check": rep, "deal": cd}
