"""현금흐름 수익률 계산 (IRR·NPV·XIRR·XNPV)."""
from __future__ import annotations

import datetime as dt


def npv(rate: float, cfs: list[float]) -> float:
    return sum(cf / (1 + rate) ** t for t, cf in enumerate(cfs))


def irr(cfs: list[float], lo: float = -0.99, hi: float = 10.0, tol: float = 1e-10) -> float | None:
    """기간 IRR. 부호가 한 번도 안 바뀌면 None.
    0% 근처부터 바깥쪽으로 격자를 훑어 부호가 바뀌는 첫 구간을 찾고 그 안에서 이분법을 쓴다
    (긴 월별 현금흐름은 -99% 같은 극단 금리에서 값이 발산해 구간 [lo, hi] 양끝만으로는 근을 놓친다)."""
    if not cfs or all(c >= 0 for c in cfs) or all(c <= 0 for c in cfs):
        return None
    grid = [0.0, 0.001, -0.001, 0.003, -0.003, 0.006, -0.006, 0.01, -0.01, 0.02, -0.02, 0.035, -0.035, 0.05, -0.05,
            0.08, -0.08, 0.12, -0.12, 0.2, -0.2, 0.35, -0.35, 0.5, -0.5, 1.0, -0.7, 2.0, -0.9, 5.0, lo, hi]
    pts = sorted({g for g in grid if lo <= g <= hi})
    vals = {}

    def f(r):
        if r not in vals:
            try:
                vals[r] = npv(r, cfs)
            except (OverflowError, ZeroDivisionError):
                vals[r] = float("nan")
        return vals[r]
    # 0에서 가까운 구간부터 확인
    pairs = sorted(zip(pts, pts[1:]), key=lambda ab: min(abs(ab[0]), abs(ab[1])))
    for a, b in pairs:
        fa, fb = f(a), f(b)
        if fa != fa or fb != fb:
            continue
        if fa == 0:
            return a
        if fa * fb < 0:
            lo_, hi_, f_lo = a, b, fa
            for _ in range(300):
                mid = (lo_ + hi_) / 2
                f_mid = npv(mid, cfs)
                if abs(f_mid) < tol:
                    return mid
                if f_lo * f_mid < 0:
                    hi_ = mid
                else:
                    lo_, f_lo = mid, f_mid
            return (lo_ + hi_) / 2
    return None


def annualize_monthly(r: float | None) -> float | None:
    return None if r is None else (1 + r) ** 12 - 1


def xnpv(rate: float, cfs: list[float], dates: list[dt.date]) -> float:
    d0 = dates[0]
    return sum(cf / (1 + rate) ** ((d - d0).days / 365.0) for cf, d in zip(cfs, dates))


def xirr(cfs: list[float], dates: list[dt.date]) -> float | None:
    if all(c >= 0 for c in cfs) or all(c <= 0 for c in cfs):
        return None
    lo, hi = -0.99, 10.0
    f_lo = xnpv(lo, cfs, dates)
    for _ in range(300):
        mid = (lo + hi) / 2
        f_mid = xnpv(mid, cfs, dates)
        if abs(f_mid) < 1e-9:
            return mid
        if f_lo * f_mid < 0:
            hi = mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2
