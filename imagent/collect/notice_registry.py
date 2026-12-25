"""원문 대조한 공개 고시 값(notice_registry.yaml)을 주소로 찾아 deal 에 넣는다.

- 맞추는 기준: 시군구 + 법정동 + 본번-부번(고시의 대표 지번). 구역 안 다른 필지는 고시에 목록이 없어 맞추지 않는다.
- 이번 실행에 사람이 넣은 값(documents.yaml·method=human)은 덮지 않는다. 지난 실행의 같은 경로 값은 새 고시 값으로 바꾼다.
- 모든 값은 method=document, status=review(원문 대조 기록이 있어도 사람 확인 대상).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from ..facts import Fact, Source
from .apis import parse_jibun

FILE = Path(__file__).with_name("notice_registry.yaml")


@lru_cache(maxsize=1)
def entries() -> list[dict]:
    return (yaml.safe_load(FILE.read_text(encoding="utf-8")) or {}).get("notices") or []


def _key(addr: str):
    j = parse_jibun(addr or "")
    if "bun" not in j or "dong" not in j:
        return None
    return (j.get("sigungu"), j["dong"], j["bun"], j["ji"])


def find(address: str) -> dict | None:
    k = _key(address)
    if not k:
        return None
    for e in entries():
        if any(_key(a) == k for a in e.get("addresses") or []):
            return e
    return None


def apply(deal, address: str) -> str | None:
    """맞는 고시가 있으면 넣고 그 출처 id 를, 없으면 None."""
    e = find(address)
    if not e:
        return None
    sid = e["id"]
    deal.add_source(Source(id=sid, title=e["title"], publisher=e.get("publisher"), as_of=e.get("as_of"),
                           url=e.get("url"), method="document"))
    for x in e.get("extra_sources") or []:
        deal.add_source(Source(id=x["id"], title=x["title"], publisher=x.get("publisher"), as_of=x.get("as_of"),
                               url=x.get("url"), method="document"))
    mine = set(deal.meta.get("document_paths") or [])
    for path, f in (e.get("facts") or {}).items():
        cur = deal.get(path)
        if path in mine or (not cur.is_blank and cur.method == "human"):     # 사람이 넣은 값이 우선
            continue
        if f.get("source") and f["source"] not in {x["id"] for x in e.get("extra_sources") or []}:
            raise ValueError(f"notice_registry: {path} 의 source {f['source']} 가 extra_sources 에 없음")
        deal.set(path, Fact(value=f["value"], unit=f.get("unit"), source_id=f.get("source") or sid, method="document",
                            status="review", note=f.get("note")))
    for name, t in (e.get("tables") or {}).items():
        cur = deal.table(name)
        if cur and cur.get("source_id") not in (None, sid):
            continue
        units = {c["key"]: c.get("unit") for c in t["columns"]}
        rows = [{k: (Fact(value=v, unit=units.get(k), source_id=sid, method="document", status="review")
                     if isinstance(v, (int, float)) and not isinstance(v, bool) else v) for k, v in r.items()}
                for r in t["rows"]]
        cols = [{kk: vv for kk, vv in c.items() if kk != "unit"} for c in t["columns"]]
        deal.set_table(name, t["title"], cols, rows, source_id=sid)
    deal.meta["notice_registry"] = sid
    return sid
