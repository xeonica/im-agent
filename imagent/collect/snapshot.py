"""공공 API 응답 보관본 — 최근 성공 응답을 날짜와 함께 남겨 두고, API 가 일시 장애일 때만 대신 쓴다.

보관 위치: 환경변수 IMAGENT_SNAPSHOT_DIR(없으면 임시 폴더 아래 imagent_snapshots). 인증키는 남기지 않는다
(응답 본문과 받은 시각만 저장). 대신 쓴 값은 출처에 '보관본(받은 날) — 최신 아님'으로 표시한다.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path


def root() -> Path:
    return Path(os.environ.get("IMAGENT_SNAPSHOT_DIR") or Path(tempfile.gettempdir()) / "imagent_snapshots")


def _path(kind: str, key: str) -> Path:
    return root() / kind / (re.sub(r"[^0-9A-Za-z_-]", "_", key) + ".json")


def save(kind: str, key: str, rows, src) -> None:
    try:
        p = _path(kind, key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"retrieved_at": src.retrieved_at, "as_of": src.as_of, "rows": rows},
                                ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def load(kind: str, key: str) -> dict | None:
    p = _path(kind, key)
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d.get("rows"), list) else None
