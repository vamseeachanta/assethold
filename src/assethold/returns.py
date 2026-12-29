"""Offline return calculations shared by the package and the PyYAML dashboard."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
import math


def time_weighted_return(returns: Iterable[float]) -> float:
    """Geometrically link complete, simple subperiod returns."""
    periods = list(returns)
    if not periods or any(r is None or not math.isfinite(r) for r in periods):
        raise ValueError("not available: missing or non-finite period return")
    return math.prod(1.0 + r for r in periods) - 1.0


def modified_dietz(begin: float, end: float, flows: list[tuple[date, float]],
                   d0: date, d1: date) -> float:
    """Estimate one period's return when valuations at cash flows are absent."""
    days = (d1 - d0).days
    if days <= 0:
        raise ValueError("not available: missing valuation interval")
    capital = begin + math.fsum((d1 - d).days / days * a for d, a in flows)
    if not math.isfinite(capital) or capital <= 0 or not math.isfinite(end):
        raise ValueError("not available: missing valuation or no positive weighted capital")
    return (end - begin - math.fsum(a for _, a in flows)) / capital


def xirr(cash_flows: Iterable[tuple[date, float]]) -> float:
    """Annual money-weighted return (actual days / 365), with investor cash signs.

    Net same-day amounts first. Solve in log growth so every trial rate
    exceeds -100%. Require a bracket and convergence, never a default rate.
    """
    net: dict[date, float] = {}
    for day, amount in cash_flows:
        if day is None or amount is None or not math.isfinite(amount):
            raise ValueError("not available: missing cash flow date or amount")
        net[day] = net.get(day, 0.0) + amount
    flows = sorted((d, a) for d, a in net.items() if a)
    if not any(a < 0 for _, a in flows) or not any(a > 0 for _, a in flows):
        raise ValueError("not available: XIRR needs opposite net flows on distinct dates")

    def balance(log_growth: float) -> float:
        # Scale to the first or last date to keep all exponential factors <= 1.
        origin = flows[0 if log_growth >= 0 else -1][0]
        return math.fsum(a * math.exp(-log_growth * (d - origin).days / 365)
                         for d, a in flows)

    low, high = -32.0, 32.0
    left, right = balance(low), balance(high)
    if (left < 0) == (right < 0):
        raise ValueError("not available: no bracketed XIRR")
    for _ in range(100):
        mid = (low + high) / 2
        value = balance(mid)
        if value == 0 or high - low < 1e-14:
            return math.expm1(mid)
        if (value < 0) == (left < 0):
            low = mid
        else:
            high = mid
    raise ValueError("not available: XIRR did not converge")
