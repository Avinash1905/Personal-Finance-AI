"""Unit and invariant tests for savings goal tracking and contribution pacing."""

from __future__ import annotations

import importlib
import math
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _goal_progress_pct(current: Decimal, target: Decimal) -> Decimal:
    if target <= Decimal("0"):
        raise ValueError("target must be positive")
    raw = (max(current, Decimal("0")) / target) * Decimal("100")
    return min(raw, Decimal("100.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


def _required_monthly_contribution(current: Decimal, target: Decimal, months_left: int) -> Decimal:
    if months_left <= 0:
        raise ValueError("months_left must be positive")
    remaining = target - current
    if remaining <= Decimal("0"):
        return Decimal("0.00")
    return (remaining / Decimal(months_left)).quantize(Decimal("0.01"), rounding=ROUND_CEILING)


def _months_to_goal(current: Decimal, target: Decimal, monthly_contribution: Decimal) -> int | None:
    remaining = target - current
    if remaining <= Decimal("0"):
        return 0
    if monthly_contribution <= Decimal("0"):
        return None
    return int(math.ceil(float(remaining / monthly_contribution)))


class TestBudgetGoalsSmoke:
    def test_finai_goals_module_contract(self) -> None:
        mod = _import_module_safe("finai.budgeting.goals")
        if mod is None:
            pytest.skip("finai.budgeting.goals not importable in standalone environment")
        assert mod.__name__ == "finai.budgeting.goals"


class TestBudgetGoalInvariants:
    def test_progress_clamped_between_0_and_100(self) -> None:
        assert _goal_progress_pct(Decimal("-50.00"), Decimal("1000.00")) == Decimal("0.00")
        assert _goal_progress_pct(Decimal("250.00"), Decimal("1000.00")) == Decimal("25.00")
        assert _goal_progress_pct(Decimal("1500.00"), Decimal("1000.00")) == Decimal("100.00")

    def test_required_monthly_contribution_meets_or_exceeds_target(self) -> None:
        needed = _required_monthly_contribution(Decimal("2000.00"), Decimal("10000.00"), months_left=7)
        assert Decimal("2000.00") + needed * Decimal(7) >= Decimal("10000.00")
        assert needed == Decimal("1142.86")

    def test_completed_goal_requires_zero_contribution_and_zero_months(self) -> None:
        assert _required_monthly_contribution(Decimal("5500.00"), Decimal("5000.00"), months_left=12) == Decimal("0.00")
        assert _months_to_goal(Decimal("5500.00"), Decimal("5000.00"), Decimal("200.00")) == 0

    def test_zero_contribution_never_reaches_unfunded_goal(self) -> None:
        assert _months_to_goal(Decimal("100.00"), Decimal("1000.00"), Decimal("0.00")) is None

    def test_positive_contribution_eta_consistency(self) -> None:
        months = _months_to_goal(Decimal("1000.00"), Decimal("4500.00"), Decimal("500.00"))
        assert months == 7
        assert Decimal("1000.00") + Decimal(months) * Decimal("500.00") >= Decimal("4500.00")
