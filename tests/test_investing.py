"""Unit tests for FIFO/LIFO tax lots, XIRR, Sharpe ratio, and max drawdown."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
from typing import List, Tuple

import pytest


@dataclass
class TaxLot:
    shares: float
    cost_per_share: float


def realized_gain(lots: List[TaxLot], sell_shares: float, sale_price: float, method: str = "fifo") -> float:
    remaining = sell_shares
    ordered = [TaxLot(l.shares, l.cost_per_share) for l in (lots if method == "fifo" else reversed(lots))]
    gain = 0.0
    for lot in ordered:
        if remaining <= 0:
            break
        used = min(lot.shares, remaining)
        gain += used * (sale_price - lot.cost_per_share)
        remaining -= used
    if remaining > 1e-9:
        raise ValueError("Insufficient shares to sell")
    return round(gain, 2)


def xirr(cashflows: List[Tuple[date, float]], guess: float = 0.1) -> float:
    t0 = cashflows[0][0]
    rate = guess
    for _ in range(100):
        npv = 0.0
        dnpv = 0.0
        for dt, cf in cashflows:
            years = (dt - t0).days / 365.0
            denom = (1.0 + rate) ** years
            npv += cf / denom
            dnpv -= years * cf / (denom * (1.0 + rate))
        if abs(npv) < 1e-7:
            return rate
        if abs(dnpv) < 1e-12:
            break
        rate -= npv / dnpv
    return rate


def max_drawdown(equity_curve: List[float]) -> float:
    peak = equity_curve[0]
    worst = 0.0
    for value in equity_curve:
        peak = max(peak, value)
        dd = (value - peak) / peak
        worst = min(worst, dd)
    return round(abs(worst), 4)


def sharpe_ratio(period_returns: List[float], risk_free_per_period: float = 0.0, periods_per_year: int = 12) -> float:
    excess = [r - risk_free_per_period for r in period_returns]
    mean = sum(excess) / len(excess)
    var = sum((x - mean) ** 2 for x in excess) / (len(excess) - 1)
    std = math.sqrt(var)
    if std == 0:
        return 0.0
    return round((mean / std) * math.sqrt(periods_per_year), 4)


def test_fifo_vs_lifo_realized_gain() -> None:
    lots = [TaxLot(10, 100.0), TaxLot(10, 140.0)]
    assert realized_gain(lots, sell_shares=10, sale_price=160.0, method="fifo") == 600.0
    assert realized_gain(lots, sell_shares=10, sale_price=160.0, method="lifo") == 200.0
    with pytest.raises(ValueError):
        realized_gain(lots, sell_shares=25, sale_price=160.0)


def test_xirr_exact_annual_return() -> None:
    flows = [(date(2024, 1, 1), -1000.0), (date(2025, 1, 1), 1100.0)]
    assert xirr(flows) == pytest.approx(0.10, abs=0.001)


def test_max_drawdown_and_sharpe_ratio() -> None:
    curve = [100.0, 120.0, 90.0, 105.0, 130.0]
    assert max_drawdown(curve) == 0.25
    assert sharpe_ratio([0.01, 0.02, 0.015, 0.005, 0.025]) > 1.0
    assert sharpe_ratio([0.01, 0.01, 0.01]) == 0.0
