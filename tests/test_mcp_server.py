"""MCP 서버 — 도구 목록, make_im(수집 없이), 토큰 보호, 내려받기 링크 서명."""
import asyncio
import json
import socket
import threading
import time

import pytest
import requests
import yaml

from imagent import mcp_server, storage
from imagent.cli import ROOT

DEMO = yaml.safe_load((ROOT.parent / "deals" / "demo_op_office" / "assumptions.yaml").read_text(encoding="utf-8"))


def test_tools_listed():
    names = {t.name for t in asyncio.run(mcp_server.server.list_tools())}
    assert {"make_im", "list_sectors", "assumption_fields", "lookup_site", "office_rents",
            "exit_cap_benchmarks", "market_rates", "company_financials", "api_keys_status"} <= names


def test_make_im_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)
    r = mcp_server.make_im("서울특별시 중구 가상로 1", "op_office", name="가상 오피스",
                           assumptions=DEMO["assumptions"], narrative=DEMO["narrative"], collect=False)
    assert r["check"]["pass"] and r["check"]["values_checked"] > 100
    assert set(r["files"]) == {"IM.pptx", "model.xlsx", "review.md"}
    assert all(__import__("pathlib").Path(v).exists() for v in r["files"].values())
    assert "로컬" in r["files_note"]


def test_make_im_with_assumptions_xlsx(tmp_path, monkeypatch):
    import base64
    import openpyxl
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inputs"
    for k, v in DEMO["assumptions"].items():
        ws.append([k, "", v.get("value") if isinstance(v, dict) else v])
    ws.append(["hold_years", "", 7])
    p = tmp_path / "in.xlsx"
    wb.save(p)
    r = mcp_server.make_im("서울특별시 중구 가상로 1", "op_office", name="가상 오피스", collect=False,
                           assumptions={"exit_cap_pct": 5.0},
                           assumptions_xlsx_b64=base64.b64encode(p.read_bytes()).decode())
    assert r["check"]["pass"] and r["assumptions_from_xlsx"] >= 10
    from imagent.deal import Deal
    folder = next(f for f in tmp_path.iterdir() if f.is_dir())
    d = Deal.load(folder / "deal.json")
    assert d.val("model_inputs.hold_years") == 7 and d.val("model_inputs.exit_cap_pct") == 5.0   # 직접 넣은 값 우선


def test_make_im_reports_estimate_values(tmp_path, monkeypatch):
    """추정한 가정값이 '경로 없음' 빈칸이 아니라 실제 값으로 돌아와야 한다."""
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)
    r = mcp_server.make_im("서울특별시 종로구 가상로 1", "dev_office", name="가상 개발",
                           assumptions={"gfa_total_m2": 143000, "construction_months": 40}, collect=False)
    est = r["estimated"]
    assert est and "acq_tax_pct" in est
    assert all(v["value"] is not None for v in est.values())
    assert not any("경로 없음" in (v["note"] or "") for v in est.values())


def test_keys_status_hides_values(monkeypatch):
    monkeypatch.setenv("DART_KEY", "very-secret-value-1234")
    monkeypatch.setenv("VWORLD_DOMAIN", "https://x.vercel.app")
    s = mcp_server.api_keys_status()
    assert s["DART_KEY"] == {"set": True, "desc": s["DART_KEY"]["desc"]}
    assert "very-secret" not in json.dumps(s, ensure_ascii=False)
    assert s["VWORLD_DOMAIN"]["value"] == "https://x.vercel.app"


def test_link_signature(monkeypatch):
    monkeypatch.setenv("IMAGENT_TOKEN", "t" * 40)
    exp = int(time.time()) + 60
    p = "im/abc/IM-xyz.pptx"
    sig = storage.sign(p, exp)
    assert storage.verify(p, str(exp), sig)
    assert not storage.verify(p, str(exp), sig[:-1] + ("1" if sig[-1] == "0" else "0"))
    assert not storage.verify("other/IM.pptx", str(exp), storage.sign("other/IM.pptx", exp))
    assert not storage.verify(p, str(int(time.time()) - 1), storage.sign(p, int(time.time()) - 1))
    monkeypatch.setenv("IMAGENT_TOKEN", "u" * 40)        # 토큰을 바꾸면 예전 링크 무효
    assert not storage.verify(p, str(exp), sig)


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def live(monkeypatch):
    import uvicorn
    monkeypatch.setenv("IMAGENT_TOKEN", "test-token-" + "x" * 30)
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(mcp_server.http_app(), host="127.0.0.1", port=port, log_level="error"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    th.join(5)


INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "test", "version": "0"}}}
HDR = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def test_http_auth(live):
    s = requests.Session()
    s.trust_env = False
    assert s.get(f"{live}/health").json()["token_set"] is True
    assert s.post(f"{live}/mcp", json=INIT, headers=HDR).status_code == 401
    assert s.post(f"{live}/mcp", json=INIT, headers={**HDR, "Authorization": "Bearer wrong"}).status_code == 401
    ok = s.post(f"{live}/mcp", json=INIT, headers={**HDR, "Authorization": "Bearer test-token-" + "x" * 30})
    assert ok.status_code == 200, ok.text
    assert ok.json()["result"]["serverInfo"]["name"] == "im-agent"
    tl = s.post(f"{live}/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                headers={**HDR, "Authorization": "Bearer test-token-" + "x" * 30,
                         "MCP-Protocol-Version": "2025-06-18"})
    assert tl.status_code == 200, tl.text
    assert "make_im" in {t["name"] for t in tl.json()["result"]["tools"]}
    assert s.get(f"{live}/files?p=im/a/b.pptx&e=1&s=x").status_code == 403


def test_no_token_refuses(monkeypatch):
    monkeypatch.delenv("IMAGENT_TOKEN", raising=False)
    sent = []

    async def send(m):
        sent.append(m)

    async def recv():
        return {"type": "http.request", "body": b""}

    asyncio.run(mcp_server.BearerAuth(None)({"type": "http", "path": "/mcp", "headers": []}, recv, send))
    assert sent[0]["status"] == 503


def test_studio_page_and_make(live, monkeypatch):
    s = requests.Session()
    s.trust_env = False
    page = s.get(f"{live}/studio")
    assert page.status_code == 200 and "IM Studio" in page.text
    assert s.get(f"{live}/", allow_redirects=False).status_code in (302, 307)
    o = s.get(f"{live}/studio/options").json()
    assert any(x["id"] == "op_office" for x in o["sectors"]) and o["themes"]
    body = {"address": "서울특별시 중구 가상로 1", "sector": "op_office", "audience": "full"}
    assert s.post(f"{live}/studio/make", json=body).status_code == 401          # 토큰 없으면 막힘
    seen = {}
    monkeypatch.setattr(mcp_server, "make_im", lambda **kw: seen.update(kw) or {"deal": "x", "check": {"pass": True}})
    ok = s.post(f"{live}/studio/make", json=body, headers={"Authorization": "Bearer test-token-" + "x" * 30})
    assert ok.status_code == 200 and ok.json()["deal"] == "x"
    assert seen == {"address": body["address"], "sector": "op_office"}          # full 은 기본값이라 빠짐
    bad = s.post(f"{live}/studio/make", json={"sector": "op_office"},
                 headers={"Authorization": "Bearer test-token-" + "x" * 30})
    assert bad.status_code == 400
