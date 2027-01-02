"""세금·수수료 산식 — 올려 주신 개발 엑셀 3개(주택·데이터센터·성수 오피스)에 들어 있는 표와 요율을 함수로 옮김.

금액 단위는 엑셀과 같이 '백만원'. 모델(억원)에서 부를 때는 ×100 / ÷100 으로 바꾼다.
여기 숫자는 딜 가정이 아니라 법령·고시·보수표 값이다. 엑셀 작성 시점 기준이므로
세법·보수표가 바뀌면 이 파일만 고치면 된다(검토 메모에 '법정 요율 확인 필요'로 표시됨).
"""
from __future__ import annotations

SOURCE = "사용자 제공 개발 엑셀(총투자비·보유세·배당 시트) 기준표 + 현행 법령 대조(2026-12-28)"


def _bracket(x: float, rows: list[tuple[float, float, float]]) -> float:
    """rows = [(구간 시작, 기본액, 초과분 요율)] 오름차순. 엑셀의 '기본보수 + 초과액 × 요율' 방식."""
    base, start, rate = rows[0][1], rows[0][0], rows[0][2]
    for lo, b, r in rows:
        if x > lo:
            start, base, rate = lo, b, r
    return base + (x - start) * rate


# 법무사 보수표(대한법무사협회, 부동산등기) — 과세표준 백만원
_REG = [(0, 0.1, 0.0), (10, 0.1, 11e-4), (50, 0.144, 10e-4), (100, 0.194, 9e-4), (300, 0.374, 8e-4),
        (500, 0.534, 7e-4), (1000, 0.884, 5e-4), (2000, 1.384, 4e-4), (20000, 8.584, 1e-4)]
# 법무사 보수표(법인설립등기)
_CORP_REG = [(0, 0.31, 0.0), (50, 0.31, 22e-4), (100, 0.42, 9e-4), (300, 0.6, 8e-4), (500, 0.76, 7e-4),
             (1000, 1.11, 6e-4), (2000, 1.71, 4e-4), (20000, 8.91, 1e-4)]
# 감정평가업자 보수 기준(국토교통부 공고)
_APPR = [(0, 0.2, 0.0), (50, 0.2, 11e-4), (500, 0.695, 9e-4), (1000, 1.145, 8e-4), (5000, 4.345, 7e-4),
         (10000, 7.845, 6e-4), (50000, 31.845, 5e-4), (100000, 56.845, 4e-4), (300000, 136.845, 3e-4),
         (600000, 226.845, 2e-4), (1000000, 306.845, 1e-4)]
# 법인세(과세표준 백만원): 2억 이하 10%, 200억 이하 20%, 3,000억 이하 22%, 초과 25% — 2026-01-01 이후 개시 사업연도 세율과 같음
_CIT = [(0, 0.0, 0.10), (200, 20.0, 0.20), (20000, 3980.0, 0.22), (300000, 65580.0, 0.25)]
# 재산세 별도합산(토지): 2억 이하 0.2%, 10억 이하 0.3%, 초과 0.4%
_PROP_SEP = [(0, 0.0, 0.002), (200, 0.4, 0.003), (1000, 2.8, 0.004)]
# 종합부동산세 별도합산: 200억 이하 0.5%, 400억 이하 0.6%, 초과 0.7%
_CRT_SEP = [(0, 0.0, 0.005), (20000, 100.0, 0.006), (40000, 220.0, 0.007)]

RATES = {
    "local_income_tax_of_cit": 0.10,          # 지방소득세 = 법인세의 10%
    "reg_license_tax": 0.004,                 # 법인설립 등록면허세 = 자본금 0.4%
    "edu_tax_on_reg": 0.20,                   # 지방교육세 = 등록면허세의 20%
    "prop_fair_ratio": 0.70,                  # 재산세 공정시장가액비율
    "prop_separate_rate": 0.002,              # 분리과세 0.2%
    "prop_urban_rate": 0.0014,                # 도시지역분 0.14%
    "prop_edu": 0.20,                         # 재산세분 지방교육세 20%
    "crt_deduction": 8000.0,                  # 종부세 별도합산 공제 80억(백만원)
    "crt_fair_ratio": 1.00,                   # 종부세 토지분 공정시장가액비율(종부세법 시행령 제2조의4 ②, 2022년분부터 100%. 95%는 2021년분)
    "crt_rural": 0.20,                        # 농어촌특별세 = 종부세의 20%
    "bldg_acq_housing": 0.0316,               # 건물 원시취득 주택분(취득 2.8 + 농특 0.2 + 교육 0.16)
    "bldg_acq_nonhousing": 0.0316,            # 비주택(과밀억제권역 밖)
    "bldg_acq_nonhousing_overcrowded": 0.0508,  # 비주택(과밀억제권역 법인 중과, 엑셀 값)
    "hug_land_rate": 0.00133,                 # 분양보증 대지비 보증료율(엑셀 값, 등급별로 다름)
    "hug_bldg_rate": 0.00189,                 # 분양보증 건축비 보증료율(엑셀 값)
    "school_levy": 0.004,                     # 학교용지부담금 = 공동주택 분양가격의 4/1000(학교용지법 제5조의2, 2025-06-21 이후 분양공고분. 전에는 8/1000)
    "school_min_units": 300,                  # 학교용지부담금 대상 규모(같은 법 제2조, 전에는 100세대)
    "utility_connection_won_per_py": 50000,   # 인입공사분담금 5만원/평(엑셀 값)
    "vat": 0.10,
    "bldg_std_price_won_m2": 2419990,         # 건물신축가격기준액(엑셀 값, 구조지수 1 가정)
    "land_misc_pct": 0.001,                   # 토지취득 부대비용 = 토지비의 0.1%(엑셀 값)
    "legal_reserve_of_dividend": 0.10,        # 이익준비금 = 이익배당액의 1/10 이상(상법 제458조, 자본금의 1/2까지)
    "pfv_min_payout": 0.90,                   # PFV 배당소득공제 요건: 배당가능이익의 90% 이상 배당(법인세법 제51조의2)
}


