from imagent.collect import apis_ext, orchestrator
from imagent.deal import Deal
from imagent.facts import Source


def test_listed_tenants_only(monkeypatch):
    d = Deal()
    d.set_table("rent_roll", "렌트롤", [], [
        {"tenant": "가나전자(주)", "area": 600}, {"tenant": "비상장회사", "area": 300}, {"tenant": "공실", "area": 100}])
    monkeypatch.setattr(apis_ext, "dart_find", lambda c, n, limit=5: (
        [{"name": "가나전자", "code": "001", "stock": "123450"}] if "가나" in n else [{"name": "비상장회사", "code": "002", "stock": ""}]))
    src = Source(id="API_DART_FIN_001", title="OpenDART 재무", as_of="2025", method="api")
    monkeypatch.setattr(apis_ext, "dart_financials", lambda c, code: (
        {"year": 2025, "basis": "연결", "corp_name": "가나전자", "revenue": 5e11, "op_income": 4e10,
         "liabilities": 2e11, "equity": 4e11}, src))
    status = {}
    orchestrator.collect_tenants(d, None, status)
    rows = d.table("tenant_financials")["rows"]
    assert len(rows) == 1 and rows[0]["corp"] == "가나전자 (123450)"
    assert rows[0]["revenue"].value == 5000.0 and rows[0]["debt_ratio"].value == 50.0
    assert rows[0]["share"].value == round(600 / 900 * 100, 1)       # 공실 행은 뺌
    assert any("상장사로 찾지 못한 임차인 1곳" in r["reason"] for r in d.review)
    assert d.val("tenancy.listed_tenants") == 1
