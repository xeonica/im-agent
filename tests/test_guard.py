"""규모검토 화면이 부르는 주소의 요청 한도와, 쓰지 않는 알림 연결 끄기. 네트워크를 쓰지 않는다."""
import threading

import pytest
from starlette.testclient import TestClient

from imagent import guard, mcp_server

SAME = {"origin": "http://testserver"}
SITE = {"address": "서울", "zoning": [], "poly": [[0, 0], [10, 0], [10, 10]], "note": None}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("IMAGENT_TOKEN", raising=False)
    monkeypatch.setenv("IMAGENT_ALLOW_NO_TOKEN", "1")
    monkeypatch.setattr(mcp_server, "SITE_GATE", guard.Gate(3, 5, 1))
    monkeypatch.setattr(mcp_server, "FEAS_GATE", guard.Gate(100, 100, 2))
    monkeypatch.setattr(mcp_server, "SITE_RECENT", guard.Recent())
    monkeypatch.setattr(mcp_server, "massing_site", lambda a: {**SITE, "address": a})
    return TestClient(mcp_server.http_app(), raise_server_exceptions=False)


def ask(c, address="서울", headers=SAME, **kw):
    return c.post("/massing/site", json={"address": address}, headers=headers, **kw)


def test_only_our_own_page_may_call_when_no_token(client, monkeypatch):
    assert ask(client).status_code == 200
    assert ask(client, headers={}).status_code == 403
    assert ask(client, headers={"origin": "https://evil.example"}).status_code == 403
    assert ask(client, headers={"origin": "http://testserver", "sec-fetch-site": "cross-site"}).status_code == 403
    monkeypatch.setenv("IMAGENT_TOKEN", "t0ken")                      # 토큰이 있으면 토큰만 본다
    assert ask(client).status_code == 401
    assert ask(client, headers={"authorization": "Bearer t0ken"}).status_code == 200


def test_rate_limit_per_client_and_total(client):
    who = lambda ip: {**SAME, "x-real-ip": ip}  # noqa: E731
    assert [ask(client, f"가 {i}", who("1.1.1.1")).status_code for i in range(4)] == [200, 200, 200, 429]
    r = ask(client, "가 9", who("1.1.1.1"))
    assert "몇 분 뒤" in r.text and int(r.headers["retry-after"]) > 0
    assert [ask(client, f"나 {i}", who("2.2.2.2")).status_code for i in range(3)] == [200, 200, 429]    # 모두 합쳐 5번


def test_same_address_is_answered_from_memory(client, monkeypatch):
    n = []
    monkeypatch.setattr(mcp_server, "massing_site", lambda a: n.append(a) or {**SITE, "address": a})
    assert [ask(client, a).status_code for a in ("서울 1", " 서울  1 ", "서울 1", "서울 1", "서울 1")] == [200] * 5 and n == ["서울 1"]
    monkeypatch.setattr(mcp_server, "massing_site", lambda a: n.append(a) or {**SITE, "poly": None})
    ask(client, "서울 2"), ask(client, "서울 2")
    assert n == ["서울 1", "서울 2", "서울 2"]                         # 윤곽을 못 받은 결과는 다시 조회한다


def test_one_lookup_at_a_time_and_slot_is_returned(client, monkeypatch):
    started, go = threading.Event(), threading.Event()

    def slow(a):
        started.set()
        go.wait(10)
        return {**SITE, "address": a}
    monkeypatch.setattr(mcp_server, "massing_site", slow)
    got = []
    t = threading.Thread(target=lambda: got.append(ask(client, "가").status_code))
    t.start()
    assert started.wait(10)
    r = ask(client, "나")
    go.set()
    t.join(10)
    assert r.status_code == 429 and "다른 계산" in r.text and got == [200]
    assert ask(client, "나").status_code == 200


@pytest.mark.parametrize("err,status", [(RuntimeError("비밀 경로 /x"), 500), (ValueError("이유"), 422), (SystemExit("이유"), 422)])
def test_errors_become_short_korean_text(client, monkeypatch, err, status):
    def boom(a):
        raise err
    monkeypatch.setattr(mcp_server, "massing_site", boom)
    r = ask(client)
    assert r.status_code == status and "비밀" not in r.text and "Traceback" not in r.text
    assert mcp_server.SITE_GATE.running == 0


def test_body_and_address_limits(client):
    post = lambda b: client.post("/massing/site", content=b, headers={**SAME, "content-type": "application/json"})  # noqa: E731
    assert post(b"{").status_code == 400 and post(b"[1]").status_code == 400 and post(b"\xff").status_code == 400
    assert post(b'{"address": "' + b"a" * guard.MAX_BODY + b'"}').status_code == 413
    assert ask(client, "가" * 201).status_code == 400 and ask(client, "  ").status_code == 400


@pytest.mark.parametrize("bad", [{"construction_months": 1e9}, {"land_cost": float("inf")}, {"land_cost": float("nan")}, {"far_pct": 1e300}])
def test_feasibility_refuses_absurd_numbers(client, bad):
    import json
    body = json.dumps({"use": "office", "assumptions": {"site_area_m2": 1000, "far_pct": 800, **bad}})
    r = client.post("/massing/feasibility", content=body, headers=SAME)
    assert r.status_code == 422 and "값이 너무 크거나" in r.text


