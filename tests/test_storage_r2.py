"""Offline acceptance tests for the two-provider storage workflow."""
import asyncio
import hashlib
import time
from urllib.parse import parse_qs, urlparse

import pytest
from starlette.requests import Request

from imagent import mcp_server, storage, storage_r2


@pytest.fixture
def config(monkeypatch):
    for k in storage_r2.R2_KEYS + storage_r2.DRIVE_KEYS:
        monkeypatch.setenv(k, "synthetic-not-a-secret")
    monkeypatch.setenv("IMAGENT_STORAGE_BACKEND", "r2")
    monkeypatch.setenv("IMAGENT_TOKEN", "synthetic-signing-token")
    monkeypatch.setenv("IMAGENT_PUBLIC_URL", "https://synthetic.test")
    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", "legacy-fake-token")


@pytest.fixture
def originals(tmp_path):
    paths = [tmp_path / f for f in ("IM.pptx", "model.xlsx", "review.md")]
    for p in paths:
        p.write_bytes(("fake-" + p.name).encode())
    return paths


def test_publishes_all_files_only_after_backup(config, originals, monkeypatch):
    events = []
    def backup(folder, payload):
        events.append(("backup", folder, payload.copy()))
        # Bytes must be snapshotted once, before backup. No drift between stores.
        originals[0].write_bytes(b"local file changed")
    def r2(folder, payload):
        events.append(("r2", folder, payload.copy()))
    monkeypatch.setattr(storage_r2, "backup_job", backup)
    monkeypatch.setattr(storage_r2, "put_job", r2)
    started = int(time.time())
    result, note = storage.publish_safe(originals, prefix="가상 오피스-")
    assert note is None
    assert set(result) == {p.name for p in originals}
    assert events[0][0] == "backup" and events[1][0] == "r2"
    assert events[0][2] == events[1][2]
    assert events[1][2]["IM.pptx"][0] == b"fake-IM.pptx"
    assert " " not in events[1][1]
    for n, link in result.items():
        q = parse_qs(urlparse(link).query)
        p, exp, sig = [q[k][0] for k in ("p", "e", "s")]
        assert urlparse(link).netloc == "synthetic.test"
        assert p.startswith(storage_r2.R2_PREFIX) and p.endswith("/" + n)
        assert started + 86400 <= int(exp) <= int(time.time()) + 86400
        assert storage.verify(p, exp, sig)
        assert not storage.verify(p, exp, "한글")      # malformed signatures are rejected
        assert not storage.verify(p + ".other", exp, sig)
        assert not storage.verify(p, str(int(exp)+1), sig)
    assert "24시간" in storage.success_note()


def test_backup_failure_is_fail_closed(config, originals, monkeypatch):
    def fail(*args):
        raise RuntimeError("secret credential in provider error")
    monkeypatch.setattr(storage_r2, "backup_job", fail)
    monkeypatch.setattr(storage_r2, "put_job", lambda *a: pytest.fail("unbacked files reached R2"))
    files, note = storage.publish_safe(originals)
    assert files == {} and "실패" in note and "secret" not in note


def test_missing_drive_config_no_fallback(config, originals, monkeypatch):
    monkeypatch.delenv("GOOGLE_DRIVE_REFRESH_TOKEN")
    monkeypatch.setattr(storage_r2, "backup_job", lambda *a: pytest.fail("partial config"))
    assert not storage.r2_enabled()
    files, note = storage.publish_safe(originals)
    assert files == {} and "GOOGLE_DRIVE_REFRESH_TOKEN" in note


def test_missing_original_no_partial_archive(config, originals, monkeypatch):
    originals[1].unlink()
    monkeypatch.setattr(storage_r2, "backup_job", lambda *a: pytest.fail("incomplete originals"))
    files, note = storage.publish_safe(originals)
    assert files == {} and "누락" in note


def test_r2_failure_keeps_backups_and_hides_provider_detail(config, originals, monkeypatch):
    seen = {}
    monkeypatch.setattr(storage_r2, "backup_job", lambda f, p: seen.update(p))
    class BrokenR2:
        def put_object(self, **kw):
            raise RuntimeError("secret credential")
    monkeypatch.setattr(storage_r2, "r2_client", lambda: BrokenR2())
    files, note = storage.publish_safe(originals)
    assert set(seen) == {p.name for p in originals}
    assert files == {} and "백업 완료" in note and "secret" not in note


