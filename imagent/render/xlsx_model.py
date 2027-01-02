"""모델러식 엑셀 — 주택개발 PFV(pfv_dev, kind=housing)를 셀 수식으로 다시 짠다.

가정(Inputs) → 계산(Calc) → 월별(Monthly) → 결과(Results)가 모두 수식으로 이어져 있어,
가정 셀 하나를 바꾸면 총투자비·자금조달·IRR까지 엑셀 안에서 다시 계산된다.

- 파란 글씨 = 입력, 검정 = 수식. 입력 셀에는 이름(이름 관리자)을 붙여 수식을 읽기 쉽게 했다.
- 월별 열은 청산월 + 여유 24개월까지 만들어 둬서, 공기·분양기간을 늘려도 수식이 따라간다.
- 법정 요율·보수표(krtax)와 표준공정률(scurve)은 RefTables 시트에 표로 들어가 있다.
- Results 의 '엔진 값' 열은 파이썬 엔진(pfv_dev.compute)이 만든 시점의 값이다. 가정을 바꾸면 차이가 나는 게 정상.
- 순환참조 없음: 이자는 전월 말 잔액으로 계산하고, 브릿지 후순위·AMC 보수는 닫힌 식으로 푼다.
"""
from __future__ import annotations

import datetime as dt

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as CL
from openpyxl.workbook.defined_name import DefinedName

from ..model import krtax, pfv_dev, scurve

DARK, GOLD, BAND = "3E3A39", "FFB718", "E3DFDC"
HEAD = PatternFill("solid", fgColor=DARK)
SUB = PatternFill("solid", fgColor=BAND)
INFILL = PatternFill("solid", fgColor="FFF7E0")
F_HEAD = Font(bold=True, color="FFFFFF")
F_IN = Font(color="0000FF")
F_BOLD = Font(bold=True)
F_NOTE = Font(color="7F7F7F", italic=True)
THIN = Border(bottom=Side(style="thin", color="BFBFBF"))
NUM = "#,##0.00;[Red]-#,##0.00;-"
PCT = "0.00"
M2_PER_PY = 3.305785
MAXMID = 10
FIRST = 5        # Monthly: 월 0 이 들어가는 열(E)

# 주택 PFV 입력(이름, 설명, 단위, 필수 여부) — 순서는 엑셀 표시 순서
INPUTS = [
    ("면적", [
        ("site_area_m2", "사업 대지면적", "㎡", True), ("far_pct", "적용 용적률", "%", "gfa"),
        ("below_ratio_pct", "지하·용적률 제외 연면적 ÷ 지상 연면적", "%", "gfa"),
        ("gfa_total_m2", "연면적(지상+지하) 직접 입력 — 넣으면 용적률보다 우선", "㎡", False),
        ("gfa_above_m2", "지상 연면적 직접 입력", "㎡", False)]),
    ("일정", [
        ("start_date", "토지 취득(사업 시작) 월", "날짜", False),
        ("months_to_start", "토지 취득 → 착공", "개월", True),
        ("permit_done_month", "토지 취득 → 인허가 완료(비우면 착공월)", "개월", False),
        ("construction_months", "공사기간", "개월", True),
        ("months_after_completion", "준공 → 청산", "개월", True)]),
    ("토지", [
        ("land_cost", "토지비(매입가)", "억원", True), ("acq_tax_pct", "토지 취득세 등 세율", "%", True),
        ("acq_tax_relief_pct", "취득세 감면율", "%", False),
        ("land_price_krw_m2", "토지 공시지가(보유세·VAT 안분)", "원/㎡", False),
        ("land_price_growth_pct", "공시지가 연 상승률", "%", False),
        ("bldg_std_price_krw_m2", "건물 기준시가(VAT 안분용, 비우면 RefTables 기준값)", "원/㎡", False),
        ("overcrowded_zone", "과밀억제권역(TRUE/FALSE)", "", False),
        ("land_balance_month", "토지 취득 → 토지 잔금(비우면 전액 토지 취득월)", "개월", False),
        ("land_deposit_pct", "토지 계약금(잔금월 입력 시)", "%", False), ("land_middle_pct", "토지 중도금", "%", False),
        ("land_middle_month", "토지 취득 → 토지 중도금(비우면 잔금월)", "개월", False),
        ("compensation_cost", "보상비(착공 전 균등)", "억원", False),
        ("eviction_cost", "명도·이주비(착공 전 균등)", "억원", False)]),
    ("분양", [
        ("officetel", "오피스텔 사업(TRUE면 학교용지는 전용 40~120㎡만·비주택 보존등기·VAT 면세 없음)", "", False),
        ("units_small", "85㎡ 이하 세대수", "세대", True), ("area_small_m2", "85㎡ 이하 세대당 공급면적", "㎡", True),
        ("price_small_ppy", "85㎡ 이하 분양가(공급평당)", "만원/평", True),
        ("units_large", "85㎡ 초과 세대수", "세대", False), ("area_large_m2", "85㎡ 초과 세대당 공급면적", "㎡", False),
        ("price_large_ppy", "85㎡ 초과 분양가(VAT 포함)", "만원/평", False),
        ("comm_area_py", "근생 분양면적", "평", False), ("comm_price_ppy", "근생 분양가(VAT 포함)", "만원/평", False),
        ("sale_start_month", "토지 취득 → 공동주택 분양 시작", "개월", True),
        ("sale_months", "공동주택 분양 기간", "개월", True), ("sale_rate_pct", "최종 분양률", "%", True),
        ("comm_sale_start_month", "근생 분양 시작(비우면 준공 3개월 전)", "개월", False),
        ("comm_sale_months", "근생 분양 기간(비우면 4개월)", "개월", False),
        ("deposit_pct", "계약금", "%", True), ("middle_pct", "중도금 합계", "%", True),
        ("middle_count", f"중도금 회차 수(최대 {MAXMID})", "회", False),
        ("balcony_rev", "발코니 확장 매출(VAT 차감 후, 잔금 월)", "억원", False),
        ("resi_sale_rev", "공동주택 분양수입 합계(넣으면 단가×면적 대신)", "억원", False),
        ("other_sale_rev", "비주거 분양수입 합계(근생과 같은 일정)", "억원", False),
        ("rental_sale_rev", "임대주택 매각 수입(청산월)", "억원", False),
        ("unsold_discount_pct", "미분양분 할인율(청산월 매각, 비우면 매각 안 함)", "%", False)]
        + [(f"mid_mo{i}", f"중도금 {i}회 납부월(분양 시작 후, 회차 수만큼 모두 넣을 때만 적용)", "개월", False)
           for i in range(1, MAXMID + 1)]),
    ("사업비", [
        ("construction_ppy", "공사비(연면적 평당)", "만원/평", True), ("contingency_pct", "공사 예비비 ÷ 공사비", "%", False),
        ("cost_escalation_pct", "공사비 물가상승률(연, 기성 월까지 복리)", "%", False),
        ("demolition_cost", "철거공사비(착공 전 균등)", "억원", False),
        ("contractor_deferred_pct", "공사비 중 시공사 분양불", "%", False),
        ("design_ppy", "설계·감리비(지상 연면적 평당)", "만원/평", True),
        ("permit_cost", "인허가·영향평가 용역", "억원", False), ("advisory_cost", "타당성·법률·회계 자문", "억원", False),
        ("amc_fee_pct", "AMC 매입보수 ÷ 총사업비(금융비 제외)", "%", False),
        ("levies", "각종 부담금 합계", "억원", False), ("art_cost", "미술작품 설치비", "억원", False),
        ("admin_monthly", "관리운영비(월)", "억원", False), ("ad_pct", "광고선전비 ÷ 분양수입", "%", False),
        ("agency_pct", "분양대행 ÷ 공동주택 분양수입", "%", False), ("mh_cost", "모델하우스 합계", "억원", False),
        ("mid_loan_rate_pct", "중도금 대출 금리(이자후불)", "%", False),
        ("move_in_cost", "입주관리비(준공 월)", "억원", False),
        ("mgmt_trust_fee_pct", "관리형토지신탁 수수료 ÷ 매출(착공~청산 균등)", "%", False),
        ("public_contribution_cost", "공공기여(기부채납) 비용(공사기간 균등)", "억원", False),
        ("other_dev_cost", "기타 사업비(항목 미상, 공사기간 균등)", "억원", False),
        ("notice_adj_cost", "고시 총지출 맞춤 감액(음수, 공사기간 균등)", "억원", False)]
        + [(nm_, lab_ + " 용역", "억원", False) for nm_, lab_ in pfv_dev.IMPACTS]
        + [("impact_deposit_pct", "영향평가 착수금 비율(비우면 인허가 전 균등)", "%", False),
           ("cm_cost", "CM·사업관리 용역(착공~준공 균등)", "억원", False)]
        + [(nm_, lab_ + ("(준공 월)" if w_ == "comp" else "(토지 잔금월)"), "억원", False)
           for nm_, lab_, w_ in pfv_dev.LEVIES]),
    ("자금", [
        ("equity", "자기자본 — 출자자 A", "억원", True), ("equity_b", "자기자본 — 출자자 B", "억원", False),
        ("equity_c", "자기자본 — 출자자 C", "억원", False), ("profit_share_a", "A 이익배분", "%", False),
        ("profit_share_b", "B 이익배분", "%", False), ("profit_share_c", "C 이익배분", "%", False),
        ("trust_fee_pct", "담보신탁 수수료 ÷ 토지비", "%", False),
        ("bridge_senior", "브릿지 선순위(후순위는 자동 산정)", "억원", False),
        ("bridge_rate_pct", "브릿지 금리(연)", "%", False), ("bridge_fee_pct", "브릿지 수수료(기간 전체)", "%", False),
        ("pf_a", "본PF Tr.A(착공 시 인출)", "억원", True), ("pf_rate_pct", "본PF 금리(연)", "%", True),
        ("pf_fee_pct", "본PF 취급수수료 ÷ Tr.A", "%", False),
        ("pf_sweep_pct", "분양대금 중 본PF 중도 상환 비율(분양불 제외 입금액 대비, 비우면 청산 때 일시 상환)", "%", False),
        ("pf_b_limit", "Tr.B 한도(비우면 한도 없음)", "억원", False),
        ("pf_b_rate_pct", "Tr.B 금리(비우면 Tr.A 금리)", "%", False),
        ("pf_b_undrawn_fee_pct", "Tr.B 미인출수수료(연, 한도 − 잔액)", "%", False),
        ("pf_c", "본PF Tr.C 후순위(착공 시 인출)", "억원", False), ("pf_c_rate_pct", "Tr.C 금리(연)", "%", False),
        ("pf_c_fee_pct", "Tr.C 취급수수료 ÷ Tr.C", "%", False),
        ("pref_rate_a", "A 우선배당률(연 단리)", "%", False), ("pref_rate_b", "B 우선배당률(연 단리)", "%", False),
        ("pref_rate_c", "C 우선배당률(연 단리)", "%", False),
        ("dividend_payout_pct", "배당가능이익 대비 배당(90% 이상이면 소득공제, 비우면 100%)", "%", False)]),
]

