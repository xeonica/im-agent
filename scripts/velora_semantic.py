"""VELORA OFFICE IM B-2 핵심 값으로 임대형 모델 검산을 돌린다(원본 IM 숫자와 재계산이 맞는지).

값은 사용자가 준 VELORA IM 본문(5·26·40쪽)에서 옮긴 것. 결과: deals/velora_b2/deal.json
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from imagent.deal import Deal
from imagent.facts import Fact, Source
from imagent.model import run_model

out = Path(__file__).resolve().parents[1] / "deals" / "velora_b2" / "deal.json"
d = Deal({"meta": {"deal_id": "velora_b2", "name": "VELORA OFFICE B-2", "sector": "office_lease"}}, path=out)
d.add_source(Source(id="DOC_VELORA_IM", title="VELORA OFFICE IM B-2 (사용자 제공 IM)", method="document",
                    note="Google Drive 사용자 파일"))
def doc(path, v, unit, note):
    d.set(path, Fact(v, unit, "DOC_VELORA_IM", method="document", note=note))
doc("cost.tdc", 6859.51, "억원", "사업비 표 합계")
doc("revenue.noi_stabilized", 353.07, "억원", "안정화 NOI")
doc("returns.yoc_pct", 5.15, "%", "원본 모델 YoC")
doc("returns.project_net_xirr_pct", 6.02, "%", "원본 모델 Project Net XIRR")
items = [("토지", 3328.85), ("기본 도급", 2667.72), ("설계·제세·제경비·예비", 528.36),
         ("특수·TI·관련비", 314.57), ("B-2 순증", 20.00)]
rows = [{"item": a, "amount": Fact(v, "억원", "DOC_VELORA_IM", method="document")} for a, v in items]
rows.append({"item": "합계", "amount": Fact(6859.51, "억원", "DOC_VELORA_IM", method="document")})
d.set_table("cost_breakdown", "총사업비 구성", [{"key": "item", "label": "항목"},
            {"key": "amount", "label": "금액(억원)", "fmt": ",.2f"}], rows, unit="억원", source_id="DOC_VELORA_IM")
res = run_model(d)
d.save()
for c in res["checks"]:
    print(c["item"], c["value"].value, c["verdict"])
print("YoC 재계산:", res["yoc"], "원칙 위반:", d.validate())
sys.exit(0 if all(c["verdict"] == "PASS" for c in res["checks"]) else 1)
