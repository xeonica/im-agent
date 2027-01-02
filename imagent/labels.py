"""장표에 보이는 내부 이름(출처 ID·값 경로)을 사람이 읽는 한국어로 바꾼다(개선 9).
숫자·출처는 그대로 두고 표시 문구만 바꾼다."""
from __future__ import annotations

import re

SOURCE_SHORT = {"USER_ASSUMPTION": "사용자 가정", "USER_INPUT": "사용자 입력", "MODEL": "모델 계산",
                "ANALYSIS_DEFAULT": "분석 기본값", "SEOUL_FAR_ORDINANCE": "서울시 조례(용적률)",
                "SEOUL_BCR_ORDINANCE": "서울시 조례(건폐율)", "LAW_FAR_LIMIT": "국토계획법 상한"}

AREA = {"assumptions": "가정", "model_inputs": "모델 입력", "planning": "도시계획·고시", "site": "대지·입지",
        "market": "시장", "building": "건축 규모", "revenue": "수입", "cost": "사업비", "returns": "수익률",
        "funding": "자금 조달", "finance": "자금 조달", "narrative": "서술 문장", "estimates": "추정값",
        "leasing": "임대 시장", "rates": "금리", "exit": "매각", "operating": "운영", "tenancy": "임차",
        "location": "입지", "images": "이미지", "parties": "참여사", "monthly": "월별 원장", "deal": "딜 정보", "scale": "규모검토",
        "structure": "투자 구조", "model_flags": "모델 경고", "dd": "실사", "key_sources": "주요 출처",
        "hotel": "호텔 운영", "risk": "리스크", "sens": "민감도", "tables": "표"}

