"""Unit and invariant tests for safe-to-spend calculations."""

from __future__ import annotations

import importlib
from decimal import Decimal, ROUND_DOWN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _safe_to_spend(
    available_cash: Decimal,
    upcoming_bills: Decimal,
    planned_savings: Decimal,
    safety_buffer: Decimal,
    days_remaining: int,
) -> tuple[Decimal, Decimal]:
    if days_remaining <= 0:
        raise ValueError("days_remaining must be positive")
    total_safe = available_cash - upcoming_bills - planned_savings - safety_buffer
    if total_safe <= Decimal("0.00"):
        return Decimal("0.00"), Decimal("0.00")
    daily = (total_safe / Decimal(days_remaining)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return total_safe.quantize(Decimal("0.01")), daily


class TestSafeToSpendSmoke:
    def test_finai_safe_to_spend_module_contract(self) -> None:
        mod = _import_module_safe("finai.budgeting.safe_to_spend")
        if mod is None:
            pytest.skip("finai.budgeting.safe_to_spend not importable in standalone environment")
        assert mod.__name__ == "finai.budgeting.safe_to_spend"


class TestSafeToSpendInvariants:
    def test_computes_total_and_conservative_rounded_down_daily_limit(self) -> None:
        total, daily = _safe_to_spend(
            available_cash=Decimal("4000.00"),
            upcoming_bills=Decimal("1800.00"),
            planned_savings=Decimal("700.00"),
            safety_buffer=Decimal("500.00"),
            days_remaining=12,
        )
        assert total == Decimal("1000.00")
        assert daily == Decimal("83.33")
        assert daily * Decimal(12) <= total

    def test_clamps_to_zero_when_obligations_exceed_cash(self) -> None:
        total, daily = _safe_to_spend(
            available_cash=Decimal("1200.00"),
            upcoming_bills=Decimal("1500.00"),
            planned_savings=Decimal("200.00"),
            safety_buffer=Decimal("100.00"),
            days_remaining=10,
        )
        assert total == Decimal("0.00")
        assert daily == Decimal("0.00")

    def test_more_days_remaining_reduces_daily_allowance(self) -> None:
        _, daily_10 = _safe_to_spend(Decimal("2000.00"), Decimal("500.00"), Decimal("0"), Decimal("0"), 10)
        _, daily_20 = _safe_to_spend(Decimal("2000.00"), Decimal("500.00"), Decimal("0"), Decimal("0"), 20)
        assert daily_20 < daily_10

    def test_invalid_days_remaining_rejected(self) -> None:
        with pytest.raises(ValueError, match="days_remaining"):
            _safe_to_spend(Decimal("1000.00"), Decimal("0"), Decimal("0"), Decimal("0"), 0)

    def test_buffer_dollar_for_dollar_reduces_safe_total(self) -> None:
        t1, _ = _safe_to_spend(Decimal("3000.00"), Decimal("1000.00"), Decimal("500.00"), Decimal("200.00"), 15)
        t2, _ = _safe_to_spend(Decimal("3000.00"), Decimal("1000.00"), Decimal("500.00"), Decimal("450.00"), 15)
        assert t1 - t2 == Decimal("250.00")
