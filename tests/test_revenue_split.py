"""오피스 개발: 총수입 = 매각수입 + 운영 NOI, 사업이익 = 총수입 − 총사업비 − 법인세 (표에 적힌 값으로 검산)."""
from imagent.facts import Fact
from imagent.model import pfv_runner


class _D:
    def __init__(self):
        self.meta = {}


def _f(v):
    return Fact.model(v, "억원", ["t"])


def test_pnl_identity_with_operating_noi():
    d = _D()
    pnl = [("매각수입", _f(6235.71), "억원", ""), ("운영 NOI(준공~청산)", _f(128.52), "억원", ""),
           ("총수입", _f(6364.23), "억원", ""), ("총사업비(금융비 제외)", _f(4621.24), "억원", ""),
           ("총사업비", _f(5722.01), "억원", ""), ("법인세", _f(43.78), "억원", ""), ("사업이익", _f(598.45), "억원", "")]
    pfv_runner.pnl_identity(d, pnl)
    rules = {r["rule"]: r["diff"] for r in d.meta["pnl_identity"]}
    assert rules["총수입 = 매각수입 + 운영 NOI"] == 0
    assert abs(rules["총수입 − 총사업비 − 법인세 = 사업이익"]) <= 0.01      # 반올림 오차만


def test_pnl_identity_catches_missing_noi():
    """예전 오류: 총수입에 운영 NOI가 빠지면 검산 차이가 NOI만큼 남음."""
    d = _D()
    pnl = [("총수입(매각·운영수입)", _f(6235.71), "억원", ""), ("총사업비", _f(5722.01), "억원", ""),
           ("법인세", _f(43.78), "억원", ""), ("사업이익", _f(598.45), "억원", "")]
    pfv_runner.pnl_identity(d, pnl)
    assert abs(d.meta["pnl_identity"][0]["diff"] + 128.53) < 0.01
