"""사업 파일: 규모검토 → 사업수지 → IM 이 한 파일로 이어지는지. 부지는 모두 가상."""
import io

import pytest

from imagent import project as P, storage
from imagent.estimate import asset_rules

ADDR = "서울특별시 가상구 시험동 1-1"
POLY = [[-30, -20], [30, -20], [30, 20], [-30, 20]]


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("IMAGENT_PROJECT_DIR", str(tmp_path))
    monkeypatch.delenv("BLOB_READ_WRITE_TOKEN", raising=False)


def make(uses="오피스텔+상업시설", far=400, poly=POLY, **inputs):
    rec, _ = P.open_project(ADDR, uses)
    P.update(rec["id"], site={"poly": poly, "zones": ["일반상업지역"], "edges": [{"road": 20, "setback": 3}] * 4}, limits={"far": far, "bcr": 60, "height": 0}, source="시험")
    if inputs:
        P.update(rec["id"], inputs=inputs)
    return rec["id"]


def test_compose_reuses_rules():
    mix = asset_rules.compose("오피스텔+상업시설")
    assert (mix["main"], mix["podium"]["use"], mix["sector"]) == ("officetel", "retail", "dev_officetel")
    assert asset_rules.compose("오피스+상업시설")["sector"] == "dev_mixed"
    split = asset_rules.compose([{"asset": "오피스", "share_pct": 60}, {"asset": "오피스텔", "share_pct": 40}])
    assert [s["share_pct"] for s in split["split"]] == [60, 40] and split["sector"] == "dev_mixed"
    with pytest.raises(ValueError, match="나눠 주세요"):
        asset_rules.compose("데이터센터+오피스")
    with pytest.raises(ValueError, match="모르는 자산유형"):
        asset_rules.compose("우주정거장")


def test_one_main_and_several_mixed():
    p = asset_rules.compose([{"asset": "상업시설", "floors": 2}, {"asset": "커뮤니티"}, {"asset": "오피스", "share_pct": 70}, {"asset": "오피스텔", "share_pct": 30, "main": True}])
    assert p["main"] == "officetel" and p["podium"] == {"use": "retail", "floors": 3, "mix": [{"use": "retail", "floors": 2}, {"use": "community", "floors": 1}]}
    m = {"use": "officetel", "tower_gfa": 1000, "base_gfa": 300, "base_use": "retail"}
    got = {k: v for k, v, _ in asset_rules.parts(p, m)}
    assert got == {"retail": 200, "community": 100, "officetel": 300, "office": 700}
    assert dict((k, v) for k, v, _ in asset_rules.parts(p, {**m, "mix": [{"use": "retail", "gfa": 210, "at": "podium"}, {"use": "officetel", "gfa": 1090, "at": "tower"}]})) == {"retail": 210, "officetel": 1090}
    with pytest.raises(ValueError, match="주자산은 하나"):
        asset_rules.compose([{"asset": "오피스", "main": True}, {"asset": "호텔", "main": True}])
    assert {a["asset"] for a in P.assets() if a["main_only"]} == {"datacenter", "senior", "logistics"}


def test_mixed_tower_reaches_model():
    pid = make([{"asset": "오피스", "main": True, "share_pct": 60}, {"asset": "오피스텔", "share_pct": 40}, {"asset": "상업시설", "floors": 2}], land_cost=100)
    x = P.scheme(P.scale(pid, far_steps=[400], budget=40))
    a = x["feas"]["inputs"]
    assert a["nla_py"]["value"] > 0 and a["sale_area_py"]["value"] > 0
    m = x["metrics"]
    assert sum(q["gfa"] for q in m["mix"]) == pytest.approx(m["gfa_above"], abs=1) and [q["use"] for q in m["mix"]] == ["office", "officetel", "retail"]
    by = {q["use"]: q["gfa"] for q in m["mix"]}
    scale = (m["gfa_total"] / m["gfa_above"]) / asset_rules.M2_PER_PY
    assert a["nla_py"]["value"] == pytest.approx(by["office"] * scale, abs=1) and a["sale_area_py"]["value"] == pytest.approx((by["officetel"] + by["retail"]) * scale, abs=1)
    from imagent.render import massing_art
    assert {s[4] for s in massing_art._solids(x["geom"], "office")} == {"office", "officetel", "retail"}
    assert all(q["use"] == "office" for q in massing_art._typical(x["geom"]["towers"][0], "office"))


def test_same_address_opens_same_file_and_hides_address():
    a, new = P.open_project(ADDR, "오피스")
    b, again = P.open_project("서울특별시  가상구 시험동 1-1", "오피스")
    assert new and not again and a["id"] == b["id"] and "가상구" not in a["id"]
    assert [r["id"] for r in P.listing()] == [a["id"]]