def test_put_r2_private_attachment_headers(config, monkeypatch):
    calls = []
    class R2:
        def put_object(self, **kw):
            calls.append(kw)
            return {"ResponseMetadata": {"HTTPStatusCode": 200}}
    monkeypatch.setattr(storage_r2, "r2_client", lambda: R2())
    data = b"synthetic pptx"
    storage_r2.put_job("im/r2/job", {"가상.pptx": (data, storage.CONTENT_TYPES[".pptx"])})
    p = calls[0]
    assert p["Key"] == "im/r2/job/가상.pptx"
    assert p["Body"] == data and p["CacheControl"] == "private, no-store"
    assert p["ContentDisposition"].startswith("attachment; filename*=UTF-8''")
    assert not any(k in p for k in ("ACL", "GrantRead", "WebsiteRedirectLocation"))


def _request(path, exp, sig):
    from urllib.parse import urlencode
    return Request({"type": "http", "method": "GET", "path": "/files",
                    "query_string": urlencode({"p": path, "e": exp, "s": sig}).encode(),
                    "headers": []})


def test_signed_download_route_and_legacy(config, monkeypatch):
    calls = []
    class R2:
        def generate_presigned_url(self, *a, **kw):
            calls.append((a, kw))
            return "https://synthetic.r2.test/download"
    monkeypatch.setattr(storage_r2, "r2_client", lambda: R2())
    p = "im/r2/job/IM.pptx"
    exp = int(time.time()) + 30
    sig = storage.sign(p, exp)
    response = asyncio.run(mcp_server.files(_request(p, exp, sig)))
    assert response.status_code == 302 and response.headers["location"] == "https://synthetic.r2.test/download"
    assert response.headers["cache-control"] == "private, no-store"
    assert 0 < calls[0][1]["ExpiresIn"] <= 30
    assert calls[0][1]["Params"]["Key"] == p
    assert asyncio.run(mcp_server.files(_request(p, exp, "wrong"))).status_code == 403
    expired = int(time.time()) - 1
    assert asyncio.run(mcp_server.files(_request(p, expired, storage.sign(p, expired)))).status_code == 403
    assert len(calls) == 1
    async def old_fetch(key):
        assert key == "im/legacy/IM.pptx"
        return b"old", "application/octet-stream"
    monkeypatch.setattr(storage, "fetch", old_fetch)
    old = "im/legacy/IM.pptx"
    legacy = asyncio.run(mcp_server.files(_request(old, exp, storage.sign(old, exp))))
    assert legacy.status_code == 200 and legacy.body == b"old"


