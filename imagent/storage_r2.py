"""Private R2 delivery and private Google Drive backup for generated IM files.

All originals are backed up and checked before a 24-hour delivery link is issued.
Physical expiry is enforced by the dedicated R2 bucket lifecycle (see docs/storage.md).
Never return provider errors verbatim: they can contain credentials or signed URLs.
"""
from __future__ import annotations

import base64
import hashlib
import os
import uuid
from urllib.parse import parse_qs, quote, urlparse

import requests

R2_KEYS = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")
DRIVE_KEYS = ("GOOGLE_DRIVE_CLIENT_ID", "GOOGLE_DRIVE_CLIENT_SECRET",
              "GOOGLE_DRIVE_REFRESH_TOKEN", "GOOGLE_DRIVE_FOLDER_ID")
R2_PREFIX = "im/r2/"
TTL_SECONDS = 86400
PRESIGN_SECONDS = 60
_DRIVE_URL = "https://www.googleapis.com/drive/v3/files"
_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_TIMEOUT = (4, 25)


class StorageError(RuntimeError):
    """Safe, user-facing message with no provider secrets."""


def configured(keys) -> bool:
    return all(os.environ.get(k) for k in keys)


def _require(keys):
    missing = [k for k in keys if not os.environ.get(k)]
    if missing:
        raise StorageError("저장소 환경변수 누락: " + ", ".join(missing))


def disposition(name: str) -> str:
    return f"attachment; filename*=UTF-8''{quote(name, safe='')}"


def r2_client():
    _require(R2_KEYS)
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3", endpoint_url=f"https://{os.environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                      request_checksum_calculation="when_required",
                      response_checksum_validation="when_required",
                      connect_timeout=4, read_timeout=25, retries={"total_max_attempts": 1}),
    )


