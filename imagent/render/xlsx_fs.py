"""개발 PFV 재무제표 수식 시트 — FS_M(월별 회계 원장) · FS_Y(연도별 현금흐름·손익·재무상태).

현업 개발 모델의 CF(M) → IS(M) → BS(M) → CF(Y) 흐름을 엑셀 수식으로 잇는다.
FS_M 위쪽 '입력' 줄은 엔진 월별 원장 값(사업비 집행·수입·차입·출자)이고, 아래 줄은 모두 수식이다.
FS_Y 는 FS_M 을 연도(1~12월)로 SUMIF 하거나 연말 달 값을 가져오고, 엔진 값과의 차이를 같이 보여 준다.
금액 억원. 계산 규칙은 model/fin_statements.py 와 같다.
"""
from __future__ import annotations

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter as CL

from ..model import fin_statements as FS

HEAD_FILL = PatternFill("solid", fgColor="6B1A2B")
HEAD_FONT = Font(bold=True, color="FFFFFF")
SEC_FILL = PatternFill("solid", fgColor="EDE7E3")
F_IN = Font(color="1F4E99")          # 입력(엔진 값) — 파란 글자
F_BOLD = Font(bold=True)
NUM = "#,##0.00;[Red]-#,##0.00"
C0 = 3                               # 0월 열(C)


def _head(ws, row, labels, widths):
    for j, (t, w) in enumerate(zip(labels, widths), 1):
        c = ws.cell(row, j, t)
        c.fill, c.font = HEAD_FILL, HEAD_FONT
        c.alignment = Alignment(horizontal="center")
        ws.column_dimensions[CL(j)].width = w


