"""Fact · Source · Ledger — 에이전트의 숫자 원칙을 코드로 강제하는 핵심 모듈.

원칙
- 에이전트는 숫자를 새로 만들지 않는다. 모든 값은 Fact 로 감싸고, 출처(source_id)가 있어야 한다.
- 출처가 없는 값은 value=None, status="missing" 으로 둔다. 슬라이드에는 빈칸으로 나가고 검토 메모에 오른다.
- 모델이 계산한 값은 method="model" 이고, 계산에 쓴 입력 Fact 경로를 inputs 에 남긴다.
  입력 중 하나라도 비어 있으면 결과도 비어 있다(빈칸 전파).
"""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field, asdict
from typing import Any, Iterable

METHODS = ("api", "document", "human", "model")
STATUSES = ("filled", "missing", "review")


class FactError(ValueError):
    pass


@dataclass
class Fact:
    value: Any = None
    unit: str | None = None
    source_id: str | None = None
    as_of: str | None = None          # 기준일 YYYY-MM-DD 또는 YYYY-MM
    method: str | None = None         # api | document | human | model
    status: str = "missing"          # filled | missing | review
    note: str | None = None
    inputs: list[str] = field(default_factory=list)  # model 일 때 입력 경로

    def __post_init__(self):
        if self.method is not None and self.method not in METHODS:
            raise FactError(f"알 수 없는 method: {self.method}")
        if self.status not in STATUSES:
            raise FactError(f"알 수 없는 status: {self.status}")
        if self.value is None:
            # 값이 없으면 항상 missing (review 는 값이 있을 때만 의미 있음)
            self.status = "missing"
        else:
            if self.method != "model" and not self.source_id:
                raise FactError(
                    "출처 없는 값은 넣을 수 없습니다. source_id 를 주거나 value=None 으로 두세요: "
                    f"{self.value!r}")
            if self.method is None:
                raise FactError("값이 있으면 method(api/document/human/model)가 필요합니다.")
            if self.status == "missing":
                self.status = "filled"

    # ------------------------------------------------------------------
    @property
    def is_blank(self) -> bool:
        return self.value is None

    def to_dict(self) -> dict:
        d = asdict(self)
        return {k: v for k, v in d.items() if v not in (None, [], "")}

    @classmethod
    def from_dict(cls, d: dict) -> "Fact":
        return cls(**{k: d.get(k) for k in (
            "value", "unit", "source_id", "as_of", "method", "status", "note")},
            inputs=list(d.get("inputs") or []))

    @classmethod
    def blank(cls, unit: str | None = None, note: str | None = None) -> "Fact":
        return cls(value=None, unit=unit, note=note)

    @classmethod
    def model(cls, value, unit: str | None, inputs: Iterable[str], note: str | None = None) -> "Fact":
        inputs = list(inputs)
        if value is None:
            return cls(value=None, unit=unit, method=None, inputs=inputs,
                       note=note or "입력값 빈칸으로 계산 불가")
        return cls(value=value, unit=unit, method="model", source_id="MODEL",
                   inputs=inputs, note=note)


def is_fact_dict(d: Any) -> bool:
    return isinstance(d, dict) and "value" in d and ("status" in d or "unit" in d or "source_id" in d)


@dataclass
class Source:
    id: str
    title: str
    publisher: str | None = None
    url: str | None = None
    as_of: str | None = None
    retrieved_at: str | None = None
    method: str = "document"          # api | document | human
    note: str | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, "")}


class Ledger:
    """출처 장부. 수치마다 어떤 출처·기준일·방법으로 왔는지 추적한다."""

    MODEL_SOURCE = Source(id="MODEL", title="사업수지 모델 계산값", method="human",
                          note="imagent.model 계산. 입력 경로는 각 Fact.inputs 참조")

    def __init__(self, sources: Iterable[Source] | None = None):
        self._s: dict[str, Source] = {}
        self.add(self.MODEL_SOURCE)
        for s in sources or []:
            self.add(s)

    def add(self, s: Source) -> Source:
        if s.id in self._s and self._s[s.id] != s and s.id != "MODEL":
            # 같은 id 를 덮어쓸 때는 retrieved_at 만 갱신
            old = self._s[s.id]
            old.retrieved_at = s.retrieved_at or old.retrieved_at
            return old
        self._s[s.id] = s
        return s

    def get(self, sid: str) -> Source | None:
        return self._s.get(sid)

    def __contains__(self, sid: str) -> bool:
        return sid in self._s

    def __iter__(self):
        return iter(self._s.values())

    def to_list(self) -> list[dict]:
        return [s.to_dict() for s in self._s.values()]

    @classmethod
    def from_list(cls, items: list[dict]) -> "Ledger":
        return cls(Source(**i) for i in items)


def today() -> str:
    return _dt.date.today().isoformat()


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()