class DriveBackup:
    def __init__(self):
        _require(DRIVE_KEYS)
        self.session = requests.Session()
        try:
            token = self.session.post(
                _TOKEN_URL, data={
                    "client_id": os.environ["GOOGLE_DRIVE_CLIENT_ID"],
                    "client_secret": os.environ["GOOGLE_DRIVE_CLIENT_SECRET"],
                    "refresh_token": os.environ["GOOGLE_DRIVE_REFRESH_TOKEN"],
                    "grant_type": "refresh_token",
                }, timeout=_TIMEOUT, allow_redirects=False,
            )
            self._ok(token)
            self.headers = {"Authorization": "Bearer " + token.json()["access_token"]}
            parent = self.session.get(
                _DRIVE_URL + "/" + quote(os.environ["GOOGLE_DRIVE_FOLDER_ID"], safe=""),
                params={"fields": "id,mimeType,shared,trashed,driveId,capabilities(canAddChildren)"},
                headers=self.headers, timeout=_TIMEOUT, allow_redirects=False,
            )
            self._ok(parent)
            data = parent.json()
            # The owner must use a dedicated private My Drive folder. No public,
            # domain/shared-drive, or shared-with-other-user backup by accident.
            if (data.get("mimeType") != "application/vnd.google-apps.folder"
                or data.get("shared") is not False or data.get("trashed")
                or data.get("driveId") or not data.get("capabilities", {}).get("canAddChildren")):
                raise StorageError("Google Drive 백업 폴더는 쓰기 가능한 비공개 내 드라이브 폴더여야 합니다")
        except StorageError:
            self.session.close()
            raise
        except Exception:
            self.session.close()
            raise StorageError("Google Drive 인증 또는 비공개 백업 폴더 확인 실패") from None

    @staticmethod
    def _ok(response):
        if not 200 <= response.status_code < 300:
            raise StorageError(f"Google Drive 요청 실패 (HTTP {response.status_code})")

    def create_job_folder(self, name: str) -> str:
        result = self.session.post(
            _DRIVE_URL, params={"fields": "id"}, json={"name": name,
                "mimeType": "application/vnd.google-apps.folder",
                "parents": [os.environ["GOOGLE_DRIVE_FOLDER_ID"]]},
            headers=self.headers, timeout=_TIMEOUT, allow_redirects=False,
        )
        self._ok(result)
        return result.json()["id"]

    def upload(self, folder_id: str, name: str, data: bytes, media_type: str, *, download_link: bool = False):
        """Multipart for small objects, resumable single PUT for large objects."""
        import json
        metadata = {"name": name, "parents": [folder_id]}
        fields = "id,name,size,md5Checksum"
        if download_link:
            fields += ",webContentLink,shared,trashed,capabilities(canDownload)"
        if len(data) <= 5_000_000:
            boundary = "imagent-" + uuid.uuid4().hex
            payload = (
                (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n").encode()
                + json.dumps(metadata, ensure_ascii=False).encode("utf-8")
                + (f"\r\n--{boundary}\r\nContent-Type: {media_type}\r\n\r\n").encode()
                + data + (f"\r\n--{boundary}--\r\n").encode()
            )
            result = self.session.post(
                _UPLOAD_URL, params={"uploadType": "multipart", "fields": fields},
                headers={**self.headers, "Content-Type": f"multipart/related; boundary={boundary}"},
                data=payload, timeout=_TIMEOUT, allow_redirects=False,
            )
        else:
            start = self.session.post(
                _UPLOAD_URL, params={"uploadType": "resumable", "fields": fields},
                headers={**self.headers, "X-Upload-Content-Type": media_type,
                         "X-Upload-Content-Length": str(len(data))},
                json=metadata, timeout=_TIMEOUT, allow_redirects=False,
            )
            self._ok(start)
            location = start.headers.get("Location", "")
            target = urlparse(location)
            if target.scheme != "https" or target.netloc != "www.googleapis.com":
                raise StorageError("Google Drive 업로드 세션 주소 확인 실패")
            result = self.session.put(location, headers={**self.headers, "Content-Type": media_type,
                "Content-Length": str(len(data))}, data=data, timeout=_TIMEOUT, allow_redirects=False)
        self._ok(result)
        saved = result.json()
        if (not saved.get("id") or saved.get("name") != name
            or str(saved.get("size")) != str(len(data))
            or saved.get("md5Checksum") != hashlib.md5(data, usedforsecurity=False).hexdigest()):
            raise StorageError("Google Drive 백업 파일 크기·체크섬 검증 실패")
        if download_link:
            # Drive controls access with the signed-in user's permissions. Never
            # make the object public or proxy content using the server OAuth token.
            if (saved.get("shared") is not False or saved.get("trashed")
                    or saved.get("capabilities", {}).get("canDownload") is not True):
                raise StorageError("Google Drive 파일이 비공개 다운로드 조건을 만족하지 않습니다")
            link = saved.get("webContentLink")
            if not valid_drive_download(link, saved["id"]):
                raise StorageError("Google Drive 다운로드 링크를 확인하지 못했습니다")
            return link
        return saved["id"]

    def close(self):
        self.session.close()


def valid_drive_download(link, file_id: str) -> bool:
    """Accept only Drive's HTTPS browser download links for this exact file."""
    if not isinstance(link, str):
        return False
    try:
        u = urlparse(link)
        query = parse_qs(u.query)
        return (u.scheme == "https" and u.netloc in {"drive.google.com", "drive.usercontent.google.com"}
                and u.path in {"/uc", "/download"} and not u.fragment
                and query.get("id") == [file_id]
                and not {"access_token", "token", "refresh_token", "authorization"} & set(map(str.lower, query)))
    except ValueError:
        return False


def backup_job(folder_name: str, files: dict[str, tuple[bytes, str]], *,
               download_links: bool = False) -> dict[str, str]:
    """A failed backup never allows publication in the expiring store."""
    backup = DriveBackup()
    try:
        folder_id = backup.create_job_folder(folder_name)
        links = {}
        for name, (data, media_type) in files.items():
            if download_links:
                links[name] = backup.upload(folder_id, name, data, media_type, download_link=True)
            else:
                backup.upload(folder_id, name, data, media_type)
        return links
    except StorageError:
        raise
    except Exception:
        raise StorageError("Google Drive 백업을 완료하거나 검증하지 못했습니다") from None
    finally:
        backup.close()


def put_job(folder: str, files: dict[str, tuple[bytes, str]]) -> None:
    """Files are already durably backed up; any partial R2 copies expire normally."""
    try:
        client = r2_client()
        for name, (data, media_type) in files.items():
            key = f"{folder}/{name}"
            response = client.put_object(
                Bucket=os.environ["R2_BUCKET"], Key=key, Body=data,
                ContentType=media_type, ContentDisposition=disposition(name),
                CacheControl="private, no-store",
                ContentMD5=base64.b64encode(hashlib.md5(data, usedforsecurity=False).digest()).decode(),
            )
            if response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 200:
                raise StorageError("R2 업로드 확인 실패")
    except Exception:
        raise StorageError("Google Drive 백업 완료, R2 임시 파일 저장 실패") from None


def download_url(pathname: str, remaining_seconds: int) -> str:
    if not pathname.startswith(R2_PREFIX) or remaining_seconds < 1:
        raise StorageError("다운로드 링크 만료")
    return r2_client().generate_presigned_url(
        "get_object", Params={"Bucket": os.environ["R2_BUCKET"], "Key": pathname},
        ExpiresIn=min(PRESIGN_SECONDS, remaining_seconds),
    )