def test_feasibility_route_answers(client):
    r = client.post("/massing/feasibility", json={"use": "office", "assumptions": {"site_area_m2": 1000, "far_pct": 800}}, headers=SAME)
    assert r.status_code == 200 and r.json()["missing"]
    assert client.post("/massing/feasibility", json={"use": "office", "assumptions": [1]}, headers=SAME).status_code == 400


def test_region_and_project_routes_are_guarded_too(client, monkeypatch):
    from imagent import project, storage
    monkeypatch.setattr(mcp_server, "REGION_GATE", guard.Gate(2, 5, 1))
    monkeypatch.setattr(mcp_server, "PROJECT_GATE", guard.Gate(4, 5, 1))
    monkeypatch.setattr(mcp_server, "massing_region", lambda a, z, act: {"zones": z})
    monkeypatch.setattr(project, "assets", lambda: {"assets": []})
    for path in ("/massing/region", "/massing/project"):
        assert client.post(path, json={"action": "assets"}, headers={"origin": "https://evil.example"}).status_code == 403
    go = lambda path, **b: client.post(path, json=b, headers=SAME)  # noqa: E731
    assert [go("/massing/region", address="부산", zones=["가"]).status_code for _ in range(3)] == [200, 200, 429]
    assert go("/massing/region", address="부산", zones="가").status_code == 400
    assert go("/massing/project", action="assets", site="가" * guard.MAX_BODY).status_code == 200            # 배치안은 64KB 를 넘기도 한다
    assert go("/massing/project", action="assets", site="a" * mcp_server.PROJECT_BODY).status_code == 413
    assert go("/massing/project", action="없음").status_code == 422

    def conflict():
        raise storage.VersionConflict("x")
    monkeypatch.setattr(project, "assets", conflict)
    r = go("/massing/project", action="assets")
    assert r.status_code == 409 and "먼저 고친" in r.text and mcp_server.PROJECT_GATE.running == 0


def test_remembered_site_still_shows_new_region_rules(client, monkeypatch):
    """기억한 대지를 다시 줄 때도 그 사이 조사한 지역 기준은 새로 읽는다."""
    assert "region" not in ask(client, "부산 1").json()
    monkeypatch.setattr(mcp_server.region_rules, "status", lambda a, z, w: {"ready": True})
    assert ask(client, "부산 1").json()["region"] == {"ready": True}


def test_gate_forgets_after_window():
    now = [0.0]
    g = guard.Gate(1, 10, 5, clock=lambda: now[0])
    g.enter("a")
    with pytest.raises(guard.Refused):
        g.enter("a")
    now[0] = guard.WINDOW_S + 1
    g.enter("a")


def test_notification_stream_is_off(monkeypatch):
    """subscriptions/listen 이나 GET /mcp 가 열리면 응답이 끝나지 않아 Vercel 에서 300초씩 서버를 붙잡는다."""
    import socket
    import time

    import requests
    import uvicorn
    monkeypatch.setenv("IMAGENT_TOKEN", "t" * 40)
    with socket.socket() as k:
        k.bind(("127.0.0.1", 0))
        port = k.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(mcp_server.http_app(), host="127.0.0.1", port=port, log_level="error"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    while not srv.started:
        time.sleep(0.05)
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "0"},
            "io.modelcontextprotocol/clientCapabilities": {}}
    s = requests.Session()
    s.trust_env = False
    s.headers.update({"authorization": "Bearer " + "t" * 40, "accept": "application/json, text/event-stream", "mcp-protocol-version": "2026-07-28"})

    def call(method, **params):
        return s.post(f"http://127.0.0.1:{port}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": {"_meta": meta, **params}},
                      headers={"mcp-method": method}, timeout=10, stream=True)
    try:
        assert "make_im" in call("tools/list").text                  # 같은 방식의 보통 요청은 그대로 된다
        r = call("subscriptions/listen", notifications={"toolsListChanged": True})
        assert r.status_code == 404 and "event-stream" not in r.headers.get("content-type", "")
        g = s.get(f"http://127.0.0.1:{port}/mcp", timeout=10, stream=True)   # 열린 채 남지 않고 바로 끝난다
        assert g.status_code == 405 and "POST" in g.headers["allow"] and g.text
    finally:
        srv.should_exit = True
        th.join(5)


def test_reading_a_project_is_not_blocked_while_an_im_is_made(client, monkeypatch):
    """IM 을 만드는 자리가 다 찼어도, 그 화면이 진행 상태를 묻는 읽기는 받는다."""
    full = guard.Gate(60, 200, 0)
    monkeypatch.setattr(mcp_server, "PROJECT_GATE", full)
    go = lambda act: client.post("/massing/project", json={"action": act, "project_id": "p" + "0" * 12}, headers=SAME).status_code  # noqa: E731
    assert go("make") == 429 and go("open") != 429 and go("assets") == 200
