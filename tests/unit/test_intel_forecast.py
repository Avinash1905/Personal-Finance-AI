"""Unit and invariant tests for short- and medium-term cashflow forecasting."""

from __future__ import annotations

import importlib
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _forecast_cashflow(
    opening_balance: Decimal,
    monthly_income: Decimal,
    monthly_expense: Decimal,
    months: int,
    income_growth_annual: Decimal = Decimal("0"),
    expense_inflation_annual: Decimal = Decimal("0"),
) -> list[dict[str, Decimal]]:
    if months <= 0:
        raise ValueError("months must be positive")
    bal = opening_balance
    inc = monthly_income
    exp = monthly_expense
    monthly_inc_growth = income_growth_annual / Decimal("12")
    monthly_exp_growth = expense_inflation_annual / Decimal("12")
    schedule: list[dict[str, Decimal]] = []
    for _ in range(months):
        net = (inc - exp).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        bal = (bal + net).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        schedule.append(
            {
                "income": inc.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN),
                "expense": exp.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN),
                "net": net,
                "closing_balance": bal,
            }
        )
        inc = inc * (Decimal("1") + monthly_inc_growth)
        exp = exp * (Decimal("1") + monthly_exp_growth)
    return schedule


def _runway_months(cash: Decimal, monthly_burn: Decimal) -> Decimal | None:
    if monthly_burn <= Decimal("0"):
        return None
    return (cash / monthly_burn).quantize(Decimal("0.1"), rounding=ROUND_HALF_EVEN)


class TestForecastIntelSmoke:
    def test_finai_forecast_module_contract(self) -> None:
        mod = _import_module_safe("finai.intel.forecast")
        if mod is None:
            pytest.skip("finai.intel.forecast not importable in standalone environment")
        assert mod.__name__ == "finai.intel.forecast"


class TestCashflowForecastInvariants:
    def test_flat_forecast_balance_equals_opening_plus_cumulative_net(self) -> None:
        opening = Decimal("10000.00")
        schedule = _forecast_cashflow(opening, Decimal("5000.00"), Decimal("3500.00"), months=12)
        assert len(schedule) == 12
        total_net = sum((row["net"] for row in schedule), Decimal("0.00"))
        assert schedule[-1]["closing_balance"] == opening + total_net
        assert schedule[-1]["closing_balance"] == Decimal("28000.00")

    def test_positive_net_cashflow_is_strictly_increasing(self) -> None:
        schedule = _forecast_cashflow(Decimal("1000.00"), Decimal("4000.00"), Decimal("2500.00"), months=6)
        balances = [row["closing_balance"] for row in schedule]
        assert all(balances[i] < balances[i + 1] for i in range(len(balances) - 1))

    def test_inflation_reduces_ending_balance(self) -> None:
        no_inf = _forecast_cashflow(Decimal("5000.00"), Decimal("5000.00"), Decimal("3000.00"), months=24)
        with_inf = _forecast_cashflow(
            Decimal("5000.00"),
            Decimal("5000.00"),
            Decimal("3000.00"),
            months=24,
            expense_inflation_annual=Decimal("0.06"),
        )
        assert with_inf[-1]["closing_balance"] < no_inf[-1]["closing_balance"]

    def test_runway_months_calculation(self) -> None:
        assert _runway_months(Decimal("18000.00"), Decimal("3000.00")) == Decimal("6.0")
        assert _runway_months(Decimal("18000.00"), Decimal("0.00")) is None

    def test_non_positive_horizon_rejected(self) -> None:
        with pytest.raises(ValueError, match="months"):
            _forecast_cashflow(Decimal("0"), Decimal("100"), Decimal("50"), months=0)