# 값 경로 전체 → 한국어(조각 바꾸기로 어색해지는 이름). 가정·모델 입력·추정값은 모델 입력 정의의 설명을 쓴다.
LEAF = {
    "cost.other_dev_notice": "기타 사업비(고시 맞춤)", "cost.other_soft": "기타 간접비", "cost.capitalized": "건설 중 자본화 비용",
    "cost.corp_tax": "법인세", "cost.finance": "금융비용", "cost.sales": "판매비", "cost.acq_vat": "취득 부가세",
    "cost.land_breakeven": "손익분기 토지비", "cost.land_max_margin": "목표 이익률 기준 최대 토지비",
    "cost.pf_b_undrawn_fee": "중순위 PF 미인출 수수료", "cost.price_per_key": "객실당 가격", "cost.price_per_mw": "MW당 가격",
    "cost.tdc_ex_finance": "금융비 제외 총사업비", "cost.zero_items_warning": "미입력 비용 항목",
    "planning.bcr_max_pct": "건폐율 상한(%)", "planning.est_ratio_pct": "추정비례율(%)",
    "planning.far_allowed_pct": "허용용적률(%)", "planning.far_base_pct": "기준용적률(%)",
    "planning.far_max_pct": "상한용적률(%)", "planning.lot_area_m2": "획지 면적(㎡)",
    "planning.notice_build_cost_100m": "고시 공사비(억원)", "planning.notice_build_ppy": "고시 공사비 평균단가(평당)",
    "planning.notice_build_step_pct": "고시 공사비 민감도 변동폭(%)", "planning.notice_no": "고시 번호",
    "planning.notice_date": "고시 일자", "planning.notice_total_cost_100m": "고시 비용 합계(억원)",
    "planning.notice_ratio_build_high_pct": "고시 공사비 상향 시 비례율(%)",
    "planning.notice_ratio_build_low_pct": "고시 공사비 하향 시 비례율(%)",
    "planning.notice_rev_total_100m": "고시 총수입(억원)", "planning.prior_asset_100m": "고시 종전자산(억원)",
    "planning.residential_ratio_min_pct": "주거비율 하한(%)", "planning.rev_nonres_100m": "고시 비주거 수입(억원)",
    "planning.rev_rental_100m": "고시 임대 수입(억원)", "planning.rev_resi_sale_100m": "고시 공동주택 분양수입(억원)",
    "planning.units_planned": "계획 세대수", "planning.units_rental": "임대 세대수", "planning.height_max_m": "최고높이(m)",
    "structure.vehicle": "투자기구", "structure.pref_equity_pct": "우선주 비중(%)",
    "structure.pref_return_pct": "우선주 수익률(%)", "structure.pref_upside_pct": "우선주 초과수익 배분(%)",
    "market.exit_cap_research_pct": "리서치사 매각 Cap(%)", "market.small_comps_used": "소형 건물 매매 사례 수",
    "market.small_land_ppy_median": "소형 건물 대지 평당가 중앙값", "market.small_gfa_ppy_median": "소형 건물 연면적 평당가 중앙값",
    "market.small_land_ppy_range": "소형 건물 대지 평당가 범위", "market.hotel_adr_won": "호텔 객실 평균단가(원)",
    "market.hotel_occ_pct": "호텔 객실 점유율(%)", "market.hotel_revpar_won": "호텔 판매가능 객실당 매출(원)",
    "market.hug_initial_region": "HUG 초기분양률 지역", "market.hug_initial_sale_pct": "HUG 초기분양률(%)",
    "market.hug_price_ppy": "HUG 평균 분양가(평당)", "market.hug_price_region": "HUG 분양가 지역",
    "market.land_premium_pct": "토지 프리미엄(%)", "market.lease_sample_n": "임대 사례 수",
    "market.rate_base_chg12m_pp": "기준금리 12개월 변동(%p)", "market.rate_ktb3y_chg12m_pp": "국고채 3년 12개월 변동(%p)",
    "market.subscription_ratio": "청약 경쟁률", "market.supply_units": "공급 세대수", "market.unsold_units": "미분양 세대수",
    "returns.after_tax_irr_pct": "세후 IRR(%)", "returns.avg_coc_pct": "평균 배당수익률(%)", "returns.avg_dscr": "평균 DSCR",
    "returns.bep_sale_margin_pp": "손익분기 분양률 여유(%p)", "returns.bep_sale_rate_pct": "손익분기 분양률(%)",
    "returns.best_compare_hold_years": "최고 IRR 보유기간(년)", "returns.best_compare_irr_pct": "보유기간별 최고 IRR(%)",
    "returns.breakeven_exit_cap_pct": "손익분기 매각 Cap(%)", "returns.breakeven_vacancy_pct": "손익분기 공실률(%)",
    "returns.carry_drag_pp": "성과보수로 줄어든 IRR(%p)", "returns.coc_y1_pct": "1년차 배당수익률(%)",
    "returns.com_irr_pct": "보통주 IRR(%)", "returns.com_multiple": "보통주 Multiple", "returns.dcf_gap_pct": "DCF 가치 대비 매입가 차이(%)",
    "returns.dcf_value": "DCF 가치", "returns.debt_yield_pct": "Debt Yield(%)", "returns.equity_multiple": "Equity Multiple",
    "returns.exit_grid_irr_max_pct": "매각 조건표 최고 IRR(%)", "returns.exit_grid_irr_min_pct": "매각 조건표 최저 IRR(%)",
    "returns.exit_spread_pct": "매입·매각 Cap 차이(%p)", "returns.fs_depreciation": "재무제표 감가상각비",
    "returns.fs_net_income": "재무제표 순이익", "returns.fs_years": "재무제표 연수", "returns.going_in_cap_pct": "매입 Cap(%)",
    "returns.gp_carry": "운용사 성과보수", "returns.gross_irr_pct": "보수 전 IRR(%)", "returns.irr_from_income_pct": "운영수익 몫 IRR(%)",
    "returns.irr_leverage_pp": "차입 효과 IRR(%p)", "returns.irr_prob_below_target_pct": "목표 IRR 미달 확률(%)",
    "returns.irr_prob_loss_pct": "원금 손실 확률(%)", "returns.loan_bep_sale_pct": "대출 상환 손익분기 분양률(%)",
    "returns.lp_profit": "투자자 순이익", "returns.margin_on_cost_pct": "투자비 대비 이익률(%)", "returns.margin_pct": "매출 대비 이익률(%)",
    "returns.max_price_at_target": "목표 IRR 기준 최대 매입가", "returns.mc_runs": "확률 시뮬레이션 횟수", "returns.min_dscr": "최저 DSCR",
    "returns.net_multiple": "보수 후 Multiple", "returns.peak_shortfall": "월 최대 자금 부족", "returns.pref_irr_pct": "우선주 IRR(%)",
    "returns.pref_multiple": "우선주 Multiple", "returns.pref_unpaid": "우선주 미지급액", "returns.price_cagr_pct": "매입가 대비 매각가 연평균 상승률(%)",
    "returns.profit": "사업이익", "returns.project_irr_pct": "프로젝트 IRR(%)", "returns.scen_base_dscr": "기준 시나리오 DSCR",
    "returns.scen_base_exit": "기준 시나리오 매각가", "returns.scen_base_irr_pct": "기준 시나리오 IRR(%)",
    "returns.scen_down_dscr": "하방 시나리오 DSCR", "returns.scen_down_exit": "하방 시나리오 매각가",
    "returns.scen_down_irr_pct": "하방 시나리오 IRR(%)", "returns.scen_range_pp": "시나리오 IRR 범위(%p)",
    "returns.scen_up_dscr": "상방 시나리오 DSCR", "returns.scen_up_exit": "상방 시나리오 매각가", "returns.scen_up_irr_pct": "상방 시나리오 IRR(%)",
    "returns.sens_l_irr_max": "민감도 최고 자기자본 IRR", "returns.sens_l_irr_min": "민감도 최저 자기자본 IRR",
    "returns.sens_margin_max": "민감도 최고 이익률", "returns.sens_margin_min": "민감도 최저 이익률",
    "returns.sens_profit_max": "민감도 최고 사업이익", "returns.sens_profit_min": "민감도 최저 사업이익",
    "returns.tax_deducted": "배당소득공제 후 법인세", "returns.tax_engine": "법인세(모델)", "returns.upside_item_count": "업사이드 항목 수",
    "returns.upside_value_pct": "업사이드 가치 비중(%)", "returns.upside_value_total": "업사이드 가치 합계",
    "returns.value_bridge_cap": "가치 변동 중 Cap 몫", "returns.value_bridge_noi": "가치 변동 중 NOI 몫", "returns.fee_basis": "보수 기준",
    "revenue.balcony": "발코니 확장 수입", "revenue.breakpoint_sales_ppy": "비율 임대료 시작 매출(평당)", "revenue.egi_y1": "1년차 유효총수입",
    "revenue.hotel_lease_rent_y1": "호텔 1년차 임대료", "revenue.hotel_lease_share_pct": "호텔 임대료 비중(%)",
    "revenue.noi_exit_fwd": "매각 시점 다음 해 NOI", "revenue.nonres": "비주거 수입", "revenue.nonres_all": "비주거 수입 합계",
    "revenue.nonres_warning": "비주거 수입 경고", "revenue.operating_noi": "운영 NOI", "revenue.pct_rent_first_year": "비율 임대료 첫해",
    "revenue.rental_sale": "임대 분양 수입", "revenue.revpar": "판매가능 객실당 매출", "revenue.rooms_rev_y1": "1년차 객실 매출",
    "revenue.unsold_sale": "미분양 할인 매각 수입", "revenue.vat_deducted": "부가세 공제",
    "tenancy.leased_area_py": "임대 면적(평)", "tenancy.max_expiry_share_pct": "한 해 최대 만기 비중(%)",
    "tenancy.max_expiry_year": "만기 집중 연도", "tenancy.tenant_count": "임차인 수", "tenancy.top_tenant_share_pct": "최대 임차인 비중(%)",
    "tenancy.wale_area_yr": "WALE(면적, 년)", "tenancy.wale_rent_yr": "WALE(임대료, 년)",
    "leasing.rent_step_label": "임대료 인상 방식", "leasing.rollover_cost_noi_pct": "재임대 비용 ÷ NOI(%)",
    "leasing.rollover_cost_total": "재임대 비용 합계", "leasing.rollover_peak_cost": "재임대 비용 최대 연도 금액",
    "leasing.rollover_peak_year": "재임대 비용 최대 연도",
    "finance.cash_trap_total": "현금 유보 합계", "finance.debt_constant_pct": "대출 상수(%)", "finance.deposits": "임대보증금",
    "finance.equity_share_pct": "자기자본 비중(%)", "finance.irr_without_refi": "리파이낸싱 없을 때 IRR", "finance.loan_balance_exit": "매각 시 대출 잔액",
    "finance.loan_fee": "대출 수수료", "finance.ltc_pct": "LTC(%)", "finance.ltv_value_pct": "가치 대비 LTV(%)", "finance.mezz_loan": "중순위 대출",
    "finance.pf_total": "PF 합계", "finance.pf_tranche_count": "PF 트랜치 수", "finance.rate_up1_interest_delta": "금리 1%p 상승 시 이자 증가",
    "finance.refi_cash_out": "리파이낸싱 차환 여유자금", "finance.refi_fee": "리파이낸싱 수수료", "finance.refi_month": "리파이낸싱 시점(월)",
    "finance.refi_new_loan": "리파이낸싱 새 대출", "finance.refi_old_bal": "리파이낸싱 기존 대출 잔액", "finance.refi_value": "리파이낸싱 시점 가치",
    "finance.refi_year": "리파이낸싱 연도", "finance.repay_cover_x": "상환 재원 배수", "finance.repayment": "상환액",
    "finance.shortfall_ratio_pct": "자금 부족 비율(%)",
    "funding.bridge_senior": "브릿지 선순위", "funding.bridge_sub": "브릿지 후순위", "funding.com_equity": "보통주 자기자본",
    "funding.completion_coverage_pct": "준공 시 상환 여력(%)", "funding.extra_equity": "추가 출자", "funding.pf_a": "본PF Tr.A",
    "funding.pf_b": "본PF Tr.B", "funding.pref_equity": "우선주 자기자본", "funding.senior": "선순위 대출", "funding.vat_interest": "부가세 대출 이자",
    "funding.vat_paid": "부가세 납부액", "funding.vat_peak": "부가세 최대 부담액", "funding.vat_peak_month": "부가세 최대 부담 시점(월)",
    "hotel.agop_margin_pct": "조정 영업이익률(%)", "hotel.agop_y1": "1년차 조정 영업이익", "hotel.base_fee_y1": "1년차 기본 운영보수",
    "hotel.fee_total": "운영보수 합계", "hotel.incentive_total": "성과 운영보수 합계", "hotel.incentive_y1": "1년차 성과 운영보수",
    "hotel.irr_without_incentive": "성과 운영보수 없을 때 IRR",
    "monthly.basis": "월별 원장 기준", "monthly.downtime_total": "공실 기간 합계", "monthly.exit_value": "월별 원장 매각가",
    "monthly.free_total": "렌트프리 합계", "monthly.irr_gap_pp": "연·월 단위 IRR 차이(%p)", "monthly.leasing_total": "임대 비용 합계",
    "monthly.levered_irr_pct": "월별 자기자본 IRR(%)", "monthly.low_occ_month": "최저 점유율 시점(월)", "monthly.low_occ_pct": "최저 점유율(%)",
    "monthly.unlevered_irr_pct": "월별 무차입 IRR(%)",
    "narrative.access": "교통 접근성 문장", "narrative.exit_sensitivity": "매각 민감도 문장", "narrative.leasing": "임대 전략 문장",
    "narrative.location": "입지 문장", "narrative.market": "시장 문장", "narrative.planning": "도시계획 문장", "narrative.pricing": "가격 문장",
    "narrative.schedule": "일정 문장", "narrative.sensitivity": "민감도 문장", "narrative.tenancy": "임차 문장", "narrative.thesis": "투자 논리 문장",
    "risk.score_avg": "리스크 평균 점수", "risk.score_count": "리스크 점수 항목 수",
    "sens.tornado_metric": "토네이도 기준 지표", "sens.tornado_top": "가장 민감한 변수", "sens.tornado_top_swing": "가장 민감한 변수 변동폭",
    "sens.tornado_unit": "토네이도 단위", "site.address_input": "입력 주소", "site.dong": "법정동", "site.jibun_address": "지번 주소",
    "site.lat": "위도", "site.lon": "경도", "site.legal_dong_code": "법정동 코드", "site.pnu": "필지 고유번호", "site.road_address": "도로명 주소",
    "scale.bcr_limit_pct": "건폐율 상한(%)", "scale.far_limit_pct": "용적률 상한(%)", "scale.far_pct": "규모검토 용적률(%)",
    "scale.gfa_above_m2": "규모검토 지상 연면적(㎡)", "scale.floors": "규모검토 지상 층수", "scale.height_m": "규모검토 높이(m)",
    "scale.plate_m2": "기준층 면적(㎡)", "scale.parking_spaces": "법정 주차 대수", "scale.binding": "규모를 정한 제한",
    "scale.basis": "규모검토 계산 기준", "scale.scheme": "고른 배치안", "scale.limits_note": "규모검토에서 보지 않은 것", "scale.count": "배치안 동 수", "scale.floors_below": "배치안 지하 층수",
    "scale.bcr_pct": "배치안 건폐율(%)", "scale.gfa_total_m2": "배치안 전체 연면적(㎡)", "images.massing_3d": "3차원 배치 그림", "images.massing_site": "배치도",
    "images.massing_plan": "기준층 평면", "images.massing_section": "단면도", "images.massing_elev": "입면도", "assumptions.bcr_pct": "적용 건폐율(%)", "assumptions.height_limit_m": "최고높이 입력(m)",
    "assumptions.floor_height_m": "층고 입력(m)",
    "dd.checked_count": "실사 확인 항목 수", "dd.open_count": "실사 남은 항목 수", "deal.sector": "섹터", "deal.track": "트랙",
    "key_sources.count": "주요 출처 수", "images.comps_map": "사례 지도", "images.location_map": "위치도", "images.plan_map": "주변 개발 지도",
}

