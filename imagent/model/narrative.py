"""서술 문장 자동 작성 — 현업 IM 의 '✓ ~임' 서술(투자 하이라이트·입지·임대·매각·리스크)을 수집·모델 값으로 채운다.

원칙
- 문장 속 숫자는 모두 딜의 Fact(수집·모델·가정) 값을 format_value 로 옮긴 것이다. 새 숫자를 만들지 않는다.
  파생값(역 개수, 민감도 범위 등)이 필요하면 먼저 model Fact 로 저장한 뒤 그 값을 쓴다.
- 근거 값이 빈칸이면 그 구절은 빼고, 문장 전체의 근거가 없으면 빈칸으로 둔다.
- 판단이 들어가는 표현(역세권·집중 등)은 규칙으로만 붙이고, 근거가 없는 주장은 '확인 필요'로 적는다.
- 사람이 쓴 문장(assumptions.yaml narrative)이 있으면 그대로 두고 덮어쓰지 않는다.
- 문체·구성만 현업 IM 을 참고했고, 특정 딜의 문장은 옮기지 않았다.
"""
from __future__ import annotations

from ..facts import Fact
from ..fmt import format_value

AUTO_NOTE = "자동 작성(수집·모델 값 기반) — 검토 필요"
_ATTACH = {"억원", "%", "%p", "㎡", "m", "만원/평", "원/평", "평", "개월", "년", "배", "명", "가구", "개",
           "건", "세대", "년차", "층", "만원", "원/㎡"}


_WHOLE = {"%", "개월", "년", "세대", "m", "㎡", "개", "건", "명", "가구", "층", "년차"}


def josa(s: str, pair: str) -> str:
    """s 뒤에 붙일 조사(을/를, 이/가, 은/는, 과/와, 으로/로)를 받침에 맞춰 고른다."""
    t = s.rstrip()
    while t.endswith(")") and "(" in t:
        t = t[:t.rindex("(")].rstrip()
    if not t:
        return pair[1]
    ch = t[-1]
    if "가" <= ch <= "힣":
        jong = (ord(ch) - 0xAC00) % 28
        if pair == "으로":
            return "로" if jong in (0, 8) else "으로"
        return pair[0] if jong else pair[1]
    if ch.isdigit():                              # 영·일·삼·육·칠·팔 은 받침 있음, 일·칠·팔 은 ㄹ
        if pair == "으로":
            return "으로" if ch in "036" else "로"
        return pair[0] if ch in "013678" else pair[1]
    if pair == "으로":
        return "로"
    return pair[1]                                # %, m, ㎡ 등은 받침 없음으로 읽음


def J(s: str, pair: str) -> str:
    return s + josa(s, pair)


class Missing(Exception):
    pass


class W:
    """한 문장 자리를 쓰는 도구: v(경로) 로 값을 꺼내고, 쓴 값을 pieces·inputs 에 남긴다."""

    def __init__(self, deal):
        self.deal = deal
        self.inputs: list[str] = []
        self.pieces: list[str] = []

    def f(self, path: str) -> Fact:
        f = self.deal.get(path)
        if f.is_blank:
            raise Missing(path)
        return f

    def v(self, path: str, spec: str | None = None, unit: bool | str = True) -> str:
        """값을 문장용 글자로. unit=True 면 Fact 단위를 붙이고, 문자열이면 그 단위로 대신 붙인다."""
        f = self.f(path)
        val = f.value
        isnum = isinstance(val, (int, float)) and not isinstance(val, bool)
        if spec is None and isnum:
            if isinstance(val, int) or (float(val).is_integer() and f.unit in _WHOLE):
                spec = ",.0f"
            elif f.unit == "배":
                spec = ".2f"
        s = format_value(val, f.unit, spec)
        if isnum and unit:
            u = unit if isinstance(unit, str) else (f.unit or "")
            s += u if (u in _ATTACH or not isinstance(unit, bool)) else f" {u}"
        self.inputs.append(path)
        self.pieces.append(s)
        return s

    def num(self, path: str):
        f = self.f(path)
        if not isinstance(f.value, (int, float)):
            raise Missing(path)
        return f.value

    def has(self, *paths) -> bool:
        return all(not self.deal.get(p).is_blank for p in paths)

    def opt(self, fn) -> str:
        """빈칸이면 빈 문자열(구절 생략)."""
        try:
            return fn() or ""
        except Missing:
            return ""

    def clauses(self, *fns, sep=", ") -> str | None:
        out = []
        for fn in fns:
            try:
                s = fn()
            except Missing:
                continue
            if s:
                out.append(s)
        return sep.join(out) if out else None


