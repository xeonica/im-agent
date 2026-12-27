"""테스트는 실제 키·.env 를 읽지 않는다(가짜 클라이언트만 씀)."""
import os

import pytest

from imagent.collect import http

os.environ["IMAGENT_NO_DOTENV"] = "1"
# 전체 시험 시간을 줄이려고 기본은 예전 디자인으로 돌린다. 새 디자인(기본 출력)은 design="layout" 을 넘기는
# tests/test_layout_deck.py · test_brand_free.py 가 따로 시험한다.
os.environ.setdefault("IMAGENT_DESIGN", "classic")
http._ENV_LOADED = True


@pytest.fixture(autouse=True)
def _no_real_keys(monkeypatch):
    for k in http.KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("IMAGENT_SHARED_CACHE", "off")     # 딜끼리 같이 쓰는 실거래 보관본은 테스트에서 끔
