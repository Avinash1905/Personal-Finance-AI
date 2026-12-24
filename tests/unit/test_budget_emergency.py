"""Unit and invariant tests for emergency fund sizing and coverage."""

from __future__ import annotations

import importlib
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _recommended_months(income_stability: str, dependents: int, dual_income: bool) -> Decimal:
    base_map = {"high": Decimal("3"), "medium": Decimal("6"), "low": Decimal("9")}
    if income_stability not in base_map:
        raise ValueError(f"unknown income_stability: {income_stability!r}")
    months = base_map[income_stability]
    if not dual_income:
        months += Decimal("1")
    if dependents > 0:
        months += min(Decimal(dependents), Decimal("3"))
    return months


def _evaluate_emergency_fund(
    liquid_cash: Decimal,
    monthly_essentials: Decimal,
    target_months: Decimal,
) -> dict[str, Decimal | bool]:
    if monthly_essentials <= Decimal("0"):
        raise ValueError("monthly_essentials must be positive")
    if target_months <= Decimal("0"):
        raise ValueError("target_months must be positive")
    target_amount = (monthly_essentials * target_months).quantize(Decimal("0.01"))
    covered_months = (max(liquid_cash, Decimal("0")) / monthly_essentials).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_EVEN
    )
    shortfall = max(target_amount - liquid_cash, Decimal("0.00")).quantize(Decimal("0.01"))
    return {
        "target_amount": target_amount,
        "covered_months": covered_months,
        "shortfall": shortfall,
        "is_funded": shortfall == Decimal("0.00"),
    }


class TestEmergencyFundSmoke:
    def test_finai_emergency_module_contract(self) -> None:
        mod = _import_module_safe("finai.budgeting.emergency")
        if mod is None:
            pytest.skip("finai.budgeting.emergency not importable in standalone environment")
        assert mod.__name__ == "finai.budgeting.emergency"


class TestEmergencyFundInvariants:
    def test_single_income_with_dependents_requires_larger_buffer(self) -> None:
        dual_none = _recommended_months("medium", dependents=0, dual_income=True)
        single_two = _recommended_months("medium", dependents=2, dual_income=False)
        assert single_two > dual_none
        assert dual_none == Decimal("6")
        assert single_two == Decimal("9")

    def test_shortfall_plus_cash_equals_target_when_underfunded(self) -> None:
        result = _evaluate_emergency_fund(Decimal("12000.00"), Decimal("3500.00"), Decimal("6"))
        assert result["target_amount"] == Decimal("21000.00")
        assert result["shortfall"] == Decimal("9000.00")
        assert result["is_funded"] is False
        assert Decimal("12000.00") + result["shortfall"] == result["target_amount"]  # type: ignore[operator]

    def test_fully_funded_reports_zero_shortfall(self) -> None:
        result = _evaluate_emergency_fund(Decimal("25000.00"), Decimal("3000.00"), Decimal("6"))
        assert result["is_funded"] is True
        assert result["shortfall"] == Decimal("0.00")
        assert result["covered_months"] == Decimal("8.3")

    def test_invalid_inputs_rejected(self) -> None:
        with pytest.raises(ValueError, match="income_stability"):
            _recommended_months("unknown", 0, True)
        with pytest.raises(ValueError, match="monthly_essentials"):
            _evaluate_emergency_fund(Decimal("1000.00"), Decimal("0.00"), Decimal("6"))