CONSTS = [
    ("k_vat", "부가가치세율", krtax.RATES["vat"]), ("k_land_misc", "토지취득 부대비용률", krtax.RATES["land_misc_pct"]),
    ("k_reg_lic", "법인설립 등록면허세율", krtax.RATES["reg_license_tax"]),
    ("k_edu_reg", "지방교육세(등록면허세분)", krtax.RATES["edu_tax_on_reg"]),
    ("k_prop_fair", "재산세 공정시장가액비율", krtax.RATES["prop_fair_ratio"]),
    ("k_prop_sep", "재산세 분리과세율", krtax.RATES["prop_separate_rate"]),
    ("k_prop_urban", "도시지역분", krtax.RATES["prop_urban_rate"]), ("k_prop_edu", "재산세분 지방교육세", krtax.RATES["prop_edu"]),
    ("k_crt_ded", "종부세 별도합산 공제(백만원)", krtax.RATES["crt_deduction"]),
    ("k_crt_fair", "종부세 공정시장가액비율", krtax.RATES["crt_fair_ratio"]), ("k_crt_rural", "농어촌특별세율", krtax.RATES["crt_rural"]),
    ("k_bldg_h", "보존등기 취득세(주택)", krtax.RATES["bldg_acq_housing"]),
    ("k_bldg_n", "보존등기 취득세(비주택)", krtax.RATES["bldg_acq_nonhousing"]),
    ("k_bldg_nc", "보존등기 취득세(비주택·과밀 중과)", krtax.RATES["bldg_acq_nonhousing_overcrowded"]),
    ("k_hug_land", "분양보증 대지비 요율", krtax.RATES["hug_land_rate"]),
    ("k_hug_bldg", "분양보증 건축비 요율", krtax.RATES["hug_bldg_rate"]),
    ("k_school", "학교용지부담금률", krtax.RATES["school_levy"]),
    ("k_school_min", "학교용지부담금 대상 세대수", krtax.RATES["school_min_units"]),
    ("k_utility", "인입공사분담금(원/평)", krtax.RATES["utility_connection_won_per_py"]),
    ("k_bstd", "건물신축가격기준액(원/㎡)", krtax.RATES["bldg_std_price_won_m2"]),
    ("k_reserve", "이익준비금 ÷ 이익배당액(상법 제458조)", krtax.RATES["legal_reserve_of_dividend"]),
    ("k_min_pay", "PFV 배당소득공제 최소 배당 비율(법인세법 제51조의2)", krtax.RATES["pfv_min_payout"]),
    ("k_local_cit", "지방소득세 ÷ 법인세", krtax.RATES["local_income_tax_of_cit"]),
    ("k_m2py", "㎡ → 평", M2_PER_PY),
]

BRACKETS = [("t_reg", "법무사 보수(부동산등기)", krtax._REG), ("t_corp", "법무사 보수(법인설립)", krtax._CORP_REG),
            ("t_appr", "감정평가 보수", krtax._APPR), ("t_cit", "법인세", krtax._CIT),
            ("t_psep", "재산세 별도합산", krtax._PROP_SEP), ("t_crt", "종부세 별도합산", krtax._CRT_SEP)]


def BR(x, t):
    """구간표 계산(기본액 + 초과액 × 요율). x 는 0 이상으로 자른다."""
    x = f"MAX({x},0)"
    return f"(VLOOKUP({x},{t},2,TRUE)+({x}-VLOOKUP({x},{t},1,TRUE))*VLOOKUP({x},{t},3,TRUE))"


def PYROUND(x):
    """파이썬 round(은행가 반올림)와 같은 결과."""
    return f"IF(ABS(({x})-INT({x})-0.5)<1E-9,IF(ISEVEN(INT({x})),INT({x}),INT({x})+1),ROUND({x},0))"


class Book:
    def __init__(self, wb):
        self.wb = wb

    def name(self, nm, sheet, ref):
        dn = DefinedName(nm, attr_text=f"'{sheet}'!{ref}")
        self.wb.defined_names[nm] = dn


def _head(ws, row, labels, widths=None):
    for i, v in enumerate(labels, 1):
        c = ws.cell(row, i, v)
        c.fill, c.font = HEAD, F_HEAD
        c.alignment = Alignment(vertical="center")
    for i, w in enumerate(widths or [], 1):
        ws.column_dimensions[CL(i)].width = w


def _section(ws, row, text, ncol):
    for i in range(1, ncol + 1):
        ws.cell(row, i).fill = SUB
    ws.cell(row, 1, text).font = F_BOLD