def test_r2_presigns_with_actual_sdk_offline(config):
    # The official SDK creates a real SigV4 URL locally; no provider contact.
    client = storage_r2.r2_client()
    link = client.generate_presigned_url("get_object",
        Params={"Bucket": "unit-test-bucket", "Key": "im/r2/job/IM.pptx"}, ExpiresIn=60)
    u = urlparse(link)
    q = parse_qs(u.query)
    assert u.hostname.endswith(".r2.cloudflarestorage.com")
    assert u.path == "/unit-test-bucket/im/r2/job/IM.pptx"
    assert q["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert q["X-Amz-Expires"] == ["60"]


def test_old_blob_key_preserved_on_tokenless_migration(config, monkeypatch):
    monkeypatch.delenv("IMAGENT_TOKEN")
    legacy = "im/old/IM.pptx"
    exp = int(time.time()) + 120
    sig = storage.sign(legacy, exp)
    monkeypatch.setenv("IMAGENT_SIGN_KEY", "new-separate-secret")
    assert storage.verify(legacy, str(exp), sig)
    new = "im/r2/job/IM.pptx"
    monkeypatch.delenv("IMAGENT_SIGN_KEY")
    with pytest.raises(RuntimeError):
        storage.sign(new, exp)


class Reply:
    def __init__(self, body=None, status=200, headers=None):
        self.body = body or {}
        self.status_code = status
        self.headers = headers or {}
    def json(self):
        return self.body


class FakeDrive:
    def __init__(self, shared=False, checksum_ok=True):
        self.shared = shared
        self.checksum_ok = checksum_ok
        self.calls = []
        self.closed = False
        self.data = b"demo"
    def get(self, url, **kwargs):
        self.calls.append(("get", url, kwargs))
        return Reply({"id": "private-folder", "mimeType": "application/vnd.google-apps.folder",
                      "shared": self.shared, "capabilities": {"canAddChildren": True}})
    def post(self, url, **kw):
        self.calls.append(("post", url, kw))
        if url == storage_r2._TOKEN_URL:
            return Reply({"access_token": "fake"})
        if url == storage_r2._DRIVE_URL:
            return Reply({"id": "job-folder"})
        if kw["params"]["uploadType"] == "resumable":
            return Reply(headers={"Location": "https://www.googleapis.com/upload/drive/v3/files?upload_id=fake"})
        return self._upload_result()
    def put(self, url, **kw):
        self.calls.append(("put", url, kw))
        return self._upload_result()
    def _upload_result(self):
        return Reply({"id": "file-id", "name": "review.md", "size": str(len(self.data)),
                      "md5Checksum": hashlib.md5(self.data).hexdigest() if self.checksum_ok else "wrong"})
    def close(self):
        self.closed = True


def test_drive_multipart_checksum_check(config, monkeypatch):
    fake = FakeDrive()
    monkeypatch.setattr(storage_r2.requests, "Session", lambda: fake)
    storage_r2.backup_job("job", {"review.md": (fake.data, "text/markdown")})
    assert [c[0] for c in fake.calls] == ["post", "get", "post", "post"]
    up = fake.calls[-1][2]
    assert up["params"]["uploadType"] == "multipart"
    assert b'"parents": ["job-folder"]' in up["data"]
    assert b"demo" in up["data"]
    assert fake.closed


def test_drive_denies_shared_folder(config, monkeypatch):
    fake = FakeDrive(shared=True)
    monkeypatch.setattr(storage_r2.requests, "Session", lambda: fake)
    with pytest.raises(storage_r2.StorageError, match="비공개"):
        storage_r2.backup_job("job", {"review.md": (fake.data, "text/markdown")})
    assert len(fake.calls) == 2 and fake.closed


def test_drive_checksum_failure(config, monkeypatch):
    fake = FakeDrive(checksum_ok=False)
    monkeypatch.setattr(storage_r2.requests, "Session", lambda: fake)
    with pytest.raises(storage_r2.StorageError, match="체크섬"):
        storage_r2.backup_job("job", {"review.md": (fake.data, "text/markdown")})
    assert fake.closed


def test_drive_large_resumable_upload(config, monkeypatch):
    fake = FakeDrive()
    fake.data = b"x" * 5_000_001
    monkeypatch.setattr(storage_r2.requests, "Session", lambda: fake)
    storage_r2.backup_job("job", {"review.md": (fake.data, "text/markdown")})
    assert fake.calls[-2][2]["params"]["uploadType"] == "resumable"
    assert fake.calls[-1][0] == "put"
    assert fake.calls[-1][2]["data"] == fake.data
    assert fake.closed


def test_drive_resumable_does_not_leak_token_to_other_domains(config, monkeypatch):
    fake = FakeDrive()
    fake.data = b"x" * 5_000_001
    original = fake.post
    def post(url, **kw):
        if kw.get("params", {}).get("uploadType") == "resumable":
            return Reply(headers={"Location": "https://other.example/upload"})
        return original(url, **kw)
    fake.post = post
    monkeypatch.setattr(storage_r2.requests, "Session", lambda: fake)
    with pytest.raises(storage_r2.StorageError, match="세션 주소"):
        storage_r2.backup_job("job", {"review.md": (fake.data, "text/markdown")})
    assert not any(c[0] == "put" for c in fake.calls)


def test_mcp_generation_with_mocked_r2_drive(config, tmp_path, monkeypatch):
    import yaml
    from imagent.cli import ROOT
    demo = yaml.safe_load((ROOT.parent / "deals" / "demo_op_office" / "assumptions.yaml").read_text())
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)
    events = []
    monkeypatch.setattr(storage_r2, "backup_job", lambda folder, payload: events.append(("drive", payload)))
    monkeypatch.setattr(storage_r2, "put_job", lambda folder, payload: events.append(("r2", payload)))
    result = mcp_server.make_im("서울특별시 가상구 가상로 1", "op_office", name="가상 오피스",
                                assumptions=demo["assumptions"], collect=False, estimate=False, design="classic")
    assert result["check"]["pass"]
    assert set(result["files"]) == {"IM.pptx", "model.xlsx", "review.md"}
    assert result["files_note"] == "Google Drive 원본 백업 완료 · 다운로드 링크는 24시간 후 만료"
    assert [x[0] for x in events] == ["drive", "r2"]
    assert events[0][1] == events[1][1]
    assert events[1][1]["IM.pptx"][0][:2] == b"PK"
    assert events[1][1]["model.xlsx"][0][:2] == b"PK"
    assert all("/files?" in x for x in result["files"].values())


def test_drive_only_download_uses_no_r2_or_signing_secret(config, originals, monkeypatch):
    monkeypatch.setenv("IMAGENT_STORAGE_BACKEND", "drive")
    for key in (*storage_r2.R2_KEYS, "IMAGENT_TOKEN", "IMAGENT_SIGN_KEY", "BLOB_READ_WRITE_TOKEN", "BLOB_STORE_ID"):
        monkeypatch.delenv(key, raising=False)
    seen = {}
    def backup(folder, payload, *, download_links=False):
        assert download_links
        seen.update(payload)
        return {name: "https://drive.google.com/uc?export=download&id=file-" + str(i)
                for i, name in enumerate(payload)}
    monkeypatch.setattr(storage_r2, "backup_job", backup)
    monkeypatch.setattr(storage_r2, "put_job", lambda *a: pytest.fail("Drive only must not use R2"))
    files, err = storage.publish_safe(originals)
    assert err is None and storage.drive_enabled() and not storage.r2_enabled()
    assert set(files) == {p.name for p in originals}
    assert seen["IM.pptx"] == (b"fake-IM.pptx", storage.CONTENT_TYPES[".pptx"])
    assert seen["model.xlsx"] == (b"fake-model.xlsx", storage.CONTENT_TYPES[".xlsx"])
    assert all(v.startswith("https://drive.google.com/uc?") for v in files.values())
    assert "자동 삭제 없음" in storage.success_note()


