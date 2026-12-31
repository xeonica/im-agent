"""공사비 산정 — 사용자 제공 '공사비·총사업비 산정 템플릿 v2'(2026-12-02 기준)의 계산 순서를 코드로 옮김.

두 방식
  detailed() : 세부공종 원가계산(템플릿 산출방식 1). 조달청 공공건축물 DB 유형별 공종 ㎡당 단가 × 연면적
               → 재료·노무·경비 → 제비율(간접노무·기타경비·법정 보험료·산안비 등) → 일반관리비·이윤 → 도급공사비
               → 설계·감리·CM·인허가·예비비 → 총공사비, VAT.
  rough()    : 용도별 단가표 개산(산출방식 2). 한국부동산원 건물신축단가표 2025 × 공사비지수 보정, 지하층 할증.
duration()   : 국토부 2026 적정 공사기간 가이드라인 부록5 산정공식 + 준비·정리기간.

숫자 원칙
  - 요율·단가는 imagent/data/cost/template_2026-12.yaml(템플릿에서 추출, 원출처 기재)만 쓴다.
  - 템플릿이 '가정치'로 둔 값(설계 3.5%·감리 2%·CM 1%·예비비 5%·지하 할증 10%)은
    ASSUMED 에 모으고, 결과 표에 '템플릿 가정치 — 확인 필요'로 표시한다.
  - 공사 중 물가상승률은 건설공사비지수 최근 3년 연평균(2026-12-31 사용자 결정). 지수가 모자랄 때만 템플릿 3%.
  - 공공 원가계산(예정가격) 체계라 민간 도급과 차이가 있다(템플릿 주석). 도급률로 조정한다.
"""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

import yaml

DATA = Path(__file__).resolve().parent.parent / "data" / "cost" / "template_2026-12.yaml"
M2_PER_PY = 3.3058          # 템플릿 '평 환산' 값
SOURCE_ID = "COST_TEMPLATE"
SOURCE_TITLE = "사용자 제공 공사비·총사업비 산정 템플릿 v2(2026-12-02 기준)"

# 템플릿 '입력' 시트에서 '가정치'로 표시된 값(출처 아님 → 결과에 확인 필요로 남김)
ASSUMED = {
    "design_pct": 3.5, "supervision_pct": 2.0, "cm_pct": 1.0, "contingency_pct": 5.0,
    "escalation_pct": 3.0, "below_premium_pct": 10.0, "contract_rate_pct": 100.0,
    "prep_days": 45, "cleanup_days": 30,
}
# 가이드라인 예시값(준비 45일: 공동주택 예시, 정리 30일: 준공 전 1개월 범위)


@lru_cache(maxsize=1)
def data() -> dict:
    return yaml.safe_load(DATA.read_text(encoding="utf-8"))


def db_types() -> list[str]:
    return list(data()["db_types"])


def _bracket(rows, amount, key="min_won"):
    pick = rows[0]
    for r in rows:
        if amount >= r[key]:
            pick = r
    return pick


def _period_idx(months):
    idx = 0
    for i, m in enumerate(data()["rates"]["period_min_months"]):
        if months >= m:
            idx = i
    return idx


INDEX_AUTO = Path(__file__).resolve().parent.parent / "data" / "cost" / "index_auto.yaml"  # 패키지 안(배포에 포함)
INDEX_KOSIS = ("397", "DT_39701_A003")          # 건설공사비지수(한국건설기술연구원), 월별
_index_live: dict[str, dict] = {}                # 이번 실행에서 KOSIS 로 새로 받은 달(파일 저장 없이)


def index_series() -> list[dict]:
    """템플릿의 공사비지수 + 자동 갱신분(imagent/data/cost/index_auto.yaml, 이번 실행 KOSIS 수신분). 같은 달은 템플릿 우선."""
    rows = {r["ym"]: dict(r, src="template") for r in data()["index"]}
    extra = {}
    if INDEX_AUTO.exists():
        for r in (yaml.safe_load(INDEX_AUTO.read_text(encoding="utf-8")) or {}).get("index", []):
            extra[r["ym"]] = dict(r, src="kosis")
    extra.update(_index_live)
    for ym, r in extra.items():
        if ym not in rows and r.get("nonres") is not None and r.get("res") is not None:
            rows[ym] = r
    return [rows[k] for k in sorted(rows)]


