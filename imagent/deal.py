"""딜 데이터 파일(JSON) — 대상지·가정값·모델 결과·표·문구를 한 파일에 모은다.

슬라이드와 엑셀은 모두 이 파일에서만 만들어지므로 숫자가 서로 어긋나지 않는다.

파일 구조
{
  "meta":    {deal_id, name, sector, outline, address, as_of, money_unit},
  "sources": [Source...],                 # 출처 장부
  "facts":   {중첩 dict, 잎은 Fact},       # 예: facts.cost.tdc
  "tables":  {이름: {title, unit, columns:[{key,label,unit,fmt}], rows:[{key: Fact|str}], source_id, note}},
  "review":  [{path, reason}]             # 사람이 확인할 항목(자동 생성)
}
경로 표기: "cost.tdc" (facts 아래), "tables.parcels" (표)
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Iterator

from .facts import Fact, Ledger, Source, is_fact_dict, FactError



class Deal:
    def __init__(self, data: dict | None = None, path: str | Path | None = None):
        data = copy.deepcopy(data or {})
        self.path = Path(path) if path else None
        self.meta: dict = data.get("meta", {})
        self.ledger = Ledger.from_list(data.get("sources", []))
        self.facts: dict = data.get("facts", {})
        self.tables: dict = data.get("tables", {})
        self.review: list = data.get("review", [])
        self._normalize()

    # ---------------------------------------------------------------- io
    @classmethod
    def load(cls, path: str | Path) -> "Deal":
        p = Path(path)
        return cls(json.loads(p.read_text(encoding="utf-8")), path=p)

    def save(self, path: str | Path | None = None) -> Path:
        p = Path(path or self.path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        self.path = p
        return p

    def to_dict(self) -> dict:
        def enc(node):
            if isinstance(node, Fact):
                return node.to_dict() | ({"value": None} if node.value is None else {})
            if isinstance(node, dict):
                return {k: enc(v) for k, v in node.items()}
            if isinstance(node, list):
                return [enc(v) for v in node]
            return node
        return {"meta": self.meta, "sources": self.ledger.to_list(),
                "facts": enc(self.facts), "tables": enc(self.tables), "review": self.review}

    def _normalize(self):
        def dec(node):
            if is_fact_dict(node):
                return Fact.from_dict(node)
            if isinstance(node, dict):
                return {k: dec(v) for k, v in node.items()}
            if isinstance(node, list):
                return [dec(v) for v in node]
            return node
        self.facts = dec(self.facts)
        for t in self.tables.values():
            t["rows"] = [{k: dec(v) for k, v in r.items()} for r in t.get("rows", [])]

    # ---------------------------------------------------------- access
    def get(self, path: str) -> Fact:
        """facts 아래 경로(또는 tables.이름[행].열)의 Fact. 없으면 빈 Fact(=빈칸) 를 돌려준다."""
        if path.startswith("tables."):
            import re
            m = re.fullmatch(r"tables\.([^\[]+)\[(\d+)\]\.(.+)", path)
            if not m:
                return Fact.blank(note=f"경로 없음: {path}")
            tb = self.tables.get(m.group(1))
            try:
                v = tb["rows"][int(m.group(2))][m.group(3)]
            except (TypeError, IndexError, KeyError):
                return Fact.blank(note=f"경로 없음: {path}")
            return v if isinstance(v, Fact) else Fact.blank(note=f"Fact 가 아님: {path}")
        node: Any = self.facts
        for part in path.split("."):
            if not isinstance(node, dict) or part not in node:
                return Fact.blank(note=f"경로 없음: {path}")
            node = node[part]
        if isinstance(node, Fact):
            return node
        return Fact.blank(note=f"Fact 가 아님: {path}")

    def has(self, path: str) -> bool:
        return not self.get(path).is_blank

    def val(self, path: str):
        return self.get(path).value

    def set(self, path: str, fact: Fact) -> Fact:
        if not isinstance(fact, Fact):
            raise FactError("set 에는 Fact 만 넣을 수 있습니다")
        if fact.source_id and fact.source_id not in self.ledger:
            raise FactError(f"출처 장부에 없는 source_id: {fact.source_id} ({path})")
        parts = path.split(".")
        node = self.facts
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = fact
        return fact

    def put(self, path: str, value, unit=None, source_id=None, as_of=None,
            method="document", status=None, note=None) -> Fact:
        """값 넣기 단축형. value 가 None 이면 빈칸으로 들어간다."""
        if value is None:
            return self.set(path, Fact.blank(unit=unit, note=note))
        return self.set(path, Fact(value=value, unit=unit, source_id=source_id, as_of=as_of,
                                   method=method, status=status or "filled", note=note))

    def add_source(self, src: Source) -> Source:
        return self.ledger.add(src)

    def table(self, name: str) -> dict | None:
        return self.tables.get(name)

    def set_table(self, name: str, title: str, columns: list[dict], rows: list[dict],
                  unit: str | None = None, source_id: str | None = None, note: str | None = None):
        for r in rows:
            for k, v in r.items():
                if isinstance(v, Fact) and v.source_id and v.source_id not in self.ledger:
                    raise FactError(f"출처 장부에 없는 source_id: {v.source_id} (tables.{name})")
        self.tables[name] = {"title": title, "unit": unit, "columns": columns, "rows": rows,
                             "source_id": source_id, "note": note}

    # --------------------------------------------------------- walking
    def iter_facts(self) -> Iterator[tuple[str, Fact]]:
        def walk(node, prefix):
            if isinstance(node, Fact):
                yield prefix, node
            elif isinstance(node, dict):
                for k, v in node.items():
                    yield from walk(v, f"{prefix}.{k}" if prefix else k)
        yield from walk(self.facts, "")
        for tname, t in self.tables.items():
            for i, r in enumerate(t.get("rows", [])):
                for k, v in r.items():
                    if isinstance(v, Fact):
                        yield f"tables.{tname}[{i}].{k}", v

    def blanks(self) -> list[tuple[str, Fact]]:
        return [(p, f) for p, f in self.iter_facts() if f.is_blank]

    def needs_review(self) -> list[tuple[str, Fact]]:
        return [(p, f) for p, f in self.iter_facts() if f.status == "review"]

    def validate(self) -> list[str]:
        """원칙 위반 목록. 비어 있으면 통과."""
        errs = []
        for p, f in self.iter_facts():
            if f.value is not None:
                if f.method != "model" and not f.source_id:
                    errs.append(f"{p}: 출처 없는 값")
                if f.source_id and f.source_id not in self.ledger:
                    errs.append(f"{p}: 장부에 없는 출처 {f.source_id}")
                if f.method == "model" and not f.inputs:
                    errs.append(f"{p}: 모델값인데 입력 경로가 없음")
        from .sectors import PROFILES, ALIASES
        if self.meta.get("sector") and self.meta["sector"] not in PROFILES and self.meta["sector"] not in ALIASES:
            errs.append(f"meta.sector 알 수 없음: {self.meta['sector']}")
        return errs

    def used_source_ids(self) -> set[str]:
        return {f.source_id for _, f in self.iter_facts() if f.source_id}
