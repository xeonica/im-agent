"""트랙·섹터 등록부 — 에이전트가 어떤 딜을 어떤 모델·목차·수집 방식으로 처리하는지 한 곳에서 정한다.

트랙
  development : 개발(토지 매입 → 인허가 → 공사 → 분양 또는 임대) — 수익원은 분양수입 또는 준공 후 가치
  operating   : 실물(이미 운용 중인 자산 매입 → 보유 → 매각) — 수익원은 임대 NOI 와 매각차익

새 섹터를 넣는 법
  1) 모델이 같으면 PROFILES 에 한 줄(라벨·비교사례 필터·문장 자리)만 추가
  2) 모델이 다르면 imagent/model/<모델>.py 에 SPEC·run()·sensitivity() 를 만들고 MODELS 에 등록
  3) 목차는 imagent/outlines/<outline>.yaml (트랙 공통 목차를 그대로 써도 됨)
"""
from __future__ import annotations

from dataclasses import dataclass, field

TRACKS = {"development": "개발", "operating": "실물(운용 자산)"}


@dataclass(frozen=True)
class Profile:
    id: str
    track: str
    sector: str            # 섹터 라벨(IM 문구에 들어감)
    model: str             # imagent.model.<model>
    outline: str           # imagent/outlines/<outline>.yaml (빈 값이면 아직 IM 생성 불가)
    status: str            # ready(합성 딜로 PPT·대조 통과) | partial(일부) | planned(자리만)
    rtms_kinds: tuple = ("apt_trade",)
    comps: dict = field(default_factory=dict)   # 실거래 필터·라벨: use_keywords, area_label, min_built
    narrative: tuple = ()
    note: str = ""


DEV_NARR = ("thesis", "location", "access", "planning", "pricing", "schedule", "sensitivity",
            "risk_1", "risk_2", "risk_3", "risk_4")
OP_NARR = ("thesis", "location", "access", "market", "tenancy", "leasing", "exit", "sensitivity", "exit_sensitivity",
           "risk_1", "risk_2", "risk_3")