def test_drive_only_missing_secret_and_partial_failure(config, originals, monkeypatch):
    monkeypatch.setenv("IMAGENT_STORAGE_BACKEND", "drive")
    monkeypatch.delenv("GOOGLE_DRIVE_REFRESH_TOKEN")
    monkeypatch.setattr(storage_r2, "backup_job", lambda *a, **k: pytest.fail("incomplete config"))
    files, err = storage.publish_safe(originals)
    assert not files and "GOOGLE_DRIVE_REFRESH_TOKEN" in err and not storage.drive_enabled()
    monkeypatch.setenv("GOOGLE_DRIVE_REFRESH_TOKEN", "fake")
    def fail(*a, **k):
        raise RuntimeError("provider secret must not be displayed")
    monkeypatch.setattr(storage_r2, "backup_job", fail)
    files, err = storage.publish_safe(originals)
    assert files == {} and "secret" not in err and "실패" in err


@pytest.mark.parametrize("link,shared,can_download,ok", [
    ("https://drive.google.com/uc?export=download&id=file-id", False, True, True),
    ("https://drive.usercontent.google.com/download?id=file-id&export=download", False, True, True),
    ("https://drive.google.com/uc?id=wrong", False, True, False),
    ("https://drive.google.com.evil.test/uc?id=file-id", False, True, False),
    ("https://drive.google.com/uc?id=file-id&access_token=secret", False, True, False),
    ("https://drive.google.com/uc?id=file-id", True, True, False),
    ("https://drive.google.com/uc?id=file-id", False, False, False),
    (None, False, True, False),
])
def test_drive_only_verified_private_download_link(config, monkeypatch, link, shared, can_download, ok):
    fake = FakeDrive()
    def result():
        return Reply({"id": "file-id", "name": "review.md", "size": str(len(fake.data)),
                      "md5Checksum": hashlib.md5(fake.data).hexdigest(), "webContentLink": link,
                      "shared": shared, "trashed": False, "capabilities": {"canDownload": can_download}})
    fake._upload_result = result
    monkeypatch.setattr(storage_r2.requests, "Session", lambda: fake)
    if ok:
        assert storage_r2.backup_job("job", {"review.md": (fake.data, "text/markdown")},
                                     download_links=True) == {"review.md": link}
        fields = fake.calls[-1][2]["params"]["fields"]
        assert "webContentLink" in fields and "canDownload" in fields
        assert b'"parents": ["job-folder"]' in fake.calls[-1][2]["data"]
    else:
        with pytest.raises(storage_r2.StorageError):
            storage_r2.backup_job("job", {"review.md": (fake.data, "text/markdown")}, download_links=True)
    assert fake.closed
    assert not any("permissions" in url for _, url, _ in fake.calls)


def test_mcp_generation_drive_only(config, tmp_path, monkeypatch):
    import yaml
    from imagent.cli import ROOT
    demo = yaml.safe_load((ROOT.parent / "deals" / "demo_op_office" / "assumptions.yaml").read_text())
    monkeypatch.setenv("IMAGENT_STORAGE_BACKEND", "drive")
    for key in (*storage_r2.R2_KEYS, "IMAGENT_TOKEN", "IMAGENT_SIGN_KEY", "BLOB_READ_WRITE_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)
    seen = {}
    def backup(folder, payload, *, download_links=False):
        assert download_links
        seen.update(payload)
        return {k: "https://drive.google.com/uc?export=download&id=file-" + str(i)
                for i, k in enumerate(payload)}
    monkeypatch.setattr(storage_r2, "backup_job", backup)
    monkeypatch.setattr(storage_r2, "put_job", lambda *a: pytest.fail("no R2"))
    result = mcp_server.make_im("서울특별시 가상구 가상로 1", "op_office", name="가상 오피스",
                                assumptions=demo["assumptions"], collect=False, estimate=False, design="classic")
    assert result["check"]["pass"]
    assert set(result["files"]) == {"IM.pptx", "model.xlsx", "review.md"}
    assert seen["IM.pptx"][0][:2] == seen["model.xlsx"][0][:2] == b"PK"
    assert all("drive.google.com/uc" in x for x in result["files"].values())
    assert "자동 삭제 없음" in result["files_note"]