def test_research_never_overwrites_person_and_keeps_failures():
    pid = P.open_project(ADDR, "데이터센터")[0]["id"]
    P.update(pid, limits={"far": 350}, source="고시")

    def broken(*_):
        raise ValueError("연결 끊김")
    rec = P.research(pid, lambda a: {"area_m2": 2400, "zoning": ["일반상업지역"], "far_pct": 800, "bcr_pct": 60, "facts": {}}, broken, broken)
    assert P.val(rec, "limits", "far") == 350 and P.val(rec, "limits", "bcr") == 60
    assert rec["research"]["land"] == {"ok": False, "at": rec["research"]["land"]["at"], "why": "연결 끊김"}
    states = {n["key"]: n["state"] for n in P.needs(rec)}
    assert states["limits.bcr"] == "확인 필요" and states["limits.height"] == "없음" and "limits.far" not in states


def test_version_conflict():
    rec, _ = P.open_project(ADDR, "오피스")
    P.update(rec["id"], limits={"far": 300})
    with pytest.raises(storage.VersionConflict):
        P.update(rec["id"], limits={"far": 200}, base_rev=rec["rev"])


def test_bad_values_rejected():
    rec, _ = P.open_project(ADDR, "오피스")
    for kw in ({"limits": {"far": -1}}, {"limits": {"x": 1}}, {"site": {"poly": [[0, 0]]}}, {"inputs": {"없는값": 1}}, {}):
        with pytest.raises(P.ProjectError):
            P.update(rec["id"], **kw)
    with pytest.raises(P.ProjectError):
        P.load("../etc")


def test_scale_choose_changes_model_and_marks_im_stale():
    pid = make(price_large_ppy=3000, comm_price_ppy=3000, land_cost=100)
    rec = P.scale(pid, far_steps=[400, 200], budget=80)
    rows = rec["rounds"][-1]["schemes"]
    assert rec["chosen"]["by"] == "auto" and all(s["metrics"]["far"] <= 400.5 for s in rows)
    keys = [(s["metrics"]["floors"], s["metrics"]["count"], s["metrics"]["form"], round(s["metrics"]["gfa_above"]), s["metrics"]["units"]) for s in rows]
    assert len(set(keys)) == len(keys)
    x = P.scheme(rec)
    a = P.assumptions(rec, x)
    assert a["gfa_above_m2"]["value"] == round(x["metrics"]["gfa_above"], 1) and a["units_large"]["value"] == x["metrics"]["units"]
    assert a["land_cost"]["source"] == "person" and a["sale_rate_pct"]["source"] == "default"
    rec["im"] = {"print": P.fingerprint(rec)}
    assert P.im_state(rec) == "최신"
    P.save(rec, "시험")
    other = next(s for s in rows if s["id"] != x["id"])
    after = P.choose(pid, other["id"])
    assert after["chosen"]["by"] == "person" and P.im_state(after).startswith("다시")
    assert P.assumptions(after, P.scheme(after))["gfa_above_m2"]["value"] == round(other["metrics"]["gfa_above"], 1)


def test_unknown_shop_price_is_told():
    pid = make(price_large_ppy=3000, land_cost=100)
    f = P.scheme(P.scale(pid, far_steps=[400], budget=40))["feas"]
    assert not f["missing"] and "0원으로 계산" in f["left_out"][0]


def test_datacenter_cost_follows_cases():
    """전용설비 차액이 추정값으로 들어가도 총사업비에 반영된다(빠지면 이익률이 수십 %로 부풀었다)."""
    pid = make("데이터센터", poly=[[2 * x, 2 * y] for x, y in POLY], land_cost=50)
    rec = P.scale(pid, far_steps=[400], budget=40)
    f = P.scheme(rec)["feas"]
    from imagent.estimate import asset_inputs
    goal = f["inputs"]["capacity_mw"]["value"] * asset_inputs.dc_cost(ADDR)["base"]
    assert f["inputs"]["other_dev_cost"]["value"] > 0 and abs(f["tdc"] - goal) < 3


def test_drawn_scheme_checked():
    pid = make(price_large_ppy=3000, land_cost=100)
    rec = P.scale(pid, far_steps=[400], budget=40)
    drawn = {k: P.scheme(rec)[k] for k in ("metrics", "parking", "checks", "wings", "forms", "region", "geom")}
    after = P.choose(pid, drawn=drawn)
    assert after["chosen"]["id"] != rec["chosen"]["id"] and P.scheme(after)["label"] == "화면에서 저장"
    with pytest.raises(P.ProjectError):
        P.choose(pid, drawn={**drawn, "metrics": {**drawn["metrics"], "far": "많이"}})
    with pytest.raises(P.ProjectError, match="자산유형이 사업 파일과"):
        P.choose(pid, drawn={**drawn, "metrics": {**drawn["metrics"], "use": "office"}})


def test_business_gap_and_second_round():
    from openpyxl import Workbook
    pid = make(price_large_ppy=3000, land_cost=100)
    first = P.scale(pid, far_steps=[400], budget=40)
    wb, buf = Workbook(), io.BytesIO()
    for r in (("지상 연면적(㎡)", 6000), ("지상 층수", 5)):
        wb.active.append(r)
    wb.save(buf)
    rec = P.business(pid, P.read_xlsx(buf.getvalue()))
    assert rec["gaps"]
    second = P.scale(pid, fit_business=True, budget=80)
    m = lambda r: P.scheme(r)["metrics"]["gfa_above"]  # noqa: E731
    assert abs(m(second) - 6000) < abs(m(first) - 6000) and second["rounds"][-1]["no"] == 2


