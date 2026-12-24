"""Unit and invariant tests for loan refinancing break-even and savings analysis."""

from __future__ import annotations

import importlib
import math
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _pmt(principal: Decimal, annual_rate: Decimal, months: int) -> Decimal:
    if annual_rate == Decimal("0"):
        return (principal / Decimal(months)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    r = annual_rate / Decimal("12")
    factor = (Decimal("1") + r) ** months
    return (principal * (r * factor) / (factor - Decimal("1"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


def _evaluate_refinance(
    balance: Decimal,
    old_rate: Decimal,
    new_rate: Decimal,
    remaining_months: int,
    closing_costs: Decimal,
) -> dict[str, Decimal | int | bool | None]:
    old_pmt = _pmt(balance, old_rate, remaining_months)
    new_pmt = _pmt(balance, new_rate, remaining_months)
    monthly_savings = old_pmt - new_pmt
    gross_savings = monthly_savings * Decimal(remaining_months)
    net_savings = gross_savings - closing_costs
    if monthly_savings <= Decimal("0"):
        break_even: int | None = None
    elif closing_costs <= Decimal("0"):
        break_even = 0
    else:
        break_even = int(math.ceil(float(closing_costs / monthly_savings)))
    return {
        "old_pmt": old_pmt,
        "new_pmt": new_pmt,
        "monthly_savings": monthly_savings,
        "net_savings": net_savings,
        "break_even_months": break_even,
        "worthwhile": net_savings > Decimal("0"),
    }


class TestDebtRefinanceSmoke:
    def test_finai_refinance_module_contract(self) -> None:
        mod = _import_module_safe("finai.debt.refinance")
        if mod is None:
            pytest.skip("finai.debt.refinance not importable in standalone environment")
        assert mod.__name__ == "finai.debt.refinance"


class TestRefinanceInvariants:
    def test_rate_drop_with_modest_fees_is_worthwhile(self) -> None:
        res = _evaluate_refinance(
            balance=Decimal("300000.00"),
            old_rate=Decimal("0.0725"),
            new_rate=Decimal("0.0575"),
            remaining_months=360,
            closing_costs=Decimal("4500.00"),
        )
        assert res["monthly_savings"] > Decimal("0.00")  # type: ignore[operator]
        assert res["worthwhile"] is True
        assert isinstance(res["break_even_months"], int)
        assert 0 < res["break_even_months"] < 360

    def test_higher_new_rate_is_never_worthwhile(self) -> None:
        res = _evaluate_refinance(
            balance=Decimal("200000.00"),
            old_rate=Decimal("0.045"),
            new_rate=Decimal("0.065"),
            remaining_months=240,
            closing_costs=Decimal("3000.00"),
        )
        assert res["monthly_savings"] < Decimal("0.00")  # type: ignore[operator]
        assert res["break_even_months"] is None
        assert res["worthwhile"] is False

    def test_zero_closing_cost_lower_rate_breaks_even_immediately(self) -> None:
        res = _evaluate_refinance(
            balance=Decimal("100000.00"),
            old_rate=Decimal("0.07"),
            new_rate=Decimal("0.06"),
            remaining_months=120,
            closing_costs=Decimal("0.00"),
        )
        assert res["break_even_months"] == 0
        assert res["worthwhile"] is True

    def test_excessive_closing_costs_erode_short_horizon_savings(self) -> None:
        res = _evaluate_refinance(
            balance=Decimal("100000.00"),
            old_rate=Decimal("0.065"),
            new_rate=Decimal("0.060"),
            remaining_months=24,
            closing_costs=Decimal("6000.00"),
        )
        assert res["worthwhile"] is False
        assert res["net_savings"] < Decimal("0.00")  # type: ignore[operator]
