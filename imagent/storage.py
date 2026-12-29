"""만든 파일(IM PPT·엑셀·검토 메모)을 내려받을 수 있게 내놓는다.

- Vercel Blob 이 연결돼 있으면(BLOB_READ_WRITE_TOKEN 또는 Vercel 이 넣어 주는 저장소 자격) 비공개(private)로 올리고,
  이 서버의 /files 주소에 서명(만료 시각 포함)을 붙인 내려받기 링크를 돌려준다. 저장소 자체는 공개되지 않는다.
- 없으면 로컬 경로를 그대로 돌려준다(로컬 실행용).

서명 키는 IMAGENT_TOKEN 에서 파생한다. 토큰을 바꾸면 예전 링크는 모두 무효가 된다.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid
from pathlib import Path
from urllib.parse import quote

CONTENT_TYPES = {".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                 ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                 ".md": "text/markdown; charset=utf-8", ".json": "application/json"}
LINK_DAYS = float(os.environ.get("IMAGENT_LINK_DAYS", "7"))


def blob_enabled() -> bool:
    return bool(os.environ.get("BLOB_READ_WRITE_TOKEN") or os.environ.get("BLOB_STORE_ID"))


def base_url() -> str | None:
    u = os.environ.get("IMAGENT_PUBLIC_URL") or os.environ.get("VERCEL_PROJECT_PRODUCTION_URL") \
        or os.environ.get("VERCEL_URL")
    if not u:
        return None
    return u if u.startswith("http") else f"https://{u}"


def _sign_key() -> bytes:
    # 토큰 없이 연 서버(IMAGENT_ALLOW_NO_TOKEN=1)도 링크에 서명할 수 있게, 서버에만 있는 다른 비밀값으로 대신한다.
    tok = (os.environ.get("IMAGENT_TOKEN") or os.environ.get("IMAGENT_SIGN_KEY")
           or os.environ.get("BLOB_READ_WRITE_TOKEN") or "")
    if not tok:
        raise RuntimeError("IMAGENT_TOKEN·IMAGENT_SIGN_KEY·BLOB_READ_WRITE_TOKEN 이 모두 없어 내려받기 링크에 서명할 수 없습니다")
    return hashlib.sha256(b"imagent-files|" + tok.encode()).digest()


def sign(pathname: str, exp: int) -> str:
    return hmac.new(_sign_key(), f"{pathname}|{exp}".encode(), hashlib.sha256).hexdigest()[:40]


def verify(pathname: str, exp: str, sig: str) -> bool:
    try:
        e = int(exp)
    except (TypeError, ValueError):
        return False
    if e < time.time() or not pathname.startswith("im/"):
        return False
    try:
        return hmac.compare_digest(sign(pathname, e), sig or "")
    except RuntimeError:
        return False


def publish(paths: list[Path], prefix: str | None = None) -> dict:
    """{파일 이름: 링크 또는 로컬 경로}. Blob 이 없으면 로컬 경로."""
    paths = [Path(p) for p in paths if p and Path(p).exists()]
    if not blob_enabled():
        return {p.name: str(p) for p in paths}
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
    """publish 와 같되 저장소 오류(권한 403 등)로 결과 전체가 사라지지 않게 로컬 경로와 오류 문구를 돌려준다."""
    try:
        return publish(paths, prefix), None
    except Exception as e:      # noqa: BLE001 — 저장 실패여도 계산·검사 결과는 돌려준다
        msg = f"파일 저장 실패({type(e).__name__}: {str(e)[:120]}) — 서버 로컬 경로만 남음, Blob 저장소 권한·용량 확인 필요"
        return {Path(x).name: str(x) for x in paths if x and Path(x).exists()}, msg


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
