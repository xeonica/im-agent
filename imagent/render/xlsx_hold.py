"""모델러식 엑셀 — 실물 임대형(operating_hold: 오피스·물류·리테일) 매입·보유·매각을 셀 수식으로 다시 짠다.

시트: Results(요약·판정) · Inputs(가정) · RentRoll(임차인별, 렌트롤이 있을 때) · CashFlow(연도별 원장)
· A&R(보유기간 3~10년별 수익률) · Sensitivity(금리·공실 격자, 엔진 계산값).
- 파란 글씨 = 입력, 검정 = 수식. 입력 셀에는 이름을 붙였다(이름 관리자).
- 연도 열은 매각 다음 해까지(최소 11년) 만들어 둬서 보유기간을 3~10년 사이에서 바꿔도 따라간다.
- '엔진 값' 열은 파이썬 엔진(operating_hold.compute)이 이 파일을 만든 시점의 값이다.
- Sensitivity 와 '목표 IRR 최대 매입가'는 반복 계산이라 엔진 값만 넣었다(가정을 바꾸면 프로그램으로 다시 생성).
"""
from __future__ import annotations

import datetime as dt

from openpyxl.styles import Font
from openpyxl.utils import get_column_letter as CL

from ..model import operating_hold as O
from ..model.rent_roll import ym
from .xlsx_model import DARK, GOLD, F_BOLD, F_IN, F_NOTE, INFILL, NUM, PCT, Book, PYROUND, _head, _section

C0 = 3          # CashFlow: 0년차(매입) 열(C), 1년차는 D
AR_CF = 8       # A&R: 현금흐름 블록 시작 열(H)

INPUTS = [
    ("매입", [("purchase_price", True), ("acq_cost_pct", True)]),
    ("면적·임대", [("nla_py", True), ("rent_ppy", True), ("mgmt_ppy", True), ("deposit_ppy", True),
                ("occupancy_pct", True), ("rent_free_months", True), ("other_income", False)]),
    ("비용", [("opex_ppy", True), ("holding_tax", False), ("insurance", False), ("capex_pct", True), ("am_fee_pct", False)]),
    ("성장률", [("rent_growth_pct", True), ("rent_step_years", False), ("opex_growth_pct", True)]),
    ("보유·매각", [("hold_years", True), ("exit_cap_pct", True), ("exit_cost_pct", True)]),
    ("대출", [("ltv_pct", True), ("loan_rate_pct", True), ("loan_fee_pct", True), ("amort_years", False),
            ("io_years", False)]),
    ("부가세·보수", [("bldg_ratio_pct", False), ("acq_fee_pct", False), ("setup_fee", False), ("trustee_fee_pct", False),
                ("admin_fee_pct", False), ("sales_fee_pct", False)]),
    ("재임대 비용", [("ti_ppy", False), ("lc_months", False), ("downtime_months", False), ("renewal_pct", False),
                ("lease_term_years", False), ("wale_yr", False)]),
    ("목표", [("target_irr_pct", False)]),
]
# 수식으로 옮기지 않은 입력 — 값이 있으면 Results 맨 위에 경고를 띄운다(엑셀 수식과 PPT 값이 달라지므로)
ENGINE_ONLY = ("refi_year", "refi_ltv_pct", "mezz_ltv_pct", "rate_change_pct", "dscr_covenant", "ltv_covenant_pct",
               "prepay_fee_pct", "dsra_months", "deposit_reserve_pct", "sales_ppy", "pct_rent_pct")


# 복합건물: 엔진에 넣는 건물 전체 값 = 용도별 값의 가중평균(mixed_hold.mix 와 같은 식)
SEG_DERIVED = {
    "nla_py": "SUM(seg_area)",
    "occupancy_pct": "SUMPRODUCT(seg_area,seg_occ)/SUM(seg_area)",
    "rent_ppy": "SUMPRODUCT(seg_area,seg_occ,seg_rent)/SUMPRODUCT(seg_area,seg_occ)",
    "mgmt_ppy": "SUMPRODUCT(seg_area,seg_occ,seg_mgmt)/SUMPRODUCT(seg_area,seg_occ)",
    "deposit_ppy": "SUMPRODUCT(seg_area,seg_occ,seg_dep)/SUMPRODUCT(seg_area,seg_occ)",
    "opex_ppy": "SUMPRODUCT(seg_area,seg_opex)/SUM(seg_area)",
    "exit_cap_pct": "cap_base+N(cap_adj)",
    "rent_free_months": "IF(SUMPRODUCT(seg_area,seg_occ,seg_rent)>0,12-12*SUMPRODUCT(seg_area,seg_occ,seg_rent,1-seg_rf/12)"
                        "/SUMPRODUCT(seg_area,seg_occ,seg_rent),0)",
}
SEG_COLS = [("area_py", "임대면적(평)", "seg_area"), ("rent_ppy", "임대료(원/평/월)", "seg_rent"),
            ("mgmt_ppy", "관리비(원/평/월)", "seg_mgmt"), ("deposit_ppy", "보증금(원/평)", "seg_dep"),
            ("occupancy_pct", "임대율(%)", "seg_occ"), ("opex_ppy", "운영비(원/평/월)", "seg_opex"),
            ("exit_cap_pct", "Cap(%)", "seg_cap"), ("rent_free_months", "렌트프리(개월/년)", "seg_rf")]
NREQ = 7        # 필수 입력 열 수(B..H). 렌트프리(I)는 비우면 0


def _cap_engine(E, n):
    ya = (E or {}).get("years_all") or []
    return ya[n].get("cap_pct") if len(ya) > n else None