# 값 이름 조각 → 한국어(긴 조각부터 바꾼다)
WORDS = {"cbre": "CBRE", "jll": "JLL", "savills": "세빌스", "genstar": "젠스타메이트", "rent": "임대료",
         "effective": "실질", "nominal": "명목", "vacancy": "공실률", "cap": "Cap", "exit": "매각", "irr": "IRR",
         "noi": "NOI", "price": "가격", "ppy": "평당가", "area": "면적", "gfa": "연면적", "far": "용적률",
         "pct": "(%)", "m2": "(㎡)", "py": "(평)", "count": "건수", "median": "중앙값", "total": "합계",
         "zone": "구역", "net": "순", "site": "대지", "land": "토지", "cost": "비용", "sale": "매매", "comps": "사례",
         "deposit": "보증금", "mgmt": "관리비", "opex": "운영비", "occupancy": "임대율", "tenant": "임차인",
         "floors": "층수", "above": "지상", "below": "지하", "ratio": "비율", "fee": "보수", "loan": "대출",
         "equity": "자기자본", "rate": "금리", "levered": "자기자본", "unlevered": "무차입", "value": "가치",
         "purchase": "매입", "official": "공시", "notice": "고시", "max": "상한", "min": "하한", "units": "세대수",
         "height": "높이", "parcels": "필지", "parcel": "필지", "name": "이름", "date": "일자", "basis": "기준",
         "warning": "경고", "nla": "임대면적", "y1": "1년차", "stabilized": "안정화", "months": "개월",
         "construction": "공사", "design": "설계", "tdc": "총사업비", "resi": "주거", "comm": "근생",
         "share": "비중", "small": "소형", "large": "대형", "growth": "상승률", "income": "수입", "map": "지도",
         "lease": "임대", "dongs": "동 수", "photo": "사진", "station": "역", "nearest": "최근접", "m": "(m)",
         "100m": "(억원)", "won": "(원)", "yr": "(년)", "pp": "(%p)", "x": "(배)", "mw": "MW", "kw": "kW",
         "risk": "리스크", "narrative": "문장", "sample": "사례", "n": "수", "step": "단계", "build": "공사비",
         "acq": "취득", "tax": "세", "avg": "평균", "debt": "부채", "yield": "수익률", "target": "목표", "hold": "보유",
         "years": "년", "year": "연도", "month": "월", "first": "첫해", "peak": "최대", "low": "최저", "high": "최고",
         "base": "기준", "up": "상방", "down": "하방", "range": "범위", "total_": "합계", "other": "기타", "dev": "개발",
         "senior": "선순위", "mezz": "중순위", "bridge": "브릿지", "pref": "우선주", "com": "보통주", "refi": "리파이낸싱",
         "tranche": "트랜치", "profit": "이익", "margin": "이익률", "multiple": "Multiple", "dscr": "DSCR", "ltv": "LTV",
         "ltc": "LTC", "pf": "PF", "a": "A", "b": "B", "c": "C", "vat": "부가세", "interest": "이자", "paid": "납부",
         "unpaid": "미지급", "new": "새", "old": "기존", "out": "인출", "balance": "잔액", "bal": "잔액", "region": "지역",
         "initial": "초기", "hotel": "호텔", "rooms": "객실", "adr": "객실 평균단가", "occ": "점유율", "revpar": "RevPAR",
         "unsold": "미분양", "supply": "공급", "subscription": "청약", "premium": "프리미엄", "rental": "임대",
         "residential": "주거", "nonres": "비주거", "balcony": "발코니", "rev": "수입", "sales": "판매", "soft": "간접비",
         "finance": "금융", "capitalized": "자본화", "corp": "법인", "deducted": "공제", "depreciation": "감가상각",
         "engine": "방식", "item": "항목", "items": "항목", "zero": "미입력", "checked": "확인", "open": "남은",
         "score": "점수", "metric": "지표", "top": "최상위", "swing": "변동폭", "unit": "단위", "label": "이름",
         "vehicle": "투자기구", "flags": "경고", "plan": "계획", "planned": "계획", "prior": "종전", "asset": "자산",
         "allowed": "허용", "bcr": "건폐율", "est": "추정", "lot": "획지", "wale": "WALE", "expiry": "만기",
         "leased": "임대된", "rollover": "재임대", "downtime": "공실 기간", "free": "렌트프리", "leasing": "임대",
         "gap": "차이", "dcf": "DCF", "gross": "보수 전", "carry": "성과보수", "drag": "감소", "gp": "운용사",
         "lp": "투자자", "after": "후", "prob": "확률", "loss": "손실", "bep": "손익분기", "breakeven": "손익분기",
         "coc": "배당수익률", "egi": "유효총수입", "fwd": "다음 해", "spread": "차이", "going": "매입", "in": "",
         "per": "당", "key": "키", "upside": "업사이드", "scen": "시나리오", "sens": "민감도", "mc": "확률 시뮬레이션",
         "runs": "횟수", "fs": "재무제표", "cagr": "연평균 상승률", "incentive": "성과 보수", "agop": "조정 영업이익",
         "without": "없을 때", "cash": "현금", "trap": "유보", "constant": "상수", "deposits": "보증금", "repay": "상환",
         "repayment": "상환", "cover": "배수", "coverage": "여력", "completion": "준공", "shortfall": "부족",
         "extra": "추가", "sub": "후순위", "undrawn": "미인출", "delta": "증가", "up1": "1%p 상승", "chg12m": "12개월 변동",
         "ktb3y": "국고채 3년", "research": "리서치사", "hug": "HUG", "tornado": "토네이도", "sector": "섹터",
         "track": "트랙", "address": "주소", "input": "입력", "road": "도로명", "jibun": "지번", "dong": "법정동",
         "legal": "법정", "code": "코드", "lat": "위도", "lon": "경도", "pnu": "필지 고유번호", "access": "교통",
         "location": "입지", "market": "시장", "planning": "도시계획", "pricing": "가격", "schedule": "일정",
         "sensitivity": "민감도", "tenancy": "임차", "thesis": "투자 논리", "model": "모델", "operating": "운영",
         "project": "프로젝트", "return": "수익률", "best": "최고", "compare": "비교", "grid": "조건표",
         "from": "기여", "leverage": "차입 효과", "breakpoint": "기준 매출", "pct_": "", "all": "전체",
         "p10": "하위 10%", "p50": "중앙", "p75": "상위 25%", "p90": "상위 10%", "ex": "제외", "on": "대비",
         "at": "기준", "l": "자기자본", "no": "번호", "fixed": "고정", "variable": "매출 연동"}


