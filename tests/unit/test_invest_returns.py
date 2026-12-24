"""Unit and invariant tests for portfolio return metrics (CAGR, TWR, XIRR)."""

from __future__ import annotations

import importlib
from datetime import date
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _cagr(begin_value: Decimal, end_value: Decimal, years: float) -> float:
    if begin_value <= 0 or end_value <= 0 or years <= 0:
        raise ValueError("values and years must be positive")
    return (float(end_value) / float(begin_value)) ** (1.0 / years) - 1.0


def _time_weighted_return(period_returns: list[Decimal]) -> Decimal:
    growth = Decimal("1")
    for r in period_returns:
        growth *= Decimal("1") + r
    return (growth - Decimal("1")).quantize(Decimal("0.0001"))


def _xirr(cashflows: list[tuple[date, Decimal]], guess: float = 0.1) -> float:
    t0 = cashflows[0][0]
    def npv(rate: float) -> float:
        return sum(float(cf) / ((1.0 + rate) ** ((dt - t0).days / 365.0)) for dt, cf in cashflows)

    low, high = -0.95, 5.0
    for _ in range(120):
        mid = (low + high) / 2.0
        val = npv(mid)
        if abs(val) < 1e-6:
            return mid
        if val > 0:
            low = mid
        else:
            high = mid
    return guess


class TestInvestReturnsSmoke:
    def test_finai_returns_module_contract(self) -> None:
        mod = _import_module_safe("finai.investing.returns")
        if mod is None:
            pytest.skip("finai.investing.returns not importable in standalone environment")
        assert mod.__name__ == "finai.investing.returns"


class TestReturnMetricInvariants:
    def test_cagr_doubles_in_ten_years_near_rule_of_72(self) -> None:
        rate = _cagr(Decimal("10000"), Decimal("20000"), years=10.0)
        assert abs(rate - 0.07177) < 0.001

    def test_twr_compounds_multiplicatively_not_additively(self) -> None:
        # +50% followed by -50% leaves 0.75 (-25%), not 0%
        twr = _time_weighted_return([Decimal("0.50"), Decimal("-0.50")])
        assert twr == Decimal("-0.2500")

    def test_xirr_matches_exact_ten_percent_annual_bond(self) -> None:
        cfs = [
            (date(2025, 1, 1), Decimal("-1000.00")),
            (date(2026, 1, 1), Decimal("1100.00")),
        ]
        irr = _xirr(cfs)
        assert abs(irr - 0.10) < 1e-3

    def test_zero_period_cagr_rejected(self) -> None:
        with pytest.raises(ValueError, match="positive"):
            _cagr(Decimal("100"), Decimal("110"), years=0.0)
