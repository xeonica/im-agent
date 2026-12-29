"""한국부동산원 임대동향(중대형상가) 수집: 기준연도별로 나뉜 표 중 최근 값, 상권 → 시도, 단위 환산."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_reb_retail_latest_table(monkeypatch):
    monkeypatch.setenv("REB_KEY", "x")
    from imagent.collect import reb_retail as R
    from imagent.deal import Deal
    TAB=[{"STATBL_ID":"T1","STATBL_NM":"중대형상가 임대가격지수","DTACYCLE_CD":"QY"},
         {"STATBL_ID":"A21","STATBL_NM":"지역별 임대료(2021년)_중대형 상가","DTACYCLE_CD":"QY"},
         {"STATBL_ID":"A24","STATBL_NM":"지역별 임대료(2024년)_중대형 상가","DTACYCLE_CD":"QY"},
         {"STATBL_ID":"V21","STATBL_NM":"지역별 공실률(2021년)_중대형 상가","DTACYCLE_CD":"QY"},
         {"STATBL_ID":"V24","STATBL_NM":"지역별 공실률(2024년)_중대형 상가","DTACYCLE_CD":"QY"},
         {"STATBL_ID":"F24","STATBL_NM":"층별 임대료 및 효용비율(2024년)_중대형 상가","DTACYCLE_CD":"QY"}]
    class C:
        def get(self, url, p):
            if url.endswith("SttsApiTbl.do"):
                return {"SttsApiTbl":[{"head":[{"list_total_count":5}]},{"row":TAB}]}, "2026-12-29T00:00"
            sid=p["STATBL_ID"]; new = sid.endswith("24")
            if sid == "F24":
                rows=[{"CLS_NM":c_,"CLS_FULLNM":f_,"ITM_NM":i,"DTA_VAL":v,"UI_NM":"%","WRTTIME_IDTFR_ID":"202503"}
                      for c_,f_ in (("서울","서울"),("종로","서울>도심>종로"))
                      for i,v in (("효용비율_지하1층","35.2"),("효용비율_1층","100"),("효용비율_2층","60.9"),("효용비율_3층","53.0"),("효용비율_4층 이상","51.4"))]
                return {"SttsApiTblData":[{"head":[{"list_total_count":10}]},{"row":rows}]}, "2026-12-29T00:00"
            t = "202503" if new else "20214"
            u = "천원/㎡" if sid.startswith("A") else "%"
            v = ("52.3" if new else "75.2") if u!="%" else ("9.8" if new else "10.8")
            rows=[{"CLS_NM":"종로","CLS_FULLNM":"서울>도심>종로","DTA_VAL":v,"UI_NM":u,"WRTTIME_IDTFR_ID":t,"WRTTIME_DESC":t}]
            return {"SttsApiTblData":[{"head":[{"list_total_count":1}]},{"row":rows}]}, "2026-12-29T00:00"
    d = Deal()
    d.meta["address"] = "서울특별시 종로구 서린동 33"
    st = {}
    g = R.collect(d, C(), st)
    assert st["reb_retail"] == "ok"
    assert g["rent"]["table"].startswith("지역별 임대료(2024년)") and g["rent"]["as_of"] == "2025-09"
    assert g["rent"]["level"] == "상권" and g["rent"]["ppy"] == round(52.3 * 1000 * R.M2_PER_PY, 0)
    assert g["vac"]["value"] == 9.8
    f = g["flr"]
    assert f["level"] == "상권" and f["table"].startswith("층별")
    b = R.blend(f["ratios"], {"B1": 100.0, "1F": 100.0, "2F": 100.0, "7F": 100.0, "PH": 50.0})
    assert b["pct"] == round((35.2 + 100 + 60.9 + 51.4) / 4, 1) and b["skipped"] == ["PH"]


def test_floor_ratios_from_rents_when_no_utility_item():
    from imagent.collect import reb_retail as R
    rows = [{"CLS_FULLNM": f"서울>{f}", "ITM_NM": "임대료", "DTA_VAL": v} for f, v in (("1층", "80"), ("2층", "40"), ("6~10층", "30"))]
    sets = R._ratio_sets(rows)
    assert sets["서울"] == {("F", 1, 1): 100.0, ("F", 2, 2): 50.0, ("F", 6, 10): 37.5}
    assert R.floor_pct([{"kind": "F", "lo": 2, "hi": 2, "pct": 50.0}], "5F") == (50.0, "2층(위층 값 없음)")


def test_floor_ratios_floor_in_cls_region_in_grp():
    """서버 표 배치: CLS_NM = 층, GRP_NM = 상권, ITM_NM = 임대료·효용비율."""
    from imagent.collect import reb_retail as R
    rows = []
    for g, base in (("서울", 60.0), ("종로", 80.0), ("가흥택지개발지구", 20.0)):
        for f, k in (("지하1층", .4), ("1층", 1.0), ("2층", .5), ("3층", .45), ("4층 이상", .4)):
            rows.append({"CLS_NM": f, "CLS_FULLNM": f, "GRP_NM": g, "ITM_NM": "임대료", "UI_NM": "천원/㎡", "DTA_VAL": str(base * k)})
            rows.append({"CLS_NM": f, "CLS_FULLNM": f, "GRP_NM": g, "ITM_NM": "효용비율", "UI_NM": "%", "DTA_VAL": str(k * 100)})
    sets = R._ratio_sets(rows)
    assert sets["종로"][("F", 2, 2)] == 50.0 and sets["종로"][("B", 1, 99)] == 40.0
    assert R._pick_region(sets, "서울", "종로구") == ("종로", "상권")
    assert R._pick_region(sets, "서울", "강남구") == ("서울", "시도")

    # 상권(종로)에 지하 값이 없으면 시도(서울) 값
    rows2 = [r for r in rows if not (r["GRP_NM"] == "종로" and r["CLS_NM"] == "지하1층")]
    sets2 = R._ratio_sets(rows2)
    fb = [{"region": "서울", "level": "시도", "ratios": [{"kind": k[0], "lo": k[1], "hi": k[2], "pct": v} for k, v in sets2["서울"].items()]}]
    pri = [{"kind": k[0], "lo": k[1], "hi": k[2], "pct": v} for k, v in sets2["종로"].items()]
    b = R.blend(pri, {"B1": 100.0, "2F": 100.0}, fb)
    assert b["pct"] == 45.0 and b["used"][0][3] == "지하(시도 평균)" and not b["skipped"]


def test_floor_ratio_missing_utility_uses_rent_ratio():
    from imagent.collect import reb_retail as R
    rows = [{"CLS_NM": "1층", "GRP_NM": "종로", "ITM_NM": "임대료", "DTA_VAL": "80"},
            {"CLS_NM": "지하1층", "GRP_NM": "종로", "ITM_NM": "임대료", "DTA_VAL": "20"},
            {"CLS_NM": "1층", "GRP_NM": "종로", "ITM_NM": "효용비율", "DTA_VAL": "100"},
            {"CLS_NM": "2층", "GRP_NM": "종로", "ITM_NM": "효용비율", "DTA_VAL": "40"}]
    assert R._ratio_sets(rows)["종로"] == {("F", 1, 1): 100.0, ("F", 2, 2): 40.0, ("B", 1, 99): 25.0}
