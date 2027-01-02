# IM 자동화 에이전트 (imagent)

주소와 공개자료로 부동산 IM(투자설명자료) 초안 PPT, 사업수지 엑셀, 출처 장부, 검토 메모를 한 번에 만든다.
첫 시범 딜은 세운6-4-1구역 PFV(분양형), 틀은 VELORA OFFICE IM B-2(52장)에서 뽑았다.

## 공동 개발

[새 채팅 시작 문구와 인수인계](HANDOFF.md) · [개발 지침](AGENTS.md) · [변경 이력](CHANGELOG.md) · [개발 현황과 후보](ROADMAP.md) · [자동 테스트](https://github.com/xeonica/im-agent/actions/workflows/tests.yml)

`main` 대상 PR과 `main` 푸시에서 전체 테스트를 실행한다. 로컬에서는 `python -m pip install -r requirements-dev.txt` 후 `python -m pytest -q -ra`를 실행한다. 엑셀 수식 재계산에는 LibreOffice Calc(`soffice`)가 필요하다.

## 원칙

- **숫자를 지어내지 않는다.** 모든 값은 API·문서·사람 입력·모델 계산 중 하나에서 오고, 출처가 없으면 빈칸 `[ ]`(빨간색)으로 나간다.
- 모든 값은 출처 장부(`deal.json`의 `sources`)에 출처·기준일·방법과 함께 기록되고, 부록 '출처 장부' 쪽에 자동으로 실린다.
- 고시문 등 문서에서 읽은 값은 `review`(원문 대조 필요) 상태로 들어간다.
- 모델 입력이 하나라도 비면 그 입력에 기대는 결과도 빈칸이 된다.
- PPT를 만든 뒤 숫자를 다시 읽어 엑셀·딜 파일과 대조한다. 사라진 값, 어긋난 값, 출처 없는 숫자가 0건이어야 통과.

## 설치

```bash
python -m pip install -r requirements.txt
```

## 키 설정 (환경변수로만)

키는 파일이나 채팅에 적지 말고 환경변수로만 넣는다. 키가 없으면 그 단계는 빈칸으로 남고 나머지는 계속 진행된다.

| 환경변수 | 쓰는 곳 | 받는 곳 |
|---|---|---|
| `JUSO_KEY` | 주소 → 지번·법정동코드·필지코드(PNU) | business.juso.go.kr (검색 API 승인키) |
| `VWORLD_KEY` | 좌표, 위치도, 토지특성, 토지이용계획 | vworld.kr 오픈API 인증키 |
| `VWORLD_DOMAIN` | 브이월드 키에 등록한 도메인(키 발급 시 적은 값) | — |
| `DATA_GO_KR_KEY` | 건축물대장, 국토부 실거래가 | data.go.kr 일반 인증키(각 API 활용신청 필요) |
| `REB_KEY` | 한국부동산원 통계(선택, 통계표 ID 지정 필요) | reb.or.kr R-ONE |

Windows PowerShell 예: `$env:JUSO_KEY = "발급받은키"` · macOS/Linux 예: `export JUSO_KEY=발급받은키`

설정 상태 확인: `python -m imagent keys`

## 첫 실행 체크리스트 (본인 PC)

1. **도로명주소 API 키** — business.juso.go.kr 에서 '검색 API' 승인키 신청 → `JUSO_KEY`
2. **브이월드 키** — vworld.kr 회원가입 후 오픈API 인증키 발급(사용할 도메인 등록) → `VWORLD_KEY`, 등록한 도메인 → `VWORLD_DOMAIN`
3. **공공데이터포털 키** — data.go.kr 에서 아래 두 API 를 '활용신청'(승인까지 시간이 걸릴 수 있음) → 일반 인증키를 `DATA_GO_KR_KEY` 로
   - 국토교통부 건축HUB 건축물대장정보 서비스
   - 국토교통부 아파트 매매 실거래가 자료(필요하면 오피스텔·상업업무용도)
4. **(선택) 부동산원 R-ONE 키** — `REB_KEY`. 지금 버전은 통계표 ID 를 직접 지정할 때만 사용
5. 키는 환경변수로만 넣기 (파일·채팅·코드에 적지 않기) → `python -m imagent keys` 로 '설정됨' 확인
6. `deals/seun641/assumptions.draft.yaml` 을 검토하고, 쓸 값만 `assumptions.yaml` 로 옮기기
7. 실행: `python -m imagent run --deal deals/seun641`
8. `out/review.md` 에서 '수집 단계 메모'를 확인. API 응답 모양이 달라 실패한 항목은 `imagent/collect/apis.py` 의 필드명을 고치면 됨

## 실행

```bash
# 1) 세운641 시범: 수집 → 모델 → 엑셀 → PPT → 숫자 대조
python -m imagent run --deal deals/seun641 --address "서울특별시 중구 인현동2가 181-22" \
    --name "세운6-4-1구역 PFV" --sector dev_residential

# 고시문 PDF가 있으면 계획 지표 후보를 자동으로 읽음(모두 '원문 대조 필요')
python -m imagent run --deal deals/seun641 --notice 고시문.pdf

# 2) 새 딜: 입력 틀만 만들기 (섹터 목록은 python -m imagent sectors)
python -m imagent init --deal deals/새딜 --sector op_office

# 실물 딜 예: 운용 중인 오피스 매입
python -m imagent run --deal deals/새딜 --address "주소" --name "자산명" --sector op_office

# 디자인 테마 고르기(기본 velora). velora · velora_photo · navy · forest · mono
python -m imagent run --deal deals/새딜 --address "주소" --name "자산명" --sector op_office --theme navy

# 3) 사람이 PPT를 고친 뒤 숫자 대조만 다시
python -m imagent check --pptx deals/seun641/out/IM.pptx --deal deals/seun641/deal.json --xlsx deals/seun641/out/model.xlsx

# 테스트
python -m pytest -q
python scripts/velora_roundtrip.py VELORA.pptx out_velora   # 1단계 통과 기준(52장 숫자 전부 재현)
python scripts/velora_semantic.py                           # 임대형 모델 = VELORA 원본 YoC
```

## 트랙과 섹터

| 트랙 | 섹터 프로필 | 상태 | 모델 | 목차 |
|---|---|---|---|---|
| 개발 | `dev_residential` 주거(공동주택·근생 분양) | 사용 가능 | 월별 개발 PFV 엔진 — 주택개발 엑셀 구조 | 개발 PFV 32장 |
| 개발 | `dev_office` 오피스(개발 후 임대·매각) | 사용 가능 | 월별 개발 PFV 엔진 — 성수 오피스 엑셀 구조 | 개발 PFV 32장 |
| 개발 | `dev_datacenter` 데이터센터(개발 후 매각) | 사용 가능 | 월별 개발 PFV 엔진 — 데이터센터 엑셀 구조 | 개발 PFV 32장 |
| 개발 | `dev_residential_simple` 주거(간이) | 사용 가능 | 착공 기준 비율 가정 간이 모델(이전 버전) | 분양형 25장 |
| 개발 | `dev_office_simple` 오피스(간이) | 일부 | YoC·직접환원가치(VELORA 재현) | — |
| 실물 | `op_office` 오피스 | 사용 가능 | 매입·보유·매각 연 단위 | 실물 27장 내외 |
| 실물 | `op_logistics` 물류센터 | 사용 가능 | 같은 모델(상온·저온은 가중평균 임대료) | 실물 27장 내외 |
| 실물 | `op_retail` 리테일 | 사용 가능 | 같은 모델(고정 임대료만) | 실물 27장 내외 |
| 실물 | `op_hotel` 호텔 | 예정 | 객실 운영수익 모델 필요 | — |
| 실물 | `op_datacenter` 데이터센터 | 예정 | 전력 용량 기준 임대료 모델 필요 | — |

- 등록부는 `imagent/sectors.py` 한 곳. 모델이 같은 섹터는 한 줄 추가로 늘어나고, 모델이 다르면 `model/` 에 파일 하나를 더한다.
- 실물 모델: 임대료·관리비·운영비(원/평/월) → NOI, 자본적지출·운용보수, 이자만 내는 선순위 대출, 보증금 승계,
  (N+1)년 NOI ÷ 매각 Cap 으로 매각가. Going-in Cap, 무차입·자기자본 IRR, 배수, 평균 배당수익률, 최저 DSCR, 민감도 8개.
- 실물 IM 장 구성은 현업 IM 순서(투자 하이라이트 → 투자 대상 부동산 → 투자 개요 → 운용 전략 → 시장 분석 → 리스크 요인)를 따른다.
  투자 조건 요약(Term Sheet), 층별 임차 현황(Stacking Plan, 층·전용면적·임대료·관리비가 있으면 NOC), 민감도 I(금리 × 임대율)·
  민감도 II(매각 Cap × 임대율), 리스크 요인과 대응 표(공통 분류 문장 + 이 딜의 점검 지표)가 자동으로 붙는다.
- 실물 시장자료: 국토부 상업업무용 매매 실거래를 섹터별 용도(업무·창고·판매 등)로 걸러 평당가 비교.
- 임차인 현황(rent roll)은 공개 API가 없어 `documents.yaml` 의 `tables:` 에 리츠 공시·감정평가서 등에서 옮겨 넣는다(모두 '확인 필요').
- 기타수입·운용보수는 선택 항목: 비우면 계산에서 빼고 검토 메모에 '미반영'으로 적는다.

### 개발 PFV 엔진 (2026-12-17, 사용자 제공 개발 엑셀 3종 반영)

주택개발·데이터센터개발·성수 오피스 개발 엑셀은 같은 뼈대(A&R → 총투자비 → 현금흐름 → 재원조달 → 배당 → 민감도)를 쓰고
수익 부분만 다르다. 그래서 `model/pfv_dev.py` 엔진 하나에 수익 방식(주택 분양 / MW당 매각 / NOI÷Cap 매각)만 바꿔 끼운다.

- 일정: 0월 = 토지 취득·PFV 설립, 착공·인허가 완료·공사기간·준공 후 청산 개월 수를 입력. 시작월(start_date)을 넣으면 보유세 납부월을 계산.
- 총투자비 6분류(엑셀 순서): 토지비 등 / 공사비(표준공정률 S-curve, 10~52개월 표를 엑셀에서 그대로 옮김) / 용역비 및 부대비용 /
  제세공과금 / 판매비 및 관리비 / 금융비용. 항목별 월별 집행은 엑셀 `TIC_M` 시트.
- 주택 수익: 85㎡ 이하·초과 세대, 근생. 분양률을 분양기간에 균등 배분하고 계약금·중도금(회차)·잔금을 엑셀 '분양매출' 산식대로 수금.
  85㎡ 초과·근생은 건물분 VAT(분양가 × 10% × 건물 비율, 건물 비율은 건물신축가격기준액 대 공시지가)를 뺀다.
  시공사 분양불(공사비 중 분양대금으로 먼저 지급하는 몫), 분양보증 수수료, 중도금 이자후불(평균잔액 × 금리), 학교용지부담금(300세대 이상, 오피스텔은 전용 40㎡ 초과 120㎡ 이하만).
- 데이터센터 수익: 수전용량(MW) × MW당 매각가, 청산월 일시 유입.
- 오피스 수익: 준공 후 임대(렌트프리 반영) NOI, 청산 시 향후 12개월 NOI ÷ 매각 Cap. 준공 다음 달 선순위 대출(준공가치 × LTV)로 본PF 차환.
- 자금: 토지 취득 시 자기자본 + 브릿지 선순위(입력) + 브릿지 후순위(착공 전 부족분 자동 산정, 이자·수수료 선취) →
  착공 시 본PF Tr.A 일시 인출로 브릿지 상환 → 이후 부족분은 Tr.B → 청산 시 대출 상환 → 법인세 미공제분 → 원금 → 이익 배분.
  그래도 모자라면 '추가 출자'로 기록하고 검산표에 REVIEW 로 띄운다(숫자를 맞추려고 지어내지 않음).
- 출자자 최대 3명(출자액·이익배분 비율), 출자자별 Multiple·IRR. 프로젝트 IRR 은 금융비 제외 사업 현금흐름(FCFF) 기준.
- 민감도: 1차원 시나리오 표 + 엑셀 '민감도분석'처럼 2차원 격자(주택: 분양가 × 분양률).
- 검산: 총투자비 = 항목 합, 공사비 기성 합 = 공사비, 자금 원천 = 사용, 청산 후 대출 0, 분양불 완납, 사업이익 = 배분 이익.

엑셀과의 대조(LibreOffice 재계산): 엑셀의 분양매출 산식(분양률·누적분양률·계약금·중도금·잔금 행), 법인세 산식(배당 시트),
법무사·법인설립등기·감정평가 보수표 구간식을 그대로 옮긴 통합문서를 다시 계산해 엔진 값과 비교 — 차이 0(부동소수 오차 수준).

엑셀 기준값이라 확인이 필요한 상수(`model/krtax.py`, 모두 '확인 필요'): 취득세율, 법인세 구간(10/20/22/25%)과 지방소득세 10%,
재산세 공정시장가액비율 70%·세율, 종부세 공제 80억·토지분 공정시장가액비율 100%·세율, 건물 보존등기 3.16%(과밀 중과 5.08%),
분양보증 요율(대지 0.133%·건축 0.189%, 실제는 등급별), 학교용지부담금 0.4%(300세대 이상), 인입공사분담금 5만원/평, 건물신축가격기준액 2,419,990원/㎡,
법무사·감정평가 보수표(엑셀에 적힌 기준 연도). 세법·고시가 바뀌면 이 파일만 고치면 된다.

아직 반영하지 않은 것(입력으로 대신하거나 다음 단계): 영향평가 5종의 엔지니어링 노임단가 계산(합계 금액 입력),
중도금 회차별 개월 수(균등 간격으로 둠), 근생 중도금 별도 비율(공동주택과 같은 비율·1회), 보유세 세부담상한(150%),
매입 VAT 환급 시점, 오피스 우선주 우선배당 순서(워터폴), 오피스 층별 면적표·교통유발부담금·간주임대료 부가세(운영비 평당 단가에 포함해 입력).

## 사업 파일 (부지마다 하나)

`imagent/project.py`. 규모검토, 사업수지, IM 이 함께 쓰는 기록이다. 새 부지는 코드를 고치지 않고 사업 파일만 새로 만든다.

1. `project_open(address, uses)` — 예: `uses="오피스텔+상업시설"` 또는 `[{asset: office, main: true, share_pct: 60}, {asset: officetel, share_pct: 40}, {asset: retail, floors: 2}]`
2. `project_research(id)` — 부지, 조례, 토지 시세 조사. 확인한 값은 `project_update` 로 넣는다(조사값보다 우선)
3. `project_scale(id)` — 배치안을 만들고 안마다 사업수지 계산. `/massing` 화면에서 불러와 고치고 저장할 수도 있다
4. `project_choose(id, scheme_id)` — 고른 안의 면적이 사업수지로 넘어간다
5. `project_business(id, xlsx_b64)` — (선택) 쓰던 사업수지 엑셀과 차이를 보고 `project_scale(fit_business=True)` 로 2차안
6. `project_make_im(id)` — IM PPT·엑셀

새 자산유형은 `imagent/estimate/asset_rules.yaml` 에 한 항목을 더한다. 실제 사업 파일은 비공개 저장소(Blob 또는 `IMAGENT_PROJECT_DIR`)에만 둔다.

## 규모검토 (개발 섹터)

`imagent/estimate/scale_review.py`. 개발 IM 에 자동으로 들어가고, MCP 도구 `scale_review` 로 따로 볼 수 있다.

```json
{"address": "지번 주소", "sector": "dev_office", "assumptions": {"far_pct": 400, "height_limit_m": 50, "floor_height_m": 4.0}}
```

- 건폐율은 입력 → 고시 → 서울 조례·시행령 상한, 최고높이는 입력 → 고시 순서. 층고·주차 1대당 면적은 분석 기본값(`benchmarks.yaml` 의 `scale_review`).
- 필지 윤곽을 받지 못하면 정사각형 대지로 계산한 참고값이며 사업수지에 넣지 않는다.
- 채광방향 높이제한·동간거리·가로구역별 높이·지구단위계획 지침은 계산하지 않는다. 건축사 검토 전 개략 규모다.

### 3차원 규모검토 화면 `/massing`

`imagent/web/massing.html`(화면), `massing_engine.js`(배치 엔진, 외부 라이브러리 없음). 서버 주소 뒤에 `/massing` 을 붙여 연다.

- 대지는 주소(접속 토큰 필요, 필지 1개), 꼭짓점 좌표, 대지 경계 DXF 로 넣는다. 신축·상업 복합·기존 건물 증축을 고르고 '배치 계산'을 누른다.
- 배치안을 만들어 건폐율·용적률·높이·이격·정북 일조·공동주택 채광·동간거리에 맞는 것만 남기고 상위 18개를 비교한다. 저층부가 있으면 대지 크기·모양·도로에 맞춰 7가지 유형(넓은 저층부, 가운데 정원, 길로 열린 마당, 가운데 보행길, 앞마당 광장, 작은 저층부, 길가 저층동과 타워)을 따로 계산하고, 안 맞는 유형은 까닭을 적는다. 위의 필지 규모검토와 달리 채광방향 높이제한과 동간거리도 계산한다.
- '지을 수 있는 덩어리'를 켜면 높이·일조·채광 한도를 3D 로 겹쳐 보고, '동 옮기기'로 동을 끌거나 돌려 바로 다시 계산한다.
- 위쪽 네 단계(부지·매트릭스 → 1차안 → 사업수지 → 2차안·대조)를 따라간다. 판정·엑셀 읽기·대조는 `massing_flow.js`, 검토 항목은 `site_matrix.json`. 완화 제도는 1차안에 넣지 않고 따로 견준다.
- 주소를 넣고 '주자산' 탭과 '복합자산' 탭에서 자산과 층수를 고른 뒤 '조사하고 규모검토 시작'을 누른다. 아티팩트로 연 화면에서는 `lookup_site` 와 Claude 웹 검색으로 조례·지구단위계획·완화 제도를 찾아 넣는다(`massing_site.js`). 찾은 값은 '원문 확인 전'이고, 해당이 확실한 한도만 1차안에 쓴다.
- 서울 밖 주소는 '빠진 기준 조사 진행'을 눌러 시·군 조례의 건폐율·용적률을 읽어 온다. 손으로 확인: `python -m imagent.collect.region_rules "경기도 ○○시 …"`.
- 3D, 배치도, 층별 평면, 단면도, 면적표, 사업수지 입력값을 보여 주고 DXF(라이노·오토캐드)와 SVG 로 내보낸다.
- '자산별 비교'·'용적률별 비교'로 시나리오를 한 번에 만들거나 안을 하나씩 담아, 규모·법규·사업성 지표를 표와 그래프로 견준다. 사업성은 화면의 간이 계산(`Massing.feas`)이며, 서버 화면에서는 '사업수지 모델로 계산'이 `/massing/feasibility`(토큰 필요)로 실제 모델을 돌린다.
- 피난: 보행거리를 그린 문과 복도를 따라 재고, 직통계단 두 곳의 간격, 부속실, 비상용 승강기, 저층부 계단을 평면에 넣는다. 미달인 안은 뒤로 보낸다. 방화구획과 피난안전구역은 필요 여부만 적는다.
- 입면도와 A3 도면집(HTML)을 내보낸다. 단가·공사비 기본값의 출처는 `benchmarks.yaml` 과 같고, 통계가 없는 단가는 빈칸이다.
- 주소 조회·지역 기준·사업수지 계산·사업 파일 요청은 횟수·동시 실행을 제한한다(`imagent/guard.py`, 서버 인스턴스마다 따로 셈). 넘으면 429 와 다시 시도할 때를 알린다.
- 평면은 규모 확인용 어림 구획이다. 지구단위계획 지침, 가로구역별 높이, 구조 안전은 보지 않는다.

## 빈칸 추정 (확인 필요)

가정 파일에서 빈 값은 공개자료·법령·사용자 공사비 템플릿으로 채웁니다. 사용자가 넣은 값이 항상 우선합니다.
채운 값은 `estimates.*` 로 저장되고, 출처와 "추정 — 확인 필요" 표시가 붙어 IM의 "추정 가정값(확인 필요)" 장과 엑셀에 나옵니다.
출처가 없는 값(대지면적, 토지비, 지하 비율, 평형 구성 등)은 채우지 않고 "추정하지 않은 빈칸" 장에 사유를 적습니다.
끄려면 `--no-estimate`.

- 기준값: `imagent/estimate/benchmarks.yaml` (출처 순위 1=리서치사, 2=공공통계·법령, 3=기사, 4=사용자 템플릿)
- 시장조사 원칙(사용자 지정): 리서치 회사의 안내문·리포트를 최우선으로 씁니다.

## 공사비 (사용자 템플릿)

`imagent/data/cost/template_2026-12.yaml` 은 사용자가 준 공사비 모델링 파일에서 뽑은 DB·요율·단가·지수입니다.
- 업무·데이터센터: 세부공종 원가계산(`costcalc.detailed`, 템플릿 원가계산서와 같은 순서)
- 주택: 개산(`costcalc.rough`, 건물신축단가표 × 건설공사비지수)
- 공기: 국토부 적정 공사기간 산정식(층수를 넣으면 사용)
템플릿 예시(29,000㎡ 대형청사)를 원 단위까지 재현하는지 테스트로 확인합니다.
사용자가 공사비를 넣으면 템플릿 산정값과 대조해 검토 메모에 남깁니다.

## 임대차 데이터 (리서치사 임대안내문)

- 내장 데이터: `data/leasing/office_leasing_2026-12.csv` (2026년 12월 안내문 7종, 218개 빌딩, 연락처는 제거). 권역 표본이 5건 미만이면 직전 월 `office_leasing_2026-11.csv`(237개 빌딩)를 쓴다.
- 보증금을 표에 적지 않고 '보증금: 임대료 X N개월'로만 적은 안내문(JLL 형식)은 그 규칙으로만 보증금을 계산한다. 규칙이 없는 쪽은 버린다.
- 권역 통계 보기: `python -m imagent leasing --stats`
- 내려받은 PDF 폴더 가져오기: `python -m imagent leasing --import <폴더>`
- 웹 수집(본인 PC에서 실행): `python -m imagent leasing --crawl <저장폴더>`
  수집 대상은 `data/leasing/sources.yaml` (젠스타메이트, 세빌스, CBRE, 알스퀘어). robots.txt를 지키고 3초 간격으로 받으며, 로그인·구독이 필요한 자료는 받지 않습니다.
  리포트 문장 중 권역·공실률 같은 숫자 문장은 `market_notes` 로 뽑아 사람이 확인하도록만 두고 자동으로 쓰지 않습니다.

### 섹터 확장 (2026-12-17)
- `op_hotel` 실물 호텔(위탁운영형): 객실 수 × ADR × 365 × 점유율 → 부대매출 비율 → GOP 마진 − 운영사 기본보수 − 고정비 = NOI, FF&E 적립. 인센티브 보수·임차형 호텔은 아직 없음
- `op_datacenter` 실물 데이터센터(임대형): IT 용량(MW) × kW당 월 임대료 × 임대율, 전력비는 임차인 부담으로 보고 뺌
- `dev_logistics` 물류센터 개발: 오피스 개발과 같은 월별 PFV 엔진, 공사비 추정은 템플릿 단가표 '창고'(저온 설비는 별도공사)
- `op_office` 는 임대료·관리비·임대율이 비면 리서치사 임대안내문 권역 중앙값(원/평/월)과 JLL 공실률로 채움(확인 필요)

### 매각 Cap rate 기준값 (리서치사, 확인 필요)
매각 Cap을 비워 두면 섹터·지역에 맞는 리서치사 값으로 채웁니다. 값을 넣으면 넣은 값이 우선이고, 리서치 기준과 0.25%p 이상 다르면 검토 메모에 남깁니다.

| 섹터 | 지역 | Cap | 출처(기준 시점) |
|---|---|---|---|
| 오피스(실물·개발) | 서울 CBD·GBD·YBD | 4.2% | Newmark 서울 프라임 오피스 (2026년 3분기) |
| 물류(실물·개발) | 수도권 | 5.0% | Savills 2026 물류 전망 (2026년 3월) |
| 호텔 | 서울 | 5.1% | CBRE Korea (2026년 3월) |
| 데이터센터(실물) | 수도권 | 6.0% | CBRE 범위 5.25~6.00%의 운영 자산 상단 (2026년 1분기) |

리테일, 서울 밖 오피스, 비프라임 오피스는 기준값이 없어 빈칸으로 둡니다. 개발 딜에는 준공 후 매각 시점의 변화가 반영되지 않습니다.

## 딜 폴더

| 파일 | 누가 | 내용 |
|---|---|---|
| `assumptions.yaml` | 사람 | 분양가·공사비·PF 조건 등 가정값과 IM 문장(narrative). 비워 두면 빈칸 |
| `documents.yaml` | 사람 | 고시문·감정평가서 등에서 옮긴 값. 출처를 먼저 적고 값마다 source_id |
| `deal.json` | 자동 | 모든 값 + 출처 장부 + 표. PPT와 엑셀은 이 파일에서만 만들어짐 |
| `cache/` | 자동 | API 응답 캐시(키는 저장 안 함). `--offline` 으로 캐시만 사용 |
| `out/IM.pptx` | 자동 | IM 초안(표준 목차 8장 + 부록: 검산·출처·검토 메모) |
| `out/model.xlsx` | 자동 | Summary, Values(대조 기준), Assumptions, Cashflow(월별), TIC_M(개발 총투자비 월별), Tables, Sources, Review |
| `out/check.json`, `out/review.md` | 자동 | 숫자 대조 결과, 빈칸·확인 필요 목록 |

`deals/demo_housing`·`demo_dc`·`demo_office_dev`·`demo_dev_logistics`(개발 PFV), `deals/demo_synthetic`(개발 간이), `deals/demo_op_office`·`demo_op_logistics`·`demo_op_hotel`·`demo_op_dc`(실물) 은 가정값을 모두 채운
**합성(가상) 딜**로, 빈칸 없이 끝까지 나온 모습을 보여 준다. 실제 자산·시장 값이 아니다.

## 코드 구조

```
imagent/
  facts.py          Fact(값·단위·출처·기준일·방법·상태) / Source / Ledger(출처 장부)
  deal.py           딜 데이터 파일(JSON) 읽기·쓰기·경로 접근·원칙 검사
  fmt.py            숫자 서식, {경로} 템플릿 → 빈칸 표시
  slide_types.py    슬라이드 유형 12종(VELORA 52장 기준)과 목차 검사
  importer.py       기존 IM(PPT) → 딜 파일·목차로 가져오기 (1단계 검증용)
  collect/          http(키·캐시·오류), apis(주소·브이월드·건축물대장·실거래·R-ONE),
                    notice(고시문 PDF 추출), orchestrator(주소 하나로 전체 수집)
  sectors.py        트랙(개발·실물)·섹터 등록부: 모델·목차·실거래 필터·문장 자리
  model/            finance(IRR·NPV), inputs(가정 정의), pfv_dev(개발 PFV 월별 엔진), pfv_runner(딜 연결·표·민감도),
                    housing_pfv·datacenter_dev·office_dev(개발 섹터별 입력 정의), scurve(표준공정률), krtax(세율·보수표),
                    residential_sale(분양형 간이 월별 수지·민감도),
                    office_lease(임대형 YoC·직접환원가치), operating_hold(실물 매입·보유·매각)
  render/           pptx_builder(VELORA 스타일 PPT), xlsx(엑셀), check(슬라이드-모델 숫자 대조)
  outlines/         development.yaml(개발 PFV 32장), residential_sale.yaml(분양형 간이 25장), operating.yaml(실물 23장)
  cli.py            python -m imagent ...
tests/              합성 데이터 테스트(원칙, 가짜 API 응답 수집, 고시문 추출, 모델 검산, 손 수정·낡은 슬라이드 탐지)
scripts/            VELORA 왕복 재현, VELORA 임대형 검산
```

## 단계별 상태

1. 틀 고정 — VELORA 52장을 딜 파일로 가져와 다시 만들었을 때 숫자 2,168개 누락 0, 대조 통과.
2. 자료 수집 — 주소·필지·토지특성·토지이용계획·건축물대장·실거래가·위치도·고시문 PDF. 응답 필드명은 공개 명세 기준이며
   실제 키로 처음 돌릴 때 응답 모양이 다르면 `collect/apis.py` 의 필드명만 고치면 된다.
3. 모델링 — 분양형: 월별 현금흐름(토지·공사·설계·제경비·분양경비·PF 이자/수수료, 계약금/중도금/잔금 수금, PF 상환 후 분배),
   프로젝트·자기자본 IRR, 민감도 8개 시나리오, 자금 균형 검산 4종. 임대형: YoC·직접환원가치(VELORA 원본 YoC 5.15%와 일치).
4. 문서 생성 — 표준 목차로 PPT 조립, 엑셀 Values 시트와 슬라이드 숫자 자동 대조.
5. 세운641 시범 — 고시값(구역면적·세대수·용적률 상한·높이·주거비율) 반영. 키와 가정값이 들어가면 나머지 장이 채워진다.
6. 트랙·섹터 확장 — 개발/실물 분리, 실물 오피스·물류·리테일 사용 가능.
7. 개발 엑셀 3종 반영 — 주택·오피스·데이터센터 개발을 월별 PFV 엔진으로. 세운641은 주택 개발 모델로 전환. 테스트 32개 통과.

## 초기 확장 아이디어

아래 목록에는 이후 구현한 항목도 있다. 현재 지원 범위와 남은 작업은 [개발 현황](ROADMAP.md)에서 확인한다.

- 공사비지수 자동 갱신, 사람이 고친 부분 기록(어느 쪽·어느 값을 고쳤는지 → 다음 자동화 대상)
- 실물: 임차인별 만기·재임대(롤오버) 현금흐름, 월 단위 원장, 부동산원 오피스 임대동향(지역별 공실률·임대료) 연결
- 개발: 물류센터 개발(같은 엔진, 임대 후 매각), 오피스 우선주 워터폴, 중도금 회차별 개월 입력
- 실물: 호텔(객실 운영수익)·데이터센터(전력 용량 임대) 전용 모델
- 문장 초안(narrative)을 Claude API로 쓰되, 숫자는 템플릿 경로로만 넣는 방식
- 이후: 회사 IM 양식 테마 적용, 준법 확인 범위에서 사내 자료 연결

## 공공 API 연결 (2026-12-17)

키는 환경변수로만 읽습니다. 로컬은 `.env.example` 을 `.env` 로 복사해 값을 채우고(깃에 안 올라감),
Vercel 은 Project → Settings → Environment Variables 에 같은 이름으로 넣습니다. `python -m imagent keys` 로 설정 상태(값 없이)를 봅니다.

| 환경변수 | 기관 | IM 에 쓰는 곳 |
|---|---|---|
| VWORLD_KEY (+VWORLD_DOMAIN) | 브이월드 | 토지특성·공시지가·토지이용계획·좌표·위치도 |
| DATA_GO_KR_KEY | 공공데이터포털 | 건축물대장, 실거래가 |
| KAKAO_REST_KEY | 카카오 | 주소→법정동코드·지번·PNU(JUSO 대신), 좌표, 반경 1.5km 지하철역 |
| SGIS_CONSUMER_KEY / SECRET | 통계지리정보 | 대상지 행정동 인구·가구·주택·사업체·종사자(총조사) |
| BOK_ECOS_KEY | 한국은행 | 기준금리·국고채 3/10년·회사채 AA- 3년·CD 91일(월평균 12개월) |
| DART_KEY | 금융감독원 | assumptions.yaml 의 `parties:`(시공사·시행사 등) 사업보고서 재무 |
| REB_KEY | 한국부동산원 | R-ONE 통계(통계표 ID 지정) |
| KOSIS_KEY, SEOUL_DATA_KEY | 통계청, 서울시 | 범용 조회 함수(`apis_ext.kosis`, `apis_ext.seoul`) |

- 새 장: **교통·배후 수요**(사업·입지), **금리 환경**(시장), **참여사 재무**(투자구조). 값이 있을 때만 들어갑니다(아웃라인 `only_if`).
- ECOS 응답의 항목명이 기대와 다르면 값을 쓰지 않고 검토 메모에 "항목 코드 확인 필요"로 남깁니다.
- 캐시 파일·오류 메시지에서 키 값은 `***` 로 가립니다.

## MCP 서버

```bash
pip install -r requirements.txt
python -m imagent serve --stdio                         # Claude Desktop·Claude Code 로컬 연결
IMAGENT_TOKEN=... python -m imagent serve --port 8000   # HTTP (엔드포인트 /mcp)
```

도구: `make_im`(주소→IM PPT·엑셀·검토 메모), `lookup_site`, `land_value`(토지 매입가 3방식·자산별 가정 추정), `list_sectors`, `assumption_fields`, `office_rents`,
`exit_cap_benchmarks`, `market_rates`, `company_financials`, `api_keys_status`.

Vercel 배포: 저장소를 Vercel 프로젝트에 연결하면 `app.py` 의 `app` 이 실행됩니다(`vercel.json` 최대 300초).
- `IMAGENT_TOKEN` 필수 — 없으면 /mcp 가 503. 클라이언트는 `Authorization: Bearer <토큰>` 헤더로 접속
  (헤더를 못 넣는 클라이언트만 `/mcp?token=`).
- 결과 파일: 기존 **비공개** Blob(기본 7일 링크) 또는 `IMAGENT_STORAGE_BACKEND=drive`의 비공개 Google Drive 직접 다운로드, `IMAGENT_STORAGE_BACKEND=r2`의 비공개 R2(24시간 임시 링크) + Google Drive 원본 백업을 사용합니다. 새 R2 backend의 연결·만료 규칙·백업 검증은 [저장소 문서](docs/storage.md)를 따릅니다. 기존 `/files` 링크 형식은 유지합니다.
- 브이월드 키에 배포 주소를 서비스 URL 로 등록하고 `VWORLD_DOMAIN` 에 같은 값을 넣어야 지도·토지 API 가 응답합니다.

Claude Code 에서 연결 예:
```bash
claude mcp add --transport http im-agent https://<배포주소>/mcp --header "Authorization: Bearer $IMAGENT_TOKEN"
```