def vat_in_price(gross: float, bldg_ratio: float) -> float:
    """VAT 포함 분양가 중 건물분 부가세 = 분양가 × 건물 비율 × 10/110(포함가 ÷ 1.1의 10%). 토지분은 면세."""
    v = RATES["vat"]
    return gross * bldg_ratio * v / (1 + v)


def school_levy_applies(units: float, officetel: bool = False, unit_excl_m2: float | None = None) -> bool:
    """학교용지부담금 대상: 300세대 이상 공동주택. 오피스텔은 전용 40㎡ 초과 120㎡ 이하만(시행령 제1조의2, 바닥난방·부엌·욕실을 갖춘 것으로 봄)."""
    if units < RATES["school_min_units"]:
        return False
    return not officetel or 40 < (unit_excl_m2 or 0) <= 120


def registry_fee(v_mil: float) -> float:
    return _bracket(max(v_mil, 0.0), _REG)


def corp_registry_fee(v_mil: float) -> float:
    return _bracket(max(v_mil, 0.0), _CORP_REG)


def appraisal_fee(v_mil: float) -> float:
    return _bracket(max(v_mil, 0.0), _APPR)


def corporate_tax(base_mil: float) -> float:
    """법인세 + 지방소득세(법인세의 10%)."""
    if base_mil <= 0:
        return 0.0
    t = _bracket(base_mil, _CIT)
    return t * (1 + RATES["local_income_tax_of_cit"])


def pfv_corporate_tax(pre_tax_mil: float, payout_pct: float | None = None) -> dict:
    """PFV 법인세(세전이익 기준, 배당소득공제 반영). 금액 백만원.

    법인세법 제51조의2: 배당가능이익의 90% 이상을 배당하면 그 배당액을 소득에서 뺀다.
    배당가능이익 = 세후이익 − 이익준비금(상법 제458조: 배당액의 1/10)이라 배당 D = 비율 × (세전 − 법인세) ÷ 1.1.
    과세표준 = 세전이익 − D(공제 요건을 못 채우면 0을 뺌), 법인세 = 구간세율 × (1 + 지방소득세 10%).
    법인세가 과세표준에, 과세표준이 다시 배당에 물리는 고정점은 구간마다 닫힌 식으로 풀고 가장 큰 값을 고른다
    (세율이 누진이라 각 구간 직선은 실제 세액 아래에 있어, 가장 큰 해가 진짜 해).
    이익준비금 한도(자본금의 1/2)는 넘지 않는다고 본다. payout_pct 는 배당가능이익 대비 %, 비우면 100%."""
    pay = 100.0 if payout_pct is None else float(payout_pct)
    r = RATES["legal_reserve_of_dividend"]
    loc = 1 + RATES["local_income_tax_of_cit"]
    c = pay / 100 / (1 + r) if pay / 100 >= RATES["pfv_min_payout"] - 1e-12 else 0.0
    pre = float(pre_tax_mil)
    if pre <= 0:
        return {"pre_tax": pre, "payout_pct": pay, "qualified": c > 0, "distributable": 0.0, "dividend": 0.0,
                "reserve": 0.0, "base": 0.0, "tax": 0.0}
    base = max(((1 - c) * pre + loc * c * (cum - rate * lo)) / (1 - loc * c * rate) for lo, cum, rate in _CIT)
    tax = corporate_tax(base)
    dist = (pre - tax) / (1 + r)
    div = pay / 100 * dist
    return {"pre_tax": pre, "payout_pct": pay, "qualified": c > 0, "distributable": dist, "dividend": div,
            "reserve": div * r, "base": base, "tax": tax}


def pfv_setup_cost(capital_mil: float) -> float:
    """PFV 설립: 등록면허세 + 지방교육세 + 법무사(법인설립)."""
    reg = capital_mil * RATES["reg_license_tax"]
    return reg + reg * RATES["edu_tax_on_reg"] + corp_registry_fee(capital_mil)


def land_property_tax(official_value_mil: float, separate: bool) -> float:
    """토지분 재산세 등(재산세 + 도시지역분 + 지방교육세). separate=True 면 분리과세, 아니면 별도합산."""
    base = official_value_mil * RATES["prop_fair_ratio"]
    if separate:
        t = base * RATES["prop_separate_rate"]
    else:
        t = _bracket(base, _PROP_SEP)
    urban = base * RATES["prop_urban_rate"]
    return t + urban + t * RATES["prop_edu"]


def land_comprehensive_tax(official_value_mil: float) -> float:
    """종합부동산세(별도합산) + 농특세, 재산세 상당액 공제 반영."""
    base = max((official_value_mil - RATES["crt_deduction"]) * RATES["crt_fair_ratio"], 0.0)
    if base <= 0:
        return 0.0
    gross = _bracket(base, _CRT_SEP)
    prop_part = _bracket(base * RATES["prop_fair_ratio"], _PROP_SEP)
    net = max(gross - prop_part, 0.0)
    return net * (1 + RATES["crt_rural"])
