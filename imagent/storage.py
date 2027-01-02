"""만든 파일(IM PPT·엑셀·검토 메모)을 내려받을 수 있게 내놓는다.

- IMAGENT_STORAGE_BACKEND=drive: 비공개 Google Drive 원본 저장 및 로그인 계정용 직접 다운로드.
- IMAGENT_STORAGE_BACKEND=r2: 비공개 Google Drive 원본 백업을 검증한 뒤 R2에 임시 저장(24시간 링크).
- 기존 Vercel Blob 연결 및 서명된 링크는 그대로 지원한다. 없으면 로컬 실행 경로를 돌려준다.

서명 키는 IMAGENT_TOKEN 에서 파생한다. 토큰을 바꾸면 예전 링크는 모두 무효가 된다.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from . import storage_r2

CONTENT_TYPES = {".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                 ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                 ".md": "text/markdown; charset=utf-8", ".json": "application/json"}
LINK_DAYS = float(os.environ.get("IMAGENT_LINK_DAYS", "7"))


def blob_enabled() -> bool:
    return bool(os.environ.get("BLOB_READ_WRITE_TOKEN") or os.environ.get("BLOB_STORE_ID"))


def backend() -> str:
    selected = os.environ.get("IMAGENT_STORAGE_BACKEND", "").strip().lower()
    if selected:
        if selected not in {"r2", "drive", "blob", "local"}:
            raise storage_r2.StorageError("IMAGENT_STORAGE_BACKEND 설정 오류")
        return selected
    return "blob" if blob_enabled() else "local"


def r2_enabled() -> bool:
    return (backend() == "r2" and storage_r2.configured(storage_r2.R2_KEYS)
            and storage_r2.configured(storage_r2.DRIVE_KEYS)
            and bool(os.environ.get("IMAGENT_TOKEN") or os.environ.get("IMAGENT_SIGN_KEY")))


def drive_enabled() -> bool:
    return backend() == "drive" and storage_r2.configured(storage_r2.DRIVE_KEYS)


def success_note() -> str:
    mode = backend()
    if mode == "drive":
        return "Google Drive 원본 저장 완료 · 권한 있는 Google 계정으로 로그인해 내려받기 (자동 삭제 없음)"
    if mode == "r2":
        return "Google Drive 원본 백업 완료 · 다운로드 링크는 24시간 후 만료"
    if mode == "blob":
        return f"링크는 {LINK_DAYS:g}일 뒤 만료"
    return "저장소가 없어 서버 로컬 경로로 저장됨"


def base_url() -> str | None:
    u = os.environ.get("IMAGENT_PUBLIC_URL") or os.environ.get("VERCEL_PROJECT_PRODUCTION_URL") \
        or os.environ.get("VERCEL_URL")
    if not u:
        return None
    return u if u.startswith("http") else f"https://{u}"


def _sign_key(pathname: str = "") -> bytes:
    # 토큰 없이 연 서버(IMAGENT_ALLOW_NO_TOKEN=1)도 링크에 서명할 수 있게, 서버에만 있는 다른 비밀값으로 대신한다.
    tok = (os.environ.get("IMAGENT_TOKEN") or os.environ.get("IMAGENT_SIGN_KEY")
           or (os.environ.get("BLOB_READ_WRITE_TOKEN") if not pathname.startswith(storage_r2.R2_PREFIX) else "") or "")
    if not tok:
        raise RuntimeError("IMAGENT_TOKEN·IMAGENT_SIGN_KEY·BLOB_READ_WRITE_TOKEN 이 모두 없어 내려받기 링크에 서명할 수 없습니다")
    return hashlib.sha256(b"imagent-files|" + tok.encode()).digest()


def sign(pathname: str, exp: int) -> str:
    return hmac.new(_sign_key(pathname), f"{pathname}|{exp}".encode(), hashlib.sha256).hexdigest()[:40]


def verify(pathname: str, exp: str, sig: str) -> bool:
    try:
        e = int(exp)
    except (TypeError, ValueError):
        return False
    if e <= time.time() or not pathname.startswith("im/"):
        return False
    try:
        if hmac.compare_digest(sign(pathname, e), sig or ""):
            return True
        # Migration can install a new dedicated signing secret on a tokenless
        # server. Existing Blob links signed with that store token still work.
        legacy = os.environ.get("BLOB_READ_WRITE_TOKEN")
        if not pathname.startswith(storage_r2.R2_PREFIX) and legacy and not os.environ.get("IMAGENT_TOKEN"):
            key = hashlib.sha256(b"imagent-files|" + legacy.encode()).digest()
            expected = hmac.new(key, f"{pathname}|{e}".encode(), hashlib.sha256).hexdigest()[:40]
            return hmac.compare_digest(expected, sig or "")
        return False
    except (RuntimeError, TypeError):
        return False


def _snapshot(paths: list[Path], prefix: str | None):
    if not paths or any(not p.is_file() for p in paths):
        raise storage_r2.StorageError("생성 결과물이 누락되어 저장·다운로드를 중단했습니다")
    if len({p.name for p in paths}) != len(paths):
        raise storage_r2.StorageError("생성 결과물의 파일명이 중복됩니다")
    job = re.sub(r"[^\w.-]", "-", (prefix or "deal-"))[:80] + uuid.uuid4().hex
    payload = {p.name: (p.read_bytes(), CONTENT_TYPES.get(p.suffix, "application/octet-stream")) for p in paths}
    return job, payload


def _drive_publish(paths: list[Path], prefix: str | None) -> dict:
    storage_r2._require(storage_r2.DRIVE_KEYS)
    job, payload = _snapshot(paths, prefix)
    return storage_r2.backup_job(time.strftime("%Y%m%d", time.gmtime()) + "-" + job,
                                 payload, download_links=True)


def _r2_publish(paths: list[Path], prefix: str | None) -> dict:
    # Validate both providers and the signing secret before creating any objects.
    storage_r2._require(storage_r2.R2_KEYS + storage_r2.DRIVE_KEYS)
    _sign_key(storage_r2.R2_PREFIX)
    # Use the very same bytes for both stores even if the local file later changes.
    job, payload = _snapshot(paths, prefix)
    folder = storage_r2.R2_PREFIX + job
    storage_r2.backup_job(time.strftime("%Y%m%d", time.gmtime()) + "-" + job, payload)
    # Sign an exact 24-hour lifetime before uploading the first temporary file;
    # no issued link can outlive a full day from the R2 write.
    exp = int(time.time()) + storage_r2.TTL_SECONDS
    storage_r2.put_job(folder, payload)
    root = base_url() or ""
    return {p.name: f"{root}/files?p={quote(folder + '/' + p.name, safe='')}&e={exp}&s={sign(folder + '/' + p.name, exp)}"
            for p in paths}


def publish(paths: list[Path], prefix: str | None = None) -> dict:
    """Returns {filename: private signed download link or local path}."""
    mode = backend()
    if mode in {"r2", "drive"}:
        if not paths or any(not p for p in paths):
            raise storage_r2.StorageError("생성 결과물이 누락되어 백업·다운로드를 중단했습니다")
        publisher = _drive_publish if mode == "drive" else _r2_publish
        return publisher([Path(p) for p in paths], prefix)
    paths = [Path(p) for p in paths if p and Path(p).exists()]
    if mode == "local":
        return {p.name: str(p) for p in paths}
    if not blob_enabled():
        raise storage_r2.StorageError("Blob 저장소 인증 설정 없음")
    from vercel.blob.sync import put_blob
    folder = f"im/{prefix or ''}{uuid.uuid4().hex[:12]}"
    exp = int(time.time() + LINK_DAYS * 86400)
    root = base_url() or ""
    out = {}
    for p in paths:
        r = put_blob(f"{folder}/{p.name}", p.read_bytes(), access="private",
                     content_type=CONTENT_TYPES.get(p.suffix), add_random_suffix=True)
        out[p.name] = f"{root}/files?p={quote(r.pathname, safe='')}&e={exp}&s={sign(r.pathname, exp)}"
    return out


def publish_safe(paths: list[Path], prefix: str | None = None) -> tuple[dict, str | None]:
    """Keep model results on storage failure; never advertise an unavailable download."""
    try:
        return publish(paths, prefix), None
    except Exception as e:  # noqa: BLE001
        # R2 is intentionally fail-closed. No unbacked temporary copies or unusable
        # absolute paths get returned, and no provider response can expose secrets.
        if os.environ.get("IMAGENT_STORAGE_BACKEND", "").strip().lower() in {"r2", "drive"}:
            detail = str(e) if isinstance(e, storage_r2.StorageError) else "백업·저장 완료 여부를 확인할 수 없음"
            return {}, "파일 저장 실패 — " + detail
        if os.environ.get("VERCEL") or os.environ.get("VERCEL_URL"):
            return {}, "파일 저장 실패 — Blob 저장소 권한·용량 확인 필요"
        return {Path(x).name: str(x) for x in paths if x and Path(x).exists()}, "파일 저장 실패 — 서버 로컬 경로만 남음"


def cleanup_blob(older_than_days: float | None = None, now: float | None = None) -> dict:
    """만료된 Blob 파일 지우기. 링크(LINK_DAYS) 가 끝난 im/ 파일만 지운다(R2 경로 im/r2/ 는 건드리지 않음).

    Blob 요금 기준: 목록 조회는 한 쪽(최대 1,000건)마다 고급 작업 1회, 삭제는 무료(속도 제한에만 셈).
    """
    from datetime import datetime, timezone
    from vercel.blob.sync import delete_blob, query_blobs
    days = LINK_DAYS if older_than_days is None else older_than_days
    cutoff = (time.time() if now is None else now) - days * 86400 - 3600   # 링크 만료 뒤 1시간 여유
    old, kept = [], 0
    for b in query_blobs(prefix="im/", page_size=1000):
        if b.pathname.startswith(storage_r2.R2_PREFIX):
            continue
        up = b.uploaded_at
        ts = (up if up.tzinfo else up.replace(tzinfo=timezone.utc)).timestamp() if isinstance(up, datetime) else float(up)
        if ts < cutoff:
            old.append(b.pathname)
        else:
            kept += 1
    for i in range(0, len(old), 100):
        delete_blob(old[i:i + 100])
    return {"deleted": len(old), "kept": kept, "older_than_days": days}


def is_r2_path(pathname: str) -> bool:
    return pathname.startswith(storage_r2.R2_PREFIX)


def r2_download_url(pathname: str, exp: str) -> str:
    # The HTTP route has already checked the application HMAC and expiration.
    return storage_r2.download_url(pathname, int(int(exp) - time.time()))


async def fetch(pathname: str) -> tuple[bytes, str]:
    import inspect
    from vercel.blob import get_blob
    res = get_blob(pathname, access="private")
    if inspect.isawaitable(res):
        res = await res
    return res.body, CONTENT_TYPES.get(Path(pathname).suffix, "application/octet-stream")


def put_json(name: str, data: dict, folder: Path) -> None:
    """서버가 다시 쓸 작은 자료(지역 기준 등). Blob 이 있으면 비공개로, 없으면 로컬 폴더에. 내려받기 링크(im/)로는 열리지 않는다."""
    body = json.dumps(data, ensure_ascii=False).encode()
    if blob_enabled():
        from vercel.blob.sync import put_blob
        put_blob(name, body, access="private", content_type="application/json", allow_overwrite=True, cache_control_max_age=60)
        return
    p = Path(folder) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)


def get_json(name: str, folder: Path) -> dict | None:
    if blob_enabled():
        from vercel.blob import BlobNotFoundError
        from vercel.blob.sync import get_blob
        try:
            return json.loads(get_blob(name, access="private").body)
        except BlobNotFoundError:
            return None
    p = Path(folder) / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


# ------------------------------------------------------------------ 사업 파일: 고칠 때마다 새 판을 남긴다
def _versions(folder_name: str, folder: Path) -> list[str]:
    if blob_enabled():
        from vercel.blob.sync import query_blobs
        return sorted(b.pathname for b in query_blobs(prefix=folder_name + "/") if b.pathname.endswith(".json"))
    return sorted(str(p.relative_to(folder).as_posix()) for p in (Path(folder) / folder_name).glob("*.json"))


def put_version(folder_name: str, rev: int, data: dict, folder: Path) -> None:
    """folder_name 아래에 rev 번째 판을 새 파일로 둔다. 같은 판이 이미 있으면 VersionConflict(다른 곳에서 먼저 고친 것)."""
    name, body = f"{folder_name}/{rev:06d}.json", json.dumps(data, ensure_ascii=False).encode()
    if blob_enabled():
        from vercel.blob.sync import put_blob
        if name in _versions(folder_name, folder):
            raise VersionConflict(folder_name)
        put_blob(name, body, access="private", content_type="application/json")      # 덮어쓰기를 허용하지 않아 동시에 저장하면 하나만 남는다
        return
    p = Path(folder) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        with p.open("xb") as f:
            f.write(body)
    except FileExistsError as e:
        raise VersionConflict(folder_name) from e


def get_latest(folder_name: str, folder: Path) -> dict | None:
    v = _versions(folder_name, folder)
    return get_json(v[-1], folder) if v else None


def list_folders(root: str, folder: Path) -> list[str]:
    """root 바로 아래 폴더 이름들."""
    if blob_enabled():
        from vercel.blob.sync import query_blobs
        names = (b.pathname for b in query_blobs(prefix=root + "/"))
    else:
        names = (str(p.relative_to(folder).as_posix()) for p in (Path(folder) / root).glob("*/*.json"))
    return sorted({n.split("/")[1] for n in names if n.count("/") >= 2})


class VersionConflict(RuntimeError):
    def __str__(self):
        return "다른 곳에서 먼저 고친 사업 파일입니다. 다시 불러온 뒤 고쳐 주세요"
