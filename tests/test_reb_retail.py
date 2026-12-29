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
         {"STATBL_ID":"V24","STATBL_NM":"지역별 공실률(2024년)_중대형 상가","DTACYCLE_CD":"QY"}]
    class C:
        def get(self, url, p):
            if url.endswith("SttsApiTbl.do"):
                return {"SttsApiTbl":[{"head":[{"list_total_count":5}]},{"row":TAB}]}, "2026-12-29T00:00"
            sid=p["STATBL_ID"]; new = sid.endswith("24")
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