def _segments_sheet(wb, bk, segs: list[dict], p: dict) -> None:
    """용도별 입력과 용도별 NOI ÷ Cap. 이름: seg_area… seg_cap(입력), seg_val(가치), mix_sa·mix_sb·mix_va·mix_vb, cap_base."""
    ws = wb.create_sheet("Segments", 2)
    ws.sheet_properties.tabColor = GOLD
    ws["A1"] = "용도별 가정·가치 — 복합건물(층별 용도로 면적을 나눔)"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = ("파란 글씨가 입력. 가치 = 1년차 용도별 NOI ÷ 용도별 Cap. 임대료 부분(A)은 임대료 상승률, 관리비 − 운영비(B)는 "
                "비용 상승률로 커지고, 매각가는 매각 다음 해 A·B 를 용도별 Cap 으로 나눠 더한 값입니다.")
    ws["A2"].font = F_NOTE
    hdr = ["용도"] + [h for _, h, _ in SEG_COLS] + ["임대료 부분 A(억)", "관리비−운영비 B(억)", "1년차 NOI(억)",
                                                  "가치(억)", "A ÷ Cap", "B ÷ Cap", "빈 입력"]
    _head(ws, 3, hdr, [14] + [13] * len(SEG_COLS) + [14, 15, 12, 12, 11, 11, 8])
    top = 4
    bot = top + len(segs) - 1
    for i, sg in enumerate(segs):
        r = top + i
        ws.cell(r, 1, sg.get("label") or sg.get("key"))
        for j, (f, _, _) in enumerate(SEG_COLS, 2):
            c = ws.cell(r, j, sg.get(f))
            c.font, c.fill, c.number_format = F_IN, INFILL, "#,##0.###"
        a, rent, mg, occ, ox, cap, rf = (f"B{r}", f"C{r}", f"D{r}", f"F{r}", f"G{r}", f"H{r}", f"I{r}")
        ws.cell(r, 10, f"={a}*{occ}/100*{rent}*12/1E8*(1-N({rf})/12)").number_format = NUM
        ws.cell(r, 11, f"={a}*({occ}/100*{mg}-{ox})*12/1E8").number_format = NUM
        ws.cell(r, 12, f"=J{r}+K{r}").number_format = NUM
        ws.cell(r, 13, f"=IF(N({cap})>0,L{r}/({cap}/100),0)").number_format = NUM
        ws.cell(r, 14, f"=IF(N({cap})>0,J{r}/({cap}/100),0)").number_format = NUM
        ws.cell(r, 15, f"=IF(N({cap})>0,K{r}/({cap}/100),0)").number_format = NUM
        ws.cell(r, 16, f"=COUNTBLANK(B{r}:{CL(1 + NREQ)}{r})")
    for j, (_, _, nm) in enumerate(SEG_COLS, 2):
        bk.name(nm, "Segments", f"${CL(j)}${top}:${CL(j)}${bot}")
    bk.name("seg_val", "Segments", f"$M${top}:$M${bot}")
    t = bot + 1
    ws.cell(t, 1, "합계").font = F_BOLD
    for j in (2, 10, 11, 12, 13, 14, 15, 16):
        ws.cell(t, j, f"=SUM({CL(j)}{top}:{CL(j)}{bot})").number_format = NUM if j > 2 else "#,##0.###"
    bk.name("mix_sa", "Segments", f"$J${t}")
    bk.name("mix_sb", "Segments", f"$K${t}")
    bk.name("mix_va", "Segments", f"$N${t}")
    bk.name("mix_vb", "Segments", f"$O${t}")
    bk.name("seg_missing", "Segments", f"$P${t}")
    r = t + 2
    ws.cell(r, 1, "가중 Cap(%)").font = F_BOLD
    ws.cell(r, 2, f"=IF((N{t}+O{t})>0,(J{t}+K{t})/(N{t}+O{t})*100,\"\")").number_format = "0.0000"
    ws.cell(r, 3, "Σ 용도별 NOI ÷ Σ(용도별 NOI ÷ Cap)")
    bk.name("cap_base", "Segments", f"$B${r}")
    r += 1
    ws.cell(r, 1, "매각 Cap 조정(%p)")
    c = ws.cell(r, 2, None)
    c.font, c.number_format = F_IN, "0.00"
    ws.cell(r, 3, "비우면 0 — 넣으면 해마다 가중 Cap 을 그만큼 올리거나 내림(민감도)")
    bk.name("cap_adj", "Segments", f"$B${r}")
    ws.freeze_panes = "B4"


def _date(s):
    t = ym(s)
    return dt.date(t[0], t[1], 1) if t else None


