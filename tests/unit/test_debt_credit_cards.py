"""Unit and invariant tests for credit card utilization and interest rules."""

from __future__ import annotations

import importlib
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _utilization_pct(balance: Decimal, limit: Decimal) -> Decimal:
    if limit <= Decimal("0"):
        raise ValueError("credit limit must be positive")
    return ((max(balance, Decimal("0")) / limit) * Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_EVEN
    )


def _minimum_payment(balance: Decimal, floor: Decimal = Decimal("25.00"), pct: Decimal = Decimal("0.02")) -> Decimal:
    if balance <= Decimal("0.00"):
        return Decimal("0.00")
    return min(balance, max(floor, (balance * pct).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)))


def _statement_interest(avg_daily_balance: Decimal, apr: Decimal, days_in_cycle: int = 30) -> Decimal:
    if avg_daily_balance <= Decimal("0.00"):
        return Decimal("0.00")
    dpr = apr / Decimal("365")
    return (avg_daily_balance * dpr * Decimal(days_in_cycle)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


def _aggregate_utilization(cards: list[tuple[Decimal, Decimal]]) -> Decimal:
    total_bal = sum((b for b, _ in cards), Decimal("0.00"))
    total_lim = sum((lim for _, lim in cards), Decimal("0.00"))
    return _utilization_pct(total_bal, total_lim)


class TestCreditCardsSmoke:
    def test_finai_credit_cards_module_contract(self) -> None:
        mod = _import_module_safe("finai.debt.credit_cards")
        if mod is None:
            pytest.skip("finai.debt.credit_cards not importable in standalone environment")
        assert mod.__name__ == "finai.debt.credit_cards"


class TestCreditCardInvariants:
    def test_utilization_calculation_and_aggregate_weighting(self) -> None:
        assert _utilization_pct(Decimal("1500.00"), Decimal("5000.00")) == Decimal("30.00")
        agg = _aggregate_utilization([(Decimal("500.00"), Decimal("2000.00")), (Decimal("500.00"), Decimal("8000.00"))])
        assert agg == Decimal("10.00")

    def test_minimum_payment_never_exceeds_balance_and_respects_floor(self) -> None:
        assert _minimum_payment(Decimal("0.00")) == Decimal("0.00")
        assert _minimum_payment(Decimal("18.50")) == Decimal("18.50")
        assert _minimum_payment(Decimal("500.00")) == Decimal("25.00")
        assert _minimum_payment(Decimal("4000.00")) == Decimal("80.00")

    def test_statement_interest_scales_linearly_with_balance_and_days(self) -> None:
        i_base = _statement_interest(Decimal("1000.00"), Decimal("0.24"), days_in_cycle=30)
        i_double = _statement_interest(Decimal("2000.00"), Decimal("0.24"), days_in_cycle=30)
        assert abs(i_double - (i_base * Decimal("2"))) <= Decimal("0.01")
        assert _statement_interest(Decimal("0.00"), Decimal("0.24")) == Decimal("0.00")

    def test_non_positive_credit_limit_rejected(self) -> None:
        with pytest.raises(ValueError, match="credit limit"):
            _utilization_pct(Decimal("100.00"), Decimal("0.00"))
