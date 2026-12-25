"""SGIS -401(인증 정보 없음): 오류 응답을 캐시하지 않고, 새 토큰으로 한 번 다시 부른다. 네트워크 없이 흉내."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent.collect import apis_ext, http  # noqa: E402


class FakeResp:
    def __init__(self, data):
        self.data, self.status_code, self.text = data, 200, ""

    def json(self):
        return self.data


def test_sgis_error_not_cached(tmp_path, monkeypatch):
    c = http.Client(cache_dir=tmp_path)
    seq = [{"errCd": -401, "errMsg": "인증 정보가 존재하지 않습니다"}, {"errCd": 0, "result": {"posX": 1, "posY": 2}}]
    monkeypatch.setattr(c.session, "get", lambda *a, **k: FakeResp(seq.pop(0)))
    d1, _ = c.get("https://x/transcoord.json", {"accessToken": "a", "posX": 1})
    d2, _ = c.get("https://x/transcoord.json", {"accessToken": "b", "posX": 1})
    assert d1["errCd"] == -401 and d2["errCd"] == 0


def test_transcoord_retries_with_new_token(monkeypatch):
    toks = iter(["t1", "t2"])
    monkeypatch.setattr(apis_ext, "sgis_token", lambda c: next(toks))
    monkeypatch.setattr(apis_ext.time, "sleep", lambda s: None)
    used = []

    class C:
        def get(self, url, params, **k):
            if "transcoord" in url:
                used.append(params["accessToken"])
                return ({"errCd": -401} if params["accessToken"] == "t1" else {"errCd": 0, "result": {"posX": 1, "posY": 2}}), "ts"
            raise http.ApiError("stop")       # 다음 단계는 이 테스트 범위 밖
    try:
        apis_ext.sgis_area_stats(C(), 127.0, 37.5)
    except http.ApiError as e:
        assert "stop" in str(e)
    assert used == ["t1", "t2"]
