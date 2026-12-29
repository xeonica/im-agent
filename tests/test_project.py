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
