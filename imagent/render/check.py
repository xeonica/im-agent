"""슬라이드-모델 숫자 대조.

세 가지를 본다.
1) 사라짐: 만들 때 찍은 값(trace)이 지금 PPT 해당 쪽에 그대로 있는가 (사람이 손으로 고친 숫자 탐지)
2) 불일치: 찍힌 값이 지금 모델·엑셀 값과 같은가 (모델을 다시 돌린 뒤 슬라이드가 낡았는지)
3) 출처 없는 숫자: 쪽에 있는 숫자 중 어느 Fact·고정 문구에서도 오지 않은 것
통과 기준: 1)·2)·3) 모두 0건.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from ..fmt import numbers_in, format_value, BLANK


def _walk(shapes):
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _walk(sh.shapes)
        else:
            yield sh


def slide_texts(slide, skip_nav=False) -> list[str]:
    out = []
    for sh in _walk(slide.shapes):
        if skip_nav and (sh.top or 0) < 560000:
            continue
        if getattr(sh, "has_table", False) and sh.has_table:
            for r in sh.table.rows:
                for c in r.cells:
                    out.append(c.text)
        elif getattr(sh, "has_chart", False) and sh.has_chart:
            for pl in sh.chart.plots:  # 막대+꺾은선 혼합 차트는 꺾은선이 두 번째 plot 에 있다
                for se in pl.series:
                    out.extend("" if v is None else repr(v) for v in se.values)
        elif getattr(sh, "has_text_frame", False) and sh.has_text_frame:
            t = sh.text_frame.text
            if t.strip() != "‹#›":
                out.append(t)
    return out


def pptx_numbers(path, skip_nav=False) -> list[str]:
    prs = Presentation(str(path))
    toks = []
    for s in prs.slides:
        for t in slide_texts(s, skip_nav):
            toks.extend(numbers_in(t))
    return toks


def load_model_values(xlsx_path) -> dict[str, dict]:
    """엑셀 'Values' 시트: path | value | unit 열."""
    from openpyxl import load_workbook
    wb = load_workbook(str(xlsx_path), data_only=True)
    ws = wb["Values"]
    out = {}
    head = [c.value for c in ws[1]]
    ip, iv, iu = head.index("path"), head.index("value"), head.index("unit")
    for row in ws.iter_rows(min_row=2, values_only=True):
        if row[ip]:
            out[row[ip]] = {"value": row[iv], "unit": row[iu]}
    return out


def check(pptx_path, trace_path=None, deal=None, xlsx_path=None) -> dict:
    pptx_path = Path(pptx_path)
    trace_path = Path(trace_path or pptx_path.with_suffix(".trace.json"))
    trace = json.loads(trace_path.read_text(encoding="utf-8"))["slides"]
    prs = Presentation(str(pptx_path))
    model = load_model_values(xlsx_path) if xlsx_path else None
    lost, mismatch, unexplained = [], [], []
    n_values = 0
    for i, slide in enumerate(prs.slides, 1):
        tr = trace.get(str(i)) or trace.get(i) or {"values": [], "static": []}
        texts = slide_texts(slide)
        # 바닥글처럼 슬라이드 레이아웃에 있는 글도 그 장에 보이는 글(새 디자인: '[프로젝트명] 투자제안서')
        joined = "\n".join(texts + slide_texts(slide.slide_layout))
        allowed = Counter(tr.get("static", []))
        allowed[str(i)] += 1
        for v in tr["values"]:
            n_values += 1
            if v.get("spec") == "image":          # 위치도 등 그림: 넣었는지만 기록하고 글자 대조는 안 함
                if not any(sh.shape_type == 13 for sh in slide.shapes):
                    lost.append({"slide": i, "path": v["path"], "expected": "그림"})
                continue
            txt = v["text"]
            if txt and txt != BLANK and txt not in joined:
                lost.append({"slide": i, "path": v["path"], "expected": txt})
            for tok in numbers_in(txt):
                allowed[tok] += 1
            cur = None
            if model is not None and v["path"] in model:
                m = model[v["path"]]
                cur = format_value(m["value"], m["unit"], v.get("spec"))
            elif deal is not None:
                f = deal.get(v["path"])
                cur = format_value(f.value, f.unit, v.get("spec"))
            if cur is not None and cur != txt and not (txt == "" and cur in ("", BLANK)):
                if not (isinstance(cur, str) and v["path"].startswith("imported.")) or cur != txt:
                    mismatch.append({"slide": i, "path": v["path"], "slide_text": txt, "model_text": cur})
        found = Counter(t for s in texts for t in numbers_in(s))
        for tok, cnt in found.items():
            if cnt > allowed.get(tok, 0):
                unexplained.append({"slide": i, "number": tok, "count": cnt - allowed.get(tok, 0)})
    ok = not lost and not mismatch and not unexplained
    return {"pptx": str(pptx_path), "values_checked": n_values, "lost": lost, "mismatch": mismatch,
            "unexplained": unexplained, "pass": ok}


def summary_items(report: dict, deal=None) -> list[dict]:
    """부록 '모델 검산' 쪽에 올릴 표 행."""
    items = [
        {"item": "본문 수치 누락", "value": str(len(report["lost"])),
         "verdict": "PASS" if not report["lost"] else "FAIL", "basis": f"대조 값 {report['values_checked']}개"},
        {"item": "본문·사업수지 모델 수치 불일치", "value": str(len(report["mismatch"])),
         "verdict": "PASS" if not report["mismatch"] else "FAIL", "basis": "사업수지 모델 산출값과 대조"},
        {"item": "출처 미표시 수치", "value": str(len(report["unexplained"])),
         "verdict": "PASS" if not report["unexplained"] else "FAIL", "basis": "본문 수치는 모두 모델 산출값 또는 출처 표기 자료"},
    ]
    if deal is not None:
        errs = deal.validate()
        items.append({"item": "출처 누락 항목", "value": str(len(errs)),
                      "verdict": "PASS" if not errs else "FAIL", "basis": "수치별 출처·산정 방법 기재"})
        blanks = len([1 for p, _ in deal.blanks() if not p.startswith("tables.__")])
        items.append({"item": "빈칸(자료·가정 필요)", "value": str(blanks),
                      "verdict": "REVIEW" if blanks else "PASS", "basis": "검토 메모 참고"})
        fc = (deal.meta.get("notice_kpi") or {}).get("fit_check")
        if fc:
            items.append({"item": "고시 준용 일치", "value": "일치" if fc["pass"] else "불일치",
                          "verdict": "PASS" if fc["pass"] else "FAIL", "basis": "총지출(토지 제외)·총수입·비례율의 고시 값 일치 여부"})
        for r in deal.meta.get("pnl_identity") or []:      # 사업수지 요약 표에 적힌 값으로 합계 검산
            ok = abs(r["diff"]) <= 0.03                       # 소수 2자리 반올림 값 3~4개 합의 오차 범위
            items.append({"item": "사업수지 합계 검산", "value": "0" if abs(r["diff"]) < 0.005 else f"{r['diff']:,.2f}",
                          "verdict": "PASS" if ok else "FAIL", "basis": r["rule"] + " (표에 적힌 값 기준)"})
        for r in (deal.tables.get("model_checks") or {}).get("rows", []):
            v = getattr(r["value"], "value", r["value"])
            if isinstance(v, (int, float)) and abs(v) < 0.005:      # 검산 차이는 반올림 오차 수준이면 0 으로(0.000000 대신)
                txt = "0"
            elif isinstance(v, (int, float)):
                txt = format_value(v, getattr(r["value"], "unit", None))
            else:
                txt = format_value(v, None) if hasattr(r["value"], "value") else str(r["value"])
            items.append({"item": r["item"], "value": txt,
                          "verdict": r["verdict"], "basis": r.get("basis", "")})
    return items
