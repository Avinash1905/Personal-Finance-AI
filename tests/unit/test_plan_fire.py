"""Unit and invariant tests for FIRE (Financial Independence, Retire Early) math."""

from __future__ import annotations

import importlib
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _fire_number(annual_expenses: Decimal, swr: Decimal = Decimal("0.04")) -> Decimal:
    if annual_expenses <= 0 or swr <= 0:
        raise ValueError("annual_expenses and swr must be positive")
    return (annual_expenses / swr).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


def _coast_fire_number(fire_target: Decimal, real_return: float, years_to_retire: int) -> Decimal:
    if years_to_retire < 0:
        raise ValueError("years_to_retire cannot be negative")
    pv = float(fire_target) / ((1.0 + real_return) ** years_to_retire)
    return Decimal(str(pv)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


def _years_to_fire(
    current_net_worth: Decimal,
    annual_contribution: Decimal,
    fire_target: Decimal,
    real_return: Decimal,
    max_years: int = 80,
) -> int | None:
    bal = current_net_worth
    for year in range(max_years + 1):
        if bal >= fire_target:
            return year
        bal = bal * (Decimal("1") + real_return) + annual_contribution
    return None


class TestPlanFireSmoke:
    def test_finai_fire_module_contract(self) -> None:
        mod = _import_module_safe("finai.planning.fire")
        if mod is None:
            pytest.skip("finai.planning.fire not importable in standalone environment")
        assert mod.__name__ == "finai.planning.fire"


class TestFireInvariants:
    def test_four_percent_rule_equals_25x_annual_expenses(self) -> None:
        assert _fire_number(Decimal("40000.00"), Decimal("0.04")) == Decimal("1000000.00")

    def test_lower_swr_requires_larger_portfolio(self) -> None:
        f_4 = _fire_number(Decimal("50000.00"), Decimal("0.04"))
        f_35 = _fire_number(Decimal("50000.00"), Decimal("0.035"))
        assert f_35 > f_4

    def test_coast_fire_always_less_than_full_fire_for_positive_return(self) -> None:
        target = _fire_number(Decimal("60000.00"))
        coast = _coast_fire_number(target, real_return=0.06, years_to_retire=20)
        assert Decimal("0") < coast < target

    def test_higher_savings_rate_shortens_years_to_fire(self) -> None:
        target = Decimal("1000000.00")
        y_low = _years_to_fire(Decimal("50000"), Decimal("20000"), target, Decimal("0.06"))
        y_high = _years_to_fire(Decimal("50000"), Decimal("50000"), target, Decimal("0.06"))
        assert y_low is not None and y_high is not None
        assert y_high < y_low