def source(deal, sid) -> str:
    """출처 ID → 짧은 이름(장표 표의 '출처' 칸)."""
    if not sid:
        return ""
    if sid in SOURCE_SHORT:
        return SOURCE_SHORT[sid]
    src = deal.ledger.get(sid) if deal is not None else None
    if not src:
        return sid
    t = re.sub(r"\s*[—(].*$", "", str(src.title or sid)).strip() or sid
    return t if len(t) <= 22 else t[:21] + "…"


_SPEC: dict | None = None


def _spec_labels() -> dict:
    """모델 입력 정의(SPEC)의 설명 → 짧은 이름(괄호·줄표 뒤 설명은 뺀다)."""
    global _SPEC
    if _SPEC is None:
        _SPEC = {}
        try:
            from .model import MODELS
        except Exception:      # 모델을 못 읽으면 조각 바꾸기로만 이름을 만든다
            return _SPEC
        for m in MODELS.values():
            for attr in dir(m):
                v = getattr(m, attr, None)
                if not attr.endswith("SPEC") or not isinstance(v, dict):
                    continue
                for n, t in v.items():
                    if isinstance(t, tuple) and len(t) == 3 and isinstance(t[2], str) and n not in _SPEC:
                        d = re.split(r"\s*[(（]|\s+—\s+|,\s", t[2])[0].strip()
                        if d:
                            _SPEC[n] = d
    return _SPEC


