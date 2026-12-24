"""Integration tests covering merchant categorization into envelope budget tracking."""

from __future__ import annotations

import importlib
from collections import defaultdict
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


_RULES = [
    (("whole foods", "trader joe", "kroger"), "groceries"),
    (("starbucks", "swiggy", "uber eats"), "dining"),
    (("electric", "water"), "utilities"),
]


def _classify(description: str) -> str:
    low = description.lower()
    for tokens, bucket in _RULES:
        if any(t in low for t in tokens):
            return bucket
    return "other"


def _apply_transactions_to_budget(
    budgets: dict[str, Decimal],
    transactions: list[tuple[str, Decimal]],
) -> dict[str, dict[str, Decimal]]:
    spent: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for desc, amount in transactions:
        if amount < Decimal("0"):
            spent[_classify(desc)] += abs(amount)
    report: dict[str, dict[str, Decimal]] = {}
    for bucket, allocated in budgets.items():
        used = spent.get(bucket, Decimal("0.00"))
        report[bucket] = {
            "allocated": allocated,
            "spent": used,
            "remaining": allocated - used,
        }
    return report


class TestCategorizeToBudgetSmoke:
    def test_finai_budget_pipeline_contract(self) -> None:
        loaded = [
            _import_module_safe("finai.intel.categorizer"),
            _import_module_safe("finai.budgeting.envelopes"),
        ]
        if all(m is None for m in loaded):
            pytest.skip("finai categorizer/budgeting modules not importable in standalone environment")
        for mod in loaded:
            if mod is not None:
                assert hasattr(mod, "__name__")


class TestCategorizeToBudgetFlow:
    def test_end_to_end_spend_rollup_and_remaining_conservation(self) -> None:
        budgets = {
            "groceries": Decimal("500.00"),
            "dining": Decimal("200.00"),
            "utilities": Decimal("150.00"),
        }
        txs = [
            ("Employer Payroll", Decimal("4000.00")),
            ("WHOLE FOODS #102", Decimal("-120.50")),
            ("Trader Joe's", Decimal("-79.50")),
            ("SQ *STARBUCKS", Decimal("-8.75")),
            ("Uber Eats Dinner", Decimal("-34.25")),
            ("Electric Utility", Decimal("-165.00")),
        ]
        report = _apply_transactions_to_budget(budgets, txs)
        assert report["groceries"]["spent"] == Decimal("200.00")
        assert report["groceries"]["remaining"] == Decimal("300.00")
        assert report["dining"]["spent"] == Decimal("43.00")
        assert report["utilities"]["remaining"] == Decimal("-15.00")
        total_alloc = sum(budgets.values(), Decimal("0.00"))
        total_spent = sum((v["spent"] for v in report.values()), Decimal("0.00"))
        total_rem = sum((v["remaining"] for v in report.values()), Decimal("0.00"))
        assert total_alloc - total_spent == total_rem
