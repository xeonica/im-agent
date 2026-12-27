# 기준 레이아웃 19종 (기본 IM 디자인)

파일: `imagent/layouts/base19.pptx` — IM 기본 출력이 이 파일의 장을 복제해 만들어집니다.

## 엔진이 쓰는 방식
- 먼저 기존 엔진이 IM 을 만들고(숫자·출처 기록 확정), 장마다 내용(제목·핵심 문장·표·차트·그림·글·각주)을 읽어 맞는 레이아웃 장에 옮깁니다. 글과 표 칸 문자열은 그대로 옮겨서 숫자 대조가 그대로 돕니다.
- 장 종류별: 표지 01, 면책 02, 목차 03, 연락처 04, 핵심 포인트 05, 사진·지도 08, 차트 14, 표 두 개(또는 표+글) 18, 표 하나 17(긴 글 표는 19), 글만 05.
- 도형을 직접 그린 장(구조도·카드·지표 상자 등)은 새 머리(탭·제목·핵심 문장·각주·바닥)를 가진 17번 장 위에 기존 본문을 크기만 맞춰 옮깁니다(본문 옮김).
- 레이아웃에 자리가 없는 값은 각주로 옮기고 검토 메모에 적습니다. 결과의 글자 넘침·도형 겹침·회사명·원본 정보 검사도 검토 메모 `## 디자인` 에 나옵니다.
- 파일을 못 읽거나 변환이 숫자 대조를 나쁘게 만들면 예전 디자인으로 만들고 이유를 검토 메모에 적습니다.
- 예전 디자인이 필요하면 `make_im(design="classic")` 또는 `--design classic`.

## 파일 바꾸기 (설정 한 곳)
- 저장소의 `imagent/layouts/base19.pptx` 를 고친 파일로 바꾸면 다음 배포부터 적용됩니다.
- 다른 위치의 파일을 쓰려면 환경변수 `IMAGENT_LAYOUT_PPTX` 에 경로를 넣습니다(`imagent/render/layout_deck.py` 의 `LAYOUT_FILE`).

## 이 파일의 원칙
- 장 하나 = 레이아웃 하나. 장 이름에 `01 표지` 처럼 번호와 이름이 있습니다. 엔진은 앞 두 자리 번호로 장을 찾습니다.
- 머리글(STRICTLY PRIVATE & CONFIDENTIAL)·바닥글(`[프로젝트명] 투자제안서`)·쪽 번호는 슬라이드 레이아웃에 있습니다. [보기 > 슬라이드 마스터]에서 한 번만 고치세요.
- 색은 거의 전부(5,246곳) 테마 색을 따라갑니다. [디자인 > 적용 > 색]에서 테마 색만 바꾸면 장 전체 색이 바뀝니다.
- 표·차트는 그대로 편집할 수 있고, 차트 데이터는 장마다 따로입니다.
- 회사명·로고·사진은 없습니다. 사진·지도 자리는 회색 상자(`[이미지]`)입니다.
- 회사명은 `[회사명]` 자리표시로만 남겼습니다(입력할 때만 나오는 선택값).

## 고칠 때 지킬 것 (엔진이 코드 수정 없이 읽도록)
1. 도형 이름은 그대로 두기. 같은 이름이 여럿이면 넣은 순서대로 1, 2, 3번째. `subhead#2` 처럼 이름을 바꾸면 그 도형이 우선.
2. `[ ]` 자리표시 글은 남기기. 앞뒤 글자(`※ `, `(단위 : [ ])`)는 남고 대괄호만 값으로 바뀝니다.
3. 표·차트를 그림으로 바꾸지 않기. 표 행·열 수는 데이터에 맞게 늘고 줄며 표 폭은 그대로입니다.
4. 장 이름 앞 번호(01~19)는 그대로 두기.