def parse_kosis_index(rows: list[dict]) -> dict[str, dict]:
    """KOSIS 건설공사비지수 응답 → {'2026.10': {'nonres':…, 'res':…}}. 이름에 '비주거'·'주거'가 든 분류만 쓴다."""
    out: dict[str, dict] = {}
    for r in rows:
        name = f"{r.get('region') or ''} {r.get('item') or ''}".replace(" ", "")
        per, v = str(r.get("period") or ""), r.get("value")
        if len(per) != 6 or v is None:
            continue
        kind = "nonres" if "비주거" in name else "res" if "주거" in name else None
        if kind:
            out.setdefault(f"{per[:4]}.{per[4:]}", {})[kind] = float(v)
    return {k: v for k, v in out.items() if "nonres" in v and "res" in v}


def refresh_index(client, months: int = 12, save: bool = False) -> list[str]:
    """KOSIS 에서 최근 공사비지수를 받아 템플릿에 없는 달을 더한다. save=True 면 index_auto.yaml 에 저장(CLI)."""
    from ..collect import apis_ext
    rows, _ = apis_ext.kosis(client, INDEX_KOSIS[0], INDEX_KOSIS[1], obj_l1="ALL", prd_se="M", recent=months)
    got = parse_kosis_index(rows)
    have = {r["ym"] for r in index_series()}
    new = sorted(k for k in got if k not in have)
    for k in got:
        _index_live[k] = dict(got[k], ym=k, src="kosis")
    if save and new:
        d = yaml.safe_load(INDEX_AUTO.read_text(encoding="utf-8")) if INDEX_AUTO.exists() else None
        d = d or {"index": []}
        d["index"] += [{"ym": k, **got[k]} for k in new]
        INDEX_AUTO.parent.mkdir(parents=True, exist_ok=True)
        INDEX_AUTO.write_text("# KOSIS 건설공사비지수(DT_39701_A003) 자동 갱신분 — imagent cost --update-index\n"
                              + yaml.safe_dump(d, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return new


def index_value(ym: str | None = None, kind: str = "nonres") -> tuple[str, float]:
    s = index_series()
    if ym is None:
        r = s[-1]
        return r["ym"], r[kind]
    r = next(x for x in s if x["ym"] == ym)
    return r["ym"], r[kind]


def index_year_avg(year: int, kind: str = "nonres") -> float:
    v = [x[kind] for x in index_series() if x["ym"].startswith(f"{year}.")]
    return sum(v) / len(v)


ESC_YEARS = 3       # 사용자 결정(2026-12-31): 공사 중 물가상승률 = 건설공사비지수 최근 3년 연평균 상승률
KIND_NAME = {"nonres": "비주거", "res": "주거"}


def index_escalation(kind: str = "nonres", years: int = ESC_YEARS) -> dict | None:
    """건설공사비지수 최근 years 년 연평균 상승률(복리) = (최신 달 ÷ years 년 전 같은 달)^(1/years) − 1.
    지수가 모자라면 None(그때는 템플릿 가정치 3%)."""
    s = {r["ym"]: r for r in index_series()}
    ym1 = max(s)
    y, m = ym1.split(".")
    ym0 = f"{int(y) - years}.{m}"
    if ym0 not in s or not s[ym0].get(kind) or not s[ym1].get(kind):
        return None
    i0, i1 = s[ym0][kind], s[ym1][kind]
    pct = round(((i1 / i0) ** (1 / years) - 1) * 100, 2)
    return {"pct": pct, "ym0": ym0, "ym1": ym1, "i0": i0, "i1": i1, "kind": kind, "years": years,
            "basis": f"건설공사비지수({KIND_NAME[kind]}) {ym0} {i0} → {ym1} {i1}, 최근 {years}년 연평균 {pct}%"}


def esc_rate(kind: str = "nonres", pct: float | None = None) -> tuple[float, str]:
    """쓸 연 상승률과 근거. 입력값 > 공사비지수 최근 3년 평균 > 템플릿 가정치 3%."""
    if pct is not None:
        return pct, "입력값"
    ie = index_escalation(kind)
    if ie:
        return ie["pct"], ie["basis"]
    return ASSUMED["escalation_pct"], f"템플릿 가정치 {ASSUMED['escalation_pct']}%(공사비지수 3년치 없음) — 확인 필요"


def escalation_factor(months_to_start: float, construction_months: float, pct: float | None = None,
                      kind: str = "nonres") -> float:
    """작성시점 → 공사 중간시점(착공 + 공기/2)까지 연 상승률 복리(템플릿 입력 3번)."""
    r = esc_rate(kind, pct)[0] / 100
    return (1 + r) ** ((months_to_start + construction_months / 2) / 12)


def db_unit(db_type: str) -> dict:
    """유형별 ㎡당 직접공사비: 세부(관급 제외)·관급, 공종별 합계."""
    if db_type not in data()["db_types"]:
        raise ValueError(f"공사비 DB 유형이 아님: {db_type} (가능: {', '.join(db_types())})")
    sub = gov = 0.0
    by_trade: dict[str, list] = {}
    for it in data()["db_items"]:
        v = it["won_m2"][db_type] or 0.0
        if it["gov"]:
            gov += v
        else:
            sub += v
        t = by_trade.setdefault(it["trade"], [0.0, 0.0])
        t[1 if it["gov"] else 0] += v
    return {"sub": sub, "gov": gov, "by_trade": by_trade, "meta": data()["db_meta"][db_type]}


def detailed(gfa_m2: float, db_type: str, construction_months: float, months_to_start: float = 0,
             extra_won: float = 0.0, env_kind: str = "주택 외 건축", factor: float = 1.0,
             contract_rate_pct: float | None = None, permit_won: float = 0.0,
             design_pct=None, supervision_pct=None, cm_pct=None, contingency_pct=None,
             escalation_pct=None, vat_exempt_pct: float = 0.0) -> dict:
    """세부공종 원가계산(템플릿 '원가계산서' 시트와 같은 순서). 금액 단위: 원."""
    u = db_unit(db_type)
    m = u["meta"]
    mat_r, lab_r, exp_r = m["mat_r"], m["lab_r"], m["exp_r"]
    sub, gov = u["sub"] * gfa_m2 * factor, u["gov"] * gfa_m2 * factor
    esc_pct, esc_basis = esc_rate("nonres", escalation_pct)
    f = escalation_factor(months_to_start, construction_months, esc_pct)
    base = sub + gov + extra_won
    esc = base * (f - 1)
    direct = base + esc
    # 요율 판정용 추정금액(템플릿: 물가 반영 직접공사비 × (1 + DB 간접비율 + 일관·이윤·VAT 비율)), 추정가격 = ÷1.1
    est_amount = direct * (1 + m["ind_r"] + m["gpv_r"])
    est_price = est_amount / 1.1
    R = data()["rates"]
    pi = _period_idx(construction_months)
    mat = ((sub + extra_won) * mat_r + gov) * f
    dlab = (sub + extra_won) * lab_r * f
    ilab_r = _bracket(R["indirect_labor"], direct)["rates"][pi]
    ilab = dlab * ilab_r
    labor = dlab + ilab
    dexp = (sub + extra_won) * exp_r * f
    L = R["legal"]
    emp_r = _bracket(R["employment"], est_amount)["rate"]
    health = dlab * L["건강보험료"]["rate"]
    if est_amount >= 80_000_000_000:
        saf = R["safety"][-1]
    else:
        saf = _bracket(R["safety"][:-1], mat + dlab)
    oth_r = _bracket(R["other_exp"], direct)["rates"][pi]
    sub_r = _bracket(R["subcon_guarantee"], est_price)["rate"]
    exp_lines = [
        ("산출경비(직접경비)", dexp, exp_r, "(세부+별도)×경비비율"),
        ("산재보험료", labor * L["산재보험료"]["rate"], L["산재보험료"]["rate"], "노무비×율"),
        ("고용보험료", labor * emp_r, emp_r, "노무비×율(추정금액 등급)"),
        ("건강보험료", health, L["건강보험료"]["rate"], "직접노무비×율"),
        ("노인장기요양보험료", health * L["노인장기요양보험료"]["rate"], L["노인장기요양보험료"]["rate"], "건강보험료×율"),
        ("연금보험료", dlab * L["연금보험료"]["rate"], L["연금보험료"]["rate"], "직접노무비×율"),
        ("퇴직공제부금비", dlab * L["퇴직공제부금비"]["rate"], L["퇴직공제부금비"]["rate"], "직접노무비×율"),
        ("산업안전보건관리비", (mat + dlab) * saf["rate"] + saf["base"], saf["rate"], "(재료비+직접노무비)×율+기초액"),
        ("환경보전비", direct * R["environment"][env_kind], R["environment"][env_kind], f"직접공사비×율({env_kind})"),
        ("기타경비", (mat + labor) * oth_r, oth_r, "(재료비+노무비)×율"),
        ("하도급대금 지급보증서 발급수수료", direct * sub_r, sub_r, "직접공사비×율"),
        ("건설기계대여대금 지급보증", direct * L["건설기계대여대금 지급보증"]["rate"],
         L["건설기계대여대금 지급보증"]["rate"], "직접공사비×율"),
        ("석면피해구제분담금·임금채권부담금",
         labor * (L["석면피해구제분담금"]["rate"] + L["임금채권부담금"]["rate"]),
         L["석면피해구제분담금"]["rate"] + L["임금채권부담금"]["rate"], "노무비×율"),
    ]
    expense = sum(x for _, x, _, _ in exp_lines)
    net = mat + labor + expense
    gp = _bracket(R["gm_profit"], est_price)
    gm = net * gp["gm"]
    profit = (labor + expense + gm) * gp["profit"]
    total_cost = net + gm + profit
    cr = (ASSUMED["contract_rate_pct"] if contract_rate_pct is None else contract_rate_pct) / 100
    contract = total_cost * cr
    dp = ASSUMED["design_pct"] if design_pct is None else design_pct
    sp = ASSUMED["supervision_pct"] if supervision_pct is None else supervision_pct
    cp = ASSUMED["cm_pct"] if cm_pct is None else cm_pct
    cg = ASSUMED["contingency_pct"] if contingency_pct is None else contingency_pct
    design, superv, cm = contract * dp / 100, contract * sp / 100, contract * cp / 100
    soft = design + superv + cm + permit_won
    cont = (contract + soft) * cg / 100
    tot = contract + soft + cont
    vat = tot * 0.10 * (1 - vat_exempt_pct / 100)
    lines = [
        ("Ⅰ 직접공사비", "세부공종 직접공사비(관급 제외)", sub, None),
        ("Ⅰ 직접공사비", "관급자재 상당액", gov, None),
        ("Ⅰ 직접공사비", "별도공사", extra_won, None),
        ("Ⅰ 직접공사비", "물가상승 반영분", esc, f - 1),
        ("Ⅰ 직접공사비", "직접공사비 계", direct, None),
        ("Ⅱ 순공사원가", "재료비", mat, mat_r),
        ("Ⅱ 순공사원가", "직접노무비", dlab, lab_r),
        ("Ⅱ 순공사원가", "간접노무비", ilab, ilab_r),
        *[("Ⅱ 순공사원가", n, x, r) for n, x, r, _ in exp_lines],
        ("Ⅱ 순공사원가", "순공사원가 계", net, None),
        ("Ⅱ 순공사원가", "일반관리비", gm, gp["gm"]),
        ("Ⅱ 순공사원가", "이윤", profit, gp["profit"]),
        ("Ⅱ 순공사원가", "도급공사비(VAT 별도)", contract, cr),
        ("Ⅲ 시행 측", "설계비", design, dp / 100),
        ("Ⅲ 시행 측", "감리비", superv, sp / 100),
        ("Ⅲ 시행 측", "CM/PM비", cm, cp / 100),
        ("Ⅲ 시행 측", "인허가·측량·지반조사 등", permit_won, None),
        ("Ⅲ 시행 측", "예비비", cont, cg / 100),
        ("Ⅲ 시행 측", "총공사비(VAT 별도)", tot, None),
        ("Ⅲ 시행 측", "부가가치세", vat, 0.10),
    ]
    trades = [(t, (a + g) * gfa_m2 * factor) for t, (a, g) in u["by_trade"].items()]
    return {"method": "detailed", "db_type": db_type, "gfa_m2": gfa_m2, "esc_factor": f,
            "esc_pct": esc_pct, "esc_basis": esc_basis,
            "sub": sub, "gov": gov, "direct": direct, "material": mat, "direct_labor": dlab, "labor": labor,
            "expense": expense, "net": net, "gm": gm, "profit": profit, "contract": contract,
            "design": design, "supervision": superv, "cm": cm, "permit": permit_won, "contingency": cont,
            "total_ex_vat": tot, "vat": vat, "est_amount": est_amount, "est_price": est_price,
            "est_amount_pre_esc": base * (1 + m["ind_r"] + m["gpv_r"]),
            "lines": lines, "trades": trades, "meta": m}


def rough(above_m2: float, below_m2: float, use: str, construction_months: float, months_to_start: float = 0,
          extra_won: float = 0.0, factor: float = 1.0, permit_won: float = 0.0, below_premium_pct=None,
          design_pct=None, supervision_pct=None, cm_pct=None, contingency_pct=None, escalation_pct=None,
          index_kind: str = "nonres", base_year: int = 2025, vat_exempt_pct: float = 0.0, above_factor: float = 1.0, mix=None) -> dict:
    """용도별 단가표 개산(템플릿 '공사비_개산' 시트). 설계·감리·CM 은 직접공사비 대비(템플릿과 같음).
    above_factor: 지상층만 곱하는 보정(예: 공동주택 고층 보정) — 지하층 단가는 보정 전 지상 단가 기준.
    mix: 복합 건물이면 [(용도, 지상 면적㎡), ...] — 지상층을 용도별 단가로 나눠 계산(지하는 주 용도 단가 기준)."""
    up = data()["unit_prices"]
    if use not in up:
        raise ValueError(f"단가표 용도가 아님: {use} (가능: {', '.join(up)})")
    ixm, cur = index_value(kind=index_kind)
    adj = cur / index_year_avg(base_year, index_kind)
    unit_above = up[use]["won_m2"] * adj * factor
    bp = ASSUMED["below_premium_pct"] if below_premium_pct is None else below_premium_pct
    unit_below = unit_above * (1 + bp / 100)
    unit_above = unit_above * above_factor
    parts = None
    if mix:
        for u, _ in mix:
            if u not in up:
                raise ValueError(f"단가표 용도가 아님: {u}")
        parts = [{"use": u, "m2": m2, "unit": up[u]["won_m2"] * adj * factor * above_factor} for u, m2 in mix if m2 > 0]
        mixed = sum(x["m2"] for x in parts)
        if mixed and abs(mixed - above_m2) > 1:
            parts.append({"use": use, "m2": above_m2 - mixed, "unit": unit_above})
        a = sum(x["m2"] * x["unit"] for x in parts)
        unit_above = a / above_m2 if above_m2 else unit_above
    else:
        a = above_m2 * unit_above
    b = below_m2 * unit_below
    esc_pct, esc_basis = esc_rate(index_kind, escalation_pct)
    f = escalation_factor(months_to_start, construction_months, esc_pct)
    base = a + b + extra_won
    esc = base * (f - 1)
    direct = base + esc
    dp = ASSUMED["design_pct"] if design_pct is None else design_pct
    sp = ASSUMED["supervision_pct"] if supervision_pct is None else supervision_pct
    cp = ASSUMED["cm_pct"] if cm_pct is None else cm_pct
    cg = ASSUMED["contingency_pct"] if contingency_pct is None else contingency_pct
    design, superv, cm = direct * dp / 100, direct * sp / 100, direct * cp / 100
    soft = design + superv + cm + permit_won
    cont = (direct + soft) * cg / 100
    tot = direct + soft + cont
    vat = tot * 0.10 * (1 - vat_exempt_pct / 100)
    lines = [
        ("A 직접공사비", "지상층 건축공사", a, unit_above),
        ("A 직접공사비", "지하층 건축공사", b, unit_below),
        ("A 직접공사비", "별도공사", extra_won, None),
        ("A 직접공사비", "물가상승 반영분", esc, f - 1),
        ("A 직접공사비", "직접공사비 계", direct, None),
        ("B 간접공사비", "설계비", design, dp / 100),
        ("B 간접공사비", "감리비", superv, sp / 100),
        ("B 간접공사비", "CM/PM비", cm, cp / 100),
        ("B 간접공사비", "인허가·측량·지반조사 등", permit_won, None),
        ("C 예비비", "예비비", cont, cg / 100),
        ("", "총공사비(VAT 별도)", tot, None),
        ("D 부가가치세", "부가가치세", vat, 0.10),
    ]
    return {"method": "rough", "use": use, "above_factor": above_factor, "index_adj": adj, "index_ym": ixm, "index_cur": cur, "unit_above": unit_above, "unit_below": unit_below,
            "esc_factor": f, "esc_pct": esc_pct, "esc_basis": esc_basis, "direct": direct, "contract": direct, "design": design, "supervision": superv, "cm": cm,
            "permit": permit_won, "contingency": cont, "total_ex_vat": tot, "vat": vat,
            "est_amount_pre_esc": base * 1.1, "gfa_m2": above_m2 + below_m2, "lines": lines,
            "mix": parts, "below_m2": below_m2, "base_above": a, "base_below": b}


# 국토부 「2026년 적정 공사기간 확보를 위한 가이드라인」 부록5 시설물별 산정공식(작업기간 Y, 일, 비작업일수 포함)
def duration(kind: str, gfa_m2: float, floors_above: float, floors_below: float, cost_eok: float) -> dict:
    """kind: housing(공동주택 공식) | other(기타 건축물 공식). cost_eok: 총공사비(추정금액 근사, 억원)."""
    A, G, B, C = gfa_m2 / 100, floors_above, floors_below, cost_eok
    if kind == "housing":
        y = -21.674 + 7.953 * G + 116.835 * math.log(C)
        formula = "공동주택: Y = −21.674 + 7.953G + 116.835ln(C)"
    else:
        y = -68.550 + 18.192 * B + 12.079 * G - 5.25 * math.log(A) + 167.632 * math.log(C)
        formula = "기타 건축물: Y = −68.550 + 18.192B + 12.079G − 5.25ln(A) + 167.632ln(C)"
    days = y + ASSUMED["prep_days"] + ASSUMED["cleanup_days"]
    return {"work_days": y, "total_days": days, "months": round(days / 365 * 12), "months_raw": days / 365 * 12,
            "formula": formula}


# 국토교통부 고시 제2026-488호(2026-09-15) 「분양가상한제 적용주택의 기본형건축비 및 가산비용」 지상층건축비
# (주택공급면적 기준, 천원/㎡, 주거전용 60㎡ 초과~85㎡ 이하 행). 층수 구간 상한 → 단가. 50층 이상 구간은 고시에 없음
BASIC_BUILD_SOURCE = "국토교통부 고시 제2026-488호 기본형건축비 지상층건축비(전용 60~85㎡, 천원/㎡)"
BASIC_BUILD_FLOORS = ((5, 2293), (10, 2454), (15, 2302), (25, 2328), (30, 2365), (35, 2402), (40, 2440), (45, 2472), (49, 2549))
BASIC_BUILD_BASE = 25          # 비교 기준 구간 16~25층(일반 아파트 단가표가 담는 층수로 봄)


def floor_factor(floors_above: float) -> dict:
    """26층 이상: 해당 층수 구간 단가 ÷ 16~25층 단가. 25층 이하는 1(줄이지 않음). 50층 이상은 46~49층 값을 쓰고 표시."""
    fa = int(floors_above)
    base = dict(BASIC_BUILD_FLOORS)[BASIC_BUILD_BASE]
    if fa <= BASIC_BUILD_BASE:
        return {"factor": 1.0, "note": f"{fa}층 — 25층 이하라 보정 없음"}
    lo = 0
    for top, v in BASIC_BUILD_FLOORS:
        if fa <= top:
            return {"factor": v / base, "note": f"{BASIC_BUILD_SOURCE} {lo + 1}~{top}층 {v:,} ÷ 16~25층 {base:,}"}
        lo = top
    v = BASIC_BUILD_FLOORS[-1][1]
    return {"factor": v / base, "note": f"{BASIC_BUILD_SOURCE} 46~49층 {v:,} ÷ 16~25층 {base:,} — {fa}층은 50층 이상 초고층이라 "
                                         "고시 구간 밖(초고층 가산 미반영, 확인 필요)"}


def ppy(won: float, m2: float) -> float:
    """원 → 만원/평."""
    return won / (m2 / M2_PER_PY) / 1e4