def test_make_im_uses_chosen_scheme():
    from pptx import Presentation
    pid = make(price_large_ppy=3000, comm_price_ppy=3000, land_cost=100)
    rec = P.scale(pid, far_steps=[400], budget=40)
    r = P.make(pid, collect=False, design="layout")
    assert r["check"]["pass"] and P.im_state(r["rec"]) == "최신" and not r["layout"]["problems"]
    text = "\n".join(s.text_frame.text for sl in Presentation(r["files"]["IM.pptx"]).slides for s in sl.shapes if s.has_text_frame)
    assert f"{P.scheme(rec)['metrics']['gfa_above']:,.0f}" in text and "배치안과 용도별 면적" in text and "기준층 평면과 단면·입면" in text
    assert len(list((r["folder"] / "assets").glob("*.png"))) >= 5


def test_plan_has_columns():
    pid = make("오피스", land_cost=100)
    g = P.scheme(P.scale(pid, far_steps=[400], budget=40))["geom"]["towers"][0]["groups"][0]
    assert g["columns"] and {"x", "y", "size"} <= set(g["columns"][0])


def test_route_needs_token_and_saves(monkeypatch):
    from starlette.testclient import TestClient
    from imagent import mcp_server
    monkeypatch.setenv("IMAGENT_TOKEN", "t")
    pid = make(price_large_ppy=3000, land_cost=100)
    rec = P.scale(pid, far_steps=[400], budget=40)
    c, h = TestClient(mcp_server.http_app()), {"Authorization": "Bearer t"}
    post = lambda b, **k: c.post("/massing/project", json=b, **k)  # noqa: E731
    assert post({"action": "list"}).status_code == 401
    assert post({"action": "list"}, headers=h).json()[0]["id"] == pid
    got = post({"action": "open", "id": pid}, headers=h).json()
    assert got["spec"]["site"]["poly"] and got["rev"] == rec["rev"]
    body = {"action": "save", "id": pid, "rev": got["rev"], "scheme": P.scheme(rec)}
    assert post(body, headers=h).json()["chosen"]["by"] == "person"
    assert post(body, headers=h).status_code == 409
    assert post({"action": "create", "address": ADDR, "uses": [{"asset": "office", "main": True}], "name": "둘째"}, headers=h).json()["plan"]["main"] == "office"
    assert post({"action": "assets"}, headers=h).json()
    assert post({"action": "open", "id": "x"}, headers=h).status_code == 422


def test_office_goes_under_homes_and_server_halls():
    home = asset_rules.compose([{"asset": "housing", "main": True}, {"asset": "office", "floors": 2}])
    assert home["split"] == [] and home["podium"]["mix"] == [{"use": "office", "floors": 2}] and home["sector"] == "dev_mixed"
    dc = asset_rules.compose([{"asset": "datacenter", "main": True}, {"asset": "office", "floors": 2}])
    assert dc["sector"] == "dev_datacenter" and any("오피스 매출" in n for n in dc["notes"])


def drawn(uses="오피스텔+상업시설"):
    pid = make(uses, price_large_ppy=3000, land_cost=100)
    return P.scale(pid, far_steps=[400, 200], budget=60)["rounds"][-1]["schemes"]


def test_save_screen_keeps_sources_and_options():
    rows = drawn()
    args = dict(site={"area_m2": 2400, "poly": POLY, "zones": ["일반상업지역"], "모름": 1}, limits_={"far": {"value": 420, "source": "가상구 고시", "url": "https://example.com/a"}, "bcr": {"value": 60}, "height": {"value": 0}},
                others=[{"label": "낮은 안", "metrics": r["metrics"]} for r in rows[1:3]])
    rec = P.save_screen("서울특별시 가상구 시험동 2-2", [{"asset": "officetel", "main": True}, {"asset": "retail", "floors": 1}], rows[0], **args)
    assert rec["chosen"]["by"] == "person" and len(rec["rounds"][-1]["schemes"]) == 1 + len(rows[1:3])
    assert rec["limits"]["far"]["status"] == "found" and "https://example.com/a" in rec["limits"]["far"]["note"] and "height" not in rec["limits"]
    P.update(rec["id"], limits={"far": 400}, source="사람")
    again = P.save_screen("서울특별시 가상구 시험동 2-2", [{"asset": "officetel", "main": True}, {"asset": "retail", "floors": 1}], rows[0], **args)
    assert P.val(again, "limits", "far") == 400 and again["id"] == rec["id"]
    with pytest.raises(P.ProjectError, match="견주기용"):
        P.choose(rec["id"], again["rounds"][-1]["schemes"][1]["id"])


def test_research_keeps_plan_limit_from_screen():
    rows = drawn()
    rec = P.save_screen(ADDR + "0", "오피스텔+상업시설", rows[0], {"area_m2": 2400, "zones": ["일반상업지역"]}, {"far": {"value": 420, "source": "가상구 고시"}})
    none = lambda *_: None  # noqa: E731
    after = P.research(rec["id"], lambda a: {"area_m2": 2400, "zoning": ["일반상업지역"], "far_pct": 800, "bcr_pct": 60, "facts": {}}, none, none)
    assert P.val(after, "limits", "far") == 420 and P.val(after, "limits", "bcr") == 60