def add_housing_model(wb, p: dict, res: dict | None, title: str = "") -> list[str]:
    """wb 앞쪽에 수식 모델 시트 5장을 넣는다. 돌려주는 값은 만든 시트 이름."""
    bk = Book(wb)
    T_engine = res["months"] if res else 0
    N = max(T_engine + 24, 72 if res else 96)          # 월별 열 수(가정을 늘려도 따라가도록 여유)
    LASTC = CL(FIRST + N - 1)
    req_rows = []

    # ───────────────────────── Inputs
    wi = wb.create_sheet("Inputs", 0)
    wi.sheet_properties.tabColor = GOLD
    wi["A1"] = f"가정 입력 — {title}".strip(" —")
    wi["A1"].font = Font(bold=True, size=13)
    wi["A2"] = "파란 글씨 칸만 바꾸세요. 빈칸은 숫자를 지어 넣지 않은 자리입니다. 노란 칸은 필수 입력."
    wi["A2"].font = F_NOTE
    _head(wi, 3, ["이름", "항목", "값", "단위", "필수", "빈 필수"], [24, 44, 16, 10, 7, 8])
    r = 4
    for sec, items in INPUTS:
        _section(wi, r, sec, 6)
        r += 1
        for nm, desc, unit, req in items:
            v = p.get(nm)
            if nm.startswith("mid_mo"):
                mm = pfv_dev.middle_months(p.get("middle_months"))
                k = int(nm[6:]) - 1
                v = mm[k] if k < len(mm) else None
            if nm == "start_date" and v:
                y, mo = (int(x) for x in str(v)[:7].split("-"))
                v = dt.date(y, mo, 1)
            if nm in ("overcrowded_zone", "officetel") and v is not None:
                v = bool(v)
            wi.cell(r, 1, nm)
            wi.cell(r, 2, desc)
            c = wi.cell(r, 3, v)
            c.font = F_IN
            if nm == "start_date":
                c.number_format = "yyyy-mm"
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                c.number_format = "#,##0.###"
            wi.cell(r, 4, unit)
            if req:
                c.fill = INFILL
                wi.cell(r, 5, "Y")
                cond = f"ISBLANK(C{r})" if req is True else f"AND(ISBLANK(C{r}),ISBLANK(gfa_total_m2))"
                wi.cell(r, 6, f"=IF({cond},1,0)")
                req_rows.append(r)
            bk.name(nm, "Inputs", f"$C${r}")
            r += 1
    r += 1
    wi.cell(r, 1, "빈 필수 입력 수").font = F_BOLD
    wi.cell(r, 6, f"=SUM(F4:F{r - 1})").font = F_BOLD
    bk.name("n_missing", "Inputs", f"$F${r}")

    # ───────────────────────── RefTables
    wt = wb.create_sheet("RefTables", 1)
    wt["A1"] = "법정 요율·보수표·표준공정률 — 출처: " + krtax.SOURCE + " / " + scurve.SOURCE
    wt["A1"].font = F_NOTE
    _head(wt, 2, ["이름", "항목", "값"], [16, 34, 14])
    r = 3
    for nm, desc, v in CONSTS:
        wt.cell(r, 1, nm)
        wt.cell(r, 2, desc)
        wt.cell(r, 3, v).font = F_IN
        bk.name(nm, "RefTables", f"$C${r}")
        r += 1
    r += 1
    for nm, desc, rows in BRACKETS:
        _section(wt, r, f"{desc} ({nm}) — 구간 시작 · 기본액 · 초과분 요율, 백만원", 3)
        r += 1
        top = r
        for lo, base, rate in rows:
            wt.cell(r, 1, lo)
            wt.cell(r, 2, base)
            wt.cell(r, 3, rate)
            r += 1
        bk.name(nm, "RefTables", f"$A${top}:$C${r - 1}")
        r += 1
    _section(wt, r, "표준공정률(공사기간 10~52개월, 월별 기성 비율)", 3)
    r += 1
    wt.cell(r, 1, "공사기간")
    wt.cell(r, 2, "합계")
    for k in range(1, 53):
        wt.cell(r, 2 + k, k)
    r += 1
    top = r
    for cmon in range(10, 53):
        vals = scurve.TABLE[cmon]
        wt.cell(r, 1, cmon)
        wt.cell(r, 2, f"=SUM(C{r}:{CL(2 + 52)}{r})")
        for k, w in enumerate(vals, 1):
            wt.cell(r, 2 + k, w)
        r += 1
    bk.name("sc_tbl", "RefTables", f"$C${top}:${CL(54)}${r - 1}")
    bk.name("sc_sum", "RefTables", f"$B${top}:$B${r - 1}")

    # ───────────────────────── Calc (스칼라)
    wc = wb.create_sheet("Calc", 2)
    wc["A1"] = "계산 — 일정·면적·분양가·자금 스칼라(모두 수식)"
    wc["A1"].font = Font(bold=True, size=13)
    _head(wc, 2, ["이름", "항목", "값", "단위", "식 설명"], [16, 34, 16, 8, 60])
    crow = [3]

    def calc(nm, desc, formula, unit="", fmt=NUM, note=""):
        r_ = crow[0]
        wc.cell(r_, 1, nm)
        wc.cell(r_, 2, desc)
        c_ = wc.cell(r_, 3, "=" + formula)
        c_.number_format = fmt
        wc.cell(r_, 4, unit)
        wc.cell(r_, 5, note).font = F_NOTE
        bk.name(nm, "Calc", f"$C${r_}")
        crow[0] += 1

    def csec(text):
        _section(wc, crow[0], text, 5)
        crow[0] += 1

    MO = "0"
    csec("일정(월 0 = 토지 취득)")
    calc("m_start", "착공월", "INT(months_to_start)", "월", MO)
    calc("m_C", "공사기간", "INT(construction_months)", "개월", MO)
    calc("m_comp", "준공월", "m_start+m_C-1", "월", MO, "착공 + 공사기간 − 1")
    calc("m_exit", "청산월", "m_comp+INT(months_after_completion)", "월", MO)
    calc("m_permit", "인허가 완료월", "IF(ISBLANK(permit_done_month),m_start,INT(permit_done_month))", "월", MO)
    calc("sc_in", "표준공정률 표 사용", "AND(m_C>=10,m_C<=52)", "", "General", "표에 없으면 균등 기성")
    csec("면적")
    calc("gfa_abv", "지상 연면적", "IF(N(gfa_total_m2)>0,IF(N(gfa_above_m2)>0,gfa_above_m2,"
         "IF(AND(N(site_area_m2)>0,N(far_pct)>0),MIN(site_area_m2*far_pct/100,gfa_total_m2),gfa_total_m2)),"
         "site_area_m2*far_pct/100)", "㎡", note="연면적만 넣으면 지상은 대지×용적률(연면적 이내)")
    calc("gfa_tot", "연면적(지상+지하)", "IF(N(gfa_total_m2)>0,gfa_total_m2,gfa_abv*(1+below_ratio_pct/100))", "㎡")
    calc("gfa_abv_py", "지상 연면적(평)", "gfa_abv/k_m2py", "평")
    calc("gfa_tot_py", "연면적(평)", "gfa_tot/k_m2py", "평")
    calc("bstd", "건물 기준시가(㎡당)", "IF(N(bldg_std_price_krw_m2)>0,bldg_std_price_krw_m2,k_bstd)", "원/㎡")
    calc("bldg_ratio", "건물 가액 비율(VAT 안분)",
         "IF(N(land_price_krw_m2)>0,gfa_tot*bstd/(gfa_tot*bstd+site_area_m2*land_price_krw_m2),1)", "", "0.0000",
         "공시지가가 없으면 1(분양가 전체 기준)")
    csec("분양수입")
    calc("rev_small", "85㎡ 이하 분양가 총액", "units_small*area_small_m2/k_m2py*price_small_ppy/1E4", "억원")
    calc("rev_large_g", "85㎡ 초과 분양가 총액(VAT 포함)", "N(units_large)*N(area_large_m2)/k_m2py*N(price_large_ppy)/1E4", "억원")
    calc("rev_comm_g", "근생 분양가 총액(VAT 포함)", "N(comm_area_py)*N(comm_price_ppy)/1E4", "억원")
    calc("vat_large", "85㎡ 초과 건물분 VAT", "IF(N(resi_sale_rev)<>0,0,rev_large_g*bldg_ratio*k_vat/(1+k_vat))", "억원",
         note="포함가 × 건물비율 × 10/110")
    calc("vat_comm", "근생 건물분 VAT", "rev_comm_g*bldg_ratio*k_vat/(1+k_vat)", "억원")
    calc("resi_base", "공동주택 100% 분양 시 수입", "IF(N(resi_sale_rev)<>0,resi_sale_rev,rev_small+rev_large_g-vat_large)", "억원",
         note="합계를 직접 넣으면 그 값")
    calc("resi_rev", "공동주택 분양수입(VAT 차감)", "resi_base*sale_rate_pct/100", "억원")
    calc("unsold_on", "미분양 할인매각 적용", "AND(NOT(ISBLANK(unsold_discount_pct)),sale_rate_pct<100)", "", "General")
    calc("unsold_rev", "미분양분 할인매각", "IF(unsold_on,resi_base*(1-sale_rate_pct/100)*(1-unsold_discount_pct/100),0)", "억원")
    calc("comm_rev", "근생 분양수입(VAT 차감)", "rev_comm_g-vat_comm", "억원", note="근생 분양률 100%")
    calc("revenue", "총 분양수입", "resi_rev+comm_rev+unsold_rev+N(other_sale_rev)+N(rental_sale_rev)+N(balcony_rev)", "억원",
         note="비주거·임대주택 매각·미분양 할인매각·발코니 포함")
    calc("vat_ded", "건물분 VAT 차감액", "vat_large*IF(unsold_on,1,sale_rate_pct/100)+vat_comm", "억원")
    csec("분양 대금 일정")
    calc("p_dep", "계약금 비율", "deposit_pct/100", "", "0.00%")
    calc("p_mid", "중도금 비율", "middle_pct/100", "", "0.00%")
    calc("bal_pct", "잔금 비율", "1-p_dep-p_mid", "", "0.00%", "0보다 작으면 입력 오류")
    calc("n_mid", "중도금 회차", f"MIN(INT(N(middle_count)),{MAXMID})", "회", MO)
    calc("m_s0", "공동주택 분양 시작월", "INT(sale_start_month)", "월", MO)
    calc("s_n", "공동주택 분양 기간", "MAX(INT(sale_months),1)", "개월", MO)
    calc("s_end", "공동주택 분양 종료월", "MIN(m_s0+s_n-1,m_exit)", "월", MO)
    calc("mid_last", "중도금 마지막 기준월", "MAX(m_comp-1,m_s0+1)", "월", MO)
    calc("mid_cnt", "중도금 납부월 입력 개수", "COUNT(" + ",".join(f"mid_mo{i}" for i in range(1, MAXMID + 1)) + ")", "개", MO,
         "회차 수와 같으면 입력한 월, 다르면 균등 간격")
    for i in range(1, MAXMID + 1):
        x = f"(mid_last-m_s0)*{i}/n_mid"
        calc(f"due_r{i}", f"공동주택 중도금 {i}회 납부월",
             f"IF({i}<=n_mid,MIN(MAX(IF(AND(mid_cnt=n_mid,ISNUMBER(mid_mo{i})),"
             f"MIN(m_s0+MAX(1,ROUND(mid_mo{i},0)),mid_last),m_s0+MAX(1,{PYROUND(x)})),0),m_exit),-1)", "월", MO,
             "입력한 납부월(준공 전월까지) 또는 분양 시작 다음 달~준공 전월 균등 간격(-1 = 회차 없음)")
    calc("due_r0", "공동주택 중도금 일괄 납부월(회차 0일 때)", "MIN(MAX(MAX(m_comp-1,m_s0),0),m_exit)", "월", MO)
    calc("m_c0", "근생 분양 시작월", "IF(ISBLANK(comm_sale_start_month),MAX(m_comp-3,m_s0),INT(comm_sale_start_month))", "월", MO)
    calc("m_cn", "근생 분양 기간", "IF(N(comm_sale_months)=0,4,INT(comm_sale_months))", "개월", MO)
    calc("due_c", "근생 중도금 납부월", "MIN(MAX(MAX(m_comp-1,m_c0),0),m_exit)", "월", MO)
    calc("due_bal", "잔금 납부월", "MIN(MAX(m_comp,0),m_exit)", "월", MO)
    csec("토지 대금 분할")
    calc("m_lbal", "토지 잔금월", "MIN(MAX(INT(N(land_balance_month)),0),m_comp)", "월", MO, "0 이면 전액 토지 취득월")
    calc("l_dep", "토지 계약금 비율", "IF(m_lbal>0,N(land_deposit_pct)/100,1)", "", "0.00%")
    calc("l_mid", "토지 중도금 비율", "IF(m_lbal>0,N(land_middle_pct)/100,0)", "", "0.00%")
    calc("m_lmid", "토지 중도금월", "IF(ISBLANK(land_middle_month),m_lbal,MIN(MAX(INT(land_middle_month),0),m_lbal))", "월", MO)
    csec("사업비 스칼라")
    calc("eq_total", "자기자본 합계", "N(equity)+N(equity_b)+N(equity_c)", "억원")
    calc("constr", "공사비", "gfa_tot_py*construction_ppy/1E4", "억원", note="연면적(평) × 평당 공사비")
    calc("cont", "공사 예비비", "constr*N(contingency_pct)/100", "억원")
    calc("design", "설계·감리비", "gfa_abv_py*design_ppy/1E4", "억원")
    calc("bldg_base", "보존등기 과세표준", "constr+cont+esc_total+design", "억원", note="공사비(예비비·물가상승분 포함) + 설계비")
    calc("resi_area", "주거 공급면적", "units_small*area_small_m2+N(units_large)*N(area_large_m2)", "㎡")
    calc("comm_area", "근생 면적", "N(comm_area_py)*k_m2py", "㎡")
    calc("resi_share", "주거 비율",
         "IF(officetel=TRUE,0,IF(resi_area+comm_area>0,resi_area/(resi_area+comm_area),1))", "", "0.0000",
         "오피스텔은 주택 아님(0)")
    calc("exempt", "VAT 면세 비율(85㎡ 이하)",
         "IF(officetel=TRUE,0,IF(resi_area+comm_area>0,units_small*area_small_m2/(resi_area+comm_area),0))", "", "0.0000")
    calc("bldg_tax", "보존등기 취득세",
         "bldg_base*(resi_share*k_bldg_h+(1-resi_share)*IF(overcrowded_zone=TRUE,k_bldg_nc,k_bldg_n))", "억원")
    calc("school", "학교용지부담금",
         "IF(AND(N(units_small)+N(units_large)>=k_school_min,OR(NOT(officetel=TRUE),AND(N(area_large_m2)>40,N(area_large_m2)<=120))),"
         "resi_rev*k_school,0)", "억원", note="300세대 이상 공동주택(오피스텔은 전용 40㎡ 초과 120㎡ 이하만)")
    calc("hug_days", "분양보증 기간(일)", "MAX((m_comp+1-m_s0)*30.4167,0)", "일")
    csec("자금 스칼라")
    calc("trust", "담보신탁 수수료", "land_cost*N(trust_fee_pct)/100", "억원")
    calc("sb", "브릿지 선순위", "N(bridge_senior)", "억원")
    calc("b_term", "브릿지 기간", "MAX(m_start,1)", "개월", MO)
    calc("k_raw", "브릿지 All-in(기간)", "(N(bridge_rate_pct)/100+N(bridge_fee_pct)/100*12/b_term)*b_term/12", "", "0.0000",
         "(금리 + 수수료×12/기간) × 기간/12")
    calc("pf_fee", "본PF 취급수수료", "pf_a*N(pf_fee_pct)/100+N(pf_c)*N(pf_c_fee_pct)/100", "억원")
    calc("rate_a", "Tr.A 월 금리", "pf_rate_pct/100/12", "", "0.000000")
    calc("rate_b", "Tr.B 월 금리", "IF(ISBLANK(pf_b_rate_pct),pf_rate_pct,pf_b_rate_pct)/100/12", "", "0.000000")
    calc("rate_c", "Tr.C 월 금리", "N(pf_c_rate_pct)/100/12", "", "0.000000")
    calc("sweep", "본PF 중도 상환 비율", "MIN(MAX(N(pf_sweep_pct)/100,0),1)", "", "0.00%")
    calc("deferred", "시공사 분양불 총액", "constr*N(contractor_deferred_pct)/100", "억원")
    # Monthly 를 참조하는 스칼라는 Monthly 를 만든 뒤 채운다
    later = crow[0]
    crow[0] += 40

    # ───────────────────────── Monthly
    wm = wb.create_sheet("Monthly", 3)
    wm["A1"] = "월별 — 분양 대금 · 총투자비 · 자금 원장 (단위 억원)"
    wm["A1"].font = Font(bold=True, size=13)
    _head(wm, 2, ["항목", "구분", "합계", "단위"] + [None] * N, [34, 12, 12, 6])
    for j in range(N):
        wm.column_dimensions[CL(FIRST + j)].width = 9
    R: dict[str, int] = {}
    row = [3]

    def col(m):
        return CL(FIRST + m)

    def ref(key, m):
        return f"{col(m)}{R[key]}"

    def prev(key, m):
        return "0" if m == 0 else ref(key, m - 1)

    def rng(key):
        return f"Monthly!${col(0)}${R[key]}:${LASTC}${R[key]}"

    def line(key, label, fn, cat="", unit="억원", total=True, fmt=NUM, bold=False):
        r_ = row[0]
        assert R.setdefault(key, r_) == r_, key
        wm.cell(r_, 1, label)
        wm.cell(r_, 2, cat)
        wm.cell(r_, 4, unit)
        if total:
            wm.cell(r_, 3, f"=SUM({col(0)}{r_}:{LASTC}{r_})").number_format = fmt
        for m in range(N):
            c_ = wm.cell(r_, FIRST + m, "=" + fn(m, col(m)))
            c_.number_format = fmt
        if bold:
            for c_ in wm[r_]:
                c_.font = F_BOLD
        row[0] += 1

    def msec(text, keys=()):
        _section(wm, row[0], text, 4)
        row[0] += 1
        for i, k_ in enumerate(keys):      # 앞에서 뒤 행을 참조하는 구간은 행 번호를 미리 잡는다
            R[k_] = row[0] + i

    # 머리 줄
    R["m"] = row[0]
    wm.cell(row[0], 1, "월(0 = 토지 취득)").font = F_BOLD
    for m in range(N):
        wm.cell(row[0], FIRST + m, m).font = F_BOLD
    row[0] += 1
    line("date", "연월", lambda m, c: f"IF(ISNUMBER(start_date),EDATE(start_date,{c}${R['m']}),\"\")",
         unit="", total=False, fmt="yy-mm")
    line("year", "연차", lambda m, c: f"INT({c}${R['m']}/12)+1", unit="", total=False, fmt="0")
    line("live", "사업기간(청산월까지)", lambda m, c: f"IF({c}${R['m']}<=m_exit,1,0)", unit="", total=False, fmt="0")
    line("w", "표준공정률(기성 비율)",
         lambda m, c: (f"IF(AND({c}${R['m']}-m_start+1>=1,{c}${R['m']}-m_start+1<=m_C),"
                       f"IF(sc_in,INDEX(sc_tbl,m_C-9,{c}${R['m']}-m_start+1)/INDEX(sc_sum,m_C-9),1/m_C),0)"),
         unit="", fmt="0.0000")
    MM = lambda c: f"{c}${R['m']}"   # noqa: E731

    msec("공동주택 분양 대금")
    line("rate_r", "분양률(월)", lambda m, c: f"IF(AND({MM(c)}>=m_s0,{MM(c)}<m_s0+s_n,{MM(c)}<=m_exit),1/s_n,0)",
         unit="", fmt="0.0000")
    line("cum_r", "누적 분양률", lambda m, c: f"{prev('cum_r', m)}+{ref('rate_r', m)}", unit="", total=False, fmt="0.0000")


    line("dep_r", "계약금", lambda m, c: f"resi_rev*{ref('rate_r', m)}*p_dep")
    mid_keys = []
    for i in range(1, MAXMID + 1):
        k_ = f"mid_r{i}"
        mid_keys.append(k_)
        line(k_, f"중도금 {i}회",
             lambda m, c, i=i: (f"IF(AND({i}<=n_mid,{MM(c)}=due_r{i}),resi_rev*{ref('cum_r', m)}*p_mid/n_mid,"
                                f"IF(AND({i}<=n_mid,{MM(c)}>due_r{i}),resi_rev*{ref('rate_r', m)}*p_mid/n_mid,0))"))
    line("mid_r0", "중도금(회차 0이면 일괄)",
         lambda m, c: (f"IF(n_mid>0,0,IF({MM(c)}=due_r0,resi_rev*{ref('cum_r', m)}*p_mid,"
                       f"IF({MM(c)}>due_r0,resi_rev*{ref('rate_r', m)}*p_mid,0)))"))
    mid_keys.append("mid_r0")
    line("bal_r", "잔금", lambda m, c: (f"IF({MM(c)}=due_bal,resi_rev*{ref('cum_r', m)}*bal_pct,"
                                       f"IF({MM(c)}>due_bal,resi_rev*{ref('rate_r', m)}*bal_pct,0))"))
    line("coll_r", "공동주택 수금 합계",
         lambda m, c: f"SUM({c}{R['dep_r']}:{c}{R['bal_r']})", bold=True)

    msec("근생 분양 대금")
    line("rate_c", "분양률(월)", lambda m, c: f"IF(AND({MM(c)}>=m_c0,{MM(c)}<m_c0+m_cn,{MM(c)}<=m_exit),1/m_cn,0)",
         unit="", fmt="0.0000")
    line("cum_c", "누적 분양률", lambda m, c: f"{prev('cum_c', m)}+{ref('rate_c', m)}", unit="", total=False, fmt="0.0000")
    line("dep_c", "계약금", lambda m, c: f"comm_rev*{ref('rate_c', m)}*p_dep")
    line("mid_c", "중도금", lambda m, c: (f"IF(p_mid=0,0,IF({MM(c)}=due_c,comm_rev*{ref('cum_c', m)}*p_mid,"
                                        f"IF({MM(c)}>due_c,comm_rev*{ref('rate_c', m)}*p_mid,0)))"))
    line("bal_c", "잔금", lambda m, c: (f"IF({MM(c)}=due_bal,comm_rev*{ref('cum_c', m)}*bal_pct,"
                                       f"IF({MM(c)}>due_bal,comm_rev*{ref('rate_c', m)}*bal_pct,0))"))
    line("coll_c", "근생 수금 합계", lambda m, c: f"SUM({c}{R['dep_c']}:{c}{R['bal_c']})", bold=True)
    line("coll_o", "비주거 분양수입(근생과 같은 일정)",
         lambda m, c: (f"N(other_sale_rev)*({ref('rate_c', m)}*p_dep"
                       f"+IF({MM(c)}=due_c,{ref('cum_c', m)},IF({MM(c)}>due_c,{ref('rate_c', m)},0))*p_mid"
                       f"+IF({MM(c)}=due_bal,{ref('cum_c', m)},IF({MM(c)}>due_bal,{ref('rate_c', m)},0))*bal_pct)"))
    line("inflow", "분양 수입 합계",
         lambda m, c: (f"{ref('coll_r', m)}+{ref('coll_c', m)}+{ref('coll_o', m)}+IF({MM(c)}=due_bal,N(balcony_rev),0)"
                       f"+IF({MM(c)}=m_exit,unsold_rev+N(rental_sale_rev),0)"), bold=True)
    line("mid_cum", "중도금 누적(대출 잔액)",
         lambda m, c: (f"{prev('mid_cum', m)}+" + "+".join(ref(k, m) for k in mid_keys) + f"+{ref('mid_c', m)}"),
         total=False)

    msec("보유세(6/1 기준) 계산")
    line("tax_on", "과세기준월(6월·준공 전)",
         lambda m, c: (f"IF(AND(ISNUMBER(start_date),N(land_price_krw_m2)>0,{MM(c)}<=m_comp),"
                       f"IF(MONTH(EDATE(start_date,{MM(c)}))=6,1,0),0)"), unit="", total=False, fmt="0")
    line("land_val", "토지 공시가액(백만원)",
         lambda m, c: (f"IF({ref('tax_on', m)}=1,site_area_m2*land_price_krw_m2*"
                       f"(1+N(land_price_growth_pct)/100)^({MM(c)}/12)/1E6,0)"), unit="백만원", total=False)
    line("prop_base", "재산세 본세(백만원)",
         lambda m, c: (f"IF({ref('tax_on', m)}=1,IF(AND({MM(c)}>=m_permit,NOT(officetel=TRUE)),{ref('land_val', m)}*k_prop_fair*k_prop_sep,"
                       f"{BR(ref('land_val', m) + '*k_prop_fair', 't_psep')}),0)"), unit="백만원")
    line("prop_ass", "토지 재산세 등 부과(억원)",
         lambda m, c: (f"IF({ref('tax_on', m)}=1,({ref('prop_base', m)}+{ref('land_val', m)}*k_prop_fair*k_prop_urban"
                       f"+{ref('prop_base', m)}*k_prop_edu)/100,0)"))
    line("crt_base", "종부세 과세표준(백만원)",
         lambda m, c: (f"IF(AND({ref('tax_on', m)}=1,OR({MM(c)}<m_permit,officetel=TRUE)),"
                       f"MAX(({ref('land_val', m)}-k_crt_ded)*k_crt_fair,0),0)"), unit="백만원")
    line("crt_ass", "토지 종부세 부과(억원)",
         lambda m, c: (f"IF({ref('crt_base', m)}>0,MAX({BR(ref('crt_base', m), 't_crt')}-"
                       f"{BR(ref('crt_base', m) + '*k_prop_fair', 't_psep')},0)*(1+k_crt_rural)/100,0)"))

    def paid_after(ass_key, lag):
        def fn(m, c):
            last = (f"IF({MM(c)}=m_exit,SUMPRODUCT((Monthly!${col(0)}${R['m']}:${LASTC}${R['m']}>=m_exit-{lag})*"
                    f"(Monthly!${col(0)}${R['m']}:${LASTC}${R['m']}<=m_exit)*"
                    f"Monthly!${col(0)}${R[ass_key]}:${LASTC}${R[ass_key]}),")
            normal = ref(ass_key, m - lag) if m >= lag else "0"
            return f"IF({MM(c)}>m_exit,0,{last}{normal}))"
        return fn

    msec("총투자비(월별 집행)")
    cost_top = row[0]
    C1, C2, C3, C4, C5 = "토지비 등", "공사비", "용역비 및 부대비용", "제세공과금", "판매비 및 관리비"
    at0 = lambda v: (lambda m, c: f"IF({MM(c)}=0,{v},0)")          # noqa: E731
    at = lambda mm, v: (lambda m, c: f"IF({MM(c)}={mm},{v},0)")    # noqa: E731
    line("c_land", "토지비",
         lambda m, c: (f"IF({MM(c)}=0,land_cost*l_dep,0)+IF({MM(c)}=m_lmid,land_cost*l_mid,0)"
                       f"+IF({MM(c)}=m_lbal,land_cost*(1-l_dep-l_mid),0)"), C1)
    line("c_lmisc", "토지취득 부대비용", at("m_lbal", "land_cost*k_land_misc"), C1)
    line("c_acq", "취득세 등", at("m_lbal", "land_cost*acq_tax_pct/100*(1-N(acq_tax_relief_pct)/100)"), C1)
    line("c_lreg", "등기 법무사 보수", at("m_lbal", f"{BR('land_cost*100', 't_reg')}/100"), C1)
    line("c_pfv", "PFV 설립비",
         at0(f"(eq_total*100*k_reg_lic*(1+k_edu_reg)+{BR('eq_total*100', 't_corp')})/100"), C1)
    pre = lambda nm_: (lambda m, c: f"IF({MM(c)}<=MAX(m_start-1,0),N({nm_})/MAX(m_start,1),0)")          # noqa: E731
    during = lambda nm_: (lambda m, c: (f"IF(AND({MM(c)}>=m_start,{MM(c)}<=m_comp),"                      # noqa: E731
                                        f"N({nm_})/(m_comp-m_start+1),0)"))
    line("c_comp", "보상비", pre("compensation_cost"), C1)
    line("c_evict", "명도·이주비", pre("eviction_cost"), C1)
    line("c_demol", "철거공사비", pre("demolition_cost"), C2)
    line("c_con", "공사비", lambda m, c: f"constr*{ref('w', m)}", C2)
    line("c_cont", "공사 예비비", lambda m, c: f"cont*{ref('w', m)}", C2)
    line("c_esc", "공사비 물가상승분",
         lambda m, c: f"(constr+cont)*{ref('w', m)}*((1+N(cost_escalation_pct)/100)^({MM(c)}/12)-1)", C2)
    line("c_design", "설계비",
         lambda m, c: (f"IF(m_start>0,IF({MM(c)}<m_start,design*0.7/m_start,0),IF({MM(c)}=0,design*0.7,0))"
                       f"+IF(AND({MM(c)}>=m_start,{MM(c)}<=m_comp),design*0.3/(m_comp-m_start+1),0)"), C3)
    line("c_permit", "인허가·영향평가",
         lambda m, c: f"IF({MM(c)}<=MAX(m_permit-1,0),N(permit_cost)/(MAX(m_permit-1,0)+1),0)", C3)
    imp_keys = []
    for nm_, lab_ in pfv_dev.IMPACTS:
        k_ = "c_" + nm_
        imp_keys.append(k_)
        line(k_, lab_,
             lambda m, c, nm_=nm_: (f"IF(ISBLANK(impact_deposit_pct),IF({MM(c)}<=MAX(m_permit-1,0),"
                                    f"N({nm_})/(MAX(m_permit-1,0)+1),0),IF({MM(c)}=0,N({nm_})*impact_deposit_pct/100,0)"
                                    f"+IF({MM(c)}=MIN(m_permit,m_exit),N({nm_})*(1-impact_deposit_pct/100),0))"), C3)
    line("c_other", "기타 사업비(항목 미상)", during("other_dev_cost"), C3)
    line("c_nadj", "고시 총지출 맞춤 감액", during("notice_adj_cost"), C3)
    line("c_cm", "CM·사업관리 용역",
         lambda m, c: f"IF(AND({MM(c)}>=m_start,{MM(c)}<=m_comp),N(cm_cost)/(m_comp-m_start+1),0)", C3)
    line("c_adv", "사업타당성·법률 자문",
         lambda m, c: f"IF({MM(c)}=0,N(advisory_cost)/2,0)+IF({MM(c)}=m_start,N(advisory_cost)/2,0)", C3)
    line("c_appr", "감정평가", at0(f"{BR('land_cost*100', 't_appr')}/100"), C3)
    line("c_art", "미술작품 설치비", at("m_comp", "N(art_cost)"), C3)
    line("c_amc", "AMC 매입보수",
         lambda m, c: f"IF({MM(c)}=0,amc/2,0)+IF({MM(c)}=m_start,amc/2,0)", C3)
    line("c_levy", "각종 부담금", at("m_start", "N(levies)"), C4)
    line("c_public", "공공기여(기부채납) 비용", during("public_contribution_cost"), C4)
    line("c_util", "인입공사분담금", at("m_comp", "gfa_abv_py*k_utility/1E8"), C4)
    for nm_, lab_, w_ in pfv_dev.LEVIES:
        line("c_" + nm_, lab_, at("m_comp" if w_ == "comp" else "m_lbal", f"N({nm_})"), C4)
    line("c_school", "학교용지부담금",
         lambda m, c: f"IF(SUM({rng('coll_r')})=0,0,school*{ref('coll_r', m)}/SUM({rng('coll_r')}))", C4)
    line("c_prop", "토지 재산세", paid_after("prop_ass", 3), C4)
    line("c_crt", "토지 종부세", paid_after("crt_ass", 6), C4)
    line("c_btax", "보존등기 취득세", at("m_comp", "bldg_tax"), C4)
    line("c_breg", "보존등기 법무사 보수", at("m_comp", f"{BR('bldg_base*100', 't_reg')}/100"), C4)
    line("c_ad", "광고선전비",
         lambda m, c: f"IF(AND({MM(c)}>=m_s0,{MM(c)}<=s_end),revenue*N(ad_pct)/100/(s_end-m_s0+1),0)", C5)
    line("c_agency", "분양대행 수수료",
         lambda m, c: (f"IF(SUM({rng('rate_r')})=0,0,resi_rev*N(agency_pct)/100*{ref('rate_r', m)}"
                       f"/SUM({rng('rate_r')}))"), C5)
    line("c_mh", "M/H 건설·운영",
         lambda m, c: f"IF(AND({MM(c)}>=m_s0,{MM(c)}<=s_end),N(mh_cost)/(s_end-m_s0+1),0)", C5)
    line("c_hug", "분양보증 수수료", at("MIN(m_s0,m_exit)", "hug"), C5)
    line("c_midint", "중도금 이자",
         lambda m, c: (f"IF({MM(c)}<=m_comp,({prev('mid_cum', m)}+{ref('mid_cum', m)})/2"
                       f"*N(mid_loan_rate_pct)/100/12,0)"), C5)
    line("c_admin", "관리운영비", lambda m, c: f"IF({MM(c)}<=m_exit,N(admin_monthly),0)", C5)
    line("c_mtrust", "관리형토지신탁 수수료",
         lambda m, c: (f"IF(AND({MM(c)}>=m_start,{MM(c)}<=m_exit),"
                       f"revenue*N(mgmt_trust_fee_pct)/100/(m_exit-m_start+1),0)"), C5)
    line("c_movein", "입주관리비", at("m_comp", "N(move_in_cost)"), C5)
    taxable = ["c_design", "c_permit", "c_adv", "c_amc", "c_art", "c_util", "c_ad", "c_agency", "c_mh", "c_hug",
               "c_admin", "c_breg", "c_movein", "c_cm"] + imp_keys
    line("c_vat", "매입 VAT 불공제",
         lambda m, c: "(" + "+".join(ref(k, m) for k in taxable) + ")*k_vat*exempt", C4)
    cost_bot = row[0] - 1
    line("cost", "총투자비(금융비 제외) 합계", lambda m, c: f"SUM({c}{cost_top}:{c}{cost_bot})", bold=True)

    msec("자금 원장", ["relief", "pay_contr", "paid_contr", "bal_a_open", "int_a", "bal_b_open", "int_b", "bal_c_open", "int_c", "undrawn", "fixed",
                     "cash_bs", "repay", "rep_a", "rep_b", "cash_pre", "need", "draw_b", "cum_b", "extra_eq", "bal_a_end", "bal_b_end",
                     "bal_c_end", "cash_end"])
    line("relief", "시공사 분양불(PFV 미지급 공사비)",
         lambda m, c: f"IF(deferred>0,{ref('c_con', m)}*N(contractor_deferred_pct)/100,0)")
    line("pay_contr", "분양대금 → 시공사 지급",
         lambda m, c: (f"IF(AND(deferred>0,{ref('inflow', m)}>0),MIN({ref('inflow', m)},"
                       f"MAX(deferred-{prev('paid_contr', m)},0)),0)"))
    line("paid_contr", "시공사 지급 누계", lambda m, c: f"{prev('paid_contr', m)}+{ref('pay_contr', m)}", total=False)
    line("bal_a_open", "Tr.A 기초 잔액(착공월 인출 포함)",
         lambda m, c: f"IF({MM(c)}>m_exit,0,{prev('bal_a_end', m) if m else '0'}+IF({MM(c)}=m_start,pf_a,0))",
         total=False)
    line("int_a", "Tr.A 이자", lambda m, c: f"{ref('bal_a_open', m)}*rate_a")
    line("bal_b_open", "Tr.B 기초 잔액", lambda m, c: f"IF({MM(c)}>m_exit,0,{prev('bal_b_end', m) if m else '0'})",
         total=False)
    line("int_b", "Tr.B 이자", lambda m, c: f"{ref('bal_b_open', m)}*rate_b")
    line("bal_c_open", "Tr.C 기초 잔액(착공월 인출 포함)",
         lambda m, c: f"IF({MM(c)}>m_exit,0,{prev('bal_c_end', m) if m else '0'}+IF({MM(c)}=m_start,N(pf_c),0))", total=False)
    line("int_c", "Tr.C 이자", lambda m, c: f"{ref('bal_c_open', m)}*rate_c")
    line("undrawn", "Tr.B 미인출수수료",
         lambda m, c: (f"IF(AND({MM(c)}>=m_start,{MM(c)}<=m_comp,NOT(ISBLANK(pf_b_limit))),"
                       f"MAX(pf_b_limit-{prev('cum_b', m)},0)*N(pf_b_undrawn_fee_pct)/100/12,0)"))
    line("fixed", "출자·브릿지·PF 인출 등(고정)",
         lambda m, c: (f"IF({MM(c)}=0,eq_total+sb+sub-bridge_int-trust,0)"
                       f"+IF({MM(c)}=m_start,pf_a+N(pf_c)-pf_fee-(sb+sub),0)"))
    line("cash_bs", "대출 상환 전 현금",
         lambda m, c: (f"IF({MM(c)}>m_exit,0,{prev('cash_end', m)}+{ref('fixed', m)}+{ref('inflow', m)}"
                       f"-{ref('pay_contr', m)}-({ref('cost', m)}-{ref('relief', m)})-{ref('int_a', m)}"
                       f"-{ref('int_b', m)}-{ref('int_c', m)}-{ref('undrawn', m)})"), total=False)
    line("repay", "대출 상환(분양대금 중도 상환 + 청산)",
         lambda m, c: (f"IF({MM(c)}=m_exit,{ref('bal_a_open', m)}+{ref('bal_b_open', m)}+{ref('bal_c_open', m)},"
                       f"IF(AND(sweep>0,{MM(c)}>=m_start,{MM(c)}<m_exit),MAX(0,MIN({ref('cash_bs', m)},"
                       f"sweep*({ref('inflow', m)}-{ref('pay_contr', m)}),"
                       f"{ref('bal_a_open', m)}+{ref('bal_b_open', m)}+{ref('bal_c_open', m)})),0))"))
    line("rep_a", "└ Tr.A 상환", lambda m, c: f"MIN({ref('repay', m)},{ref('bal_a_open', m)})")
    line("rep_b", "└ Tr.B 상환", lambda m, c: f"MIN({ref('repay', m)}-{ref('rep_a', m)},{ref('bal_b_open', m)})")
    line("cash_pre", "인출 전 현금",
         lambda m, c: f"IF({MM(c)}>m_exit,0,{ref('cash_bs', m)}-{ref('repay', m)})", total=False)
    line("need", "부족액", lambda m, c: f"IF({ref('cash_pre', m)}<-1E-12,-{ref('cash_pre', m)},0)")
    line("draw_b", "Tr.B 인출",
         lambda m, c: (f"IF(AND({MM(c)}>=m_start,OR({MM(c)}<m_exit,{MM(c)}<=m_comp)),IF(ISBLANK(pf_b_limit),{ref('need', m)},"
                       f"MIN({ref('need', m)},MAX(pf_b_limit-{prev('cum_b', m)},0))),0)"))
    line("cum_b", "Tr.B 인출 누계", lambda m, c: f"{prev('cum_b', m)}+{ref('draw_b', m)}", total=False)
    line("extra_eq", "추가 출자(Tr.B로 못 메운 부족)",
         lambda m, c: f"IF({ref('need', m)}-{ref('draw_b', m)}>1E-12,{ref('need', m)}-{ref('draw_b', m)},0)")
    line("bal_a_end", "Tr.A 기말 잔액", lambda m, c: f"IF({MM(c)}>=m_exit,0,{ref('bal_a_open', m)}-{ref('rep_a', m)})", total=False)
    line("bal_b_end", "Tr.B 기말 잔액",
         lambda m, c: f"IF({MM(c)}>=m_exit,0,{ref('bal_b_open', m)}-{ref('rep_b', m)}+{ref('draw_b', m)})", total=False)
    line("bal_c_end", "Tr.C 기말 잔액",
         lambda m, c: (f"IF({MM(c)}>=m_exit,0,{ref('bal_c_open', m)}-({ref('repay', m)}-{ref('rep_a', m)}-{ref('rep_b', m)}))"), total=False)
    line("cash_end", "기말 현금(청산월은 배분 전)",
         lambda m, c: f"IF({MM(c)}>m_exit,0,{ref('cash_pre', m)}+{ref('draw_b', m)}+{ref('extra_eq', m)})",
         total=False, bold=True)

    msec("수익률용 현금흐름")
    line("fcff", "사업 FCFF(금융 전)", lambda m, c: f"IF({MM(c)}>m_exit,0,{ref('inflow', m)}-{ref('cost', m)})", bold=True)
    line("eq_in", "자기자본 투입", lambda m, c: f"IF({MM(c)}=0,eq_total,0)+{ref('extra_eq', m)}")
    line("eq_out", "청산 배분(원금+이익)", lambda m, c: f"IF({MM(c)}=m_exit,eq_principal+eq_profit,0)")
    line("eq_cf", "자기자본 현금흐름", lambda m, c: f"{ref('eq_out', m)}-{ref('eq_in', m)}", bold=True)
    for h in ("a", "b", "c"):
        line(f"cf_{h}", f"출자자 {h.upper()} 현금흐름",
             lambda m, c, h=h: (f"IF(eq_total=0,0,-{ref('eq_in', m)}*w_{h}"
                                f"+IF({MM(c)}=m_exit,eq_principal*w_{h}+IF(pref_tot>0,pref_pay*pref_{h}/pref_tot,0)"
                                f"+pref_resid*sh_{h}/100,0))"))
    wm.freeze_panes = wm.cell(3, FIRST)

    # ───────────────────────── Calc (Monthly 참조 스칼라)
    crow[0] = later
    csec("Monthly 를 쓰는 스칼라")
    calc("esc_total", "공사비 물가상승분 합계", f"Monthly!$C${R['c_esc']}", "억원")
    calc("amc_base", "AMC 산정 기준(AMC·VAT 불공제 제외 사업비)",
         f"SUM(Monthly!$C${cost_top}:$C${R['c_amc'] - 1})+SUM(Monthly!$C${R['c_amc'] + 1}:$C${R['c_vat'] - 1})", "억원",
         note="AMC 자신과 VAT 불공제를 뺀 사업비(순환참조 없이)")
    calc("amc", "AMC 매입보수", "IF(N(amc_fee_pct)<100,amc_base*N(amc_fee_pct)/100/(1-N(amc_fee_pct)/100),0)", "억원",
         note="보수가 자기 자신을 포함 → 닫힌 식 base×p/(1−p)")
    calc("guar_base", "분양보증 대상(공동주택 계약금+중도금)",
         f"SUM(Monthly!$C${R['dep_r']}:$C${R[mid_keys[-1]]})", "억원")
    calc("hug", "분양보증 수수료",
         "guar_base*((1-bldg_ratio)*k_hug_land+bldg_ratio*k_hug_bldg)*hug_days/365", "억원")
    calc("phase1", "착공 전 사업비 + 신탁",
         f"SUMPRODUCT((Monthly!${col(0)}${R['m']}:${LASTC}${R['m']}<m_start)*{rng('cost')})+trust", "억원")
    calc("sub", "브릿지 후순위(부족분)", "IF(k_raw<1,MAX((phase1+sb*k_raw-eq_total-sb)/(1-k_raw),0),0)", "억원",
         note="(착공 전 비용 + 선순위 이자 − 자기자본 − 선순위) ÷ (1 − All-in)")
    calc("bridge_int", "브릿지 이자·수수료(선취)", "IF(sb+sub=0,0,(sb+sub)*k_raw)", "억원")
    fin_ = f"trust+bridge_int+pf_fee+SUM({rng('int_a')})+SUM({rng('int_b')})+SUM({rng('int_c')})+SUM({rng('undrawn')})"
    calc("pre_tax", "세전이익(백만원)", f"(revenue-SUM({rng('cost')})-({fin_}))*100", "백만원",
         note="총 분양수입 − 총투자비(금융비 포함)")
    calc("pay_r", "배당 비율(배당가능이익 대비)", "IF(ISBLANK(dividend_payout_pct),100,dividend_payout_pct)/100", "", "0.0000")
    calc("ded_c", "배당소득공제 계수", "IF(pay_r>=k_min_pay-1E-12,pay_r/(1+k_reserve),0)", "", "0.000000",
         "90% 이상 배당이면 배당 비율 ÷ (1 + 이익준비금), 아니면 0")
    cands = [f"((1-ded_c)*pre_tax+(1+k_local_cit)*ded_c*(INDEX(t_cit,{i},2)-INDEX(t_cit,{i},3)*INDEX(t_cit,{i},1)))"
             f"/(1-(1+k_local_cit)*ded_c*INDEX(t_cit,{i},3))" for i in range(1, len(krtax._CIT) + 1)]
    calc("cit_base", "법인세 과세표준(배당소득공제 후, 백만원)", f"IF(pre_tax<=0,0,MAX({','.join(cands)}))", "백만원",
         note="과세표준 = 세전 − 배당, 배당 = 비율 × (세전 − 법인세) ÷ 1.1 — 구간별 닫힌 식 중 가장 큰 값")
    calc("cit", "법인세 등(지방소득세 포함)",
         f"IF(cit_base<=0,0,{BR('cit_base', 't_cit')}*(1+k_local_cit))/100", "억원",
         note="세전이익 − PFV 배당소득공제(법인세법 제51조의2)")
    calc("cash_x", "청산월 기말 현금", f"INDEX({rng('cash_end')},1,m_exit+1)", "억원")
    calc("shortfall", "추가 출자 합계", f"SUM({rng('extra_eq')})", "억원")
    calc("dist", "배분 가능액(법인세 후)", "cash_x-cit", "억원")
    calc("eq_principal", "자기자본 원금 반환", "MIN(eq_total+shortfall,MAX(dist,0))", "억원")
    calc("eq_profit", "시행이익 배분", "dist-eq_principal", "억원")
    calc("sh_fallback", "이익배분 비율 대신 출자 비율 사용",
         "OR(AND(N(equity)>0,ISBLANK(profit_share_a)),AND(N(equity_b)>0,ISBLANK(profit_share_b)),"
         "AND(N(equity_c)>0,ISBLANK(profit_share_c)),"
         "ABS(IF(N(equity)>0,N(profit_share_a),0)+IF(N(equity_b)>0,N(profit_share_b),0)"
         "+IF(N(equity_c)>0,N(profit_share_c),0)-100)>1E-6)", "", "General")
    for h, e_nm, s_nm in (("a", "equity", "profit_share_a"), ("b", "equity_b", "profit_share_b"),
                          ("c", "equity_c", "profit_share_c")):
        calc(f"w_{h}", f"출자자 {h.upper()} 출자 비율", f"IF(eq_total=0,0,N({e_nm})/eq_total)", "", "0.0000")
        calc(f"sh_{h}", f"출자자 {h.upper()} 이익배분(%)",
             f"IF(N({e_nm})=0,0,IF(sh_fallback,w_{h}*100,N({s_nm})))", "%", PCT)
        calc(f"pref_{h}", f"출자자 {h.upper()} 우선배당 약정액", f"N({e_nm})*N(pref_rate_{h})/100*m_exit/12", "억원",
             note="출자액 × 우선배당률 × 사업기간(연, 단리)")
    calc("pref_tot", "우선배당 약정 합계", "pref_a+pref_b+pref_c", "억원")
    calc("pref_pay", "우선배당 지급", "MIN(pref_tot,MAX(eq_profit,0))", "억원", note="이익이 모자라면 우선배당끼리 비례")
    calc("pref_resid", "우선배당 뒤 남는 이익", "eq_profit-pref_pay", "억원", note="이익배분 비율로 나눔")

    # ───────────────────────── Results
    ws = wb.create_sheet("Results", 0)
    ws.sheet_properties.tabColor = DARK
    ws["A1"] = f"사업수지 결과 — {title}".strip(" —")
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = ("모든 값은 Inputs 시트 가정에서 수식으로 계산됩니다. '엔진 값'은 프로그램이 이 파일을 만든 시점의 "
                "파이썬 계산값이고, 가정을 바꾸면 차이가 생기는 게 정상입니다. 바꾸지 않았는데 차이가 있으면 오류입니다.")
    ws["A2"].font = F_NOTE
    _head(ws, 3, ["항목", "값", "단위", "엔진 값", "차이"], [34, 16, 8, 14, 12])
    rr = [4]
    G = "IF(n_missing>0,\"\","        # 필수 입력이 비면 결과를 비움

    def out(label, formula, unit="억원", engine=None, fmt=NUM, bold=False):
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
        rr[0] += 1
        return r_

    def rsec(text):
        _section(ws, rr[0], text, 5)
        rr[0] += 1

    E = res or {}
    cats = E.get("cats", {})
    cat_sum = lambda nm: sum(v for _, v in cats.get(nm, [])) if res else None   # noqa: E731
    ws.cell(rr[0], 1, "빈 필수 입력")
    ws.cell(rr[0], 2, "=n_missing")
    ws.cell(rr[0], 3, "개")
    rr[0] += 1
    rsec("면적·수입")
    out("연면적(지상+지하)", "gfa_tot", "㎡", E.get("gfa_total_m2"))
    out("지상 연면적", "gfa_abv", "㎡", E.get("gfa_above_m2"))
    out("공동주택 분양수입(VAT 차감)", "resi_rev", engine=(E.get("rv") or {}).get("resi_rev"))
    out("근생 분양수입(VAT 차감)", "comm_rev", engine=(E.get("rv") or {}).get("comm_rev"))
    out("비주거 분양수입", "N(other_sale_rev)", engine=(E.get("rv") or {}).get("other_rev"))
    out("임대주택 매각 수입", "N(rental_sale_rev)", engine=(E.get("rv") or {}).get("rental_rev"))
    out("미분양분 할인매각", "unsold_rev", engine=(E.get("rv") or {}).get("unsold_rev"))
    out("총 분양수입", "revenue", engine=E.get("revenue"), bold=True)
    rsec("총투자비")
    cat_rng = f"Monthly!$B${cost_top}:$B${cost_bot}"
    tot_rng = f"Monthly!$C${cost_top}:$C${cost_bot}"
    for nm in (C1, C2, C3, C4, C5):
        out(nm, f"SUMIF({cat_rng},\"{nm}\",{tot_rng})", engine=cat_sum(nm))
    fin = f"trust+bridge_int+pf_fee+SUM({rng('int_a')})+SUM({rng('int_b')})+SUM({rng('int_c')})+SUM({rng('undrawn')})"
    out("금융비용", fin, engine=E.get("finance"))
    tdc_r = out("총투자비(TDC)", f"SUM({rng('cost')})+{fin}", engine=E.get("tdc"), bold=True)
    out("법인세 등", "cit", engine=E.get("corp_tax"))
    rsec("수익성")
    profit_r = out("사업이익", f"revenue-B{tdc_r}-cit", engine=E.get("profit"), bold=True)
    out("매출 대비 이익률", f"B{profit_r}/revenue*100", "%", E.get("margin_pct"), PCT)
    out("원가 대비 이익률", f"B{profit_r}/B{tdc_r}*100", "%", E.get("margin_on_cost_pct"), PCT)
    irr = lambda rg: f"IFERROR(((1+IRR({rg},0.01))^12-1)*100,\"\")"   # noqa: E731
    out("프로젝트 IRR(연)", irr(rng("fcff")), "%", E.get("project_irr_pct"), PCT)
    out("자기자본 IRR(연)", irr(rng("eq_cf")), "%", E.get("equity_irr_pct"), PCT, bold=True)
    out("자기자본 배수", f"SUMIF({rng('eq_cf')},\">0\")/-SUMIF({rng('eq_cf')},\"<0\")", "배",
        E.get("equity_multiple"), "0.000")
    rsec("자금조달")
    out("자기자본", "eq_total", engine=E.get("equity"))
    out("추가 출자(부족분)", "shortfall", engine=E.get("shortfall_total"))
    out("월 최대 자금 부족", f"MAX({rng('extra_eq')})", engine=E.get("peak_shortfall"))
    out("브릿지 선순위", "sb", engine=E.get("bridge_senior"))
    out("브릿지 후순위", "sub", engine=E.get("bridge_sub"))
    out("본PF Tr.A", "pf_a", engine=E.get("pf_a"))
    out("본PF Tr.B 인출 합계", f"SUM({rng('draw_b')})", engine=E.get("pf_b_total"))
    out("본PF Tr.C", "N(pf_c)", engine=E.get("pf_c"))
    out("시공사 분양불", "deferred", engine=E.get("deferred"))
    rsec("출자자별")
    for i, h in enumerate(("a", "b", "c")):
        er = (E.get("eq_rows") or [])
        row_e = next((x for x in er if x["name"] == f"출자자 {h.upper()}"), None)
        out(f"출자자 {h.upper()} 이익배분(%)", f"sh_{h}", "%", row_e and row_e["profit_share"], PCT)
        if row_e and row_e.get("pref_rate_pct"):
            out(f"출자자 {h.upper()} 우선배당", f"IF(pref_tot>0,pref_pay*pref_{h}/pref_tot,0)", engine=row_e["pref_paid"])
        out(f"출자자 {h.upper()} IRR(연)", f"IF(w_{h}=0,\"\",{irr(rng('cf_' + h))})", "%",
            row_e and row_e["irr_pct"], PCT)
    rsec("검산(0 이어야 정상)")
    sources = (f"eq_total+shortfall+sb+sub+pf_a+N(pf_c)+SUM({rng('draw_b')})+SUM({rng('inflow')})")
    uses = (f"SUM({rng('cost')})-SUM({rng('relief')})+SUM({rng('pay_contr')})+{fin}+(sb+sub)"
            f"+SUM({rng('repay')})+cit+eq_principal+eq_profit")
    out("자금원천 − 자금사용", f"({sources})-({uses})", engine=0.0, fmt="0.000000")
    out("공사비 기성 합계 − 공사비", f"SUM({rng('c_con')})-constr", engine=0.0, fmt="0.000000")
    out("시공사 분양불 미지급액", f"deferred-SUM({rng('pay_contr')})", engine=E.get("checks", {}).get("시공사 분양불 미지급액"),
        fmt="0.000000")
    out("잔금+계약금+중도금 비율 − 100%", "(p_dep+p_mid+bal_pct-1)*100", "%p", 0.0, "0.000000")
    rsec("연도별 현금흐름")
    ws.cell(rr[0], 1, "연차").font = F_BOLD
    for j, h in enumerate(["분양수입", "사업비", "금융비용", "순현금흐름"], 2):
        ws.cell(rr[0], j, h).font = F_BOLD
    rr[0] += 1
    yr = rng("year")
    fin_rows = ["int_a", "int_b", "int_c", "undrawn"]
    for y in range(1, (N + 11) // 12 + 1):
        r_ = rr[0]
        ws.cell(r_, 1, f"{y}년차")
        f_fin = ("+".join(f"SUMIF({yr},{y},{rng(k)})" for k in fin_rows)
                 + f"+IF({y}=1,bridge_int+trust,0)+IF(INT(m_start/12)+1={y},pf_fee,0)")
        ws.cell(r_, 2, f"=SUMIF({yr},{y},{rng('inflow')})").number_format = NUM
        ws.cell(r_, 3, f"=-SUMIF({yr},{y},{rng('cost')})").number_format = NUM
        ws.cell(r_, 4, f"=-({f_fin})").number_format = NUM
        ws.cell(r_, 5, f"=SUMIF({yr},{y},{rng('fcff')})+D{r_}").number_format = NUM
        rr[0] += 1
    for wsx in (ws, wi, wc):
        wsx.freeze_panes = "A4" if wsx is not wc else "A3"
    wb.move_sheet("RefTables", offset=wb.sheetnames.index("Monthly") - wb.sheetnames.index("RefTables"))
    wb.active = 0
    wb.calculation.fullCalcOnLoad = True
    return ["Results", "Inputs", "Calc", "Monthly", "RefTables"]