def _words(leaf: str) -> str:
    parts = [x for x in (WORDS.get(w, w) for w in leaf.split("_") if w) if x]
    out = " ".join(parts)
    return re.sub(r"\s+\(", "(", out)


def path(deal, p: str) -> str:
    """값 경로 → 한국어 이름. tables.X[i].col 은 '표 제목 i+1행 칸 이름'."""
    p = str(p or "")
    m = re.match(r"tables\.(\w+)(?:\[(\d+)\])?(?:\.(\w+))?$", p)
    if m:
        t = (deal.table(m.group(1)) or {}) if deal is not None else {}
        title = t.get("title") or _words(m.group(1))
        s = title
        if m.group(2) is not None:
            s += f" {int(m.group(2)) + 1}행"
        if m.group(3):
            lab = next((c.get("label") for c in t.get("columns") or [] if c.get("key") == m.group(3)), None)
            s += " " + (lab or _words(m.group(3)))
        return s
    if "." not in p:
        return AREA.get(p, p)
    area, leaf = p.split(".", 1)
    if p in LEAF:
        return f"{AREA.get(area, area)} · {LEAF[p]}"
    if area in ("assumptions", "model_inputs", "estimates") and leaf in _spec_labels():
        return f"{AREA.get(area, area)} · {_spec_labels()[leaf]}"
    return f"{AREA.get(area, area)} · {_words(leaf.replace('.', '_'))}"