@pytest.mark.parametrize("bad", [{"use": "<b>"}, {"form": "x"}, {"far": None}, {"mix": [{"use": "office"}]}])
def test_save_screen_rejects_bad_scheme(bad):
    row = drawn()[0]
    with pytest.raises(P.ProjectError):
        P.save_screen(ADDR + "1", "오피스텔+상업시설", {**row, "metrics": {**row["metrics"], **bad}})
    assert not [r for r in P.listing() if r["address"].endswith("1-11")]


def screen_js(body):
    import json
    import shutil
    import subprocess
    from pathlib import Path
    if not shutil.which("node"):
        pytest.skip("node 없음")
    js = Path(P.__file__).parent / "web" / "massing_project.js"
    out = subprocess.run(["node", "-e", f"const X = require(process.argv[1]); (async () => {{ {body} }})().catch(e => console.log(JSON.stringify({{ error: e.message }})))", str(js)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


FAKE = """const log = []; let rev = 1, gets = 0; const im = u => ({ id: "p1", rev, research: { land: { ok: true } }, needs: [], chosen: { id: "1-1" }, im: { at: "x", files: { "IM.pptx": u, "review.md": "/tmp/r" } } });
const q = { look: { address: "가상", area_m2: 100, zoning: ["z"], facts: {}, land_price: null }, uses: [], scheme: {}, poll: { every: 1, limit: 50 } };"""


def test_screen_make_survives_timeout():
    """IM 생성 답이 끊겨도 다시 만들지 않고 사업 파일에서 결과를 찾는다."""
    r = screen_js(FAKE + """q.call = async t => { log.push(t); if (t === "project_save_screen") return JSON.stringify({ id: "p1", rev, research: {} }); if (t === "project_research") { rev = 2; return { id: "p1", rev, research: { land: { ok: true } } }; }
      if (t === "project_make_im") throw { code: "tool_error", message: "timed out after 60s" }; if (++gets === 3) rev = 3; return gets < 3 ? { id: "p1", rev: 2, im: {} } : im("https://a.b/c"); };
      const r = await X.make(q); console.log(JSON.stringify({ log, files: r.files, site: X.payload(q).site }));""")
    assert r["log"].count("project_make_im") == 1 and r["log"].count("project_get") == 3
    assert r["files"] == [{"name": "IM.pptx", "url": "https://a.b/c"}] and r["site"] == {"area_m2": 100, "zones": ["z"]}


def test_screen_make_tells_real_errors():
    r = screen_js(FAKE + """q.call = async t => { if (t === "project_save_screen") throw { code: "tool_error", message: "모르는 자산유형입니다" }; }; await X.make(q);""")
    assert "모르는 자산유형" in r["error"]
    r = screen_js(FAKE + """q.call = async t => { rev++; return im("/tmp/IM.pptx"); }; await X.make(q);""")
    assert "파일 저장소" in r["error"]


def test_parcels_joined_into_one_site():
    """필지 여러 개: 한 사업 파일에 담고, 필지가 바뀌면 앞 대지의 값과 배치안을 지운다."""
    rows, uses = drawn(), "오피스텔+상업시설"
    a, b, c = "서울특별시 가상구 시험동 7-1", "서울특별시 가상구 시험동 7-2", "서울특별시 가상구 시험동 7-3"
    rec = P.save_screen(a, uses, rows[0], {"area_m2": 2400}, {"far": {"value": 420, "source": "고시"}}, extra_addresses=[b, a, f" {b} "])
    assert rec["extra_addresses"] == [b] and P.summary(rec)["extra_addresses"] == [b]
    assert P.open_project(a, uses)[0]["rev"] == rec["rev"]                       # 필지를 말하지 않으면 그대로 둔다
    seen = []
    none = lambda *_, **k: seen.append(k)  # noqa: E731
    P.research(rec["id"], none, none, none)
    assert seen[0] == seen[-1] == {"extra_addresses": [b]}
    part = P.research(rec["id"], lambda *_, **k: {"area_m2": 9, "missing_parcels": "일부 실패: 7-2"}, none, none)
    assert P.val(part, "site", "area_m2") == 2400 and not part["research"]["site"]["ok"]
    new, made = P.open_project(a, uses, extra_addresses=[c, b])
    assert not made and new["id"] == rec["id"] and new["extra_addresses"] == [b, c]
    assert not new["chosen"] and "area_m2" not in new["site"] and "far" not in new["limits"]


def test_screen_sends_all_parcels():
    r = screen_js("""console.log(JSON.stringify(X.payload({ look: { address: "가", addresses: ["가", "나", "다"] } })));""")
    assert r["address"] == "가" and r["extra_addresses"] == ["나", "다"]


def test_screen_prices_reach_the_model():
    """화면의 웹 시세와 사람이 넣은 단가·토지비가 사업수지로 간다. 단위가 다른 모델에는 넣지 않는다."""
    rows, addr = drawn(), "서울특별시 가상구 시험동 8-1"
    web = {"officetel": {"price": 3100, "by": "web", "source": "시세 3건", "url": "https://example.com/p"}, "retail": {"price": 2500, "by": "person"}, "모름": {"price": 1}}
    rec = P.save_screen(addr, "오피스텔+상업시설", rows[0], {"area_m2": 2400}, prices=web, land_100m=222)
    a = P.assumptions(rec, P.scheme(rec))
    assert (a["price_large_ppy"]["value"], a["price_large_ppy"]["source"]) == (3100, "evidence") and "https://example.com/p" in a["price_large_ppy"]["note"]
    assert (a["comm_price_ppy"]["value"], a["comm_price_ppy"]["source"], a["land_cost"]["value"]) == (2500, "person", 222)
    assert P.scheme(rec)["feas"]["margin_pct"] is not None
    rec["plan"] = asset_rules.compose([{"asset": "office", "main": True}, {"asset": "officetel", "share_pct": 40}, {"asset": "retail"}])
    assert "sale_price_ppy" not in P._screen_prices(rec, rows[0]["metrics"], "person") and list(P._screen_prices(rec, rows[0]["metrics"], "web")) == ["sale_price_ppy"]      # 하나라도 웹 시세면 근거 있는 추정으로 둔다


def test_joined_outline_uses_screen_merge():
    from imagent.collect.site_shape import joined_outline
    k = 1 / (111320 * 0.7934)
    sq = lambda x: [[127 + x * k, 37.5], [127 + (x + 40) * k, 37.5], [127 + (x + 40) * k, 37.5 + 30 / 110540], [127 + x * k, 37.5 + 30 / 110540]]  # noqa: E731
    r = joined_outline({"rings": [sq(0), sq(40)], "open": []})
    p = r["poly"]
    assert len(p) == 4 and abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1])) / 2 - 2400) < 15 and len(r["edges"]) == 4
    with pytest.raises(ValueError, match="붙어 있지"):
        joined_outline({"rings": [sq(0), sq(60)], "open": []})


