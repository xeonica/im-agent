"""Blob 무료 한도 절약(2026-12-30 사용자 "줄이는 방안도 실행"): 점검 실행 업로드 끄기, 검토 메모는 응답에, 만료 파일 정리."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml

from imagent import mcp_server, storage
from imagent.cli import ROOT
from tests.test_mcp_server import live  # noqa: F401 — 같은 서버 픽스처

DEMO = yaml.safe_load((ROOT.parent / "deals" / "demo_op_office" / "assumptions.yaml").read_text(encoding="utf-8"))


def _make(tmp_path, monkeypatch, **kw):
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)
    return mcp_server.make_im("서울특별시 중구 가상로 1", "op_office", name="가상 오피스",
                              assumptions=DEMO["assumptions"], narrative=DEMO["narrative"], collect=False, **kw)


def test_upload_false_skips_storage(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(storage, "publish_safe", lambda *a, **k: called.append(1) or ({}, None))
    r = _make(tmp_path, monkeypatch, upload=False)
    assert not called and r["files"] == {} and "upload=False" in r["files_note"]
    assert r["check"]["pass"] and r["review_memo"].strip()


def test_blob_backend_keeps_memo_out_of_upload(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(storage, "backend", lambda: "blob")
    monkeypatch.setattr(storage, "publish_safe",
                        lambda paths, prefix=None: (sent.extend(Path(p).name for p in paths) or
                                                    ({n: "x" for n in sent}, None)))
    r = _make(tmp_path, monkeypatch)
    assert "review.md" not in sent and {"IM.pptx", "model.xlsx"} <= set(sent)
    assert r["review_memo"].strip()


def test_cleanup_deletes_only_expired_non_r2(monkeypatch):
    import vercel.blob.sync as vb
    now = datetime(2027, 1, 10, tzinfo=timezone.utc)

    class B:
        def __init__(self, p, days):
            self.pathname, self.uploaded_at = p, now - timedelta(days=days)

    items = [B("im/a-1/IM-x.pptx", 9), B("im/b-2/IM-y.pptx", 2), B("im/r2/job/IM.pptx", 30)]
    deleted = []
    monkeypatch.setattr(vb, "query_blobs", lambda **k: iter(items))
    monkeypatch.setattr(vb, "delete_blob", lambda urls: deleted.extend(urls))
    r = storage.cleanup_blob(older_than_days=7, now=now.timestamp())
    assert deleted == ["im/a-1/IM-x.pptx"] and r == {"deleted": 1, "kept": 1, "older_than_days": 7}


def test_cron_needs_secret(live, monkeypatch):  # noqa: F811
    s = requests.Session()
    s.trust_env = False
    monkeypatch.delenv("CRON_SECRET", raising=False)
    assert s.get(f"{live}/cron/cleanup").status_code == 503
    monkeypatch.setenv("CRON_SECRET", "c" * 32)
    assert s.get(f"{live}/cron/cleanup").status_code == 401
    monkeypatch.setattr(storage, "backend", lambda: "local")
    ok = s.get(f"{live}/cron/cleanup", headers={"Authorization": "Bearer " + "c" * 32})
    assert ok.status_code == 200 and "skipped" in ok.json()


def test_review_table_has_no_internal_names(tmp_path, monkeypatch):
    """12-30 점검: 검토 장 '먼저 확인할 항목' 표에 내부 항목 이름·API 키 이름이 그대로 나오던 것."""
    import re
    from imagent.deal import Deal
    from imagent.render import pptx_builder as pb
    from imagent.render.themes import get_theme
    _make(tmp_path, monkeypatch, upload=False)
    deal = Deal.load(sorted(tmp_path.glob("*"))[-1] / "deal.json")
    deal.review = [{"path": "site.road_address", "kind": "수집",
                    "reason": "환경변수 JUSO_KEY 가 없습니다 (도로명주소 검색 API(선택, 없으면 카카오로 대신))"},
                   {"path": "site.parcel_map", "kind": "수집", "reason": "VWORLD_KEY 없음"},
                   {"path": "returns.fee_basis", "kind": "수집", "reason": "가정 'bldg_ratio_pct' 를 넣으면 반영"}]
    seen = {}
    real = pb.Builder._table

    def spy(self, s, x, y, w, h, name, **kw):
        if name == "__review_top":
            seen["rows"] = [dict(r) for r in self.deal.tables[name]["rows"]]
        return real(self, s, x, y, w, h, name, **kw)
    monkeypatch.setattr(pb.Builder, "_table", spy)
    b = pb.Builder(deal, {"slides": []}, theme=get_theme(None))
    b._type_review({"type": "review"})
    text = " ".join(f"{r['path']} {r['note']}" for r in seen["rows"])
    assert not re.search(r"[A-Z]+_KEY|\b[a-z]+_[a-z_]+\b|assumptions\.", text), text
    assert "브이월드 자료 필요" in text and "도로명주소" in text
