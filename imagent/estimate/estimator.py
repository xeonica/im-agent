"""빈 가정값 추정 — 공개자료·법령·사용자 공사비 템플릿으로 '추정값'을 만들어 estimates.* 에 쓴다.

원칙
- 사용자가 넣은 값(assumptions.*)과 수집·고시값이 늘 먼저다. 추정값은 모델 입력의 마지막 대체 경로.
- 추정값은 모두 출처가 있고 status="review", 메모 첫머리가 "추정 — 확인 필요".
- 출처가 없는 항목(토지비, 지하 연면적 비율, 평형 구성 등)은 추정하지 않고 빈칸 사유만 남긴다.
- 시장조사 값은 리서치 회사 안내문·리포트가 1순위(사용자 규칙 2026-12-17). benchmarks.yaml 의 rank 참조.
"""
from __future__ import annotations

import statistics
from functools import lru_cache
from pathlib import Path

import yaml

from ..facts import Fact, Source
from ..cost import costcalc
from .. import sectors
from . import scale_review

HERE = Path(__file__).resolve().parent
NOTE = "추정 — 확인 필요: "

# 섹터 → 공사비 산정 방식(사용자 템플릿 산출방식 1·2)
COST_METHOD = {
    "housing": ("rough", "아파트", "res", "주택(신축)"),
    "office": ("detailed", "업무시설 통합(일반청사+대형청사)", "nonres", "주택 외 건축"),
    "datacenter": ("detailed", "첨단연구시설", "nonres", "주택 외 건축"),
    "logistics": ("rough", "창고", "nonres", "주택 외 건축"),
    "hotel": ("detailed", "기숙사", "nonres", "주택 외 건축"),
    "retail": ("rough", "근린생활시설", "nonres", "주택 외 건축"),
    "rental_housing": ("rough", "아파트", "res", "주택(신축)"),
    "senior_housing": ("rough", "아파트", "res", "주택(신축)"),
    "officetel": ("rough", "오피스텔", "res", "주택 외 건축"),
}
COST_METHOD_NOTE = {
    "officetel": "조달청 DB에 오피스텔 유형이 없어 템플릿 산출방식 2(건물신축단가표 2025 '오피스텔'(주거용 평균, 시스템에어컨 제외) × "
                 "주거용 공사비지수 보정)를 씀. 지하 비율 30%는 공개 근거 없음",
    "housing": "조달청 DB에 공동주택 유형이 없어 템플릿 산출방식 2(건물신축단가표 2025 '아파트' × 주거용 공사비지수 보정)를 씀. "
               "26층 이상은 국토부 기본형건축비 층수별 비율로 고층 보정(50층 이상 초고층 가산·주상복합 사양 할증은 없음). "
               "지하층 단가는 공사비 템플릿 가정(지상 +10%)인데, 국토교통부 기본형건축비 고시(제2026-488호)는 지하층을 지하층면적 "
               "㎡당 123.3만원, 지상층(16~25층, 전용 60~85㎡)을 주택공급면적 ㎡당 232.8만원으로 정함(면적 기준이 달라 약 53%는 참고용) "
               "— 지하 할증의 공개 근거는 없음. 분양 공동주택 연면적은 정비계획 고시 표본 배율(용적률 제외 면적 = 지상의 76.2%), 다른 용도의 지하 비율 30%는 공개 근거 없음",
    "office": "템플릿 산출방식 1(조달청 DB '업무시설 통합' 세부공종 원가계산). 프라임급 사양은 공통 보정계수로 조정 필요",
    "datacenter": "템플릿 산출방식 1(조달청 DB '첨단연구시설'). 수변전·UPS·냉각 등 데이터센터 전용 설비는 별도공사로 넣어야 함",
    "logistics": "조달청 DB에 물류창고 유형이 없어 템플릿 산출방식 2(건물신축단가표 2025 '창고' × 비주거 공사비지수)를 씀. "
                 "저온 냉동·냉장 설비, 램프·도크 특수 사양은 별도공사로 넣어야 함",
    "hotel": "조달청 DB·단가표에 호텔 유형이 없어 객실형 숙박 구조가 가장 가까운 '기숙사'(템플릿 산출방식 1)를 대용. "
             "연회·주방·FF&E·브랜드 사양은 별도공사로 넣어야 함",
    "retail": "조달청 DB에 판매시설 유형이 없어 템플릿 산출방식 2(건물신축단가표 2025 '근린생활시설' × 비주거 공사비지수)를 씀. "
              "대형 쇼핑몰의 아트리움·에스컬레이터·주차 램프 사양은 별도공사로 넣어야 함",
    "rental_housing": "조달청 DB에 공동주택 유형이 없어 템플릿 산출방식 2(건물신축단가표 2025 '아파트' × 주거용 공사비지수)를 씀. "
                      "기숙사·코리빙의 공용 라운지·가구 사양은 별도공사로 넣어야 함",    "senior_housing": "조달청 DB에 노인복지주택 유형이 없어 템플릿 산출방식 2(건물신축단가표 2025 '아파트' × 주거용 공사비지수)를 씀. "
                      "커뮤니티·식당·의료 연계 공간 등 시니어 사양 할증은 없음(설계안 단가로 바꿀 것)",
}
NONRES_COST_USE = "오피스텔"   # 비주거 나머지 면적의 단가표 용도(구성 미상이라 추정)
OFFICE_GU = {"CBD": ("중구", "종로구"), "GBD": ("강남구", "서초구"), "YBD": ("영등포구", "마포구")}


@lru_cache(maxsize=1)
def bench() -> dict:
    return yaml.safe_load((HERE / "benchmarks.yaml").read_text(encoding="utf-8"))


VACANCY_AUTO = Path(__file__).resolve().parents[2] / "data" / "market" / "vacancy_auto.yaml"


def vacancy_observations() -> list[dict]:
    """공실률 관측값: benchmarks.yaml(사람이 확인해 넣은 값) + vacancy_auto.yaml(리포트 수집기가 찾은 값)."""
    b = bench()
    obs = [dict(o, rank=b["sources"].get(o["source"], {}).get("rank", 9)) for o in
           b["values"]["office_vacancy_pct"].get("observations", [])]
    if VACANCY_AUTO.exists():
        auto = yaml.safe_load(VACANCY_AUTO.read_text(encoding="utf-8")) or {}
        obs += [dict(o, rank=o.get("rank", 1), auto=True) for o in auto.get("observations", [])]
    return obs


def vacancy_latest(zone: str | None):
    """그 권역 값이 있는 관측 중 기준일이 가장 최근인 것(같으면 rank 우선) → (공실률, 출처ID, 기간 표기, 발행처)."""
    cands = [o for o in vacancy_observations() if zone and o.get("by_region", {}).get(zone) is not None]
    if not cands:
        return None
    o = sorted(cands, key=lambda o: (str(o["as_of"]), -o.get("rank", 9)))[-1]
    pub = (bench()["sources"].get(o["source"], {}).get("publisher") or o.get("publisher") or o["source"]).split("(")[0].strip()
    return float(o["by_region"][zone]), o["source"], o.get("label") or str(o["as_of"]), pub