def _end(s: str | None) -> str | None:
    if not s:
        return None
    s = s.strip()
    return s if s.endswith(("임", "함", "됨", "음", "필요", ")")) else s + "임"


# ------------------------------------------------------------------ 파생값
def _derive(deal):
    st = (deal.table("nearby_stations") or {}).get("rows") or []
    if st:
        deal.set("location.stations_count", Fact.model(len(st), "개", ["tables.nearby_stations"], "반경 1.5km 역 수"))
    rows = (deal.table("exit_grid") or {}).get("rows") or []
    vals = [r[k].value for r in rows for k in r if k.startswith("v") and isinstance(r[k], Fact)
            and isinstance(r[k].value, (int, float))]
    if vals:
        src = ["tables.exit_grid"]
        deal.set("returns.exit_grid_irr_min_pct", Fact.model(round(min(vals), 2), "%", src, "매각 Cap×임대율 격자 최저"))
        deal.set("returns.exit_grid_irr_max_pct", Fact.model(round(max(vals), 2), "%", src, "매각 Cap×임대율 격자 최고"))
    rows = (deal.table("sensitivity") or {}).get("rows") or []
    for key in ("profit", "l_irr", "margin"):
        vals = [r[key].value for r in rows if isinstance(r.get(key), Fact) and isinstance(r[key].value, (int, float))]
        if vals:
            u = rows[0][key].unit
            deal.set(f"returns.sens_{key}_min", Fact.model(round(min(vals), 2), u, ["tables.sensitivity"], "민감도 최저"))
            deal.set(f"returns.sens_{key}_max", Fact.model(round(max(vals), 2), u, ["tables.sensitivity"], "민감도 최고"))
    parcels = (deal.table("parcels") or {}).get("rows") or []
    zones = []
    for r in parcels:
        z = r.get("zoning")
        if isinstance(z, Fact) and z.value and z.value not in zones:
            zones.append(z.value)
    if zones:
        deal.set("site.zoning", Fact.model(", ".join(zones), None, ["tables.parcels[*].zoning"], "필지 용도지역"))


# ------------------------------------------------------------------ 공통 문장
def location(w: W):
    a = w.clauses(lambda: f"본건은 {w.v('site.address_input')}에 위치함")
    def st():
        m = w.num("location.nearest_station_m")
        s = f"최근접 지하철역은 {w.v('location.nearest_station')}(직선거리 {w.v('location.nearest_station_m')})"
        return s + (josa(s, "으로") + " 역세권 입지임" if m <= 500 else josa(s, "이가")[0:0] + "임")
    b = w.clauses(st)
    c = w.clauses(lambda: f"반경 1.5km 안에 지하철역 {w.v('location.stations_count')}가 분포함")
    s = " ".join(_end(x) + "." for x in (a, b, c) if x)
    return s.rstrip(".") or None


def access(w: W):
    def pop():
        yr = w.v("location.stats_year", unit=False)
        return (f"배후 행정동({w.v('location.adm_name')})의 인구는 {w.v('location.population', unit='명')}, "
                f"가구는 {w.v('location.households', unit='가구')}, 사업체는 {w.v('location.businesses', unit='개')}"
                f"({yr}년 기준)로 상주·업무 수요 기반을 확인함")
    s = w.clauses(pop)
    if s:
        t = w.opt(lambda: f"종사자 수는 {w.v('location.workers', unit='명')}임")
        s += ". " + (t or "종사자 수는 확인 필요")
    return s


def planning(w: W):
    z = w.clauses(lambda: f"본건 필지의 용도지역은 {w.v('site.zoning')}임")
    items = w.clauses(lambda: f"구역면적 {w.v('planning.zone_area_m2')}",
                      lambda: f"상한 용적률 {w.v('planning.far_max_pct')}",
                      lambda: f"최고높이 {w.v('planning.height_max_m')}",
                      lambda: f"계획 세대수 {w.v('planning.units_planned')}")
    p = w.clauses(lambda: f"{w.v('planning.notice_no')}({w.v('planning.notice_date')}) 기준 {J(items, '이가')} 적용됨"
                  if items else None)
    if not p:
        p = "적용 용적률·높이 등 인허가 지표는 고시·지구단위계획 원문 확인 필요"
    return ". ".join(x for x in (z, p) if x)


# ------------------------------------------------------------------ 개발
def _neg(w: W, *paths) -> bool:
    """값 중 하나라도 0보다 작으면 True(빈칸은 건너뜀)."""
    for p in paths:
        try:
            if w.num(p) < 0:
                return True
        except Missing:
            pass
    return False


