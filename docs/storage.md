# IM 파일: Google Drive 직접 다운로드 또는 R2 임시 저장 + Drive 백업

## 동작과 보존 기간

- 기본 동작은 바뀌지 않는다. 별도 설정 없이 기존 Blob이 연결되어 있으면 Blob을, 로컬 실행이면 로컬 경로를 사용한다.
- `IMAGENT_STORAGE_BACKEND=r2`는 R2 임시 링크 + Google Drive 백업, `IMAGENT_STORAGE_BACKEND=drive`는 Drive에서 직접 내려받기를 사용한다.
- **Drive 단독 방식:** 아래 Google Drive 설정 4개와 backend=`drive`만 등록한다. R2, Blob, 서명 비밀값 없이 생성 결과물의 크기·MD5와 비공개 다운로드 권한을 확인한 뒤 Drive API가 반환한 `webContentLink`를 MCP·웹의 다운로드 버튼에 제공한다. [Google 공식 브라우저 다운로드 안내](https://developers.google.com/workspace/drive/api/guides/manage-downloads#download_blob_file_content_in_a_browser). 다운로드할 때 저장소 소유 계정으로 로그인한다. 공개 공유는 하지 않으며 Drive 원본과 원본 링크는 24시간 삭제 대상이 아니다. 일부 저장/검증 실패 시 다운로드 링크를 반환하지 않고 이미 생성된 Drive 파일은 보존한다.
- 생성된 IM.pptx, model.xlsx, review.md 및 선택한 요약·영문 PPTX(딜 비교 PPTX 포함)를 읽어 같은 바이트를 두 저장소에 저장한다.
- 지정된 비공개 Google Drive 폴더 아래 UTC 날짜·작업 식별자별 비공개 폴더를 만들고 원본 확장자를 유지해 백업한다. 각 파일의 Drive 응답 크기·MD5를 로컬 바이트와 대조한다. 일부 백업이 실패하거나 체크섬 불일치이면 임시 R2 파일 및 다운로드 링크를 만들지 않는다. 이미 완료된 백업은 보존한다.
- 백업 완료 후 비공개 R2의 `im/r2/` 접두사에 저장한다. R2 전송은 MD5를 사용하며 성공을 확인한다. R2가 실패하면 오류가 명시되고 Drive의 모든 검증된 백업은 남는다. 실패한 작업의 링크나 Vercel 내부 파일 경로는 반환하지 않는다.
- 기존과 같은 서명된 `/files` 링크로 다운로드하되 R2 파일은 최대 24시간만 유효하다. 서버는 유효한 서명을 가진 요청에 최대 60초(남은 만료 시간 이내)짜리 S3 GET presigned URL을 302 응답한다. Vercel의 응답 본문 크기 한도 때문에 큰 PPT가 잘리지 않는다. R2 bucket 또는 Drive 폴더를 공개할 필요가 없다.
- R2의 물리 삭제는 bucket lifecycle rule(1일)이 담당한다. Cloudflare 설명에 따르면 만료 시점 후 통상 24시간 이내에 실제 삭제되며, 정확한 24시간 시각에 물리 삭제된다는 보장은 없다. 애플리케이션 링크의 접근은 24시간에 종료한다. Drive에는 이 자동 삭제를 적용하지 않는다.
- 기존 `im/...` 형식 Blob 링크는 여전히 Blob에서 읽는다. 기존 Blob 객체·토큰·스토어를 삭제하지 않는 한 원래 만료 조건을 따른다.

## 연결 작업 (운영 활성화 전)

### R2

1. 관리자가 Cloudflare R2 Standard 전용 bucket을 생성한다(예: im-agent-temp). Public access/r2.dev/custom public domain은 끈다.
2. R2 object API token에 이 bucket만 Object Read & Write 권한을 주고 S3 access key ID와 secret을 발급한다. Cloudflare 전역 계정 토큰이나 관리용 API 토큰은 애플리케이션에 넣지 않는다.
3. R2 → 전용 bucket → Settings → Object lifecycle rules에서 **접두사 `im/`, 객체 생성 후 1일 Expire** (신규 결과물은 `im/r2/` 아래에만 저장) 규칙을 추가하고 읽어 확인한다. 기본 multipart abort 및 기존 다른 경로의 정책은 보존한다. [공식 lifecycle 문서](https://developers.cloudflare.com/r2/buckets/object-lifecycles/).
4. 전용 bucket의 private 상태와 실제 규칙을 확인하기 전 운영 활성화하지 않는다. S3 Object Read & Write 토큰은 관리 정책을 바꾸는 용도로 쓰지 않는다.

### Google Drive

1. 저장할 개인 Google 계정을 지정한다. Google Cloud Console의 프로젝트에 Drive API를 활성화하고 OAuth 클라이언트와 동의 화면/승인된 redirect URI를 설정한다. 실제 업무 자료는 관리 권한·사내 정책을 확인한 계정에만 백업한다.
2. 필요한 권한은 `https://www.googleapis.com/auth/drive.file`이다. 사용자 OAuth 동의에서 offline access를 요청해 refresh token을 안전하게 보관한다. 외부 Testing 상태의 OAuth 토큰은 Drive scope 사용 시 일반적으로 7일 만료되므로 장기 운영에 맞게 앱 게시 상태와 Google 정책을 확인한다. 개인 Drive에서는 서비스 계정을 파일 소유자로 쓰지 않는다.
3. 해당 OAuth 앱으로 비공개 내 드라이브 전용 폴더를 만들거나, Google Picker로 그 폴더에 앱 접근권을 부여한다. 단순히 다른 앱에서 이미 만들어 둔 폴더 ID를 사용하는 것은 drive.file scope에서 404가 날 수 있다. 폴더 ID를 `GOOGLE_DRIVE_FOLDER_ID`에 넣는다. 공유된 폴더·공유 드라이브·휴지통 폴더에는 백업하지 않는다.
4. 사용 계정의 Gmail/Photos/Drive 합산 저장 용량을 확인한다. 장기 백업은 무제한이 아니다. 사용자 동의 철회·토큰 만료·할당량 초과 시 앱은 임시 파일 발행을 중단하고 오류를 표시한다.

### Vercel 환경 변수

Production에서 비밀 변수 값은 Secret으로 넣고 GitHub·PR·채팅·브라우저 JS에 저장하지 않는다. Preview의 검증에는 별도 시험 계정/버킷을 사용하거나 local 모드를 사용한다. 실제 업무 결과를 preview에 무단 복제하지 않는다.

**운영 보안:** 이 변경은 기존 MCP 인증 정책을 바꾸지 않는다. `IMAGENT_ALLOW_NO_TOKEN=1`이면 외부 호출자도 결과를 생성하여 개인 Drive 및 R2 저장·요청 할당량을 소진하거나 불필요한 파일을 쌓을 수 있다. 운영 전 쓰기 요청에 승인된 사용자 인증 또는 별도 검증된 횟수·크기 제한을 적용하고, 조직 자료를 개인 Drive에 무단 저장하지 않도록 한다. Public bucket/Drive 공유를 켜서 문제를 우회하지 않는다. R2로 발행하는 토큰 없는 서버는 별도 `IMAGENT_SIGN_KEY`가 필수다. Drive 직접 다운로드는 Google 권한으로 접근을 검사한다. 관리를 위해 임의의 API 토큰이나 broad Drive scope를 쓰지 않는다.

| 이름 | 설명 |
|---|---|
| IMAGENT_STORAGE_BACKEND | `drive` (Drive 인증 완료 후) 또는 `r2` (두 저장소 준비 완료 후); `blob`, `local`도 지원 |
| R2_ACCOUNT_ID | Cloudflare account ID |
| R2_BUCKET | private Standard bucket 이름 |
| R2_ACCESS_KEY_ID | 해당 bucket Object Read & Write S3 key ID |
| R2_SECRET_ACCESS_KEY | 해당 S3 secret |
| GOOGLE_DRIVE_CLIENT_ID | Google OAuth client ID |
| GOOGLE_DRIVE_CLIENT_SECRET | Google OAuth client secret |
| GOOGLE_DRIVE_REFRESH_TOKEN | 지정 사용자의 offline OAuth refresh token |
| GOOGLE_DRIVE_FOLDER_ID | OAuth 앱이 액세스 가능한 private My Drive 폴더 ID |
| IMAGENT_TOKEN 또는 IMAGENT_SIGN_KEY | 기존 토큰을 유지하거나 별도 강한 서버용 서명 비밀값(서명키 변경 시 링크 무효) |
| IMAGENT_PUBLIC_URL | 기존 운영 주소(필요 시만) |

Drive 단독 활성화 시에는 R2 관련 환경변수 및 서명키가 필요 없다. 기존 Blob 연결값은 삭제하지 않아도 된다. 새 R2 링크는 별도 서명키가 필수이며 Blob에 의존하지 않는다. 기존 Blob 링크 검증에서는 이전 서명키를 유지한다. 토큰 없는 서버에서 기존 Blob 토큰으로 서명해 왔다면 변경 직전 링크 만료 기간까지 연결값을 유지한다.

## 검증

- `python -m pytest -q tests/test_storage_r2.py tests/test_mcp_server.py` (공급자 네트워크 호출 없음, AWS SDK의 로컬 SigV4 검증 포함)
- Drive 단독 모드에서도 별도 시험 폴더에 합성 PPTX/XLSX/MD를 업로드하고 소유 계정 브라우저에서 권한 있는 다운로드와 파일 바이트를 대조한다. 로그아웃 계정은 다운로드할 수 없어야 한다. 실제 OAuth/Drive 검증 전 활성화하지 않는다.
- 운영 키와 활성화 전에 실제 시험용 PPTX/XLSX/MD를 생성하여 Drive 응답 크기·체크섬을 확인하고 signed GET으로 다운로드하여 원본과 대조한다. R2 객체 metadata 및 lifecycle 규칙의 접두사/1일 정책, private 상태를 확인한다. 익명 R2 직접 URL 및 만료/위조 링크는 거부되어야 한다. 운영 파일을 사용하지 않는다.
- 24시간 이후 링크 만료(403)와 R2 삭제 예약·실물 삭제를 확인하고 Drive 백업은 남아 있는지 확인한다. 마이그레이션 직후에 24시간 경과 검증 완료를 선언하지 않는다.
- 신규 backend를 롤백해도 기존 Drive 백업과 R2 파일은 건드리지 않는다. Blob 한도에 걸린 환경에서는 단순 Blob 복귀가 다운로드 정상화를 의미하지 않는다.

참고: [Cloudflare boto3](https://developers.cloudflare.com/r2/examples/aws/boto3/), [R2 presigned URLs](https://developers.cloudflare.com/r2/api/s3/presigned-urls/), [Drive 파일 업로드](https://developers.google.com/workspace/drive/api/guides/manage-uploads), [Drive OAuth scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth).

### 개인 컴퓨터에서 Drive만 초기 연결하는 도구

Google Cloud Console에서 **Desktop app OAuth client** JSON 파일을 내려받고, Drive API와 동의 화면을 설정한 후 사용자 컴퓨터에서 실행한다. 사용자 Gmail 계정은 브라우저 동의 화면에서 직접 확인한다. 서버에 공개 OAuth callback을 만들지 않는다.

```bash
python -m pip install requests
python scripts/bootstrap_drive_backup.py --client-json /private/path/client.json \
  --output /private/path/imagent-drive-secrets.json --account YOUR_GOOGLE_EMAIL
```

이 도구는 localhost 임시 callback + PKCE, `drive.file` 범위, offline access를 사용해 소유자가 허용한 토큰을 받고, 같은 앱으로 My Drive에 새 private 백업 폴더를 만든다. 폴더 ID만 터미널에 출력하고 인증 정보는 지정한 새로운 로컬 파일에 독점 생성한다(Unix 0600; Windows에서는 현재 사용자만 읽을 수 있는 디렉터리를 선택). 소스 저장소 내부 경로와 기존 파일에는 쓰지 않는다. 파일의 4개 값은 Vercel Project Settings → Environment Variables에서 Secret으로 직접 입력한다(자동 등록, 채팅 전송, 화면 공유 없음). 설정 후 로컬 파일을 적절히 폐기한다. 해당 Google 앱의 게시 상태에 따라 Testing 토큰이 7일에 만료될 수 있으므로 그대로 장기 운영하지 않는다.