def add_vacancy_observation(source_id: str, title: str, as_of: str, label: str, by_region: dict,
                            publisher: str, url: str | None = None, path: Path | None = None) -> bool:
    """리포트 수집기가 찾은 분기 공실률을 vacancy_auto.yaml 에 더한다(같은 출처·기준일이 있으면 건너뜀)."""
    path = Path(path or VACANCY_AUTO)
    d = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None
    d = d or {"observations": []}
    if any(o["source"] == source_id and str(o["as_of"]) == as_of for o in d["observations"]):
        return False
    d["observations"].append({"source": source_id, "title": title, "publisher": publisher, "url": url,
                              "as_of": as_of, "label": label, "by_region": by_region, "rank": 1})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# 리서치사 리포트 수집기가 자동으로 더한 공실률(사람 확인 전) — 틀리면 줄을 지우면 됨\n"
                    + yaml.safe_dump(d, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return True


def hug_initial() -> dict:
    """HUG 지역별 초기분양률 → {지역: (값, 출처 id, 분기 이름)}. 기본 표(2분기) 위에 더 최근 분기에서 확인된 지역만 덮어씀."""
    h = bench()["values"]["hug_initial_sale_pct"]
    out = {k: (v, h["source"], "2026년 2분기") for k, v in h["by_region"].items()}
    for ob in h.get("newer") or []:
        for k, v in ob["by_region"].items():
            out[k] = (v, ob["source"], ob["label"])
    return out


def region_of(address: str | None) -> dict:
    a = address or ""
    sido = None
    for k, names in {"서울": ("서울",), "경기": ("경기",), "인천": ("인천",),
                     "5대광역시·세종": ("부산", "대구", "광주", "대전", "울산", "세종")}.items():
        if any(n in a for n in names):
            sido = k
            break
    big = {"서울": "서울", "경기": "수도권", "인천": "수도권"}.get(sido, sido or "기타지방")
    office = next((k for k, gus in OFFICE_GU.items() if any(g in a for g in gus)), "ETC") if sido == "서울" else None
    return {"sido": sido, "price_region": big, "initial_region": sido or "기타지방", "office": office,
            "known": bool(address)}


PRICE_CHECK_RATIO = 1.5     # 분석 기본값(공개 출처 없음) — 직접환원 매입가와 실거래 환산가 차이 경고 배수


SIZE_BAND = (1 / 3, 3.0)   # 분석 기본값(공개 출처 없음) — 매매 비교에 쓸 연면적 배율 범위


class Estimator:
    def __init__(self, deal, spec: dict, kind: str | None, cost_kind: str | None = None):
        self.deal, self.spec, self.kind = deal, spec, kind
        self.cost_kind = cost_kind or kind      # 공사비 산정 방식(물류 개발은 엔진은 오피스, 공사비는 창고)
        self.rows: list[dict] = []
        self.sources_added: set[str] = set()

    # ---------------------------------------------------------------- 공통
    def known(self, name):
        """사용자·수집값(추정 제외) 중 첫 값."""
        if name not in self.spec:
            return None
        for p in self.spec[name][0]:
            if p.startswith("estimates."):
                continue
            f = self.deal.get(p)
            if not f.is_blank:
                return f.value
        return None

    def value(self, name):
        v = self.known(name)
        if v is not None:
            return v
        f = self.deal.get(f"estimates.{name}")
        return None if f.is_blank else f.value

    def _src(self, sid):
        if sid in self.sources_added:
            return sid
        s = bench()["sources"].get(sid)
        if sid == costcalc.SOURCE_ID:
            s = {"title": costcalc.SOURCE_TITLE, "publisher": "사용자 제공", "as_of": "2026-12"}
        self.deal.add_source(Source(id=sid, title=s["title"], publisher=s.get("publisher"), url=s.get("url"),
                                    as_of=str(s.get("as_of")) if s.get("as_of") else None, method="document",
                                    note=f"추정값 근거(우선순위 {s.get('rank', '-')})"))
        self.sources_added.add(sid)
        return sid

    def put(self, name, value, unit, sid, basis, inputs=(), fact_source: Fact | None = None):
        """name 이 비어 있을 때만 추정값을 쓴다. fact_source 를 주면 그 값의 출처(고시 등 이미 장부에 있는 출처)를 쓴다."""
        if name not in self.spec or self.known(name) is not None or value is None:
            return False
        if any(r["name"] == name and r["src"] != "빈칸" for r in self.rows):     # 이번 추정에서 이미 채운 값(먼저 쓴 근거 우선)
            return False
        if fact_source is not None and fact_source.source_id:
            f = Fact(value=value, unit=unit, source_id=fact_source.source_id, method=fact_source.method or "document",
                     status="review", note=NOTE + basis, as_of=fact_source.as_of)
        elif sid == "MODEL":
            f = Fact.model(value, unit, list(inputs), note=NOTE + basis)
            f.status = "review"
        else:
            f = Fact(value=value, unit=unit, source_id=self._src(sid), method="document", status="review",
                     note=NOTE + basis, as_of=str(bench()["sources"].get(sid, {}).get("as_of") or "") or None)
        self.deal.set(f"estimates.{name}", f)
        self.rows = [r for r in self.rows if r["name"] != name]     # 앞서 남긴 빈칸 사유는 지운다
        self.rows.append({"name": name, "desc": self.spec[name][2], "value": f, "unit": unit or "",
                          "basis": basis, "src": sid})
        return True

    def blank_reason(self, name, reason):
        if any(r["name"] == name for r in self.rows):
            return
        if name in self.spec and self.known(name) is None and self.deal.get(f"estimates.{name}").is_blank:
            self.rows.append({"name": name, "desc": self.spec[name][2],
                              "value": Fact.blank(unit=self.spec[name][1], note=reason),
                              "unit": self.spec[name][1] or "", "basis": reason, "src": "빈칸"})

    def const(self, name, key):
        c = bench()["constants"][key]
        return self.put(name, c["value"], c["unit"], c["source"], c["note"])

    # ---------------------------------------------------------------- 단계
    def run(self):
        addr = self.deal.meta.get("address") or self.deal.get("site.address_input").value
        rg = region_of(addr)
        for n, g in (self.deal.meta.get("given_estimates") or {}).items():      # 사업 파일에서 근거와 함께 넘어온 추정값이 먼저
            self.put(n, g["value"], g["unit"], "MODEL", g["note"], ["deal.name"])
        self.const("acq_tax_pct", "acq_tax_pct")
        if self.kind == "housing" and self.deal.meta.get("sector") == "dev_officetel":
            self.officetel_market(rg)
        elif self.kind == "housing":
            self.housing_market(rg)
        if self.kind == "office" and self.cost_kind == "office":
            self.office_market(rg)
        if self.deal.meta.get("sector") == "op_office":     # 실물 오피스: 단가가 원/평/월
            self.office_market(rg, scale=1e4, unit="원/평/월")
        if self.deal.meta.get("sector") in self.RES_RENT:   # 임대주택: 아파트 월세 실거래
            self.residential_rent()
        self.far_legal()
        scale_review.guarded(self, scale_review.envelope)      # 규모검토가 실패해도 IM 은 만든다. 용적률이 실제로 들어가는지 — 세대수·층수 추정보다 먼저
        self.design_defaults()
        if self.kind == "housing" and self.deal.meta.get("sector") == "dev_officetel":
            self.officetel_units()
        self.nonres_sale()
        self.rental_sale()
        self.floors()
        scale_review.guarded(self, scale_review.tables)
        self.schedule()
        self.cost()
        self.statutory_costs(rg)
        for k in ("bridge_rate_pct", "bridge_fee_pct", "pf_rate_pct", "pf_fee_pct"):
            self.const(k, k)
        self.exit_cap(rg)           # 자금 추정보다 먼저(자금 추정은 다른 빈칸이 없을 때만 돎)
        if self.deal.meta.get("sector") == "op_mixed":
            self.mixed(rg)          # 복합건물: 용도별 임대료·임대율·Cap(매입가 계산 전에)
        if (self.deal.meta.get("sector") or "").startswith("op_"):
            self.operating(rg)      # 매각 Cap 다음(직접환원 매입가가 Cap 을 씀)
        self.land_cost()
        self.funding()
        for n, why in (("site_area_m2", "대지면적: 획지(순대지) 면적이 고시·대장에서 확인되지 않음(구역면적은 도로·공원 포함)"),
                       ("land_cost", "토지비: 대지면적 또는 인근 같은 용도지역 토지 실거래가 없어 추정 못 함(매매·감정가 필요)"),
                       ("below_ratio_pct", "지하 연면적 비율: 설계안 또는 건축물대장 비교사례 필요(공개 기준값 없음)"),
                       ("units_small", "85㎡ 이하 세대수: 평형 구성 자료 필요"),
                       ("area_small_m2", "세대당 공급면적: 평형 구성 자료 필요"),
                       ("capacity_mw", "수전용량: 한전 협의·설계 자료 필요"),
                       ("price_per_mw", "MW당 매각가: 공개 거래 사례 미확보"),
                       ("nla_py", "임대면적: 설계 면적표 필요"),
                       ("sale_area_py", "분양 면적: 설계안의 용도별 면적표(분양분) 필요"),
                       ("sale_price_ppy", "분양가: 신축 분양가 공개 기준이 없음 — 분양 계획·주변 신규 분양 사례 필요"),
                       ("sale_rate_pct", "분양률: 믿을 만한 공개 통계가 없음 — 분양 계획에 맞춰 입력"),
                       ("opex_ppy", "운영비: 공개 기준값 미확보"),
                       ("exit_cap_pct", "매각 Cap: 이 섹터·지역의 리서치사 기준값이 없음(서울 밖 리테일·임대주택·오피스 등)"),
                       ("permit_cost", "인허가·영향평가 용역: 템플릿 값은 예시값(출처 아님)이라 쓰지 않음"),
                       ("cost_escalation_pct", "공사비 물가상승: 추정 공사비 단가에 이미 공사 중간시점까지 물가(건설공사비지수 최근 3년 연평균)가 반영돼 있어 따로 넣지 않음(계약가 기준 단가를 넣을 때만 입력)"),
                       ("compensation_cost", "보상비: 조서·감정평가 필요(공개 기준값 없음)"),
                       ("eviction_cost", "명도·이주비: 임차인 현황·협의 자료 필요"),
                       ("demolition_cost", "철거공사비: 기존 건축물 연면적은 건축물대장에 있으나 공개 철거 단가가 없음 — 철거 견적 필요"),
                       ("public_contribution_cost", "공공기여 비용: 고시문의 기부채납 내용을 금액으로 바꿀 자료 필요"),
                       ("impact_cost", "영향평가 용역(데이터센터): 전력계통·환경·교통 영향평가 비용의 공개 단가가 없음 — 용역 견적 필요"),
                       ("power_charge", "전기 시설부담금(데이터센터): 한전 전기공급약관상 공급 전압·설비·거리에 따라 달라 주소만으로 정할 공개 단가가 없음 — 한전 공급방안 회신 금액 필요"),
                       ("mgmt_trust_fee_pct", "관리형토지신탁 수수료: 신탁사 제안 요율 필요(공개 기준값 없음)")):
            self.blank_reason(n, why)
        return self.rows

    def local_sale_price(self):
        """주변 아파트 실거래(전용평당 중앙값) → 공급평당 분양가 추정. 시·도 평균(HUG)보다 대상지에 가까운 값.
        거래가 COMPS_MIN_N 건 미만이면 쓰지 않고 HUG 평균으로 넘긴다."""
        d = self.deal
        med, n = d.get("market.comps_ppy_median"), d.get("market.comps_count")
        if med.is_blank or n.is_blank or (n.value or 0) < self.COMPS_MIN_N:
            return
        er = bench()["constants"]["housing_excl_ratio_pct"]["value"]
        v = round(med.value * er / 100, 1)
        basis = (f"주변 아파트 실거래 {n.value:,.0f}건 전용평당 중앙값 {med.value:,.0f}만원 × 전용률 {er}%(분석 기본값) "
                 "= 공급평당. 기존 아파트 거래가 섞여 신축 분양가와 다를 수 있음")
        self.put("price_small_ppy", v, "만원/평", "MODEL", basis, ["market.comps_ppy_median", "market.comps_count"])
        if self.known("units_large"):
            self.put("price_large_ppy", v, "만원/평", "MODEL", basis + ", 85㎡ 초과도 같은 값",
                     ["market.comps_ppy_median", "market.comps_count"])

    COMPS_MIN_N = 10

    def housing_market(self, rg):
        b = bench()["values"]
        d = self.deal
        self.local_sale_price()
        if rg["known"]:
            pr = b["hug_price_won_m2"]["by_region"].get(rg["price_region"])
            if pr:
                v = round(pr * costcalc.M2_PER_PY, 1)
                basis = f"HUG {rg['price_region']} 민간아파트 평균 분양가 {pr:,.1f}만원/㎡ × 3.3058(2026년 11월 기준 12개월 평균)"
                self.put("price_small_ppy", v, "만원/평", "HUG_PRICE_2026_11", basis)
                if self.known("units_large"):
                    self.put("price_large_ppy", v, "만원/평", "HUG_PRICE_2026_11", basis + ", 85㎡ 초과도 같은 평균")
                d.set("market.hug_price_ppy", Fact(value=v, unit="만원/평", source_id=self._src("HUG_PRICE_2026_11"),
                                                   method="document", status="review", note=basis))
                d.set("market.hug_price_region", Fact(value=rg["price_region"], source_id=self._src("HUG_PRICE_2026_11"),
                                                      method="document", note="HUG 분양가 집계 지역"))
            self.hug_sale_rate(rg)
        for path, why in (("market.subscription_ratio", "청약 경쟁률: 청약홈 단지별 경쟁률 수집기가 아직 없어 빈칸(인근 최근 분양 단지 확인 필요)"),
                          ("market.unsold_units", "미분양: 국토부 시군구 미분양 통계 수집기가 아직 없어 빈칸(통계누리 확인 필요)"),
                          ("market.supply_units", "공급(입주 예정): 지역 입주 물량 수집기가 아직 없어 빈칸(부동산원 확인 필요)")):
            if d.get(path).is_blank:
                d.set(path, Fact.blank(unit="세대" if "units" in path else "배", note=why))
        self.const("sale_months", "sale_months")
        self.const("deposit_pct", "deposit_pct")
        self.const("middle_pct", "middle_pct")

    def hug_sale_rate(self, rg, officetel=False):
        """분양률 = HUG 지역별 민간아파트 초기분양률(분양 3~6개월 계약률). 오피스텔은 공개 분양률 통계가 없어 같은 지역 값을 대용."""
        d = self.deal
        hit = hug_initial().get(rg["initial_region"])
        if not hit:
            return False
        ir, sid, lab = hit
        reg = rg["initial_region"]
        basis = f"HUG {reg} 민간아파트 초기분양률 {ir}%({lab}, 분양 개시 3개월 초과~6개월 이하 계약률)"
        rate, notice, npath, put_sid = ir, None, None, sid
        if officetel:
            basis = ("오피스텔 분양률 공개 통계가 없어 " + basis + "을 대용 — 오피스텔 시장과 다를 수 있어 인근 오피스텔 분양 실적으로 확인")
        else:
            npath = next((x for x in ("planning.rev_resi_sale_100m", "planning.notice_rev_total_100m")
                          if not d.get(x).is_blank), None)
            notice = d.get(npath) if npath else None
            if notice is not None:
                rate = 100.0       # 고시 분양수입은 전량 분양 기준 — 고시 준용, 출처도 고시, HUG 값은 참고로만 남김
                basis = f"고시 분양수입({npath}, 전량 분양 기준) 준용 — 참고: {basis}"
                if not notice.source_id or notice.source_id == "MODEL" or notice.method == "model":
                    # 고시 값이 모델 값(총수입만 적힌 고시를 분양수입 한 덩어리로 둔 것 등)이면 출처 id 만 옮기면 입력 경로가 끊김
                    # → 모델 값으로 두고 고시 항목을 입력으로 추적(12-31 점검)
                    put_sid, notice = "MODEL", None
        self.put("sale_rate_pct", rate, "%", put_sid, basis,
                 inputs=[npath] if npath else (), fact_source=notice)
        d.set("market.hug_initial_sale_pct", Fact(value=ir, unit="%", source_id=self._src(sid), method="document",
                                                  status="review", note=f"HUG {reg} 초기분양률({lab})"))
        d.set("market.hug_initial_region", Fact(value=reg, source_id=self._src(sid), method="document",
                                                note="HUG 초기분양률 집계 지역"))
        return True

    def officetel_units(self):
        """오피스텔 호실 수 = (지상 연면적 − 근생) ÷ 같은 법정동 오피스텔 표제부 호당 연면적 중앙값.
        용적률·지하비율 추정 뒤에 돈다(지상 연면적이 그때 정해짐)."""
        d = self.deal
        g = d.get("market.offi_gross_per_unit_m2")
        tot, above = self._gfa()
        if not g.is_blank and g.value and above and not self.known("units_large"):
            comm = (self.value("comm_area_py") or 0) * costcalc.M2_PER_PY
            n = int((above - comm) / g.value)
            if n > 0:
                self.put("units_large", n, "실", "MODEL",
                         f"(지상 연면적 {above:,.0f}㎡ − 근생 {comm:,.0f}㎡) ÷ 호당 연면적 {g.value:,.1f}㎡({g.note}) — "
                         "표제부 연면적·호수에 근생이 섞일 수 있음(설계 면적표로 바꿀 것)",
                         ["market.offi_gross_per_unit_m2", self._path("far_pct"), self._path("site_area_m2")])
        else:
            why = g.note if g.is_blank and g.note else "주변 오피스텔 건축물대장 호당 연면적이 없어 추정 안 함"
            self.blank_reason("units_large", f"오피스텔 호실 수: {why}(설계안 필요)")

    def officetel_market(self, rg=None):
        """오피스텔 분양: 분양가 = 주변 오피스텔 매매 실거래 전용평당 중앙값(호실 면적도 전용이라 전용률 환산 없음).
        분양률은 오피스텔 공개 통계가 없어 같은 지역 HUG 민간아파트 초기분양률을 대용(사용자 2026-12-30 "시장 조사를 통해 채워넣기")."""
        d = self.deal
        med, n = d.get("market.comps_ppy_median"), d.get("market.comps_count")
        if not med.is_blank and not n.is_blank and (n.value or 0) >= self.COMPS_MIN_N:
            self.put("price_large_ppy", med.value, "만원/평", "MODEL",
                     f"주변 오피스텔 매매 실거래 {n.value:,.0f}건 전용평당 중앙값 — 기존 오피스텔 거래라 신축 분양가와 다를 수 있음",
                     ["market.comps_ppy_median", "market.comps_count"])
        else:
            self.blank_reason("price_large_ppy", f"오피스텔 분양가: 주변 오피스텔 매매 실거래가 {self.COMPS_MIN_N}건 미만이라 추정 안 함"
                                                 "(인근 분양 사례 필요)")
        if not (rg and rg["known"] and self.hug_sale_rate(rg, officetel=True)):
            self.blank_reason("sale_rate_pct", "오피스텔 분양률: 지역 초기분양률을 찾지 못함 — 인근 오피스텔 분양 실적 필요")
        ex = d.get("market.offi_excl_median_m2")
        if not ex.is_blank and ex.value:
            self.put("area_large_m2", ex.value, "㎡", "MODEL",
                     f"{ex.note} — 기존 오피스텔 평형이라 신축 평면과 다를 수 있음(설계 면적표로 바꿀 것)",
                     ["market.offi_excl_median_m2"])
        else:
            self.blank_reason("area_large_m2", "호실당 전용면적: 주변 오피스텔 매매 실거래가 없어 추정 안 함(설계안 필요)")
        self.const("sale_months", "sale_months")
        self.const("deposit_pct", "deposit_pct")
        self.const("middle_pct", "middle_pct")

    def office_market(self, rg, scale=1.0, unit="만원/평"):
        from ..collect import leasing
        zone = rg.get("office")
        stats, src = leasing.zone_stats_latest(zone) if zone else (None, leasing.SOURCE)
        if stats and stats.get("rent_ppy"):
            sid = self._lease_src(src)
            ym = src["as_of"].replace("-", ".")
            fb = "" if src is leasing.SOURCE else f" — {leasing.SOURCE['as_of']} 표본 부족으로 직전 월 사용"
            self.put("rent_ppy", round(stats["rent_ppy"] * scale, 2), unit, sid,
                     f"리서치사 임대안내문 {ym} {zone} 명목 임대료 중앙값({stats['n']}건){fb}")
            if stats.get("mgmt_ppy"):
                self.put("mgmt_ppy", round(stats["mgmt_ppy"] * scale, 2), unit, sid,
                         f"리서치사 임대안내문 {ym} {zone} 관리비 중앙값({stats['n_mgmt']}건){fb}")
            if stats.get("deposit_ppy") and "deposit_ppy" in self.spec:
                du = self.spec["deposit_ppy"][1]
                self.put("deposit_ppy", round(stats["deposit_ppy"] * (1e4 if du == "원/평" else 1), 0), du, sid,
                         f"리서치사 임대안내문 {ym} {zone} 보증금 중앙값({stats['n']}건){fb}")
        ob = vacancy_latest(zone)
        if ob is not None:
            vac, sid, label, pub = ob
            if sid not in bench()["sources"]:
                self._auto_src(sid)
            self.put("occupancy_pct", round(100 - vac, 1), "%", sid,
                     f"{pub} {zone} Grade A 공실률 {vac}%({label}) → 임대율 = 100 − 공실률")
        self._lease_market(zone, stats, src, ob, scale, unit)

    def _lease_market(self, zone, stats, src, ob, scale, unit):
        """임대 시장 장(lease_market)용 시장값 — 추정 여부와 상관없이 근거 숫자를 market.* 에 남긴다."""
        d = self.deal

        def mk(path, v, u, sid, note):
            if v is None:
                return
            d.set(path, Fact(value=v, unit=u, source_id=sid, method="document", status="review",
                             as_of=str(bench()["sources"].get(sid, {}).get("as_of") or "") or None, note=note))
        if zone and "USER_INPUT" in d.ledger:
            d.set("market.lease_zone", Fact(value=zone, source_id="USER_INPUT", method="human", note="주소로 정한 권역"))
        if stats and stats.get("rent_ppy"):
            sid = self._lease_src(src)
            ym = src["as_of"].replace("-", ".")
            nd = 0 if scale >= 1e4 else 2
            mk("market.lease_rent_median", round(stats["rent_ppy"] * scale, nd), unit, sid,
               f"리서치사 임대안내문 {ym} {zone} 명목 임대료 중앙값")
            mk("market.lease_mgmt_median", round(stats["mgmt_ppy"] * scale, nd) if stats.get("mgmt_ppy") else None,
               unit, sid, f"리서치사 임대안내문 {ym} {zone} 관리비 중앙값")
            if stats.get("deposit_ppy"):
                mk("market.lease_deposit_median", round(stats["deposit_ppy"] * scale, nd), unit.replace("/월", ""),
                   sid, f"리서치사 임대안내문 {ym} {zone} 보증금 중앙값")
            mk("market.lease_sample_n", int(stats["n"]), "건", sid, f"{ym} {zone} 안내문 표본 수")
        if ob is not None:
            vac, vsid, label, pub = ob
            if vsid in bench()["sources"]:
                self._src(vsid)
            elif vsid not in self.sources_added:
                self._auto_src(vsid)
            mk("market.lease_vacancy_pct", vac, "%", vsid, f"{pub} {zone} Grade A 공실률({label})")
        k = 3.305785 * (1 if scale >= 1e4 else 1e-4)
        sid = self._src("CBRE_SEOUL_FIGURES_2026_Q2")
        nd = 0 if scale >= 1e4 else 2
        mk("market.cbre_rent_nominal", round(self.CBRE_NOMINAL * k, nd), unit, sid,
           f"CBRE 서울 A급 명목 임대료 {self.CBRE_NOMINAL:,}원/㎡/월 × 3.3058")
        mk("market.cbre_rent_effective", round(self.CBRE_EFFECTIVE * k, nd), unit, sid,
           f"CBRE 서울 A급 실질 임대료 {self.CBRE_EFFECTIVE:,}원/㎡/월 × 3.3058(렌트프리 반영)")

    # ---------------------------------------------------------------- 실물 보유(op_*)
    # 섹터 → (대출금리 %, 출처, 근거, 올인 여부). 리테일·호텔은 공개 대출금리 통계가 없어 오피스 값을 대용(표시).
    _OFFICE_RATE = (5.0, "ETODAY_LOAN_2026_12",
                    "삼성증권 집계 서울 오피스 담보대출 2026년 11월 5%대(CD+약 2%p) — 하단 5.0%, 센터필드 2026년 9월 차환 "
                    "올인 5.0%(약정 4.9%)와 같음", True)
    LOAN_RATE = {"op_office": _OFFICE_RATE,
                 "op_retail": (5.0, "ETODAY_LOAN_2026_12", "리테일 담보대출 공개 통계 없음 — 서울 오피스 2026년 11월 5%대 하단 5.0%를 "
                               "대용(리테일은 가산금리가 더 붙을 수 있음)", True),
                 "op_hotel": (5.0, "ETODAY_LOAN_2026_12", "호텔 담보대출 공개 통계 없음 — 서울 오피스 2026년 11월 5%대 하단 5.0%를 "
                              "대용(호텔은 운영 위험으로 가산금리가 더 붙을 수 있음)", True),
                 "op_hotel_lease": (5.0, "ETODAY_LOAN_2026_12", "호텔 담보대출 공개 통계 없음 — 서울 오피스 2026년 11월 5%대 하단 "
                                    "5.0%를 대용(임차형은 임차인 신용에 따라 달라짐)", True),
                 "op_rental_housing": (5.0, "ETODAY_LOAN_2026_12", "임대주택 담보대출 공개 통계 없음 — 서울 오피스 2026년 11월 5%대 "
                                       "하단 5.0%를 대용(주택도시기금 융자·보증 상품이면 더 낮을 수 있음)", True),
                 "op_logistics": (4.74, "ALSQUARE_LOAN_2026_Q2", "물류센터 선순위 담보대출 2026년 1분기 4.74%(올인 비용 미공개 — "
                                  "수수료 별도 확인). 최신 분기 물류 통계 없음 — 오피스는 11월 5%대로 상승 보도", False)}
    # CBRE Seoul Figures 2026 Q2 서울 A급 명목·실질 임대료(원/㎡/월)
    CBRE_NOMINAL, CBRE_EFFECTIVE = 41496, 39036
    LEASE_KIND = ("op_office", "op_logistics", "op_retail", "op_datacenter", "op_hotel_lease", "op_mixed")

    def operating(self, rg):
        """실물 매입 딜의 빈 가정: 건축물대장 연면적, 법정 세율·중개보수, 물가목표, 리서치사 대출금리, 직접환원 매입가."""
        c = bench()["constants"]
        tax, fee = c["acq_tax_pct"], c["brokerage_pct"]
        self._src(tax["source"])
        sec = self.deal.meta.get("sector") or ""
        if sec == "op_rental_housing":
            self.blank_reason("acq_cost_pct", "취득 부대비용: 법인의 주택 취득은 지방세법 제13조의2 중과 대상이고 임대사업자·리츠 감면에 따라 "
                                              "세율이 크게 달라 추정하지 않음 — 세무 확인 후 입력")
            self.blank_reason("nla_py", "임대(전용)면적 합계: 건축물대장 연면적은 공용면적을 포함해 주택 월세 단가(전용평당)와 맞지 않음 — "
                                        "세대별 전용면적 표 필요")
            self.blank_reason("opex_ppy", "운영비: 임대주택 관리·수선·임대관리 수수료의 공개 기준값 없음 — 운영 실적 필요")
            self.blank_reason("occupancy_pct", "임대율: 임대주택 공실률 공개 통계 없음 — 운영 실적 필요")
        if sec == "op_hotel_lease":
            self.blank_reason("rent_ppy", "임차형 호텔 임대료: 마스터리스 계약 조건이 공개되지 않음 — 임대차계약(고정·변동 임대료) 필요")
        self.put("acq_cost_pct", None if sec == "op_rental_housing" else round(tax["value"] + fee["value"], 2), "%", fee["source"],
                 f"취득세 등 {tax['value']}%(지방세법 4%+농특세 0.2%+지방교육세 0.4%) + 중개보수 상한 {fee['value']}%"
                 "(공인중개사법 시행규칙) — 실사·법률 자문비 제외, 과밀억제권역 법인 중과 여부는 세무 확인")
        self.put("exit_cost_pct", fee["value"], "%", fee["source"], f"매각 중개보수 법정 상한 {fee['value']}% — 매각 자문·실사비 제외")
        g = c["inflation_target_pct"]
        for n in ("rent_growth_pct", "opex_growth_pct"):
            self.put(n, g["value"], "%", g["source"], g["note"])
        if sec != "op_rental_housing":
            self.nla_from_register()
            self.nla_from_notice()
        mg = self.value("mgmt_ppy")
        if mg is not None:      # 관리비 정산 관행: 임차인 관리비 ≈ 관리 운영비
            self.put("opex_ppy", mg, self.spec.get("opex_ppy", (0, "원/평/월"))[1], "MODEL",
                     f"임차인 관리비 {mg:,.0f}원/평/월(임대안내문 중앙값)과 같게 둠 — 관리비로 운영비를 정산하는 관행 가정. "
                     "재산세·보험료·PM 보수가 관리비 밖이면 더해야 함", ["estimates.mgmt_ppy"])
        lr = self.LOAN_RATE.get(sec) or (self.LOAN_RATE["op_office"] if sec == "op_mixed" else None)
        if lr:
            if self.put("loan_rate_pct", lr[0], "%", lr[1], f"{lr[2]} — 실행 시점 금리로 바꿀 것") and lr[3]:
                self.put("loan_fee_pct", 0.0, "%", lr[1], f"대출 금리를 수수료 포함 올인 {lr[0]}%로 넣어 취급수수료는 0으로 둠")
        if sec == "op_office":
            rf = round((1 - self.CBRE_EFFECTIVE / self.CBRE_NOMINAL) * 12, 1)
            self.put("rent_free_months", rf, "개월/년", "CBRE_SEOUL_FIGURES_2026_Q2",
                     f"CBRE 서울 A급 실질임대료 {self.CBRE_EFFECTIVE:,}원 ÷ 명목 {self.CBRE_NOMINAL:,}원(㎡당 월, 2026년 2분기) → "
                     f"(1 − 비율) × 12 = 연 {rf}개월 상당(보고서 무상임대기간 '1개월 미만'과 일치). 명목 임대료 기준 입력에 적용")
        for k in ("hold_years", "ltv_pct", "capex_pct", "rent_free_months"):
            self.const(k, k)
        if sec == "op_hotel":
            self.hotel_market(rg)
        self.leasing_costs()
        if sec in self.LEASE_KIND:
            self.holding_tax()
        if sec == "op_mixed":
            self.mixed_price()
        else:
            self.purchase_price()
        self.blank_reason("insurance", "보험료: 공개 기준값 없음 — 재산종합보험 견적 필요(운영비 단가에 들어 있으면 비워 둠)")
        self.bldg_ratio()

    # 복합건물 용도 → 매각 Cap 기준값 섹터(benchmarks exit_cap_pct.by_sector)
    SEG_CAP = {"office": "office", "retail": "retail", "residential": "residential", "hotel": "hotel"}

    def _cap_ref(self, sec, rg):
        """섹터·지역의 리서치사 Cap 기준값 → (값, 출처 id, 근거) 또는 None. exit_cap() 과 같은 지역 규칙."""
        b = bench()["values"]["exit_cap_pct"]["by_sector"].get(sec)
        if not b:
            return None
        seoul = "서울" if rg.get("sido") == "서울" else None
        reg = {"office": rg.get("office"), "retail": seoul, "residential": seoul, "hotel": seoul,
               "logistics": "수도권" if rg.get("sido") in ("서울", "경기", "인천") else None,
               "datacenter": "수도권" if rg.get("sido") in ("서울", "경기", "인천") else None}.get(sec)
        v = b["by_region"].get(reg or "")
        if v is None:
            return None
        return v, b["source"], f"{bench()['sources'][b['source']]['publisher']} {reg} 기준 {v}% — {b['note']}"

    def mixed(self, rg):
        """복합건물 용도별 추정: 오피스는 리서치사 임대안내문·공실률(권역), 모든 용도의 Cap 은 리서치사 섹터 기준값.
        근생·주거·숙박 임대료·임대율은 리서치사 공개 자료가 없어 빈칸(사유 표시) — 지어내지 않음."""
        from ..collect import leasing
        from ..model import mixed_hold as MH
        segs = MH.segments(self.deal)
        if not segs:
            return
        zone = rg.get("office")
        for k in segs:
            n = lambda f, k=k: MH.seg_name(k, f)  # noqa: E731
            lab = MH.SEGS[k]
            sec = self.SEG_CAP.get(k)
            ref = self._cap_ref(sec, rg) if sec else None
            if ref:
                self.put(n("exit_cap_pct"), ref[0], "%", ref[1], f"{lab} 부분: {ref[2]}")
            else:
                self.blank_reason(n("exit_cap_pct"), f"{lab} Cap: 이 용도·지역의 리서치사 Cap 기준값 없음 — 감정평가·거래 사례 필요")
            if k == "office":
                stats, src = leasing.zone_stats_latest(zone) if zone else (None, leasing.SOURCE)
                if stats and stats.get("rent_ppy"):
                    sid = self._lease_src(src)
                    ym = src["as_of"].replace("-", ".")
                    fb = "" if src is leasing.SOURCE else f" — {leasing.SOURCE['as_of']} 표본 부족으로 직전 월 사용"
                    self.put(n("rent_ppy"), round(stats["rent_ppy"] * 1e4, 2), "원/평/월", sid,
                             f"오피스 부분: 리서치사 임대안내문 {ym} {zone} 명목 임대료 중앙값({stats['n']}건){fb}")
                    if stats.get("mgmt_ppy"):
                        self.put(n("mgmt_ppy"), round(stats["mgmt_ppy"] * 1e4, 2), "원/평/월", sid,
                                 f"오피스 부분: 리서치사 임대안내문 {ym} {zone} 관리비 중앙값({stats['n_mgmt']}건){fb}")
                    if stats.get("deposit_ppy"):
                        self.put(n("deposit_ppy"), round(stats["deposit_ppy"] * 1e4, 0), "원/평", sid,
                                 f"오피스 부분: 리서치사 임대안내문 {ym} {zone} 보증금 중앙값({stats['n']}건){fb}")
                else:
                    for f in ("rent_ppy", "mgmt_ppy", "deposit_ppy"):
                        self.blank_reason(n(f), f"오피스 부분: 이 주소 권역의 리서치사 임대안내문 표본 없음(서울 밖 등) — 임대 조건 필요")
                ob = vacancy_latest(zone)
                if ob is not None:
                    vac, sid, label, pub = ob
                    if sid not in bench()["sources"]:
                        self._auto_src(sid)
                    self.put(n("occupancy_pct"), round(100 - vac, 1), "%", sid,
                             f"오피스 부분: {pub} {zone} Grade A 공실률 {vac}%({label}) → 임대율 = 100 − 공실률")
                else:
                    self.blank_reason(n("occupancy_pct"), "오피스 임대율: 이 권역 리서치사 공실률 없음 — 임대 현황 필요")
                if self.known("rent_free_months") is None:      # 렌트프리는 오피스 면적에만(사용자 결정 2026-12-29)
                    rf = round((1 - self.CBRE_EFFECTIVE / self.CBRE_NOMINAL) * 12, 1)
                    self.put(n("rent_free_months"), rf, "개월/년", "CBRE_SEOUL_FIGURES_2026_Q2",
                             f"오피스 부분만: CBRE 서울 A급 실질임대료 {self.CBRE_EFFECTIVE:,}원 ÷ 명목 {self.CBRE_NOMINAL:,}원"
                             f"(㎡당 월, 2026년 2분기) → (1 − 비율) × 12 = 연 {rf}개월 상당. 근생 등 다른 용도는 0")
            elif k == "retail" and self._reb_retail(n, lab):
                pass
            else:
                why = {"retail": "근생·판매 임대료·관리비·보증금·임대율: 리서치사 공개 자료 없음(층·면적·입지 차이가 커서 권역 평균도 없음) — 렌트롤·임대 조건 필요",
                       "residential": "주거 임대료: 주거 실거래 월세는 전용면적 기준이라 연면적 기준 임대면적과 맞지 않음 — 세대별 전용면적·임대 조건 필요",
                       "hotel": "숙박 임대료: 마스터리스·위탁 계약 조건이 공개되지 않음 — 임대차·운영 계약 필요",
                       "other": "기타 용도 임대료: 용도가 여러 가지라 공개 기준값 없음 — 임대 조건 필요"}[k]
                for f in ("rent_ppy", "mgmt_ppy", "deposit_ppy", "occupancy_pct"):
                    self.blank_reason(n(f), why)
            mg = self.value(n("mgmt_ppy"))
            if mg is not None:
                self.put(n("opex_ppy"), mg, "원/평/월", "MODEL",
                         f"{lab} 부분: 임차인 관리비 {mg:,.0f}원/평/월과 같게 둠 — 관리비로 운영비를 정산하는 관행 가정. "
                         "재산세·보험료·PM 보수가 관리비 밖이면 더해야 함", [self._path(n("mgmt_ppy"))])
            else:
                self.blank_reason(n("opex_ppy"), f"{lab} 운영비: 관리비가 빈칸이라 같게 둘 값이 없음 — 운영 실적 필요")
        ob = vacancy_latest(zone) if zone else None
        stats, src = leasing.zone_stats_latest(zone) if zone else (None, leasing.SOURCE)
        if "office" in segs:
            self._lease_market(zone, stats, src, ob, 1e4, "원/평/월")

    def _reb_retail(self, n, lab) -> bool:
        """근생·판매 부분: 리서치사 공개 자료가 없어(사용자 결정 2026-12-29) 한국부동산원 상업용부동산 임대동향(중대형상가).
        임대료·임대율 중 하나라도 있으면 True(없는 칸은 빈칸 사유)."""
        got = self.deal.meta.get("reb_retail") or {}
        rent, vac = got.get("rent"), got.get("vac")
        if not rent and not vac:
            return False

        def put_api(name, value, unit, g, basis, inputs=()):
            self.sources_added.add(g["sid"])
            if self.put(name, value, unit, g["sid"], basis, inputs):
                f = self.deal.get(f"estimates.{name}")
                f.method, f.as_of = "api", g["as_of"]
        where = lambda g: f"{g['region']}({'상권' if g['level'] == '상권' else '시도 평균 — 이 주소 상권 값 없음'})"  # noqa: E731
        if rent and rent.get("ppy"):
            base = (f"{lab} 부분: 한국부동산원 {rent['table']} {where(rent)} {rent['period']} {rent['value']:,.2f}{rent['unit']} × 3.3058 "
                    f"= 1층 {rent['ppy']:,.0f}원/평/월 — 원문 정의: 1층 기준 계약임대료, 보증금은 전환율로 월세에 포함, 관리비 제외, "
                    "임대가능면적(전용 + 공용) 기준")
            mix = self._floor_mix(got.get("flr"), lab)
            if mix:
                put_api(n("rent_ppy"), round(rent["ppy"] * mix["pct"] / 100, 0), "원/평/월", rent,
                        base + f". 층별 보정: × 면적 가중 효용비율 {mix['pct']}%({mix['text']})")
                self.sources_added.add(got["flr"]["sid"])
            else:
                put_api(n("rent_ppy"), rent["ppy"], "원/평/월", rent,
                        base + ". 2층 이상·지하는 1층보다 낮아 과대일 수 있음(층별 효용비율 "
                        + (f"값 없음: {got.get('flr_note') or '표 없음'}" if not got.get("flr") else "을 층에 맞추지 못함") + ")")
            put_api(n("deposit_ppy"), 0.0, "원/평", rent,
                    f"{lab} 부분: 0 — 부동산원 임대료가 보증금을 전환율로 월세에 넣은 금액이라 보증금을 따로 넣으면 두 번 셈. "
                    "실제 보증금은 렌트롤로 바꿀 것")
            put_api(n("mgmt_ppy"), 0.0, "원/평/월", rent,
                    f"{lab} 부분: 0 — 부동산원 임대료는 관리비 제외 금액이고 근생 관리비 공개 통계가 없음. "
                    "관리비 수입과 운영비를 같게 보는 오피스 부분 가정과 같게, 관리비·운영비 둘 다 0(NOI = 임대료 순수입). "
                    "관리비 밖 운영비가 있으면 넣을 것")
        else:
            for f in ("rent_ppy", "mgmt_ppy", "deposit_ppy"):
                self.blank_reason(n(f), f"{lab} 임대료: 한국부동산원 임대동향 임대료 값 없음 — 렌트롤·임대 조건 필요")
        if vac:
            put_api(n("occupancy_pct"), round(100 - vac["value"], 1), "%", vac,
                    f"{lab} 부분: 한국부동산원 {vac['table']} {where(vac)} {vac['period']} 공실률 {vac['value']}% → 임대율 = 100 − 공실률 "
                    "(원문 공실률 = 상권 공실 면적 ÷ 연면적)")
        else:
            self.blank_reason(n("occupancy_pct"), f"{lab} 임대율: 한국부동산원 임대동향 공실률 값 없음 — 임대 현황 필요")
        return True

    def _floor_mix(self, flr, lab) -> dict | None:
        """근생 층별 면적(건축물대장) × 부동산원 층별 효용비율(1층 = 100) → 면적 가중 비율. 검토 메모에 층별 근거."""
        fm = ((self.deal.meta.get("floor_uses") or {}).get("floor_m2") or {}).get("retail")
        if not flr or not fm:
            return None
        from ..collect import reb_retail as RR
        b = RR.blend(flr["ratios"], fm, flr.get("fallback"))
        if not b:
            return None
        bands: dict[str, list] = {}
        for lb, m2, pct, band in b["used"]:
            g = bands.setdefault(f"{band} {pct:g}%", [[], 0.0])
            g[0].append(lb)
            g[1] += m2
        from ..collect.floors import compact
        parts = [f"{compact(v[0])} {v[1]:,.0f}㎡ → {k}" for k, v in bands.items()]
        where = f"{flr['region']}({ {'상권': '상권', '시도': '시도 평균', '전국': '전국 평균'}.get(flr['level'], flr['level']) })"
        text = (f"{flr['table']} {where} {flr['period']}, 1층 = 100: " + "; ".join(parts)
                + (f"; 구간 없는 층 {', '.join(b['skipped'])}은 빼고 가중" if b["skipped"] else ""))
        if b["skipped"]:
            fbs = [f.get("region") for f in flr.get("fallback") or []]
            text += (f"(대체로 찾아본 지역 {', '.join(fbs)}에도 그 층 값 없음)" if fbs
                     else "(대체할 시도·전국 값을 표에서 못 찾음)")
        self.deal.review.append({"path": "estimates.seg_retail_rent_ppy", "kind": "검토",
                                 "reason": f"{lab} 임대료 층별 보정 {b['pct']}% — {text}. 실제 층별 임대 조건은 렌트롤로 확인"})
        return {"pct": b["pct"], "text": text}

    def mixed_price(self):
        """복합건물 매입가: 소형이면 실거래가(small_purchase_price), 아니면 Σ 용도별 1년차 NOI ÷ 용도별 Cap(sum of the parts)."""
        if self.small_purchase_price():
            return
        from ..model import mixed_hold as MH
        segs = MH.segments(self.deal)
        p = {MH.seg_name(k, f): self.value(MH.seg_name(k, f)) for k in segs for f in {**MH.FIELDS, **MH.OPT_FIELDS}}
        p["rent_free_months"] = self.value("rent_free_months") or 0.0
        m = MH.mix(p, segs) if segs else None
        if m is None:
            self.blank_reason("purchase_price", "매입가: 용도별 임대면적·임대료·임대율·운영비·Cap 중 빈칸이 있어 용도별 직접환원 계산 불가 — "
                                                "빈 용도 값을 넣거나 매도 호가·감정가 필요")
            return
        hold = (self.value("holding_tax") or 0.0) + (self.value("insurance") or 0.0)
        price = round(MH.value_of(m, hold), 0)
        if price <= 0:
            return
        parts = "; ".join(f"{r['label']} {r['area_py']:,.0f}평 NOI {r['noi']:,.1f}억원 ÷ Cap {r['exit_cap_pct']}% = {r['value']:,.0f}억원"
                          for r in m["rows"])
        extra = f" − 보유세·보험료 {hold:,.1f}억원 ÷ 가중 Cap {m['cap_mix']['base']:.2f}%" if hold else ""
        ins = [self._path(MH.seg_name(k, f)) for k in segs for f in MH.FIELDS]
        ins += [self._path(MH.seg_name(k, f)) for k in segs for f in MH.OPT_FIELDS if self.value(MH.seg_name(k, f)) is not None]
        ins += [self._path(n) for n in ("rent_free_months", "holding_tax", "insurance") if self.value(n)]
        self.put("purchase_price", price, "억원", "MODEL",
                 f"용도별 1년차 안정화 NOI ÷ 용도별 Cap 의 합({parts}){extra} — 시장 Cap 기준 가치(매도 호가·감정가 확인 필요)", ins)

    def hotel_market(self, rg):
        """서울 호텔: C&W 2026 리포트의 2025년 점유율·RevPAR 로 ADR = RevPAR ÷ 점유율."""
        if rg.get("sido") != "서울":
            return
        occ, revpar = 79.2, 207300
        self.put("occupancy_pct", occ, "%", "CW_HOSPITALITY_2026", f"C&W 서울 호텔 2025년 객실 점유율 {occ}%(추정치, 전 등급 평균)")
        adr = round(revpar / (occ / 100), -2)
        self.put("adr_won", adr, "원", "CW_HOSPITALITY_2026",
                 f"C&W 서울 호텔 2025년 RevPAR 약 {revpar:,}원 ÷ 점유율 {occ}% = ADR 약 {adr:,.0f}원(전 등급 평균 — 등급·입지 보정 필요)")
        sid = self._src("CW_HOSPITALITY_2026")
        asof = str(bench()["sources"].get(sid, {}).get("as_of") or "") or None
        for path, v, u, note in (("market.hotel_occ_pct", occ, "%", f"C&W 서울 호텔 2025년 객실 점유율 {occ}%"),
                                 ("market.hotel_revpar_won", revpar, "원", f"C&W 서울 호텔 2025년 RevPAR 약 {revpar:,}원"),
                                 ("market.hotel_adr_won", adr, "원", f"RevPAR {revpar:,}원 ÷ 점유율 {occ}%")):
            self.deal.set(path, Fact(value=v, unit=u, source_id=sid, method="document", status="review", as_of=asof, note=note))
        for n, why in (("rooms", "객실 수: 건축물대장·운영 자료 필요"),
                       ("other_rev_pct", "부대매출 비율: 호텔 등급·식음 시설에 따라 달라 공개 기준값 없음"),
                       ("gop_margin_pct", "GOP 마진: 운영 실적 자료 필요(공개 기준값 없음)"),
                       ("mgmt_fee_pct", "운영사 기본보수: 운영 계약서 필요"),
                       ("fixed_charges", "고정비(재산세·보험): 공시지가·보험 견적 필요")):
            self.blank_reason(n, why)

    def leasing_costs(self):
        """재임대 중개수수료(LC): 공인중개사법 상한 0.9% × 거래금액(보증금 + 월세 × 100) → 월 임대료 몇 개월분."""
        rent, dep = self.value("rent_ppy"), self.value("deposit_ppy")
        if "lc_months" in self.spec and rent and dep is not None:
            months = round(self.const_value("brokerage_pct") / 100 * (dep / rent + 100), 2)
            self.put("lc_months", months, "개월", "REALTOR_ACT_FEE",
                     f"중개보수 상한 0.9% × (보증금 {dep:,.0f} + 월 임대료 {rent:,.0f} × 100)(원/평) ÷ 월 임대료 = {months}개월분 — "
                     "평균 임대 기간을 넣어야 재임대 비용이 계산됨")
        for n, why in (("ti_ppy", "임차인 유치비(TI): 공개 통계 없음 — 임대 조건 필요"),
                       ("lease_term_years", "평균 임대 기간: 공개 통계 없음 — 렌트롤 만기 필요"),
                       ("downtime_months", "재임대 공실 기간: 안정화 임대율(리서치사 공실률)에 이미 공실을 반영해 따로 넣지 않음")):
            self.blank_reason(n, why)

    def const_value(self, key):
        return bench()["constants"][key]["value"]

    def holding_tax(self):
        """토지분 보유세: 필지별 공시지가 × 면적 → 재산세(별도합산) + 종부세(별도합산). 건물분 재산세는 미포함."""
        t = self.deal.table("parcels") or {}
        rows = t.get("rows") or []
        vals, ins = 0.0, []
        for i, r in enumerate(rows):
            pr, ar = r.get("price"), r.get("area")
            if not (isinstance(pr, Fact) and isinstance(ar, Fact) and pr.value and ar.value):
                self.blank_reason("holding_tax", "보유세: 공시지가·필지 면적 일부 빈칸")
                return
            vals += pr.value * ar.value
            ins += [f"tables.parcels[{i}].price", f"tables.parcels[{i}].area"]
        if not vals:
            self.blank_reason("holding_tax", "보유세: 필지 공시지가 미수집")
            return
        from ..model import krtax
        mil = vals / 1e6
        tax = (krtax.land_property_tax(mil, separate=False) + krtax.land_comprehensive_tax(mil)) / 100
        self._src("REIT_TAX_RULES")
        self.put("holding_tax", round(tax, 2), "억원", "MODEL",
                 f"토지 공시가격 {vals / 1e8:,.1f}억원(필지별 공시지가 × 면적) → 재산세 별도합산·도시지역분·지방교육세 + 종부세 별도합산"
                 "(공정시장가액비율 반영) — 건물분 재산세 미포함, 리츠·펀드 분리과세 특례 여부는 세무 확인", ins)

    def bldg_ratio(self):
        """건물분 비율 = 1 − 토지 가치 ÷ 매입가. 토지 가치 = 인근 같은 용도지역 토지 실거래 평당 중앙값 × 대지면적."""
        if "bldg_ratio_pct" not in self.spec:
            return
        ppy, site, price = self.deal.get("market.land_ppy_median"), self.deal.get("site.parcels_area_m2"), self.value("purchase_price")
        if ppy.is_blank or site.is_blank or not price:
            self.blank_reason("bldg_ratio_pct", "건물분 비율: 토지 실거래 평당가·대지면적·매입가 중 빈칸 — 감정평가서 토지·건물 배분 필요")
            return
        land = ppy.value * site.value / costcalc.M2_PER_PY / 1e4
        ratio = round((1 - land / price) * 100, 1)
        if not 5 <= ratio <= 95:
            self.blank_reason("bldg_ratio_pct", f"건물분 비율: 토지 추정가 {land:,.0f}억원이 매입가 {price:,.0f}억원과 맞지 않아 계산 보류 — 감정평가 배분 필요")
            return
        self.put("bldg_ratio_pct", ratio, "%", "MODEL",
                 f"1 − 토지 추정가 {land:,.0f}억원(인근 같은 용도지역 토지 실거래 평당 {ppy.value:,.0f}만원 × 대지 "
                 f"{site.value / costcalc.M2_PER_PY:,.0f}평) ÷ 매입가 {price:,.0f}억원 — 부가세 안분은 감정가·기준시가 비율이 원칙"
                 "(부가가치세법 시행령 제64조)", ["market.land_ppy_median", "site.parcels_area_m2", self._path("purchase_price")])

    def _path(self, name):
        """값이 실제로 들어 있는 경로(사용자·수집값 우선, 없으면 추정값)."""
        for p in self.spec[name][0]:
            if not p.startswith("estimates.") and not self.deal.get(p).is_blank:
                return p
        return f"estimates.{name}"

    def nla_from_notice(self):
        """건축물대장을 못 받았을 때: 리서치사 임대안내문에 적힌 같은 주소 건물의 연면적(M2)."""
        if "nla_py" not in self.spec or self.value("nla_py") is not None:
            return
        from ..collect import leasing
        addrs = [self.deal.val("site.road_address"), self.deal.val("site.jibun_address"), self.deal.meta.get("address")]
        hit = leasing.gfa_for(*[str(a) for a in addrs if a])
        if not hit:
            return
        g = leasing.GFA_SOURCE
        src = self.deal.add_source(Source(id="DOC_LEASING_GFA", title=g["title"], publisher=g["publisher"],
                                          as_of=g["as_of"], method="document",
                                          note=f"안내문: {hit['sources'].replace(';', ', ')}"))
        self.deal.set("site.notice_gfa_m2", Fact(hit["gfa_m2"], "㎡", src.id, src.as_of, "document",
                                                 note=f"임대안내문 주소 '{hit['address']}'의 연면적"))
        self.put("nla_py", round(hit["gfa_m2"] / costcalc.M2_PER_PY, 1), "평", "MODEL",
                 f"리서치사 임대안내문의 같은 주소({hit['address']}) 건물 연면적 {hit['gfa_m2']:,.1f}㎡ ÷ 3.3058 — "
                 "건축물대장에서 대상 건물 연면적을 찾지 못해(대장 없음 또는 동을 특정 못 함) 대체 경로로 씀. 국내 오피스 계약면적은 연면적과 거의 같음. 실제 임대면적은 면적표로 확인",
                 ["site.notice_gfa_m2"])

    def nla_from_register(self):
        t = self.deal.table("existing_buildings") or {}
        rows = t.get("rows") or []
        idx = [i for i, r in enumerate(rows) if isinstance(r.get("tot_area"), Fact) and r["tot_area"].value]
        if not idx:
            return
        # 한 필지에 여러 동: 딜 이름과 같은 이름의 동이 있으면 그 동만, 아니면 전부 합(대장에 오른 동 합계)
        nm = str(self.deal.meta.get("name") or "").replace(" ", "")
        hit = [i for i in idx if nm and len(nm) >= 2 and nm in str(rows[i].get("name") or "").replace(" ", "")]
        if hit:
            idx = hit
        elif any(rows[i]["tot_area"].source_id == "API_BLD_TITLE_MAIN" for i in idx) and len(idx) > 1:
            self.deal.review.append({"path": "model_inputs.nla_py", "kind": "수집",
                                     "reason": f"입력 지번의 건축물대장이 없어 본번 대장을 봤는데 건물이 {len(idx)}동 — 어느 동인지 몰라 "
                                               "연면적을 대장에서 잡지 않음. 딜 이름(name)을 건물 이름으로 넣거나 임대면적을 넣어야 함"})
            return
        # 국내 오피스 임대면적(계약면적)은 지하 주차장·기계실 등 공용면적을 배분해 전체 연면적과 거의 같다.
        # 근거: 젠스타메이트 LM 임대안내문(2026.11·12)의 층별 임대면적 합계 ÷ 연면적 ≈ 1.0(동별 0.94~1.08).
        m2 = sum(rows[i]["tot_area"].value for i in idx)
        fa = [i for i in idx if isinstance(rows[i].get("far_area"), Fact) and rows[i]["far_area"].value]
        share = ""
        if fa and len(fa) == len(idx):
            share = f", 용적률산정 연면적은 그중 {sum(rows[i]['far_area'].value for i in fa) / m2 * 100:,.0f}%"
        which = (f"'{rows[idx[0]].get('name')}' 동 " if hit else (f"{len(idx)}개 동 합계 " if len(idx) > 1 else ""))
        self.put("nla_py", round(m2 / costcalc.M2_PER_PY, 1), "평", "MODEL",
                 f"건축물대장 {which}연면적 {m2:,.1f}㎡ ÷ 3.3058 — 국내 오피스 계약면적은 지하 주차장 등 공용면적을 배분한 연면적 기준"
                 f"(리서치사 임대안내문의 층별 임대면적 합계가 연면적과 거의 같음{share}). 실제 임대면적은 임대 안내문·면적표로 확인",
                 [f"tables.existing_buildings[{i}].tot_area" for i in idx])

    def purchase_price(self):
        """매입가: 1년차 안정화 NOI ÷ 매각 Cap(직접환원). 상업업무용 동 전체 실거래 평당가는 대조값으로 검토 메모에 남김."""
        if self.small_purchase_price():
            return
        v = {n: self.value(n) for n in ("nla_py", "rent_ppy", "mgmt_ppy", "occupancy_pct", "opex_ppy", "exit_cap_pct")}
        if None in v.values() or not v["exit_cap_pct"]:
            self.blank_reason("purchase_price", "매입가: 임대면적·임대료·임대율·매각 Cap 중 빈칸이 있어 직접환원 계산 불가 — 매도 호가나 감정가 필요")
            return
        occ = v["occupancy_pct"] / 100
        rf = self.value("rent_free_months") or 0.0
        hold = (self.value("holding_tax") or 0.0) + (self.value("insurance") or 0.0)
        noi = v["nla_py"] * 12 * ((v["rent_ppy"] * (1 - rf / 12) + v["mgmt_ppy"]) * occ - v["opex_ppy"]) / 1e8 - hold
        price = round(noi / (v["exit_cap_pct"] / 100), 0)
        if price <= 0:
            return
        extra = (f", 렌트프리 연 {rf}개월 차감" if rf else "") + (f", 보유세·보험료 {hold:,.1f}억원 차감" if hold else "")
        self.put("purchase_price", price, "억원", "MODEL",
                 f"1년차 안정화 NOI {noi:,.1f}억원(임대면적 {v['nla_py']:,.0f}평 × (임대료+관리비) × 임대율 {v['occupancy_pct']}% − 운영비"
                 f"{extra}) ÷ Cap {v['exit_cap_pct']}% — 시장 Cap 기준 가치(매도 호가·감정가 확인 필요)",
                 [self._path(n) for n in v] + [self._path(n) for n in ("rent_free_months", "holding_tax", "insurance")
                                              if self.value(n)])
        med = self.deal.get("market.sale_ppy_median")
        if not med.is_blank and v["nla_py"]:
            mv, basis = med.value, "전체"
            sim = self.similar_sale_ppy(v["nla_py"] * costcalc.M2_PER_PY)
            if sim:
                mv, basis = sim[0], f"규모 비슷한(연면적 {SIZE_BAND[0]:.2g}~{SIZE_BAND[1]:.0f}배) {sim[1]}건"
                self.deal.set("market.sale_ppy_similar", Fact.model(round(mv, 0), "만원/평", ["tables.sale_comps"],
                                                                    f"대상 연면적 대비 {SIZE_BAND[0]:.2g}~{SIZE_BAND[1]:.0f}배 거래 {sim[1]}건 평당 중앙값"))
            alt = mv * v["nla_py"] / 1e4
            far = alt and (price / alt > PRICE_CHECK_RATIO or alt / price > PRICE_CHECK_RATIO)
            self.deal.review.append({"path": "estimates.purchase_price", "kind": "주의" if far else "매입가 대조",
                                     "reason": f"직접환원 {price:,.0f}억원 vs 같은 구 상업업무용 건물 한 동 전체 실거래({basis}) 연면적 평당 중앙값 "
                                               f"{mv:,.0f}만원 × {v['nla_py']:,.0f}평 = {alt:,.0f}억원(연식·입지 차이 있음)"
                                               + (f" — {price / alt:,.1f}배 차이, 임대면적·임대료·Cap 가정 확인" if far else "")})

    def small_purchase_price(self):
        """소형 근생·상가주택(사용자 지침 2026-12-29 "소형 근생이나 상가주택같은거"는 실거래가 기준):
        비슷한 규모 건물 한 동 전체 실거래의 대지 평당 중앙값 × 대상 대지면적. 연면적 평당 기준값과 직접환원은 대조값으로만 남김.
        대형 오피스 등(small_sale_comps 없음)은 지금처럼 직접환원."""
        d = self.deal
        lp, gp, n = d.get("market.small_land_ppy_median"), d.get("market.small_gfa_ppy_median"), d.get("market.small_comps_used")
        site = d.get("site.parcels_area_m2")
        if lp.is_blank or site.is_blank or not site.value:
            return False
        site_py = site.value / costcalc.M2_PER_PY
        price = round(lp.value * site_py / 1e4, 1)
        rng = d.get("market.small_land_ppy_range")
        basis = (f"비슷한 규모 건물 한 동 전체 실거래 {n.note or ''}의 대지 평당 중앙값 {lp.value:,.0f}만원 × 대상 대지 "
                 f"{site_py:,.1f}평({site.value:,.1f}㎡) — 소형 건물은 실거래가 기준(매도 호가·감정가 확인 필요)")
        given = self.known("purchase_price")            # 사용자가 넣은 매입가(호가·감정가 등 — 무엇인지는 알 수 없음)
        if given is None and not self.put("purchase_price", price, "억원", "MODEL", basis,
                                          ["market.small_land_ppy_median", "site.parcels_area_m2", "market.small_comps_used"]):
            return True
        notes = []
        g = self.value("nla_py")
        if not gp.is_blank and g:
            notes.append(f"연면적 평당 중앙값 {gp.value:,.0f}만원 × {g:,.1f}평 = {gp.value * g / 1e4:,.1f}억원")
        if not rng.is_blank:
            notes.append(f"대지 평당 {rng.value}")
        v = {k: self.value(k) for k in ("nla_py", "rent_ppy", "mgmt_ppy", "occupancy_pct", "opex_ppy", "exit_cap_pct")}
        if None not in v.values() and v["exit_cap_pct"]:
            rf = self.value("rent_free_months") or 0.0
            hold = (self.value("holding_tax") or 0.0) + (self.value("insurance") or 0.0)
            noi = v["nla_py"] * 12 * ((v["rent_ppy"] * (1 - rf / 12) + v["mgmt_ppy"]) * v["occupancy_pct"] / 100 - v["opex_ppy"]) / 1e8 - hold
            notes.append(f"직접환원(NOI {noi:,.1f}억원 ÷ Cap {v['exit_cap_pct']}%) {noi / (v['exit_cap_pct'] / 100):,.1f}억원")
        land_pub = self._land_official_100m()
        low = given is None and land_pub and price < land_pub
        if land_pub:
            notes.append(f"토지 공시가격 {land_pub:,.1f}억원")
        sb = d.meta.get("small_bldg") or {}
        cnt = ", ".join(f"{k} {v}" for k, v in (("같은 시군구", sb.get("pool")), ("읍·면 뺀 시내", sb.get("town")),
                                                  ("같은 용도지역", sb.get("zone")), ("같은 법정동", sb.get("dong")))
                        if v is not None)
        if sb.get("mixed"):
            cnt += (f"; 대상에 주택 용도가 있어 단독/다가구 매매 {sb.get('sh_count')}건 포함" if sb.get("sh_count")
                    else "; 대상에 주택 용도(상가주택)가 있으나 단독/다가구 매매를 못 받아 상업업무용 거래만 씀")
        if given is not None:                           # 넣은 값을 쓰고, 실거래 추정은 비교값으로만
            gap = (given / price - 1) * 100 if price else None
            far = gap is not None and (given / price > PRICE_CHECK_RATIO or price / given > PRICE_CHECK_RATIO)
            word = "" if gap is None else (f"{abs(gap):,.1f}% 높음" if gap > 0.05 else f"{abs(gap):,.1f}% 낮음" if gap < -0.05 else "같음")
            if land_pub:
                notes.append(f"넣은 매입가는 토지 공시가격의 {given / land_pub:,.2f}배")
            d.review.append({"path": self._path("purchase_price"), "kind": "주의" if far else "매입가 대조",
                             "reason": f"넣은 매입가 {given:,.1f}억원은 실거래 기준 추정 {price:,.1f}억원({basis.split(' — ')[0]})보다 {word}"
                                       + " — 대조: " + "; ".join(notes)
                                       + (f". 후보 거래 수: {cnt}" if cnt else "")
                                       + (f" — {PRICE_CHECK_RATIO:g}배 넘게 차이, 넣은 값과 비교 거래 확인" if far else "")
                                       + ". 연식·도로 조건·임차 현황 차이는 반영 안 됨"})
            return True
        d.review.append({"path": "estimates.purchase_price", "kind": "주의" if low else "매입가 대조",
                         "reason": f"실거래 기준 {price:,.1f}억원 — 대조: " + ("; ".join(notes) if notes else "대조할 값 없음")
                                   + (f". 후보 거래 수: {cnt}" if cnt else "")
                                   + (" — 토지 공시가격보다 낮음, 비교 거래의 입지·용도지역 확인" if low else "")
                                   + ". 연식·도로 조건·임차 현황 차이는 반영 안 됨"})
        return True

    def _land_official_100m(self):
        """대상 필지 공시지가 × 면적 합(억원). 필지 표에 둘 다 있을 때만."""
        rows = (self.deal.table("parcels") or {}).get("rows") or []
        tot = 0.0
        for r in rows:
            a, p = r.get("area"), r.get("price")
            if not (isinstance(a, Fact) and isinstance(p, Fact) and a.value and p.value):
                return None
            tot += a.value * p.value
        return round(tot / 1e8, 1) if rows else None

    def similar_sale_ppy(self, area_m2):
        """실물 매매 사례 중 대상과 연면적이 비슷한(SIZE_BAND) 거래의 평당 중앙값 — 3건 이상일 때만."""
        import statistics
        rows = (self.deal.table("sale_comps") or {}).get("rows") or []
        vals = [r["ppy"].value for r in rows if isinstance(r.get("gfa"), Fact) and r["gfa"].value and isinstance(r.get("ppy"), Fact)
                and SIZE_BAND[0] <= r["gfa"].value / area_m2 <= SIZE_BAND[1] and r["ppy"].value]
        return (statistics.median(vals), len(vals)) if len(vals) >= 3 else None

    def land_cost(self):
        """개발 토지비(사용자 지침 2026-12-26 "토지비는 되도록 실거래가를 우선"):
        사용자·문서 값 → 토지 실거래 평당 중앙값 × 사업 대지면적 → 정비계획 고시 종전자산 추정액 → 구역 필지 공시지가 합.
        고시 종전자산은 지우지 않고 참고값으로 나란히 두며, 비례율은 고시 정의대로 종전자산으로 계산한다(notice_kpi)."""
        if "land_cost" not in self.spec or self.known("land_cost") is not None:
            return
        d = self.deal
        prior = d.get("planning.prior_asset_100m")
        pnote = (prior.note or "").split(" — ")[-1].split(":")[0] if not prior.is_blank else ""
        ref = (f"고시 종전자산 {prior.value:,.1f}억원({pnote})" if not prior.is_blank else "")
        ppy, site = d.get("market.land_ppy_median"), self.known("site_area_m2")
        from ..collect.zone_parcels import zone_flag
        flag = d.get("planning.zone_area_m2").value or zone_flag(d)
        if not ppy.is_blank and site:
            py = site / costcalc.M2_PER_PY
            val = round(ppy.value * py / 1e4, 1)
            used, rng, ar = (d.get(p) for p in ("market.land_comps_used", "market.land_ppy_range", "market.land_area_range"))
            cases = (f"{ppy.note or ''}" + (f", 범위 {rng.value}" if not rng.is_blank else "")
                     + (f", 거래 면적 {ar.value}" if not ar.is_blank else ""))
            self.put("land_cost", val, "억원", "MODEL",
                     f"토지 실거래 우선 — {cases} → 평당 중앙값 {ppy.value:,.0f}만원 × 대지 {py:,.1f}평"
                     + (". 정비사업 프리미엄·보상비·명도비 미반영" if flag else "") + ", 매입 협의가·감정가 확인 필요",
                     ["market.land_ppy_median", self._path("site_area_m2") or "site.parcels_area_m2"])
            if flag or ref:
                gap = f" — 실거래 기준이 {val / prior.value:,.1f}배" if ref and prior.value else ""
                d.review.insert(0, {"path": "estimates.land_cost", "kind": "토지비 확인(중요)",
                                    "reason": f"토지비 {val:,.1f}억원은 토지 실거래 평당 중앙값({cases}) × 대지 {py:,.0f}평"
                                              + (f". 참고: {ref}{gap}. 비례율은 고시 정의대로 종전자산 기준" if ref else "")
                                              + (". 정비구역 사업이라 주변 소필지 거래로 획지 전체를 곱한 값이고, 구역 안 거래인지는 "
                                                 "국토부 토지 실거래 지번이 일부 가려져 확인할 수 없음 — 사례 시점·면적·용도지역 확인 필요"
                                                 if flag else "")
                                              + " — 매입 협의가·감정평가액이 있으면 가정 입력 '토지비'에 그 값을 넣을 것"})
            return
        if ref:
            self.put("land_cost", prior.value, "억원", "MODEL",
                     f"토지 실거래 사례가 없어 {ref}을 준용 — 매입가가 아님", ["planning.prior_asset_100m"])
            d.review.insert(0, {"path": "estimates.land_cost", "kind": "토지비 확인(중요)",
                                "reason": f"토지 실거래 사례가 없어 {ref}을 토지비로 씀 — 매입가가 아님. "
                                          "PFV가 토지를 사들이는 구조면 매입 협의가·감정평가액을 가정 입력 '토지비'에 넣어야 함"})
            return
        zv = d.get("site.zone_official_land_value")
        if not zv.is_blank:
            self.put("land_cost", zv.value, "억원", "MODEL",
                     "토지 실거래·고시 종전자산이 없어 구역 순대지 필지 개별공시지가 합(근사)을 씀 — 시세보다 낮은 경우가 많음",
                     ["site.zone_official_land_value"])
            return
        rows = [(r["area"].value, r["price"].value) for r in (d.table("parcels") or {}).get("rows") or []
                if getattr(r.get("area"), "value", None) and getattr(r.get("price"), "value", None)]
        if rows and site:
            from .land_value import evidence
            r = evidence()["land"]["realization_pct"]
            unit = sum(a * p for a, p in rows) / sum(a for a, _ in rows)
            self.put("land_cost", round(unit / (r["value"] / 100) * site / 1e8, 1), "억원", "MODEL",
                     f"같은 용도지역 토지 실거래가 모자라 개별공시지가 {unit:,.0f}원/㎡ ÷ 전국 현실화율 {r['value']}%({r['date']} 보도) "
                     f"× 대지 {site:,.0f}㎡ — 지역·용도별 차이가 커서 실거래·감정가로 바꿀 것", ["tables.parcels"])

    # 섹터 프로필 → 매각 Cap 기준값 섹터
    CAP_SECTOR = {"op_office": "office", "dev_office": "office", "dev_mixed": "office", "op_logistics": "logistics",
                  "dev_logistics": "logistics", "op_hotel": "hotel", "op_datacenter": "datacenter",
                  "op_hotel_lease": "hotel", "dev_hotel": "hotel", "op_retail": "retail", "dev_retail": "retail",
                  "op_rental_housing": "residential", "dev_rental_housing": "residential"}
    RES_RENT = ("op_rental_housing", "dev_rental_housing")

    def residential_rent(self):
        """임대주택: 주변 아파트 월세 실거래의 전용평당 월세·보증금 중앙값(수집 단계에서 계산)."""
        d = self.deal
        rp, dp, n = (d.get(p) for p in ("market.res_rent_ppy_median", "market.res_deposit_ppy_median", "market.res_rent_count"))
        if rp.is_blank:
            self.blank_reason("rent_ppy", "월세: 주변 아파트 월세 실거래가 부족함(국토부 전월세 실거래) — 임대 조건 필요")
            return
        unit = self.spec.get("rent_ppy", (0, "원/평/월"))[1]
        scale = 1e-4 if unit.startswith("만원") else 1
        mix = d.meta.get("rent_mix") or {}
        basis = (f"같은 시군구 아파트 월세 실거래 {n.value:,}건의 전용평당 월세 중앙값"
                 + (f"({mix['rule']}, 전체 {mix['n']:,}건 따로 잡은 중앙값은 월세 {mix['all']['rent']:,.0f}원·"
                    f"보증금 {mix['all']['dep']:,.0f}원)" if mix else "")
                 + " — 신축·브랜드·가구 포함 여부 차이는 반영 안 됨")
        conv = self._rent_conversion()
        if conv:
            basis += f". 참고: {conv}"
        self.put("rent_ppy", round(rp.value * scale, 2), unit, "MODEL", basis, ["market.res_rent_ppy_median"])
        if not dp.is_blank and "deposit_ppy" in self.spec:
            du = self.spec["deposit_ppy"][1]
            self.put("deposit_ppy", round(dp.value * (1e-4 if du.startswith("만원") else 1), 0), du, "MODEL",
                     f"같은 표본의 전용평당 보증금 중앙값 {dp.value:,.0f}원", ["market.res_deposit_ppy_median"])

    def _rent_conversion(self) -> str | None:
        """같은 거래에서 보증금을 월세로 환산(보증금 × 전환율 ÷ 12 + 월세)한 전용평당 환산월세 중앙값 — 비교용 참고값.
        전환율은 주택임대차보호법 시행령 제9조의 상한(기준금리 + 2%p)이라 시장 전환율과 다를 수 있음."""
        base = self.deal.val("market.rate_base_pct")
        rows = (self.deal.table("rent_comps") or {}).get("rows") or []
        if not isinstance(base, (int, float)) or len(rows) < 5:
            return None
        r = base + 2.0
        vals = []
        for row in rows:
            def g(k, row=row):
                v = row.get(k)
                return v.get("value") if isinstance(v, dict) else getattr(v, "value", v)
            if g("area") and g("monthly") is not None and g("deposit") is not None:
                vals.append((g("monthly") + g("deposit") * r / 100 / 12) * 1e4 / (g("area") / 3.3058))
        if not vals:
            return None
        return (f"같은 거래의 보증금을 법정 전환율 상한 {r:.2f}%(기준금리 {base:.2f}% + 2%p, 주택임대차보호법 시행령 제9조)로 "
                f"월세에 더한 전용평당 환산월세 중앙값 {statistics.median(vals):,.0f}원(보증금 없는 월세 기준)")

    def exit_cap(self, rg):
        sec = self.CAP_SECTOR.get(self.deal.meta.get("sector") or "")
        if not sec:
            return
        b = bench()["values"]["exit_cap_pct"]["by_sector"][sec]
        seoul = "서울" if rg.get("sido") == "서울" else None
        reg = {"office": rg.get("office"), "retail": seoul, "residential": seoul,
               "logistics": "수도권" if rg.get("sido") in ("서울", "경기", "인천") else None,
               "hotel": "서울" if rg.get("sido") == "서울" else None,
               "datacenter": "수도권" if rg.get("sido") in ("서울", "경기", "인천") else None}[sec]
        v = b["by_region"].get(reg or "")
        if v is None:
            return
        basis = f"{bench()['sources'][b['source']]['publisher']} {reg} 기준 {v}% — {b['note']}"
        self.deal.set("market.exit_cap_research_pct",
                      Fact(value=v, unit="%", source_id=self._src(b["source"]), method="document", status="review",
                           as_of=str(bench()["sources"][b["source"]].get("as_of") or "") or None, note=basis))
        if self.deal.meta.get("sector", "").startswith("dev_"):
            basis += ". 개발 딜은 준공 후 매각 시점의 금리·수급 변화를 반영하지 않은 현재 시장값"
        user = self.known("exit_cap_pct")
        if user is not None:                    # 사용자 값이 우선. 리서치 기준과 0.25%p 이상 다르면 검토 메모
            if abs(float(user) - v) >= 0.25:
                self.deal.review.append({"path": "assumptions.exit_cap_pct", "kind": "매각 Cap 대조",
                                         "reason": f"입력 {user}% vs 리서치 기준 {v}%({basis})"})
            return
        self.put("exit_cap_pct", v, "%", b["source"], basis)

    def _auto_src(self, sid):
        o = next((x for x in vacancy_observations() if x["source"] == sid), {})
        self.deal.add_source(Source(id=sid, title=o.get("title") or sid, publisher=o.get("publisher"), url=o.get("url"),
                                    as_of=str(o.get("as_of") or ""), method="document",
                                    note="추정값 근거(리서치사 리포트 자동 수집, 사람 확인 전)"))
        self.sources_added.add(sid)

    def _lease_src(self, s=None) -> str:
        from ..collect import leasing
        s = s or leasing.SOURCE
        sid = leasing.source_id(s)
        if sid not in self.sources_added:
            self.deal.add_source(Source(id=sid, title=s["title"], publisher=s["publisher"],
                                        as_of=s["as_of"], method="document", note="추정값 근거(우선순위 1)"))
            self.sources_added.add(sid)
        return sid

    def schedule(self):
        c = bench()["constants"]
        if self.put("months_to_start", c["months_permit_to_start"]["value"], "개월", "CERIK_2024_11",
                    c["months_permit_to_start"]["note"]):
            pass
        if self.kind == "housing":
            ms = self.value("months_to_start")
            if ms is not None:
                self.put("sale_start_month", ms, "개월", "RULE_HOUSING_SUPPLY",
                         "착공과 동시에 입주자모집(주택공급규칙 제15조) — 법상 가장 이른 시점",
                         )
            self.const("months_after_completion", "move_in_months")

    # ---------------------------------------------------------------- 용적률
    # 국토계획법 시행령 제85조 용도지역별 상한(%) — 긴 이름부터 맞춰 봄
    FAR_LIMIT = (("제1종전용주거", 100), ("제2종전용주거", 150), ("제1종일반주거", 200), ("제2종일반주거", 250),
                 ("제3종일반주거", 300), ("준주거", 500), ("중심상업", 1500), ("일반상업", 1300),
                 ("근린상업", 900), ("유통상업", 1100), ("전용공업", 300), ("일반공업", 350), ("준공업", 400),
                 ("보전녹지", 80), ("생산녹지", 100), ("자연녹지", 100))

    # 서울특별시 도시계획 조례 제48조(용도지역별 용적률). 역사도심(한양도성 안) 상업지역은 따로 낮은 상한.
    SEOUL_FAR = (("제1종전용주거", 100), ("제2종전용주거", 120), ("제1종일반주거", 150), ("제2종일반주거", 200),
                 ("제3종일반주거", 250), ("준주거", 400), ("중심상업", 1000), ("일반상업", 800),
                 ("근린상업", 600), ("유통상업", 600), ("전용공업", 200), ("일반공업", 200), ("준공업", 400),
                 ("보전녹지", 50), ("생산녹지", 50), ("자연녹지", 50))
    SEOUL_FAR_HISTORIC = {"중심상업": 800, "일반상업": 600, "근린상업": 500, "유통상업": 500}
    # 조례 제50조: 준공업지역의 공동주택·노인복지주택·오피스텔(다른 용도와의 복합 포함)은 250%.
    # 공공시설 등을 제공하는 지구단위계획으로만 400%까지
    SEOUL_IND_HOME_FAR = 250
    HOME_SECTORS = ("dev_residential", "dev_officetel", "dev_rental_housing", "dev_senior_housing")
    HISTORIC_GU = ("종로구", "중구")

    @staticmethod
    def _zone_lim(table, zv):
        z = str(zv).replace(" ", "")
        return next(((k, v) for k, v in table if k in z or k.replace("제", "") in z), (None, None))

    def far_legal(self):
        """고시 용적률이 없을 때 필지 용도지역 상한을 면적 가중으로. 서울은 시 조례, 그 밖은 법정 상한(지구단위계획 확인 필요)."""
        if "far_pct" not in self.spec or self.known("far_pct") is not None or self.known("gfa_total_m2"):
            return
        rows = (self.deal.table("parcels") or {}).get("rows") or []
        addr = self.deal.meta.get("address") or self.deal.get("site.address_input").value or ""
        seoul = region_of(addr)["sido"] == "서울"
        historic = seoul and any(g in addr for g in self.HISTORIC_GU)
        tot = acc = 0.0
        ind_home = False
        used = []
        for r in rows:
            z, a = r.get("zoning"), r.get("area")
            zv = getattr(z, "value", z)
            av = getattr(a, "value", a)
            if not zv or not isinstance(av, (int, float)) or av <= 0:
                continue
            k, lim = self._zone_lim(self.SEOUL_FAR if seoul else self.FAR_LIMIT, zv)
            if lim is None:
                continue
            if historic and k in self.SEOUL_FAR_HISTORIC:
                lim = self.SEOUL_FAR_HISTORIC[k]
            if seoul and k == "준공업" and self.deal.meta.get("sector") in self.HOME_SECTORS:
                lim, ind_home = self.SEOUL_IND_HOME_FAR, True
            tot += av
            acc += av * lim
            used.append(f"{zv} {lim}%")
        if not tot:
            return
        far = round(acc / tot, 1)
        from ..collect.zone_parcels import zone_flag
        flag = zone_flag(self.deal)
        if flag:                                                # 정비·촉진구역이면 조례 상한은 참고일 뿐 — 맨 위 경고
            self.deal.review.insert(0, {"path": "estimates.far_pct", "kind": "용적률 확인(중요)",
                                        "reason": f"대상지가 {flag} 안 — 용적률은 정비(촉진)계획 고시의 기준·허용·상한 용적률을 "
                                                  f"따름. 지금 값 {far:,.0f}%는 조례 상한이라 연면적·분양수입·사업성이 크게 다를 수 있음 "
                                                  "— 고시 용적률을 가정 입력 '적용 용적률'에 넣어야 함"})
        if seoul and self.deal.meta.get("sector") == "dev_mixed" and any("준공업" in u for u in used):
            self.deal.review.append({"path": "estimates.far_pct", "kind": "용적률 확인(중요)",
                                     "reason": "준공업지역에서 오피스텔이나 주택을 함께 지으면 조례 제50조에 따라 전체가 250% 이하. 지금 값은 400%이니 섞는 용도를 확인할 것"})
        if seoul and self.deal.meta.get("sector") in ("dev_residential", "dev_rental_housing", "dev_mixed") and any("상업" in u and "유통" not in u for u in used):
            self.deal.review.append({"path": "estimates.far_pct", "kind": "용적률 확인(중요)",
                                     "reason": "상업지역에 공동주택을 지으면 조례 제50조·별표 16에 따라 주거 부분은 용적률 400% 이하(임대주택을 더 확보하면 최대 600%, "
                                               "서울도심 일반상업·근린상업은 500%)이고, 주거 아닌 용도를 연면적의 10% 이상 섞어야 함. 지금 값은 건물 전체의 상한이니 주거 면적을 따로 확인할 것"})
        if ind_home:                                            # 예전 판은 400%로 계산했으므로 달라진 까닭과 예외를 검토 메모에 남긴다
            self.deal.review.append({"path": "estimates.far_pct", "kind": "용적률 확인(중요)",
                                     "reason": "준공업지역의 공동주택·노인복지주택·오피스텔은 조례 제50조에 따라 250%로 계산. 공공시설 등을 제공하는 지구단위계획이나 "
                                               "임대주택 제도로 최대 400%까지 가능하니, 해당하면 고시 용적률을 가정 입력 '적용 용적률'에 넣을 것"})
        if seoul:
            self.put("far_pct", far, "%", "SEOUL_FAR_ORDINANCE",
                     "고시문 용적률이 없어 서울시 도시계획 조례 제48조 용도지역별 용적률(면적 가중): " + ", ".join(dict.fromkeys(used))
                     + (" — 종로·중구는 역사도심(한양도성 안) 상업지역 상한 적용, 도성 밖이면 더 높음" if historic else "")
                     + " — 지구단위계획·정비(촉진)계획 고시의 기준·허용·상한 용적률이 우선(인센티브로 더 높을 수 있음)"
                     + (f" — 대상지가 {flag} 안이므로 이 값은 참고용(고시 용적률로 바꿔야 함)" if flag else ""))
            self.deal.review.append({"path": "estimates.far_pct", "kind": "용적률 확인",
                                     "reason": f"조례 용적률 {far:,.0f}%로 추정 — 지구단위계획·정비계획 고시 용적률로 바꿔야 함"})
            self._far_warning(flag)
            return
        self.put("far_pct", far, "%", "LAW_FAR_LIMIT",
                 "고시문 용적률이 없어 필지 용도지역의 법정 상한(면적 가중): " + ", ".join(dict.fromkeys(used))
                 + " — 시·군 조례·지구단위계획 상한이 더 낮을 수 있음")
        self._far_warning(flag)

    def _far_warning(self, flag):
        """정비·촉진구역 안이면 건축 규모 장 맨 위에 띄울 경고 문장(숫자 없음)."""
        f = self.deal.get("estimates.far_pct")
        if flag and not f.is_blank:
            self.deal.set("estimates.far_warning", Fact(
                f"주의: 대상지가 {flag} 안 — 적용 용적률은 조례 상한 추정, 고시 용적률로 바꿔야 함",
                None, f.source_id, f.as_of, "document"))

    # ---------------------------------------------------------------- 공사비
    def _gfa(self):
        tot = self.known("gfa_total_m2")
        above = self.known("gfa_above_m2")
        if tot:
            if not above:                      # 연면적만 알면(예: 고시 역산값) 지상은 대지 × 용적률
                site, far = self.value("site_area_m2"), self.value("far_pct")
                above = min(site * far / 100, tot) if site and far else None
            return tot, above or tot
        site, far, br = self.value("site_area_m2"), self.value("far_pct"), self.value("below_ratio_pct")
        if None in (site, far, br):
            return None, None
        above = site * far / 100
        return above * (1 + br / 100), above

    # 서울시 도시계획 조례 제44조 건폐율(%) — 층수 추정용(지구단위계획·정비계획이 우선)
    SEOUL_BCR = (("제1종전용주거", 50), ("제2종전용주거", 40), ("제1종일반주거", 60), ("제2종일반주거", 60),
                 ("제3종일반주거", 50), ("준주거", 60), ("중심상업", 60), ("일반상업", 60), ("근린상업", 60),
                 ("유통상업", 60), ("전용공업", 60), ("일반공업", 60), ("준공업", 60), ("녹지", 20))
    # 국토계획법 시행령 제84조 용도지역별 건폐율 상한(%) — 서울 밖 규모검토용(시·군 조례가 더 낮을 수 있음)
    LAW_BCR = (("제1종전용주거", 50), ("제2종전용주거", 50), ("제1종일반주거", 60), ("제2종일반주거", 60),
               ("제3종일반주거", 50), ("준주거", 70), ("중심상업", 90), ("일반상업", 80), ("근린상업", 70),
               ("유통상업", 80), ("전용공업", 70), ("일반공업", 70), ("준공업", 70), ("녹지", 20))
    BASEMENT_PLATE = 0.85      # 분석 기본값(공개 출처 없음) — 지하층 바닥면적 ÷ 대지면적

    def floors(self):
        """층수가 비면: 지상 = 지상 연면적 ÷ (대지 × 조례 건폐율) 올림(최소 층수), 지하 = 지하 연면적 ÷ (대지 × 0.85) 올림."""
        if "floors_above" not in self.spec:
            return
        tot, above = self._gfa()
        site = self.value("site_area_m2")
        addr = self.deal.meta.get("address") or self.deal.get("site.address_input").value or ""
        if not (tot and above and site) or region_of(addr)["sido"] != "서울":     # 조례 건폐율은 서울만 보유
            return
        rows = (self.deal.table("parcels") or {}).get("rows") or []
        zs = [str(getattr(r.get("zoning"), "value", r.get("zoning")) or "") for r in rows]
        lims = [v for z in zs for k, v in [self._zone_lim(self.SEOUL_BCR, z)] if v]
        import math
        if lims and self.known("floors_above") is None:
            bcr = min(lims)
            n = math.ceil(above / (site * bcr / 100))
            self.put("floors_above", n, "층", "SEOUL_BCR_ORDINANCE",
                     f"지상 연면적 {above:,.0f}㎡ ÷ (대지 {site:,.0f}㎡ × 조례 건폐율 {bcr}%) 올림 — 건폐율을 다 채운 최소 층수. "
                     "타워형이면 바닥면적이 작아 층수가 더 많고, 고시 최고높이를 넘지 않아야 함(설계안으로 바꿀 것)")
        below = tot - above
        extra = ""
        sample_ratio = (self._path("below_ratio_pct") == "estimates.below_ratio_pct"
                        and self.deal.get("estimates.below_ratio_pct").source_id == "NOTICE_GFA_SAMPLES")
        if sample_ratio and self._path("gfa_total_m2") != "planning.notice_gfa_total_m2":
            br = self.const_value("below_ratio_pct")
            extra = (f" — 용적률 제외 면적 {below:,.0f}㎡(고시 표본 배율)에는 지상 제외 면적도 섞여 있어 지하층수에는 "
                     f"쓰지 않고 지하 = 지상 연면적 × 기본 지하비율 {br:g}%로 봄")
            below = above * br / 100
        elif self._path("gfa_total_m2") == "planning.notice_gfa_total_m2":
            # 고시 역산 연면적 − 용적률산정 연면적 = 용적률 산정 제외 면적 전체(지하 + 지상 주차·피난안전구역·주민공동시설 등).
            # 전부를 지하로 보면 지하층수가 과하게 나와 지하 면적은 기본 지하비율로 잡는다
            br = self.const_value("below_ratio_pct")
            extra = (f" — 고시 역산 연면적의 용적률 제외 면적 {below:,.0f}㎡에는 지상 제외 면적도 섞여 있어 지하층수에는 "
                     f"쓰지 않고 지하 = 지상 연면적 × 기본 지하비율 {br:g}%로 봄")
            below = above * br / 100
        if below > 0 and self.known("floors_below") is None:
            n = math.ceil(below / (site * self.BASEMENT_PLATE))
            self.put("floors_below", n, "층", "ANALYSIS_DEFAULT",
                     f"분석 기본값(공개 출처 없음) — 지하 연면적 {below:,.0f}㎡ ÷ (대지 {site:,.0f}㎡ × 지하층 바닥 비율 "
                     f"{self.BASEMENT_PLATE:.0%}) 올림. 주차 계획·설계안으로 바꿀 것" + extra)

    def design_defaults(self):
        """설계안이 없을 때: 지하비율·평형(분석 기본값)과 그로부터 세대수. 용적률·대지면적을 알 때만."""
        site, far = self.value("site_area_m2"), self.value("far_pct")
        if "below_ratio_pct" in self.spec and site and far and not self.known("gfa_total_m2"):
            # 분양 공동주택: 정비계획 고시 표본의 공사비 산정 연면적 배율(용적률 제외 면적 전체, 한 건씩 빼고 검증)
            key = "housing_excl_gfa_ratio_pct" if self.deal.meta.get("sector") == "dev_residential" else "below_ratio_pct"
            self.const("below_ratio_pct", key)
        if self.kind != "housing" or "area_small_m2" not in self.spec:
            return
        c = bench()["constants"]
        ex, er = c["housing_excl_m2"]["value"], c["housing_excl_ratio_pct"]["value"]
        for name, path in (("area_small_m2", "planning.excl_avg_small_m2"), ("area_large_m2", "planning.excl_avg_large_m2")):
            f = self.deal.get(path)
            if not f.is_blank and f.value:
                self.put(name, round(f.value / (er / 100), 1), "㎡", "MODEL",
                         f"고시 평형별 세대수 가중평균 전용 {f.value:,.1f}㎡ ÷ 전용률 {er}%(분석 기본값) = 세대당 공급면적",
                         [path])
        self.put("area_small_m2", round(ex / (er / 100), 1), "㎡", "ANALYSIS_DEFAULT",
                 f"분석 기본값(공개 출처 없음) — 전용 {ex}㎡(국민주택규모 대표 평형) ÷ 전용률 {er}% = 세대당 공급면적. "
                 "평형 구성이 나오면 바꿀 것")
        if self.known("units_large") and "area_large_m2" in self.spec:
            self.put("area_large_m2", round(85 / (er / 100), 1), "㎡", "ANALYSIS_DEFAULT",
                     f"분석 기본값(공개 출처 없음) — 85㎡ 초과 구간의 하한(전용 85㎡) ÷ 전용률 {er}%. 실제 평형이 크면 "
                     "분양수입이 늘어남(평형 구성 자료로 바꿀 것)")
        area = self.value("area_small_m2")
        planned = self.deal.get("planning.units_planned")
        if not planned.is_blank and not self.known("units_large"):
            # 임대 세대(재개발 의무임대·장기전세 등)는 분양하지 않으므로 고시에 세대수가 있으면 뺀다
            rent = self.deal.get("planning.units_rental")
            n_rent = 0 if rent.is_blank else int(rent.value or 0)
            if 0 < n_rent < planned.value:
                self.put("units_small", planned.value - n_rent, "세대", "MODEL",
                         f"고시 계획 세대수 {planned.value:,}세대 − 임대 {n_rent:,}세대(분양하지 않음) = 분양 "
                         f"{planned.value - n_rent:,}세대를 모두 85㎡ 이하로 봄(평형 구성 자료 확인 필요)",
                         ["planning.units_planned", "planning.units_rental"])
                return
            self.put("units_small", planned.value, "세대", "MODEL",
                     f"고시 계획 세대수 {planned.value:,}세대를 모두 85㎡ 이하로 봄(평형 구성 자료 확인 필요)",
                     ["planning.units_planned"])
            return
        tot, above = self._gfa()
        if above and area:
            comm = (self.value("comm_area_py") or 0) * costcalc.M2_PER_PY
            n = int((above - comm) / area)
            if n > 0:
                self.put("units_small", n, "세대", "MODEL",
                         f"(지상 연면적 {above:,.0f}㎡ − 근생 {comm:,.0f}㎡) ÷ 세대당 공급면적 {area:,.1f}㎡ — 커뮤니티·관리시설 "
                         "면적을 빼지 않아 세대수가 많게 나올 수 있음(설계 면적표로 바꿀 것)",
                         [self._path("area_small_m2")] + ([self._path("far_pct"), self._path("site_area_m2")]))

    SALE_COMPS_MIN_N = 5      # 비주거 가격에 쓰는 상업업무용 동 전체 거래 최소 건수(판정 기준)

    def nonres_sale(self):
        """주택개발: 세대수가 정해져 있고 분양·임대 세대 면적이 지상 연면적보다 한참 작으면(주상복합 등)
        남는 지상 면적을 비주거(오피스텔·업무·판매) 분양으로 보고, 같은 구 상업업무용 건물 한 동 전체 실거래의
        연면적 평당 중앙값으로 값을 매긴다. 분양수입 합계가 이미 있으면(고시·입력) 하지 않는다."""
        if self.kind != "housing" or "comm_area_py" not in self.spec:
            return
        if any(self.known(n) is not None for n in ("other_sale_rev", "resi_sale_rev", "comm_area_py", "comm_price_ppy")):
            return
        if self.known("units_small") is None:          # 세대수를 지상 연면적에서 거꾸로 잡은 경우는 남는 면적이 없음
            return
        tot, above = self._gfa()
        a_s, a_l = self.value("area_small_m2"), self.value("area_large_m2")
        if not above or not a_s:
            return
        rent = self.deal.get("planning.units_rental")
        n_rent = 0 if rent.is_blank else (rent.value or 0)
        er = bench()["constants"]["housing_excl_ratio_pct"]["value"]
        ra = self.deal.get("planning.excl_avg_rental_m2")
        a_r = ra.value / (er / 100) if not ra.is_blank and ra.value else a_s
        covered = (self.value("units_small") or 0) * a_s + (self.value("units_large") or 0) * (a_l or a_s) + n_rent * a_r
        from ..model.pfv_runner import NONRES_COVER_MIN
        if covered >= above * NONRES_COVER_MIN:
            return
        rest_py = (above - covered) / costcalc.M2_PER_PY
        med, n = self.deal.get("market.sale_ppy_median"), self.deal.get("market.sale_comps_count")
        if med.is_blank or n.is_blank or (n.value or 0) < self.SALE_COMPS_MIN_N:
            # 값을 매길 근거가 없으면 면적도 넣지 않는다(면적만 넣으면 수입 0인 비주거가 생겨 공사비 배분만 바뀜)
            self.blank_reason("comm_price_ppy", "비주거 분양가: 같은 구 상업업무용 건물 한 동 전체 실거래가 "
                              f"{self.SALE_COMPS_MIN_N}건 미만이라 추정 안 함(오피스텔·상가 분양가 자료 필요)")
            return
        ins = [self._path("units_small"), self._path("area_small_m2")] + (["planning.units_rental"] if n_rent else []) \
            + (["planning.excl_avg_rental_m2"] if not ra.is_blank and n_rent else [])
        self.put("comm_area_py", round(rest_py, 0), "평", "MODEL",
                 f"비주거 분양면적 = 지상 연면적 {above:,.0f}㎡ − 분양·임대 세대 공급면적 {covered:,.0f}㎡ "
                 f"(분양·임대 세대 면적이 지상의 {covered / above * 100:.0f}%뿐이라 나머지를 오피스텔·업무·판매로 봄) — "
                 "커뮤니티·관리시설 면적이 섞여 있어 크게 나올 수 있음, 용도별 면적표로 바꿀 것", ins)
        self.put("comm_price_ppy", med.value, "만원/평", "MODEL",
                 f"같은 구 상업업무용 건물 한 동 전체 실거래 {n.value:,.0f}건 연면적 평당 중앙값 — 기존 건물(토지 포함) "
                 "거래라 신축 오피스텔·상가 분양가와 다를 수 있음",
                 ["market.sale_ppy_median", "market.sale_comps_count"])

    def rental_sale(self):
        """정비사업 임대주택 매각 수입(임대 세대수와 임대 전용면적이 고시에 있을 때만): 공공건설임대 표준건축비 × 임대 연면적.
        재개발 임대주택 인수가격은 건축비(표준건축비)와 부속토지 가격으로 정하는데, 토지 몫은 공개 기준이 없어 넣지 않음."""
        if "rental_sale_rev" not in self.spec or self.kind != "housing" or self.known("rental_sale_rev") is not None:
            return
        if not self.deal.get("planning.notice_rev_total_100m").is_blank:
            return      # 고시 총수입이 있으면 임대 몫도 그 안에 있음(따로 더하면 고시와 어긋남)
        rent, ra = self.deal.get("planning.units_rental"), self.deal.get("planning.excl_avg_rental_m2")
        n_rent = 0 if rent.is_blank else (rent.value or 0)
        if not n_rent:
            return
        if ra.is_blank or not ra.value:
            self.blank_reason("rental_sale_rev", "임대주택 매각 수입: 임대 세대 전용면적이 없어 추정 안 함(임대 평형·인수가격 자료 필요)")
            return
        er = bench()["constants"]["housing_excl_ratio_pct"]["value"]
        m2 = n_rent * ra.value / (er / 100)
        c = bench()["constants"]["rental_std_build_krw_m2"]
        self._src(c["source"])
        self.put("rental_sale_rev", round(c["value"] * m2 / 1e8, 1), "억원", "MODEL",
                 f"임대 {n_rent:,.0f}세대 × 전용 {ra.value:,.1f}㎡ ÷ 전용률 {er}%(분석 기본값) = 임대 연면적 {m2:,.0f}㎡ × "
                 f"공공건설임대 표준건축비 {c['value']:,.0f}원/㎡(층수·면적별 차이 미반영) — 건축비 몫만이고 부속토지 몫은 공개 "
                 "기준이 없어 빠짐(실제 인수가격보다 적게 나옴), 임대 인수가격 자료로 바꿀 것",
                 ["planning.units_rental", "planning.excl_avg_rental_m2"])

    def cost(self):
        if self.cost_kind not in COST_METHOD:
            return
        method, typ, ixk, env = COST_METHOD[self.cost_kind]
        tot, above = self._gfa()
        ms = self.value("months_to_start") or 0
        # 지상 층수는 사용자·공개 자료 값만(최소 층수 추정으로는 공기를 잡지 않음), 지하는 그때 추정값도 씀
        fa = self.known("floors_above") if "floors_above" in self.spec else self.deal.get("assumptions.floors_above").value
        fb = (self.value("floors_below") if "floors_below" in self.spec else self.deal.get("assumptions.floors_below").value) \
            if fa is not None else None
        # 공사기간: 층수를 알면 국토부 산정공식, 아니면 주택은 건산연 3년
        cm_known = self.known("construction_months")
        res = None
        if tot:
            cm0 = cm_known or 36
            res = self._calc(method, typ, ixk, env, tot, above, cm0, ms)
            if fa is not None and cm_known is None:
                # 공사비: 단가가 정해져 있으면(입력·고시 평균단가) 그 단가 × 연면적, 아니면 템플릿 산정액
                kp = self.known("construction_ppy")
                camt = kp * (tot / costcalc.M2_PER_PY) / 1e4 if kp else res["est_amount_pre_esc"] / 1e8
                cwho = (f"공사비 {camt:,.0f}억원 = {'고시 평균단가' if self._path('construction_ppy') == 'planning.notice_build_ppy' else '입력 단가'} "
                        f"{kp:,.0f}만원/평 × 연면적") if kp else f"공사비 {camt:,.0f}억원(템플릿 산정)"
                d = costcalc.duration("housing" if self.kind == "housing" else "other", tot, fa, fb or 0, camt)
                self.put("construction_months", d["months"], "개월", "MODEL",
                         f"국토부 2026 적정 공사기간 가이드라인 부록5 {d['formula']} + 준비45·정리30일 "
                         f"(지상 {fa}층·지하 {fb or 0}층, {cwho})",
                         [self._path("floors_above")] + ([self._path("floors_below")] if fb is not None and "floors_below" in self.spec else [])
                         + ([self._path("construction_ppy")] if kp else []))
                res = self._calc(method, typ, ixk, env, tot, above, d["months"], ms)
        if self.kind == "housing":
            self.const("construction_months", "housing_construction_months")
        if res is None:
            self.blank_reason("construction_ppy", "공사비: 연면적(대지면적×용적률×(1+지하비율)) 또는 연면적 입력 필요 — "
                                                  "입력되면 사용자 공사비 템플릿으로 자동 산정")
            self.blank_reason("design_ppy", "설계·감리비: 연면적이 정해지면 템플릿 요율(설계 3.5%·감리 2%·CM 1%)로 산정")
            self.deal.meta["cost_estimate"] = None
            for t, title in (("cost_estimate", "공사비 산정(사용자 템플릿)"), ("cost_trades", "공종별 직접공사비")):
                self.deal.set_table(t, title, [{"key": "item", "label": "항목", "w": 2}, {"key": "value", "label": "값"}],
                                    [{"item": "연면적이 정해지면 자동 산정",
                                      "value": Fact.blank(note="대지면적·용적률·지하비율 또는 연면적 입력 필요")}])
            return
        cm = self.value("construction_months") or 36
        res = self._calc(method, typ, ixk, env, tot, above, cm, ms)
        tot_py, above_py = tot / costcalc.M2_PER_PY, above / costcalc.M2_PER_PY
        cppy = round(res["contract"] / tot_py / 1e4, 1)
        dppy = round((res["design"] + res["supervision"] + res["cm"]) / above_py / 1e4, 1)
        basis = (f"사용자 공사비 템플릿 {('세부공종 원가계산' if method == 'detailed' else '용도별 단가표 개산')}, "
                 f"연면적 {tot:,.0f}㎡, 공기 {cm}개월, 물가 보정 {res['esc_factor']:.4f}배"
                 + (f"(공사 중간시점까지 연 {res['esc_pct']}%: {res['esc_basis']})" if res.get("esc_basis") else "")
                 + (f", 건설공사비지수 {res['index_ym']}({res['index_cur']}) 기준" if res.get("index_ym") else "")
                 + f" — {COST_METHOD_NOTE[self.cost_kind]}"
                 + (f". 고층 보정 ×{fl['factor']:.4f}: {fl['note']}" if (fl := (self._floor_factor() if method == 'rough' else None)) and fl['factor'] != 1 else ""))
        self.put("construction_ppy", cppy, "만원/평", "MODEL", basis, ["model.costcalc"])
        self.put("design_ppy", dppy, "만원/평", "MODEL",
                 "템플릿 가정치 설계 3.5%·감리 2%·CM 1% ÷ 지상 연면적(평)", ["model.costcalc"])
        if self._path("construction_ppy") == "planning.notice_build_ppy":
            self.put("contingency_pct", 0, "%", "MODEL",
                     "정비계획 고시 공사비 평균단가를 공사비 전체로 보고 예비비를 따로 얹지 않음", ["planning.notice_build_ppy"])
        else:
            self.put("contingency_pct", costcalc.ASSUMED["contingency_pct"], "%", costcalc.SOURCE_ID,
                     "템플릿 가정치(예비비 5%)")
        self.cost_tables(res, method, typ, tot, cm)

    # 문화예술진흥법 시행령 제12조 설치 대상 용도(창고는 대상 아님). 비주거는 연면적 2만㎡까지 1천분의 7, 넘는 부분 1천분의 5
    ART_RES_KINDS = ("housing", "rental_housing")
    ART_NONRES_KINDS = ("office", "datacenter", "hotel", "retail")
    ART_MIN_M2 = 10_000
    METRO_CITIES = ("서울", "부산", "대구", "인천", "광주", "대전", "울산")   # 특별시·광역시(그 밖은 표준건축비 95%)
    TRANSIT_MIN_UNITS = 30      # 주택법 사업계획승인 대상(공동주택 30세대 이상)으로 봄 — 확인 필요

    def statutory_costs(self, rg):
        """법령 요율로 계산되는 비용: 미술작품 설치비, 광역교통시설부담금(주택), 중도금 대출 금리(이자후불제)."""
        tot, above = self._gfa()
        comm_m2 = (self.value("comm_area_py") or 0) * costcalc.M2_PER_PY if self.kind == "housing" else 0.0
        addr = self.deal.meta.get("address") or self.deal.get("site.address_input").value or ""
        ins = [self._path(n) for n in ("gfa_above_m2", "site_area_m2", "far_pct") if n in self.spec]
        # 1) 미술작품 설치비
        ck = self.cost_kind
        if "art_cost" in self.spec and ck in self.ART_RES_KINDS + self.ART_NONRES_KINDS:
            if not above:
                self.blank_reason("art_cost", "미술작품 설치비: 지상 연면적이 정해지면 표준건축비 × 법정 비율로 계산")
            elif above < self.ART_MIN_M2:
                self.put("art_cost", 0, "억원", "MODEL",
                         f"지상 연면적 {above:,.0f}㎡ < 1만㎡ — 문화예술진흥법 시행령 제12조 설치 대상 아님", ins)
            else:
                c = bench()["constants"]["art_std_build_krw_m2"]
                metro = any(m in addr for m in self.METRO_CITIES)
                std = c["value"] * (1 if metro else 0.95)
                res_m2 = max(0.0, above - comm_m2) if ck in self.ART_RES_KINDS else 0.0
                non_m2 = above - res_m2
                won = res_m2 * std * 0.001 + (min(non_m2, 20_000) * 0.007 + max(0.0, non_m2 - 20_000) * 0.005) * std
                self._src(c["source"])
                self.put("art_cost", round(won / 1e8, 1), "억원", "MODEL",
                         f"문화예술진흥법 시행령 제12조·별표 2: 표준건축비 {std:,.0f}원/㎡({'특별시·광역시' if metro else '그 밖 지역 95%'}, 2026년) × "
                         f"(공동주택 {res_m2:,.0f}㎡ × 1천분의 1 + 그 밖 {non_m2:,.0f}㎡ × 2만㎡까지 1천분의 7·초과분 1천분의 5) — "
                         "주차장·기계실을 빼는 법정 연면적 대신 용적률 산정 지상 연면적으로 봄", ins)
        elif "art_cost" in self.spec and ck == "logistics":
            self.put("art_cost", 0, "억원", "MODEL", "창고시설은 문화예술진흥법 시행령 제12조 미술작품 설치 대상 용도가 아님", [])
        # 2) 광역교통시설부담금(주택건설·정비사업)
        if "levies" in self.spec and self.kind == "housing" and self.deal.meta.get("sector") == "dev_officetel":
            self.blank_reason("levies", "각종 부담금: 오피스텔은 주택건설사업이 아니라 광역교통시설부담금 부과 대상인지 확인 필요"
                                        "(대도시권 광역교통 관리에 관한 특별법 시행령 부과 대상 사업), 상하수도 원인자부담금은 지자체 조례 단가 필요")
        elif "levies" in self.spec and self.kind == "housing":
            sido = rg.get("sido")
            rate = 4.0 if sido in ("서울", "경기", "인천") else 2.0 if sido == "5대광역시·세종" and "세종" not in addr else None
            units = sum(self.value(n) or 0 for n in ("units_small", "units_large"))
            rent = self.deal.get("planning.units_rental")
            n_rent = 0 if rent.is_blank else (rent.value or 0)
            if rate is None:
                self.blank_reason("levies", "각종 부담금: 대도시권 밖이라 광역교통시설부담금 대상 여부 확인 필요, 상하수도 원인자부담금은 지자체 조례 단가 필요")
            elif not above:
                self.blank_reason("levies", "각종 부담금: 지상 연면적이 정해지면 광역교통시설부담금(표준건축비 × 부과율 × 주택 연면적) 계산")
            elif units + n_rent < self.TRANSIT_MIN_UNITS:
                self.put("levies", 0, "억원", "MODEL", f"{units + n_rent:,.0f}세대 — 주택법 사업계획승인 대상(30세대) 미만으로 봐 "
                         "광역교통시설부담금 제외", ins)
            else:
                er = bench()["constants"]["housing_excl_ratio_pct"]["value"]
                ra = self.deal.get("planning.excl_avg_rental_m2")
                # 국민주택규모(전용 85㎡) 이하 임대주택은 빼는데, 임대 평형을 모르면 빼지 않음
                rent_m2 = n_rent * ra.value / (er / 100) if n_rent and not ra.is_blank and ra.value and ra.value <= 85 else 0.0
                area = max(0.0, above - comm_m2 - rent_m2)
                c, r = bench()["constants"]["rental_std_build_krw_m2"], bench()["constants"]["transit_levy_rate_pct"]
                won = c["value"] * rate / 100 * area
                self._src(c["source"]); self._src(r["source"])
                self.put("levies", round(won / 1e8, 1), "억원", "MODEL",
                         f"광역교통시설부담금만: 공공건설임대 표준건축비 {c['value']:,.0f}원/㎡(층수·면적별 차이 미반영) × 부과율 "
                         f"{rate:.0f}%({'수도권' if rate == 4 else '그 밖 대도시권'}) × 주택 연면적 {area:,.0f}㎡"
                         + (f"(국민주택규모 임대 {rent_m2:,.0f}㎡ 제외)" if rent_m2 else "")
                         + " — 부대·복리시설과 정비구역 종전 건축물 연면적은 빼지 못해 크게 나올 수 있음. 상하수도 원인자·과밀부담금 미포함",
                         ins + ([self._path("comm_area_py")] if comm_m2 and "comm_area_py" in self.spec else []))
        # 3) 중도금 대출 금리(이자후불제)
        if "mid_loan_rate_pct" in self.spec and self.kind == "housing":
            mr = self.deal.get("market.rate_mortgage_pct")
            if mr.is_blank:
                self.blank_reason("mid_loan_rate_pct", "중도금 대출 금리: 은행 주택담보대출 금리(ECOS)를 못 받음 — 집단대출 조건 필요")
            else:
                self.put("mid_loan_rate_pct", round(mr.value, 2), "%", "MODEL",
                         f"한국은행 ECOS 예금은행 주택담보대출 금리(신규취급액, {mr.as_of}) — 중도금 집단대출은 이보다 높을 수 있음. "
                         "중도금 이자를 시행 주체가 내는 이자후불제로 봄(분석 기본값, 무이자·자납 조건이면 0)",
                         ["market.rate_mortgage_pct"])

    def _calc(self, method, typ, ixk, env, tot, above, cm, ms):
        if method == "detailed":
            return costcalc.detailed(tot, typ, cm, ms, env_kind=env)
        fl = self._floor_factor()
        return costcalc.rough(above, tot - above, typ, cm, ms, index_kind=ixk, above_factor=fl["factor"] if fl else 1.0,
                              mix=self._use_mix(typ, above))

    @staticmethod
    def _use_parts(res, typ):
        """용도별 단가표 기준 금액(물가 보정·간접비 전). 모델 공사비를 이 비율로 나눠 보여 줌."""
        if res.get("method") != "rough":
            return None
        above = res["mix"] or [{"use": typ, "m2": res["gfa_m2"] - res["below_m2"], "unit": res["unit_above"]}]
        rows = [{"use": x["use"], "m2": x["m2"], "unit_won": x["unit"], "base_won": x["m2"] * x["unit"], "below": False}
                for x in above]
        if res["below_m2"]:
            rows.append({"use": "지하·용적률 제외(주차·기계실·공용 등)", "m2": res["below_m2"], "unit_won": res["unit_below"],
                         "base_won": res["base_below"], "below": True})
        return rows

    def _use_mix(self, typ, above):
        """복합 정비사업(주거 + 비주거 나머지 면적): 지상층을 용도별 단가로 나눔. 비주거 용도 구성(오피스텔·상가)은
        공개 자료에 없어 오피스텔 단가를 씀(근린생활시설 단가와 1.3% 차이) — 추정."""
        if self.kind != "housing" or typ != "아파트" or not above:
            return None
        comm = (self.value("comm_area_py") or 0) * costcalc.M2_PER_PY
        if comm <= 0 or comm >= above:
            return None
        return [("아파트", above - comm), (NONRES_COST_USE, comm)]

    def _floor_factor(self):
        """공동주택 고층 보정: 국토부 기본형건축비 고시의 층수 구간별 지상층건축비 비율(16~25층 대비). 26층 이상만, 지상 층수를 알 때만."""
        if self.cost_kind not in ("housing", "rental_housing", "senior_housing"):
            return None
        fa = self.known("floors_above") if "floors_above" in self.spec else None
        return costcalc.floor_factor(fa) if fa else None

    def cost_tables(self, res, method, typ, tot, cm):
        src = "model.costcalc"
        mf = lambda v, u="억원", nd=2: Fact.model(None if v is None else round(v, nd), u, [src])
        rows = []
        for grp, item, amt, rate in res["lines"]:
            rows.append({"grp": grp, "item": item, "amount": mf(amt / 1e8),
                         "ppy": mf(amt / (tot / costcalc.M2_PER_PY) / 1e4, "만원/평", 1),
                         "rate": mf(None if rate is None else rate * 100 if rate < 1.5 else None, "%", 3)})
        self.deal.set_table("cost_estimate", f"공사비 산정({'세부공종 원가계산' if method == 'detailed' else '단가표 개산'}, {typ})", [
            {"key": "grp", "label": "구분", "w": 1.2}, {"key": "item", "label": "항목", "w": 2.4},
            {"key": "rate", "label": "요율(%)", "fmt": ".2f"}, {"key": "amount", "label": "금액(억원)", "fmt": ",.2f"},
            {"key": "ppy", "label": "연면적 평당(만원)", "fmt": ",.1f"}], rows, unit="억원",
            note=f"사용자 공사비 템플릿 v2 계산 순서. 연면적 {tot:,.0f}㎡, 공기 {cm}개월. 템플릿 가정치는 확인 필요")
        if res.get("trades"):
            t = [{"trade": n, "amount": mf(v / 1e8), "ppy": mf(v / (tot / costcalc.M2_PER_PY) / 1e4, "만원/평", 1)}
                 for n, v in res["trades"]]
            self.deal.set_table("cost_trades", "공종별 직접공사비(관급 포함, 물가 보정 전)", [
                {"key": "trade", "label": "공종"}, {"key": "amount", "label": "금액(억원)", "fmt": ",.2f"},
                {"key": "ppy", "label": "연면적 평당(만원)", "fmt": ",.1f"}], t, unit="억원")
        self.deal.meta["cost_estimate"] = {"method": method, "type": typ, "gfa_m2": tot, "months": cm,
                                           "contract_eok": res["contract"] / 1e8,
                                           "total_ex_vat_eok": res["total_ex_vat"] / 1e8,
                                           "use_parts": self._use_parts(res, typ)}
        user = self.known("construction_ppy")
        if user is not None:
            src_p = self._path("construction_ppy")
            who = "정비계획 고시 공사비 평균단가" if src_p == "planning.notice_build_ppy" else "입력"
            self.deal.review.append({"path": src_p, "kind": "공사비 대조",
                                     "reason": f"{who} {user:,.0f}만원/평 vs 사용자 템플릿 산정 "
                                               f"{res['contract'] / (tot / costcalc.M2_PER_PY) / 1e4:,.0f}만원/평(도급공사비, {typ})"})

    # ---------------------------------------------------------------- 자금
    def funding(self):
        """자기자본·본PF Tr.A: 나머지 입력이 다 차 있을 때만, 한 번 계산해 비율로 산정."""
        from ..model import pfv_runner as R, pfv_dev
        if self.kind not in ("housing", "office", "datacenter", "senior"):
            return
        need = [n for n in ("equity", "pf_a") if self.known(n) is None]
        if not need:
            return
        p, ins = R.read_inputs(self.deal, self.spec, self._optional())
        if set(ins.missing) - {"equity", "pf_a"}:
            for n in need:
                self.blank_reason(n, "자기자본·본PF: 다른 빈칸이 채워지면 비율(자기자본 5%·LTC 70%)로 자동 산정")
            return
        q = dict(p)
        q["equity"] = q.get("equity") or 0.0
        q["pf_a"] = q.get("pf_a") or 0.0
        r = pfv_dev.compute(q, self.kind)
        c = bench()["constants"]
        cats = r["cats"]
        base = sum(x for k in ("토지비 등", "공사비", "제세공과금") for _, x in cats.get(k, []))
        eq_r, ltc = c["pf_equity_ratio_pct"]["value"], c["pf_ltc_pct"]["value"]
        self.put("equity", round(r["tic_ex_finance"] * eq_r / 100, 1), "억원", "MODEL",
                 f"금융비 제외 총사업비 {r['tic_ex_finance']:,.0f}억원 × PF 자기자본비율 {eq_r}%(금융위 단계 상향 첫 단계)",
                 ["cost.tdc_ex_finance"])
        self.put("pf_a", round(base * ltc / 100, 1), "억원", "MODEL",
                 f"(토지비 등+공사비+제세공과금) {base:,.0f}억원 × LTC {ltc}%(사용자 템플릿 가정치)", ["cost.tdc_ex_finance"])

    def _optional(self):
        from ..model import MODELS
        mod = MODELS[sectors.get(self.deal.meta.get("sector")).model]
        return getattr(mod, "OPTIONAL", set())


def run(deal, enabled: bool = True) -> dict:
    from ..model import MODELS
    prof = sectors.get(deal.meta.get("sector"))
    mod = MODELS[prof.model]
    kind = getattr(mod, "KIND", None)
    spec = getattr(mod, "SPEC", {})
    if not enabled:
        deal.meta["estimates"] = {"enabled": False}
        return {"rows": []}
    est = Estimator(deal, spec, kind, getattr(mod, "COST_KIND", kind))
    rows = est.run()
    cols = [{"key": "desc", "label": "항목", "w": 2.4}, {"key": "value", "label": "추정값", "w": 1},
            {"key": "unit", "label": "단위", "w": 0.7}, {"key": "basis", "label": "근거", "w": 4}]
    from ..fmt import polish_note
    rows = [{**r, "basis": polish_note(r["basis"]) if isinstance(r.get("basis"), str) else r.get("basis")} for r in rows]
    filled = [r for r in rows if r["src"] != "빈칸"]
    blank = [r for r in rows if r["src"] == "빈칸"]
    deal.set_table("estimates", "추정 가정값 — 확인 필요", cols,
                   [{k: r[k] for k in ("desc", "value", "unit", "basis")} for r in filled],
                   note="사용자가 넣지 않은 가정을 공개자료·법령·사용자 템플릿으로 채운 값. 값을 넣으면 그 값이 우선")
    deal.set_table("estimates_blank", "추정하지 않은 빈칸과 사유", [
        {"key": "desc", "label": "항목", "w": 2.4}, {"key": "basis", "label": "사유", "w": 5}],
        [{"desc": r["desc"], "basis": r["basis"]} for r in blank])
    deal.meta["estimates"] = {"enabled": True, "filled": [r["name"] for r in filled],
                              "blank": [r["name"] for r in blank]}
    return {"rows": rows}