def add_fs_sheets(wb, res: dict, start: str | None = None) -> list[str]:
    T, comp, X = res["months"], res["comp"], res["X"]
    led, rows = res["led"], res["rows"]
    fs = FS.build(res, start)
    pidx, pnames = FS.period_labels(T, start)
    last = CL(C0 + T - 1)

    ws = wb.create_sheet("FS_M")
    ws["A1"] = "월별 회계 원장 — 파란 글자는 엔진 값(입력), 나머지는 수식. 금액 억원"
    ws["A1"].font = Font(bold=True, size=12)
    _head(ws, 2, ["항목", "구분"] + [str(m) for m in range(T)], [34, 8] + [9] * T)
    R: dict[str, int] = {}
    row = [3]

    def put(key, label, vals=None, fn=None, kind="수식", bold=False, fmt=NUM):
        rw = row[0]
        R[key] = rw
        ws.cell(rw, 1, label).font = F_BOLD if bold else Font()
        ws.cell(rw, 2, kind)
        for m in range(T):
            col = CL(C0 + m)
            if vals is not None:
                c = ws.cell(rw, C0 + m, round(vals[m], 9) if isinstance(vals[m], float) else vals[m])
                c.font = F_IN
            else:
                c = ws.cell(rw, C0 + m, "=" + fn(m, col))
            c.number_format = fmt
        row[0] += 1

    def sec(text):
        c = ws.cell(row[0], 1, text)
        c.font, c.fill = F_BOLD, SEC_FILL
        row[0] += 1

    def r(key, col):
        return f"{col}{R[key]}"

    def prev(key, m):
        return "0" if m == 0 else f"{CL(C0 + m - 1)}{R[key]}"

    sec("기간·시점")
    put("per", "회계연도 번호(0 = 첫 해)", vals=list(pidx), kind="입력", fmt="0")
    put("f_cons", "공사 중(준공 월까지) = 1", vals=[1 if m <= comp else 0 for m in range(T)], kind="입력", fmt="0")
    put("f_hold", "보유 중(준공 후 ~ 청산 전) = 1",
        vals=[1 if comp < m < X and res.get("kind") != "housing" else 0 for m in range(T)], kind="입력", fmt="0")
    put("f_pre", "청산 전 = 1", vals=[1 if m < X else 0 for m in range(T)], kind="입력", fmt="0")
    put("f_x", "청산 월 = 1", vals=[1 if m == X else 0 for m in range(T)], kind="입력", fmt="0")

    sec("엔진 월별 원장(입력)")
    land = [sum(a[m] for k, a in rows.items() if FS.treatment(k) == FS.LAND) for m in range(T)]
    bldg = [sum(a[m] for k, a in rows.items() if FS.treatment(k) == FS.BLDG) for m in range(T)]
    exp = [sum(a[m] for k, a in rows.items() if FS.treatment(k) == FS.EXP) for m in range(T)]
    fin = [led["bridge_int"][m] + led["trust"][m] + led["pf_fee"][m] + led["int_a"][m] + led["int_b"][m]
           + led["int_s"][m] + led["int_c"][m] + led["undrawn"][m] for m in range(T)]
    put("land", "토지 자산화 사업비", vals=land, kind="입력")
    put("bldg", "건물 자산화 사업비", vals=bldg, kind="입력")
    put("exp", "비용 처리 사업비(판관비·토지 보유세)", vals=exp, kind="입력")
    put("fin", "금융비용(이자·수수료·신탁)", vals=fin, kind="입력")
    put("inflow", "분양·매각 수입", vals=list(led["inflow"]), kind="입력")
    put("op", "운영손익", vals=list(led["op_income"]), kind="입력")
    put("paid", "사업비 지급(분양불 제외)", vals=[led["cost"][m] - led["own_constr_relief"][m] for m in range(T)], kind="입력")
    put("relief", "시공사 분양불(미지급 발생)", vals=list(led["own_constr_relief"]), kind="입력")
    put("defer", "분양불 지급", vals=list(led["deferred_pay"]), kind="입력")
    put("tax", "법인세", vals=list(led["tax"]), kind="입력")
    put("borrow", "차입", vals=[led["bridge_in"][m] + led["pf_a_in"][m] + led["pf_b_in"][m] + led["pf_c_in"][m]
                              + led["senior_in"][m] for m in range(T)], kind="입력")
    put("repay", "차입 상환", vals=[led["bridge_out"][m] + led["pf_out"][m] + led["senior_out"][m] for m in range(T)],
        kind="입력")
    put("eq_in", "출자", vals=list(led["equity_in"]), kind="입력")
    put("eq_back", "출자 원금 반환", vals=list(led["eq_principal"]), kind="입력")
    put("div", "이익 배분(배당)", vals=list(led["eq_profit"]), kind="입력")
    put("cash_eng", "엔진 기말 현금(대조용)", vals=list(led["cash_end"]), kind="입력")

    sec("손익(수식)")
    put("capfin", "건설자금이자(자산화)", fn=lambda m, c: f"{r('fin', c)}*{r('f_cons', c)}")
    put("expfin", "이자비용(준공 후)", fn=lambda m, c: f"{r('fin', c)}-{r('capfin', c)}")
    dep_base = f"(SUM($C{R['bldg']}:${last}{R['bldg']})+SUM($C{{cf}}:${last}{{cf}}))"
    put("dep", f"감가상각비(정액 {FS.BLDG_LIFE_YEARS}년)",
        fn=lambda m, c: f"{r('f_hold', c)}*" + dep_base.format(cf=R["capfin"]) + f"/({FS.BLDG_LIFE_YEARS}*12)")
    put("cip_cum", "자산 누계(토지 + 건물 + 건설자금이자)",
        fn=lambda m, c: f"{prev('cip_cum', m)}+{r('land', c)}+{r('bldg', c)}+{r('capfin', c)}")
    put("dep_cum", "감가상각누계", fn=lambda m, c: f"{prev('dep_cum', m)}+{r('dep', c)}")
    put("in_cum", "분양·매각 수입 누계", fn=lambda m, c: f"{prev('in_cum', m)}+{r('inflow', c)}")
    put("rev", "매출(청산 때 인식)", fn=lambda m, c: f"{r('f_x', c)}*{r('in_cum', c)}")
    put("cogs", "매출원가(장부가)", fn=lambda m, c: f"{r('f_x', c)}*({r('cip_cum', c)}-{r('dep_cum', c)})")
    put("ni", "당기순이익", bold=True, fn=lambda m, c: (f"{r('rev', c)}-{r('cogs', c)}+{r('op', c)}-{r('dep', c)}"
                                                    f"-{r('exp', c)}-{r('expfin', c)}-{r('tax', c)}"))

    sec("현금흐름(수식)")
    put("ncf", "현금 증감", fn=lambda m, c: (f"{r('inflow', c)}+{r('op', c)}-{r('paid', c)}-{r('defer', c)}-{r('fin', c)}"
                                         f"-{r('tax', c)}+{r('borrow', c)}-{r('repay', c)}+{r('eq_in', c)}"
                                         f"-{r('eq_back', c)}-{r('div', c)}"))
    put("cash", "기말 현금", bold=True, fn=lambda m, c: f"{prev('cash', m)}+{r('ncf', c)}")

    sec("재무상태(수식, 월말)")
    put("cip", "건설중인자산", fn=lambda m, c: f"{r('f_cons', c)}*{r('f_pre', c)}*{r('cip_cum', c)}")
    put("ppe", "유형자산(감가상각 후)",
        fn=lambda m, c: f"(1-{r('f_cons', c)})*{r('f_pre', c)}*({r('cip_cum', c)}-{r('dep_cum', c)})")
    put("assets", "자산 합계", bold=True, fn=lambda m, c: f"{r('cash', c)}+{r('cip', c)}+{r('ppe', c)}")
    put("debt", "차입금", fn=lambda m, c: f"{prev('debt', m)}+{r('borrow', c)}-{r('repay', c)}")
    put("adv", "분양선수금", fn=lambda m, c: f"{r('f_pre', c)}*{r('in_cum', c)}")
    put("payable", "미지급공사비", fn=lambda m, c: f"{prev('payable', m)}+{r('relief', c)}-{r('defer', c)}")
    put("liab", "부채 합계", bold=True, fn=lambda m, c: f"{r('debt', c)}+{r('adv', c)}+{r('payable', c)}")
    put("paidin", "출자금", fn=lambda m, c: f"{prev('paidin', m)}+{r('eq_in', c)}-{r('eq_back', c)}")
    put("re", "이익잉여금", fn=lambda m, c: f"{prev('re', m)}+{r('ni', c)}-{r('div', c)}")
    put("equity", "자본 합계", bold=True, fn=lambda m, c: f"{r('paidin', c)}+{r('re', c)}")

    sec("검산")
    put("chk_bs", "자산 − 부채 − 자본", fn=lambda m, c: f"{r('assets', c)}-{r('liab', c)}-{r('equity', c)}", fmt="0.000000")
    put("chk_cash", "기말 현금 − 엔진 기말 현금", fn=lambda m, c: f"{r('cash', c)}-{r('cash_eng', c)}", fmt="0.000000")
    ws.freeze_panes = "C3"

    # ───────────────────────── FS_Y
    wy = wb.create_sheet("FS_Y")
    wy["A1"] = "연도별 현금흐름표·손익계산서·재무상태표 — FS_M 을 회계연도로 합산(흐름)하거나 연말 달 값(잔액)을 가져온 수식"
    wy["A1"].font = Font(bold=True, size=12)
    P = len(pnames)
    _head(wy, 2, ["항목", "합계·검산"] + pnames, [30, 11] + [11] * P)
    end_col = {}
    for m in range(T):
        end_col[pidx[m]] = CL(C0 + m)
    per_rng = f"FS_M!$C${R['per']}:${last}${R['per']}"
    yrow = [3]

    def ysec(text):
        c = wy.cell(yrow[0], 1, text)
        c.font, c.fill = F_BOLD, SEC_FILL
        yrow[0] += 1

    def yline(label, key, how="sum", sign=1, bold=False, total=True):
        rw = yrow[0]
        wy.cell(rw, 1, label).font = F_BOLD if bold else Font()
        for k in range(P):
            col = 3 + k
            if how == "sum":
                f = f"=SUMIF({per_rng},{k},FS_M!$C${R[key]}:${last}${R[key]})"
            elif how == "end":
                f = f"=FS_M!{end_col[k]}{R[key]}"
            else:                        # 기초 = 앞 해 말
                f = "=0" if k == 0 else f"=FS_M!{end_col[k - 1]}{R[key]}"
            if sign < 0:
                f = "=-(" + f[1:] + ")"
            wy.cell(rw, col, f).number_format = NUM
        if total and how == "sum":
            wy.cell(rw, 2, f"=SUM(C{rw}:{CL(2 + P)}{rw})").number_format = NUM
        yrow[0] += 1
        return rw

    ysec("현금흐름표")
    yline("기초 현금", "cash", how="beg")
    wy_in = yrow[0]
    rw = yrow[0]
    wy.cell(rw, 1, "분양·매각·운영 수입")
    for k in range(P):
        wy.cell(rw, 3 + k, f"=SUMIF({per_rng},{k},FS_M!$C${R['inflow']}:${last}${R['inflow']})"
                           f"+SUMIF({per_rng},{k},FS_M!$C${R['op']}:${last}${R['op']})").number_format = NUM
    wy.cell(rw, 2, f"=SUM(C{rw}:{CL(2 + P)}{rw})").number_format = NUM
    yrow[0] += 1
    rw = yrow[0]
    wy.cell(rw, 1, "사업비 지급")
    for k in range(P):
        wy.cell(rw, 3 + k, f"=-SUMIF({per_rng},{k},FS_M!$C${R['paid']}:${last}${R['paid']})"
                           f"-SUMIF({per_rng},{k},FS_M!$C${R['defer']}:${last}${R['defer']})").number_format = NUM
    wy.cell(rw, 2, f"=SUM(C{rw}:{CL(2 + P)}{rw})").number_format = NUM
    yrow[0] += 1
    yline("금융비용", "fin", sign=-1)
    yline("법인세", "tax", sign=-1)
    yline("차입", "borrow")
    yline("차입 상환", "repay", sign=-1)
    yline("출자", "eq_in")
    rw = yrow[0]
    wy.cell(rw, 1, "배당·원금 반환")
    for k in range(P):
        wy.cell(rw, 3 + k, f"=-SUMIF({per_rng},{k},FS_M!$C${R['eq_back']}:${last}${R['eq_back']})"
                           f"-SUMIF({per_rng},{k},FS_M!$C${R['div']}:${last}${R['div']})").number_format = NUM
    wy.cell(rw, 2, f"=SUM(C{rw}:{CL(2 + P)}{rw})").number_format = NUM
    yrow[0] += 1
    cash_end_row = yline("기말 현금", "cash", how="end", bold=True)
    chk_cf = yrow[0]
    wy.cell(chk_cf, 1, "검산: 기초 + 증감 − 기말")
    for k in range(P):
        col = CL(3 + k)
        wy.cell(chk_cf, 3 + k, f"=SUM({col}{wy_in - 1}:{col}{cash_end_row - 1})-{col}{cash_end_row}").number_format = "0.000000"
    yrow[0] += 1

    ysec("손익계산서")
    yline("매출(분양·매각)", "rev")
    yline("매출원가(자산 장부가)", "cogs", sign=-1)
    yline("운영손익", "op")
    yline("감가상각비(보유 중)", "dep", sign=-1)
    yline("판매비·관리비·보유세", "exp", sign=-1)
    yline("이자비용(준공 후)", "expfin", sign=-1)
    yline("법인세", "tax", sign=-1)
    ni_row = yline("당기순이익", "ni", bold=True)
    rw = yrow[0]
    wy.cell(rw, 1, "엔진 당기순이익 합계")
    wy.cell(rw, 2, round(fs["net_income"], 9)).font = F_IN
    yrow[0] += 1
    rw = yrow[0]
    wy.cell(rw, 1, "검산: 수식 − 엔진")
    wy.cell(rw, 2, f"=B{ni_row}-B{rw - 1}").number_format = "0.000000"
    yrow[0] += 1

    ysec("재무상태표(연말)")
    for label, key in (("현금", "cash"), ("건설중인자산", "cip"), ("유형자산(감가상각 후)", "ppe"), ("자산 합계", "assets"),
                       ("차입금", "debt"), ("분양선수금", "adv"), ("미지급공사비", "payable"), ("부채 합계", "liab"),
                       ("출자금", "paidin"), ("이익잉여금", "re"), ("자본 합계", "equity")):
        yline(label, key, how="end", bold=key in ("assets", "liab", "equity"))
    yline("검산: 자산 − 부채 − 자본", "chk_bs", how="end")
    wy.freeze_panes = "C3"
    return ["FS_M", "FS_Y"]
