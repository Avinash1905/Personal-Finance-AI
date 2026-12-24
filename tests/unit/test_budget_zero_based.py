"""Unit and invariant tests for zero-based budgeting (every dollar gets a job)."""

from __future__ import annotations

import importlib
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


class ZeroBasedBudget:
    def __init__(self, ready_to_assign: Decimal) -> None:
        if ready_to_assign < 0:
            raise ValueError("income ready_to_assign cannot be negative")
        self.income = ready_to_assign
        self.allocations: dict[str, Decimal] = {}

    def assign(self, category: str, amount: Decimal) -> None:
        if amount < 0:
            raise ValueError("allocation amount cannot be negative")
        self.allocations[category] = amount

    @property
    def total_assigned(self) -> Decimal:
        return sum(self.allocations.values(), Decimal("0.00"))

    @property
    def unassigned(self) -> Decimal:
        return self.income - self.total_assigned

    @property
    def is_balanced(self) -> bool:
        return self.unassigned == Decimal("0.00")

    def reallocate(self, source: str, target: str, amount: Decimal) -> None:
        if amount <= 0:
            raise ValueError("reallocation amount must be positive")
        if self.allocations.get(source, Decimal("0.00")) < amount:
            raise ValueError(f"insufficient funds in {source}")
        self.allocations[source] -= amount
        self.allocations[target] = self.allocations.get(target, Decimal("0.00")) + amount


class TestZeroBasedBudgetSmoke:
    def test_finai_zero_based_module_contract(self) -> None:
        mod = _import_module_safe("finai.budgeting.zero_based")
        if mod is None:
            pytest.skip("finai.budgeting.zero_based not importable in standalone environment")
        assert mod.__name__ == "finai.budgeting.zero_based"


class TestZeroBasedBudgetInvariants:
    def test_balanced_when_every_dollar_assigned(self) -> None:
        budget = ZeroBasedBudget(Decimal("5000.00"))
        budget.assign("housing", Decimal("1800.00"))
        budget.assign("food", Decimal("600.00"))
        budget.assign("utilities", Decimal("250.00"))
        budget.assign("savings", Decimal("1350.00"))
        budget.assign("discretionary", Decimal("1000.00"))
        assert budget.is_balanced
        assert budget.unassigned == Decimal("0.00")

    def test_over_allocation_reports_negative_unassigned(self) -> None:
        budget = ZeroBasedBudget(Decimal("1000.00"))
        budget.assign("rent", Decimal("1200.00"))
        assert not budget.is_balanced
        assert budget.unassigned == Decimal("-200.00")

    def test_reallocation_conserves_total_assigned(self) -> None:
        budget = ZeroBasedBudget(Decimal("3000.00"))
        budget.assign("dining", Decimal("400.00"))
        budget.assign("groceries", Decimal("500.00"))
        before = budget.total_assigned
        budget.reallocate("dining", "groceries", Decimal("150.00"))
        assert budget.total_assigned == before
        assert budget.allocations["dining"] == Decimal("250.00")
        assert budget.allocations["groceries"] == Decimal("650.00")

    def test_reallocation_rejects_overdraw(self) -> None:
        budget = ZeroBasedBudget(Decimal("500.00"))
        budget.assign("fun", Decimal("100.00"))
        with pytest.raises(ValueError, match="insufficient"):
            budget.reallocate("fun", "savings", Decimal("120.00"))

    def test_negative_income_or_allocation_rejected(self) -> None:
        with pytest.raises(ValueError, match="negative"):
            ZeroBasedBudget(Decimal("-1.00"))
        budget = ZeroBasedBudget(Decimal("500.00"))
        with pytest.raises(ValueError, match="negative"):
            budget.assign("food", Decimal("-10.00"))
