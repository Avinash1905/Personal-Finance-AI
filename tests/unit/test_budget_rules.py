"""Unit and invariant tests for percentage-based budgeting rules (e.g., 50/30/20)."""

from __future__ import annotations

import importlib
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _compute_rule_targets(net_income: Decimal, ratios: dict[str, Decimal]) -> dict[str, Decimal]:
    if net_income < 0:
        raise ValueError("net_income cannot be negative")
    total_ratio = sum(ratios.values(), Decimal("0"))
    if total_ratio != Decimal("1.00"):
        raise ValueError(f"ratios must sum to 1.00, got {total_ratio}")
    targets = {
        bucket: (net_income * ratio).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        for bucket, ratio in ratios.items()
    }
    diff = net_income.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN) - sum(targets.values(), Decimal("0.00"))
    if diff != Decimal("0.00"):
        largest_bucket = max(ratios, key=lambda b: ratios[b])
        targets[largest_bucket] += diff
    return targets


def _evaluate_adherence(
    actuals: dict[str, Decimal],
    targets: dict[str, Decimal],
) -> dict[str, Decimal]:
    return {bucket: actuals.get(bucket, Decimal("0.00")) - target for bucket, target in targets.items()}


class TestBudgetRulesSmoke:
    def test_finai_budget_rules_module_contract(self) -> None:
        mod = _import_module_safe("finai.budgeting.rules")
        if mod is None:
            pytest.skip("finai.budgeting.rules not importable in standalone environment")
        assert mod.__name__ == "finai.budgeting.rules"


class TestBudgetRulesInvariants:
    def test_50_30_20_targets_sum_exactly_to_income(self) -> None:
        ratios = {"needs": Decimal("0.50"), "wants": Decimal("0.30"), "savings": Decimal("0.20")}
        targets = _compute_rule_targets(Decimal("6333.33"), ratios)
        assert sum(targets.values(), Decimal("0.00")) == Decimal("6333.33")
        assert targets["needs"] > targets["wants"] > targets["savings"]

    def test_ratios_not_summing_to_one_rejected(self) -> None:
        bad = {"needs": Decimal("0.50"), "wants": Decimal("0.30"), "savings": Decimal("0.15")}
        with pytest.raises(ValueError, match="1.00"):
            _compute_rule_targets(Decimal("5000.00"), bad)

    def test_variance_sums_to_total_actual_minus_income(self) -> None:
        ratios = {"needs": Decimal("0.50"), "wants": Decimal("0.30"), "savings": Decimal("0.20")}
        income = Decimal("5000.00")
        targets = _compute_rule_targets(income, ratios)
        actuals = {"needs": Decimal("2400.00"), "wants": Decimal("1650.00"), "savings": Decimal("950.00")}
        variance = _evaluate_adherence(actuals, targets)
        assert variance["needs"] == Decimal("-100.00")
        assert variance["wants"] == Decimal("150.00")
        assert sum(variance.values(), Decimal("0.00")) == sum(actuals.values(), Decimal("0.00")) - income

    def test_aggressive_fire_ratio_supported(self) -> None:
        fire_ratios = {"needs": Decimal("0.35"), "wants": Decimal("0.15"), "savings": Decimal("0.50")}
        targets = _compute_rule_targets(Decimal("8000.00"), fire_ratios)
        assert targets["savings"] == Decimal("4000.00")