def dev_thesis(w: W):
    head = w.opt(lambda: f"{w.v('site.dong')} 소재 {w.v('deal.sector')} 개발사업으로") \
        or w.opt(lambda: f"{w.v('deal.sector')} 개발사업으로")
    if _neg(w, "returns.profit"):
        # 손실 딜은 '목표'처럼 읽히지 않게 사실만 쓴다
        body = w.clauses(lambda: f"총투자비 {J(w.v('cost.tdc'), '이가')} 총수입 {w.v('revenue.total')}보다 커 "
                                 f"사업이익 {J(w.v('returns.profit') + '(매출 대비 ' + w.v('returns.margin_pct') + ')', '으로')} 손실이 산정됨. "
                                 "토지비·분양가·공사비 조건 재검토 필요")
        if body:
            return f"본건은 {head}, 현재 가정에서는 {body}" if head else f"본 개발사업은 현재 가정에서 {body}"
    body = w.clauses(lambda: f"총투자비 {J(w.v('cost.tdc'), '을를')} 투입하여 총수입 {w.v('revenue.total')}, "
                             f"사업이익 {w.v('returns.profit')}(매출 대비 {w.v('returns.margin_pct')})을 목표로 함")
    if body:
        body = body.replace(")을 목표", ")" + josa(body[:body.rindex(")을")+1], "을를") + " 목표")
        return f"본건은 {head} {body}" if head else f"본 개발사업은 {body}"
    return f"본건은 {head} 사업수지는 가정 입력 후 산정 예정임(확인 필요)" if head else None


def dev_pricing(w: W):
    a = w.clauses(lambda: f"주변 실거래 {w.v('market.comps_count')}의 평당가 중위값은 {w.v('market.comps_ppy_median', unit='만원')}"
                          + w.opt(lambda: f", 상위 25%는 {w.v('market.comps_ppy_p75', unit='만원')}"))
    b = w.clauses(lambda: f"본건 85㎡ 이하 계획 분양가는 공급평당 {w.v('model_inputs.price_small_ppy', unit='만원')}으로, "
                          "실거래(전용 기준)와 면적 기준이 달라 비교 시 환산 확인 필요")
    c = w.clauses(lambda: f"토지 실거래 {w.v('market.land_comps_count')}의 대지 평당가 중위값은 "
                          f"{w.v('market.land_ppy_median', unit='만원')}, 본건 토지비는 대지 평당 {w.v('cost.land_ppy', unit='만원')}임")
    parts = [x for x in (_end(a), b, c) if x]
    return ". ".join(parts) if parts else None


def dev_schedule(w: W):
    s = w.clauses(lambda: f"토지 취득 후 {w.v('model_inputs.months_to_start')} 뒤 착공",
                  lambda: f"공사기간 {w.v('model_inputs.construction_months')}",
                  lambda: f"준공 후 {w.v('model_inputs.months_after_completion')} 안에 청산")
    return s + "하는 일정을 가정함" if s else None


def dev_sensitivity(w: W):
    return w.clauses(lambda: f"민감도 시나리오별 사업이익은 {w.v('returns.sens_profit_min')}~{w.v('returns.sens_profit_max')} 범위로 산정됨")


def dev_risks(w: W):
    r1 = w.clauses(lambda: f"토지 취득 후 착공까지 {w.v('model_inputs.months_to_start')}로 가정하며, 인허가가 늦어지면 브릿지 금융비가 늘어남",
                   lambda: "고시 지표 확보 여부는 원문 대조로 확인 필요", sep=". ")
    r2 = w.clauses(lambda: f"최종 분양률 {w.v('model_inputs.sale_rate_pct')}, 분양기간 {w.v('model_inputs.sale_months')}로 가정함",
                   lambda: f"매출 대비 사업이익률 {w.v('returns.margin_pct')} 기준 분양가 하락 영향은 민감도 표로 점검함", sep=". ")
    r3 = w.clauses(lambda: f"공사비 {w.v('cost.construction')}(연면적 평당 {w.v('model_inputs.construction_ppy', unit='만원')})으로 가정함",
                   lambda: f"본PF 금리는 {w.v('model_inputs.pf_rate_pct')}로 가정함",
                   lambda: (f"최대 추가 출자 필요액은 {w.v('returns.peak_shortfall')}임" if w.num('returns.peak_shortfall') > 0
                            else "자기자본·브릿지·PF로 사업비가 충당되어 추가 출자는 필요 없는 것으로 산정됨"), sep=". ")
    r4 = w.clauses(lambda: f"청산 시 사업이익 {w.v('returns.profit')}, 자기자본 IRR {w.v('returns.equity_irr_pct')}로 예상하며 "
                           "분양이 늦어지면 PF 상환 일정 조정이 필요할 수 있음")
    return {"risk_1": _end(r1), "risk_2": _end(r2), "risk_3": _end(r3), "risk_4": _end(r4)}


