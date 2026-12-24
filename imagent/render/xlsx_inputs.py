"""엑셀에서 고친 가정 → assumptions.yaml → PPT 재생성.

프로그램이 만든 model.xlsx 의 'Inputs' 시트(수식 모델) 또는 'Assumptions' 시트(값 모델)에서
A열 이름 · C열 값을 읽어, 이 딜 섹터의 가정 이름(SPEC)에 있는 것만 가정값으로 쓴다.
- 수식(= 로 시작)·빈칸은 읽지 않는다(빈칸은 '지우기'가 아니라 '안 바꿈').
- 날짜 셀은 YYYY-MM-DD 문자열로.
- 바뀐 값만 assumptions.yaml 에 쓰고 note 에 '엑셀 수정(파일명)' 을 남긴다.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml

SHEETS = ("Inputs", "Assumptions")
MAX_BYTES = 5_000_000


def read_inputs(xlsx_path, names) -> dict:
    from openpyxl import load_workbook
    p = Path(xlsx_path)
    if p.stat().st_size > MAX_BYTES:
        raise ValueError("엑셀 파일이 너무 큼(5MB 초과)")
    wb = load_workbook(p, read_only=True, data_only=False)
    sheet = next((s for s in SHEETS if s in wb.sheetnames), None)
    if sheet is None:
        raise ValueError(f"가정 시트({' 또는 '.join(SHEETS)})가 없는 엑셀")
    names = set(names)
    out = {}
    for row in wb[sheet].iter_rows(min_row=1, values_only=True):
        if not row or len(row) < 3:
            continue
        name, val = row[0], row[2]
        if not isinstance(name, str) or name.strip() not in names or val is None:
            continue
        if isinstance(val, str) and (val.startswith("=") or not val.strip()):
            continue
        if isinstance(val, (dt.datetime, dt.date)):
            val = val.date().isoformat() if isinstance(val, dt.datetime) else val.isoformat()
        elif isinstance(val, float) and val.is_integer():
            val = int(val)
        out[name.strip()] = val
    wb.close()
    return out


def _same(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return str(a) == str(b)


def apply(folder, xlsx_path, names) -> list[dict]:
    """folder/assumptions.yaml 에 엑셀 값 반영. 바뀐 항목 [{name, old, new}] 를 돌려준다."""
    folder = Path(folder)
    ap = folder / "assumptions.yaml"
    body = yaml.safe_load(ap.read_text(encoding="utf-8")) if ap.exists() else {}
    body = body or {}
    cur = body.setdefault("assumptions", {}) or {}
    body["assumptions"] = cur
    new = read_inputs(xlsx_path, names)
    changes = []
    tag = f"엑셀 수정({Path(xlsx_path).name})"
    for k, v in new.items():
        raw = cur.get(k)
        old = raw.get("value") if isinstance(raw, dict) else raw
        if old is not None and _same(old, v):
            continue
        cur[k] = {"value": v, "note": tag}
        changes.append({"name": k, "old": old, "new": v})
    if changes:
        ap.write_text(yaml.safe_dump(body, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return changes


def changes_md(changes: list[dict], xlsx_name: str) -> str:
    L = [f"# 엑셀에서 바뀐 가정 — {xlsx_name}", ""]
    if not changes:
        return "\n".join(L + ["- 바뀐 가정 없음(엑셀 값이 기존 가정과 같음)", ""])
    L += [f"- {c['name']}: {'(빈칸)' if c['old'] is None else c['old']} → {c['new']}" for c in changes]
    return "\n".join(L + [""])
