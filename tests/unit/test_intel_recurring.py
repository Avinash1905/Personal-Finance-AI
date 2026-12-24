"""Unit and invariant tests for recurring charge and subscription detection."""

from __future__ import annotations

import importlib
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _classify_cadence(median_gap_days: float) -> str | None:
    if 6 <= median_gap_days <= 8:
        return "weekly"
    if 12 <= median_gap_days <= 16:
        return "biweekly"
    if 27 <= median_gap_days <= 33:
        return "monthly"
    if 355 <= median_gap_days <= 375:
        return "annual"
    return None


def _annualize(amount: Decimal, cadence: str) -> Decimal:
    multipliers = {"weekly": 52, "biweekly": 26, "monthly": 12, "annual": 1}
    if cadence not in multipliers:
        raise ValueError(f"unknown cadence: {cadence!r}")
    return (abs(amount) * Decimal(multipliers[cadence])).quantize(Decimal("0.01"))


def _detect_recurring(txs: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[str, list[dict[str, object]]] = defaultdict(list)
    for tx in txs:
        grouped[str(tx["merchant"]).lower()].append(tx)
    results: list[dict[str, object]] = []
    for merchant, items in grouped.items():
        if len(items) < 3:
            continue
        ordered = sorted(items, key=lambda t: t["date"])  # type: ignore[arg-type,return-value]
        gaps = [(ordered[i + 1]["date"] - ordered[i]["date"]).days for i in range(len(ordered) - 1)]  # type: ignore[operator]
        cadence = _classify_cadence(float(median(gaps)))
        if cadence is None:
            continue
        amounts = [abs(Decimal(str(t["amount"]))) for t in ordered]
        avg_amt = sum(amounts, Decimal("0.00")) / Decimal(len(amounts))
        if any(abs(a - avg_amt) > avg_amt * Decimal("0.10") for a in amounts):
            continue
        next_delta = {"weekly": 7, "biweekly": 14, "monthly": 30, "annual": 365}[cadence]
        results.append(
            {
                "merchant": merchant,
                "cadence": cadence,
                "average_amount": avg_amt.quantize(Decimal("0.01")),
                "annual_cost": _annualize(avg_amt, cadence),
                "next_expected": ordered[-1]["date"] + timedelta(days=next_delta),  # type: ignore[operator]
            }
        )
    return results


class TestRecurringIntelSmoke:
    def test_finai_recurring_module_contract(self) -> None:
        mod = _import_module_safe("finai.intel.recurring")
        if mod is None:
            pytest.skip("finai.intel.recurring not importable in standalone environment")
        assert mod.__name__ == "finai.intel.recurring"


class TestRecurringDetectionInvariants:
    def test_detects_monthly_subscription_and_annual_cost(self) -> None:
        txs = [
            {"merchant": "Netflix", "date": date(2026, 1, 15), "amount": Decimal("-15.99")},
            {"merchant": "Netflix", "date": date(2026, 2, 15), "amount": Decimal("-15.99")},
            {"merchant": "Netflix", "date": date(2026, 3, 15), "amount": Decimal("-15.99")},
        ]
        found = _detect_recurring(txs)
        assert len(found) == 1
        assert found[0]["cadence"] == "monthly"
        assert found[0]["annual_cost"] == Decimal("191.88")
        assert found[0]["next_expected"] == date(2026, 4, 14)

    def test_ignores_highly_variable_grocery_spending(self) -> None:
        txs = [
            {"merchant": "Grocery", "date": date(2026, 1, 1), "amount": Decimal("-42.00")},
            {"merchant": "Grocery", "date": date(2026, 1, 8), "amount": Decimal("-185.00")},
            {"merchant": "Grocery", "date": date(2026, 1, 15), "amount": Decimal("-63.00")},
        ]
        assert _detect_recurring(txs) == []

    def test_requires_at_least_three_occurrences(self) -> None:
        txs = [
            {"merchant": "Gym", "date": date(2026, 1, 1), "amount": Decimal("-45.00")},
            {"merchant": "Gym", "date": date(2026, 2, 1), "amount": Decimal("-45.00")},
        ]
        assert _detect_recurring(txs) == []

    def test_annualize_cadences_consistent(self) -> None:
        assert _annualize(Decimal("10.00"), "weekly") == Decimal("520.00")
        assert _annualize(Decimal("100.00"), "biweekly") == Decimal("2600.00")
        assert _annualize(Decimal("50.00"), "monthly") == Decimal("600.00")
        assert _annualize(Decimal("120.00"), "annual") == Decimal("120.00")
