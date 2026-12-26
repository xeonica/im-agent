"""테스트는 실제 키·.env 를 읽지 않는다(가짜 클라이언트만 씀)."""
import os

import pytest

from imagent.collect import http

os.environ["IMAGENT_NO_DOTENV"] = "1"
http._ENV_LOADED = True


@pytest.fixture(autouse=True)
def _no_real_keys(monkeypatch):
    for k in http.KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("IMAGENT_SHARED_CACHE", "off")     # 딜끼리 같이 쓰는 실거래 보관본은 테스트에서 끔
