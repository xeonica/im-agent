"""검토 메모·경고 문구 점검: 같은 Cap 거짓 경고, 내부 필드 이름 노출 방지."""
import re
from pathlib import Path

from imagent.model import operating_hold as O
from imagent.model import pfv_runner as R


def _cap_flags(spread):
    res = {"exit_spread_pct": spread, "levered_irr_pct": 10.0, "min_dscr": None, "equity_share_pct": None,
           "loan": 0, "debt_constant_pct": None, "going_in_cap_pct": 4.2, "breakeven_vacancy_pct": None}
    return [f for f in O.flags(res, {}) if f.get("item") == "매각 Cap"]


def test_exit_cap_equal_after_rounding_no_warning():
    # 매입가를 억원 단위로 반올림해 Going-in 4.2002% · 매각 4.2% → 같은 Cap 으로 봐야 함
    assert _cap_flags(4.2 - 4.2002) == []
    assert _cap_flags(0.0) == []


def test_exit_cap_lower_still_warns():
    f = _cap_flags(-0.30)
    assert f and "0.30%p" in f[0]["msg"] and f[0]["level"] == "검토"
    assert all("0.00%p" not in x["msg"] for x in _cap_flags(-0.004))


class _Deal:
    def __init__(self):
        self.review, self.meta, self.facts = [], {}, {}

    def set(self, k, v):
        self.facts[k] = v


def test_zero_cost_review_uses_korean_labels():
    spec = {n: (["assumptions." + n], "억원", d) for n, d in
            [("compensation_cost", "보상비(영업·주거 보상)"), ("eviction_cost", "명도·이주비")]}
    d = _Deal()
    R.zero_cost_check(d, {}, spec, {"ok": 1})
    reason = d.review[-1]["reason"]
    assert "보상비" in reason and "명도·이주비" in reason
    assert "assumptions." not in reason


def test_no_internal_field_names_in_korean_messages():
    # 한글 문구 안에 assumptions.<필드> 가 나오면 IM 검토 메모에 내부 이름이 보인다
    pat = re.compile(r"[가-힣][^\"'\n]*assumptions\.[a-z_]+|assumptions\.[a-z_]+[^\"'\n]*[가-힣]")
    bad = []
    for f in Path("imagent").rglob("*.py"):
        doc = False
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if line.count('"""') == 1:
                doc = not doc
                continue
            s = line.strip()
            if doc or s.startswith("#") or '"""' in s or "yaml" in s or re.search(r"deal\.(get|val|set)\(", s):
                continue
            if pat.search(line):
                bad.append(f"{f}:{i}")
    assert not bad, bad
