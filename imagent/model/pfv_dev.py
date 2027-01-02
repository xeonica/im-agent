"""개발 PFV 월별 사업수지 엔진 — 올려 주신 개발 엑셀 3개의 계산 순서를 옮긴 것.

  주택개발(공동주택+근생 분양) · 데이터센터 개발(준공 후 MW당 매각) · 성수 오피스 개발(준공 후 NOI÷Cap 매각)
  세 엑셀은 같은 뼈대(A&R → 총투자비 → 현금흐름 → 재원조달 → 배당 → 민감도)를 쓰고 수익 부분만 다르다.
  여기서도 하나의 엔진에 수익 방식(kind)만 바꿔 끼운다.

월 0 = 토지 취득·PFV 설립(엑셀의 Est). 착공 = months_to_start, 준공 = 착공 + 공사기간 − 1, 청산 = 준공 + n.

총투자비(엑셀 '총투자비' 시트 순서)
  1 토지비 등   : 토지비, 토지취득 부대비용(0.1%), 취득세(감면 반영), 등기 법무사 보수, PFV 설립비
  2 공사비      : 연면적 × 평당 공사비, 표준공정률(S-curve)로 월별 기성. 예비비는 공사비 비율
  3 용역비 등   : 설계(용적률 연면적 × 평당), 인허가·영향평가(인허가 기간 균등), 자문, AMC 매입보수, 감정평가
  4 제세공과금  : 부담금, 인입공사분담금, 학교용지부담금(주택), 토지 보유세(6/1 기준·9월/12월 납부),
                  건물 보존등기 취득세(준공), 매입 VAT 불공제분(주택 면세분)
  5 판매·관리비 : 광고·분양대행·M/H·분양보증·중도금 이자(주택), 관리운영비(월), 매각수수료(DC·오피스)
  6 금융비용    : 담보신탁, 브릿지 선·후순위(인출 시 이자 선취), 본PF Tr.A(착공 일시 인출), Tr.B(부족분 Capital-call)

자금(엑셀 '현금흐름'·'재원조달')
  - Phase1(토지~착공 전): 자기자본 + 브릿지 선순위(입력) + 브릿지 후순위(부족분 자동 산정, 이자 선취 포함)
  - 착공: 본PF Tr.A 인출 → 브릿지 상환. 이후 월별 부족분은 Tr.B 인출(한도 입력 시 한도까지, 넘으면 자금 부족으로 기록)
  - 주택: 시공사 분양불 — 공사비 중 일정 비율은 분양대금으로 먼저 지급(엑셀 '시공사 공사비 충당')
  - 오피스: 준공 시 선순위(Senior) 대출로 본PF 차환(선택)
  - 분양대금 중도 상환(선택, 주택): 매월 분양대금(분양불 제외)의 pf_sweep_pct% 를 그달 남은 현금 안에서 Tr.A → B → C 순으로 상환
  - 청산: 대출 만기 일시 상환 → 법인세(세전이익 − PFV 배당소득공제) → 자기자본 원금 → 시행이익 배분(출자자별 이익배분 비율)
금액 억원, 면적 ㎡·평, 단가 만원/평, 요율 %
"""
from __future__ import annotations

import datetime as dt

from . import krtax, scurve
from .finance import irr, annualize_monthly

M2_PER_PY = 3.305785
MIL = 100.0            # 억원 → 백만원


# 영향평가 5종(입력 이름, 표시 이름) — 환경영향평가법·도시교통정비 촉진법·자연재해대책법·지하안전법·교육환경보호법
# 선택 부담금(억원, 입력할 때만 줄 생김): (입력 이름, 표 이름, 지급 시점 "comp"=준공 월·"land"=토지 잔금월). VAT 없음.
LEVIES = (("dev_charge", "개발부담금", "comp"), ("water_levy", "상하수도 원인자부담금", "comp"),
          ("housing_bond_cost", "국민주택채권 매입 할인비용", "land"))
IMPACTS = (("impact_env_cost", "환경영향평가"), ("impact_traffic_cost", "교통영향평가"),
           ("impact_disaster_cost", "재해영향평가"), ("impact_underground_cost", "지하안전영향평가"),
           ("impact_edu_cost", "교육환경영향평가"))


def middle_months(v) -> list[int]:
    """중도금 회차별 납부 월 입력('4, 8, 12' 또는 [4, 8, 12]) → 정수 목록. 읽을 수 없으면 빈 목록."""
    if v is None:
        return []
    items = v if isinstance(v, (list, tuple)) else str(v).replace("/", ",").split(",")
    out = []
    for x in items:
        try:
            out.append(int(round(float(str(x).strip()))))
        except ValueError:
            return []
    return out

def _months_between(m0: int, m1: int) -> list[int]:
    return list(range(m0, m1 + 1))


def _spread(arr, amount, months):
    months = [m for m in months if 0 <= m < len(arr)]
    if not months or not amount:
        return
    for m in months:
        arr[m] += amount / len(months)