_ENV_RE = re.compile(r"환경변수\s+([A-Z][A-Z0-9_]+)\s*가 없습니다\s*(?:\(([^()]*(?:\([^()]*\)[^()]*)*)\))?")
_KEYNAME_RE = re.compile(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_(?:KEY|SECRET|DOMAIN))\b(\s*(?:가|이)?\s*없음)?")
_PATH_RE = re.compile(r"\b([a-z_]+)\.([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*)(?:\[\d+\](?:\.[a-z0-9_]+)?)?")
_IDENT_RE = re.compile(r"(?<![\w.])'?([a-z][a-z0-9]*(?:_[a-z0-9]+)+)'?(?![\w.(])")


def _key_desc(env: str, desc: str | None = None) -> str:
    """API 키 이름 → '브이월드 자료 필요(토지이용계획·…)' 같은 말. 키 이름은 쓰지 않는다."""
    if not desc:
        try:
            from .collect.http import KEYS
            desc = KEYS.get(env, "")
        except Exception:
            desc = ""
    desc = re.sub(r"\s*(REST\s+)?API\s*(키)?|\s*인증키|\s*공유서비스|\(Decoding\)", "", desc or "").strip()
    if not desc:
        return "공공자료 연결 필요"
    name, _, what = desc.partition(" — ")
    return f"{name.strip()} 자료 필요" + (f"({what.strip()})" if what.strip() else "")


def plain_note(deal, text: str) -> str:
    """검토 표에 싣는 안내 문장에서 내부 항목 이름(assumptions.bldg_ratio_pct·bldg_ratio_pct)과
    공공 API 키 이름(VWORLD_KEY 등)을 한글 항목명·'○○ 자료 필요' 로 바꾼다."""
    s = str(text or "")
    if not s:
        return s
    s = _ENV_RE.sub(lambda m: _key_desc(m.group(1), m.group(2)), s)
    s = _KEYNAME_RE.sub(lambda m: _key_desc(m.group(1)), s)

    def _p(m):
        if m.group(1) not in AREA and m.group(1) != "tables":
            return m.group(0)
        return path(deal, m.group(0))
    s = _PATH_RE.sub(_p, s)
    spec = _spec_labels()

    def _i(m):
        w = m.group(1)
        if w in spec:
            return spec[w]
        if any(t in WORDS for t in w.split("_")):
            return _words(w)
        return m.group(0)
    return _IDENT_RE.sub(_i, s)