# ------------------------------------------------------------------ 실물
def op_thesis(w: W):
    head = w.opt(lambda: f"{w.v('site.dong')} 소재 {w.v('deal.sector')} 자산으로")
    buy = w.clauses(lambda: f"매입가 {w.v('cost.purchase_price')}" + w.opt(lambda: f"(평당 {w.v('cost.price_ppy', unit='만원')})"),
                    lambda: f"Going-in Cap {w.v('returns.going_in_cap_pct')}")
    tgt = w.clauses(lambda: f"보유기간 평균 배당수익률 {w.v('returns.avg_coc_pct')}",
                    lambda: f"자기자본 IRR {w.v('returns.levered_irr_pct')}")
    if not (buy or tgt):
        return None
    s = "본건은 " + (head + " " if head else "")
    if buy:
        s += buy + "에 매입하여 "
    if tgt:
        if _neg(w, "returns.avg_coc_pct", "returns.levered_irr_pct"):
            s += J(tgt, "으로") + " 산정되어 마이너스 수익률이 포함됨. 매입가·임대 조건·차입 구조 재검토 필요"   # 손실은 목표로 쓰지 않음
        else:
            s += J(tgt, "을를") + " 목표로 함"
    return s.strip()


def op_tenancy(w: W):
    a = w.clauses(lambda: f"임차인 {w.v('tenancy.tenant_count', unit='개사')}",
                  lambda: f"임대면적 {w.v('tenancy.leased_area_py')}",
                  lambda: f"WALE {w.v('tenancy.wale_area_yr')}(면적 가중)")
    b = None
    try:
        top = w.num("tenancy.top_tenant_share_pct")
        x = f"최대 임차인 비중은 {w.v('tenancy.top_tenant_share_pct')}"
        b = x + (josa(x, "으로") + " 임차인 집중도가 높아 갱신 협의 관리가 필요함" if top >= 30 else "임")
    except Missing:
        pass
    c = None
    try:
        sh = w.num("tenancy.max_expiry_share_pct")
        x = f"{w.v('tenancy.max_expiry_year')} 만기 면적 비중이 {w.v('tenancy.max_expiry_share_pct')}"
        c = x + josa(x, "으로") + (" 만기 집중에 대비한 사전 임대 마케팅이 필요함" if sh >= 30 else " 만기가 분산되어 있음")
    except Missing:
        pass
    parts = [x for x in (_end(a), b, c) if x]
    return ". ".join(parts) if parts else None


def op_market(w: W):
    def label(path):
        f = w.f(path)
        est = any(i.startswith("estimates.") for i in (f.inputs or [])) or (f.note or "").startswith("추정")
        return "추정 — 확인 필요" if est else "가정"
    a = w.clauses(lambda: f"시장 임대료는 월 평당 {w.v('model_inputs.rent_ppy', unit='원')}, "
                          f"관리비는 월 평당 {w.v('model_inputs.mgmt_ppy', unit='원')}({label('model_inputs.rent_ppy')})으로 반영함")
    b = w.clauses(lambda: f"안정화 임대율은 {w.v('model_inputs.occupancy_pct')}로 가정함")
    c = w.clauses(lambda: f"주변 실거래 {w.v('market.comps_count')}의 평당가 중위값은 {w.v('market.comps_ppy_median', unit='만원')}임")
    parts = [x for x in (a, b, c) if x]
    return ". ".join(parts) if parts else None


def op_leasing(w: W):
    a = w.clauses(lambda: f"임대료 연 {w.v('model_inputs.rent_growth_pct')} 상승",
                  lambda: f"렌트프리 연 {w.v('model_inputs.rent_free_months', unit='개월')}",
                  lambda: f"안정화 임대율 {w.v('model_inputs.occupancy_pct')}")
    a = a + "를 가정함" if a else None
    if a:
        a = a[: -len("를 가정함")] + josa(a[: -len("를 가정함")], "을를") + " 가정함"
    b = w.clauses(lambda: f"{w.v('tenancy.max_expiry_year')} 만기 면적은 만기 전 재계약·사전 마케팅으로 공실 기간을 줄이는 전략임")
    parts = [x for x in (a, b) if x]
    return ". ".join(parts) if parts else None