def _screen_case(uses, prices, n):
    addr = f"서울특별시 가상구 시험동 9-{n}"
    pid = P.open_project(addr, uses)[0]["id"]
    P.update(pid, site={"area_m2": 2400, "poly": POLY, "zones": ["일반상업지역"]}, limits={"far": 600, "bcr": 60})
    row = P.scale(pid, far_steps=[600], budget=60)["rounds"][-1]["schemes"][0]
    rec = P.save_screen(addr, uses, row, prices=prices, land_100m=200)
    return rec, P.scheme(rec)


def test_model_revenue_uses_actual_unit_area():
    """목표 전용면적이 아니라 배치안의 실제 평균 전용면적으로 매출을 낸다."""
    _, x = _screen_case("오피스텔", {"officetel": {"price": 3500, "by": "person"}}, 1)
    m, a = x["metrics"], x["feas"]["inputs"]
    assert a["units_large"]["value"] * a["area_large_m2"]["value"] == pytest.approx(m["excl"], rel=0.002)
    gross = m["excl"] / 3.305785 * 3500 / 1e4
    assert gross * 0.9 < x["feas"]["revenue"] <= gross                      # 건물분 부가세만 빠진다


def test_net_rent_gets_screen_defaults():
    _, x = _screen_case("오피스", {"office": {"price": 15.3, "by": "person"}}, 2)
    a = x["feas"]["inputs"]
    assert not x["feas"]["missing"] and (a["exit_cap_pct"]["value"], a["opex_ppy"]["value"], a["exit_cap_pct"]["source"]) == (4.2, 0, "default")
    _, y = _screen_case("오피스", {"office": {"price": 15.3, "cap": 5, "by": "person"}}, 3)
    assert y["feas"]["inputs"]["exit_cap_pct"]["value"] == 5


def test_mixed_sale_price_joins_units():
    uses = [{"asset": "office", "main": True}, {"asset": "officetel", "share_pct": 40}, {"asset": "retail", "floors": 1}]
    rec, x = _screen_case(uses, {"office": {"price": 15.3}, "officetel": {"price": 3500, "by": "person"}, "retail": {"price": 2500, "by": "person"}}, 4)
    m, a = x["metrics"], x["feas"]["inputs"]
    k = 1 + m["basement"] / m["gfa_above"]
    want = sum(q["excl"] * 3500 if q["use"] == "officetel" else q["gfa"] * k * 2500 for q in m["mix"] if q["use"] != "office") / 3.305785
    assert a["sale_price_ppy"]["value"] * a["sale_area_py"]["value"] == pytest.approx(want, rel=0.005)
    rec["prices"].pop("retail")
    assert P._mixed_sale_price(rec, m) is None


CARE = {"mgmt_fee_month": 400, "meal_fee_month": 100, "labor_pct": 30, "food_cost_pct": 60, "other_opex_pct": 10, "exit_cap_pct": 5}


