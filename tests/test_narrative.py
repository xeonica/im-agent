"""서술 문장 자동 작성: 문장 속 숫자는 모두 근거 Fact 에서 왔는지, 사람 문장이 우선인지."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from imagent import cli  # noqa: E402
from imagent.deal import Deal  # noqa: E402
from imagent.fmt import numbers_in  # noqa: E402
from imagent.model import narrative  # noqa: E402


def _run(tmp_path, name, sector):
    d = tmp_path / name
    shutil.copytree(ROOT / "deals" / name, d, ignore=shutil.ignore_patterns("out", "cache", "deal.json"))
    res = cli.run(d, "서울특별시 중구 가상로 1", None, sector, collect_data=False, log=lambda *a: None)
    assert res["check"]["pass"]
    return Deal.load(d / "deal.json")


CASES = {"demo_housing": ("development", "dev_residential"), "demo_op_office": ("operating", "op_office"),
         "demo_op_hotel": ("operating", "op_hotel"), "demo_office_dev": ("development", "dev_office")}


@pytest.mark.parametrize("name", list(CASES))
def test_every_number_comes_from_a_fact(tmp_path, name):
    kind, sector = CASES[name]
    deal = _run(tmp_path, name, sector)
    out = narrative.compose(deal, kind)
    assert out, "자동 문장이 하나도 없음"
    for key, (text, inputs, pieces) in out.items():
        allowed = {t for p in pieces for t in numbers_in(p)}
        extra = [t for t in numbers_in(text) if t not in allowed]
        # 고정 숫자: '1년차'(손익분기 공실률 정의), '1.5km'(역 검색 반경), '85㎡'(국민주택규모), '0%'(손익분기 정의), '25%'(상위 사분위)
        extra = [t for t in extra if t not in {"1", "1.5", "85", "0", "25"}]
        assert not extra, f"{key}: 근거 없는 숫자 {extra} — {text}"
        for p in inputs:
            assert not deal.get(p).is_blank, f"{key}: 빈칸 근거 {p}"


def test_auto_text_marked_and_user_text_kept(tmp_path):
    deal = _run(tmp_path, "demo_op_office", "op_office")
    th = deal.get("narrative.thesis")
    assert th.method == "human"                      # assumptions.yaml 의 사람 문장 유지
    ex = deal.get("narrative.exit")
    assert ex.method == "model" and ex.note == narrative.AUTO_NOTE and ex.inputs


def test_josa():
    assert narrative.J("3,583.86억원", "을를") == "3,583.86억원을"
    assert narrative.J("95%", "을를") == "95%를"
    assert narrative.J("1,097.93억원(매출 대비 23.23%)", "을를").endswith("을")
    assert narrative.josa("8개월", "으로") == "로" and narrative.josa("3년", "으로") == "으로"
    assert narrative.josa("10", "으로") == "으로" and narrative.josa("2", "으로") == "로"


class _Fake(narrative.W):
    """Deal 없이 값만 주는 W."""
    def __init__(self, vals):
        super().__init__(None)
        self.vals = vals

    def f(self, path):
        from imagent.facts import Fact
        if path not in self.vals:
            raise narrative.Missing(path)
        v, u = self.vals[path]
        return Fact.model(v, u, [], "시험")


def test_loss_deal_thesis_is_not_a_target():
    w = _Fake({"site.dong": ("인현동2가", None), "deal.sector": ("주거", None), "cost.tdc": (30258.89, "억원"),
               "revenue.total": (26982.12, "억원"), "returns.profit": (-3414.48, "억원"), "returns.margin_pct": (-12.65, "%")})
    s = narrative.dev_thesis(w)
    assert "목표" not in s and "손실" in s and "-3,414.48억원" in s
    w2 = _Fake({"cost.tdc": (100.0, "억원"), "revenue.total": (120.0, "억원"),
                "returns.profit": (20.0, "억원"), "returns.margin_pct": (16.67, "%")})
    assert "목표" in narrative.dev_thesis(w2)


def test_loss_op_thesis_is_not_a_target():
    w = _Fake({"cost.purchase_price": (1000.0, "억원"), "returns.avg_coc_pct": (3.1, "%"),
               "returns.levered_irr_pct": (-2.4, "%")})
    s = narrative.op_thesis(w)
    assert "목표" not in s and "마이너스" in s
    w2 = _Fake({"cost.purchase_price": (1000.0, "억원"), "returns.levered_irr_pct": (7.0, "%")})
    assert "목표" in narrative.op_thesis(w2)
