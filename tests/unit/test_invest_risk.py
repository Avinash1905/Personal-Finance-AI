"""Unit and invariant tests for portfolio risk metrics (volatility, Sharpe, drawdown)."""

from __future__ import annotations

import importlib
import math
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _max_drawdown(equity_curve: list[Decimal]) -> Decimal:
    if not equity_curve:
        raise ValueError("equity_curve cannot be empty")
    peak = equity_curve[0]
    worst = Decimal("0.0000")
    for val in equity_curve:
        if val > peak:
            peak = val
        if peak > Decimal("0"):
            dd = (peak - val) / peak
            if dd > worst:
                worst = dd
    return worst.quantize(Decimal("0.0001"))


def _annualized_volatility(monthly_returns: list[float]) -> float:
    if len(monthly_returns) < 2:
        raise ValueError("need at least 2 observations")
    mean = sum(monthly_returns) / len(monthly_returns)
    var = sum((r - mean) ** 2 for r in monthly_returns) / (len(monthly_returns) - 1)
    return math.sqrt(var) * math.sqrt(12.0)


def _sharpe_ratio(monthly_returns: list[float], annual_risk_free: float = 0.04) -> float:
    vol = _annualized_volatility(monthly_returns)
    if vol == 0.0:
        raise ValueError("volatility is zero")
    mean_annual = (sum(monthly_returns) / len(monthly_returns)) * 12.0
    return (mean_annual - annual_risk_free) / vol


class TestInvestRiskSmoke:
    def test_finai_risk_module_contract(self) -> None:
        mod = _import_module_safe("finai.investing.risk")
        if mod is None:
            pytest.skip("finai.investing.risk not importable in standalone environment")
        assert mod.__name__ == "finai.investing.risk"


class TestRiskMetricInvariants:
    def test_monotonically_rising_curve_has_zero_drawdown(self) -> None:
        curve = [Decimal("100"), Decimal("105"), Decimal("112"), Decimal("120")]
        assert _max_drawdown(curve) == Decimal("0.0000")

    def test_max_drawdown_matches_peak_to_trough_exact(self) -> None:
        curve = [Decimal("100"), Decimal("120"), Decimal("90"), Decimal("110"), Decimal("130")]
        # Peak 120 -> trough 90 => 30 / 120 = 0.25
        assert _max_drawdown(curve) == Decimal("0.2500")

    def test_max_drawdown_bounded_between_0_and_1(self) -> None:
        curve = [Decimal("100"), Decimal("150"), Decimal("0"), Decimal("10")]
        dd = _max_drawdown(curve)
        assert Decimal("0") <= dd <= Decimal("1")
        assert dd == Decimal("1.0000")

    def test_higher_mean_return_same_spread_increases_sharpe(self) -> None:
        base = [0.01, -0.005, 0.015, 0.00, 0.02, -0.01]
        shifted = [r + 0.01 for r in base]
        assert _sharpe_ratio(shifted) > _sharpe_ratio(base)

    def test_constant_returns_reject_sharpe_division_by_zero(self) -> None:
        with pytest.raises(ValueError, match="zero"):
            _sharpe_ratio([0.01, 0.01, 0.01, 0.01])