def add_hold_model(wb, p: dict, res: dict | None, title: str = "", leases: list[dict] | None = None,
                   as_of: str | None = None, grid: list | None = None) -> list[str]:
    bk = Book(wb)
    N = int(p.get("hold_years") or 5)
    Y = max(N, max(O.A_R_YEARS)) + 1                 # 연도 열 수
    yc = lambda y: CL(C0 + y)                         # noqa: E731  y년차 열
    LAST = yc(Y)
    req_rows = []

    # ───────────────────────── Inputs
    wi = wb.create_sheet("Inputs", 0)
    wi.sheet_properties.tabColor = GOLD
    wi["A1"] = f"가정 입력 — {title}".strip(" —")
    wi["A1"].font = Font(bold=True, size=13)
    wi["A2"] = "파란 글씨 칸만 바꾸세요. 빈칸은 숫자를 지어 넣지 않은 자리입니다. 노란 칸은 필수 입력."
    wi["A2"].font = F_NOTE
    _head(wi, 3, ["이름", "항목", "값", "단위", "필수", "빈 필수"], [22, 48, 16, 10, 7, 8])
    segs = p.get("segments") or []
    r = 4
    for sec, items in INPUTS:
        _section(wi, r, sec, 6)
        r += 1
        for nm, req in items:
            _, unit, desc = O.SPEC[nm]
            wi.cell(r, 1, nm)
            wi.cell(r, 2, desc)
            if segs and nm in SEG_DERIVED:       # 복합건물: 용도별 값(Segments 시트)으로 계산
                c = wi.cell(r, 3, "=" + SEG_DERIVED[nm])
                c.number_format = "#,##0.###"
                wi.cell(r, 2, f"{desc} — 용도 합산(Segments 시트 수식)")
                wi.cell(r, 4, unit)
                bk.name(nm, "Inputs", f"$C${r}")
                r += 1
                continue
            c = wi.cell(r, 3, p.get(nm))
            c.font = F_IN
            c.number_format = "#,##0.###"
            wi.cell(r, 4, unit)
            if req:
                c.fill = INFILL
                wi.cell(r, 5, "Y")
                wi.cell(r, 6, f"=IF(ISBLANK(C{r}),1,0)")
                req_rows.append(r)
            bk.name(nm, "Inputs", f"$C${r}")
            r += 1
    if leases is not None:
        _section(wi, r, "렌트롤", 6)
        r += 1
        wi.cell(r, 1, "rr_asof")
        wi.cell(r, 2, "렌트롤 기준일(매입일) — 잔여 임대기간 계산 기준")
        c = wi.cell(r, 3, _date(as_of))
        c.font, c.fill, c.number_format = F_IN, INFILL, "yyyy-mm"
        wi.cell(r, 5, "Y")
        wi.cell(r, 6, f"=IF(ISBLANK(C{r}),1,0)")
        bk.name("rr_asof", "Inputs", f"$C${r}")
        r += 1
    _section(wi, r, "판정 기준(내부 점검용 참고선, 바꿔 쓸 것)", 6)
    r += 1
    for nm, desc, v, unit in [("t_irr_ok", "자기자본 IRR 참고선", O.THRESH["irr_ok"], "%"),
                              ("t_irr_low", "자기자본 IRR 주의선", O.THRESH["irr_low"], "%"),
                              ("t_dscr", "최소 DSCR 기준", O.THRESH["dscr_min"], "배"),
                              ("t_spread", "매각 Cap − 매입 Cap 주의선", O.THRESH["exit_spread_warn"], "%p"),
                              ("t_eqmin", "자기자본 비중 하한", O.THRESH["equity_min_pct"], "%")]:
        wi.cell(r, 1, nm)
        wi.cell(r, 2, desc)
        wi.cell(r, 3, v).font = F_IN
        wi.cell(r, 4, unit)
        bk.name(nm, "Inputs", f"$C${r}")
        r += 1
    r += 1
    wi.cell(r, 1, "빈 필수 입력 수").font = F_BOLD
    wi.cell(r, 6, f"=SUM(F4:F{r - 1})" + ("+seg_missing" if segs else "")).font = F_BOLD
    bk.name("n_missing", "Inputs", f"$F${r}")
    wi.freeze_panes = "A4"
    if segs:
        _segments_sheet(wb, bk, segs, p)

    # ───────────────────────── RentRoll (임차인별 연도 수입)
    if leases is not None:
        wr = wb.create_sheet("RentRoll", 1)
        wr["A1"] = "임차인별 임대료·관리비 — 만기 전 계약 단가, 만기 뒤·공실은 시장 단가(rent_ppy) × 안정화 임대율 × (1 − 렌트프리)"
        wr["A1"].font = F_BOLD
        wr["A2"] = "관리비·보증금이 빈칸이면 Inputs 의 단가를 씁니다. 단가 원/평/월, 보증금 원/평, 금액 억원."
        wr["A2"].font = F_NOTE
        hdr = ["임차인", "임대면적(평)", "임대료", "관리비", "보증금", "만기", "잔여(년)", "적용 관리비", "적용 보증금",
               "월 임대료(원)", "임차인 합산(원)", "1년차 만실 잠재(억)"]
        _head(wr, 4, hdr, [16, 11, 10, 10, 11, 9, 8, 10, 11, 13, 13, 12])
        top = 5
        bot = top + len(leases) - 1
        for i, L in enumerate(leases):
            rw = top + i
            vals = [L["tenant"], L["area"], L.get("rent_ppy"), L.get("mgmt_ppy"), L.get("deposit_ppy"),
                    _date(L.get("expiry"))]
            for j, v in enumerate(vals, 1):
                c = wr.cell(rw, j, v)
                c.font = F_IN
                if j == 6:
                    c.number_format = "yyyy-mm"
                elif j > 1:
                    c.number_format = "#,##0"
            wr.cell(rw, 7, f"=MAX(0,((YEAR(F{rw})-YEAR(rr_asof))*12+MONTH(F{rw})-MONTH(rr_asof))/12)").number_format = "0.00"
            wr.cell(rw, 8, f"=IF(ISBLANK(D{rw}),mgmt_ppy,D{rw})").number_format = "#,##0"
            wr.cell(rw, 9, f"=IF(ISBLANK(E{rw}),deposit_ppy,E{rw})").number_format = "#,##0"
            wr.cell(rw, 10, f"=B{rw}*C{rw}").number_format = "#,##0"
            wr.cell(rw, 11, f"=SUMIF($A${top}:$A${bot},A{rw},$J${top}:$J${bot})").number_format = "#,##0"
            f1 = f"MIN(MAX(G{rw},0),1)"
            wr.cell(rw, 12, f"=B{rw}*12/1E8*(C{rw}*{f1}+rent_ppy*(1-{f1})*(1-rent_free_months/12))"
                            f"+B{rw}*12/1E8*(H{rw}*{f1}+mgmt_ppy*(1-{f1}))").number_format = NUM
        vr = bot + 1
        wr.cell(vr, 1, "현재 공실")
        wr.cell(vr, 2, f"=MAX(nla_py-SUM(B{top}:B{bot}),0)").number_format = "#,##0"
        wr.cell(vr, 12, f"=B{vr}*12/1E8*(rent_ppy*(1-rent_free_months/12)+mgmt_ppy)").number_format = NUM
        tr = vr + 1
        wr.cell(tr, 1, "합계").font = F_BOLD
        wr.cell(tr, 2, f"=SUM(B{top}:B{vr})").number_format = "#,##0"
        wr.cell(tr, 12, f"=SUM(L{top}:L{vr})").number_format = NUM
        bk.name("rr_area", "RentRoll", f"$B${top}:$B${bot}")
        bk.name("rr_rem", "RentRoll", f"$G${top}:$G${bot}")
        bk.name("rr_rent", "RentRoll", f"$J${top}:$J${bot}")
        bk.name("rr_dep", "RentRoll", f"$I${top}:$I${bot}")
        bk.name("rr_tsum", "RentRoll", f"$K${top}:$K${bot}")
        bk.name("rr_pot1", "RentRoll", f"$L${tr}")

        # 연도별 블록: 임대료 · 관리비
        def block(c0, label, fn):
            wr.cell(3, c0, label).font = F_BOLD
            for y in range(1, Y + 1):
                wr.cell(4, c0 + y - 1, y).font = F_BOLD
            for rw in range(top, vr + 1):
                for y in range(1, Y + 1):
                    col = CL(c0 + y - 1)
                    wr.cell(rw, c0 + y - 1, "=" + fn(rw, col, rw == vr)).number_format = NUM
            for y in range(1, Y + 1):
                col = CL(c0 + y - 1)
                wr.cell(tr, c0 + y - 1, f"=SUM({col}{top}:{col}{vr})").number_format = NUM
            return c0

        def f_(rw, col):
            return f"MIN(MAX($G{rw}-({col}$4-1),0),1)"

        def rent_fn(rw, col, vac):
            g = f"(1+rent_growth_pct/100)^INT(({col}$4-1)/MAX(1,ROUND(N(rent_step_years),0)))"
            if vac:
                return f"$B{rw}*rent_ppy*12/1E8*{g}*occupancy_pct/100*(1-rent_free_months/12)"
            f = f_(rw, col)
            return (f"$B{rw}*12/1E8*{g}*($C{rw}*{f}+rent_ppy*(1-{f})*occupancy_pct/100*(1-rent_free_months/12))")

        def mgmt_fn(rw, col, vac):
            g = f"(1+opex_growth_pct/100)^({col}$4-1)"
            if vac:
                return f"$B{rw}*mgmt_ppy*12/1E8*{g}*occupancy_pct/100"
            f = f_(rw, col)
            return f"$B{rw}*12/1E8*{g}*($H{rw}*{f}+mgmt_ppy*(1-{f})*occupancy_pct/100)"
        rc0 = block(14, "연도별 임대료(억원)", rent_fn)
        mc0 = block(14 + Y + 1, "연도별 관리비(억원)", mgmt_fn)
        rr_rent_tot = lambda y: f"RentRoll!{CL(rc0 + y - 1)}{tr}"   # noqa: E731
        rr_mgmt_tot = lambda y: f"RentRoll!{CL(mc0 + y - 1)}{tr}"   # noqa: E731
        # 연도별 만기 면적
        er0 = tr + 3
        wr.cell(er0 - 1, 1, "보유기간 중 연도별 만기 면적").font = F_BOLD
        _head(wr, er0, ["연차", "만기 면적(평)", "임대면적 대비(%)"])
        for y in range(1, Y):
            rw = er0 + y
            wr.cell(rw, 1, y)
            wr.cell(rw, 2, f"=IF({y}>hold_years,\"\",SUMPRODUCT((rr_rem>{y - 1})*(rr_rem<={y})*rr_area)"
                           f"+IF({y}=1,SUMPRODUCT((rr_rem=0)*rr_area),0))").number_format = "#,##0"
            wr.cell(rw, 3, f"=IF(B{rw}=\"\",\"\",B{rw}/SUM(rr_area)*100)").number_format = "0.0"
        bk.name("rr_exp_share", "RentRoll", f"$C${er0 + 1}:$C${er0 + Y - 1}")
        wr.freeze_panes = "B5"

    # ───────────────────────── CashFlow
    wc = wb.create_sheet("CashFlow", 2 if leases is not None else 1)
    wc["A1"] = "연도별 현금흐름 — 0년차 = 매입, 보유기간 말에 매각(매각가 = 다음 해 NOI ÷ 매각 Cap)"
    wc["A1"].font = Font(bold=True, size=13)
    wc["A2"] = "금액 억원. 매각 다음 해 이후 열은 보유기간을 늘려 볼 때(A&R)만 쓰입니다."
    wc["A2"].font = F_NOTE
    _head(wc, 3, ["항목", "단위", "0년차"] + [f"{y}년차" for y in range(1, Y + 1)], [30, 8] + [11] * (Y + 1))
    R: dict[str, int] = {}
    row = [4]

    def line(key, label, fn, c0=None, unit="억원", fmt=NUM, bold=False):
        rw = row[0]
        R[key] = rw
        wc.cell(rw, 1, label)
        wc.cell(rw, 2, unit)
        if c0 is not None:
            wc.cell(rw, C0, "=" + c0).number_format = fmt
        for y in range(1, Y + 1):
            v = fn(y, yc(y))
            if v is not None:
                wc.cell(rw, C0 + y, "=" + v).number_format = fmt
        if bold:
            wc.cell(rw, 1).font = F_BOLD
        row[0] += 1
        return rw

    def sec(text):
        _section(wc, row[0], text, C0 + Y)
        row[0] += 1

    def ref(key, col):
        return f"{col}{R[key]}"

    line("year", "연차", lambda y, c: f"{y}", c0="0", unit="", fmt="0")
    sec("수입·비용")
    if leases is not None:
        line("rent", "임대료 수입", lambda y, c: rr_rent_tot(y))
        line("mgmt", "관리비 수입", lambda y, c: rr_mgmt_tot(y))
    else:
        line("rent", "임대료 수입", lambda y, c: f"nla_py*rent_ppy*12/1E8*occupancy_pct/100*(1-rent_free_months/12)"
                                            f"*(1+rent_growth_pct/100)^INT(({ref('year', c)}-1)/MAX(1,ROUND(N(rent_step_years),0)))")
        line("mgmt", "관리비 수입", lambda y, c: f"nla_py*mgmt_ppy*12/1E8*occupancy_pct/100*(1+opex_growth_pct/100)^({ref('year', c)}-1)")
    line("other", "기타수입", lambda y, c: f"N(other_income)*(1+rent_growth_pct/100)^({ref('year', c)}-1)")
    # 재임대(엔진 leasing_costs): 만기 면적 × (1 − 재계약률) × 단가. k = 만기 회차 수(평균 임대 기간마다 반복)
    def turnover(y, c):
        Y1, T_ = ref("year", c), "N(lease_term_years)"

        def hits(area, rem):
            cnt = lambda yy: f"({yy}>={rem})*(INT(({yy}-{rem})/{T_}+1E-9)+1)"     # noqa: E731
            once = f"SUMPRODUCT({area}*({rem}>0)*({rem}<={Y1})*({rem}>{Y1}-1))"
            many = f"SUMPRODUCT({area}*({rem}>0)*(({cnt(Y1)}-{cnt('(' + Y1 + '-1)')})>0))"
            return f"IF({T_}>0,{many},{once})"
        if leases is not None:
            return hits("rr_area", "rr_rem")
        occ_area = "nla_py*occupancy_pct/100"
        n = f"MAX(1,{PYROUND('(2*wale_yr-1)')})"
        return (f"IF(N(wale_yr)>0,{hits(f'(ROW($1:$60)<={n})*{occ_area}/{n}', 'ROW($1:$60)')},"
                f"IF({T_}>0,{occ_area}/MAX({T_},1E-9),0))")
    mkt = lambda c: f"rent_ppy*(1+rent_growth_pct/100)^INT(({ref('year', c)}-1)/MAX(1,ROUND(N(rent_step_years),0)))"  # noqa: E731
    line("newa", "새 임차 면적(만기 − 재계약)", lambda y, c: f"({turnover(y, c)})*(1-N(renewal_pct)/100)", unit="평", fmt="#,##0")
    line("down", "재임대 공실 손실", lambda y, c: f"{ref('newa', c)}*{mkt(c)}*MIN(N(downtime_months),12)/1E8")
    line("egi", "총수입(EGI)",
         lambda y, c: f"{ref('rent', c)}-{ref('down', c)}+{ref('mgmt', c)}+{ref('other', c)}", bold=True)
    line("opex", "운영비용", lambda y, c: f"(nla_py*opex_ppy*12/1E8+N(holding_tax)+N(insurance))*(1+opex_growth_pct/100)^({ref('year', c)}-1)")
    line("noi", "NOI", lambda y, c: f"{ref('egi', c)}-{ref('opex', c)}", bold=True)
    if segs:        # 복합건물: 해마다 용도별 NOI 비중으로 가중한 Cap(용도별 NOI ÷ 용도별 Cap 의 합 = NOI ÷ 이 Cap)
        line("cap", "자본화 Cap(용도별 가중)", lambda y, c: (
            f"((1+rent_growth_pct/100)^INT(({ref('year', c)}-1)/MAX(1,ROUND(N(rent_step_years),0)))*mix_sa"
            f"+(1+opex_growth_pct/100)^({ref('year', c)}-1)*mix_sb)/"
            f"((1+rent_growth_pct/100)^INT(({ref('year', c)}-1)/MAX(1,ROUND(N(rent_step_years),0)))*mix_va"
            f"+(1+opex_growth_pct/100)^({ref('year', c)}-1)*mix_vb)*100+exit_cap_pct-cap_base"), unit="%", fmt="0.0000")
    capf = (lambda col: f"{col}{R['cap']}") if segs else (lambda col: "exit_cap_pct")     # noqa: E731
    line("noix", "매각 평가 NOI(재임대 공실 손실 전)", lambda y, c: f"{ref('noi', c)}+{ref('down', c)}")
    line("capex", "자본적지출", lambda y, c: f"{ref('egi', c)}*capex_pct/100")
    line("am", "운용보수 등(연)", lambda y, c: "am_amt")
    line("tilc", "재임대 비용(TI·LC)",
         lambda y, c: (f"{ref('newa', c)}*(N(ti_ppy)*(1+opex_growth_pct/100)^({ref('year', c)}-1)"
                       f"+{mkt(c)}*N(lc_months))/1E8"))
    line("cfbd", "대출 전 현금흐름",
         lambda y, c: f"{ref('noi', c)}-{ref('capex', c)}-{ref('am', c)}-{ref('tilc', c)}", bold=True)
    line("vat_in", "매입 부가세 환급(1년차)", lambda y, c: "vat_amt" if y == 1 else "0")
    line("ucop", "무차입 운용 현금흐름", lambda y, c: f"{ref('cfbd', c)}+{ref('vat_in', c)}")
    sec("대출")
    rb = row[0]
    line("bal0", "기초 잔액", lambda y, c: "loan_amt" if y == 1 else f"{yc(y - 1)}{rb + 3}")
    line("int", "이자", lambda y, c: f"{ref('bal0', c)}*loan_rate_pct/100")
    line("prin", "원금 상환", lambda y, c: (f"IF(AND(N(amort_years)>0,{ref('year', c)}>io_eff,{ref('year', c)}<=io_eff+N(amort_years)),"
                                         f"MIN(MAX(pay_amt-{ref('int', c)},0),{ref('bal0', c)}),0)"))
    assert row[0] == rb + 3
    line("bal1", "기말 잔액", lambda y, c: f"{ref('bal0', c)}-{ref('prin', c)}")
    line("ds", "원리금", lambda y, c: f"{ref('int', c)}+{ref('prin', c)}")
    line("dscr", "DSCR(NOI ÷ 원리금)", lambda y, c: f"IF({ref('ds', c)}>0,{ref('noi', c)}/{ref('ds', c)},\"\")", unit="배", fmt="0.00")
    sec("임대보증금")
    if leases is not None:
        vac = "MAX(nla_py-SUM(rr_area),0)*deposit_ppy*occupancy_pct/100"
        line("dep_bal", "보증금 기말 잔액(만기 뒤 시장 보증금으로 재임대)",
             lambda y, c: (f"(SUMPRODUCT(rr_area*((rr_rem>{ref('year', c)})*rr_dep"
                           f"+(rr_rem<={ref('year', c)})*deposit_ppy*occupancy_pct/100))+{vac})/1E8"))
    else:
        line("dep_bal", "보증금 기말 잔액", lambda y, c: "dep_amt")
    line("dep_in", "보증금 증감(받은 보증금 − 돌려준 보증금)",
         lambda y, c: f"{ref('dep_bal', c)}-" + ("dep_amt" if y == 1 else f"{yc(y - 1)}{R['dep_bal']}"))
    line("eqop", "자기자본 운용 현금흐름", lambda y, c: f"{ref('ucop', c)}-{ref('ds', c)}+{ref('dep_in', c)}", bold=True)
    sec("매각(보유기간 말)")
    line("exit_v", "매각가", lambda y, c: None if y == Y else
         f"IF({ref('year', c)}=hold_years,{yc(y + 1)}{R['noix']}/({capf(yc(y + 1))}/100),0)")
    line("exit_c", "매각비용", lambda y, c: None if y == Y else f"{ref('exit_v', c)}*exit_cost_pct/100")
    line("exit_n", "순매각대금", lambda y, c: None if y == Y else f"{ref('exit_v', c)}-{ref('exit_c', c)}")
    line("payoff", "대출 상환(잔액)", lambda y, c: f"IF({ref('year', c)}=hold_years,{ref('bal1', c)},0)")
    line("dep_out", "보증금 승계(매수자, 기말 잔액)", lambda y, c: f"IF({ref('year', c)}=hold_years,{ref('dep_bal', c)},0)")
    sec("수익률용 현금흐름")
    line("ucf", "무차입 현금흐름", lambda y, c: f"IF({ref('year', c)}<=hold_years,{ref('ucop', c)}+N({ref('exit_n', c)}),0)",
         c0="-basis_amt", bold=True)
    line("lcf", "자기자본(세전 레버드) 현금흐름",
         lambda y, c: (f"IF({ref('year', c)}<=hold_years,{ref('eqop', c)}+N({ref('exit_n', c)})-{ref('payoff', c)}"
                       f"-{ref('dep_out', c)},0)"), c0="-eq_amt", bold=True)
    rg = lambda k, a=1: f"CashFlow!${yc(a)}${R[k]}:${LAST}${R[k]}"     # noqa: E731
    for k in R:
        bk.name(f"cf_{k}", "CashFlow", f"${yc(1)}${R[k]}:${LAST}${R[k]}")
    bk.name("cf_ucf0", "CashFlow", f"${CL(C0)}${R['ucf']}:${LAST}${R['ucf']}")
    bk.name("cf_lcf0", "CashFlow", f"${CL(C0)}${R['lcf']}:${LAST}${R['lcf']}")
    wc.freeze_panes = "C4"

    # 스칼라(매입 시점) — CashFlow 아래쪽
    r = row[0] + 1
    _section(wc, r, "매입 시점 자금(수식)", 6)
    r += 1
    dep_f = "SUMPRODUCT(rr_area,rr_dep)/1E8" if leases is not None else "nla_py*occupancy_pct/100*deposit_ppy/1E8"
    for nm, desc, f in [
        ("acq_amt", "취득부대비용", "purchase_price*acq_cost_pct/100"),
        ("loan_amt", "선순위 대출", "purchase_price*ltv_pct/100"),
        ("fee_amt", "대출 수수료", "loan_amt*loan_fee_pct/100"),
        ("dep_amt", "임대보증금 승계", dep_f),
        ("am_amt", "운용·신탁·사무·판매보수(연)",
         "purchase_price*(N(am_fee_pct)+N(trustee_fee_pct)+N(admin_fee_pct)+N(sales_fee_pct))/100"),
        ("vat_amt", "매입 부가세(건물분 10%, 1년차 환급)", "purchase_price*N(bldg_ratio_pct)/100*0.1"),
        ("acqfee_amt", "매입보수 + 설정·설립비", "purchase_price*N(acq_fee_pct)/100+N(setup_fee)"),
        ("basis_amt", "총 취득원가(대출 수수료 전)", "purchase_price+acq_amt+acqfee_amt+vat_amt"),
        ("eq_amt", "자기자본", "basis_amt+fee_amt-loan_amt-dep_amt"),
        ("io_eff", "적용 거치기간(분할상환일 때만)", "IF(N(amort_years)>0,N(io_years),0)"),
        ("pay_amt", "연 원리금(분할상환 구간)",
         "IF(N(amort_years)>0,IF(loan_rate_pct=0,loan_amt/amort_years,"
         "loan_amt*(loan_rate_pct/100)/(1-(1+loan_rate_pct/100)^(-amort_years))),0)"),
    ]:
        wc.cell(r, 1, desc)
        wc.cell(r, 2, "억원")
        wc.cell(r, C0, "=" + f).number_format = NUM
        bk.name(nm, "CashFlow", f"${CL(C0)}${r}")
        r += 1

    # ───────────────────────── A&R (보유기간별)
    wa = wb.create_sheet("A&R")
    wa["A1"] = "보유기간별 수익률(A&R) — 보유기간 n년 말 매각, 매각가 = (n+1)년 NOI ÷ 매각 Cap"
    wa["A1"].font = Font(bold=True, size=13)
    wa["A2"] = "오른쪽 블록은 n년 매각 시 현금흐름(0~n년차). IRR 은 그 줄로 계산합니다."
    wa["A2"].font = F_NOTE
    _head(wa, 3, ["보유(년)", "매각가", "무차입 IRR(%)", "자기자본 IRR(%)", "멀티플(배)", "엔진 자기자본 IRR", "차이"],
          [9, 12, 13, 14, 11, 14, 10])
    for j in range(Y + 1):
        wa.cell(3, AR_CF + j, f"자기 {j}").font = F_BOLD
        wa.cell(3, AR_CF + Y + 2 + j, f"무차입 {j}").font = F_BOLD
    eng_hold = {h["hold"]: h for h in (res or {}).get("hold_table", [])}
    for i, n in enumerate(O.A_R_YEARS):
        rw = 4 + i
        wa.cell(rw, 1, n)
        cap_n = f"INDEX(cf_cap,A{rw}+1)" if segs else "exit_cap_pct"
        wa.cell(rw, 2, f"=INDEX(cf_noix,A{rw}+1)/({cap_n}/100)").number_format = NUM
        for j in range(Y + 1):
            lc, uc = AR_CF + j, AR_CF + Y + 2 + j
            if j == 0:
                wa.cell(rw, lc, "=-eq_amt")
                wa.cell(rw, uc, "=-basis_amt")
            else:
                cc = yc(j)
                ex = (f"CashFlow!{yc(j + 1)}{R['noix']}/({('CashFlow!' + capf(yc(j + 1))) if segs else 'exit_cap_pct'}/100)"
                      f"*(1-exit_cost_pct/100)" if j < Y else "0")
                wa.cell(rw, lc, f"=IF({j}<$A{rw},CashFlow!{cc}{R['eqop']},IF({j}=$A{rw},CashFlow!{cc}{R['eqop']}+{ex}"
                                f"-CashFlow!{cc}{R['bal1']}-CashFlow!{cc}{R['dep_bal']},0))")
                wa.cell(rw, uc, f"=IF({j}<$A{rw},CashFlow!{cc}{R['ucop']},IF({j}=$A{rw},CashFlow!{cc}{R['ucop']}+{ex},0))")
            wa.cell(rw, lc).number_format = wa.cell(rw, uc).number_format = NUM
        L0, L1 = CL(AR_CF), CL(AR_CF + Y)
        U0, U1 = CL(AR_CF + Y + 2), CL(AR_CF + 2 * Y + 2)
        wa.cell(rw, 3, f"=IFERROR(IRR({U0}{rw}:{U1}{rw},0.08)*100,\"\")").number_format = PCT
        wa.cell(rw, 4, f"=IFERROR(IRR({L0}{rw}:{L1}{rw},0.08)*100,\"\")").number_format = PCT
        wa.cell(rw, 5, f"=IF(eq_amt>0,SUMIF({CL(AR_CF + 1)}{rw}:{L1}{rw},\">0\")/eq_amt,\"\")").number_format = "0.000"
        e = eng_hold.get(n, {}).get("levered_irr_pct")
        if e is not None:
            wa.cell(rw, 6, round(e, 6)).number_format = PCT
            wa.cell(rw, 7, f"=IF(D{rw}=\"\",\"\",D{rw}-F{rw})").number_format = "0.000000"
    wa.freeze_panes = "B4"

    # ───────────────────────── Sensitivity (엔진 값)
    wsn = wb.create_sheet("Sensitivity")
    wsn["A1"] = "금리·공실 민감도 — 자기자본 IRR(%)"
    wsn["A1"].font = Font(bold=True, size=13)
    wsn["A2"] = "파이썬 엔진 계산값(수식 아님). 가정을 바꾸면 프로그램으로 다시 만들어야 맞습니다."
    wsn["A2"].font = F_NOTE
    _head(wsn, 3, ["금리 변화(%p)"] + [f"임대율 −{v:g}%p" for v in O.VAC_STEPS], [14] + [13] * len(O.VAC_STEPS))
    for i, g in enumerate(grid or []):
        wsn.cell(4 + i, 1, g[0]).number_format = "+0.0;-0.0;0.0"
        for j, x in enumerate(g[1:], 2):
            wsn.cell(4 + i, j, None if x is None else round(x, 4)).number_format = PCT

    # ───────────────────────── Results
    ws = wb.create_sheet("Results", 0)
    ws.sheet_properties.tabColor = DARK
    ws["A1"] = f"매입·보유·매각 수지 — {title}".strip(" —")
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = ("모든 값은 Inputs 가정에서 수식으로 계산됩니다. '엔진 값'은 프로그램이 이 파일을 만든 시점의 파이썬 "
                "계산값이고, 가정을 바꾸면 차이가 생기는 게 정상입니다. 중순위·변동금리·약정 유보·DSRA·중도상환수수료·보증금 예치·"
                "리파이낸싱·매출 연동 임대료는 엔진에만 있어, 그 값이 있으면 아래에 경고가 나옵니다.")
    ws["A2"].font = F_NOTE
    _head(ws, 3, ["항목", "값", "단위", "엔진 값", "차이"], [36, 16, 8, 14, 12])
    rr = [4]
    G = "IF(n_missing>0,\"\","
    E = res or {}

    def out(label, formula, unit="억원", engine=None, fmt=NUM, bold=False, name=None):
        r_ = rr[0]
        ws.cell(r_, 1, label)
        c_ = ws.cell(r_, 2, f"={G}{formula})")
        c_.number_format = fmt
        ws.cell(r_, 3, unit)
        if engine is not None:
            ws.cell(r_, 4, round(engine, 6)).number_format = fmt
            ws.cell(r_, 5, f"=IF(OR(B{r_}=\"\",D{r_}=\"\"),\"\",B{r_}-D{r_})").number_format = "0.000000"
        if bold:
            ws.cell(r_, 1).font = ws.cell(r_, 2).font = F_BOLD
        if name:
            bk.name(name, "Results", f"$B${r_}")
        rr[0] += 1
        return r_

    def rsec(text):
        _section(ws, rr[0], text, 5)
        rr[0] += 1

    first = f"INDEX(cf_{{}},1)"
    ws.cell(rr[0], 1, "빈 필수 입력")
    ws.cell(rr[0], 2, "=n_missing")
    ws.cell(rr[0], 3, "개")
    rr[0] += 1
    only = [O.SPEC[k][2].split("(")[0].strip() for k in ENGINE_ONLY if p.get(k)]
    if only:
        ws.cell(rr[0], 1, "주의: 엑셀 수식에 없는 입력").font = F_BOLD
        ws.cell(rr[0], 2, ", ".join(only) + " — 아래 '값'에는 빠져 있으니 '엔진 값'(PPT 와 같음)을 쓰세요").font = Font(bold=True, color="C00000")
        rr[0] += 1
    rsec("수입")
    out("1년차 총수입(EGI)", first.format("egi"), engine=E.get("egi_y1"))
    out("1년차 NOI", first.format("noi"), engine=E.get("noi_y1"), bold=True, name="o_noi1")
    out("매입 Cap(1년차 NOI ÷ 매입가)", "o_noi1/purchase_price*100", "%", E.get("going_in_cap_pct"), PCT, name="o_gic")
    out("매각 기준 NOI(보유기간 다음 해)", "INDEX(cf_noix,hold_years+1)", engine=E.get("noi_fwd"), name="o_fwd")
    out("평당 매입가", "purchase_price*1E4/nla_py", "만원/평", E.get("price_ppy"), "#,##0")
    if segs:
        out("용도별 가치 합(1년차 용도별 NOI ÷ 용도별 Cap)", "SUM(seg_val)-(N(holding_tax)+N(insurance))/(cap_base/100)",
            engine=E.get("sotp_value"))
        out("매각 Cap(용도별 가중, 매각 다음 해)", "INDEX(cf_cap,hold_years+1)", "%",
            _cap_engine(E, N), PCT)
    rsec("자금")
    out("매입가", "purchase_price", engine=E.get("price"))
    out("취득부대비용", "acq_amt", engine=E.get("acq"))
    out("선순위 대출", "loan_amt", engine=E.get("loan"))
    out("매입 부가세(1년차 환급)", "vat_amt", engine=E.get("vat"))
    out("매입보수 + 설정·설립비", "acqfee_amt", engine=(E["acq_fee"] + E["setup"]) if E else None)
    out("대출 수수료", "fee_amt", engine=E.get("loan_fee"))
    out("임대보증금 승계", "dep_amt", engine=E.get("deposits"))
    out("자기자본", "eq_amt", engine=E.get("equity"), bold=True)
    out("자기자본 ÷ 매입가", "eq_amt/purchase_price*100", "%", E.get("equity_share_pct"), PCT, name="o_eqsh")
    out("대출 상수(연 원리금 ÷ 대출액)", "IF(loan_amt=0,\"\",IF(N(amort_years)>0,pay_amt/loan_amt*100,loan_rate_pct))",
        "%", E.get("debt_constant_pct"), PCT, name="o_const")
    out("매각 시 대출 잔액", "INDEX(cf_bal1,hold_years)", engine=E.get("loan_balance_exit"))
    rsec("수익률(세전)")
    out("매각가", "SUM(cf_exit_v)", engine=E.get("exit_value"))
    out("무차입 IRR", "IFERROR(IRR(cf_ucf0,0.08)*100,\"\")", "%", E.get("unlevered_irr_pct"), PCT)
    out("자기자본 IRR(세전 레버드)", "IFERROR(IRR(cf_lcf0,0.08)*100,\"\")", "%", E.get("levered_irr_pct"), PCT,
        bold=True, name="o_lirr")
    out("멀티플(자기자본 회수 배수)", "IF(eq_amt>0,SUMIF(cf_lcf,\">0\")/eq_amt,\"\")", "배", E.get("equity_multiple"), "0.000")
    out("1년차 Cash-on-Cash", "IF(eq_amt>0,INDEX(cf_eqop,1)/eq_amt*100,\"\")", "%", E.get("coc_y1_pct"), PCT)
    out("평균 Cash-on-Cash(보유기간)", "IF(eq_amt>0,SUMPRODUCT((cf_year<=hold_years)*cf_eqop)/hold_years/eq_amt*100,\"\")",
        "%", E.get("avg_coc_pct"), PCT)
    out("최소 DSCR(보유기간)", "IF(loan_amt=0,\"\",_xlfn.MINIFS(cf_dscr,cf_year,\"<=\"&hold_years))", "배", E.get("min_dscr"),
        "0.00", name="o_dscr")
    out("Debt yield(1년차 NOI ÷ 최초 대출)", "IF(loan_amt=0,\"\",o_noi1/loan_amt*100)", "%", E.get("debt_yield_pct"), PCT)
    rsec("판정 지표")
    out("매각 Cap − 매입 Cap", ("INDEX(cf_cap,hold_years+1)" if segs else "exit_cap_pct") + "-o_gic", "%p",
        E.get("exit_spread_pct"), PCT, name="o_spread")
    s0 = "(SUM(cf_lcf0)-SUM(cf_exit_n))"
    out("손익분기 매각 Cap(자기자본 IRR 0%)", f"IF({s0}<0,o_fwd*(1-exit_cost_pct/100)/-{s0}*100,\"\")", "%",
        E.get("breakeven_exit_cap_pct"), PCT)
    pot = "rr_pot1" if leases is not None else "nla_py*12/1E8*(rent_ppy*(1-rent_free_months/12)+mgmt_ppy)"
    out("손익분기 공실률(1년차 NOI = 원리금)",
        f"IF(({pot})<=0,\"\",(1-(INDEX(cf_ds,1)+INDEX(cf_opex,1)-INDEX(cf_other,1))/({pot}))*100)", "%",
        E.get("breakeven_vacancy_pct"), PCT)
    mr = rr[0]
    ws.cell(mr, 1, "목표 IRR 최대 매입가(엔진 값 — 반복 계산)")
    ws.cell(mr, 2, None if E.get("max_price") is None else round(E["max_price"], 4)).number_format = NUM
    ws.cell(mr, 3, "억원")
    ws.cell(mr, 4, E.get("max_price_note") or "")
    rr[0] += 1
    if leases is not None:
        rsec("렌트롤")
        out("WALE(면적 기준)", "SUMPRODUCT(rr_area,rr_rem)/SUM(rr_area)", "년", None, "0.00")
        out("WALE(임대료 기준)", "SUMPRODUCT(rr_rent,rr_rem)/SUM(rr_rent)", "년", None, "0.00")
        out("보유기간 중 한 해 최대 만기 비중", "MAX(rr_exp_share)", "%", None, "0.0")
        out("최대 임차인 비중(임대료 기준)", "MAX(rr_tsum)/SUM(rr_rent)*100", "%", None, "0.0")
    rsec("오류·주의(수식 판정)")
    for label, f in [
        ("자기자본 IRR", "IF(o_lirr=\"\",\"주의: IRR 없음\",IF(o_lirr<t_irr_low,\"주의\",IF(o_lirr<t_irr_ok,\"검토\",\"OK\")))"),
        ("최소 DSCR", "IF(o_dscr=\"\",\"대출 없음\",IF(o_dscr<1,\"주의\",IF(o_dscr<t_dscr,\"검토\",\"OK\")))"),
        ("매각 Cap 스프레드", "IF(o_spread<t_spread,\"주의: Cap 하락 가정\",IF(o_spread<0,\"검토\",\"OK\"))"),
        ("자기자본 비중", "IF(o_eqsh<t_eqmin,\"주의\",\"OK\")"),
        ("레버리지", "IF(OR(loan_amt=0,o_const=\"\"),\"대출 없음\",IF(o_gic<o_const,\"검토: 역레버리지\",\"OK\"))"),
    ]:
        ws.cell(rr[0], 1, label)
        ws.cell(rr[0], 2, f"={G}{f})")
        rr[0] += 1
    rsec("검산(0 이어야 정상)")
    out("조달 − 사용(매입 시점)", "(eq_amt+loan_amt+dep_amt)-(purchase_price+acq_amt+acqfee_amt+vat_amt+fee_amt)", engine=0.0, fmt="0.000000")
    out("원금 상환 + 매각 시 잔액 − 대출액",
        "SUMPRODUCT((cf_year<=hold_years)*cf_prin)+INDEX(cf_bal1,hold_years)-loan_amt", engine=0.0, fmt="0.000000")
    out("자기자본 CF 합 − (무차입 합 − 수수료 − 이자)",
        "SUM(cf_lcf0)-(SUM(cf_ucf0)-fee_amt-SUMPRODUCT((cf_year<=hold_years)*cf_int))", engine=0.0, fmt="0.000000")
    out("보유기간이 연도 열 안에 있음(0 = 정상)", f"IF(hold_years<={Y - 1},0,1)", "", 0.0, "0")
    if leases is not None:
        out("렌트롤 면적 ≤ 임대면적(0 = 정상)", "IF(SUM(rr_area)<=nla_py+1E-9,0,1)", "", 0.0, "0")
    ws.freeze_panes = "A4"

    order = (["Results", "Inputs"] + (["Segments"] if segs else []) + (["RentRoll"] if leases is not None else [])
             + ["CashFlow", "A&R", "Sensitivity"])
    for i, nm in enumerate(order):
        wb.move_sheet(nm, offset=i - wb.sheetnames.index(nm))
    wb.active = 0
    wb.calculation.fullCalcOnLoad = True
    return order
