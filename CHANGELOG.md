# 변경 이력

공동 작업자가 입력값, 결과물, 사용 방법의 변화를 확인하는 기록이다. 변경을 반영할 때는 맨 위에 날짜(한국 시간), 사용자에게 미치는 영향, 관련 PR 또는 커밋을 적는다. 아직 병합하지 않은 작업은 해당 PR에서 추적한다.

## 2026-12-22

- [PR #1](https://github.com/xeonica/im-agent/pull/1)에서 개발 지침, 새 채팅 시작 문구, 인수인계 방식과 개발 후보 목록을 정리했다. GitHub Actions에서 전체 테스트와 LibreOffice를 이용한 엑셀 수식 재계산을 실행하도록 구성했다. IM 계산식과 MCP 도구 입력은 그대로 유지했다.

## 2026-12-19

- 실물 자산의 원리금 분할상환, 보유기간별 수익률, 손익분기 매각 Cap·공실률, 목표 IRR 기준 최대 매입가, 임대차 만기 지표를 모델과 수식 엑셀에 반영했다. [e4c4ee0](https://github.com/xeonica/im-agent/commit/e4c4ee0bb6d7d720bb165b8b2121833279442fe9)
- 주택개발 PFV 엑셀에서 가정값을 계산·월별 현금흐름·결과 시트에 수식으로 연결했다. [afca32c](https://github.com/xeonica/im-agent/commit/afca32c03bcc7ea0ed92fe200297a3f420813846)
- `make_im`의 추정값 표시를 수정하고 DART 동명 회사의 재무자료를 순차적으로 확인하도록 했다. [f990e56](https://github.com/xeonica/im-agent/commit/f990e5660d7e8a9388015430d8e89d86fda7d518)
- 다운로드 링크에 사용할 수 있는 서명 키의 대체 경로를 추가했다. [785322a](https://github.com/xeonica/im-agent/commit/785322afc29f1f9535d637f6333c8df5d6522dcb)
- 표지, 섹션 탭, 표와 글꼴 등 IM 출력 양식을 변경했다. [c4de8c3](https://github.com/xeonica/im-agent/commit/c4de8c3e9e54a971d25642315f98bd3b4617c907)

## 2026-12-18

- 주소와 공개자료를 기반으로 투자설명서, 사업수지 엑셀, 검토 메모를 생성하는 파이프라인과 MCP 서버를 등록했다. [c88b4e4](https://github.com/xeonica/im-agent/commit/c88b4e48043433979441c3509bc4cce08667f55d)
