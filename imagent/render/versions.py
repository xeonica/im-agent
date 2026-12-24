"""IM 버전 비교·사람이 고친 부분 기록.

- diff(old, new): 두 PPT 의 장별 글자를 비교해 바뀐 숫자·문장, 더해지거나 빠진 장을 찾는다.
- 재생성(imagent run) 때 이전 IM.pptx 를 out/history/ 에 두고 out/changes.md 에 달라진 곳을 적는다.
- record_edits(folder, edited): 사람이 손본 PPT 를 생성본과 비교해 human_edits.json 에 쌓는다.
  다음 재생성 때 그 수정이 새 PPT 에 없으면 검토 메모에 '다시 반영 필요'로 표시한다.
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
import re
import shutil
from pathlib import Path

from pptx import Presentation

NUM = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")


def _shape_texts(sh):
    if sh.has_text_frame:
        for p in sh.text_frame.paragraphs:
            t = "".join(r.text for r in p.runs).strip()
            if t:
                yield t
    if getattr(sh, "has_table", False) and sh.has_table:
        for row in sh.table.rows:
            t = " | ".join(c.text.strip() for c in row.cells)
            if t.strip(" |"):
                yield t
    if sh.shape_type == 6:                                     # 그룹
        for s in sh.shapes:
            yield from _shape_texts(s)


def slide_texts(pptx: Path) -> list[dict]:
    out = []
    for i, s in enumerate(Presentation(str(pptx)).slides, 1):
        texts = [t for sh in s.shapes for t in _shape_texts(sh)]
        title = s.shapes.title.text.strip() if s.shapes.title is not None and s.shapes.title.has_text_frame else (texts[0] if texts else "")
        out.append({"n": i, "title": title, "texts": texts})
    return out


def _kind(a: str, b: str) -> str:
    return "숫자" if NUM.sub("#", a) == NUM.sub("#", b) else "문장"


def _pair(removed: list[str], added: list[str]):
    added = list(added)
    for a in removed:
        best, score = None, 0.0
        for b in added:
            r = difflib.SequenceMatcher(None, a, b).ratio()
            if r > score:
                best, score = b, r
        if best is not None and score >= 0.5:
            added.remove(best)
            yield a, best
        else:
            yield a, None
    for b in added:
        yield None, b


def diff(old: Path, new: Path, max_items: int = 400) -> list[dict]:
    A, B = slide_texts(old), slide_texts(new)
    by_title = {}
    for s in A:
        by_title.setdefault(s["title"], []).append(s)
    used, ch = set(), []
    for s in B:
        cand = [x for x in by_title.get(s["title"], []) if x["n"] not in used]
        o = cand[0] if cand else None
        if o is None:
            ch.append({"slide": s["n"], "title": s["title"], "kind": "장 추가", "before": None, "after": s["title"]})
            continue
        used.add(o["n"])
        rem = [t for t in o["texts"] if t not in s["texts"]]
        add = [t for t in s["texts"] if t not in o["texts"]]
        for a, b in _pair(rem, add):
            ch.append({"slide": s["n"], "title": s["title"],
                       "kind": _kind(a, b) if a and b else ("삭제" if a else "추가"), "before": a, "after": b})
    for o in A:
        if o["n"] not in used:
            ch.append({"slide": None, "title": o["title"], "kind": "장 삭제", "before": o["title"], "after": None})
    return ch[:max_items]


def changes_md(ch: list[dict], head: str) -> str:
    L = [f"# {head}", "", f"- 바뀐 곳 {len(ch)}개 (숫자 {sum(c['kind'] == '숫자' for c in ch)}, "
         f"문장 {sum(c['kind'] == '문장' for c in ch)}, 장 추가·삭제 {sum(c['kind'].startswith('장') for c in ch)})", ""]
    for c in ch:
        where = f"{c['slide']}장" if c["slide"] else "(삭제된 장)"
        L.append(f"- [{c['kind']}] {where} {c['title']}: {c['before'] or '—'} → {c['after'] or '—'}")
    return "\n".join(L) + "\n"


def keep_previous(pptx: Path, keep: int = 5) -> Path | None:
    """재생성 전에 이전 IM.pptx 를 out/history/ 로 복사(최근 keep 개만 남김)."""
    if not pptx.exists():
        return None
    h = pptx.parent / "history"
    h.mkdir(parents=True, exist_ok=True)
    dst = h / f"IM_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.pptx"
    shutil.copy2(pptx, dst)
    for old in sorted(h.glob("IM_*.pptx"))[:-keep]:
        old.unlink()
    return dst


EDITS = "human_edits.json"


def record_edits(folder: Path, edited: Path, generated: Path | None = None) -> list[dict]:
    """사람이 손본 PPT 와 생성본을 비교해 바뀐 곳을 human_edits.json 에 더한다."""
    folder = Path(folder)
    gen = Path(generated or folder / "out" / "IM.pptx")
    ch = [c for c in diff(gen, Path(edited)) if c["after"]]
    path = folder / EDITS
    log = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    log.append({"at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "file": Path(edited).name, "edits": ch})
    path.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    return ch


def pending_edits(folder: Path, new_pptx: Path) -> list[dict]:
    """기록된 사람 수정 중 새 PPT 에 들어 있지 않은 것(재생성으로 덮였을 수 있음)."""
    path = Path(folder) / EDITS
    if not path.exists() or not Path(new_pptx).exists():
        return []
    have = {t for s in slide_texts(new_pptx) for t in s["texts"]}
    seen, out = set(), []
    for rec in json.loads(path.read_text(encoding="utf-8")):
        for e in rec["edits"]:
            if e["kind"].startswith("장") or e["after"] in have or e["after"] in seen:
                continue
            seen.add(e["after"])
            out.append(dict(e, at=rec["at"]))
    return out