@pytest.mark.parametrize("asset,price", [("officetel", 3500), ("office", 15.3), ("datacenter", 170), ("senior", 3000)])
def test_screen_and_model_agree(asset, price):
    """화면의 간이 사업성과 사업수지 모델이 같은 안에서 크게 벌어지지 않는다(매출 2%, 총사업비 8% 이내)."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    if not shutil.which("node"):
        pytest.skip("node 없음")
    addr, area = f"서울특별시 가상구 시험동 10-{len(asset)}", 5600
    pid = P.open_project(addr, asset_rules.table()["assets"][asset]["label"])[0]["id"]
    rec = P.update(pid, site={"area_m2": area, "poly": [[0, 0], [80, 0], [80, 70], [0, 70]], "zones": ["일반상업지역"], "official_won_m2": 9_000_000}, limits={"far": 600, "bcr": 60})
    s, _ = P.spec(rec, P.limits(rec, {}))
    row = {"price": price, **(CARE if asset == "senior" else {})}
    js = """const [w, a] = process.argv.slice(1), M = require(w + "/massing_engine.js"), F = require(w + "/massing_flow.js"), q = JSON.parse(a), r = M.searchAll(q.spec, 60), o = r.options[0];
console.log(JSON.stringify({ s: F.pack(M, r.S, o), f: M.feas(r.S, o, { land: 800, landRef: 504, landPrice: 9e6, by: { [q.asset]: q.row } }) }));"""
    out = subprocess.run(["node", "-e", js, str(Path(P.__file__).parent / "web"), json.dumps({"spec": s, "asset": asset, "row": row})], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    rec = P.save_screen(addr, rec["plan"]["uses"], got["s"], prices={asset: {**row, "by": "person", "guess": got["f"]["rev"][0].get("guess")}}, land_100m=800)
    f = P.scheme(rec)["feas"]
    assert not f["missing"]
    assert got["f"]["total"] == pytest.approx(f["revenue"], rel=0.02) and got["f"]["cost"] == pytest.approx(f["tdc"], rel=0.08)


def test_senior_deposit_alone_gives_no_profit():
    """시니어 보증금은 부채다. 관리비·운영비·매각 Cap 이 없으면 보증금을 수입으로 세지 않고 무엇이 없는지 알린다."""
    _, x = _screen_case("시니어하우징", {"senior": {"price": 3000, "by": "person"}}, 12)
    f = x["feas"]
    assert f["profit"] is None and any("Cap" in m for m in f["missing"]) and any("관리비" in m for m in f["missing"])


def test_senior_care_inputs_are_persons_even_with_web_deposit():
    """보증금이 웹 시세여도 운영 입력은 사람이 넣은 값으로 적는다. 0도 값이다."""
    _, x = _screen_case("시니어하우징", {"senior": {"price": 3000, "by": "web", "source": "웹", **CARE, "other_opex_pct": 0}}, 13)
    a = x["feas"]["inputs"]
    assert (a["deposit_ppy"]["source"], a["exit_cap_pct"]["source"], a["move_in_pct"]["source"]) == ("evidence", "person", "default")
    assert a["other_opex_pct"]["value"] == 0 and not x["feas"]["missing"]
    with pytest.raises(P.ProjectError):
        _screen_case("시니어하우징", {"senior": {"price": 3000, "by": "person", "labor_pct": 140}}, 14)


def test_saving_from_screen_keeps_prices_and_sources():
    """연 사업 파일에 안을 다시 저장할 때 화면에서 바꾼 단가가 들어가고, 안 바꾼 단가의 출처는 남는다."""
    rec, _ = _screen_case("시니어하우징", {"senior": {"price": 3000, "by": "web", "source": "웹"}}, 15)
    drawn = P.scheme(rec)
    drawn = {k: drawn[k] for k in ("metrics", "parking", "checks", "wings", "forms", "region", "geom") if k in drawn}
    same = P.choose(rec["id"], drawn=drawn, prices={"senior": {"price": 3000, "by": "person"}})
    assert same["prices"]["senior"]["by"] == "web" and P.choose(rec["id"], drawn=drawn)["prices"] == same["prices"]
    new = P.choose(rec["id"], drawn=drawn, prices={"senior": {"price": 3000, "by": "person", **CARE}})
    assert new["prices"]["senior"]["by"] == "web"                             # 운영 값만 바꿨으니 보증금 출처는 그대로
    assert new["prices"]["senior"]["exit_cap_pct"] == 5 and not P.scheme(new)["feas"]["missing"]


def test_senior_guesses_are_marked_and_person_wins():
    """화면의 추정은 '추정'으로 들어가고 사람이 넣은 값이 우선이다. 근거가 없는 운영비 비율과 매각 Cap 추정은 받지 않는다."""
    g = {k: {"value": v, "low": v - 1, "high": v + 1, "source": "공개 요금", "url": "https://example.com"} for k, v in {"mgmt_fee_month": 170, "meal_fee_month": 57, "move_in_pct": 91.9, "exit_cap_pct": 5}.items()}
    rec, x = _screen_case("시니어하우징", {"senior": {"price": 3000, "by": "web", "source": "웹", "mgmt_fee_month": 200, "guess": g}}, 17)
    a = x["feas"]["inputs"]
    assert (a["mgmt_fee_month"]["value"], a["mgmt_fee_month"]["source"]) == (200, "person")
    assert a["move_in_pct"]["value"] == 91.9 and "추정" in a["meal_fee_month"]["note"] and a["meal_fee_month"]["source"] == "evidence"
    assert "exit_cap_pct" not in a and any("Cap" in m for m in x["feas"]["missing"])


def test_incentive_limits_stay_on_the_scheme():
    """인센티브안을 저장해도 부지의 기본 한도는 그대로이고, IM 에는 심의 전 값이라는 말과 함께 간다."""
    rec, x = _screen_case("오피스텔", {"officetel": {"price": 3500, "by": "person"}}, 18)
    row = {k: x[k] for k in ("metrics", "parking", "checks", "wings", "forms", "region", "geom") if k in x}
    inc = {"far": {"value": 720, "source": "인센티브 반영(심의·조건 확인 전): 공개공지, 녹색건축", "base": 600}, "bcr": {"value": 60, "source": "조례"}}
    saved = P.choose(rec["id"], drawn=row, limits_=inc)
    assert saved["limits"]["far"]["value"] == 600 and any(n["key"] == "chosen.incentive" and "기본 600%" in n["why"] for n in P.needs(saved))
    g = P.im_inputs(saved)[1]
    assert g["limits"]["far"]["value"] == 720 and "심의" in g["limits"]["far"]["source"] and g["limits"]["far"]["status"] == "estimate" and "공공에 내놓는" in g["notes"][0]
    plain = P.choose(rec["id"], drawn=row, limits_={"bcr": inc["bcr"]})
    assert P.im_inputs(plain)[1]["limits"]["far"]["value"] == 600 and not any(n["key"] == "chosen.incentive" for n in P.needs(plain))
    new = P.save_screen("서울특별시 가상구 시험동 9-19", "오피스텔", row, site={"area_m2": 2400}, limits_=inc)
    assert new["limits"]["far"]["value"] == 600 and P.scheme(new)["incentive"]["far"]["value"] == 720
    # 높이만 올리는 제도가 건폐율을 낮추라고 해도 부지의 기본 건폐율은 그대로다
    low = {"height": {"value": 69, "source": "인센티브 반영(심의·조건 확인 전): 높이 완화", "base": 60}, "bcr": {"value": 40, "source": "인센티브 반영(심의·조건 확인 전): 높이 완화", "base": 60}}
    kept = P.choose(rec["id"], drawn=row, limits_=low)
    assert kept["limits"]["bcr"]["value"] == 60 and P.scheme(kept)["incentive"]["bcr"]["value"] == 40
    assert "용적률" not in P._incentive_note(kept, P.scheme(kept))[0].split(". ")[1] and "건폐율 40%(기본 60%)" in P._incentive_note(kept, P.scheme(kept))[0]


def test_short_parking_is_not_reported_as_met():
    """법정 주차를 그려 내지 못한 안은 충족으로 적지 않고 확인할 값으로 알린다."""
    from imagent.deal import Deal
    from imagent.estimate import scale_review
    rec, x = _screen_case("오피스텔", {"officetel": {"price": 3500, "by": "person"}}, 21)
    assert not any(n["key"] == "chosen.parking" for n in P.needs(rec))
    row = {k: x[k] for k in ("metrics", "parking", "checks", "wings", "forms", "region", "geom") if k in x}
    row["metrics"] = {**row["metrics"], "park_short": True, "stalls": 0}
    bad = P.choose(rec["id"], drawn=row)
    assert any(n["key"] == "chosen.parking" for n in P.needs(bad)) and P.summary(bad)["chosen"]["park_short"]
    d = Deal({"meta": {"deal_id": "t", "massing": P.im_inputs(bad)[1]}})
    from imagent.cli import SCALE_SRC
    d.add_source(SCALE_SRC)
    scale_review.massing_tables(d)
    park = next(r for r in d.table("scale_limits")["rows"] if r["item"] == "주차(대)")
    assert park["verdict"] == "주차 못 채움" and park["plan"].is_blank


def test_machine_parking_cost_gap_is_noted():
    """기계주차 설비비는 사업수지에 없으므로 IM 검토 메모에 밝힌다."""
    rec, x = _screen_case("오피스텔", {"officetel": {"price": 3500, "by": "person"}}, 23)
    row = {k: x[k] for k in ("metrics", "parking", "checks", "wings", "forms", "region", "geom") if k in x}
    for kind, want in (("ramp", False), ("shaft", True), ("mech", True)):
        row["metrics"] = {**row["metrics"], "park_kind": kind}
        rec = P.choose(rec["id"], drawn=row)
        assert any("설비비" in n for n in P.im_inputs(rec)[1]["notes"]) is want


def test_escape_shortfall_is_reported():
    """피난 기준을 못 채운 안은 이유와 함께 확인할 값, 규제 검토표에 적는다."""
    from imagent.cli import SCALE_SRC
    from imagent.deal import Deal
    from imagent.estimate import scale_review
    rec, x = _screen_case("오피스텔", {"officetel": {"price": 3500, "by": "person"}}, 22)
    row = {k: x[k] for k in ("metrics", "parking", "checks", "wings", "forms", "region", "geom") if k in x}
    assert row["metrics"]["escape_short"] is False
    for short in (False, True):
        row["metrics"] = {**row["metrics"], "escape_short": short, "escape_why": "계단이 한 곳뿐(2곳 필요)" if short else ""}
        got = P.choose(rec["id"], drawn=row)
        why = [n["why"] for n in P.needs(got) if n["key"] == "chosen.escape"]
        d = Deal({"meta": {"deal_id": "t", "massing": P.im_inputs(got)[1]}})
        d.add_source(SCALE_SRC)
        scale_review.massing_tables(d)
        rows = [r for r in d.table("scale_limits")["rows"] if r["item"] == "피난"]
        assert len(why) == len(rows) == int(short) and bool(P.summary(got)["chosen"].get("escape_short")) is short
    assert "계단이 한 곳뿐" in why[0] and rows[0]["verdict"] == "피난 기준 못 채움"


def test_columns_follow_wing_direction():
    import math
    from imagent.render.massing_art import _columns
    q = _columns({"w": {"a": math.pi / 2}, "columns": [{"x": 10, "y": 5, "sx": 2, "sy": 1}]})[0]
    assert max(p[0] for p in q) - min(p[0] for p in q) == pytest.approx(1) and max(p[1] for p in q) - min(p[1] for p in q) == pytest.approx(2)


def test_mixed_building_cost_is_weighted():
    """섞은 개발의 공사비는 건물 전체를 오피스로 보지 않고 자산별 단가를 면적으로 가중한다. 단가는 화면과 같다."""
    import re
    from pathlib import Path
    uses = [{"asset": "office", "main": True}, {"asset": "officetel", "share_pct": 40}]
    _, x = _screen_case(uses, {"office": {"price": 15.3}, "officetel": {"price": 3500}}, 5)
    m, got = x["metrics"], x["feas"]["inputs"]["construction_ppy"]["value"]
    part = {q["use"]: q["gfa"] for q in m["mix"]}
    assert got == round((1212 * (part["office"] + m["basement"]) + 732 * part["officetel"]) / m["gfa_total"]) and not x["feas"]["missing"]
    js = (Path(P.__file__).parent / "web" / "massing_engine.js").read_text(encoding="utf-8")
    econ = js[js.index("const ECON = {"):js.index("const COST = {")]
    assert {k: int(v) for k, v in re.findall(r"(\w+): \{ kind.*?build: (\d+)", econ) if k in P.BUILD} == P.BUILD


def test_light_js_runs_without_v8(monkeypatch):
    """운영 서버에는 V8 이 없다. 규정 판정과 필지 합치기는 되고, 배치 찾기는 화면으로 안내한다."""
    import sys
    from imagent import massing_js as J
    row = P.scale(make("오피스", land_cost=100), far_steps=[400], budget=40)["rounds"][-1]["schemes"][0]
    monkeypatch.setitem(sys.modules, "py_mini_racer", None)
    monkeypatch.setattr(J.shutil, "which", lambda *_: None)
    sq = {"poly": [[0, 0], [10, 0], [10, 10], [0, 10]], "edges": [], "origin": [127, 37.5]}
    assert J.call("sitesMerge", {"shapes": [sq]})["poly"] == sq["poly"]
    with pytest.raises(J.MassingUnavailable, match="규모검토 화면"):
        J.call("scaleSearch", {})
    rows = P.save_screen("서울특별시 가상구 시험동 11-1", "오피스", row)      # 화면에서 저장하는 길은 V8 없이 끝까지 된다
    assert rows["chosen"] and rows["rules"]


def test_seoul_commercial_housing_share_capped():
    """상업지역 주거복합: 주거 몫은 400% 이하, 전체는 그보다 클 수 있다(조례 별표 16)."""
    m = P.scheme(P.scale(make("공동주택+상업시설", far=800), far_steps=[800], budget=40))["metrics"]
    home = sum(q["gfa"] for q in m["mix"] if q["use"] == "housing")
    assert 0 < home <= 2400 * 4.0001 and m["gfa_above"] > home


def test_drawings_show_every_podium_part_and_open_space(tmp_path):
    from PIL import Image
    from imagent.render import massing_art as M
    sq = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]  # noqa: E731
    ring = [*sq(-30, -20, 30, 20), [-30, -20], [-10, -8], [-10, 8], [10, 8], [10, -8], [-10, -8]]      # 바깥선과 안쪽 선을 이은 윤곽
    assert len(M._rim(ring)) == 8
    g = {"poly": sq(-45, -35, 45, 35), "edges": [{}] * 4, "floor_h": 4, "towers": [],
         "base": {"poly": sq(-40, -30, -5, 30), "parts": [sq(-40, -30, -5, 30), sq(5, -30, 40, 30)], "floors": 2, "fh": 4.5, "use": "retail",
                  "open": [{"kind": "보행길", "area": 600, "poly": sq(-5, -30, 5, 30)}]}}
    M.draw_site(g, "office", tmp_path / "s.png")
    im = Image.open(tmp_path / "s.png").convert("RGB")
    w, h = im.size
    left, right = (im.getpixel((round(w / 2 + s * w * 0.2), round(h * 0.4))) for s in (-1, 1))
    assert left == right and left[0] > left[2] + 30