def op_exit(w: W):
    a = w.clauses(lambda: f"보유 {w.v('model_inputs.hold_years')} 후 매각 Cap {J(w.v('model_inputs.exit_cap_pct'), '을를')} 적용하면 "
                          f"예상 매각가는 {w.v('returns.exit_value')}"
                          + w.opt(lambda: f"(평당 {w.v('returns.exit_ppy', unit='만원')})") + "임")
    def cagr():
        g = w.num("returns.price_cagr_pct")
        f = w.f("returns.price_cagr_pct")
        txt = format_value(abs(g), f.unit, ".2f") + "%"
        w.inputs.append("returns.price_cagr_pct")
        w.pieces.append(txt)
        return f"매입가 대비 연 {txt} " + ("상승" if g >= 0 else "하락") + " 수준임"
    b = w.clauses(cagr)
    c = w.clauses(lambda: f"자기자본 IRR이 0%가 되는 손익분기 매각 Cap은 {w.v('returns.breakeven_exit_cap_pct')}임")
    parts = [x for x in (a, b, c) if x]
    return ". ".join(parts) if parts else None


def op_sensitivity(w: W):
    return w.clauses(lambda: f"1년차 원리금을 감당하는 손익분기 공실률은 {w.v('returns.breakeven_vacancy_pct')}임",
                     lambda: f"보유기간 최저 DSCR은 {w.v('returns.min_dscr')}임", sep=". ")


def op_exit_sens(w: W):
    return w.clauses(lambda: f"매각 Cap·임대율 변화에 따른 자기자본 IRR은 {w.v('returns.exit_grid_irr_min_pct')}~"
                             f"{w.v('returns.exit_grid_irr_max_pct')} 범위임")


def op_risks(w: W):
    r1 = w.clauses(lambda: f"대출 금리 {w.v('model_inputs.loan_rate_pct')} 기준 최저 DSCR은 {w.v('returns.min_dscr')}이며, "
                           "금리 상승 시 배당 감소 폭은 금리 민감도로 점검함")
    r2 = w.clauses(lambda: f"손익분기 공실률은 {w.v('returns.breakeven_vacancy_pct')}임",
                   lambda: f"최대 임차인 비중이 {w.v('tenancy.top_tenant_share_pct')}로 주요 임차인 퇴거 시 영향 확인 필요", sep=". ")
    r3 = w.clauses(lambda: f"매각 Cap이 {w.v('returns.breakeven_exit_cap_pct')}를 넘으면 자기자본 손실이 발생하며, "
                           "매각 시점 시장 상황에 따라 매각 시기를 조정함")
    return {"risk_1": _end(r1), "risk_2": _end(r2), "risk_3": _end(r3)}


DEV = {"thesis": dev_thesis, "location": location, "access": access, "planning": planning,
       "pricing": dev_pricing, "schedule": dev_schedule, "sensitivity": dev_sensitivity}
OP = {"thesis": op_thesis, "location": location, "access": access, "tenancy": op_tenancy, "market": op_market,
      "leasing": op_leasing, "exit": op_exit, "sensitivity": op_sensitivity, "exit_sensitivity": op_exit_sens}


def compose(deal, kind: str) -> dict[str, tuple[str, list[str], list[str]]]:
    """{문장 자리: (문장, 근거 경로, 문장에 넣은 값 조각)} — 테스트에서 숫자 출처 대조에 쓴다."""
    _derive(deal)
    gens = DEV if kind == "development" else OP
    out = {}
    for key, fn in gens.items():
        w = W(deal)
        try:
            s = fn(w)
        except Missing:
            s = None
        if s:
            out[key] = (_end(s), w.inputs, w.pieces)
    w = W(deal)
    risks = (dev_risks if kind == "development" else op_risks)(w)
    for key, s in risks.items():
        if s:
            # 위험 문장마다 근거를 따로 모으기 위해 다시 계산
            w2 = W(deal)
            s2 = (dev_risks if kind == "development" else op_risks)(w2)[key]
            out[key] = (s2, w2.inputs, w2.pieces)
    return out


def build(deal, kind: str) -> int:
    """비어 있는 narrative.* 만 채운다. 채운 개수를 돌려준다."""
    n = 0
    for key, (text, inputs, _) in compose(deal, kind).items():
        cur = deal.get(f"narrative.{key}")
        if not cur.is_blank and cur.source_id != "MODEL":
            continue                      # 사람이 쓴 문장 우선
        if not inputs:                    # 근거 값이 하나도 없는 안내 문장은 빈칸 + 메모로 둔다
            deal.set(f"narrative.{key}", Fact.blank(None, f"검토자 작성 문장 자리 — {text}"))
            continue
        deal.set(f"narrative.{key}", Fact.model(text, None, sorted(set(inputs)), AUTO_NOTE))
        n += 1
    if n:
        deal.meta["auto_narrative"] = n
    return n