def _date_of(start: str | None, m: int) -> dt.date | None:
    if not start:
        return None
    y, mo = (int(x) for x in str(start)[:7].split("-"))
    k = (y * 12 + mo - 1) + m
    return dt.date(k // 12, k % 12 + 1, 1)


# ───────────────────────── 수익 방식별 매출 일정
def _housing_revenue(p, T, S, comp, X, area):
    """주택: 분양률 일정 × 계약금·중도금·잔금 일정 (엑셀 '분양매출' 시트 산식)."""
    sale_rate = p["sale_rate_pct"] / 100
    # 공동주택 분양가(VAT 포함) — 85㎡ 이하 면세, 초과분은 건물분 VAT 차감
    small = (p.get("units_small") or 0) * (p.get("area_small_m2") or 0) / M2_PER_PY * (p.get("price_small_ppy") or 0) / 1e4
    large_gross = (p.get("units_large") or 0) * (p.get("area_large_m2") or 0) / M2_PER_PY * (p.get("price_large_ppy") or 0) / 1e4
    comm_gross = (p.get("comm_area_py") or 0) * (p.get("comm_price_ppy") or 0) / 1e4
    bldg_ratio = area["bldg_ratio"]
    large_vat = krtax.vat_in_price(large_gross, bldg_ratio)
    comm_vat = krtax.vat_in_price(comm_gross, bldg_ratio)
    resi_base = small + large_gross - large_vat
    if p.get("resi_sale_rev"):
        # 공동주택 분양수입 합계(억원)를 직접 아는 경우(예: 정비계획 고시 사업수입표) — 단가×면적 대신 그 합계를 쓴다(VAT 구분 없음)
        resi_base, small, large_gross, large_vat = p["resi_sale_rev"], p["resi_sale_rev"], 0.0, 0.0
    resi_rev = resi_base * sale_rate
    comm_rev = comm_gross - comm_vat            # 근생 분양률은 엑셀처럼 100%(입력 없음)
    dep = p["deposit_pct"] / 100
    mid = p["middle_pct"] / 100
    n_mid = int(p.get("middle_count") or 0)
    bal = 1 - dep - mid
    if bal < -1e-9:
        raise ValueError("계약금+중도금이 100%를 넘음")

    def schedule(total, start, months, mids):
        """분양률 균등(엑셀: 1/분양기간), 납부일 이전 계약분은 납부일에 누적 일괄, 이후 계약분은 계약 월에 납부."""
        rate = [0.0] * T
        months = max(int(months), 1)
        for m in range(start, start + months):
            if 0 <= m < T:
                rate[m] = 1.0 / months
        cum = [0.0] * T
        c = 0.0
        for m in range(T):
            c += rate[m]
            cum[m] = c
        inst = [("계약금", dep, start)]
        custom = middle_months(p.get("middle_months")) if mids else []
        if mids and len(custom) == mids:
            # 회차별 납부 월 직접 입력(분양 시작 후 개월) — 준공 전월을 넘지 않게
            for i, mo in enumerate(custom):
                inst.append((f"중도금{i + 1}", mid / mids, min(start + max(1, mo), max(comp - 1, start + 1))))
        elif mids:
            # 중도금 회차: 분양 시작 다음 달 ~ 준공 전월 사이 균등 간격(엑셀은 회차별 개월 수를 직접 입력)
            last = max(comp - 1, start + 1)
            for i in range(mids):
                inst.append((f"중도금{i + 1}", mid / mids, start + max(1, round((last - start) * (i + 1) / mids))))
        elif mid:
            inst.append(("중도금", mid, max(comp - 1, start)))
        inst.append(("잔금", bal, comp))
        coll = [0.0] * T
        rows = []
        for name, share, due in inst:
            due = min(max(due, 0), T - 1)
            amt_row = [0.0] * T
            for m in range(T):
                if name == "계약금":
                    amt_row[m] = total * rate[m] * share
                elif m == due:
                    amt_row[m] = total * cum[m] * share
                elif m > due:
                    amt_row[m] = total * rate[m] * share
            rows.append((name, share, due, amt_row))
            for m in range(T):
                coll[m] += amt_row[m]
        return coll, rate, rows

    s0 = int(p["sale_start_month"])
    resi_coll, resi_rate, resi_rows = schedule(resi_rev, s0, p["sale_months"], n_mid)
    comm_coll = [0.0] * T
    comm_rows = []
    if comm_rev:
        cs = int(p.get("comm_sale_start_month") if p.get("comm_sale_start_month") is not None else max(comp - 3, s0))
        cm = int(p.get("comm_sale_months") or 4)
        comm_coll, _, comm_rows = schedule(comm_rev, cs, cm, 0)
    # 비주거(오피스텔·업무·판매) 분양수입 합계(억원, 선택 입력): 근생과 같은 일정(계약금 → 잔금 준공)으로 회수.
    # 입력값을 그대로 씀(VAT 구분 없음) — 고시 사업수입표처럼 합계만 아는 경우용
    other_rev = p.get("other_sale_rev") or 0.0
    other_coll, other_rows = [0.0] * T, []
    if other_rev:
        cs = int(p.get("comm_sale_start_month") if p.get("comm_sale_start_month") is not None else max(comp - 3, s0))
        other_coll, _, other_rows = schedule(other_rev, cs, int(p.get("comm_sale_months") or 4), 0)
    # 임대주택 매각(임대 후 분양·지자체 매각, 억원, 선택 입력): 청산월 일괄 유입
    rental_rev = p.get("rental_sale_rev") or 0.0
    inflow = [a + b + c for a, b, c in zip(resi_coll, comm_coll, other_coll)]
    if rental_rev:
        inflow[X] += rental_rev
    # 발코니 확장 매출(선택, 억원, VAT 차감 후 입력): 잔금(준공 월)에 일괄 유입 — 샘플 '발코니 매출' 구조
    balcony_rev = p.get("balcony_rev") or 0.0
    if balcony_rev:
        inflow[min(max(comp, 0), T - 1)] += balcony_rev
    # 미분양분 할인 매각(선택): 분양률 밖 몫을 할인율만큼 깎아 청산월에 일괄 매각
    unsold_rev = 0.0
    if p.get("unsold_discount_pct") is not None and sale_rate < 1:
        unsold_rev = resi_base * (1 - sale_rate) * (1 - p["unsold_discount_pct"] / 100)
        inflow[X] += unsold_rev
    # 분양보증 대상: 공동주택 계약금+중도금
    guarantee_base = sum(sum(r[3]) for r in resi_rows if r[0] != "잔금")
    sale_end = min(s0 + int(p["sale_months"]) - 1, T - 1)
    return {
        "revenue": resi_rev + comm_rev + unsold_rev + other_rev + rental_rev + balcony_rev, "resi_rev": resi_rev,
        "comm_rev": comm_rev, "balcony_rev": balcony_rev,
        "revenue_full": resi_base + comm_rev + other_rev + rental_rev + balcony_rev,
        "unsold_rev": unsold_rev, "other_rev": other_rev, "rental_rev": rental_rev,
        "nonres_all": comm_rev + other_rev + rental_rev, "other_inflow": other_coll, "other_rows": other_rows,
        "vat_collected": (large_vat * (sale_rate if not unsold_rev else 1.0) + comm_vat),
        "inflow": inflow, "resi_inflow": resi_coll, "comm_inflow": comm_coll,
        "contract_rate": resi_rate, "resi_rows": resi_rows, "comm_rows": comm_rows,
        "guarantee_base": guarantee_base, "sale_start": s0, "sale_end": sale_end,
        "resi_rev_gross": (small + large_gross) * sale_rate,
        "op_income": [0.0] * T,
    }


def _dc_revenue(p, T, S, comp, X, area):
    """데이터센터: 청산일에 수전용량(MW) × MW당 매각가로 매각(엑셀 A&R Y25·Y26, 현금흐름 '매각수입')."""
    sale = p["capacity_mw"] * p["price_per_mw"]
    inflow = [0.0] * T
    inflow[X] = sale
    return {"revenue": sale, "inflow": inflow, "op_income": [0.0] * T, "sale_value": sale,
            "sale_start": X, "sale_end": X}


def _office_revenue(p, T, S, comp, X, area):
    """오피스: 준공 후 운영(NOI) → 청산 시 다음 12개월 NOI ÷ 매각 Cap 으로 매각(엑셀 NOI_오피스·A&R 준공/매각가치)."""
    nla = p["nla_py"]
    occ = p["occupancy_pct"] / 100
    rf = int(p.get("rent_free_months") or 0)
    lu = int(p.get("leaseup_months") or 0)

    def month_noi(k):            # 운영 k번째 달(0부터) — 임대 안정화 기간 동안 입주율 선형 증가
        o = occ * min(1.0, (k + 1) / lu) if lu > 0 else occ
        rent = nla * o * p["rent_ppy"] / 1e4 * (0 if k < rf else 1)
        mgmt = nla * o * (p.get("mgmt_ppy") or 0) / 1e4
        opex = nla * p["opex_ppy"] / 1e4
        return rent + mgmt - opex
    op = [0.0] * T
    for m in range(comp + 1, X + 1):
        op[m] = month_noi(m - comp - 1)
    fwd_noi = sum(nla * occ * p["rent_ppy"] / 1e4 + nla * occ * (p.get("mgmt_ppy") or 0) / 1e4
                  - nla * p["opex_ppy"] / 1e4 for _ in range(12))
    value = fwd_noi / (p["exit_cap_pct"] / 100)
    inflow = [0.0] * T
    inflow[X] = value
    out = {"revenue": value, "inflow": inflow, "op_income": op, "sale_value": value, "noi_fwd": fwd_noi,
           "completion_value": fwd_noi / (p["exit_cap_pct"] / 100), "sale_start": X, "sale_end": X}
    if p.get("sale_area_py"):
        _add_sale_part(p, T, S, comp, X, area, out)
    return out


def _add_sale_part(p, T, S, comp, X, area, out):
    """복합개발: 일부 면적은 분양(오피스텔·근생 등), 나머지는 준공 후 임대 → 매각.
    분양수입 = 분양 면적 × 분양가(VAT 포함) × 분양률 − 건물분 VAT. 계약은 분양기간에 균등, 계약금은 계약 월,
    나머지(잔금)는 준공 월(준공 뒤 계약분은 계약 월). 미분양분은 할인율이 있을 때만 청산월에 할인 매각."""
    gross = p["sale_area_py"] * p["sale_price_ppy"] / 1e4
    rate = (p["sale_rate_pct"] if p.get("sale_rate_pct") is not None else 100.0) / 100
    sale_vat_full = krtax.vat_in_price(gross, area["bldg_ratio"])
    net_full = gross - sale_vat_full
    sale_rev = net_full * rate
    s0 = int(p["sale_start_month"]) if p.get("sale_start_month") is not None else S
    n = max(int(p.get("sale_months") or 0) or (comp - s0 + 1), 1)
    s0 = min(max(s0, 0), T - 1)
    dep = (p.get("sale_deposit_pct") or 0) / 100
    contract = [0.0] * T
    for m in range(s0, min(s0 + n, T)):
        contract[m] = sale_rev / n
    contract[min(s0 + n, T) - 1] += sale_rev - sum(contract)
    coll = [0.0] * T
    for m in range(T):
        if not contract[m]:
            continue
        if m < comp:
            coll[m] += contract[m] * dep
            coll[comp] += contract[m] * (1 - dep)
        else:
            coll[m] += contract[m]
    unsold = 0.0
    if p.get("unsold_discount_pct") is not None and rate < 1:
        unsold = net_full * (1 - rate) * (1 - p["unsold_discount_pct"] / 100)
        coll[X] += unsold
    for m in range(T):
        out["inflow"][m] += coll[m]
    lease_v = out["revenue"]
    out.update({"revenue": lease_v + sale_rev + unsold, "sale_rev": sale_rev, "unsold_rev": unsold,
                "sale_gross": gross, "sale_vat": sale_vat_full * (rate if not unsold else 1.0),
                "sale_inflow": coll, "contract": contract, "lease_value": lease_v,
                "revenue_full": lease_v + net_full, "sale_start": s0, "sale_end": min(s0 + n - 1, T - 1)})


def senior_ebitda_month(p, k):
    """시니어하우징 운영 k번째 달(0부터) EBITDA(억원) — senior_dev 5개년 운영수지 표와 같은 식.
    매출 = 세대수 × 입소율 × (월 관리비 + 월 식비), 연 상승률은 운영 연차마다 복리. 운영비 = 인건비(관리비 매출 대비)
    + 식당 부대비용(식비 매출 대비) + 그 밖 운영비(운영 매출 대비)."""
    hh = p["senior_units"] * p["move_in_pct"] / 100
    f = (1 + (p.get("fee_growth_pct") or 0) / 100) ** (k // 12)
    mg = hh * p["mgmt_fee_month"] * f / 1e4
    ml = hh * p["meal_fee_month"] * f / 1e4
    return (mg * (1 - p["labor_pct"] / 100) + ml * (1 - p["food_cost_pct"] / 100)
            - (mg + ml) * p["other_opex_pct"] / 100)


def _senior_revenue(p, T, S, comp, X, area):
    """시니어하우징(노인복지주택 임대형). 입주 보증금은 입주자에게 돌려줄 부채 — 준공 월에 현금으로 들어오지만 수입(이익)이
    아님(2027-01-01 사용자 결정: 매각가에서 차감). 준공~청산은 운영 EBITDA, 청산 때 건물 매각가 = 향후 12개월 EBITDA ÷ 매각 Cap,
    매수인이 남은 보증금을 승계하므로 매각 대금 = 매각가 − 보증금. 근생 분양은 준공 월 수입.
    보증금 = 세대수 × 세대당 전용평 × 전용평당 보증금 × 입소율."""
    units = p["senior_units"]
    occ = p["move_in_pct"] / 100
    deposit = units * p["unit_excl_py"] * p["deposit_ppy"] / 1e4 * occ
    comm = (p.get("comm_area_py") or 0) * (p.get("comm_price_ppy") or 0) / 1e4
    op = [0.0] * T
    for m in range(comp + 1, X + 1):
        op[m] = senior_ebitda_month(p, m - comp - 1)
    k0 = X - comp                                  # 청산 다음 달의 운영 달 번호
    fwd = sum(senior_ebitda_month(p, k0 + i) for i in range(12))
    value = fwd / (p["exit_cap_pct"] / 100)
    net = value - deposit
    inflow = [0.0] * T
    inflow[comp] += deposit + comm                 # 보증금(부채)·근생 분양대금 유입
    inflow[X] += net                               # 매각 대금(보증금 승계분 차감)
    return {"revenue": value + comm, "inflow": inflow, "op_income": op, "deposit_rev": deposit,
            "deposit_liability": deposit, "sale_value": value, "sale_net": net, "ebitda_fwd": fwd,
            "comm_rev": comm, "sale_start": comp, "sale_end": X}


REVENUE = {"housing": _housing_revenue, "datacenter": _dc_revenue, "office": _office_revenue, "senior": _senior_revenue}


# ───────────────────────── 본 계산
def compute(p: dict, kind: str) -> dict:
    S = int(p["months_to_start"])
    C = int(p["construction_months"])
    comp = S + C - 1
    X = comp + int(p["months_after_completion"])
    T = X + 1
    P = int(p["permit_done_month"]) if p.get("permit_done_month") is not None else S
    notes: list[str] = []

    # 면적
    if p.get("gfa_total_m2"):
        gfa_total = p["gfa_total_m2"]
        gfa_above = p.get("gfa_above_m2")
        if not gfa_above and p.get("site_area_m2") and p.get("far_pct"):
            gfa_above = min(p["site_area_m2"] * p["far_pct"] / 100, gfa_total)     # 연면적만 알 때 지상은 용적률로
        gfa_above = gfa_above or gfa_total
    else:
        gfa_above = p["site_area_m2"] * p["far_pct"] / 100
        gfa_total = gfa_above * (1 + p["below_ratio_pct"] / 100)
    gfa_total_py, gfa_above_py = gfa_total / M2_PER_PY, gfa_above / M2_PER_PY

    # 건물/토지 가액 비율(부가세 안분: 건물 기준시가 vs 토지 공시지가)
    land_price = p.get("land_price_krw_m2")
    bldg_ratio = None
    if land_price:
        bstd = p.get("bldg_std_price_krw_m2") or krtax.RATES["bldg_std_price_won_m2"]
        b = gfa_total * bstd
        l = p["site_area_m2"] * land_price
        bldg_ratio = b / (b + l)
    area = {"bldg_ratio": bldg_ratio if bldg_ratio is not None else 1.0}
    if kind == "housing" and bldg_ratio is None and ((p.get("units_large") or 0) or (p.get("comm_area_py") or 0)):
        notes.append("공시지가가 없어 85㎡ 초과·근생 분양가의 건물분 VAT를 분양가 전체 기준으로 차감(과대 차감 가능)")

    rv = REVENUE[kind](p, T, S, comp, X, area)
    revenue = rv["revenue"]

    rows: dict[str, list[float]] = {}

    def line(cat, name, arr=None):
        key = f"{cat}|{name}"
        rows[key] = arr if arr is not None else [0.0] * T
        return rows[key]

    # 1 토지비 등
    land = p["land_cost"]
    # 토지 대금 분할(선택): 계약금 → 중도금 → 잔금. 잔금월을 넣을 때만 나누고, 취득세·등기·부대비용은 잔금(취득)월에 낸다.
    # 비우면 지금처럼 토지 취득월(0)에 전액 — 샘플 '토지 계약금/중도금/잔금' 구조
    m_lb = int(p.get("land_balance_month") or 0)
    m_lb = min(max(m_lb, 0), comp)
    if m_lb:
        l_dep = (p.get("land_deposit_pct") or 0) / 100
        l_mid = (p.get("land_middle_pct") or 0) / 100
        if l_dep + l_mid > 1 + 1e-9:
            raise ValueError("토지 계약금+중도금이 100%를 넘음")
        m_lm = m_lb if p.get("land_middle_month") is None else min(max(int(p["land_middle_month"]), 0), m_lb)
        a = line("토지비 등", "토지비"); a[0] += land * l_dep; a[m_lm] += land * l_mid; a[m_lb] += land * (1 - l_dep - l_mid)
    else:
        a = line("토지비 등", "토지비"); a[0] = land
    a = line("토지비 등", "토지취득 부대비용"); a[m_lb] = land * krtax.RATES["land_misc_pct"]
    relief = (p.get("acq_tax_relief_pct") or 0) / 100
    acq = land * p["acq_tax_pct"] / 100 * (1 - relief)
    a = line("토지비 등", "취득세 등"); a[m_lb] = acq
    a = line("토지비 등", "등기 법무사 보수"); a[m_lb] = krtax.registry_fee(land * MIL) / MIL
    equity_total = p["equity"] + (p.get("equity_b") or 0) + (p.get("equity_c") or 0)
    a = line("토지비 등", "PFV 설립비"); a[0] = krtax.pfv_setup_cost(equity_total * MIL) / MIL
    pre = _months_between(0, S - 1) or [0]
    a = line("토지비 등", "보상비"); _spread(a, p.get("compensation_cost") or 0, pre)
    a = line("토지비 등", "명도·이주비"); _spread(a, p.get("eviction_cost") or 0, pre)
    a = line("공사비", "철거공사비"); _spread(a, p.get("demolition_cost") or 0, pre)

    # 2 공사비 (표준공정률)
    constr = gfa_total_py * p["construction_ppy"] / 1e4
    curve, in_table = scurve.curve(C)
    if not in_table:
        notes.append(f"공사기간 {C}개월은 표준공정률 표(10~52개월)에 없어 균등 기성으로 계산")
    a = line("공사비", "공사비")
    for i, w in enumerate(curve):
        a[S + i] += constr * w
    cont = constr * (p.get("contingency_pct") or 0) / 100
    a = line("공사비", "공사 예비비")
    for i, w in enumerate(curve):
        a[S + i] += cont * w
    # 공사비 물가상승(선택): 기성 월까지 연 상승률 복리 — 착공 전 계약가 대비 오르는 몫을 별도 줄로
    esc = (p.get("cost_escalation_pct") or 0) / 100
    a = line("공사비", "공사비 물가상승분")
    if esc:
        for i, w in enumerate(curve):
            a[S + i] += (constr + cont) * w * ((1 + esc) ** ((S + i) / 12) - 1)

    # 3 용역비 및 부대비용
    design = gfa_above_py * p["design_ppy"] / 1e4
    a = line("용역비 및 부대비용", "설계비")
    _spread(a, design * 0.7, _months_between(0, S - 1) or [0])         # 설계 계약~인허가·착공 전
    _spread(a, design * 0.3, _months_between(S, comp))                 # 감리·후속 설계
    a = line("용역비 및 부대비용", "인허가·영향평가"); _spread(a, p.get("permit_cost") or 0, _months_between(0, max(P - 1, 0)))
    # 영향평가 5종(선택, 억원): 법정 영향평가별 용역비를 따로 넣을 때 — 인허가 완료 전 균등(샘플 '영향평가' 구조).
    # 넣은 항목만 줄로 만든다. 계약금 비율(impact_deposit_pct)을 넣으면 그만큼 토지 취득월, 나머지는 인허가 완료월
    imp_dep = p.get("impact_deposit_pct")
    for nm_, lab_ in IMPACTS:
        v_ = p.get(nm_) or 0
        if not v_:
            continue
        a = line("용역비 및 부대비용", lab_)
        if imp_dep is not None:
            a[0] += v_ * imp_dep / 100
            a[min(P, T - 1)] += v_ * (1 - imp_dep / 100)
        else:
            _spread(a, v_, _months_between(0, max(P - 1, 0)))
    if kind == "datacenter":   # 데이터센터 전용: 영향평가 용역·한전 전기 시설부담금(비우면 0원, 0원 계산 경고)
        a = line("용역비 및 부대비용", "영향평가(전력계통·환경·교통 등)")
        _spread(a, p.get("impact_cost") or 0, _months_between(0, max(P - 1, 0)))
    adv = p.get("advisory_cost") or 0
    a = line("용역비 및 부대비용", "사업타당성·법률 자문"); a[0] += adv / 2; a[min(S, T - 1)] += adv / 2
    a = line("용역비 및 부대비용", "감정평가"); a[0] = krtax.appraisal_fee(land * MIL) / MIL
    art = p.get("art_cost") or 0
    a = line("용역비 및 부대비용", "미술작품 설치비"); a[comp] += art
    # 기타 사업비(선택, 억원): 항목을 모르는 지출 합계 — 고시 총지출과 맞출 때 그 차액(공사기간 균등)
    a = line("용역비 및 부대비용", "기타 사업비(항목 미상)"); _spread(a, p.get("other_dev_cost") or 0, _months_between(S, comp))
    # 고시 총지출 맞춤 감액(음수, 억원): 모델 추정 지출이 고시 총지출보다 클 때 그 초과분 — 항목은 표·검토 메모에 드러냄
    if p.get("notice_adj_cost"):
        a = line("용역비 및 부대비용", "고시 총지출 맞춤 감액(모델 추정 초과분)"); _spread(a, p["notice_adj_cost"], _months_between(S, comp))

    # CM·정비업체 등 사업관리 용역(선택, 억원): 착공~준공 균등
    if p.get("cm_cost"):
        a = line("용역비 및 부대비용", "CM·사업관리 용역"); _spread(a, p["cm_cost"], _months_between(S, comp))

    # 입주관리비(선택, 억원): 입주지원센터·사전점검·관리비 예치 등 — 준공 월(샘플 '입주관리비' 구조)
    if p.get("move_in_cost"):
        a = line("판매비 및 관리비", "입주관리비"); a[comp] += p["move_in_cost"]

    # 4 제세공과금
    levies = p.get("levies") or 0
    a = line("제세공과금", "각종 부담금"); a[min(S, T - 1)] += levies
    a = line("제세공과금", "공공기여(기부채납) 비용"); _spread(a, p.get("public_contribution_cost") or 0, _months_between(S, comp))
    if kind == "datacenter":
        a = line("제세공과금", "전기 시설부담금(한전)"); a[min(S, T - 1)] += p.get("power_charge") or 0
    a = line("제세공과금", "인입공사분담금"); a[comp] += gfa_above_py * krtax.RATES["utility_connection_won_per_py"] / 1e8
    for nm_, lab_, when_ in LEVIES:
        if p.get(nm_):
            a = line("제세공과금", lab_); a[comp if when_ == "comp" else m_lb] += p[nm_]
    if kind == "housing":
        school = (rv["resi_rev"] * krtax.RATES["school_levy"]
                  if krtax.school_levy_applies((p.get("units_small") or 0) + (p.get("units_large") or 0),
                                               bool(p.get("officetel")), p.get("area_large_m2")) else 0.0)
        a = line("제세공과금", "학교용지부담금")
        tot_in = sum(rv["resi_inflow"]) or 1
        for m in range(T):
            a[m] = school * rv["resi_inflow"][m] / tot_in
    # 토지 보유세: 6/1 기준, 재산세 9월 · 종부세 12월 납부. 인허가 전 별도합산(종부세 포함).
    # 인허가 후 분리과세(종부세 없음)는 주택건설사업 토지만(지방세법 시행령 제102조) — 오피스·데이터센터·오피스텔 등은 계속 별도합산
    a_prop = line("제세공과금", "토지 재산세")
    a_crt = line("제세공과금", "토지 종부세")
    if land_price and p.get("start_date"):
        growth = (p.get("land_price_growth_pct") or 0) / 100
        for m in range(T):
            d = _date_of(p["start_date"], m)
            if d.month != 6 or m > comp:
                continue
            yrs = m / 12
            val_mil = p["site_area_m2"] * land_price * (1 + growth) ** yrs / 1e6
            separate = m >= P and kind == "housing" and not p.get("officetel")
            a_prop[min(m + 3, T - 1)] += krtax.land_property_tax(val_mil, separate) / MIL
            if not separate:
                a_crt[min(m + 6, T - 1)] += krtax.land_comprehensive_tax(val_mil) / MIL
    else:
        notes.append("토지 보유세는 공시지가·사업 시작월(start_date)이 있어야 계산 — 빈칸이라 0으로 둠")
    # 보존등기(건물 취득세): 준공 시 공사비(예비비·물가상승분 포함)+설계비 기준
    bldg_base = constr + cont + sum(rows["공사비|공사비 물가상승분"]) + design
    if kind == "housing":
        resi_area = ((p.get("units_small") or 0) * (p.get("area_small_m2") or 0)
                     + (p.get("units_large") or 0) * (p.get("area_large_m2") or 0))
        comm_area = (p.get("comm_area_py") or 0) * M2_PER_PY
        resi_share = resi_area / (resi_area + comm_area) if resi_area + comm_area else 1.0
        if p.get("officetel"):          # 오피스텔은 주택 아님 → 보존등기 비주택 세율
            resi_share = 0.0
    else:
        resi_share = 0.0
    nonres_rate = krtax.RATES["bldg_acq_nonhousing_overcrowded"] if p.get("overcrowded_zone") else krtax.RATES["bldg_acq_nonhousing"]
    bldg_tax = bldg_base * (resi_share * krtax.RATES["bldg_acq_housing"] + (1 - resi_share) * nonres_rate)
    a = line("제세공과금", "보존등기 취득세"); a[comp] += bldg_tax
    a = line("제세공과금", "보존등기 법무사 보수"); a[comp] += krtax.registry_fee(bldg_base * MIL) / MIL
    if p.get("overcrowded_zone") is None:
        notes.append("과밀억제권역 여부가 빈칸이라 비주택 보존등기 취득세를 중과 없이(3.16%) 계산")

    # 5 판매비 및 관리비
    if kind == "housing":
        s0, s1 = rv["sale_start"], rv["sale_end"]
        sale_months = _months_between(s0, s1)
        a = line("판매비 및 관리비", "광고선전비"); _spread(a, revenue * (p.get("ad_pct") or 0) / 100, sale_months)
        a = line("판매비 및 관리비", "분양대행 수수료")
        tot = sum(rv["contract_rate"]) or 1
        for m in range(T):
            a[m] = rv["resi_rev"] * (p.get("agency_pct") or 0) / 100 * rv["contract_rate"][m] / tot
        a = line("판매비 및 관리비", "M/H 건설·운영"); _spread(a, p.get("mh_cost") or 0, sale_months)
        # 분양보증(HUG): (계약금+중도금) × [대지비율 × 0.133% + 건물비율 × 0.189%] × 보증일수/365, 보증서 발급 시 납부
        days = max((comp + 1 - s0) * 30.4167, 0)
        g = rv["guarantee_base"]
        br = area["bldg_ratio"]
        hug = g * ((1 - br) * krtax.RATES["hug_land_rate"] + br * krtax.RATES["hug_bldg_rate"]) * days / 365
        a = line("판매비 및 관리비", "분양보증 수수료"); a[min(s0, T - 1)] += hug
        # 중도금 이자후불(엑셀 총투자비 7) 중도금 이자비용): 공동주택·근생 중도금 누적액의 (기초+기말)/2 × 금리/12,
        # 잔금일(준공월)까지 매월 시행사가 부담
        a = line("판매비 및 관리비", "중도금 이자")
        if p.get("mid_loan_rate_pct"):
            mids = [r for r in rv["resi_rows"] + rv["comm_rows"] if r[0].startswith("중도금")]
            bal_mid = 0.0
            for m in range(0, comp + 1):
                opening = bal_mid
                bal_mid += sum(r[3][m] for r in mids)
                a[m] += (opening + bal_mid) / 2 * p["mid_loan_rate_pct"] / 100 / 12
    else:
        a = line("판매비 및 관리비", "매각 수수료")
        a[X] += (rv["lease_value"] if "sale_rev" in rv else revenue) * (p.get("sale_cost_pct") or 0) / 100
        if "sale_rev" in rv:          # 복합개발 분양분: 광고(분양기간 균등)·분양대행(계약 월)
            a = line("판매비 및 관리비", "광고선전비")
            _spread(a, rv["sale_rev"] * (p.get("ad_pct") or 0) / 100, _months_between(rv["sale_start"], rv["sale_end"]))
            a = line("판매비 및 관리비", "분양대행 수수료")
            for m in range(T):
                a[m] = rv["contract"][m] * (p.get("agency_pct") or 0) / 100
    a = line("판매비 및 관리비", "관리운영비"); _spread(a, (p.get("admin_monthly") or 0) * T, _months_between(0, X))
    # 관리형·책임준공형 토지신탁 수수료(선택): 매출 × 요율, 착공~청산 균등
    a = line("판매비 및 관리비", "관리형토지신탁 수수료")
    _spread(a, revenue * (p.get("mgmt_trust_fee_pct") or 0) / 100, _months_between(S, X))

    # AMC 매입보수: 총사업비(금융비 제외)의 % — 자기 자신을 포함하므로 닫힌 식으로 품
    base_ex_amc = sum(sum(v) for v in rows.values())
    amc_pct = (p.get("amc_fee_pct") or 0) / 100
    amc = base_ex_amc * amc_pct / (1 - amc_pct) if amc_pct < 1 else 0.0
    a = line("용역비 및 부대비용", "AMC 매입보수"); a[0] += amc / 2; a[min(S, T - 1)] += amc / 2

    # 매입 VAT 불공제(주택 면세분): 과세 용역·판매비 × 10% × 면세 비율
    exempt = 0.0
    if kind == "housing":
        taxable = ["용역비 및 부대비용|설계비", "용역비 및 부대비용|인허가·영향평가", "용역비 및 부대비용|사업타당성·법률 자문",
                   "용역비 및 부대비용|AMC 매입보수", "용역비 및 부대비용|미술작품 설치비", "제세공과금|인입공사분담금",
                   "판매비 및 관리비|광고선전비", "판매비 및 관리비|분양대행 수수료", "판매비 및 관리비|M/H 건설·운영",
                   "판매비 및 관리비|분양보증 수수료", "판매비 및 관리비|관리운영비", "제세공과금|보존등기 법무사 보수",
                   "판매비 및 관리비|입주관리비", "용역비 및 부대비용|CM·사업관리 용역"] + [f"용역비 및 부대비용|{lab_}" for _, lab_ in IMPACTS]
        small_area = (p.get("units_small") or 0) * (p.get("area_small_m2") or 0)
        exempt = small_area / (resi_area + comm_area) if resi_area + comm_area and not p.get("officetel") else 0.0
        a = line("제세공과금", "매입 VAT 불공제")
        zero = [0.0] * T
        for m in range(T):
            a[m] = sum(rows.get(k, zero)[m] for k in taxable) * krtax.RATES["vat"] * exempt
    cost_m = [sum(v[m] for v in rows.values()) for m in range(T)]
    tic_ex_fin = sum(cost_m)

    # 6 금융 — 자금 흐름(Phase1 → 착공 PF → 월별 Tr.B → 청산)
    trust = land * (p.get("trust_fee_pct") or 0) / 100
    sb = p.get("bridge_senior") or 0.0
    b_rate = (p.get("bridge_rate_pct") or 0) / 100
    b_fee = (p.get("bridge_fee_pct") or 0) / 100
    term = max(S, 1)
    k = (b_rate + b_fee * 12 / term) * term / 12             # 엑셀: All-in = 금리 + 수수료×12/기간, 이자 = 원금×All-in×기간/12
    phase1_cost = sum(cost_m[:S]) + trust
    E = equity_total
    sub = max((phase1_cost + sb * k - E - sb) / (1 - k), 0.0) if k < 1 else 0.0
    if sb + sub == 0:
        k = 0.0
    bridge_int = (sb + sub) * k

    A = p["pf_a"]
    r_a = p["pf_rate_pct"] / 100 / 12
    r_b = (p.get("pf_b_rate_pct") if p.get("pf_b_rate_pct") is not None else p["pf_rate_pct"]) / 100 / 12
    pf_fee = A * (p.get("pf_fee_pct") or 0) / 100
    C = p.get("pf_c") or 0.0                                  # 후순위 Tr.C(입력 시)
    r_c = (p.get("pf_c_rate_pct") or 0) / 100 / 12
    pf_fee += C * (p.get("pf_c_fee_pct") or 0) / 100
    b_limit = p.get("pf_b_limit")
    r_und = (p.get("pf_b_undrawn_fee_pct") or 0) / 100 / 12 if b_limit is not None else 0.0
    deferred_total = constr * (p.get("contractor_deferred_pct") or 0) / 100 if kind == "housing" else 0.0

    senior_ltv = (p.get("senior_ltv_pct") or 0) / 100 if kind == "office" else 0.0
    senior_amt = rv.get("completion_value", 0) * senior_ltv
    r_s = (p.get("senior_rate_pct") or p["pf_rate_pct"]) / 100 / 12

    cash = 0.0
    bal_a = bal_b = bal_s = bal_c = 0.0
    b_drawn = 0.0                                             # Tr.B 누적 인출 — 갚은 만큼 한도가 되살아나지 않음
    sweep = min(max((p.get("pf_sweep_pct") or 0) / 100, 0.0), 1.0) if kind == "housing" else 0.0
    pf_repaid = {}                                            # 트랜치별 완납 월(중도 상환으로 청산 전에 다 갚은 경우)
    paid_contractor = 0.0
    sales_cum = 0.0
    shortfall, peak_short = 0.0, 0.0
    led = {k2: [0.0] * T for k2 in ("equity_in", "bridge_in", "bridge_out", "bridge_int", "trust", "pf_a_in", "pf_fee",
                                      "pf_b_in", "pf_out", "int_a", "int_b", "int_c", "pf_c_in", "senior_in", "senior_out", "int_s",
                                      "deferred_pay", "own_constr_relief", "inflow", "op_income", "cost", "tax",
                                      "eq_principal", "eq_profit", "cash_end", "undrawn")}
    eq_principal_paid = False
    sale_end = rv["sale_end"]
    min_cash = 0.0
    for m in range(T):
        c_m = cost_m[m]
        # 시공사 분양불: 공사비 중 분양불 비율만큼은 PFV가 직접 내지 않음(분양대금에서 지급)
        relief_m = rows["공사비|공사비"][m] * (p.get("contractor_deferred_pct") or 0) / 100 if deferred_total else 0.0
        led["own_constr_relief"][m] = relief_m
        led["cost"][m] = c_m
        inflow = rv["inflow"][m]
        op = rv["op_income"][m]
        led["inflow"][m], led["op_income"][m] = inflow, op
        if m == 0:
            cash += E + sb + sub
            led["equity_in"][0], led["bridge_in"][0] = E, sb + sub
            cash -= bridge_int + trust
            led["bridge_int"][0], led["trust"][0] = bridge_int, trust
        if m == S:
            cash += A + C - pf_fee
            bal_a, bal_c = A, C
            led["pf_a_in"][m], led["pf_c_in"][m], led["pf_fee"][m] = A, C, pf_fee
            cash -= sb + sub
            led["bridge_out"][m] = sb + sub
        # 분양대금 → 시공사 분양불 우선 지급(엑셀 '시공사 공사비 충당')
        pay_contr = 0.0
        if deferred_total and inflow:
            pay_contr = min(inflow, max(deferred_total - paid_contractor, 0.0))
            paid_contractor += pay_contr
        led["deferred_pay"][m] = pay_contr
        sales_cum += inflow
        int_a, int_b, int_s, int_c = bal_a * r_a, bal_b * r_b, bal_s * r_s, bal_c * r_c
        led["int_a"][m], led["int_b"][m], led["int_s"][m], led["int_c"][m] = int_a, int_b, int_s, int_c
        # Tr.B 미인출수수료(선택): 착공~준공 매월 (한도 − 전월까지 인출 누계) × 연 요율/12 — 샘플 '미인출수수료' 구조
        und = max(b_limit - b_drawn, 0.0) * r_und if r_und and S <= m <= comp else 0.0
        led["undrawn"][m] = und
        cash += inflow + op - pay_contr - (c_m - relief_m) - int_a - int_b - int_s - int_c - und
        # 분양대금 중도 상환(선택): 그달 사업비·이자를 내고 남은 현금 안에서만
        if sweep and S <= m < X and inflow > 0 and cash > 0:
            rep = min(cash, sweep * (inflow - pay_contr), bal_a + bal_b + bal_c)
            rep_a = min(rep, bal_a)
            rep_b = min(rep - rep_a, bal_b)
            rep_c = rep - rep_a - rep_b
            for nm_, bal_, r_ in (("a", bal_a, rep_a), ("b", bal_b, rep_b), ("c", bal_c, rep_c)):
                if r_ > 0 and bal_ - r_ < 1e-9:
                    pf_repaid[nm_] = m
            bal_a, bal_b, bal_c = bal_a - rep_a, bal_b - rep_b, bal_c - rep_c
            cash -= rep
            led["pf_out"][m] += rep
        # 오피스 준공 시 선순위 차환
        if senior_amt and m == comp + 1:
            cash += senior_amt
            bal_s = senior_amt
            led["senior_in"][m] = senior_amt
            rep = bal_a + bal_b + bal_c
            cash -= rep
            led["pf_out"][m] += rep
            bal_a = bal_b = bal_c = 0.0
        # 청산: 대출 상환
        if m == X:
            rep = bal_a + bal_b + bal_c                           # 선순위(A·B) → 후순위(C) 순
            cash -= rep
            led["pf_out"][m] += rep
            bal_a = bal_b = bal_c = 0.0
            cash -= bal_s
            led["senior_out"][m] = bal_s
            bal_s = 0.0
        # 부족분: 착공~청산 전에는 Tr.B, 그 밖에는 추가 출자(부족)로 기록
        if cash < -1e-12:
            need = -cash
            if S <= m < X and senior_amt == 0 or (S <= m <= comp):
                room = need if b_limit is None else max(b_limit - b_drawn, 0.0)
                draw = min(need, room)
                bal_b += draw
                b_drawn += draw
                pf_repaid.pop("b", None)
                led["pf_b_in"][m] += draw
                cash += draw
                need -= draw
            if need > 1e-12:
                shortfall += need
                peak_short = max(peak_short, need)
                led["equity_in"][m] += need
                cash += need
        led["cash_end"][m] = cash
        min_cash = min(min_cash, cash)

    pf_early = sum(led["pf_out"][:X]) if sweep else 0.0
    if sweep and shortfall:
        notes.append(f"분양대금 {sweep * 100:g}%로 본PF를 중도 상환하는 조건에서 추가 출자 {shortfall:,.1f}억원이 필요 — 상환 비율이나 Tr.B 한도 확인")
    finance_cost = (trust + bridge_int + pf_fee + sum(led["int_a"]) + sum(led["int_b"]) + sum(led["int_s"])
                    + sum(led["int_c"]) + sum(led["undrawn"]))
    tic = tic_ex_fin + finance_cost
    op_total = sum(rv["op_income"])
    # 청산: 법인세(세전이익 기준, PFV 배당소득공제 — 2026-12-31 사용자 결정) → 원금 → 이익
    tax_d = krtax.pfv_corporate_tax((revenue + op_total - tic) * MIL, p.get("dividend_payout_pct"))
    cit = tax_d["tax"] / MIL
    led["tax"][X] = cit
    cash -= cit
    dist = cash
    principal = E + shortfall
    led["eq_principal"][X] = min(principal, max(dist, 0.0))
    led["eq_profit"][X] = dist - led["eq_principal"][X]
    led["cash_end"][X] = 0.0

    profit = revenue + op_total - tic - cit
    # 사업 FCFF(엑셀 '사업현금흐름' = 매출 + 총사업비, 금융비 제외)
    fcff = [rv["inflow"][m] + rv["op_income"][m] - cost_m[m] for m in range(T)]
    proj = annualize_monthly(irr(fcff))

    # 출자자별(엑셀 '배당' 시트): 출자 비율대로 원금, 이익배분 비율대로 이익
    holders = [("출자자 A", p["equity"], p.get("profit_share_a")),
               ("출자자 B", p.get("equity_b") or 0, p.get("profit_share_b")),
               ("출자자 C", p.get("equity_c") or 0, p.get("profit_share_c"))]
    holders = [h for h in holders if h[1]]
    if any(h[2] is None for h in holders) or abs(sum(h[2] or 0 for h in holders) - 100) > 1e-6:
        holders = [(n, e, e / E * 100) for n, e, _ in holders]       # 이익배분 비율 없으면 출자 비율
    # 지분 종류별 우선배당(선택, 연 % 단리): 원금 반환 뒤 이익에서 우선주 몫(출자액 × 요율 × 사업기간)을 먼저 주고,
    # 남는 이익을 이익배분 비율로 — 샘플 '종류주/보통주 사업이익 배분' 구조. 이익이 모자라면 우선배당끼리 비례 배분
    pref_map = {"출자자 A": p.get("pref_rate_a"), "출자자 B": p.get("pref_rate_b"), "출자자 C": p.get("pref_rate_c")}
    pref_due = {n: e * (pref_map[n] or 0) / 100 * X / 12 for n, e, _ in holders}
    pref_tot = sum(pref_due.values())
    pref_pay = min(pref_tot, max(led["eq_profit"][X], 0.0))
    resid = led["eq_profit"][X] - pref_pay
    eq_rows = []
    eq_cf_total = [-led["equity_in"][m] + led["eq_principal"][m] + led["eq_profit"][m] for m in range(T)]
    for n, e, sh in holders:
        w = e / E
        prof_n = (pref_pay * pref_due[n] / pref_tot if pref_tot else 0.0) + resid * sh / 100
        cf = [-(led["equity_in"][m] * w) + led["eq_principal"][m] * w for m in range(T)]
        cf[X] += prof_n
        r = annualize_monthly(irr(cf))
        inn = -sum(c for c in cf if c < 0)
        eq_rows.append({"name": n, "equity": e, "profit_share": sh, "principal": led["eq_principal"][X] * w,
                        "pref_rate_pct": pref_map[n], "pref_paid": pref_pay * pref_due[n] / pref_tot if pref_tot else 0.0,
                        "profit": prof_n, "multiple": (sum(c for c in cf if c > 0) / inn) if inn else None,
                        "irr_pct": None if r is None else r * 100})
    eq_irr = annualize_monthly(irr(eq_cf_total))
    eq_in = -sum(c for c in eq_cf_total if c < 0)
    eq_out = sum(c for c in eq_cf_total if c > 0)

    cats = {}
    for key, arr in rows.items():
        cat, name = key.split("|")
        cats.setdefault(cat, []).append((name, sum(arr)))
    fin_items = [("담보신탁 수수료", trust), ("브릿지론 이자·수수료(선취)", bridge_int), ("본PF 취급수수료", pf_fee),
                 ("본PF Tr.A 이자", sum(led["int_a"])), ("본PF Tr.B 이자", sum(led["int_b"]))]
    if C:
        fin_items.append(("본PF Tr.C(후순위) 이자", sum(led["int_c"])))
    if sum(led["undrawn"]):
        fin_items.append(("본PF Tr.B 미인출수수료", sum(led["undrawn"])))
    if senior_amt:
        fin_items.append(("선순위(준공 후) 이자", sum(led["int_s"])))
    cats["금융비용"] = fin_items

    # 검산
    sources = E + shortfall + sb + sub + A + C + sum(led["pf_b_in"]) + senior_amt + sum(rv["inflow"]) + op_total
    uses = (tic_ex_fin - sum(led["own_constr_relief"]) + sum(led["deferred_pay"]) + finance_cost + (sb + sub)
            + sum(led["pf_out"]) + sum(led["senior_out"]) + cit + led["eq_principal"][X] + led["eq_profit"][X])
    checks = {
        "총투자비 = 항목 합계": round(tic - (sum(v for c in cats.values() for _, v in c)), 6),
        "공사비 기성 합계 = 공사비": round(sum(rows["공사비|공사비"]) - constr, 6),
        "자금원천 = 자금사용(청산까지)": round(sources - uses, 6),
        "대출 잔액(청산 후)": round(bal_a + bal_b + bal_s + bal_c, 6),
        "시공사 분양불 미지급액": round(deferred_total - paid_contractor, 6) if deferred_total else 0.0,
        "사업이익 = 매각수입 + 운영 NOI − 총사업비 − 법인세": round(profit - (revenue + op_total - tic - cit), 6),
        "사업이익 = 배분 이익(원금 초과분)": round(profit - led["eq_profit"][X], 6) if dist >= principal else None,
    }
    annual = []
    for y in range((T + 11) // 12):
        sl = slice(y * 12, min((y + 1) * 12, T))
        fin_y = (sum(led["int_a"][sl]) + sum(led["int_b"][sl]) + sum(led["int_s"][sl]) + sum(led["int_c"][sl]) + sum(led["pf_fee"][sl])
                 + sum(led["bridge_int"][sl]) + sum(led["trust"][sl]) + sum(led["undrawn"][sl]))
        annual.append({"year": y + 1, "inflow": sum(rv["inflow"][sl]) + sum(rv["op_income"][sl]),
                       "cost": sum(cost_m[sl]), "finance": fin_y,
                       "net": sum(fcff[sl]) - fin_y})
    return {
        "kind": kind, "months": T, "S": S, "comp": comp, "X": X, "P": P,
        "gfa_total_m2": gfa_total, "gfa_above_m2": gfa_above, "gfa_total_py": gfa_total_py,
        "bldg_ratio": bldg_ratio, "revenue": revenue, "rv": rv, "op_income": op_total,
        # 총수입 = 매각(분양)수입 + 준공 후 운영 NOI. 사업이익·이익률은 이 합계 기준
        "revenue_total": revenue + op_total,
        "land": land, "acq": acq, "constr": constr, "design": design,
        "tic_ex_finance": tic_ex_fin, "finance": finance_cost, "tdc": tic, "cats": cats,
        "rows": rows, "cost_m": cost_m, "corp_tax": cit, "tax_detail": {k: (v / MIL if isinstance(v, float) and k not in ("payout_pct",) else v) for k, v in tax_d.items()}, "profit": profit,
        "margin_pct": profit / (revenue + op_total) * 100 if (revenue + op_total) else None,
        "margin_on_cost_pct": profit / tic * 100 if tic else None,
        "project_irr_pct": None if proj is None else proj * 100,
        "equity_irr_pct": None if eq_irr is None else eq_irr * 100,
        "equity_multiple": eq_out / eq_in if eq_in else None,
        "equity": E, "bridge_senior": sb, "bridge_sub": sub, "bridge_int": bridge_int, "pf_a": A, "pf_c": C, "pf_fee": pf_fee,
        "pf_early_repaid": pf_early, "pf_repaid_month": pf_repaid,
        "pf_b_max": sum(led["pf_b_in"]), "undrawn_fee": sum(led["undrawn"]),
        # 대출금 BEP 분양률: 본PF(Tr.A·B·C) 전액을 분양대금으로 갚으려면 필요한 분양률(100% 분양 매출 대비) — 샘플 '대출금 BEP'
        "loan_bep_pct": ((A + C + sum(led["pf_b_in"])) / rv["revenue_full"] * 100) if rv.get("revenue_full") else None,
        "pf_b_total": sum(led["pf_b_in"]), "senior": senior_amt, "deferred": deferred_total,
        "shortfall_total": shortfall, "peak_shortfall": peak_short, "min_cash": min_cash,
        "vat_exempt_share": exempt, "start_date": p.get("start_date"),
        "led": led, "fcff": fcff, "eq_rows": eq_rows, "annual": annual, "checks": checks, "notes": notes,
    }