## 19종과 값 자리
| 번호 | 레이아웃 | 맡는 장 수 | 대표 장 | 표 | 차트 | 글 자리(도형 이름) |
|---|---|---|---|---|---|---|
| 01 | 표지 | 1 | 표지 | - | - | coverTitle, coverSub, coverDesc, coverTeam, coverDate, coverImgNote |
| 02 | 면책 조항 | 1 | 면책 조항 | - | - | disTxt×3 |
| 03 | 목차 | 1 | 목차 | - | - | tocTitle×8, tocItem×32 |
| 04 | 연락처 | 1 | 연락처 | - | - | ctSub, ctName×4, ctOrg×4, ctMail×4, ctDate |
| 05 | 핵심 포인트 | 2 | 투자 포인트, 딜 고유 리스크 | - | - | title, hlHead×3, hlBody×3 |
| 06 | 투자 개요 | 5 | 투자 개요, 투자 조건 요약(Term Sheet), 수익률 요약과 자금 구조, 판정 지표와 주의 항목 | table×2 | - | title, lead, subhead×2, box×3, cardBody×3, text, note |
| 07 | 현황+해설 | 9 | 자산 개요, 교통·배후 수요, 정비계획 고시 주요 내용, 건축 규모(모델 산정) | table | - | title, lead, box×8, subhead×3, text×2, note |
| 08 | 지도 | 3 | 위치도, 주변 개발 계획, 비교 사례 위치도 | - | - | title, lead, mapWide, locHead, locSub×3, locBody×3, lgT×4, note |
| 09 | 사진 비교 | 1 | 사례 사진 비교 | table×3 | - | title, lead, box×7, cmpPhoto×5, subhead×2, note |
| 10 | 층별 단면 | 2 | 층별 개발규모(개략), 층별 임차 현황(Stacking Plan) | table | - | title, lead, massTitle, segLbl×6, towerHead×2, baseLbl×2, massNote, note |
| 11 | 일정 | 1 | 사업 추진 일정 | table | - | title, lead, tlYr×5, tlPh×5, tlItems×5, tlChk×5, subhead, note |
| 12 | 투자구조도 | 1 | 투자구조 | table | - | title, lead, box×10, note |
| 13 | 자금 조달 | 3 | 자금 조달, 대출 트랜치 구조, 대출 구조·약정 | table | - | title, lead, subhead×2, barHead×2, sBarT×7, total, totalSub, box×5, outerT×2, innerNote, note |
| 14 | 차트+표 좌우 | 16 | 총사업비, 사업수지 요약, 토지비 역산(최대 토지비), 토지 취득세 시나리오 | table | chart | title, lead, subhead×2, unit, text, note |
| 15 | 연도별 흐름 | 14 | 연도별 현금흐름, 연도별 운용 현금흐름, 보유기간별 수익률(A&R), 보유기간별 매각 비교 | table×2 | combo | title, lead, subhead×2, unit, legT×5, rampText×3, exitText, note |
| 16 | 민감도·시나리오 | 3 | 민감도 분석, 민감도 II — 매각 Cap × 임대율, 복합 시나리오 분석 | sensMx | combo | title, lead, subhead, lgT×2, unit, note |
| 17 | 전폭 표 | 22 | 매매 사례, 고시문에서 읽은 계획 지표 후보, 총투자비 세부 ①, 총투자비 세부 ② | opsTable | - | title, lead, note |
| 18 | 표 두 개 | 11 | 토지·건축물 현황, 고시 획지·세대 구성·공공기여, 수익 구조, 용도별 수지 · 사업 방식 비교 | table×2 | - | title, lead, subhead×2, text, note |
| 19 | 글 위주 표 | 8 | 리스크 요인과 대응, 실사 체크리스트, IC 예상 질문과 답변 초안, 주요 숫자 출처·기준일 | gateTable | - | title, lead, note |

## 테마로 못 옮긴 색
- F2CE73(연노랑, 8곳: 표지 coverKicker, 연락처 ctKicker·ctMail, 현황+해설의 box 2곳), 4A3B6B·79AFC0 은 지도 장 범례 표시(lg) 1곳씩.
