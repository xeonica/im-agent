"""사업수지 엑셀 내보내기.

시트
- Summary     : 핵심 결과(사업이익·이익률·IRR 등)
- Values      : deal 의 모든 값 (path | value | unit | source_id | method | status | note)
                → render.check 가 슬라이드 숫자를 이 시트와 대조한다
- Assumptions : 모델 입력(가정) 목록과 실제 쓴 경로. 빈칸이면 노란색
- Results·Inputs·Calc·Monthly·RefTables : 주택개발 PFV 수식 모델(xlsx_model) — 가정을 바꾸면 IRR까지 엑셀에서 다시 계산
- Cashflow    : 월별 현금흐름(분양·개발 PFV 모델, 주택 제외) / 연도별(실물 모델)
- TIC_M       : 개발 PFV 총투자비 항목별 월별 집행(주택 제외 — 주택은 Monthly 시트가 대신함)
- FS_M·FS_Y   : 개발 PFV 월별 회계 원장과 연도별 현금흐름표·손익계산서·재무상태표(수식, xlsx_fs)
- Tables      : deal 의 표 전부
- Sources     : 출처 장부
- Review      : 빈칸·검토 필요 항목
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from ..facts import Fact

HEAD_FILL = PatternFill("solid", fgColor="6B1A2B")
HEAD_FONT = Font(bold=True, color="FFFFFF")
BLANK_FILL = PatternFill("solid", fgColor="FFF2CC")
REVIEW_FILL = PatternFill("solid", fgColor="FCE4D6")


def _sheet(wb, name, header, widths=None):
    ws = wb.create_sheet(name)
    ws.append(header)
    for c in ws[1]:
        c.fill, c.font = HEAD_FILL, HEAD_FONT
        c.alignment = Alignment(vertical="center")
    ws.freeze_panes = "A2"
    for i, w in enumerate(widths or [], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    return ws


def _cell_value(v):
    if isinstance(v, Fact):
        return v.value
    return v


def export(deal, out_path, model_result: dict | None = None) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)

    # Summary
    ws = _sheet(wb, "Summary", ["항목", "값", "단위", "상태"], [28, 18, 10, 10])
    ws.append(["딜", deal.meta.get("name") or deal.meta.get("deal_id"), None, None])
    ws.append(["섹터", deal.meta.get("sector"), None, None])
    ws.append(["주소", deal.meta.get("address"), None, None])
    for label, path in [("총수입", "revenue.total"), ("총사업비(TDC)", "cost.tdc"),
                        ("사업이익", "returns.profit"), ("이익률", "returns.margin_pct"),
                        ("프로젝트 IRR", "returns.project_irr_pct"), ("자기자본 IRR", "returns.equity_irr_pct"),
                        ("자기자본 배수", "returns.equity_multiple"), ("월 최대 자금 부족", "returns.peak_shortfall"),
                        ("안정화 NOI", "revenue.noi_stabilized"), ("YoC(모델)", "returns.yoc_model_pct")]:
        f = deal.get(path)
        if f.is_blank and not deal.has(path):
            continue
        ws.append([label, f.value, f.unit, f.status])
        if f.is_blank:
            ws.cell(ws.max_row, 2).fill = BLANK_FILL
    ws.append([])
    ws.append(["※ 빈칸은 자료·가정이 없어 계산하지 않은 값입니다(숫자를 지어내지 않음).", None, None, None])

    # Values
    ws = _sheet(wb, "Values", ["path", "value", "unit", "source_id", "method", "status", "as_of", "note"],
                [42, 16, 10, 22, 10, 9, 12, 60])
    for p, f in deal.iter_facts():
        v = f.value
        if isinstance(v, (list, dict)):
            v = str(v)
        ws.append([p, v, f.unit, f.source_id, f.method, f.status, f.as_of, f.note])
        if f.is_blank:
            ws.cell(ws.max_row, 2).fill = BLANK_FILL
        elif f.status == "review":
            ws.cell(ws.max_row, 2).fill = REVIEW_FILL

    # Assumptions
    from ..model import spec_for
    spec = spec_for(deal)
    used = (deal.meta.get("model") or {}).get("inputs_used", {})
    ws = _sheet(wb, "Assumptions", ["입력", "설명", "값", "단위", "쓴 경로", "출처", "상태"],
                [20, 34, 14, 10, 34, 22, 9])
    for name, (paths, unit, desc) in spec.items():
        path = used.get(name)
        f = deal.get(path) if path else None
        if f is None:
            ws.append([name, desc, None, unit, " / ".join(paths), None, "missing"])
            ws.cell(ws.max_row, 3).fill = BLANK_FILL
        else:
            ws.append([name, desc, f.value, f.unit or unit, path, f.source_id, f.status])
            if f.status == "review":
                ws.cell(ws.max_row, 3).fill = REVIEW_FILL

    # Cashflow (분양 모델 결과가 있을 때)
    res = (model_result or {}).get("result") if model_result else None
    if res and "inflow_m" in res:
        ws = _sheet(wb, "Cashflow", ["월", "분양수입", "사업비", "이자", "PF 상환", "프로젝트 CF", "자기자본 CF"],
                    [8, 14, 14, 12, 14, 14, 14])
        for m in range(res["months"]):
            ws.append([m, res["inflow_m"][m], -res["cost_m"][m], -res["interest_m"][m], -res["repay_m"][m],
                       res["project_cf"][m], res["equity_cf"][m]])
        n = res["months"] + 1
        ws.append(["합계"] + [f"=SUM({get_column_letter(c)}2:{get_column_letter(c)}{n})" for c in range(2, 8)])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
        for row in ws.iter_rows(min_row=2, min_col=2):
            for c in row:
                c.number_format = "#,##0.00"

    formula_model = bool(model_result and model_result.get("kind") == "housing" and model_result.get("params") is not None)
    if formula_model:             # 주택개발 PFV: 수식으로 이어진 모델러식 시트
        from .xlsx_model import add_housing_model
        add_housing_model(wb, model_result["params"], res, deal.meta.get("name") or deal.meta.get("deal_id") or "")

    hold_model = bool(model_result and model_result.get("kind") == "lease" and model_result.get("params") is not None)
    if hold_model:                # 실물 임대형: 수식으로 이어진 매입·보유·매각 시트
        from .xlsx_hold import add_hold_model
        rr = model_result.get("rent_roll") or {}
        add_hold_model(wb, model_result["params"], res, deal.meta.get("name") or deal.meta.get("deal_id") or "",
                       leases=model_result.get("leases"), as_of=rr.get("as_of"), grid=model_result.get("grid"))

    if res and "led" in res and not formula_model:      # 개발 PFV 월별 원장(pfv_dev) — 값 붙여넣기
        L = res["led"]
        hdr = ["월", "수입", "운영 NOI", "사업비", "자기자본 투입", "브릿지 인출", "브릿지 상환", "브릿지 이자", "본PF A 인출",
               "본PF B·C·선순위 인출", "본PF·선순위 상환", "대출 이자·수수료", "시공사 분양불", "법인세", "원금 반환", "이익 배분",
               "기말 현금", "사업 FCFF"]
        ws = _sheet(wb, "Cashflow", hdr, [6] + [12] * (len(hdr) - 1))
        for m in range(res["months"]):
            ws.append([m, L["inflow"][m], L["op_income"][m], -(L["cost"][m] - L["own_constr_relief"][m]), L["equity_in"][m],
                       L["bridge_in"][m], -L["bridge_out"][m], -(L["bridge_int"][m] + L["trust"][m]), L["pf_a_in"][m],
                       L["pf_b_in"][m] + L["pf_c_in"][m] + L["senior_in"][m], -(L["pf_out"][m] + L["senior_out"][m]),
                       -(L["int_a"][m] + L["int_b"][m] + L["int_s"][m] + L["int_c"][m] + L["undrawn"][m] + L["pf_fee"][m]), -L["deferred_pay"][m],
                       -L["tax"][m], -L["eq_principal"][m], -L["eq_profit"][m], L["cash_end"][m], res["fcff"][m]])
        n = res["months"] + 1
        ws.append(["합계"] + [f"=SUM({get_column_letter(c)}2:{get_column_letter(c)}{n})" for c in range(2, len(hdr) + 1)])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
        for row in ws.iter_rows(min_row=2, min_col=2):
            for c in row:
                c.number_format = "#,##0.00"
        ws2 = _sheet(wb, "TIC_M", ["항목"] + [str(m) for m in range(res["months"])] + ["합계"], [28] + [9] * (res["months"] + 1))
        for key, arr in res["rows"].items():
            if abs(sum(arr)) < 1e-12:
                continue
            ws2.append([key.replace("|", " · ")] + [round(x, 6) for x in arr] +
                       [f"=SUM(B{ws2.max_row + 1}:{get_column_letter(res['months'] + 1)}{ws2.max_row + 1})"])

    if res and "led" in res and res.get("months"):        # 개발 PFV 재무제표 수식 시트(월별 원장 → 연도별 3종)
        from .xlsx_fs import add_fs_sheets
        add_fs_sheets(wb, res, res.get("start_date"))

    if res and "years" in res and not hold_model:
        ws = _sheet(wb, "Cashflow", ["연차", "총수입", "운영비", "NOI", "CapEx·보수", "이자", "배당가능", "무차입 CF", "자기자본 CF"],
                    [8] + [13] * 8)
        ws.append([0, None, None, None, None, None, None, res["unlevered_cf"][0], res["levered_cf"][0]])
        for i, y in enumerate(res["years"], 1):
            ws.append([i, y["egi"], -y["opex"], y["noi"], -(y["capex"] + y["am_fee"]), -y["interest"], y["equity_cf"],
                       res["unlevered_cf"][i], res["levered_cf"][i]])
        n = len(res["years"]) + 2
        ws.append(["합계"] + [f"=SUM({get_column_letter(c)}2:{get_column_letter(c)}{n})" for c in range(2, 10)])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
        for row in ws.iter_rows(min_row=2, min_col=2):
            for c in row:
                c.number_format = "#,##0.00"

    # Tables
    ws = _sheet(wb, "Tables", ["표", "제목"], [24, 30])
    for name, t in deal.tables.items():
        ws.append([])
        ws.append([name, t.get("title"), f"단위: {t.get('unit') or ''}", f"출처: {t.get('source_id') or ''}"])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
        cols = t.get("columns", [])
        ws.append([""] + [c.get("label", c["key"]) for c in cols])
        for i in range(2, len(cols) + 2):
            ws.cell(ws.max_row, i).font = Font(bold=True)
        for r in t.get("rows", []):
            ws.append([""] + [_cell_value(r.get(c["key"])) for c in cols])
            for j, c in enumerate(cols, 2):
                v = r.get(c["key"])
                if isinstance(v, Fact) and v.is_blank:
                    ws.cell(ws.max_row, j).fill = BLANK_FILL

    # Sources
    ws = _sheet(wb, "Sources", ["id", "제목", "발행", "기준일", "수집일", "방법", "URL", "비고"],
                [24, 40, 18, 12, 20, 9, 50, 50])
    for s in deal.ledger.to_list():
        ws.append([s.get("id"), s.get("title"), s.get("publisher"), s.get("as_of"), s.get("retrieved_at"),
                   s.get("method"), s.get("url"), s.get("note")])

    # Review
    ws = _sheet(wb, "Review", ["구분", "path", "단위", "메모"], [10, 44, 10, 80])
    for p, f in deal.blanks():
        ws.append(["빈칸", p, f.unit, f.note])
    for p, f in deal.needs_review():
        ws.append(["검토", p, f.unit, f.note])
    for item in deal.review:
        ws.append([(item.get("kind") or "메모") if isinstance(item, dict) else "메모", item.get("path") if isinstance(item, dict) else None, None,
                   (item.get("reason") or item.get("note")) if isinstance(item, dict) else str(item)])

    wb.save(str(out_path))
    return out_path