PROFILES: dict[str, Profile] = {p.id: p for p in [
    # ── 개발 (월별 PFV 엔진: 토지 → 인허가 → 착공 → 준공 → 청산, 사용자 제공 개발 엑셀 3종의 계산 순서)
    Profile("dev_residential", "development", "주거(공동주택·근생 분양)", "housing_pfv", "development", "ready",
            ("apt_trade", "nrg_trade"), {"area_label": "전용", "kinds": ["apt_trade"]}, DEV_NARR,
            "주택개발 엑셀 구조: 분양률×계약금·중도금·잔금, 85㎡ 초과 VAT, 시공사 분양불. 세운641 시범 딜"),
    Profile("dev_officetel", "development", "오피스텔(분양형 개발)", "officetel_pfv", "development", "ready",
            ("offi_trade",), {"area_label": "전용", "kinds": ["offi_trade"]}, DEV_NARR,
            "오피스텔 개발수지 샘플 구조: 주택개발 엔진에 오피스텔 규칙(건물분 VAT 과세·학교용지 없음·비주택 보존등기). "
            "분양가는 주변 오피스텔 매매 실거래 전용평당 중앙값(기존 거래라 신축 분양가와 다를 수 있음), 호실 면적은 실거래 전용 중앙값, 호실 수는 같은 동 오피스텔 건축물대장 호당 연면적으로 추정(설계안이 있으면 입력)"),
    Profile("dev_office", "development", "오피스(개발 후 임대·매각)", "office_dev", "development", "ready",
            ("nrg_trade",), {"use_keywords": ["업무"], "area_label": "연면적"}, DEV_NARR,
            "성수 오피스 엑셀 구조: 준공 후 NOI÷Cap 매각, 준공 시 선순위 차환"),
    Profile("dev_mixed", "development", "복합개발(분양 + 임대 후 매각)", "mixed_dev", "development", "ready",
            ("nrg_trade", "offi_trade"), {"use_keywords": ["업무", "판매", "근린"], "area_label": "연면적"}, DEV_NARR,
            "오피스 개발 월별 엔진에 분양분을 더함: 분양 면적 × 분양가 × 분양률(계약금·잔금 일정) + 임대분 안정화 NOI ÷ Cap 매각. "
            "공사비·대출·IRR 은 건물 전체로 한 번. 분양 면적·분양가·분양률·임대면적은 설계안·분양 계획 필요"),
    Profile("dev_datacenter", "development", "데이터센터(개발 후 매각)", "datacenter_dev", "development", "ready",
            ("nrg_trade",), {"area_label": "연면적"}, DEV_NARR, "데이터센터 엑셀 구조: 수전용량(MW)×MW당 매각가"),
    Profile("dev_logistics", "development", "물류센터(개발 후 임대·매각)", "logistics_dev", "development", "ready",
            ("nrg_trade",), {"use_keywords": ["창고", "물류"], "area_label": "연면적"}, DEV_NARR,
            "오피스 개발과 같은 월별 엔진(NOI÷Cap 매각). 공사비 추정은 템플릿 단가표 '창고', 저온 설비는 별도공사"),
    Profile("dev_hotel", "development", "호텔(개발 후 임차형 운영·매각)", "hotel_dev", "development", "ready",
            ("nrg_trade",), {"use_keywords": ["숙박"], "area_label": "연면적"}, DEV_NARR,
            "오피스 개발과 같은 월별 엔진: 운영사 마스터리스 임대료 기준 NOI÷Cap 매각. 위탁운영형 수익은 실물 호텔 모델. "
            "공사비는 단가표에 호텔이 없어 기숙사 대용(연회·주방·FF&E 별도)"),
    Profile("dev_retail", "development", "리테일(개발 후 임대·매각)", "retail_dev", "development", "ready",
            ("nrg_trade",), {"use_keywords": ["판매", "근린"], "area_label": "연면적"}, DEV_NARR,
            "오피스 개발과 같은 월별 엔진(NOI÷Cap 매각). 공사비는 단가표 '근린생활시설'"),
    Profile("dev_rental_housing", "development", "임대주택(Build-to-Rent, 개발 후 임대·매각)", "rental_dev", "development", "ready",
            ("apt_trade", "apt_rent"), {"area_label": "전용"}, DEV_NARR,
            "오피스 개발과 같은 월별 엔진. 월세는 주변 아파트 월세 실거래(전용평당) 중앙값, 공사비는 단가표 '아파트'"),
    Profile("dev_senior_housing", "development", "시니어하우징(노인복지주택 임대형, 개발 후 입주)", "senior_dev", "development", "ready",
            ("apt_trade", "nrg_trade"), {"area_label": "전용"}, DEV_NARR,
            "입주 보증금(세대×전용평×평당 보증금×입소율)은 부채: 준공 때 받고 청산 때 매각가(향후 12개월 EBITDA ÷ 매각 Cap)에서 차감. "
            "수입 = 매각가 + 근생 분양 + 준공~청산 운영 EBITDA, 5개년 운영수지(관리비·식비−운영비 비율), 관리비·식비×공사비 민감도(보증금은 이익에 영향 없어 민감도에서 뺌). "
            "보증금·관리비·식비·운영비 비율·매각 Cap은 공개 기준이 없어 입력 필요. 공사기간은 지상·지하 층수를 넣으면 국토부 공식, 없으면 건산연 3년으로, 준공→청산은 입소가 차는 12개월(대형 단지 사례)로 채움(모두 추정, 입력하면 그 값), 자기자본·본PF는 나머지가 다 차면 비율(자기자본 5%·LTC 70%)로 자동 산정. 공사비는 단가표 '아파트'"),
    Profile("dev_residential_simple", "development", "주거(분양형 복합, 간이)", "residential_sale", "residential_sale", "ready",
            ("apt_trade",), {"area_label": "전용"}, DEV_NARR, "착공 기준 간이 모델(이전 버전). 비율 가정만으로 빠르게 볼 때"),
    Profile("dev_office_simple", "development", "오피스(개발, 간이)", "office_lease", "", "partial",
            ("nrg_trade",), {"use_keywords": ["업무"], "area_label": "연면적"}, DEV_NARR,
            "VELORA 재현용 YoC·직접환원가치. 월별 계산은 dev_office 사용"),
    # ── 실물
    Profile("op_office", "operating", "오피스", "operating_hold", "operating", "ready",
            ("nrg_trade",), {"use_keywords": ["업무"], "area_label": "연면적"}, OP_NARR),
    Profile("op_logistics", "operating", "물류센터", "operating_hold", "operating", "ready",
            ("nrg_trade",), {"use_keywords": ["창고", "물류"], "area_label": "연면적"}, OP_NARR,
            "상온·저온 구분은 임대료 가정을 면적 가중평균으로 넣음"),
    Profile("op_retail", "operating", "리테일", "operating_hold", "operating", "ready",
            ("nrg_trade",), {"use_keywords": ["판매", "근린"], "area_label": "연면적"}, OP_NARR,
            "매출 연동 임대료(선택): 임차인 매출 × 요율이 기본 임대료를 넘는 몫을 초과 임대료로"),
    Profile("op_mixed", "operating", "복합(층별 용도별)", "mixed_hold", "operating", "ready",
            ("nrg_trade",), {"use_keywords": ["업무", "판매", "근린"], "area_label": "연면적"}, OP_NARR,
            "오피스·근생·주거 등이 섞인 건물: 건축물대장 층별 용도로 면적을 나누고 용도별 임대료·임대율·Cap으로 "
            "NOI ÷ Cap을 더해 가치를 냄. 대출·세금·IRR은 건물 전체로 한 번"),
    Profile("op_hotel", "operating", "호텔", "hotel_hold", "operating_hotel", "ready",
            ("nrg_trade",), {"use_keywords": ["숙박"], "area_label": "연면적"}, OP_NARR,
            "위탁운영형: 객실 수×ADR×점유율, GOP 마진, 운영사 기본보수·인센티브 보수(선택). 임차형 호텔은 op_hotel_lease"),
    Profile("op_hotel_lease", "operating", "호텔(임차형·마스터리스)", "operating_hold", "operating", "ready",
            ("nrg_trade",), {"use_keywords": ["숙박"], "area_label": "연면적"}, OP_NARR,
            "운영사가 고정 임대료를 내는 임차형 호텔: 임대차 모델 그대로(임대료는 계약 조건 입력). 위탁운영형은 op_hotel"),
    Profile("op_rental_housing", "operating", "임대주택(기업형·기숙사·코리빙)", "operating_hold", "operating", "ready",
            ("apt_trade", "apt_rent"), {"area_label": "전용"}, OP_NARR,
            "세대 전용면적 × 전용평당 월세. 월세·보증금은 주변 아파트 월세 실거래 중앙값, 취득세는 주택 중과·감면 확인 필요라 빈칸"),
    Profile("op_datacenter", "operating", "데이터센터", "dc_hold", "operating_dc", "ready",
            ("nrg_trade",), {}, OP_NARR, "IT 용량(MW)×kW당 임대료, 전력비는 임차인 부담(pass-through)으로 봄"),
]}

# 예전 이름 → 새 프로필
ALIASES = {"residential_sale": "dev_residential_simple", "office_lease": "dev_office_simple",
           "mixed_use": "dev_office_simple", "housing": "dev_residential", "datacenter": "dev_datacenter"}


def get(pid: str | None) -> Profile:
    pid = ALIASES.get(pid or "dev_residential", pid or "dev_residential")
    if pid not in PROFILES:
        raise SystemExit(f"모르는 섹터: {pid}. 가능한 값: {', '.join(PROFILES)}")
    return PROFILES[pid]


def table() -> str:
    lines = []
    for tr, tl in TRACKS.items():
        lines.append(f"[{tl}]")
        for p in PROFILES.values():
            if p.track == tr:
                st = {"ready": "사용 가능", "partial": "일부", "planned": "예정"}[p.status]
                lines.append(f"  {p.id:22s} {p.sector:14s} {st:6s} 모델={p.model:16s} {p.note}")
    return "\n".join(lines)
