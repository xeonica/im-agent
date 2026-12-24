from imagent.deal import Deal
from imagent.facts import Fact
from imagent.model import dd_check


def _deal():
    d = Deal()
    d.set_table("parcels", "필지", [], [
        {"jibun": "1", "zoning": Fact.model("일반상업지역", None, ["x"]), "price": Fact.model(100, "원/㎡", ["x"])},
        {"jibun": "2", "zoning": Fact.model("일반상업지역", None, ["x"]), "price": Fact.model(120, "원/㎡", ["x"])}])
    d.set_table("land_use_plan", "토지이용", [], [
        {"pnu": "1", "name": Fact.model("문화재보존영향 검토대상구역", None, ["x"]), "relation": "저촉"},
        {"pnu": "1", "name": Fact.model("중심지미관지구", None, ["x"]), "relation": "포함"}])
    return d


def _row(rows, item):
    return next(r for r in rows if r["item"] == item)


def test_dd_checklist_uses_collected_values_and_leaves_paid_items_open():
    d = _deal()
    rows = dd_check.build(d, "operating")
    assert _row(rows, "용도지역")["result"].value == "일반상업지역"
    assert _row(rows, "공시지가 조회 필지 수")["result"].value == 2
    assert "문화재" in _row(rows, "저촉 지역·지구")["result"].value
    assert "문화재" in _row(rows, "규제성 지역·지구(문화재·군사·비행·교육환경 등)")["result"].value
    # 건축물대장 없음 · 위반 표시 없음 · 등기부 → 모두 확인 필요, 값 빈칸
    for item in ("건축물대장 표제부 동 수", "위반건축물 표시", "소유·권리관계(근저당·가압류 등)", "토지대장 소유자"):
        r = _row(rows, item)
        assert r["status"] == "확인 필요" and r["result"].is_blank
    assert d.val("dd.checked_count") == 4
    assert d.val("dd.checked_count") + d.val("dd.open_count") == len(rows)
    assert "임대차계약서·렌트롤 대조" in [r["item"] for r in rows]
    assert "임대차계약서·렌트롤 대조" not in [r["item"] for r in dd_check.build(_deal(), "development")]


def test_violation_flag_when_present():
    d = _deal()
    d.set("building.violation", Fact.model(False, None, ["x"]))
    r = _row(dd_check.build(d, "operating"), "위반건축물 표시")
    assert r["status"] == "확인됨" and r["result"].value == "없음"
